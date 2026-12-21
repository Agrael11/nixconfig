{ config, pkgs, ... }:

let
  curseforge-src = pkgs.fetchurl {
    name = "CurseForge.AppImage";
    url = "https://curseforge.overwolf.com/downloads/curseforge-latest-linux.AppImage";
    hash = "sha256-iYfGsOB3AY+8DWA88r1py60K2Z/dv8dI1QUY49JfGkI="; 
  };

   curseforge-bin = pkgs.appimageTools.wrapType2 {
    pname = "curseforge";
    version = "latest";
    src = curseforge-src;
    # Odstránené nepotrebné knižnice, ak aplikácia beží, extraPkgs netreba
  };
  prime = import ./prime-launcher.nix { inherit pkgs; };
  curseforge = if config.nixconfig.gamingPrime.enable
    then prime.wrap curseforge-bin "curseforge"
    else curseforge-bin;
in {
  programs.appimage = {
    enable = true;
    binfmt = true;
  };

  environment.systemPackages = [
    curseforge

    (pkgs.makeDesktopItem {
      name = "curseforge";
      desktopName = "CurseForge";
      genericName = "Mod Manager";
      comment = "Manage and install mods for Minecraft and World of Warcraft";
      
      # %u odovzdá kliknutú URL adresu (curseforge://) priamo do aplikácie
      exec = "${curseforge}/bin/curseforge %u";
      
      categories = [ "Game" ]; 
      icon = "joystick"; 
      terminal = false;
      type = "Application";
      
      # Zaregistruje protokol v systéme
      mimeTypes = [ "x-scheme-handler/curseforge" ];
    })
  ];
}
