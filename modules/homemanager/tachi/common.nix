{ config, lib, pkgs, ... }: {
  imports = [
    ./plasma.nix ./appearance.nix ./shortcuts.nix ./power.nix
    ./locale-xdg.nix ./development.nix ./gaming.nix
    ./applications.nix ./autostart.nix ./wallpaper.nix ./migration.nix
    ./preserve-unset.nix
  ];
  home.username = "tachi";
  home.homeDirectory = "/home/tachi";
  # First HM compatibility baseline; unrelated to NixOS system.stateVersion.
  home.stateVersion = "26.05";
  xdg.enable = true;
  home.packages = [ pkgs.alsa-utils pkgs.fluidsynth pkgs.soundfont-fluid ];
  services.fluidsynth = {
    enable = true;
    soundService = "pipewire-pulse";
  };
  # Use local ALSA MIDI without the default TCP command server.
  systemd.user.services.fluidsynth.Service = {
    ExecStart = lib.mkForce (toString (pkgs.writeShellScript "fluidsynth-local" ''
      # Keep stdin open so FluidSynth stays alive without --server.
      exec ${lib.getExe pkgs.fluidsynth} -a pulseaudio -m alsa_seq ${config.services.fluidsynth.soundFont} < <(${pkgs.coreutils}/bin/sleep infinity)
    ''));
    Restart = "on-failure";
  };
  # System documentation/fonts remain NixOS-owned. No user font preferences
  # were approved, and the repository deliberately disables documentation.
  manual = { html.enable = false; json.enable = false; manpages.enable = false; };
  programs.man.enable = false;
  fonts.fontconfig.enable = false;
  programs.plasma = {
    enable = true;
    overrideConfig = false;
    immutableByDefault = false;
    input.keyboard.numlockOnStartup = "on";
  };
}
