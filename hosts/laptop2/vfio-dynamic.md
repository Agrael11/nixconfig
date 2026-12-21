# Laptop2 – dynamic RTX 5060 passthrough (experimental)

The **VFIO-Dynamic** boot specialisation is separate from the normal NVIDIA
profile and the already working **VFIO-Test** static passthrough profile.
There is one initial reboot to select it; the goal is no further reboots
between native Linux gaming and the Windows guest.

Only the actual Laptop2 is configured. The AMD Radeon 780M (65:00.0, PCI
1002:1900) drives the desktop. RTX 5060 (01:00.0, 10de:2d19) and its HDMI
audio (01:00.1, 10de:22eb) initially use their native Linux drivers, not
boot-time VFIO. The stable AMD DRM device is resolved when Plasma starts.
Global NVIDIA-forcing variables and the NVIDIA framebuffer are disabled.
Linux Sunshine does not autostart in this profile, but can be started
manually. The existing profiles keep their GPU settings; a protective hook
refuses RTX assignment from the normal NVIDIA-first boot, and checks that
VFIO-Test already owns both functions before allowing a passthrough VM start.

## First boot and validation

1. Save your work and shut down the Windows guest gracefully.
2. Pull the repository and build for boot as usual (e.g.
   `./update.sh --shutdown --impure`), then select **VFIO-Dynamic** in GRUB.
   Do not live-switch from the static VFIO profile: its kernel parameters
   and loaded modules are different.
3. In Plasma, run `windows-vm-gpu-status` and `lspci -nnk -s 01:00`.
   Confirm the RTX is bound to nvidia and HDMI audio to snd_hda_intel.
   `nvidia-smi` should report the RTX. AMD should drive the internal display.
4. Check `virsh -c qemu:///system dumpxml w11-vfio`: both of the RTX's PCI
   hostdev entries must have `managed='yes'`. Virt-manager normally sets
   this; do not remove or re-add either device unnecessarily.
5. Start a Linux game using NVIDIA PRIME offload, e.g.
   `nvidia-offload <application>`; in Steam use `nvidia-offload %command%`
   as the game's launch options. Verify the game uses the RTX.
6. While the native game is open, try **Windows VM (Moonlight)** or a
   WinApps shortcut. The expected behavior is a KDE dialog naming visible
   applications holding the RTX. Choose Cancel or save/close those apps
   and Retry. A root libvirt hook checks the same devices immediately
   before a VM start, including starts from virt-manager, so another user's
   holders are also checked. This does not kill applications, unload GPU
   modules, modify the VM XML, or forcibly remove a connected display.
7. With no blockers, start Windows. Verify both functions are bound to
   vfio-pci and the guest still detects the RTX. Let the existing idle
   manager shut it down (or do a normal Windows shutdown).
8. Verify that both devices return to their native drivers and run a Linux
   offloaded game again without reboot. Repeat the cycle several times.

Libvirt owns the actual PCI unbind/reset/rebind transaction. The hook
requires both functions to be managed, verifies the PCI IDs, IOMMU group,
AMD driver, reset capability, connected display status and blocking
render/audio handles. It does not call libvirt recursively or force rebinds.
The user GUI's list is restricted by normal process permissions; the
privileged hook performs the authoritative second check. There remains a
small race between checking handles and the kernel transition, and an
idle NVIDIA driver can still refuse removal on some laptop firmware/driver
combinations. These limits require a real hardware test.

If the start is blocked by Plasma, Xwayland, a GPU monitor or a Linux
streaming service, do not force close a desktop component to transfer the
GPU. Inspect `windows-vm-gpu-status`, `sudo journalctl -u libvirtd -b` and
the application error. If the GPU does not return after a completed shutdown,
check `virsh -c qemu:///system domstate w11-vfio` and the driver state first.
Never attempt manual reattachment while a guest still owns the device.
Only after confirming the guest is off, libvirt's normal
`nodedev-reattach pci_0000_01_00_0` and
`nodedev-reattach pci_0000_01_00_1` are possible recovery operations.
The old VFIO-Test or normal boot profile remains available if needed.

Run the guard tests with
`python3 -m unittest discover -s hosts/laptop2 -p test_vfio_dynamic_guard.py`.
