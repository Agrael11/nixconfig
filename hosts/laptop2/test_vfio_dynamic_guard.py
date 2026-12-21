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
             patch.object(guard, "device_nodes", return_value={}), \
             patch.object(guard, "holders", return_value=[(123, "game.exe", ["/dev/nvidia0"])]):
            with self.assertRaisesRegex(RuntimeError, r"game.exe \(PID 123\)"):
                guard.hook(PREPARE, VALID)

    def test_root_hook_allows_free_gpu(self):
        with patch.object(guard, "validate_hardware") as validate, \
             patch.object(guard, "device_nodes", return_value={}), \
             patch.object(guard, "holders", return_value=[]):
            guard.hook(PREPARE, VALID)
            validate.assert_called_once_with()

    def test_release_checks_host_driver_without_calling_libvirt(self):
        with patch.object(guard, "driver", side_effect=["nvidia", "snd_hda_intel"]), \
             patch.object(guard.subprocess, "run") as call, \
             patch.object(guard.syslog, "syslog") as log:
            guard.hook(["w11-vfio", "release", "end", "-"], VALID)
            call.assert_not_called()
            log.assert_not_called()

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
             patch.object(guard.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as call:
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


if __name__ == "__main__":
    unittest.main()
