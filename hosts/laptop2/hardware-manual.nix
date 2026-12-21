# Additional hardware settings and compatibility workarounds.
{ config, lib, pkgs, ... }: {

  boot = {
    initrd.kernelModules = ["usbhid" "joydev" "xpad" "videodev" "uvcvideo" "i2c-dev" "i2c-piix4" "vfio" "vfio_pci" "vfio_iommu_type1"] ++ [ "ntsync" "sg" ];
    consoleLogLevel = 3;
    
    # Keep a visible boot menu until first-boot hardware testing is complete.
    loader.timeout = 5;
    
    loader.grub = {
      efiSupport = true;
      device = "nodev";
      useOSProber = true;
      default = "saved";
      configurationLimit = 3;
    };
    loader.grub2-theme = {
      enable = true;
      theme = "stylish";
      footer = true;
      splashImage = ../../assets/background-stylish.jpg;
      customResolution = "1920x1080";  # Optional: Set a custom resolution
    };


  };

  fileSystems."/media/retro-shares" = {
    fsType = "cifs";
    device = "//192.168.1.3/moviestuff_2/ROMS"; 
    options = let
    automount_opts = "x-systemd.automount,x-systemd.idle-timeout=60,x-systemd.device-timeout=5s,x-systemd.mount-timeout=5s";
    in [
      "${automount_opts},credentials=/etc/nixos/secrets/retroshares,uid=1000,gid=1000,vers=3.0"
      "nofail"
    ];
  };

  fileSystems."/media/main-shares/F" = {
    fsType = "cifs";
    device = "//192.168.1.3/F/"; 
    options = let
    automount_opts = "x-systemd.automount,x-systemd.idle-timeout=60,x-systemd.device-timeout=5s,x-systemd.mount-timeout=5s";
    in [
      "${automount_opts},credentials=/etc/nixos/secrets/mainshares,uid=1000,gid=1000,vers=3.0"
      "nofail"
    ];
  };

  fileSystems."/media/main-shares/moviestuff" = {
    fsType = "cifs";
    device = "//192.168.1.3/moviestuff/"; 
    options = let
    automount_opts = "x-systemd.automount,x-systemd.idle-timeout=60,x-systemd.device-timeout=5s,x-systemd.mount-timeout=5s";
    in [
      "${automount_opts},credentials=/etc/nixos/secrets/mainshares,uid=1000,gid=1000,vers=3.0"
      "nofail"
    ];
  };

  fileSystems."/media/main-shares/moviestuff_2" = {
    fsType = "cifs";
    device = "//192.168.1.3/moviestuff_2/"; 
    options = let
    automount_opts = "x-systemd.automount,x-systemd.idle-timeout=60,x-systemd.device-timeout=5s,x-systemd.mount-timeout=5s";
    in [
      "${automount_opts},credentials=/etc/nixos/secrets/mainshares,uid=1000,gid=1000,vers=3.0"
      "nofail"
    ];
  };

  fileSystems."/media/main-shares/PS2" = {
    fsType = "cifs";
    device = "//192.168.1.3/PS2/"; 
    options = let
    automount_opts = "x-systemd.automount,x-systemd.idle-timeout=60,x-systemd.device-timeout=5s,x-systemd.mount-timeout=5s";
    in [
      "${automount_opts},credentials=/etc/nixos/secrets/mainshares,uid=1000,gid=1000,vers=3.0"
      "nofail"
    ];
  };

  fileSystems."/media/main-shares/Users" = {
    fsType = "cifs";
    device = "//192.168.1.3/Users/"; 
    options = let
    automount_opts = "x-systemd.automount,x-systemd.idle-timeout=60,x-systemd.device-timeout=5s,x-systemd.mount-timeout=5s";
    in [
      "${automount_opts},credentials=/etc/nixos/secrets/mainshares,uid=1000,gid=1000,vers=3.0"
      "nofail"
    ];
  };

    services.udev.extraRules = ''
      KERNEL=="sr0", GROUP="optical", MODE="0660"
      KERNEL=="sg*", GROUP="optical", MODE="0660"
    '';

  # The generated hardware baseline supplies DHCP defaults.
  # NetworkManager manages the MT7922 (wlp3s0) and Realtek (enp2s0).
  networking.networkmanager.enable = true;

  hardware.xone.enable = true;
  hardware.xpadneo.enable = true;
  boot.extraModprobeConfig = ''
    options bluetooth disable_ertm=1
  '';
  boot.supportedFilesystems = [ "ntfs" ];
  nixpkgs.config.allowUnfree = true;

  hardware.enableAllFirmware = true;
  
  hardware.nvidia.package = config.boot.kernelPackages.nvidiaPackages.stable;

  hardware.nvidia.modesetting.enable = true;
  hardware.nvidia.nvidiaPersistenced = true;
  hardware.nvidia.nvidiaSettings = true; 

  services.xserver.videoDrivers = [ "nvidia" ];
  
  hardware.bluetooth.enable = true;
  hardware.bluetooth.powerOnBoot = true;

  hardware.i2c.enable = true;
  hardware.graphics.enable = true;
  hardware.graphics.enable32Bit = true;
  hardware.nvidia.open = true; # RTX 50-series (Blackwell) requires open kernel modules.
  
  hardware.nvidia = {
    powerManagement.enable = true;
    powerManagement.finegrained = false; # NVIDIA is intentionally kept active.
  };
  
  hardware.nvidia.prime = {
    sync.enable = true; # Keep the original Laptop NVIDIA-first policy (X11 PRIME sync).
    # lspci reports 64:00.0 in hexadecimal; NixOS requires decimal.
    amdgpuBusId = "PCI:100:0:0";
    nvidiaBusId = "PCI:1:0:0";
  };

  boot.kernelPackages = pkgs.linuxPackages_latest;
  # Keep the regular and VFIO-Test settings; the dynamic profile turns fbdev off.
  boot.kernelParams = [ "quiet" "nvidia-drm.fbdev=${toString (config.hardware.nvidia.moduleParams.nvidia-drm.fbdev or 1)}" ];
  # Retain the existing USB/optical initrd support in addition to the detected baseline.
  boot.initrd.availableKernelModules = [ "usbhid" "usb_storage" "sr_mod" ];

  environment.sessionVariables = {
    __NV_PRIME_RENDER_OFFLOAD = "1";
    __GLX_VENDOR_LIBRARY_NAME = "nvidia";
    # Prefer NVIDIA for Vulkan applications even in the Wayland Plasma session.
    __VK_LAYER_NV_optimus = "NVIDIA_only";
  };

  boot.loader.grub.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;
  boot.plymouth.enable = true;
  boot.plymouth.theme = "breeze";
  boot.loader.grub.memtest86.enable = true;
}
