# Laptop2 – dynamic RTX 5060 passthrough (experimental)

The **VFIO-Dynamic** boot specialisation is separate from the normal NVIDIA
profile and the already working **VFIO-Test** static passthrough profile.
There is one initial reboot to select it; the goal is no further reboots
between native Linux gaming and the Windows guest.

Only the actual Laptop2 is configured. The AMD Radeon 780M (65:00.0, PCI
1002:1900) drives the desktop. RTX 5060 (01:00.0, 10de:2d19) and its HDMI
audio (01:00.1, 10de:22eb) initially use their native Linux drivers, not
boot-time VFIO. The stable AMD DRM device is resolved when Plasma starts.
The NVIDIA framebuffer is disabled. Ordinary applications, including Qt/GTK
desktop programs, use Mesa/AMD by default. Steam, Lutris, CurseForge,
DaVinci Resolve and Blender automatically set NVIDIA PRIME variables for
themselves and their child processes when
the RTX is bound to the Linux driver. Their launcher wrappers remove the
desktop's Mesa/Vulkan filters. When the RTX is not available, they use AMD
instead. The KWin and Plasma service drop-ins and managed Moonlight/FreeRDP
clients remain AMD-only. No individual Steam/Lutris/CurseForge game launch
options are required. The dynamic profile builds Blender with CUDA/OptiX
support; select OptiX or CUDA in Blender's Cycles preferences and select GPU
Compute for rendering. Resolve can use its CUDA GPU processing mode.
This may require a larger Nix build; the other boot profiles and hosts
keep the existing Blender package. Standalone games can use the profile's dynamic
`nvidia-offload <command>` wrapper.
Linux Sunshine does not autostart in this profile, but can be started
manually. The existing profiles keep their GPU settings; a protective hook
refuses RTX assignment from the normal NVIDIA-first boot, and checks that
VFIO-Test already owns both functions before allowing a passthrough VM start.

## One Windows installation, two graphics modes

The launchers select a mode for the existing `w11-vfio` domain only when it
is fully shut off. No second VM or qcow2 is created. The domain UUID,
virtual disk, firmware/NVRAM, TPM, NIC/MAC and QEMU guest-agent channel stay
unchanged. In virtual mode the two NVIDIA PCI functions are removed from
the persistent domain XML and a QXL adapter is added. No SPICE display server
is added. The original graphics and hostdev XML, including guest PCI
addresses, is retained in namespaced libvirt metadata and restored when
passthrough is selected. An original XML recovery copy is saved under
`~/.local/state/windows-vm-lifecycle/w11-vfio-original.xml` (or
`$XDG_STATE_HOME`). A managed-save state must be resumed and Windows shut
down before switching modes.

- Normal boot: use virtual GPU automatically; all Linux GPU use is unchanged.
- VFIO-Test: use RTX passthrough automatically; it is assigned at boot.
- VFIO-Dynamic: try RTX passthrough, ask if applications block it, or use the
  virtual GPU instead. The virtual choice does not close blocking apps. If
  apps were already closed before choosing virtual, restore them first.

Both WinApps and Moonlight share this selection. Virtual graphics are for
Office and RDP/WinApps; they do not supply NVIDIA CUDA/NVENC. Sunshine in
virtual mode requires a usable software encoder/display and is not
guaranteed to stream. A running guest retains its selected hardware until
it is shut down, so a second launcher never hot-switches the GPU beneath
an existing Windows session. To request virtual mode explicitly at the next
cold start, use `WINVM_GPU_MODE=virtual winapps windows`.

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
5. Launch a Linux game through Steam, Lutris or CurseForge normally. Verify
   it uses the RTX (applications can still override the GPU selection).
   Check that Plasma, Brave, Discord and Moonlight use AMD.
6. While the native game is open, try **Windows VM (Moonlight)** or a
   WinApps shortcut. The expected behavior is a KDE dialog naming visible
   applications holding the RTX. Choose Cancel, save/close the apps and
   Retry, **Use virtual GPU**, or **Force quit and restore after end** for
   known application groups. The virtual choice is the default in the menu.
   Steam, Discord, Brave, Lutris, CurseForge, Mission Center, Blender and Resolve
   are closed through their
   active user systemd units. The Plasma panel may briefly restart on AMD
   with NVIDIA device nodes masked only in its service namespace, because
   CUDA/NVML discovery can open RTX devices even when the panel renders with
   Mesa. The hardware statistics service temporarily skips its NVIDIA probe.
   The privileged hook stops the root OpenRGB server before detaching the
   RTX and restores it after release, only if it was active beforehand.
   Unknown apps, other users and the compositor are never force-closed.
   Unsaved files, running games and exact window state cannot be restored.
   A root hook repeats the device checks before libvirt detaches the GPU.
7. With no blockers, start Windows. Verify both functions are bound to
   vfio-pci and the guest still detects the RTX. Let the existing idle
   manager shut it down (or do a normal Windows shutdown).
8. Verify that both devices return to their native drivers, the closed
   launchers/applications reopen and the NVIDIA statistics return. The user
   manager restores its previous GPU environment. Run a Linux game again
   without reboot and repeat the cycle several times.

The restoration queue is independent of auto-shutdown ownership and is
stored in the user's runtime lifecycle directory. The idle manager restores
apps only once the domain is off and both native drivers are back. A cancelled
or failed boot also triggers recovery. Apps already reopened by the user
are not started twice. GPU selection happens at launcher start, so an
AMD-mode launcher opened while the guest owns the RTX must be closed and
reopened to use NVIDIA after return. GPU monitoring software can still open
NVIDIA devices directly even with Mesa rendering. Such handles remain
protected by the guard.

Libvirt owns the actual PCI unbind/reset/rebind transaction. The hook
requires both functions to be managed, verifies the PCI IDs, IOMMU group,
AMD driver, reset capability, connected display status and blocking
render/audio handles. It does not call libvirt recursively or force rebinds.
The user GUI's list is restricted by normal process permissions; the
privileged hook performs the authoritative second check. There remains a
small race between checking handles and the kernel transition, and an
idle NVIDIA driver can still refuse removal on some laptop firmware/driver
combinations. These limits require a real hardware test.

If the start remains blocked by Plasma, Xwayland, a GPU monitor or a Linux
streaming service, do not force close a protected desktop component to transfer
the GPU. The dialog only offers automatic closure for the groups above. Inspect `windows-vm-gpu-status`, `sudo journalctl -u libvirtd -b` and
the application error. If the GPU does not return after a completed shutdown,
check `virsh -c qemu:///system domstate w11-vfio` and the driver state first.
Never attempt manual reattachment while a guest still owns the device.
Only after confirming the guest is off, libvirt's normal
`nodedev-reattach pci_0000_01_00_0` and
`nodedev-reattach pci_0000_01_00_1` are possible recovery operations.
The old VFIO-Test or normal boot profile remains available if needed.

Run the guard tests with
`python3 -m unittest discover -s hosts/laptop2 -p test_vfio_dynamic_guard.py`.

Check the launcher environment with `bash modules/gui/test-prime-launcher.sh`.

The root OpenRGB recovery timer retries a requested restoration if the
native drivers are not ready immediately. The privileged hook does not
call the libvirt API from within libvirt.

Mode/guard tests:
`python3 -m unittest discover -s hosts/laptop2 -p 'test_vfio*.py'`.
