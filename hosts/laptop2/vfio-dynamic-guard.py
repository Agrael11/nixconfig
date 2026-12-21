#!/usr/bin/env python3
"""Read-only preflight for Laptop2's libvirt-managed RTX 5060 PCI assignment."""

import html
import os
from pathlib import Path
import re
import stat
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
        return
    validate_assignment(found)
    validate_hardware()
    blockers = holders(device_nodes())
    if blockers:
        raise RuntimeError("NVIDIA GPU is in use; close these processes before starting the VM:\n"
                           + describe(blockers))


def preflight(vm, dialog):
    if vm != VM:
        return 0
    while True:
        validate_hardware()
        blockers = holders(device_nodes())
        if not blockers:
            return 0
        message = "Close these applications before transferring the RTX 5060 to Windows:\n" + describe(blockers)
        if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
            print(message, file=sys.stderr)
            return 1
        # No SIGTERM/SIGKILL: let the user save and close applications normally.
        # Escape process-controlled text before placing it in KDialog rich text.
        result = subprocess.run([dialog, "--title", "NVIDIA GPU is in use",
                                 "--warningcontinuecancel",
                                 "<qt>" + html.escape(message).replace("\n", "<br/>") + "</qt>",
                                 "--continue-label", "Retry", "--cancel-label", "Cancel"],
                                check=False)
        if result.returncode:
            return 1


def main(args):
    mode, *rest = args
    if mode == "preflight":
        return preflight(*rest)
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
    except (OSError, RuntimeError, ValueError, ET.ParseError) as exc:
        print(f"Laptop2 VFIO: {exc}", file=sys.stderr)
        sys.exit(1)
