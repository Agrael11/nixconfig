{ config, lib, pkgs, ... }:
let
  prime = import ./prime-launcher.nix { inherit pkgs; };
  lutris = pkgs.lutris.override {
    extraLibraries = pkgs: [ pkgs.file ];
  };
in {
  options.nixconfig.gamingPrime.enable = lib.mkEnableOption
    "automatic launcher-specific GPU selection for dynamic Laptop2 VFIO";

  config = {
    # Graphical entertainment and gaming packages.
    environment.systemPackages = [
      (if config.nixconfig.gamingPrime.enable then prime.wrap lutris "lutris" else lutris)
    ] ++ (with pkgs; [
      _86box-with-roms
      moonlight-qt
      protonup-qt
      mangohud
      gamescope
    ]);

    services.flatpak.packages = [
      "net.retrodeck.retrodeck"
    ];

    programs.steam = {
      enable = true;
      package = lib.mkIf config.nixconfig.gamingPrime.enable (pkgs.steam.override {
        # Steam's FHS environment has its own profile. Apply the same preference
        # both before bubblewrap and inside it, so games inherit it as well.
        extraPreBwrapCmds = prime.profile;
        extraProfile = prime.profile;
      });
      remotePlay.openFirewall = true;
      dedicatedServer.openFirewall = true;
      localNetworkGameTransfers.openFirewall = true;
      extraCompatPackages = with pkgs; [
        proton-ge-bin
      ];
    };
  };
}
