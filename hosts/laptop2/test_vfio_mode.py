import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

SPEC = importlib.util.spec_from_file_location("mode", Path(__file__).with_name("vfio-mode.py"))
mode = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mode)

XML = """<domain type="kvm">
  <name>w11-vfio</name><uuid>01010101-0202-0303-0404-050505050505</uuid>
  <memory unit="KiB">8388608</memory><vcpu>12</vcpu>
  <os><type arch="x86_64" machine="q35">hvm</type>
    <loader readonly="yes" type="pflash">/firmware.fd</loader>
    <nvram>/var/lib/libvirt/qemu/nvram/w11-vfio_VARS.fd</nvram>
  </os>
  <metadata><other:example xmlns:other="urn:other">preserve me</other:example></metadata>
  <devices>
    <disk type="file" device="disk"><source file="/var/lib/libvirt/images/w11-vfio.qcow2"/>
        <target dev="sda" bus="sata"/></disk>
    <interface type="network"><mac address="52:54:00:11:22:33"/><source network="default"/></interface>
    <channel type="unix"><target type="virtio" name="org.qemu.guest_agent.0"/></channel>
    <tpm model="tpm-crb"><backend type="emulator" version="2.0"/></tpm>
    <hostdev mode="subsystem" type="pci" managed="yes">
      <source><address domain="0x0000" bus="0x01" slot="0x00" function="0x0"/></source>
      <address type="pci" domain="0x0000" bus="0x05" slot="0x00" function="0x0"/>
    </hostdev>
    <hostdev mode="subsystem" type="pci" managed="yes">
      <source><address domain="0x0000" bus="0x01" slot="0x00" function="0x1"/></source>
      <address type="pci" domain="0x0000" bus="0x06" slot="0x00" function="0x0"/>
    </hostdev>
    <hostdev mode="subsystem" type="usb" managed="yes"><source><vendor id="0x1234"/></source></hostdev>
    <sound model="ich9"/><memballoon model="virtio"/>
  </devices>
</domain>"""


def remove_graphics(root):
    root = ET.fromstring(root)
    devs = root.find("devices")
    for node in list(devs):
        if mode.pci_source(node) in mode.EXPECTED or node.tag in ("video", "graphics"):
            devs.remove(node)
    metadata = root.find("metadata")
    if metadata is not None:
        stored = metadata.find(mode.TAG)
        if stored is not None:
            metadata.remove(stored)
    return ET.tostring(root, encoding="unicode")


class ModeTests(unittest.TestCase):
    def test_roundtrip_preserves_identity_disk_and_every_other_device(self):
        virtual = mode.change_mode(XML, "virtual")
        tree = ET.fromstring(virtual)
        self.assertEqual(tree.find("devices/video/model").get("type"), "qxl")
        self.assertIsNone(tree.find("devices/graphics"))
        self.assertFalse(any(mode.pci_source(node) in mode.EXPECTED for node in tree.find("devices")))
        self.assertIsNotNone(tree.find("metadata/" + mode.TAG))
        self.assertEqual(remove_graphics(virtual), remove_graphics(XML))
        self.assertEqual(mode.change_mode(virtual, "virtual"), virtual)
        restored = mode.change_mode(virtual, "passthrough")
        root = ET.fromstring(restored)
        self.assertIsNone(root.find("metadata/" + mode.TAG))
        self.assertIsNone(root.find("devices/video"))
        self.assertIsNone(root.find("devices/graphics"))
        original = ET.fromstring(XML)
        for node in mode.validated_pair(original.find("devices")):
            new = next(x for x in root.find("devices") if mode.pci_source(x) == mode.pci_source(node))
            self.assertEqual(ET.tostring(node).strip(), ET.tostring(new).strip())
        self.assertEqual(remove_graphics(restored), remove_graphics(XML))
        self.assertEqual(mode.change_mode(restored, "passthrough"), restored)

    def test_existing_video_and_graphics_are_restored_exactly(self):
        xml = XML.replace("</devices>", '<video><model type="none"/></video>'
                          '<graphics type="vnc" autoport="yes"/></devices>')
        restored = ET.fromstring(mode.change_mode(mode.change_mode(xml, "virtual"), "passthrough"))
        self.assertEqual(restored.find("devices/video/model").get("type"), "none")
        self.assertEqual(restored.find("devices/graphics").get("type"), "vnc")

    def test_refuse_wrong_domain_or_missing_gpu_configuration(self):
        for xml in (XML.replace("w11-vfio</name>", "other</name>"),
                    XML.replace('function="0x1"', 'function="0x2"'),
                    XML.replace('managed="yes"', 'managed="no"')):
            with self.assertRaises(RuntimeError):
                mode.change_mode(xml, "virtual")

    def test_refuse_active_or_managed_saved_domain(self):
        with patch.object(mode, "virsh", return_value="running") as command:
            with self.assertRaisesRegex(RuntimeError, "shut off"):
                mode.apply(mode.VM, "virtual")
            command.assert_called_once_with("domstate", mode.VM)
        with patch.object(mode, "virsh", side_effect=["shut off", XML, "Managed save: yes"]):
            with self.assertRaisesRegex(RuntimeError, "saved Windows"):
                mode.apply(mode.VM, "virtual")

    def test_redefine_same_domain_only_and_backup_original(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
            commands = []
            def virsh(*args):
                commands.append(args)
                if args[0] == "domstate":
                    return "shut off"
                if args[0] == "dumpxml":
                    return XML
                if args[0] == "dominfo":
                    return "Managed save: no"
                if args[0] == "define":
                    candidate = Path(args[1]).read_text()
                    self.assertEqual(remove_graphics(candidate), remove_graphics(XML))
                    self.assertIn("--validate", args)
                    return ""
                raise AssertionError(args)
            with patch.object(mode, "virsh", side_effect=virsh):
                mode.apply(mode.VM, "virtual")
            self.assertEqual([x[0] for x in commands], ["domstate", "dumpxml", "dominfo", "domstate", "define"])
            backup = Path(tmp) / "windows-vm-lifecycle/w11-vfio-original.xml"
            self.assertEqual(backup.read_text().strip(), XML.strip())
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
