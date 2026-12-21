#!/usr/bin/env python3
"""Guard and user-authorized application handoff for Laptop2 RTX passthrough."""

import contextlib
import fcntl
import html
import json
import os
from pathlib import Path
import re
import stat
import time
import subprocess
import sys
import syslog
import xml.etree.ElementTree as ET

GPU = "0000:01:00.0"
AUDIO = "0000:01:00.1"
IGPU = "0000:65:00.0"
EXPECTED = {GPU: ("0x10de", "0x2d19"), AUDIO: ("0x10de", "0x22eb"),
            IGPU: ("0x1002", "0x1900")}
PCI = Path("/sys/bus/pci/devices")
SYS = Path("/sys/class")
DEV = Path("/dev")
VM = "w11-vfio"
RGB_STATE = Path("/run/laptop2-vfio-openrgb.json")
RGB_LOCK = Path("/run/laptop2-vfio-openrgb.lock")
RGB_UNIT = "openrgb.service"
VIRTUAL_GPU = 42


def driver(bdf):
    link = PCI / bdf / "driver"
    return link.resolve(strict=True).name if link.is_symlink() else "unbound"


def validate_hardware():
    for bdf, ids in EXPECTED.items():
        path = PCI / bdf
        actual = ((path / "vendor").read_text().strip(),
                  (path / "device").read_text().strip())
        if actual != ids:
            raise RuntimeError(f"Unexpected PCI device at {bdf}: {actual}; refusing GPU transfer")
    members = {p.name for p in (PCI / GPU / "iommu_group" / "devices").iterdir()}
    if members != {GPU, AUDIO}:
        raise RuntimeError(f"GPU IOMMU group has unexpected members: {sorted(members)}")
    if driver(IGPU) != "amdgpu":
        raise RuntimeError("The AMD desktop GPU is not bound to amdgpu")
    if driver(GPU) != "nvidia" or driver(AUDIO) != "snd_hda_intel":
        raise RuntimeError(f"Expected host drivers nvidia/snd_hda_intel before transfer; "
                           f"found {driver(GPU)}/{driver(AUDIO)}. Check the VM and boot profile.")
    reset_methods = (PCI / GPU / "reset_method").read_text().split()
    if "flr" not in reset_methods:
        raise RuntimeError("No function-level reset reported for the RTX; refusing transfer")
    # Refuse even a disabled but physically attached external display.
    for connector in (SYS / "drm").glob("card*-*"):
        card = connector.name.split("-", 1)[0]
        if belongs_to(SYS / "drm" / card / "device", GPU):
            status = connector / "status"
            if status.exists() and status.read_text().strip() == "connected":
                raise RuntimeError(f"An NVIDIA display is connected ({connector.name}); disconnect it")


def belongs_to(path, bdf):
    try:
        return path.resolve(strict=True).is_relative_to((PCI / bdf).resolve(strict=True))
    except FileNotFoundError:
        return False


def device_nodes():
    # Match the PCI device, not cardN numbers (those can change on rebind).
    nodes = set(DEV.glob("nvidia*"))
    nodes.update((DEV / "nvidia-caps").glob("*"))
    for entry in (SYS / "drm").iterdir():
        if re.fullmatch(r"(card\d+|renderD\d+)", entry.name) and belongs_to(entry / "device", GPU):
            nodes.add(DEV / "dri" / entry.name)
    for entry in (SYS / "sound").glob("card[0-9]*"):
        if not re.fullmatch(r"card\d+", entry.name) or not belongs_to(entry / "device", AUDIO):
            continue
        card = entry.name[4:]
        # ALSA control-only handles (e.g. WirePlumber's mixer enumeration) do
        # not indicate audio streaming. Actual PCM/hw/midi handles do.
        for pattern in (f"pcmC{card}D*", f"hwC{card}D*", f"midiC{card}D*"):
            nodes.update((DEV / "snd").glob(pattern))
    result = {}
    for node in sorted(nodes):
        try:
            info = node.stat()
            if stat.S_ISCHR(info.st_mode):
                result[info.st_rdev] = str(node)
        except FileNotFoundError:
            pass
    return result


