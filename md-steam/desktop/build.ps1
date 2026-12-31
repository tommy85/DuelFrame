param(
    [string]$Destination = (Join-Path $PSScriptRoot 'out'),
    [string]$GameDir,
    [string]$Dotnet = 'dotnet',
    [switch]$AppOnly
)
$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$package = [IO.Path]::GetFullPath($Destination)
if ((Test-Path -LiteralPath $package) -and (Get-ChildItem -LiteralPath $package -Force)) {
    throw 'Please choose an empty output directory'
}
New-Item -ItemType Directory -Force $package | Out-Null
$files = (Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs').FullName
$icon = Join-Path $package 'DuelFrame.ico'
& (Join-Path $PSScriptRoot 'icon.ps1') $icon
& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 /optimize+ /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll /r:System.IO.Compression.dll /r:System.Security.dll "/win32icon:$icon" "/out:$package\DuelFrame.exe" $files
if ($LASTEXITCODE) { throw 'DuelFrame build failed' }
$reader = Join-Path $package 'DuelFrame.Reader.exe'
& $compiler /nologo /codepage:65001 /target:exe /platform:x64 /optimize+ /r:System.Web.Extensions.dll "/out:$reader" "$PSScriptRoot\..\desktop-reader\MemoryHost.cs"
if ($LASTEXITCODE) { throw 'DuelFrame reader build failed' }
Copy-Item -LiteralPath "$PSScriptRoot\..\desktop-reader\LICENSE" -Destination "$package\LICENSE.reader.txt"
$hello = & $reader --self-test
if ($LASTEXITCODE -or -not $hello) { throw 'DuelFrame reader self-test failed' }
$fixture = $hello | ConvertFrom-Json
if (-not $fixture.ready -or $fixture.protocol -ne 1 -or -not $fixture.fixture) {
    throw 'Unexpected reader self-test output'
}
Copy-Item -LiteralPath "$PSScriptRoot\launch.py" -Destination $package -Force
Copy-Item -LiteralPath "$PSScriptRoot\README.md" -Destination $package -Force
$notices = Join-Path $PSScriptRoot '..\..'
if (-not (Test-Path -LiteralPath "$notices\THIRD_PARTY_NOTICES.md")) {
    $notices = Join-Path $notices 'duelframe'
}
Copy-Item -LiteralPath "$notices\LICENSE" -Destination $package -Force
Copy-Item -LiteralPath "$notices\THIRD_PARTY_NOTICES.md" -Destination $package -Force
if (-not $AppOnly) {
    $source = Join-Path $PSScriptRoot '..\..\duelframe'
    $dest = Join-Path $package 'duelframe'
    New-Item -ItemType Directory -Path $dest | Out-Null
    Get-ChildItem -LiteralPath $source -Exclude 'tests','__pycache__','*.pyc' |
        Where-Object { $_.Name -notin @('tests','__pycache__') } |
        Copy-Item -Destination $dest -Recurse
    if ($GameDir) {
        & $Dotnet build "$PSScriptRoot\..\desktop-plugin\DuelFrame.Desktop.csproj" -c Release "-p:GameDir=$GameDir"
        if ($LASTEXITCODE) { throw 'DuelFrame plugin build failed' }
        $mods = Join-Path $package 'Mods'
        New-Item -ItemType Directory -Path $mods -Force | Out-Null
        Copy-Item -LiteralPath "$PSScriptRoot\..\desktop-plugin\bin\Release\net6.0\DuelFrame.Desktop.dll" -Destination $mods
        $digest = (Get-FileHash -LiteralPath (Join-Path $mods 'DuelFrame.Desktop.dll') -Algorithm SHA256).Hash.ToLowerInvariant()
        Set-Content -LiteralPath (Join-Path $package 'SHA256SUMS') -Value "$digest  Mods/DuelFrame.Desktop.dll" -Encoding ASCII
    }
}
Write-Output "Built $package\DuelFrame.exe"
