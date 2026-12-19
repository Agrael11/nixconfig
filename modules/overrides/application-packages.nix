({ ... }: {
  # Custom package overlays for graphical applications.
  nixpkgs.overlays = [
    (self: super: {
      vlc = super.vlc.overrideAttrs (oldAttrs: {
        buildInputs = (oldAttrs.buildInputs or []) ++ [ super.libbluray-full ];
      });
    })


    (final: prev: {
      makemkv = prev.makemkv.overrideAttrs (old: rec {
        version = "2.1.0";

        srcs = [
          (prev.fetchurl {
            url = "https://www.makemkv.com/download/makemkv-oss-${version}.tar.gz";
            hash = "sha256-NSEj5HAwskRYF5APRVOUCTXpc0kIMeW64Q3HJJA/MWE=";
          })
          (prev.fetchurl {
            url = "https://www.makemkv.com/download/makemkv-bin-${version}.tar.gz";
            hash = "sha256-T4udI7ymchGT+vZb6IrPoCUTp6aDy03q+HzxcXDFG3k=";
          })
        ];
      });
    })
  ];
})
