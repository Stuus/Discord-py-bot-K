# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [('Cogs/*.py', 'Cogs')]
binaries = []
hiddenimports = [
    'dotenv',
    'yaml',
    'inputimeout',
    '_cffi_backend',
    'matplotlib.pyplot',
    'matplotlib.backends.backend_agg',
    'matplotlib.dviread',
    'matplotlib.texmanager',
]
hiddenimports += collect_submodules('Cogs')
hiddenimports += collect_submodules('tools')
hiddenimports += collect_submodules('PIL')
hiddenimports += collect_submodules('discord.ext.voice_recv')

for pkg in ('davey', 'audioop', 'nacl'):
    pkg_datas, pkg_binaries, pkg_hiddenimports = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hiddenimports


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={
        'matplotlib': {
            'backends': 'Agg',
        },
    },
    runtime_hooks=[],
    excludes=[
        'PyQt6',
        'PyQt5',
        'PySide6',
        'PySide2',
        'tkinter',
        'matplotlib.tests',
        'numpy.tests',
        'pandas',
        'fastapi',
        'uvicorn',
        'openai',
        'openpyxl',
        'xlrd',
        'linebot',
        'pyautogui',
        'pynput',
        'soundfile',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='main(261121)',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
