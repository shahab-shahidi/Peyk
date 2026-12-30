# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

block_cipher = None
wv_datas + cf_datas, wv_bins, wv_hidden + cf_hidden = collect_all('webview')
cf_datas, cf_bins, cf_hidden = collect_all('certifi')

a = Analysis(
    ['../../peyk_launcher.py'],
    pathex=['../..'],
    binaries=wv_bins,
    datas=[('../../static', 'static')] + wv_datas,
    hiddenimports=[
        'uvicorn.logging',
        'uvicorn.loops',
        'uvicorn.loops.auto',
        'uvicorn.loops.asyncio',
        'uvicorn.protocols',
        'uvicorn.protocols.http',
        'uvicorn.protocols.http.auto',
        'uvicorn.protocols.http.h11_impl',
        'uvicorn.protocols.websockets',
        'uvicorn.protocols.websockets.auto',
        'uvicorn.lifespan',
        'uvicorn.lifespan.on',
        'uvicorn.lifespan.off',
        'anyio._backends._asyncio',
        'multipart',
        'multipart.multipart',
        'webview.platforms.cocoa',
    ] + wv_hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Peyk',
    debug=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name='Peyk',
)
app = BUNDLE(
    coll,
    name='Peyk.app',
    icon='../../static/peyk.icns',
    bundle_identifier='io.github.shahab_shahidi.Peyk',
    info_plist={
        'CFBundleName': 'Peyk',
        'CFBundleDisplayName': 'Peyk',
        'CFBundleShortVersionString': '1.0.31',
        'CFBundleVersion': '1.0.31',
        'NSHighResolutionCapable': True,
        'LSMinimumSystemVersion': '12.0',
    },
)
