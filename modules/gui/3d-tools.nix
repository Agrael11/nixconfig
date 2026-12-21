{ config, pkgs, ... }:
let
  prime = import ./prime-launcher.nix { inherit pkgs; };
  # The default Blender build need not include Cycles CUDA/OptiX. Enable it
  # only on Laptop2's dynamic GPU profile, without changing the other hosts.
  blender = if config.nixconfig.gamingPrime.enable
    then prime.wrap (pkgs.blender.override { cudaSupport = true; }) "blender"
    else pkgs.blender;
in {
  environment.systemPackages = [ blender ];
}
