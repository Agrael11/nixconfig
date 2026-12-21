{ lib, ... }: {
  imports = [
    ./hardware-modules.nix
    ./common-modules.nix
    ./cli-modules.nix
    ./gui-modules.nix
    ./vfio-test.nix
    ./vfio-dynamic.nix
  ];

  # Preserve the normal NVIDIA gamescope preference, but let a boot specialisation override it.
  _module.args.extraExport = lib.mkDefault "VK_ICD_FILENAMES=/run/opengl-driver/share/vulkan/icd.d/nvidia_icd.json";

  networking.hostName = "Laptop2";
  system.stateVersion = "26.05";
}
