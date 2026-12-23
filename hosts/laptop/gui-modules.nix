{ pkgs, ... }: {
  imports = [
    ./home.nix
    ../../modules/overrides/retroarch.nix
    ../../modules/overrides/application-packages.nix
    ../../modules/gui/session.nix
    ../../modules/gui/system-tools.nix
    ../../modules/gui/browsers.nix
    ../../modules/gui/text-editors.nix
    ../../modules/gui/file-transfer.nix
    ../../modules/gui/downloads.nix
    ../../modules/gui/communication.nix
    ../../modules/gui/media-players.nix
    ../../modules/gui/video-editors.nix
    ../../modules/gui/video-recording.nix
    ../../modules/gui/disc-tools.nix
    ../../modules/gui/image-editors.nix
    ../../modules/gui/3d-tools.nix
    ../../modules/gui/office.nix
    ../../modules/gui/audio.nix
    ../../modules/gui/compatibility.nix
    ../../modules/gui/development.nix
    ../../modules/gui/remote-access.nix
    ../../modules/gui/virtualisation.nix
    ../../modules/gui/games.nix
    ../../modules/gui/game-sessions.nix
    ../../modules/gui/curseforge.nix
    ../../modules/gui/sddm-astronaut-theme.nix
    ../../modules/gui/services/sunshine.nix
    ../../modules/gui/services/teamviewer.nix
    ../../modules/gui/services/rustdesk.nix
  ];

  # Apply the NVIDIA workaround only to OBS on this host.
  programs.obs-studio.package = pkgs.symlinkJoin {
    name = "obs-studio-nvidia";
    paths = [ pkgs.obs-studio ];
    nativeBuildInputs = [ pkgs.makeWrapper ];
    postBuild = ''
      wrapProgram "$out/bin/obs" --set __NV_DISABLE_EXPLICIT_SYNC 1
    '';
    inherit (pkgs.obs-studio) meta;
  };
}
