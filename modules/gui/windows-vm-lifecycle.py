#!/usr/bin/env python3
"""One local libvirt VM lifecycle shared by WinApps and Moonlight."""

import contextlib
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time

VIRSH = os.environ.get("WINVM_VIRSH", "/run/current-system/sw/bin/virsh")
BOOT_SECONDS = 180
GPU_PREFLIGHT = Path("/run/current-system/sw/bin/windows-vm-gpu-preflight")
GPU_RESTORE = Path("/run/current-system/sw/bin/windows-vm-gpu-restore")
GPU_MODE = Path("/run/current-system/sw/bin/windows-vm-gpu-mode")
VIRTUAL_GPU = 42


def client_environment(dynamic):
    env = {**os.environ, "WINAPPS_VM_MANAGED": "1"}
    if dynamic:
        for name in ("__NV_PRIME_RENDER_OFFLOAD", "__NV_PRIME_RENDER_OFFLOAD_PROVIDER",
                     "__VK_LAYER_NV_optimus", "VK_DRIVER_FILES", "VK_ICD_FILENAMES"):
            env.pop(name, None)
        env.update(__GLX_VENDOR_LIBRARY_NAME="mesa",
                   __EGL_VENDOR_LIBRARY_FILENAMES=(
                       "/run/opengl-driver/share/glvnd/egl_vendor.d/50_mesa.json:"
                       "/run/opengl-driver-32/share/glvnd/egl_vendor.d/50_mesa.json"),
                   VK_LOADER_DRIVERS_DISABLE="*nvidia*")
    return env


def config():
    # Match the ordinary WinApps assignments without evaluating shell code or
    # collecting credentials. Non-libvirt configurations remain upstream-owned.
    values = {}
    path = Path.home() / ".config/winapps/winapps.conf"
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        return None
    for line in lines:
        match = re.match(r"^\s*(WAFLAVOR|VM_NAME|RDP_IP|RDP_PORT)=(.*)$", line)
        if match:
            tokens = shlex.split(match[2], comments=True)
            if len(tokens) == 1:
                values[match[1]] = tokens[0]
    if values.get("WAFLAVOR") != "libvirt":
        return None
    name = values.get("VM_NAME", "RDPWindows")
    if not name or name.startswith("-"):
        raise ValueError("Invalid VM_NAME in winapps.conf")
    return name, values.get("RDP_IP", ""), int(values.get("RDP_PORT") or "3389")


def virsh(*args, timeout=30, capture_stderr=False):
    return subprocess.check_output(
        [VIRSH, "--connect", "qemu:///system", *args], text=True,
        timeout=timeout, env={**os.environ, "LC_ALL": "C"},
        stderr=subprocess.PIPE if capture_stderr else None,
    ).strip()


@contextlib.contextmanager
def lock(path, flags):
    with path.open("a+b") as fd:
        fcntl.flock(fd, flags)
        yield fd.fileno()


