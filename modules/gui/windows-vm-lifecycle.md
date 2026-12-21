# Local Windows VM: WinApps + Moonlight

The shared graphical configuration installs this on Desktop, Laptop and Laptop2.
It only manages a local libvirt domain when `~/.config/winapps/winapps.conf`
contains `WAFLAVOR="libvirt"` and the matching `VM_NAME` (for example `w11-vfio`).
Other WinApps backends keep their upstream behavior. No domain is created,
and the regular Moonlight client remains available for other hosts.

- Launch existing WinApps desktop shortcuts as usual. The activation redirects
  existing generated Nix-store launch paths to the current system wrapper.
- Open **Windows VM (Moonlight)** from the application menu to boot the domain,
  wait for Sunshine, and show the normal Moonlight library. Pair to the guest
  once and configure Windows Autologon and the Sunshine service inside the guest.
- For a direct game stream, use `moonlight-vm "Forza Horizon 3"` (the name must
  match the Sunshine application exactly). `WINVM_SUNSHINE_HOST` may override
  the automatically discovered IPv4 host address if the guest uses an unusual
  network configuration.
- End the stream and close the managed Moonlight window, or end a direct CLI
  stream; the VM stays on as long as a client is holding the shared lifetime
  lock. A detached Store game is not itself a tracked stream process.
- A VM automatically started by the manager receives a graceful shutdown
  request immediately when the last managed client exits, provided no other
  tracked clients are active. A two-second timer (with one-second accuracy)
  covers detached clients and recovery after the guest actually powers off.
  Opening another app just after the shutdown request may require a fresh boot.
  It prefers the QEMU guest agent and falls back to ACPI if the agent request
  fails and the VM is still running. Install the QEMU Guest Agent from the
  virtio-win ISO and add a UNIX socket channel named `org.qemu.guest_agent.0`
  in virt-manager for reliable guest shutdown. This is never a forced
  power-off. A manually started domain remains
  running. `windows-vm-keep` cancels automatic shutdown ownership for the current
  VM; it cannot reverse a shutdown request already sent to Windows.
- Save work before closing a client. The idle guard conservatively checks local
  Moonlight/FreeRDP processes, including clients launched outside the wrappers;
  it cannot track a client on another computer. Keep the VM running if sharing
  it with external clients or doing unattended work in Windows.
- The local RDP and console sessions can contend with each other on Windows.
  Close one before switching to the other, preferably letting the VM shut down
  and boot afresh if the console is locked. The manager does not force logoffs
  or unlock a Windows desktop.
- Logs: `journalctl --user -u windows-vm-idle.service`; timer status:
  `systemctl --user status windows-vm-idle.timer`.

Run the mocked lifecycle tests with
`python3 -m unittest discover -s modules/gui -p test_windows_vm_lifecycle.py`.
