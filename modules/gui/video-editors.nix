{ config, pkgs, ... }:
let
  prime = import ./prime-launcher.nix { inherit pkgs; };
  resolve = if config.nixconfig.gamingPrime.enable
    then prime.wrap pkgs.davinci-resolve "davinci-resolve"
    else pkgs.davinci-resolve;
in {
  environment.systemPackages = [ resolve ];
}
