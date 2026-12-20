{ config, lib, pkgs, ... }: {
  virtualisation.virtualbox.host.enable = true;
  virtualisation.virtualbox.host.enableExtensionPack = true;
  virtualisation.virtualbox.host.addNetworkInterface = true;
  virtualisation.libvirtd.enable = true;
  virtualisation.libvirtd.qemu.swtpm.enable = lib.mkDefault true;
  virtualisation.libvirtd.qemu.vhostUserPackages = with pkgs; [ virtiofsd ];

  # Ensure the default NAT network is available before starting guests.
  systemd.services.libvirt-default-network = {
    description = "Enable and start the default libvirt network";
    wantedBy = [ "multi-user.target" ];
    requires = [ "libvirtd.service" ];
    after = [ "libvirtd.service" ];
    before = [ "libvirt-guests.service" ];
    path = [ config.virtualisation.libvirtd.package pkgs.gnugrep ];
    serviceConfig.Type = "oneshot";
    script = ''
      virsh --connect qemu:///system net-autostart default
      active_networks="$(virsh --connect qemu:///system net-list --name)"
      if ! printf '%s\n' "$active_networks" | grep -Fxq default; then
        virsh --connect qemu:///system net-start default
      fi
    '';
  };

  users.extraGroups.vboxusers.members = [ "tachi" ];
}