def holders(nodes, proc=Path("/proc")):
    """Find character-device FDs; root hook repeats the user-visible scan."""
    blockers = []
    for process in proc.iterdir():
        if not process.name.isdecimal() or int(process.name) == os.getpid():
            continue
        opened = set()
        try:
            for fd in (process / "fd").iterdir():
                try:
                    info = fd.stat()
                    if stat.S_ISCHR(info.st_mode) and info.st_rdev in nodes:
                        opened.add(nodes[info.st_rdev])
                except (FileNotFoundError, PermissionError, ProcessLookupError):
                    continue
            if opened:
                name = (process / "comm").read_text().strip()
                blockers.append((int(process.name), name, sorted(opened)))
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
    return sorted(blockers)


def describe(blockers):
    return "\n".join(f"{name} (PID {pid}): {', '.join(nodes)}" for pid, name, nodes in blockers)


def protected_hostdevs(xml):
    # The hook also covers a manual virt-manager start, or another domain
    # assigning either of these two functions. Leave unrelated guests alone.
    found = {}
    for hostdev in ET.fromstring(xml).findall("./devices/hostdev"):
        if hostdev.get("mode", "subsystem") != "subsystem" or hostdev.get("type") != "pci":
            continue
        address = hostdev.find("./source/address")
        if address is None:
            continue
        domain, bus, slot, function = (int(address.get(key, "0x0"), 0)
                                        for key in ("domain", "bus", "slot", "function"))
        bdf = f"{domain:04x}:{bus:02x}:{slot:02x}.{function:x}"
        if bdf in (GPU, AUDIO):
            if bdf in found:
                raise RuntimeError(f"Duplicate passthrough device {bdf}")
            found[bdf] = hostdev.get("managed") == "yes"
    return found


def validate_assignment(found):
    if found != {GPU: True, AUDIO: True}:
        raise RuntimeError("Both RTX 5060 and HDMI audio PCI devices must have managed='yes' "
                           "so libvirt returns them to Linux on shutdown")


def other_profile_hook(mode, args, xml):
    if len(args) < 3 or args[1:3] != ["prepare", "begin"]:
        return
    found = protected_hostdevs(xml)
    if not found:
        return
    if mode == "hook-normal":
        raise RuntimeError("The normal NVIDIA-first profile cannot safely transfer the RTX. "
                           "Boot VFIO-Dynamic or VFIO-Test first.")
    if (driver(GPU), driver(AUDIO)) != ("vfio-pci", "vfio-pci"):
        raise RuntimeError("VFIO-Test requires both RTX functions already bound to vfio-pci at boot")


def root_ctl(*args, check=True):
    return subprocess.run([str(SYSTEM_BIN / "systemctl"), "--system", *args],
                          check=check, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=30)


@contextlib.contextmanager
def rgb_lock():
    with RGB_LOCK.open("a+b") as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield


def suspend_openrgb(vm):
    # This is the one explicitly configured root service that probes the RTX.
    # Do not stop other system services or RGB instances on other profiles.
    if vm != VM:
        return
    with rgb_lock():
        previous = queue_load(RGB_STATE)
        active = root_ctl("is-active", "--quiet", RGB_UNIT, check=False).returncode
        if active not in (0, 3, 4):
            raise RuntimeError("Could not check the OpenRGB service")
        if previous or active == 0:
            queue_save(RGB_STATE, {"restore_requested": False})
            if active == 0:
                root_ctl("stop", RGB_UNIT)


def _restore_openrgb_locked():
    pending = queue_load(RGB_STATE)
    if not pending or not pending.get("restore_requested"):
        return
    if (driver(GPU), driver(AUDIO)) != ("nvidia", "snd_hda_intel"):
        return  # The root timer retries only AFTER release or failed prepare.
    root_ctl("start", RGB_UNIT)
    queue_save(RGB_STATE, {})


def request_openrgb_restore(vm):
    if vm != VM:
        return
    with rgb_lock():
        if queue_load(RGB_STATE):
            queue_save(RGB_STATE, {"restore_requested": True})
            _restore_openrgb_locked()


def recover_openrgb():
    with rgb_lock():
        _restore_openrgb_locked()


