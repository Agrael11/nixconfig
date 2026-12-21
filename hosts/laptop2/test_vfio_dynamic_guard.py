import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).with_name("vfio-dynamic-guard.py")
SPEC = importlib.util.spec_from_file_location("guard", MODULE)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


def xml(*devices):
    entries = []
    for bus, function, managed in devices:
        entries.append(f'<hostdev mode="subsystem" type="pci" managed="{managed}">'
                       f'<source><address domain="0x0000" bus="{bus}" slot="0x00" '
                       f'function="{function}"/></source></hostdev>')
    return "<domain><devices>" + "".join(entries) + "</devices></domain>"


VALID = xml(("0x01", "0x0", "yes"), ("0x01", "0x1", "yes"))
PREPARE = ["w11-vfio", "prepare", "begin", "-"]


class DynamicGuardTests(unittest.TestCase):
    def test_both_pci_functions_must_be_managed(self):
        guard.validate_assignment(guard.protected_hostdevs(VALID))
        for bad in (xml(("0x01", "0x0", "yes")),
                    xml(("0x01", "0x0", "yes"), ("0x01", "0x1", "no"))):
            with self.assertRaisesRegex(RuntimeError, "managed"):
                guard.hook(PREPARE, bad)

    def test_unrelated_domain_and_reconnect_are_unaffected(self):
        with patch.object(guard, "validate_hardware") as validate:
            guard.hook(PREPARE, xml(("0x02", "0x0", "yes")))
            guard.hook(["w11-vfio", "reconnect", "begin", "-"], VALID)
            validate.assert_not_called()

    def test_normal_profile_rejects_rtx_transfer(self):
        with self.assertRaisesRegex(RuntimeError, "normal NVIDIA-first"):
            guard.other_profile_hook("hook-normal", PREPARE, VALID)
        guard.other_profile_hook("hook-normal", PREPARE, xml(("0x02", "0x0", "yes")))

    def test_static_profile_requires_vfio_binding(self):
        with patch.object(guard, "driver", return_value="vfio-pci"):
            guard.other_profile_hook("hook-static", PREPARE, VALID)
        with patch.object(guard, "driver", return_value="nvidia"):
            with self.assertRaisesRegex(RuntimeError, "already bound"):
                guard.other_profile_hook("hook-static", PREPARE, VALID)

    def test_root_hook_refuses_busy_gpu(self):
        with patch.object(guard, "validate_hardware"), \
             patch.object(guard, "suspend_openrgb") as suspend, \
             patch.object(guard, "request_openrgb_restore") as restore, \
             patch.object(guard, "device_nodes", return_value={}), \
             patch.object(guard, "holders", return_value=[(123, "game.exe", ["/dev/nvidia0"])]):
            with self.assertRaisesRegex(RuntimeError, r"game.exe \(PID 123\)"):
                guard.hook(PREPARE, VALID)
            suspend.assert_called_once_with(guard.VM)
            restore.assert_called_once_with(guard.VM)

    def test_root_hook_allows_free_gpu(self):
        with patch.object(guard, "validate_hardware") as validate, \
             patch.object(guard, "suspend_openrgb") as suspend, \
             patch.object(guard, "device_nodes", return_value={}), \
             patch.object(guard, "holders", return_value=[]):
            guard.hook(PREPARE, VALID)
            validate.assert_called_once_with()
            suspend.assert_called_once_with(guard.VM)

    def test_release_checks_host_driver_without_calling_libvirt(self):
        with patch.object(guard, "driver", side_effect=["nvidia", "snd_hda_intel"]), \
             patch.object(guard, "request_openrgb_restore") as restore, \
             patch.object(guard.subprocess, "run") as call, \
             patch.object(guard.syslog, "syslog") as log:
            guard.hook(["w11-vfio", "release", "end", "-"], VALID)
            call.assert_not_called()
            log.assert_not_called()
            restore.assert_called_once_with(guard.VM)

    def test_holders_matches_character_device_fds_not_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            fd = proc / "1234567" / "fd"
            fd.mkdir(parents=True)
            (fd / "5").symlink_to("/dev/null")
            (fd.parent / "comm").write_text("game.exe\n")
            result = guard.holders({Path("/dev/null").stat().st_rdev: "/dev/nvidia0"}, proc)
            self.assertEqual(result, [(1234567, "game.exe", ["/dev/nvidia0"])])

    def test_dialog_retry_rechecks_and_does_not_close_apps(self):
        busy = [(123, "game.exe", ["/dev/nvidia0"])]
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}), \
             patch.object(guard, "validate_hardware") as validate, \
             patch.object(guard, "device_nodes", return_value={}), \
             patch.object(guard, "holders", side_effect=[busy, []]), \
             patch.object(guard.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout="retry")) as call:
            self.assertEqual(guard.preflight(guard.VM, "kdialog"), 0)
            self.assertEqual(validate.call_count, 2)
            self.assertIn("Retry", call.call_args.args[0])
            self.assertIn("game.exe", " ".join(call.call_args.args[0]))
            call.assert_called_once()

    def test_dialog_cancel_does_not_proceed(self):
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}), \
             patch.object(guard, "validate_hardware"), \
             patch.object(guard, "device_nodes", return_value={}), \
             patch.object(guard, "holders", return_value=[(123, "game.exe", ["/dev/nvidia0"])]), \
             patch.object(guard.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
            self.assertEqual(guard.preflight(guard.VM, "kdialog"), 1)

    def test_group_lookup_and_unknown_or_own_units(self):
        units = {"app-discord-3256.scope", "app-discord@autostart.service",
                 r"app-brave\x2dbrowser@abc.service", "app-steam@autostart.service",
                 "plasma-ksystemstats.service", "plasma-kwin_wayland.service"}
        processes = {
            900001: {"app-discord-3256.scope"},
            900002: {r"app-brave\x2dbrowser@abc.service"},
            900003: {"app-steam@autostart.service"},
            900004: {"plasma-kwin_wayland.service"},
            900005: {"plasma-ksystemstats.service"},
            os.getpid(): {"app-steam@autostart.service"},
        }
        with patch.object(guard, "active_units", return_value=units), \
             patch.object(guard, "pid_units", side_effect=lambda pid: processes.get(pid, set())), \
             patch.object(Path, "exists", return_value=True):
            groups, unknown = guard.close_plan([(i, f"process{i}", []) for i in range(900001, 900006)])
        self.assertEqual(groups, {
            "discord": ["app-discord-3256.scope", "app-discord@autostart.service"],
            "brave": [r"app-brave\x2dbrowser@abc.service"], "stats": ["plasma-ksystemstats.service"],
        })
        self.assertEqual(unknown, ["process900003", "process900004"])

    def test_creative_app_groups(self):
        for unit in ("app-blender@abc.service", "app-org.blender.Blender-123.scope"):
            self.assertEqual(guard.app_group(unit), "blender")
        for unit in (r"app-davinci\x2dresolve@abc.service", "app-resolve-123.scope",
                     "app-com.blackmagicdesign.resolve@abc.service"):
            self.assertEqual(guard.app_group(unit), "davinci-resolve")

    def test_mission_center_group(self):
        for unit in ("app-io.missioncenter.MissionCenter@abc.service",
                     "app-missioncenter-123.scope",
                     "app-mission-center@autostart.service"):
            self.assertEqual(guard.app_group(unit), "missioncenter")

    def test_force_choice_journals_and_closes_only_approved_groups(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}), \
             patch.object(guard, "validate_hardware"), \
             patch.object(guard, "device_nodes", return_value={}), \
             patch.object(guard, "holders", side_effect=[[(123, "steam", [])], []]), \
             patch.object(guard, "close_plan", return_value=({"steam": ["app-steam@autostart.service"]}, [])), \
             patch.object(guard, "prefer_amd"), \
             patch.object(guard, "systemctl") as ctl, \
             patch.object(guard.time, "sleep"), \
             patch.object(guard.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout="force")) as run:
            path = Path(tmp) / "restore.json"
            self.assertEqual(guard.preflight(guard.VM, "kdialog", str(path)), 0)
            self.assertIn("Force quit and restore after end", run.call_args.args[0])
            self.assertEqual(guard.queue_load(path), {"steam": {"units": ["app-steam@autostart.service"]}})
            ctl.assert_called_once_with("stop", "app-steam@autostart.service")

    def test_restore_waits_for_both_native_drivers(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(guard, "driver", return_value="vfio-pci"), \
             patch.object(guard, "systemctl") as ctl:
            path = Path(tmp) / "restore.json"
            guard.queue_save(path, {"steam": {"units": ["app-steam@autostart.service"]}})
            self.assertEqual(guard.restore(path), 1)
            self.assertTrue(path.exists())
            ctl.assert_not_called()

    def test_restore_original_environment_before_apps(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(guard, "driver", side_effect=["nvidia", "snd_hda_intel"]), \
             patch.object(guard, "active_units", return_value=set()), \
             patch.object(guard, "systemctl") as ctl:
            path = Path(tmp) / "restore.json"
            guard.queue_save(path, {
                "_environment": {"__GLX_VENDOR_LIBRARY_NAME": "nvidia", "VK_LOADER_DRIVERS_DISABLE": None},
                "steam": {"units": ["app-steam@autostart.service"]},
            })
            self.assertEqual(guard.restore(path), 0)
            self.assertFalse(path.exists())
            self.assertEqual([x.args for x in ctl.call_args_list], [
                ("unset-environment", "VK_LOADER_DRIVERS_DISABLE"),
                ("set-environment", "__GLX_VENDOR_LIBRARY_NAME=nvidia"),
                ("start", "app-steam@autostart.service"),
            ])

    def test_monitor_only_override_is_removed_after_restore(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp}), \
             patch.object(guard, "driver", side_effect=["nvidia", "snd_hda_intel"]), \
             patch.object(guard, "systemctl") as ctl:
            path = Path(tmp) / "restore.json"
            guard.close_groups({"stats": ["plasma-ksystemstats.service"]}, path, "/stub/bin")
            self.assertIn("/stub/bin", guard.stats_dropin().read_text())
            self.assertEqual(guard.restore(path), 0)
            self.assertFalse(guard.stats_dropin().exists())
            self.assertFalse(path.exists())
            self.assertEqual([x.args for x in ctl.call_args_list], [
                ("daemon-reload",), ("restart", "plasma-ksystemstats.service"),
                ("daemon-reload",), ("restart", "plasma-ksystemstats.service"),
            ])

    def test_virtual_choice_does_not_close_or_change_apps(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}), \
             patch.object(guard, "validate_hardware"), \
             patch.object(guard, "device_nodes", return_value={}), \
             patch.object(guard, "holders", return_value=[(123, "steam", [])]), \
             patch.object(guard, "close_plan", return_value=({"steam": ["app-steam@autostart.service"]}, [])), \
             patch.object(guard, "close_groups") as close, \
             patch.object(guard, "prefer_amd") as amd, \
             patch.object(guard.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout="virtual")):
            path = Path(tmp) / "restore.json"
            self.assertEqual(guard.preflight(guard.VM, "kdialog", str(path)), guard.VIRTUAL_GPU)
            self.assertFalse(path.exists())
            close.assert_not_called()
            amd.assert_not_called()

    def test_plasma_mask_reverted_after_shutdown(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp}), \
             patch.object(guard, "driver", side_effect=["nvidia", "snd_hda_intel"]), \
             patch.object(guard, "systemctl") as ctl:
            path = Path(tmp) / "restore.json"
            guard.close_groups({"plasma": ["plasma-plasmashell.service"]}, path, "/stub")
            self.assertIn("InaccessiblePaths=-/dev/nvidia0", guard.plasma_dropin().read_text())
            self.assertEqual(guard.restore(path), 0)
            self.assertFalse(guard.plasma_dropin().exists())
            self.assertEqual([x.args for x in ctl.call_args_list], [
                ("daemon-reload",), ("restart", "plasma-plasmashell.service"),
                ("daemon-reload",), ("restart", "plasma-plasmashell.service"),
            ])

    def test_openrgb_restored_only_after_release_and_native_drivers(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(guard, "RGB_STATE", Path(tmp) / "rgb.json"), \
             patch.object(guard, "RGB_LOCK", Path(tmp) / "rgb.lock"), \
             patch.object(guard, "root_ctl", return_value=subprocess.CompletedProcess([], 0)) as ctl, \
             patch.object(guard, "driver", side_effect=["vfio-pci", "vfio-pci", "nvidia", "snd_hda_intel"]):
            guard.suspend_openrgb(guard.VM)
            self.assertTrue(guard.RGB_STATE.exists())
            guard.recover_openrgb()  # No release request yet.
            guard.request_openrgb_restore(guard.VM)  # Still VFIO owned.
            self.assertTrue(guard.RGB_STATE.exists())
            guard.recover_openrgb()  # Now native drivers are back.
            self.assertFalse(guard.RGB_STATE.exists())
            self.assertEqual([call.args for call in ctl.call_args_list], [
                ("is-active", "--quiet", guard.RGB_UNIT),
                ("stop", guard.RGB_UNIT), ("start", guard.RGB_UNIT),
            ])

    def test_inactive_openrgb_is_not_started(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(guard, "RGB_STATE", Path(tmp) / "rgb.json"), \
             patch.object(guard, "RGB_LOCK", Path(tmp) / "rgb.lock"), \
             patch.object(guard, "root_ctl", return_value=subprocess.CompletedProcess([], 3)) as ctl:
            guard.suspend_openrgb(guard.VM)
            guard.request_openrgb_restore(guard.VM)
            self.assertFalse(guard.RGB_STATE.exists())
            ctl.assert_called_once_with("is-active", "--quiet", guard.RGB_UNIT, check=False)



if __name__ == "__main__":
    unittest.main()
