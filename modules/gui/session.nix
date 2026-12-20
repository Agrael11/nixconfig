{ config, lib, pkgs, ... }: {
	services.xserver.enable = true;
	services.displayManager.sddm = {
		enable = true;
		autoNumlock = true;
		wayland.enable = true;
		theme = "astronaut";
		extraPackages = with pkgs.qt6; [
			qtsvg
			qtvirtualkeyboard
			qtmultimedia
		];
	};

	# KWin manages the actual NumLock state of the Wayland greeter independently
	# of SDDM's General.Numlock setting. Update just this key as the SDDM user.
	systemd.services.display-manager.preStart = lib.mkIf (
		config.services.displayManager.sddm.wayland.enable
		&& config.services.displayManager.sddm.wayland.compositor == "kwin"
	) (lib.mkBefore ''
		if ! ${lib.getBin pkgs.util-linux}/bin/runuser -u sddm -- ${pkgs.coreutils}/bin/mkdir -p /var/lib/sddm/.config ||
		   ! ${lib.getBin pkgs.util-linux}/bin/runuser -u sddm -- ${lib.getBin pkgs.kdePackages.kconfig}/bin/kwriteconfig6 --file /var/lib/sddm/.config/kcminputrc --group Keyboard --key NumLock 0; then
			echo "Warning: could not set NumLock for the SDDM Wayland greeter" >&2
		fi
	'');

	services.desktopManager.plasma6.enable = true;
	xdg.portal = {
		enable = true;
		extraPortals = [ pkgs.kdePackages.xdg-desktop-portal-kde ];
	};

	services.xserver.xkb.layout = "sk";
	services.xserver.xkb.variant = "";

	environment.sessionVariables = {
		NIXOS_OZONE_WL = "1";
		MANGOHUD = "1";
	};
}
