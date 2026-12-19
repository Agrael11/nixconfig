{ pkgs, ... }: {
  environment.systemPackages = with pkgs; [
    kdePackages.qtwebengine
    wineWow64Packages.stable
    winetricks
    xwayland
    appimage-run
  ];

  services.flatpak.packages = [ "com.usebottles.bottles" ];
}
