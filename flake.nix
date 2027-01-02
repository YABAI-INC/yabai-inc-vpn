{
  description = "YABAI-NET VPN: free VPN servers that work with streaming services";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      forAllSystems =
        make:
        nixpkgs.lib.genAttrs [ "x86_64-linux" "aarch64-linux" ] (
          system: make nixpkgs.legacyPackages.${system}
        );
    in
    {
      packages = forAllSystems (pkgs: {
        default = pkgs.callPackage ./packaging/package.nix { };
      });

      overlays.default = final: _: {
        yabai-net-vpn = final.callPackage ./packaging/package.nix { };
      };

      nixosModules.default = import ./packaging/module.nix self;

      # For working on the code: python -m immersionvpn
      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [
            (pkgs.python3.withPackages (ps: [
              ps.pyqt6
              ps.certifi
              ps.cryptography
              ps.pytest
              ps.pytest-xdist
            ]))
            pkgs.openvpn
            pkgs.nftables
            pkgs.ruff
          ];
        };
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt);
    };
}
