# -*- mode: python ; coding: utf-8 -*-
# Gera dist\LitofaniaSenembi\ (pasta com o .exe). Rodar: pyinstaller --noconfirm litofania.spec
block_cipher = None

a = Analysis(
    ["iniciar.py"],
    pathex=["."],
    datas=[("litofania/recursos", "litofania/recursos")],
    hiddenimports=[],
    excludes=["tkinter", "matplotlib", "trimesh", "manifold3d", "shapely", "pytest",
              "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore",
              "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtPdf"],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="LitofaniaSenembi",
    console=False,
    icon="litofania/recursos/icone.ico" if __import__("os").path.exists("litofania/recursos/icone.ico") else None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="LitofaniaSenembi")
