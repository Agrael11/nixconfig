{ ... }: {
  imports = [ ./common.nix ];
  nixconfig = {
    host = "laptop";
    monitorScreen = 0;
    gpuSensors = [ "gpu/gpu0" "gpu/gpu1" ];
    # Runtime KSystemStats numbering is not established by lspci.
    # Replace these neutral labels with AMD/NVIDIA after the first boot.
    gpuSensorLabels = { "gpu/gpu0" = "GPU 0"; "gpu/gpu1" = "GPU 1"; };
    mangohudFontSize = 12;
    fpsLimit = "60+120+0";
  };
  programs.plasma.kscreenlocker.lockOnResume = true;
  programs.plasma.powerdevil = {
    AC = { powerButtonAction = "sleep"; whenLaptopLidClosed = "sleep";
      inhibitLidActionWhenExternalMonitorConnected = false; };
    battery = { powerButtonAction = "sleep"; whenLaptopLidClosed = "sleep";
      inhibitLidActionWhenExternalMonitorConnected = false; };
    lowBattery = { powerButtonAction = "sleep"; whenLaptopLidClosed = "sleep";
      inhibitLidActionWhenExternalMonitorConnected = false; };
  };
  programs.plasma.configFile."kcminputrc"."Libinput/1739/53220/SYNA1B92:01 06CB:CFE4 Touchpad" = {
    DisableWhileTyping = false;
    Enabled = true;
  };
}