def hook(args, xml):
    if len(args) < 3 or args[1:3] not in [["prepare", "begin"], ["release", "end"]]:
        return
    found = protected_hostdevs(xml)
    if not found:
        return
    if args[1] == "release":
        # Libvirt has already released its resources. Do not manually detach,
        # rebind, reset, or call into libvirt here, including on failure paths.
        if (driver(GPU), driver(AUDIO)) != ("nvidia", "snd_hda_intel"):
            syslog.syslog(syslog.LOG_WARNING,
                          f"Laptop2 VFIO: inspect device reattachment: {driver(GPU)}/{driver(AUDIO)}")
        try:
            request_openrgb_restore(args[0])
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            syslog.syslog(syslog.LOG_WARNING, f"Laptop2 VFIO: OpenRGB recovery pending: {exc}")
        return
    validate_assignment(found)
    validate_hardware()
    try:
        suspend_openrgb(args[0])
        blockers = holders(device_nodes())
        if blockers:
            raise RuntimeError("NVIDIA GPU is in use; close these processes before starting the VM:\n"
                               + describe(blockers))
    except (OSError, RuntimeError, subprocess.SubprocessError):
        # If preparing this VM fails before libvirt takes the PCI devices,
        # undo the OpenRGB stop immediately (or let recovery retry).
        try:
            request_openrgb_restore(args[0])
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            syslog.syslog(syslog.LOG_WARNING, f"Laptop2 VFIO: OpenRGB recovery pending: {exc}")
        raise


# Only known, restartable desktop groups. Never signal arbitrary PIDs, KWin,
# system services, other users or a terminal containing unrelated processes.
APPS = {
    "steam": ("steam",),
    "discord": ("discord",),
    "brave": ("brave-browser", "brave"),
    "lutris": ("net.lutris.lutris", "lutris"),
    "curseforge": ("curseforge",),
    "blender": ("blender", "org.blender.blender"),
    "davinci-resolve": ("davinci-resolve", "resolve", "com.blackmagicdesign.resolve"),
    # Mission Center reads NVML even when its UI renders on the AMD GPU.
    "missioncenter": ("io.missioncenter.missioncenter", "missioncenter", "mission-center"),
}
SYSTEM_APPS = {
    "plasma": "plasma-plasmashell.service",
    "stats": "plasma-ksystemstats.service",
}
SYSTEM_BIN = Path("/run/current-system/sw/bin")
STATS_DROPIN = "95-windows-vm-gpu.conf"
PLASMA_DROPIN = "95-windows-vm-gpu.conf"
PLASMA_MASK = ("InaccessiblePaths=-/dev/nvidia0 -/dev/nvidiactl -/dev/nvidia-uvm "
               "-/dev/nvidia-uvm-tools -/dev/nvidia-modeset -/dev/nvidia-caps")
AMD_ENV = {
    "__NV_PRIME_RENDER_OFFLOAD": None,
    "__NV_PRIME_RENDER_OFFLOAD_PROVIDER": None,
    "__VK_LAYER_NV_optimus": None,
    "VK_DRIVER_FILES": None,
    "VK_ICD_FILENAMES": None,
    "__GLX_VENDOR_LIBRARY_NAME": "mesa",
    "__EGL_VENDOR_LIBRARY_FILENAMES": (
        "/run/opengl-driver/share/glvnd/egl_vendor.d/50_mesa.json:"
        "/run/opengl-driver-32/share/glvnd/egl_vendor.d/50_mesa.json"),
    "VK_LOADER_DRIVERS_DISABLE": "*nvidia*",
}


def app_group(unit):
    unit = unit.replace(r"\x2d", "-").lower()
    for group, names in APPS.items():
        for name in names:
            if re.fullmatch(r"app-" + re.escape(name) +
                            r"(?:@[^/]+|-[-a-z0-9]+)?\.(?:service|scope)", unit):
                return group
    return next((key for key, name in SYSTEM_APPS.items() if unit == name), None)


def systemctl(*args, check=True):
    return subprocess.run([str(SYSTEM_BIN / "systemctl"), "--user", *args],
                          check=check, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=45)


def active_units():
    output = systemctl("list-units", "--type=service", "--type=scope",
                       "--state=running", "--plain", "--no-legend", "--no-pager").stdout
    return {line.split()[0] for line in output.splitlines() if line.split()}


def pid_units(pid, proc=Path("/proc")):
    path = proc / str(pid)
    try:
        if path.stat().st_uid != os.getuid():
            return set()
        return {part for line in (path / "cgroup").read_text().splitlines()
                for part in line.split("/") if part.endswith((".service", ".scope"))}
    except (OSError, UnicodeError):
        return set()


