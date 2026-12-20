# Boot-only GPU passthrough test; ordinary Laptop2 boots keep the existing NVIDIA setup.
{ lib, ... }: {
  specialisation.VFIO-Test.configuration = {
    # IOMMU group 15 contains exactly the RTX 5060 and its HDMI audio function.
    # IOMMU and interrupt remapping have already been verified on this host.
    boot.kernelParams = [ "vfio-pci.ids=10de:2d19,10de:22eb" ];
    # VFIO modules are already loaded in the host's initrd.
    boot.initrd.kernelModules = [ "amdgpu" ];
    boot.blacklistedKernelModules = [
      "nouveau"
      "nvidia"
      "nvidia_drm"
      "nvidia_modeset"
      "nvidia_uvm"
      "nvidiafb"
    ];
    boot.extraModprobeConfig = ''
      softdep snd_hda_intel pre: vfio-pci
    '';

    # The internal eDP panel is wired to the AMD iGPU.
    services.xserver.videoDrivers = lib.mkForce [ "amdgpu" ];
    hardware.nvidia = {
      prime.sync.enable = lib.mkForce false;
      modesetting.enable = lib.mkForce false;
      nvidiaPersistenced = lib.mkForce false;
      nvidiaSettings = lib.mkForce false;
      powerManagement.enable = lib.mkForce false;
    };

    # Do not force NVIDIA for applications or the separate Gamescope sessions.
    environment.sessionVariables = {
      __NV_PRIME_RENDER_OFFLOAD = lib.mkForce null;
      __GLX_VENDOR_LIBRARY_NAME = lib.mkForce null;
      __VK_LAYER_NV_optimus = lib.mkForce null;
      VK_ICD_FILENAMES = lib.mkForce null;
    };
    _module.args.extraExport = lib.mkForce "";

    # The shared virtualization module enables libvirt, virt-manager and swtpm.
    # OVMF firmware is provided by QEMU in NixOS 26.05.
    # This profile does not define domains or change existing VirtualBox VM data.
    virtualisation.libvirtd.enable = true;
    virtualisation.libvirtd.qemu.swtpm.enable = true;
  };
}