class Lifecycle:
    def __init__(self, vm):
        self.vm = vm
        runtime = Path(os.environ["XDG_RUNTIME_DIR"])
        key = hashlib.sha256(vm.encode()).hexdigest()[:20]
        self.directory = runtime / "windows-vm-lifecycle" / key
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.state_path = self.directory / "state.json"
        self.restore_path = self.directory / "gpu-restore.json"
        self.mutex = self.directory / "state.lock"
        self.activity = self.directory / "activity.lock"

    def state(self):
        try:
            return json.loads(self.state_path.read_text())
        except FileNotFoundError:
            return None

    def save(self, data):
        if data is None:
            self.state_path.unlink(missing_ok=True)
            return
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(self.state_path)

    def restore_apps(self):
        if not self.restore_path.exists():
            return
        if not GPU_RESTORE.is_file():
            raise RuntimeError("GPU application recovery pending; restore helper missing")
        if subprocess.run([str(GPU_RESTORE), str(self.restore_path)], check=False).returncode:
            raise RuntimeError("GPU application recovery pending; will retry after shutdown")

    def prepare_gpu(self):
        # The offline modes are unique to Laptop2's w11-vfio domain. Other
        # hosts and domains retain their existing launcher behavior.
        mode_supported = GPU_MODE.is_file() and self.vm == "w11-vfio"
        mode = "passthrough"
        if mode_supported:
            profile = subprocess.check_output([str(GPU_MODE), "capability"],
                                              text=True, timeout=10).strip()
            if profile not in ("normal", "static", "dynamic"):
                raise RuntimeError("Unknown Laptop2 GPU boot profile")
            if profile == "normal" or os.environ.get("WINVM_GPU_MODE") == "virtual":
                mode = "virtual"
            elif profile == "dynamic" and not GPU_PREFLIGHT.is_file():
                raise RuntimeError("Missing dynamic GPU preflight helper")
        else:
            profile = None

        if mode != "virtual" and GPU_PREFLIGHT.is_file() and profile != "static":
            result = subprocess.run([str(GPU_PREFLIGHT), self.vm,
                                     str(self.restore_path)], check=False)
            if result.returncode == VIRTUAL_GPU and mode_supported:
                mode = "virtual"
            elif result.returncode:
                raise RuntimeError("GPU transfer cancelled or unavailable; run windows-vm-gpu-status")
        if mode_supported:
            if mode == "virtual":
                # A user can choose virtual GPU even after approving closure of
                # some blockers; restore them before starting this GPU-less VM.
                self.restore_apps()
            subprocess.run([str(GPU_MODE), "set", self.vm, mode], check=True)

    def domain_state(self):
        return virsh("domstate", self.vm)

    def domain_id(self):
        return virsh("domid", self.vm)

    def start(self):
        with lock(self.mutex, fcntl.LOCK_EX):
            record = self.state()
            state = self.domain_state()
            if record and (state == "shut off" or record["id"] != self.domain_id()):
                self.save(None)
                record = None
            if state == "in shutdown" or (record and record.get("shutdown_requested")):
                deadline = time.monotonic() + BOOT_SECONDS
                while state != "shut off":
                    if time.monotonic() >= deadline:
                        raise RuntimeError("VM is still shutting down; check Windows for an unsaved-work prompt")
                    time.sleep(2)
                    state = self.domain_state()
            if state == "shut off":
                self.save(None)
                self.restore_apps()
                try:
                    self.prepare_gpu()
                    virsh("start", self.vm, timeout=BOOT_SECONDS, capture_stderr=True)
                except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                    try:
                        if self.domain_state() == "shut off":
                            self.restore_apps()
                    except (OSError, RuntimeError, subprocess.SubprocessError) as restore_error:
                        print(f"{self.vm}: {restore_error}", file=sys.stderr)
                    if isinstance(exc, subprocess.CalledProcessError):
                        raise RuntimeError(f"Could not start {self.vm}: {exc.stderr or exc}") from exc
                    raise
                # Only a VM started by this manager is eligible for auto-shutdown.
                self.save({"id": self.domain_id()})
            elif state == "paused":
                virsh("resume", self.vm)
            elif state != "running":
                raise RuntimeError(f"VM {self.vm} is {state}; inspect it in virt-manager")

    def idle(self, *, nonblocking=False):
        flags = fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0)
        with lock(self.mutex, flags):
            record = self.state()
            if not record and not self.restore_path.exists():
                return
            if self.domain_state() == "shut off":
                self.save(None)
                self.restore_apps()
                return
            if not record:
                return
            if self.domain_id() != record["id"]:
                self.save(None)
                return
            if record.get("shutdown_requested"):
                return  # Do not repeatedly request shutdown, and never force power off.
            try:
                with lock(self.activity, fcntl.LOCK_EX | fcntl.LOCK_NB):
                    if unmanaged_clients_active() or self.domain_state() != "running":
                        return
                    print(f"{self.vm}: Requesting graceful shutdown via QEMU guest agent.", flush=True)
                    try:
                        virsh("shutdown", self.vm, "--mode", "agent")
                    except subprocess.CalledProcessError:
                        # Hosts without an installed/connected agent still
                        # support normal ACPI shutdown. Do not fall back on
                        # a timeout: an agent request might already be in progress.
                        if self.domain_state() == "running":
                            print(f"{self.vm}: Guest agent shutdown failed; trying ACPI.", flush=True)
                            virsh("shutdown", self.vm, "--mode", "acpi")
                    record.pop("idle_since", None)  # Migrate state from older versions.
                    record["shutdown_requested"] = True
                    self.save(record)
            except BlockingIOError:
                return  # Another managed client is still active.

    def keep(self):
        with lock(self.mutex, fcntl.LOCK_EX):
            self.save(None)


def unmanaged_clients_active():
    # Conservatively keep the VM alive for any local FreeRDP/Moonlight process,
    # including a stream opened in the ordinary client or an old shortcut.
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit() or proc.name == str(os.getpid()):
            continue
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            comm = (proc / "comm").read_text().strip().lower()
            if ("freerdp" in comm or comm.startswith("moonlight") or
                    ("winapps" in comm and "winapps-launch" not in comm)):
                return True
            # Scripts in the Nix store can appear under bash's process name.
            if comm in ("bash", "sh", ".winapps-wrappe"):
                args = (proc / "cmdline").read_bytes().split(b"\0")[:3]
                if any(re.search(rb"/bin/\.?winapps(?:-wrapped|-unmanaged|-setup(?:-wrapped)?)?$", a) for a in args):
                    return True
        except (OSError, UnicodeError):
            pass
    return False