def close_plan(blockers):
    active = active_units()
    own = pid_units(os.getpid())
    groups = {}
    unknown = []
    for pid, name, nodes in blockers:
        matches = {app_group(unit) for unit in pid_units(pid) & active} - {None}
        if len(matches) != 1:
            unknown.append(name)
            continue
        group = matches.pop()
        units = sorted(unit for unit in active if app_group(unit) == group)
        if own.intersection(units) or (group in APPS and not (SYSTEM_BIN / group).exists()):
            unknown.append(name)
            continue
        groups[group] = units
    return groups, unknown


def queue_load(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def queue_save(path, queue):
    if queue:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(queue))
        tmp.replace(path)
    else:
        path.unlink(missing_ok=True)


def stats_dropin():
    return (Path(os.environ["XDG_RUNTIME_DIR"]) / "systemd/user" /
            (SYSTEM_APPS["stats"] + ".d") / STATS_DROPIN)


def plasma_dropin():
    return (Path(os.environ["XDG_RUNTIME_DIR"]) / "systemd/user" /
            (SYSTEM_APPS["plasma"] + ".d") / PLASMA_DROPIN)


def close_groups(groups, path, smi_stub):
    queue = queue_load(path)
    # Stop/reconfigure hardware monitoring before restarting the desktop panel.
    for group in sorted(groups, key=lambda group: (group != "stats", group == "plasma")):
        units = groups[group]
        if group in queue:
            # Do not repeatedly restart a service that failed to release its
            # handles; leave the blocker visible for manual intervention.
            continue
        if group == "stats" and stats_dropin().exists():
            raise RuntimeError("Unexpected existing NVIDIA monitoring override; inspect " + str(stats_dropin()))
        if group == "plasma" and plasma_dropin().exists():
            raise RuntimeError("Unexpected existing Plasma GPU override; inspect " + str(plasma_dropin()))
        queue[group] = {"units": units}
        queue_save(path, queue)  # Write recovery information BEFORE changing anything.
        if group == "stats":
            dropin = stats_dropin()
            dropin.parent.mkdir(parents=True, exist_ok=True)
            dropin.write_text('[Service]\nEnvironment="PATH=' + smi_stub +
                              ':/run/current-system/sw/bin"\n')
            systemctl("daemon-reload")
            systemctl("restart", SYSTEM_APPS[group])
        elif group == "plasma":
            # Mesa rendering alone does not prevent CUDA/NVML enumeration.
            # Mask only NVIDIA character devices in the panel's namespace.
            dropin = plasma_dropin()
            dropin.parent.mkdir(parents=True, exist_ok=True)
            dropin.write_text("[Service]\n" + PLASMA_MASK + "\n")
            systemctl("daemon-reload")
            systemctl("restart", SYSTEM_APPS[group])
        else:
            systemctl("stop", *units)


def set_manager_env(values):
    unset = [key for key, value in values.items() if value is None]
    set_values = [f"{key}={value}" for key, value in values.items() if value is not None]
    if unset:
        systemctl("unset-environment", *unset)
    if set_values:
        systemctl("set-environment", *set_values)


def prefer_amd(path):
    # Newly launched KDE applications should also use AMD while the VM runs.
    # This only changes the user manager; existing processes keep their env.
    queue = queue_load(path)
    if "_environment" not in queue:
        previous = dict(line.split("=", 1) for line in
                        systemctl("show-environment").stdout.splitlines() if "=" in line)
        queue["_environment"] = {key: previous.get(key) for key in AMD_ENV}
        queue_save(path, queue)
    set_manager_env(AMD_ENV)


