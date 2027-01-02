# The app for Nix. Without flakes:  nix-build -E 'with import <nixpkgs> { }; callPackage ./packaging/package.nix { }'
{
  lib,
  stdenv,
  python3,
  qt6,
  makeWrapper,
  makeDesktopItem,
  copyDesktopItems,
  iproute2,
  nftables,
  openvpn,
  systemd,
  tor,
  util-linux,
  wireguard-tools,
  xdg-utils,
}:

let
  python = python3.withPackages (ps: [
    ps.pyqt6
    ps.certifi
    ps.cryptography
  ]);
  # What the app runs, some of it as root. pkexec has to be the system's own, as it needs its rights.
  places = [
    "/run/wrappers/bin"
  ]
  ++ map (program: "${lib.getBin program}/bin") [
    iproute2
    nftables
    openvpn
    systemd
    tor
    util-linux
    wireguard-tools
  ]
  ++ [ "${lib.getBin openvpn}/sbin" ];
  name = "YABAI-NET VPN";
in
stdenv.mkDerivation (finalAttrs: {
  pname = "yabai-net-vpn";
  version = lib.head (
    builtins.match ".*__version__ = \"([0-9.]+)\".*" (builtins.readFile ../immersionvpn/__init__.py)
  );

  src = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../immersionvpn
      ../languages
      ../pyproject.toml
      ../packaging/installer.iss # Tests compare it with the app.
      ../tests
      ../LICENSE
    ];
  };

  nativeBuildInputs = [
    copyDesktopItems
    makeWrapper
    qt6.wrapQtAppsHook
  ];
  buildInputs = [
    qt6.qtbase
    qt6.qtwayland
  ];
  nativeCheckInputs = [
    (python3.withPackages (ps: [
      ps.pyqt6
      ps.certifi
      ps.cryptography
      ps.pytest
      ps.pytest-xdist
    ]))
  ];

  dontBuild = true;
  dontWrapQtApps = true; # Only what starts the app, below.

  doCheck = true;
  # Two test the repository, and not the app.
  checkPhase = ''
    runHook preCheck
    export HOME=$TMPDIR QT_QPA_PLATFORM=offscreen QT_PLUGIN_PATH=${qt6.qtbase}/${qt6.qtbase.qtPluginPrefix}
    python -m pytest -q -n "$NIX_BUILD_CORES" -p no:cacheprovider \
      --ignore=tests/test_docs.py --ignore=tests/test_quality.py
    runHook postCheck
  '';

  desktopItems = [
    (makeDesktopItem {
      name = "immersionvpn";
      desktopName = name;
      comment = "Free VPN servers that work with streaming services";
      exec = "immersion-vpn";
      icon = "immersionvpn";
      categories = [ "Network" ];
      keywords = [
        "vpn"
        "streaming"
      ];
    })
  ];

  installPhase = ''
    runHook preInstall
    app=$out/share/yabai-net-vpn
    mkdir -p $app $out/bin
    cp -r immersionvpn $app/
    find $app -name __pycache__ -prune -exec rm -r {} +
    cat > $app/immersionvpn/_packaged.py <<END
    START = "$out/bin/immersion-vpn"
    PLACES = (${lib.concatMapStringsSep ", " (place: ''"${place}"'') places},)
    END
    # Isolated: neither the folder it is started in nor a variable decides which code runs.
    cat > $app/start.py <<END
    import runpy
    import sys

    sys.path.insert(0, "$app")
    runpy.run_module("immersionvpn", run_name="__main__", alter_sys=True)
    END
    ${python}/bin/python -m compileall -q $app

    install -Dm644 immersionvpn/assets/immersionvpn.png \
      $out/share/icons/hicolor/256x256/apps/immersionvpn.png
    install -Dm644 LICENSE $out/share/licenses/yabai-net-vpn/LICENSE
    install -Dm644 /dev/stdin $out/share/polkit-1/actions/com.immersionvpn.helper.policy <<END
    <?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
     "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
    <policyconfig>
      <action id="com.immersionvpn.helper">
        <description>Connect with ${name}</description>
        <message>${name} needs your password to connect.</message>
        <defaults>
          <allow_any>auth_admin</allow_any>
          <allow_inactive>auth_admin</allow_inactive>
          <allow_active>auth_admin_keep</allow_active>
        </defaults>
        <annotate key="org.freedesktop.policykit.exec.path">$out/bin/immersion-vpn</annotate>
        <annotate key="org.freedesktop.policykit.exec.argv1">--helper</annotate>
      </action>
    </policyconfig>
    END
    runHook postInstall
  '';

  preFixup = ''
    makeWrapper ${python}/bin/python $out/bin/immersion-vpn \
      --add-flags "-I $out/share/yabai-net-vpn/start.py" \
      --suffix PATH : ${lib.makeBinPath [ xdg-utils ]} \
      "''${qtWrapperArgs[@]}"
    # Without a command it explains them, instead of opening the window.
    cat > $out/bin/yabaivpn <<END
    #!${stdenv.shell}
    [ \$# = 0 ] && set -- --help
    exec $out/bin/immersion-vpn "\$@"
    END
    chmod +x $out/bin/yabaivpn
  '';

  meta = {
    description = "Free VPN servers that work with streaming services";
    homepage = "https://github.com/YABAI-INC/yabai-inc-vpn";
    changelog = "https://github.com/YABAI-INC/yabai-inc-vpn/releases/tag/v${finalAttrs.version}";
    license = lib.licenses.mit;
    mainProgram = "immersion-vpn";
    platforms = [
      "x86_64-linux"
      "aarch64-linux"
    ];
  };
})
