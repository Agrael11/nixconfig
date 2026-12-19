{ inputs, ... }: {
  imports = [
    ./hardware-generated.nix
    ./hardware-manual.nix
    ./acer-buttons.nix
    inputs.grub2-themes.nixosModules.default
  ];
}
