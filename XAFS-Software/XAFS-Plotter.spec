# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

datas = [
    ('config.yaml', '.'),
    ('LICENSE', '.'),
    ('THIRD_PARTY_NOTICES.md', '.'),
    ('assets', 'assets'),
    ('docs', 'docs'),
]
datas += collect_data_files('customtkinter')

# Collect all numpy shared libraries (OpenBLAS, etc.) to prevent DLL load failures
binaries = collect_dynamic_libs('numpy')

origin_hiddenimports = collect_submodules('originpro') + collect_submodules('OriginExt')

a = Analysis(
    ['xafs_gui.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        'matplotlib.backends.backend_agg',
        'matplotlib.backends.backend_pdf',
        'matplotlib.backends.backend_tkagg',
        'numpy._core',
        'numpy._core._multiarray_umath',
        'openpyxl',
        'pptx',
        'docx',
        'xlrd',
    ] + origin_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PyQt5', 'PyQt6', 'PySide2', 'PySide6'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='XAFS-Plotter',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets\\app_icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='XAFS-Plotter',
)

