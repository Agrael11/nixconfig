# Experimental on-demand passthrough. Keep both existing boot profiles as recovery options.
{ lib, pkgs, ... }:
let
  guard = ./vfio-dynamic-guard.py;
  prime = import ../../modules/gui/prime-launcher.nix { inherit pkgs; };
  python = "${pkgs.python3}/bin/python3";
  # The stats service normally probes NVML through nvidia-smi dmon.
  # During passthrough, skip only that probe while retaining CPU/AMD sensors.
  smiStub = pkgs.writeShellScriptBin "nvidia-smi" "exit 1";
  mesaEgl = "/run/opengl-driver/share/glvnd/egl_vendor.d/50_mesa.json:/run/opengl-driver-32/share/glvnd/egl_vendor.d/50_mesa.json";
  mesaDropin = ''
    [Service]
    UnsetEnvironment=__NV_PRIME_RENDER_OFFLOAD __NV_PRIME_RENDER_OFFLOAD_PROVIDER __VK_LAYER_NV_optimus VK_DRIVER_FILES VK_ICD_FILENAMES
    Environment=__GLX_VENDOR_LIBRARY_NAME=mesa
    Environment=__EGL_VENDOR_LIBRARY_FILENAMES=${mesaEgl}
    Environment=VK_LOADER_DRIVERS_DISABLE=*nvidia*
  '';
  gpuPreflight = pkgs.writeShellScriptBin "windows-vm-gpu-preflight" ''
    unset __NV_PRIME_RENDER_OFFLOAD __NV_PRIME_RENDER_OFFLOAD_PROVIDER __VK_LAYER_NV_optimus VK_DRIVER_FILES VK_ICD_FILENAMES
    export __GLX_VENDOR_LIBRARY_NAME=mesa
    export __EGL_VENDOR_LIBRARY_FILENAMES=${mesaEgl}
    export VK_LOADER_DRIVERS_DISABLE='*nvidia*'
    exec ${python} ${guard} preflight "$1" ${pkgs.kdePackages.kdialog}/bin/kdialog "$2" ${smiStub}/bin
  '';
  gpuRestore = pkgs.writeShellScriptBin "windows-vm-gpu-restore" ''
    exec ${python} ${guard} restore "$1"
  '';
  gpuMode = pkgs.writeShellScriptBin "windows-vm-gpu-mode" ''
    exec ${python} ${./vfio-mode.py} "$@"
  '';
  rgbRecovery = pkgs.writeShellScript "laptop2-vfio-rgb-recovery" ''
    exec ${python} ${guard} restore-openrgb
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
  environment.systemPackages = [ gpuMode ];
  environment.etc."windows-vm-gpu-profile".text = lib.mkDefault "normal";
  specialisation.VFIO-Test.configuration.environment.etc."windows-vm-gpu-profile".text = lib.mkForce "static";

  # The normal NVIDIA-first session must not unexpectedly lose its GPU.
  # The old static profile is allowed only if VFIO already owns both functions.
  virtualisation.libvirtd.hooks.qemu."10-laptop2-vfio-guard" = lib.mkDefault normalHook;
  specialisation.VFIO-Test.configuration.virtualisation.libvirtd.hooks.qemu."10-laptop2-vfio-guard" = lib.mkForce staticHook;

  specialisation.VFIO-Dynamic.configuration = {
    environment.etc."windows-vm-gpu-profile".text = lib.mkForce "dynamic";
    # The eDP panel is on 65:00.0 (decimal PCI bus 101), not on the RTX.
    boot.initrd.kernelModules = [ "amdgpu" ];
    hardware.nvidia = {
      prime = {
        sync.enable = lib.mkForce false;
        amdgpuBusId = lib.mkForce "PCI:101:0:0";
        offload.enable = true;
        # Our dynamic offload command also clears the desktop's Mesa filters.
        offload.enableOffloadCmd = lib.mkForce false;
      };
      modesetting.enable = lib.mkForce true;
      # Avoid keeping a host framebuffer or persistence context on the RTX.
      moduleParams.nvidia-drm.fbdev = lib.mkForce 0;
      nvidiaPersistenced = lib.mkForce false;
      powerManagement.enable = lib.mkForce false;
      powerManagement.finegrained = lib.mkForce false;
    };

    environment.sessionVariables = {
      # Do not let ordinary Qt, GTK, browsers or shells acquire RTX device
      # handles. Game launchers override these defaults only in their children.
      __NV_PRIME_RENDER_OFFLOAD = lib.mkForce null;
      __GLX_VENDOR_LIBRARY_NAME = lib.mkForce "mesa";
      __EGL_VENDOR_LIBRARY_FILENAMES = lib.mkForce mesaEgl;
      VK_LOADER_DRIVERS_DISABLE = lib.mkForce "*nvidia*";
      __VK_LAYER_NV_optimus = lib.mkForce null;
      VK_ICD_FILENAMES = lib.mkForce null;
    };
    _module.args.extraExport = lib.mkForce "";
    nixconfig.gamingPrime.enable = true;

    # Prefer the iGPU for the lifetime of the Plasma session. Resolve the
    # stable by-path link to cardN: KWin's device list uses colon separators
    # and some versions have problems re-adding a GPU via a symlink.
    home-manager.users.tachi.home.file = (lib.genAttrs
      (map (unit: ".config/systemd/user/${unit}.d/90-laptop2-igpu.conf") [
        "plasma-kwin_wayland.service"
        "plasma-plasmashell.service"
        "plasma-kded6.service"
        "plasma-ksmserver.service"
      ])
      (_: { text = mesaDropin; })) // {
      ".config/plasma-workspace/env/10-laptop2-igpu.sh".text = ''
      if [ -e /dev/dri/by-path/pci-0000:65:00.0-card ]; then
        export KWIN_DRM_DEVICES="$(${pkgs.coreutils}/bin/readlink -f /dev/dri/by-path/pci-0000:65:00.0-card)"
      fi
      '';
    };

    # Don't hold an NVENC context merely because Linux has logged in.
    # Host Sunshine can still be started manually when the RTX is available.
    services.sunshine.autoStart = lib.mkForce false;

    environment.systemPackages = [ gpuPreflight gpuRestore gpuStatus prime.offload ];

    # release/end restores OpenRGB immediately. Retry if the driver returned
    # slowly or the first restart failed; never restart it while VFIO owns RTX.
    systemd.services.laptop2-vfio-rgb-recovery = {
      description = "Recover OpenRGB after a dynamic GPU session";
      unitConfig.ConditionPathExists = "/run/laptop2-vfio-openrgb.json";
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${rgbRecovery}";
      };
    };
    systemd.timers.laptop2-vfio-rgb-recovery = {
      wantedBy = [ "timers.target" ];
      timerConfig.OnCalendar = "minutely";
    };
    # prepare/begin runs before libvirt detaches host devices. Never call
    # virsh from the hook: libvirt itself is waiting for its completion.
    virtualisation.libvirtd.hooks.qemu."10-laptop2-vfio-guard" = lib.mkForce gpuHook;
  };
}
