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
      # The upstream v5.3 ROM tag differs from the hash in nixpkgs.
      (_86box-with-roms.overrideAttrs (old: {
        passthru = old.passthru // {
          roms = fetchFromGitHub {
            owner = "86Box";
            repo = "roms";
            rev = "18e67a370bc4c4631519d144bf5270fd82846b87";
            hash = "sha256-eYphGHZ9WAOFvG1iFXePhIN5Bqf6gGi9BY4vJehNpL4=";
          };
        };
      }))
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
