# Windows build and test notes

Use Windows x64, Windows PowerShell, .NET Framework 4.x and Python 3.12 x64. Start in a clean checkout. The repository supplies source code, icons generated at build time and a local packaging script. It excludes game libraries, game data, model weights, saved decks and compiled binaries.

## Mouse output in a private Room

Build the desktop app, including the Python client, into a new directory.

```powershell
.\md-steam\desktop\build.ps1 -Destination .\out\DuelFrame
```

Prepare [Master Duel Extra Hand](https://github.com/Lloml/master-duel-extra-hand/tree/7d51dbe87574785cb30b92a3073fd5859dba3a16) separately. Follow its local reader and data setup instructions. In the app, point the Extra Hand setting at the folder containing `md_mcp` and the Python setting at your interpreter. A separate MCP server is unnecessary.

The room follower uses a private offline engine process. Supply a compatible local rule directory with `masterduel_Data/Plugins/x86_64/duel.dll` and the corresponding `sim/Data/CardData` tables. The client validates the supported library in [engine.py](../duelframe/shadow/engine.py) and [diagnose.py](../duelframe/live/diagnose.py). If the version check fails, stop and verify the compatibility of your build before playing. Never distribute game files in a bundle.

## Optional desktop plugin

Only use an authorized test client with an existing MelonLoader .NET 6 setup. Use the .NET 6 SDK with its targeting packs available. In PowerShell set `$GameDir` to that installation. Use a different empty output directory for this build.

```powershell
.\md-steam\desktop\build.ps1 -Destination .\out\WithPlugin -GameDir $GameDir
dotnet run --project .\md-steam\desktop-tests\DesktopTests.csproj -c Release
```

The second command exercises fake game objects. It does not start a duel. For Solo or engine output, copy the new DLL from `out\WithPlugin\Mods` into the authorized test client's Mods directory while it is closed. Use a single input provider at a time. Remove it while the test client is closed to uninstall it. The build script does not install or update the game.

## Check the app

Use a fresh output path for the test. F8 must be available. The test posts a hotkey message only to its own hidden test window and checks the stop file while the Forms thread is blocked. The test also checks language selection, filtering and the frame viewer. No game or model service is required.

```powershell
.\md-steam\desktop-tests\Activity.ps1 -App (Resolve-Path .\out\DuelFrame\DuelFrame.exe).Path -OutDir "$PWD\out\activity"
```

The packaged client's [操作说明](../md-steam/desktop/README.md) also covers importing a YDK, exporting local logs, switching output modes, stopping with F8 and resuming after a focus change. The shortcut stops the current session. Resuming after an explicit stop requires a fresh game.

## Build a local bundle

The desktop build can use an installed Python and a separate Extra Hand checkout. For a self-contained distribution, prepare the official Windows x64 embeddable CPython 3.12 archive, an archive of Extra Hand with its files at the ZIP root, and its compiled reader. Preserve all component licenses. The following command expects the plugin build above and those input paths in PowerShell variables.

```powershell
python .\md-steam\desktop\package.py . .\out\WithPlugin\DuelFrame.exe .\out\WithPlugin\Mods\DuelFrame.Desktop.dll $PythonZip $ExtraHandZip $ReaderExe .\out\DuelFrame-Windows-x64.zip
git archive --format=zip --prefix=DuelFrame-Server/ -o .\out\DuelFrame-Server.zip HEAD
python .\md-steam\desktop-tests\test_bundle.py
py -3.12-64 .\md-steam\desktop\make_msi.py .\out\DuelFrame-Windows-x64.zip .\out\DuelFrame-x64.msi 1.9.9 --server .\out\DuelFrame-Server.zip
```

The optional `--server` check compares every shared runtime module and numeric table with the server ZIP before creating an installer. A mismatch stops the build. Use only trusted build inputs. Check all redistribution permissions before sharing any bundle. The installer is per-user. Its Python runtime runs only the client. The server remains a separate deployment with the standard SDK dependency.
