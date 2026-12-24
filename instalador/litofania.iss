; Instalador do Litofania Senembi (Inno Setup 6, https://jrsoftware.org/isinfo.php)
; Gerar: depois do PyInstaller, rodar  "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" instalador\litofania.iss
#define Versao GetEnv("LITOFANIA_VERSAO")
#if Versao == ""
  #define Versao "0.4.1"
#endif

[Setup]
AppId={{6B0E7C55-6F2E-4A3E-9B57-5E4C1F0A7D21}
AppName=Litofania Senembi
AppVersion={#Versao}
AppPublisher=Senembi T-Labs
DefaultDirName={autopf}\Litofania Senembi
DefaultGroupName=Litofania Senembi
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=LitofaniaSenembi-{#Versao}-instalador
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\litofania\recursos\icone.ico
ChangesAssociations=yes
UninstallDisplayIcon={app}\LitofaniaSenembi.exe
CloseApplications=force
RestartApplications=no

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "atalho"; Description: "Criar atalho na área de trabalho"; GroupDescription: "Atalhos:"
Name: "associar"; Description: "Abrir arquivos .litofania e .placalogo com este programa"; GroupDescription: "Arquivos:"

[Files]
Source: "..\dist\LitofaniaSenembi\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENCAS.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Litofania Senembi"; Filename: "{app}\LitofaniaSenembi.exe"
Name: "{autodesktop}\Litofania Senembi"; Filename: "{app}\LitofaniaSenembi.exe"; Tasks: atalho

[Registry]
Root: HKA; Subkey: "Software\Classes\.litofania"; ValueType: string; ValueName: ""; ValueData: "LitofaniaSenembi.Projeto"; Flags: uninsdeletevalue; Tasks: associar
Root: HKA; Subkey: "Software\Classes\LitofaniaSenembi.Projeto"; ValueType: string; ValueName: ""; ValueData: "Projeto de litofania"; Flags: uninsdeletekey; Tasks: associar
Root: HKA; Subkey: "Software\Classes\LitofaniaSenembi.Projeto\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\LitofaniaSenembi.exe"" ""%1"""; Tasks: associar
Root: HKA; Subkey: "Software\Classes\.placalogo"; ValueType: string; ValueName: ""; ValueData: "LitofaniaSenembi.Placa"; Flags: uninsdeletevalue; Tasks: associar
Root: HKA; Subkey: "Software\Classes\LitofaniaSenembi.Placa"; ValueType: string; ValueName: ""; ValueData: "Projeto de placa de logo"; Flags: uninsdeletekey; Tasks: associar
Root: HKA; Subkey: "Software\Classes\LitofaniaSenembi.Placa\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\LitofaniaSenembi.exe"" ""%1"""; Tasks: associar

[Run]
Filename: "{app}\LitofaniaSenembi.exe"; Description: "Abrir o Litofania Senembi"; Flags: nowait postinstall skipifsilent
; atualização automática (instalador rodado com /SILENT pelo programa): reabre o programa no fim
Filename: "{app}\LitofaniaSenembi.exe"; Flags: nowait skipifnotsilent
