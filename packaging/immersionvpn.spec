# Build with:  pyinstaller --noconfirm packaging/immersionvpn.spec
# Windows and Linux: dist/ImmersionVPN (a folder, for the installer) and one portable file.
# Mac: an app in dist, with the OpenVPN that packaging/mac.sh has built.
import re
import sys
from pathlib import Path

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from immersionvpn import APP_NAME, FILE_NAME, __version__ as version, release_file

windows, mac = sys.platform == "win32", sys.platform == "darwin"
icon = str(root / ("immersionvpn/assets/immersionvpn.png" if mac else "packaging/immersionvpn.ico"))

analysis = Analysis(
    [str(root / "immersionvpn" / "__main__.py")],
    pathex=[str(root)],
    binaries=[(str(root / "build" / "openvpn"), "immersionvpn")] if mac else [],
    datas=([(str(root / "build" / "openvpn-license.txt"), "immersionvpn")] if mac else []) + [
           (str(root / "immersionvpn" / name), f"immersionvpn/{name}")
           for name in ("assets", "languages")],
    excludes=["tkinter", "pytest", "numpy", "PyQt6.QtNetwork", "PyQt6.QtTest", "PyQt6.QtPdf",
              "PyQt6.QtSvg", "PyQt6.QtOpenGL", "unittest", "pydoc", "sqlite3", "lzma", "bz2"],
)
# Parts of Qt the app never uses: software 3D, PDF, SVG, network, extra image
# formats (PNG is built in) and Qt's own translations. Less to unpack at each start.
unused = re.compile(
    r"opengl32sw|Qt6(Pdf|Svg|Network|OpenGL)|[\\/]translations[\\/]|"
    r"[\\/]plugins[\\/](imageformats|iconengines|generic|tls|networkinformation)[\\/]|"
    r"[\\/]platforms[\\/]q(minimal|offscreen|direct2d)" if windows else
    # Elsewhere Qt draws windows with some of these.
    r"Qt6?(Pdf|Svg)|/translations/|/plugins/(imageformats|iconengines|tls|networkinformation)/",
    re.I)
analysis.binaries = [item for item in analysis.binaries if not unused.search(item[0])]
analysis.datas = [item for item in analysis.datas if not unused.search(item[0])]

code = PYZ(analysis.pure)
# The app itself needs no administrator rights. What does is done by its helper; see helper.py.
options = dict(console=False, upx=False, icon=icon)
if windows:  # The name that Windows shows when it asks for permission, and in the Task Manager.
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)
    numbers = (*map(int, version.split(".")), 0)
    texts = {"FileDescription": APP_NAME, "ProductName": APP_NAME,
             "FileVersion": version, "ProductVersion": version}
    options["version"] = VSVersionInfo(FixedFileInfo(filevers=numbers, prodvers=numbers), [
        StringFileInfo([StringTable("040904B0", [StringStruct(*item) for item in texts.items()])]),
        VarFileInfo([VarStruct("Translation", [0x409, 1200])])])
folder = EXE(code, analysis.scripts, exclude_binaries=True, name="ImmersionVPN", **options)
parts = [folder]
if windows:
    # The app has no terminal of its own, and one that starts Qt would be slow. So this small
    # program passes commands on to it; see immersionvpn/cli/terminal.py. Elsewhere the app does that.
    small = Analysis([str(root / "immersionvpn" / "cli" / "terminal.py")], pathex=[str(root)],
                     excludes=["PyQt6", "tkinter", "numpy", "cryptography", "unittest", "pydoc",
                               "sqlite3", "lzma", "bz2"])
    small_code, words = PYZ(small.pure), {**options, "console": True}
    parts.append(EXE(small_code, small.scripts, exclude_binaries=True, name="yabaivpn", **words))
    # And as one file, to put beside the portable version.
    EXE(small_code, small.scripts, small.binaries, small.datas, name="yabaivpn", **words)
files = COLLECT(*parts, analysis.binaries, analysis.datas, name="ImmersionVPN", upx=False)
if mac:
    BUNDLE(files, name=f"{APP_NAME}.app", icon=icon, bundle_identifier="com.immersionvpn.app",
           version=version, info_plist={"LSMinimumSystemVersion": "12.0",
                                        "NSHighResolutionCapable": True})
else:
    # The word "portable" in the name makes the app keep its data beside itself.
    EXE(code, analysis.scripts, analysis.binaries, analysis.datas,
        name=release_file("windows-portable") if windows else f"{FILE_NAME}-Portable", **options)
