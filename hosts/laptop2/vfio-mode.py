#!/usr/bin/env python3
"""Switch the one Windows domain between two offline graphics profiles."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

VM = "w11-vfio"
EXPECTED = {"0000:01:00.0", "0000:01:00.1"}
PROFILE_PATH = Path("/etc/windows-vm-gpu-profile")
NS = "urn:towa:windows-vm-gpu-profile:1"
TAG = f"{{{NS}}}gpu-profile"
ET.register_namespace("towa", NS)
ET.register_namespace("qemu", "http://libvirt.org/schemas/domain/qemu/1.0")


def pci_source(node):
    if node.tag != "hostdev" or node.get("type") != "pci":
        return None
    address = node.find("source/address")
    if address is None:
        return None
    domain, bus, slot, function = (int(address.get(key, "0x0"), 0)
                                   for key in ("domain", "bus", "slot", "function"))
    return f"{domain:04x}:{bus:02x}:{slot:02x}.{function:x}"


def validated_pair(nodes):
    pair = [node for node in nodes if pci_source(node) in EXPECTED]
    if len(pair) != 2 or {pci_source(node) for node in pair} != EXPECTED or any(
            node.get("managed") != "yes" or node.get("mode", "subsystem") != "subsystem"
            for node in pair):
        raise RuntimeError("The original RTX and audio devices must both be present with managed='yes'")
    return pair


def change_mode(xml, mode):
    if mode not in ("virtual", "passthrough"):
        raise ValueError(f"Unknown GPU mode: {mode}")
    root = ET.fromstring(xml)
    if root.tag != "domain" or root.findtext("name") != VM or not root.findtext("uuid"):
        raise RuntimeError("Refusing to edit a domain other than w11-vfio")
    devices = root.find("devices")
    if devices is None:
        raise RuntimeError("Domain has no devices")
    metadata = root.find("metadata")
    saved = metadata.find(TAG) if metadata is not None else None
    if saved is not None:
        if any(pci_source(node) in EXPECTED for node in devices):
            raise RuntimeError("Virtual profile metadata conflicts with actual RTX devices")
        stored = [ET.fromstring(item) for item in json.loads(saved.text or "[]")]
        validated_pair(stored)
        if any(node.tag not in ("video", "graphics", "hostdev") or
               (node.tag == "hostdev" and pci_source(node) not in EXPECTED) for node in stored):
            raise RuntimeError("Unexpected device in saved GPU profile")
        if mode == "virtual":
            return xml
        # Restore the original exact PCI addresses and original display setup.
        for node in list(devices):
            if node.tag in ("video", "graphics"):
                devices.remove(node)
        devices.extend(stored)
        metadata.remove(saved)
        if not len(metadata) and not metadata.attrib:
            root.remove(metadata)
    else:
        pair = validated_pair(devices)
        if mode == "passthrough":
            return xml
        originals = [node for node in devices if node in pair or node.tag in ("graphics", "video")]
        if metadata is None:
            metadata = ET.Element("metadata")
            # Insert before OS/devices; keep the rest of the domain intact.
            root.insert(list(root).index(root.find("uuid")) + 1, metadata)
        saved = ET.SubElement(metadata, TAG)
        saved.text = json.dumps([ET.tostring(node, encoding="unicode") for node in originals])
        for node in originals:
            devices.remove(node)
        # Software-rendered QXL for RDP/office. No SPICE or other display
        # server: Windows remains headless and is accessed through RDP.
        devices.append(ET.fromstring(
            '<video><model type="qxl" ram="65536" vram="65536" vgamem="16384" '
            'heads="1" primary="yes"/></video>'))
    return ET.tostring(root, encoding="unicode")


def virsh(*args):
    return subprocess.check_output(
        [os.environ.get("WINVM_VIRSH", "/run/current-system/sw/bin/virsh"),
         "--connect", "qemu:///system", *args], text=True,
        env={**os.environ, "LC_ALL": "C"}, stderr=subprocess.PIPE, timeout=30
    ).strip()


def apply(vm, mode):
    if vm != VM:
        raise RuntimeError("Only w11-vfio supports these profiles")
    if virsh("domstate", vm) != "shut off":
        raise RuntimeError("GPU mode can only be changed when Windows is completely shut off")
    xml = virsh("dumpxml", "--inactive", vm)
    new = change_mode(xml, mode)
    if new == xml:
        return
    if any(line.startswith("Managed save:") and line.split(":", 1)[1].strip() == "yes"
           for line in virsh("dominfo", vm).splitlines()):
        raise RuntimeError("Resume and shut down the saved Windows session before changing GPU modes")
    # Keep an original persistent XML recovery copy before the first change.
    backup_dir = Path(os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")) / "windows-vm-lifecycle"
    backup_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    backup = backup_dir / "w11-vfio-original.xml"
    try:
        with backup.open("x") as fd:
            os.fchmod(fd.fileno(), 0o600)
            fd.write(xml + "\n")
    except FileExistsError:
        pass
    with tempfile.NamedTemporaryFile(mode="w", suffix=".xml") as fd:
        fd.write(new)
        fd.flush()
        if virsh("domstate", vm) != "shut off":
            raise RuntimeError("Windows started while selecting GPU mode; refusing to redefine it")
        # No undefine, no new domain, and no disk, TPM or NVRAM changes.
        virsh("define", fd.name, "--validate")
    print(f"{vm}: selected {mode} graphics profile", flush=True)


def main(args):
    command, *args = args
    if command == "capability":
        profile = PROFILE_PATH.read_text().strip()
        if profile not in ("normal", "static", "dynamic"):
            raise RuntimeError("Unknown Laptop2 boot profile")
        print(profile)
    elif command == "set":
        apply(*args)
    else:
        raise ValueError(f"Unknown GPU mode command: {command}")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, ET.ParseError) as exc:
        print(f"Windows VM graphics mode: {getattr(exc, 'stderr', None) or exc}", file=sys.stderr)
        sys.exit(1)
