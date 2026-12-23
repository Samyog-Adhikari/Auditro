# PyInstaller spec for Auditro (--onedir Windows desktop build)
# Build: uv run pyinstaller auditro.spec --clean --noconfirm
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

block_cipher = None
project_root = Path(SPECPATH)

datas = []
datas += collect_data_files("nepali_datetime")
if (project_root / "assets").is_dir():
    datas.append((str(project_root / "assets"), "assets"))
if (project_root / "rules").is_dir():
    datas.append((str(project_root / "rules"), "rules"))
if (project_root / "templates_xlsx").is_dir():
    datas.append((str(project_root / "templates_xlsx"), "templates_xlsx"))

icon_file = project_root / "assets" / "app.ico"

a = Analysis(
    [str(project_root / "src" / "auditro" / "main.py")],
    pathex=[str(project_root / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=["nepali_datetime"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tests", "pytest", "pytestqt", "hypothesis", "mypy", "ruff", "bandit"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="auditro",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=str(icon_file) if icon_file.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Auditro",
)
