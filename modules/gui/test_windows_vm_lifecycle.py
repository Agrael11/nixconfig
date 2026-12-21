import fcntl
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).with_name('windows-vm-lifecycle.py')
SPEC = importlib.util.spec_from_file_location('lifecycle', MODULE)
vm = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(vm)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {'XDG_RUNTIME_DIR': self.tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.manager = vm.Lifecycle('test-vm')
        self.current_state = 'shut off'
        self.current_id = '-'
        self.actions = []
        self.agent_available = True
        self.clock = 100.0
        self.fake = patch.object(vm, 'virsh', side_effect=self.virsh)
        self.fake.start()
        self.addCleanup(self.fake.stop)
        self.client = patch.object(vm, 'unmanaged_clients_active', return_value=False)
        self.clients = self.client.start()
        self.addCleanup(self.client.stop)
        self.time = patch.object(vm.time, 'monotonic', side_effect=lambda: self.clock)
        self.time.start()
        self.addCleanup(self.time.stop)

    def virsh(self, action, name, *args, **kwargs):
        self.assertEqual(name, 'test-vm')
        if action == 'domstate':
            return self.current_state
        if action == 'domid':
            return self.current_id
        self.actions.append((action, *args))
        if action == 'start':
            self.current_state = 'running'
            self.current_id = '5'
        elif action == 'resume':
            self.current_state = 'running'
        elif action == 'shutdown' and args == ('--mode', 'agent') and not self.agent_available:
            raise subprocess.CalledProcessError(1, ['virsh', action, name, *args])
        return ''

    def test_only_one_start_and_shutdown_after_last_lease(self):
        with vm.lock(self.manager.activity, fcntl.LOCK_SH):
            self.manager.start()
            with vm.lock(self.manager.activity, fcntl.LOCK_SH):
                self.manager.start()
                self.manager.idle()
                self.clock += 100
                self.manager.idle()
            self.manager.idle()
        self.assertEqual(self.actions, [('start',)])
        self.manager.idle()  # No grace period after the last lease.
        self.manager.idle()
        self.assertEqual(self.actions, [('start',), ('shutdown', '--mode', 'agent')])
        self.assertTrue(self.manager.state()['shutdown_requested'])
        self.current_state = 'shut off'
        self.manager.idle()
        self.assertIsNone(self.manager.state())

    def test_guest_agent_unavailable_falls_back_to_acpi_once(self):
        self.agent_available = False
        self.manager.start()
        self.manager.idle()
        self.manager.idle()
        self.assertEqual(self.actions, [
            ('start',), ('shutdown', '--mode', 'agent'), ('shutdown', '--mode', 'acpi'),
        ])
        self.assertTrue(self.manager.state()['shutdown_requested'])

    def test_dynamic_gpu_guard_cancel_leaves_vm_off(self):
        guard = Path(self.tmp.name) / "preflight"
        guard.touch()
        with patch.object(vm, "GPU_PREFLIGHT", guard), \
             patch.object(vm.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as run:
            with self.assertRaisesRegex(RuntimeError, "GPU transfer cancelled"):
                self.manager.start()
            run.assert_called_once_with([str(guard), "test-vm", str(self.manager.restore_path)], check=False)
        self.assertEqual(self.actions, [])
        self.assertIsNone(self.manager.state())

    def test_dynamic_gpu_guard_success_starts_vm(self):
        guard = Path(self.tmp.name) / "preflight"
        guard.touch()
        with patch.object(vm, "GPU_PREFLIGHT", guard), \
             patch.object(vm.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            self.manager.start()
            self.manager.start()  # A second managed app must not try to detach the GPU.
            run.assert_called_once_with([str(guard), "test-vm", str(self.manager.restore_path)], check=False)
        self.assertEqual(self.actions, [('start',)])

    def test_laptop2_virtual_fallback_does_not_keep_apps_closed(self):
        manager = vm.Lifecycle("w11-vfio")
        mode = Path(self.tmp.name) / "mode"
        guard = Path(self.tmp.name) / "preflight"
        mode.touch()
        guard.touch()
        with patch.object(vm, "GPU_MODE", mode), patch.object(vm, "GPU_PREFLIGHT", guard), \
             patch.object(vm.subprocess, "check_output", return_value="dynamic"), \
             patch.object(vm.subprocess, "run", side_effect=[
                 subprocess.CompletedProcess([], vm.VIRTUAL_GPU), subprocess.CompletedProcess([], 0)
             ]) as run, patch.object(manager, "restore_apps") as restore:
            manager.prepare_gpu()
            restore.assert_called_once_with()
            self.assertEqual(run.call_args_list[0].args[0], [str(guard), "w11-vfio", str(manager.restore_path)])
            self.assertEqual(run.call_args_list[1].args[0], [str(mode), "set", "w11-vfio", "virtual"])

    def test_laptop2_static_and_normal_profiles_select_expected_mode(self):
        manager = vm.Lifecycle("w11-vfio")
        mode = Path(self.tmp.name) / "mode"
        mode.touch()
        for profile, expected in (("normal", "virtual"), ("static", "passthrough")):
            with patch.object(vm, "GPU_MODE", mode), \
                 patch.object(vm.subprocess, "check_output", return_value=profile), \
                 patch.object(vm.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
                manager.prepare_gpu()
                run.assert_called_once_with([str(mode), "set", "w11-vfio", expected], check=True)


    def test_recover_after_cancel_even_without_vm_ownership(self):
        guard = Path(self.tmp.name) / "preflight"
        guard.touch()
        restore = Path(self.tmp.name) / "restore"
        restore.touch()
        def run(argv, **kwargs):
            if argv[0] == str(guard):
                self.manager.restore_path.write_text("{}")
                return subprocess.CompletedProcess(argv, 1)
            self.assertEqual(argv, [str(restore), str(self.manager.restore_path)])
            self.manager.restore_path.unlink()
            return subprocess.CompletedProcess(argv, 0)
        with patch.object(vm, "GPU_PREFLIGHT", guard), \
             patch.object(vm, "GPU_RESTORE", restore), \
             patch.object(vm.subprocess, "run", side_effect=run) as call:
            with self.assertRaisesRegex(RuntimeError, "GPU transfer cancelled"):
                self.manager.start()
            self.assertEqual(call.call_count, 2)
        self.assertFalse(self.manager.restore_path.exists())
        self.assertEqual(self.actions, [])

    def test_restore_only_after_actual_poweroff_even_if_unowned(self):
        self.manager.restore_path.write_text("{}")
        self.current_state = "running"
        with patch.object(self.manager, "restore_apps") as restore:
            self.manager.idle()
            restore.assert_not_called()
            self.current_state = "shut off"
            self.manager.idle()
            restore.assert_called_once_with()

    def test_dynamic_client_does_not_inherit_the_nvidia_defaults(self):
        with patch.dict(os.environ, {"__NV_PRIME_RENDER_OFFLOAD": "1",
                                     "__GLX_VENDOR_LIBRARY_NAME": "nvidia",
                                     "VK_ICD_FILENAMES": "nvidia_icd.json"}):
            env = vm.client_environment(True)
            self.assertEqual(env["__GLX_VENDOR_LIBRARY_NAME"], "mesa")
            self.assertEqual(env["VK_LOADER_DRIVERS_DISABLE"], "*nvidia*")
            self.assertNotIn("__NV_PRIME_RENDER_OFFLOAD", env)
            self.assertNotIn("VK_ICD_FILENAMES", env)
            self.assertEqual(vm.client_environment(False)["__GLX_VENDOR_LIBRARY_NAME"], "nvidia")

    def test_manual_boot_not_adopted(self):
        self.current_state = 'running'
        self.current_id = '4'
        self.manager.start()
        self.manager.idle()
        self.clock += 300
        self.manager.idle()
        self.assertEqual(self.actions, [])

    def test_external_client_blocks_shutdown_until_it_exits(self):
        self.manager.start()
        self.clients.return_value = True
        self.manager.idle()
        self.clock += 100
        self.manager.idle()
        self.assertEqual(self.actions, [('start',)])
        self.clients.return_value = False
        self.manager.idle()
        self.assertEqual(self.actions[-1], ('shutdown', '--mode', 'agent'))

    def test_keep_and_manual_restart(self):
        self.manager.start()
        self.manager.keep()
        self.manager.idle()
        self.clock += 100
        self.manager.idle()
        self.assertEqual(self.actions, [('start',)])
        self.current_state = 'shut off'
        self.current_id = '-'
        self.manager.start()
        self.current_id = '7'
        self.manager.idle()
        self.assertIsNone(self.manager.state())

    def test_config_ignores_credentials_and_nonlibvirt(self):
        path = Path(self.tmp.name) / '.config/winapps/winapps.conf'
        path.parent.mkdir(parents=True)
        with patch.object(Path, 'home', return_value=Path(self.tmp.name)):
            path.write_text('WAFLAVOR="libvirt"\nVM_NAME="some vm" # user\nRDP_IP=""\nRDP_PASS="unterminated\n')
            self.assertEqual(vm.config(), ('some vm', '', 3389))
            path.write_text('WAFLAVOR="manual"\nVM_NAME="some vm"\n')
            self.assertIsNone(vm.config())

    def test_moonlight_direct_and_winapps_share_vm(self):
        self.clients.return_value = True  # A separate client keeps the VM alive.
        with patch.object(vm, 'config', return_value=('test-vm', '', 3389)), \
             patch.object(vm, 'wait_for_port', return_value='192.168.122.240') as wait, \
             patch.object(vm.subprocess, 'call', return_value=0) as call:
            self.assertEqual(vm.launch('moonlight', '/bin/moonlight', ['Forza Horizon 3']), 0)
            self.assertEqual(call.call_args.args[0], ['/bin/moonlight', 'stream', '192.168.122.240', 'Forza Horizon 3'])
            self.assertEqual(wait.call_args.args[-1], 47989)
            self.assertTrue(call.call_args.kwargs['pass_fds'])
            self.assertEqual(vm.launch('winapps', '/bin/winapps', ['windows']), 0)
            self.assertEqual(call.call_args.args[0], ['/bin/winapps', 'windows'])
            self.assertEqual(call.call_args.kwargs['env']['WINAPPS_VM_MANAGED'], '1')
            self.assertEqual(wait.call_args.args[-1], 3389)
        self.assertEqual(self.actions, [('start',)])

    def test_final_managed_client_exit_requests_immediate_shutdown(self):
        for mode, args in [('winapps', ['windows']), ('moonlight', ['Desktop'])]:
            with self.subTest(mode=mode):
                self.current_state = 'shut off'
                self.current_id = '-'
                self.actions.clear()
                with patch.object(vm, 'config', return_value=('test-vm', '', 3389)), \
                     patch.object(vm, 'wait_for_port', return_value='192.168.122.240'), \
                     patch.object(vm.subprocess, 'call', return_value=0):
                    self.assertEqual(vm.launch(mode, '/bin/client', args), 0)
                self.assertEqual(self.actions, [('start',), ('shutdown', '--mode', 'agent')])

    def test_launch_exit_does_not_shutdown_with_another_lease(self):
        with patch.object(vm, 'config', return_value=('test-vm', '', 3389)), \
             patch.object(vm, 'wait_for_port', return_value='192.168.122.240'), \
             patch.object(vm.subprocess, 'call', return_value=0):
            with vm.lock(self.manager.activity, fcntl.LOCK_SH):
                vm.launch('winapps', '/bin/winapps', ['windows'])
                self.assertEqual(self.actions, [('start',)])
        self.manager.idle()
        self.assertEqual(self.actions, [('start',), ('shutdown', '--mode', 'agent')])

    def test_nonblocking_idle_does_not_wait_for_start_mutex(self):
        self.manager.start()
        with vm.lock(self.manager.mutex, fcntl.LOCK_EX):
            with self.assertRaises(BlockingIOError):
                self.manager.idle(nonblocking=True)
        self.assertEqual(self.actions, [('start',)])
        self.manager.idle()
        self.assertEqual(self.actions, [('start',), ('shutdown', '--mode', 'agent')])

    def test_nonlibvirt_winapps_passthrough(self):
        with patch.object(vm, 'config', return_value=None), \
             patch.object(vm.subprocess, 'call', return_value=0) as call:
            self.assertEqual(vm.launch('winapps', '/bin/winapps', ['windows']), 0)
            call.assert_called_once_with(['/bin/winapps', 'windows'])
        self.assertEqual(self.actions, [])

    def test_shortcut_migration(self):
        path = Path(self.tmp.name) / '.local/share/applications/forza.desktop'
        path.parent.mkdir(parents=True)
        path.write_text('[Desktop Entry]\nExec=/nix/store/abc-winapps-0-unstable/bin/winapps windows %F\nIcon=unchanged\n')
        with patch.object(Path, 'home', return_value=Path(self.tmp.name)):
            vm.migrate_shortcuts()
        self.assertIn('Exec=/run/current-system/sw/bin/winapps windows %F', path.read_text())
        self.assertIn('Icon=unchanged', path.read_text())


if __name__ == '__main__':
    unittest.main()
