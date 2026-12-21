# A per-launcher policy, not a per-game launch option. Only used on the
# dynamic Laptop2 boot profile.
{ pkgs }:
let
  profile = ''
    source ${./prime-launcher.sh}
    towa_gpu_profile /sys/bus/pci/devices/0000:01:00.0/driver
  '';
  wrap = package: name:
    let
      launcher = pkgs.writeShellScript name ''
        ${profile}
        exec ${package}/bin/${name} "$@"
      '';
    in pkgs.symlinkJoin {
      name = "${package.name}-dynamic-prime";
      paths = [ package ];
      postBuild = ''
        rm "$out/bin/${name}"
        ln -s ${launcher} "$out/bin/${name}"
      '';
      inherit (package) meta;
    };
in {
  inherit profile wrap;
  offload = pkgs.writeShellScriptBin "nvidia-offload" ''
    ${profile}
    exec "$@"
  '';
}
