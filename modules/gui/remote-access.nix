{ config, inputs, lib, pkgs, ... }:
let
  winappsPackages = inputs.winapps.packages.${pkgs.stdenv.hostPlatform.system};
  lifecycle = ./windows-vm-lifecycle.py;
  python = "${pkgs.python3}/bin/python3";
  virsh = "${config.virtualisation.libvirtd.package}/bin/virsh";
  # Keep the upstream installer and its generated app definitions, but run
  # its client under the same lifetime lock as the local Moonlight launcher.
  winapps = winappsPackages.winapps.overrideAttrs (old: {
    postPatch = ''
      substituteInPlace bin/winapps \
        --replace-fail 'if [[ "$AUTOPAUSE" == "on" ]]; then' \
          'if [[ "$AUTOPAUSE" == "on" && "''${WINAPPS_VM_MANAGED:-0}" != "1" ]]; then'
      substituteInPlace setup.sh \
        --replace-fail '@out@/bin/winapps' '/run/current-system/sw/bin/winapps'
    '' + (old.postPatch or "");
    postInstall = (old.postInstall or "") + ''
      mv "$out/bin/winapps" "$out/bin/winapps-unmanaged"
      makeWrapper ${python} "$out/bin/winapps" \
        --set WINVM_VIRSH ${virsh} \
        --add-flags "${lifecycle} winapps $out/bin/winapps-unmanaged"
    '';
  });
  winappsLauncher = winappsPackages.winapps-launcher.override { inherit winapps; };
  moonlightVm = pkgs.writeShellScriptBin "moonlight-vm" ''
    export WINVM_VIRSH=${virsh}
    exec ${python} ${lifecycle} moonlight ${pkgs.moonlight-qt}/bin/moonlight "$@"
  '';
  keepVm = pkgs.writeShellScriptBin "windows-vm-keep" ''
    export WINVM_VIRSH=${virsh}
    exec ${python} ${lifecycle} keep
  '';
  moonlightDesktop = pkgs.makeDesktopItem {
    name = "moonlight-windows-vm";
    desktopName = "Windows VM (Moonlight)";
    comment = "Start the local WinApps VM and stream its games";
    exec = "${moonlightVm}/bin/moonlight-vm";
    icon = "moonlight";
    categories = [ "Game" "Network" ];
  };
in {
  environment.systemPackages = [
    pkgs.freerdp
    winapps
    winappsLauncher
    moonlightVm
    keepVm
    moonlightDesktop
  ];

  home-manager.users.tachi = { lib, ... }: {
    home.activation.windowsVmShortcuts = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      run ${python} ${lifecycle} migrate
    '';
    systemd.user.services.windows-vm-idle = {
      Unit.Description = "Gracefully shut down an idle managed Windows VM";
      Service = {
        Type = "oneshot";
        Environment = "WINVM_VIRSH=${virsh}";
        ExecStart = "${python} ${lifecycle} idle";
        TimeoutStartSec = "2min";
      };
    };
    systemd.user.timers.windows-vm-idle = {
      Unit.Description = "Check WinApps and Moonlight VM lifetime";
      Timer = {
        OnStartupSec = "30s";
        OnUnitActiveSec = "10s";
        AccuracySec = "1s";
        Unit = "windows-vm-idle.service";
      };
      Install.WantedBy = [ "timers.target" ];
    };
  };
}
