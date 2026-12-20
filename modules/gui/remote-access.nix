{ inputs, pkgs, ... }:
let
  winappsPackages = inputs.winapps.packages.${pkgs.stdenv.hostPlatform.system};
in {
  environment.systemPackages = [
    pkgs.freerdp
    winappsPackages.winapps
    winappsPackages.winapps-launcher
  ];
}
