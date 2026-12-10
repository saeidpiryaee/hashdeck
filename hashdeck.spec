# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller recipe for the HashDeck desktop build.

Build locally with::

    pyinstaller --clean --noconfirm hashdeck.spec

The GitHub Actions workflow runs the same command for Windows, macOS and Linux.
"""

from pathlib import Path
import sys

ROOT = Path(SPECPATH)

if sys.platform == "win32":
    WINDOW_ICON = str(ROOT / "static" / "icon.ico")
else:
    WINDOW_ICON = None

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "templates"), "templates"),
        (str(ROOT / "static"), "static"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="HashDeck",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=WINDOW_ICON,
)

# On macOS, wrap the executable in a real .app so Finder users can
# double-click it without a Terminal window.
if sys.platform == "darwin":
    app = BUNDLE(
        exe,
        name="HashDeck.app",
        icon=str(ROOT / "static" / "icon.icns"),
        bundle_identifier="com.saeidpiryaee.hashdeck",
        info_plist={
            "CFBundleDisplayName": "HashDeck",
            "CFBundleShortVersionString": "1.1.2",
            "CFBundleVersion": "1.1.2",
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
        },
    )
