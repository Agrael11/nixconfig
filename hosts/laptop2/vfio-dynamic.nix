# Experimental on-demand passthrough. Keep both existing boot profiles as recovery options.
{ lib, pkgs, ... }:
let
  guard = ./vfio-dynamic-guard.py;
  python = "${pkgs.python3}/bin/python3";
  gpuPreflight = pkgs.writeShellScriptBin "windows-vm-gpu-preflight" ''
    exec ${python} ${guard} preflight "$1" ${pkgs.kdePackages.kdialog}/bin/kdialog
  '';
  gpuStatus = pkgs.writeShellScriptBin "windows-vm-gpu-status" ''
    exec ${python} ${guard} status
  '';
  gpuHook = pkgs.writeShellScript "laptop2-vfio-guard" ''
    exec ${python} ${guard} hook "$@"
  '';
  normalHook = pkgs.writeShellScript "laptop2-vfio-normal-guard" ''
    exec ${python} ${guard} hook-normal "$@"
  '';
  staticHook = pkgs.writeShellScript "laptop2-vfio-static-guard" ''
    exec ${python} ${guard} hook-static "$@"
  '';
in {
  # The normal NVIDIA-first session must not unexpectedly lose its GPU.
  # The old static profile is allowed only if VFIO already owns both functions.
  virtualisation.libvirtd.hooks.qemu."10-laptop2-vfio-guard" = lib.mkDefault normalHook;
  specialisation.VFIO-Test.configuration.virtualisation.libvirtd.hooks.qemu."10-laptop2-vfio-guard" = lib.mkForce staticHook;

  specialisation.VFIO-Dynamic.configuration = {
    # The eDP panel is on 65:00.0 (decimal PCI bus 101), not on the RTX.
    boot.initrd.kernelModules = [ "amdgpu" ];
    hardware.nvidia = {
      prime = {
        sync.enable = lib.mkForce false;
        amdgpuBusId = lib.mkForce "PCI:101:0:0";
        offload.enable = true;
        offload.enableOffloadCmd = true;
      };
      modesetting.enable = lib.mkForce true;
      # Avoid keeping a host framebuffer or persistence context on the RTX.
      moduleParams.nvidia-drm.fbdev = lib.mkForce 0;
      nvidiaPersistenced = lib.mkForce false;
      powerManagement.enable = lib.mkForce false;
      powerManagement.finegrained = lib.mkForce false;
    };

    environment.sessionVariables = {
      __NV_PRIME_RENDER_OFFLOAD = lib.mkForce null;
      __GLX_VENDOR_LIBRARY_NAME = lib.mkForce null;
      __VK_LAYER_NV_optimus = lib.mkForce null;
      VK_ICD_FILENAMES = lib.mkForce null;
    };
    _module.args.extraExport = lib.mkForce "";

    # Prefer the iGPU for the lifetime of the Plasma session. Resolve the
    # stable by-path link to cardN: KWin's device list uses colon separators
    # and some versions have problems re-adding a GPU via a symlink.
    home-manager.users.tachi.home.file.".config/plasma-workspace/env/10-laptop2-igpu.sh".text = ''
      if [ -e /dev/dri/by-path/pci-0000:65:00.0-card ]; then
        export KWIN_DRM_DEVICES="$(${pkgs.coreutils}/bin/readlink -f /dev/dri/by-path/pci-0000:65:00.0-card)"
      fi
    '';

    # Don't hold an NVENC context merely because Linux has logged in.
    # Host Sunshine can still be started manually when the RTX is available.
    services.sunshine.autoStart = lib.mkForce false;

    environment.systemPackages = [ gpuPreflight gpuStatus ];
    # prepare/begin runs before libvirt detaches host devices. Never call
    # virsh from the hook: libvirt itself is waiting for its completion.
    virtualisation.libvirtd.hooks.qemu."10-laptop2-vfio-guard" = lib.mkForce gpuHook;
  };
}
