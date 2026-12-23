{ pkgs, ... }: {
  services.rustdesk-server.enable = true;

    environment.systemPackages = with pkgs; [
        rustdesk-flutter
    ];
}
