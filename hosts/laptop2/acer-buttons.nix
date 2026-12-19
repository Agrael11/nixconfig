{ pkgs, ... }:
let
  # Change this command to assign another application to the NitroSense key.
  nitroCommand = [ "${pkgs.mission-center}/bin/missioncenter" ];
  listener = button: args: {
    description = "Acer ${button} button";
    wantedBy = [ "graphical-session.target" ];
    partOf = [ "graphical-session.target" ];
    unitConfig.ConditionUser = "tachi";
    path = [ pkgs.power-profiles-daemon pkgs.libnotify pkgs.systemd ];
    serviceConfig = {
      ExecStart = "${pkgs.python3}/bin/python3 ${./acer-buttons.py} ${button} ${pkgs.lib.escapeShellArgs args}";
      Restart = "on-failure";
      RestartSec = 5;
    };
  };
in {
  services.acpid.enable = true;

  # Grant read access only to Acer's control interface, never the keyboard.
  services.udev.extraRules = ''
    ACTION=="add", SUBSYSTEM=="hidraw", KERNELS=="0018:1025:174B.*", RUN+="${pkgs.acl}/bin/setfacl -m u:tachi:r-- $devnode"
  '';

  systemd.user.services = {
    acer-mode = listener "mode" [];
    acer-nitrosense = listener "nitrosense" nitroCommand;
  };
}