def guest_addresses(vm, configured):
    if configured:
        yield configured
    for source in ("lease", "agent", "arp"):
        try:
            response = virsh("domifaddr", vm, "--source", source, timeout=5)
        except (subprocess.SubprocessError, OSError):
            continue
        for token in response.split():
            if "/" not in token:
                continue
            try:
                ip = ipaddress.ip_interface(token).ip
            except ValueError:
                continue
            if ip.version == 4 and not ip.is_loopback and not ip.is_link_local:
                yield str(ip)


def wait_for_port(vm, configured, port):
    deadline = time.monotonic() + BOOT_SECONDS
    while time.monotonic() < deadline:
        seen = set()
        for host in guest_addresses(vm, configured):
            if host in seen:
                continue
            seen.add(host)
            if time.monotonic() >= deadline:
                break
            try:
                with socket.create_connection((host, port), timeout=2):
                    return host
            except OSError:
                pass
        time.sleep(2)
    raise RuntimeError(f"VM {vm} did not become reachable on TCP port {port}")


def launch(mode, command, args):
    settings = config()
    if mode == "winapps" and (not settings or not args or args[0] in
                              ("help", "-h", "--help", "killrdp", "cleanrdp")):
        return subprocess.call([command, *args])
    if not settings:
        raise RuntimeError("Set WAFLAVOR=libvirt and VM_NAME in ~/.config/winapps/winapps.conf first")
    vm, rdp_host, rdp_port = settings
    manager = Lifecycle(vm)
    # Both launchers use one shared lifetime lock; the idle worker needs its
    # exclusive counterpart. Pass the FD to the child to survive wrapper exit.
    try:
        with lock(manager.activity, fcntl.LOCK_SH) as fd:
            manager.start()
            if mode == "winapps":
                wait_for_port(vm, rdp_host, rdp_port)
                argv = [command, *args]
            else:
                host = wait_for_port(vm, os.environ.get("WINVM_SUNSHINE_HOST", ""), 47989)
                # With no app name, open the usual Moonlight library. An explicit
                # app uses Moonlight's stream CLI and exits when streaming ends.
                argv = [command, "stream", host, " ".join(args)] if args else [command]
            return subprocess.call(argv, pass_fds=(fd,), env=client_environment(GPU_PREFLIGHT.is_file()))
    finally:
        # Release our activity lease first. If another client still holds one,
        # or a launch is in progress, the periodic worker will check again.
        try:
            manager.idle(nonblocking=True)
        except BlockingIOError:
            pass
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
            print(f"{vm}: Idle shutdown check failed; will retry: {exc}", file=sys.stderr)


def migrate_shortcuts():
    # WinApps' Nix installer historically generates absolute store paths.
    # Redirect only its generated Exec lines and simple launch scripts to the
    # stable system executable; retain icons, arguments, modes and other apps.
    old = r"/nix/store/[^/\s]+-winapps-[^/\s]+/bin/winapps"
    stable = "/run/current-system/sw/bin/winapps"
    for folder, pattern, prefix in (
        (Path.home() / ".local/share/applications", "*.desktop", r"^Exec="),
        (Path.home() / ".local/bin", "*", r"^"),
    ):
        for path in folder.glob(pattern):
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 128 * 1024:
                continue
            try:
                content = path.read_text()
            except (OSError, UnicodeError):
                continue
            if prefix == "^" and not content.startswith("#!/"):
                continue
            new = re.sub(prefix + r'("?)' + old + r'\1(?=\s|$)',
                         lambda m: ("Exec=" if prefix == r"^Exec=" else "") + stable,
                         content, flags=re.MULTILINE)
            if new != content:
                # Preserve permissions and avoid leaving a partial launcher if
                # activation is interrupted midway through the migration.
                tmp = None
                try:
                    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as fd:
                        tmp = Path(fd.name)
                        fd.write(new)
                    tmp.chmod(path.stat().st_mode & 0o777)
                    tmp.replace(path)
                except OSError as exc:
                    print(f"Could not update WinApps shortcut {path}: {exc}", file=sys.stderr)
                finally:
                    if tmp is not None:
                        tmp.unlink(missing_ok=True)


def main():
    mode, *args = sys.argv[1:]
    if mode in ("winapps", "moonlight"):
        # Auto-pause is disabled only for managed WinApps calls, at package level.
        command, *args = args
        return launch(mode, command, args)
    if mode == "migrate":
        migrate_shortcuts()
        return 0
    settings = config()
    if not settings:
        return 0
    manager = Lifecycle(settings[0])
    if mode == "idle":
        manager.idle()
    elif mode == "keep":
        manager.keep()
    else:
        raise ValueError(f"Unknown lifecycle operation: {mode}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"Windows VM: {exc}", file=sys.stderr)
        if len(sys.argv) > 1 and sys.argv[1] in ("winapps", "moonlight") and shutil.which("notify-send"):
            subprocess.run(["notify-send", "Windows VM", str(exc)], check=False)
        sys.exit(1)