def restore(path):
    queue = queue_load(path)
    if not queue:
        return 0
    if (driver(GPU), driver(AUDIO)) != ("nvidia", "snd_hda_intel"):
        print("RTX drivers have not returned yet; will retry application restoration.", file=sys.stderr)
        return 1
    if "_environment" in queue:
        # Restore the original app defaults before starting any applications.
        set_manager_env(queue["_environment"])
        del queue["_environment"]
        queue_save(path, queue)
    for group, entry in list(queue.items()):
        try:
            if group == "stats":
                stats_dropin().unlink(missing_ok=True)
                systemctl("daemon-reload")
                systemctl("restart", SYSTEM_APPS[group])
            elif group == "plasma":
                plasma_dropin().unlink(missing_ok=True)
                systemctl("daemon-reload")
                systemctl("restart", SYSTEM_APPS[group])
            elif group in APPS:
                if not any(app_group(unit) == group for unit in active_units()):
                    # Stable original autostart units retain the user's settings.
                    stable = [u for u in entry["units"] if u.endswith("@autostart.service")
                              and app_group(u) == group]
                    if stable:
                        systemctl("start", *stable)
                    else:
                        # Transient scopes cannot be restarted. Launch a new
                        # independent user service, not a child of the idle timer.
                        subprocess.run([str(SYSTEM_BIN / "systemd-run"), "--user", "--collect",
                                        "--unit=app-" + group + "-vmrestore-" + str(time.monotonic_ns()),
                                        "--property=Type=exec", "--property=ExitType=cgroup",
                                        str(SYSTEM_BIN / group)], check=True, timeout=45)
            else:
                raise RuntimeError("Unknown application in GPU recovery queue: " + group)
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            print(f"Could not restore {group}: {exc}", file=sys.stderr)
            continue
        del queue[group]
        queue_save(path, queue)
    return int(bool(queue))


def preflight(vm, dialog, queue_path=None, smi_stub=""):
    if vm != VM:
        return 0
    path = Path(queue_path) if queue_path else None
    while True:
        try:
            validate_hardware()
            blockers = holders(device_nodes())
            problem = None
        except (RuntimeError, OSError) as exc:
            blockers = []
            problem = str(exc)
        if not blockers and problem is None:
            if path:
                prefer_amd(path)
            return 0
        message = ("RTX passthrough is unavailable: " + problem if problem else
                   "These applications are blocking RTX 5060 passthrough:\n" +
                   "\n".join(f"{name} (PID {pid})" for pid, name, _ in blockers))
        if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
            print(message, file=sys.stderr)
            return 1
        groups, unknown = close_plan(blockers) if path and blockers else ({}, [])
        if path:
            groups = {key: units for key, units in groups.items() if key not in queue_load(path)}
        if groups:
            message += ("\n\nForce quit: " + ", ".join(sorted(groups)) +
                        ". Unsaved data and running games can be lost. Apps, not their previous state, "
                        "will be reopened. Plasma panel may briefly restart.")
            if unknown:
                message += "\nClose manually for RTX: " + ", ".join(sorted(set(unknown)))
        message += "\n\nUse virtual GPU to keep Linux applications running (no RTX acceleration in Windows)."
        command = [dialog, "--title", "Windows VM graphics mode", "--menu",
                   "<qt>" + html.escape(message).replace("\n", "<br/>") + "</qt>"]
        # Default to the non-destructive choice; force quit needs an explicit
        # selection and still has the unsaved-data warning above.
        command += ["virtual", "Use virtual GPU"]
        if groups:
            command += ["force", "Force quit and restore after end"]
        command += ["retry", "Retry"]
        result = subprocess.run(command, check=False, stdout=subprocess.PIPE, text=True)
        if result.returncode:
            return 1
        choice = result.stdout.strip()
        if choice == "virtual":
            return VIRTUAL_GPU
        if choice == "force" and groups:
            prefer_amd(path)
            close_groups(groups, path, smi_stub)
            time.sleep(2)
        elif choice != "retry":
            return 1


def main(args):
    mode, *rest = args
    if mode == "preflight":
        return preflight(*rest)
    if mode == "restore":
        return restore(Path(rest[0]))
    if mode == "restore-openrgb":
        recover_openrgb()
        return 0
    if mode == "hook":
        # Other hook events, including reconnect, must never veto a running VM.
        if len(rest) >= 3 and rest[1:3] in [["prepare", "begin"], ["release", "end"]]:
            hook(rest, sys.stdin.read())
        return 0
    if mode in ("hook-normal", "hook-static"):
        if len(rest) >= 3 and rest[1:3] == ["prepare", "begin"]:
            other_profile_hook(mode, rest, sys.stdin.read())
        return 0
    if mode == "status":
        for bdf in EXPECTED:
            print(f"{bdf}: {driver(bdf)}")
        blockers = holders(device_nodes())
        print(describe(blockers) if blockers else "No visible NVIDIA device holders.")
        return 0
    raise ValueError(f"Unknown operation: {mode}")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, ET.ParseError) as exc:
        print(f"Laptop2 VFIO: {exc}", file=sys.stderr)
        sys.exit(1)
