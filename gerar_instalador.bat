@echo off
rem Gera o executavel e o instalador no Windows 10/11 64 bits.
rem Precisa: Python 3.11+ (64 bits) e, para o instalador, Inno Setup 6.
setlocal
cd /d "%~dp0"
if not exist .venv ( py -3 -m venv .venv || goto :erro )
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
pip install -r requirements.txt pytest pyinstaller || goto :erro
echo.
echo === Testes da geometria ===
python -m pytest -q testes || goto :erro
echo.
echo === Executavel (PyInstaller) ===
pyinstaller --noconfirm --clean litofania.spec || goto :erro
echo.
echo === Conferencia do executavel com a imagem de teste ===
if exist "dist\conferencia" rmdir /s /q "dist\conferencia"
dist\LitofaniaSenembi\LitofaniaSenembi.exe --exportar testes\dados\imagem_teste.png "dist\conferencia" || goto :erro
if not exist "dist\conferencia\litofania_imagem_teste.stl" goto :erro
echo OK: dist\conferencia
echo.
set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist %ISCC% (
  echo === Instalador (Inno Setup) ===
  for /f %%v in ('python -c "import litofania;print(litofania.__version__)"') do set LITOFANIA_VERSAO=%%v
  %ISCC% instalador\litofania.iss || goto :erro
) else (
  echo Inno Setup nao encontrado: so a pasta dist\LitofaniaSenembi foi gerada.
)
echo.
echo Pronto. Veja a pasta dist.
exit /b 0
:erro
echo.
echo FALHOU. Veja a mensagem acima.
exit /b 1
