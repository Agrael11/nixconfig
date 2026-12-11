{ pkgs, ... }: {
  programs.obs-studio = {
    enable = true;
    plugins = with pkgs.obs-studio-plugins; [
      obs-pipewire-audio-capture # Capture individual application audio.
      obs-move-transition # Animate sources between scenes.
      obs-source-record # Record individual sources separately.
      advanced-scene-switcher # Automate scenes and other OBS actions.
    ];
  };
}
