# Windows build and test notes

## Install the release

Use a 64-bit Windows PC with .NET Framework 4.8. Download the [MSI or portable ZIP](https://github.com/tommy85/DuelFrame/releases/latest) and compare the file hash against the release checksums. Both formats include the 64-bit Python runtime and the local reader. The installer creates per-user desktop and Start menu shortcuts. It does not change PATH, install a service, modify the game or download packages at install time. A separate inference service runs the model. Agent Ladder and that service share [one SDK 1.9 release](https://github.com/tommy85/ygoagent-ladder/releases/tag/sdk-v1.9).

Close DuelFrame before upgrading. Run the newer MSI to replace an older installation. Windows Settings can uninstall the client. Logs, backups and user settings live separately under `%LOCALAPPDATA%\DuelFrame` by default.

`DuelFrame.Reader.exe` uses local pipes and read-only access to the game process. It supports the verified client layouts listed in [constants.py](../duelframe/windows/constants.py). If a game update changes the layout, stop and check for a compatible release. The [Windows client](../duelframe/windows) and [reader source](../md-steam/desktop-reader) include their own license notices.

## Mouse output in a private Room

Select your own deck in the game, set the inference service URL in DuelFrame and choose a compatible local rules directory. The follower runs an offline simulator in a separate process. It requires `masterduel_Data/Plugins/x86_64/duel.dll` and the corresponding `sim/Data/CardData` tables. If the setting is empty, the client checks the `engine` subdirectory next to DuelFrame and then `%LOCALAPPDATA%\DuelFrame\engine`. The client validates the library in [engine.py](../duelframe/shadow/engine.py) and [diagnose.py](../duelframe/live/diagnose.py). Never distribute game files in a bundle.

Keep the game in the foreground during play. F8 stops input. Open the activity viewer for commands, receipts and errors. A plugin acknowledgement means the command reached the local plugin. The game receipt and terminal verification provide separate evidence of progress.

## Build from source

Only the build machine needs Windows PowerShell, the .NET Framework x64 C# compiler and Python 3.12 x64. Start in a clean checkout and use a new output path. The build compiles both the application and the reader. It runs the reader self-test against a fixture in its own process.

```powershell
.\md-steam\desktop\build.ps1 -Destination .\out\DuelFrame
.\out\DuelFrame\DuelFrame.exe
```

## Optional desktop plugin

Only use the plugin with permission and a compatible [MelonLoader .NET 6 setup](https://github.com/LavaGang/MelonLoader). Use the .NET 6 SDK with its targeting packs available. In PowerShell set `$GameDir` to that installation. Use a different empty output directory for this build.

```powershell
.\md-steam\desktop\build.ps1 -Destination .\out\WithPlugin -GameDir $GameDir
dotnet run --project .\md-steam\desktop-tests\DesktopTests.csproj -c Release
```

The second command exercises fake game objects. For Solo or engine output, select **Settings → Engine plugin** and choose your existing `masterduel.exe`. Review the folder before confirming the installation. The app checks the game and engine versions, the packaged DLL checksum and its per-user installation record. It places only `DuelFrame.Desktop.dll` in `Mods`. Third-party loader setup remains a separate manual step.

The game must be closed for installation, repair and removal. With your confirmation, conflicting legacy MirrorForce input plugins in the same folder are renamed with a `.duelframe-disabled` suffix. Uninstall the plugin from the app before uninstalling DuelFrame. Removal also works after an unsupported game update. Keep the per-user records in `%LOCALAPPDATA%\DuelFrame\plugins` and the disabled originals together until removal succeeds. If a managed file changes unexpectedly, inspect it before retrying. No other installed mods or loaders are removed.

## Check the app

Use a fresh output path for the test. F8 must be available. The test posts a hotkey message only to its own hidden test window and checks the stop file while the Forms thread is blocked. The test also checks language selection, filtering and the frame viewer. No game or model service is required.

```powershell
.\md-steam\desktop-tests\Activity.ps1 -App (Resolve-Path .\out\DuelFrame\DuelFrame.exe).Path -OutDir "$PWD\out\activity"
```

The packaged client's [操作说明](../md-steam/desktop/README.md) also covers importing a YDK, exporting local logs, switching output modes, stopping with F8 and resuming after a focus change. The shortcut stops the current session. Resuming after an explicit stop requires a fresh game.

## Build a local bundle

Use the full Python 3.12 x64 interpreter for packaging. The MSI builder uses its `msilib` module. From the repository root, build the application above, then use the official [CPython 3.12.10 Windows embeddable package](https://www.python.org/downloads/release/python-31210/). The packaging script verifies its SHA-256 digest. For an offline build, copy the ZIP into `out` first and omit the download command.

```powershell
$PythonZip = '.\out\python-3.12.10-embed-amd64.zip'
Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip' -OutFile $PythonZip
$Client = '.\out\DuelFrame'
py -3.12-64 .\md-steam\desktop\package.py . "$Client\DuelFrame.exe" "$Client\DuelFrame.Reader.exe" $PythonZip .\out\DuelFrame-Windows-x64.zip
git archive --format=zip --prefix=DuelFrame-Server/ -o .\out\DuelFrame-Server.zip HEAD
py -3.12-64 .\md-steam\desktop-tests\test_bundle.py
$Version = (Get-Item "$Client\DuelFrame.exe").VersionInfo.ProductVersion -replace '\.0$',''
py -3.12-64 .\md-steam\desktop\make_msi.py .\out\DuelFrame-Windows-x64.zip .\out\DuelFrame-x64.msi $Version --server .\out\DuelFrame-Server.zip
```

To include the optional plugin, use the `WithPlugin` build for `$Client` and add `--plugin "$Client\Mods\DuelFrame.Desktop.dll"` to the packaging command. The installer only places the plugin in the application's Mods folder. The `--server` check compares the shared modules and data files with the committed source archive before building the installer. Use only trusted build inputs. The client requires no separate Extra Hand download, MCP service or system Python.
