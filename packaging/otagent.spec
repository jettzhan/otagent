# PyInstaller spec for a standalone, no-Python-required otagent build.
# Usage (from the repository root):
#   pyinstaller --noconfirm --clean packaging/otagent.spec
# Output: dist/otagent/ (onedir bundle) on every platform.

import importlib.util
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = []
binaries = []
hiddenimports = []

# Protocol drivers are imported lazily via importlib.import_module() in
# otagent/api/factory.py, so PyInstaller cannot discover them by itself.
# collect_all() also pulls in data files (e.g. bacpypes3 definitions) and
# dynamically loaded submodules of the third-party drivers.
THIRD_PARTY = [
    "pymodbus",
    "asyncua",
    "bacpypes3",
    "snap7",
    "serial",
    "serial_asyncio",
]

for pkg in THIRD_PARTY:
    if importlib.util.find_spec(pkg) is None:
        continue
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

hiddenimports += collect_submodules("otagent")
hiddenimports += [
    "otagent.protocols.modbus",
    "otagent.protocols.opcua",
    "otagent.protocols.bacnet",
    "otagent.protocols.s7",
]

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="otagent",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="otagent",
)
