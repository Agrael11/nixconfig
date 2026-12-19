{ osConfig, ... }:
let
  # On Laptop2 the Wi-Fi password becomes available only after wallet unlock.
  # Keep offline startup possible if no connection appears within 20 seconds.
  steamExec = if osConfig.networking.hostName == "Laptop2"
    then ''/bin/sh -c "nm-online -q -t 20; exec steam -pipewire"''
    else "steam -pipewire";
in {
  nixconfig.mutable = map (entry: {
    kind = "ini"; path = ".config/autostart/${entry.name}.desktop";
    values."Desktop Entry" = {
      Type = "Application"; Name = entry.label; Exec = entry.exec; Icon = entry.name;
      Hidden = "false"; "X-GNOME-Autostart-enabled" = "true";
    };
  }) [ { name = "steam"; label = "Steam"; exec = steamExec; }
    { name = "discord"; label = "Discord"; exec = "discord"; } ] ++ [
    { kind = "ini"; path = ".config/autostart/lunarclient.desktop";
      values."Desktop Entry" = { Type = "Application"; Hidden = "true"; "X-GNOME-Autostart-enabled" = "false"; }; }
  ];
}
