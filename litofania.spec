# -*- mode: python ; coding: utf-8 -*-
# Gera dist\LitofaniaSenembi\ (pasta com o .exe). Rodar: pyinstaller --noconfirm litofania.spec
block_cipher = None

a = Analysis(
    ["iniciar.py"],
    pathex=["."],
    datas=[("litofania/recursos/icone.png", "litofania/recursos")],
    hiddenimports=[],
    excludes=["tkinter", "matplotlib", "trimesh", "shapely", "pytest",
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
    icon="litofania/recursos/icone.ico",
)
# servidor MCP para o Claude Desktop (console, sem Qt)
b = Analysis(
    ["mcp_iniciar.py"],
    pathex=["."],
    datas=[],
    hiddenimports=[],
    excludes=["tkinter", "matplotlib", "trimesh", "shapely", "pytest", "PySide6"],
    noarchive=False,
)
pyz_b = PYZ(b.pure, b.zipped_data, cipher=block_cipher)
exe_b = EXE(
    pyz_b, b.scripts, [],
    exclude_binaries=True,
    name="LitofaniaSenembi-mcp",
    console=True,
    icon="litofania/recursos/icone.ico",
)
coll = COLLECT(exe, a.binaries, a.datas, exe_b, b.binaries, b.datas, strip=False, upx=False,
               name="LitofaniaSenembi")
