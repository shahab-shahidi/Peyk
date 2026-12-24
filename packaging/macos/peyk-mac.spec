# -*- mode: python ; coding: utf-8 -*-
block_cipher = None

a = Analysis(
    ['../../peyk_launcher.py'],
    pathex=['../..'],
    binaries=[],
    datas=[('../../static', 'static')],
    hiddenimports=[
        'uvicorn.logging',
        'uvicorn.loops',
        'uvicorn.loops.auto',
        'uvicorn.protocols',
        'uvicorn.protocols.http',
        'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets',
        'uvicorn.protocols.websockets.auto',
        'uvicorn.lifespan',
        'uvicorn.lifespan.on',
        'multipart',
        'uvicorn.loops.asyncio',
        'uvicorn.protocols.http.h11_impl',
        'uvicorn.lifespan.off',
        'anyio._backends._asyncio',
        'multipart.multipart',
    ],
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
        'CFBundleShortVersionString': '1.0.1',
        'CFBundleVersion': '1.0.1',
        'NSHighResolutionCapable': True,
        'LSMinimumSystemVersion': '12.0',
    },
)
