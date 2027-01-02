# For NixOS: the app, and what it needs to ask for the password.
self:
{
  config,
  options,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.programs.yabai-net-vpn;
in
{
  options.programs.yabai-net-vpn = {
    enable = lib.mkEnableOption "YABAI-NET VPN";
    package = lib.mkOption {
      type = lib.types.package;
      default = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
      defaultText = lib.literalExpression "the package of this flake";
      description = "The package to use.";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages = [ cfg.package ];
    security.polkit = {
      enable = true;
    }
    # Newer versions of NixOS leave out pkexec, which asks for the password. Older ones always have it.
    // lib.optionalAttrs (options.security.polkit ? enablePkexecWrapper) {
      enablePkexecWrapper = true;
    };
  };
}
