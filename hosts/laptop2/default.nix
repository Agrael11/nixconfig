{ ... }: {
  imports = [
    ./hardware-modules.nix
    ./common-modules.nix
    ./cli-modules.nix
    ./gui-modules.nix
  ];

  networking.hostName = "Laptop2";
  system.stateVersion = "26.05";
}
