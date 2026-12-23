{ pkgs, ... }: {
  services.rustdesk.enable = true;

    environment.systemPackages = with pkgs; [
        rustdesk-flutter
    ]
}
