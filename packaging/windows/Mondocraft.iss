; Pinned to Inno Setup 6.4.3. See docs/windows-installer.md for the capacity audit.
#ifndef AppVersion
  #error Pass AppVersion from VERSION using tools/build_windows.py
#endif
#ifndef BuildRoot
  #error Pass BuildRoot using tools/build_windows.py
#endif
[Setup]
AppId={{B86CE7B0-D438-4F6D-879E-6218204CD122}
AppName=Mondocraft
AppVersion={#AppVersion}
AppPublisher=Mondocraft
DefaultDirName={localappdata}\Programs\Mondocraft
DefaultGroupName=Mondocraft
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=6.3
; The built-in directory/component pages call GetSpaceOnNearestMountPoint.
; Use the standard scripted input-directory page instead. Never add Components.
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableWelcomePage=no
AlwaysShowDirOnReadyPage=yes
CloseApplications=no
RestartApplications=no
SetupMutex=MondocraftInstaller
AppMutex=MondocraftRunning
UninstallDisplayIcon={app}\Mondocraft.exe
SetupIconFile=installer.ico
OutputDir={#BuildRoot}\dist
OutputBaseFilename=Mondocraft-{#AppVersion}-windows-x64-setup
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
WizardImageFile=wizard.bmp,wizard-2x.bmp
WizardSmallImageFile=wizard-small.bmp,wizard-small-2x.bmp
Uninstallable=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#BuildRoot}\build\windows\dist\Mondocraft\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

Source: "legacy-runtime.txt"; Flags: dontcopy

[Icons]
Name: "{userprograms}\Mondocraft"; Filename: "{app}\Mondocraft.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\Mondocraft"; Filename: "{app}\Mondocraft.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Mondocraft.exe"; Description: "Open Mondocraft"; Flags: nowait postinstall skipifsilent unchecked

[UninstallDelete]
Type: files; Name: "{app}\config.json"
Type: files; Name: "{app}\history.jsonl"
Type: files; Name: "{app}\prompt_rejections.json"
Type: files; Name: "{app}\remix_rejections.json"
Type: files; Name: "{app}\refurls.json"
Type: files; Name: "{app}\model_updates.json"
Type: files; Name: "{app}\mondocraft.log"
Type: files; Name: "{app}\mondocraft.err.log"
Type: filesandordirs; Name: "{app}\ref_cache"
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
var
  InstallFolderPage: TInputDirWizardPage;

procedure InitializeWizard;
begin
  { Standard Inno control and native folder dialog; no capacity check or drive scan. }
  InstallFolderPage := CreateInputDirPage(wpWelcome, 'Installation folder',
    'Choose where to install Mondocraft.', '', True, 'Mondocraft');
  InstallFolderPage.Add('Folder:');
  InstallFolderPage.Values[0] := WizardDirValue;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Folder: String;
begin
  Result := True;
  if CurPageID = InstallFolderPage.ID then begin
    Folder := RemoveBackslashUnlessRoot(Trim(InstallFolderPage.Values[0]));
    Result := (Length(Folder) > 3) and (Pos(':\', Folder) = 2);
    if Result then
      WizardForm.DirEdit.Text := Folder
    else
      MsgBox('Choose a folder on a local drive, below the drive root.', mbError, MB_OK);
  end;
end;

procedure DeleteSettings(const Folder: String; KeepPromptKey: Boolean);
var
  FindRec: TFindRec;
begin
  { Preserve the prompt encryption key when keeping saved work. Other credentials go. }
  if FindFirst(Folder + '\*', FindRec) then begin
    try
      repeat
        if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY = 0) and
           ((not KeepPromptKey) or (CompareText(FindRec.Name, 'prompts.key') <> 0)) then
          DeleteFile(Folder + '\' + FindRec.Name);
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
  RemoveDir(Folder);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DeleteWork: Boolean;
begin
  if CurUninstallStep = usUninstall then begin
    DeleteWork := False;
    if not UninstallSilent then
      DeleteWork := MsgBox('Delete generated files and saved prompts from the installation folder too?' + #13#10 +
        'Choose No to keep them. Files in other folders are kept.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
    if DeleteWork then begin
      DelTree(ExpandConstant('{app}\downloads'), True, True, True);
      DeleteFile(ExpandConstant('{app}\prompts.json'));
      DelTree(ExpandConstant('{app}\workspaces'), True, True, True);
    end;
    DeleteSettings(ExpandConstant('{app}\secrets'), not DeleteWork);
  end;
end;


procedure CurStepChanged(CurStep: TSetupStep);
var
  Lines, Dirs: TStringList;
  I, Sep: Integer;
  Relative, FileName, Folder, Digest: String;
begin
  if CurStep <> ssPostInstall then exit;
  { Remove only unchanged files shipped by the flat 1.123.1 runtime.
    Unknown and modified files survive; directories are removed only when empty. }
  ExtractTemporaryFile('legacy-runtime.txt');
  Lines := TStringList.Create;
  Dirs := TStringList.Create;
  try
    Lines.LoadFromFile(ExpandConstant('{tmp}\legacy-runtime.txt'));
    for I := 0 to Lines.Count - 1 do begin
      Sep := Pos('|', Lines[I]);
      Relative := Copy(Lines[I], 1, Sep - 1);
      StringChangeEx(Relative, '/', '\', True);
      Digest := Copy(Lines[I], Sep + 1, 64);
      FileName := ExpandConstant('{app}\') + Relative;
      if FileExists(FileName) then begin
        if CompareText(GetSHA256OfFile(FileName), Digest) = 0 then
          DeleteFile(FileName);
      end;
      Folder := ExtractFileDir(FileName);
      while (Length(Folder) > Length(ExpandConstant('{app}'))) do begin
        if Dirs.IndexOf(Folder) < 0 then Dirs.Add(Folder);
        Folder := ExtractFileDir(Folder);
      end;
    end;
    Dirs.Sort;
    for I := Dirs.Count - 1 downto 0 do RemoveDir(Dirs[I]);
  finally
    Lines.Free;
    Dirs.Free;
  end;
end;
