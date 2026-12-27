param(
    [string]$Destination = (Join-Path $PSScriptRoot 'out'),
    [string]$GameDir,
    [string]$Dotnet = 'dotnet',
    [switch]$AppOnly
)
$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$package = [IO.Path]::GetFullPath($Destination)
New-Item -ItemType Directory -Force $package | Out-Null
$files = (Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs').FullName
$icon = Join-Path $package 'DuelFrame.ico'
& (Join-Path $PSScriptRoot 'icon.ps1') $icon
& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 /optimize+ /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll /r:System.IO.Compression.dll "/win32icon:$icon" "/out:$package\DuelFrame.exe" $files
if ($LASTEXITCODE) { throw 'DuelFrame build failed' }
Copy-Item -LiteralPath "$PSScriptRoot\launch.py" -Destination $package -Force
Copy-Item -LiteralPath "$PSScriptRoot\README.md" -Destination $package -Force
Copy-Item -LiteralPath "$PSScriptRoot\..\..\LICENSE" -Destination $package -Force
Copy-Item -LiteralPath "$PSScriptRoot\..\..\THIRD_PARTY_NOTICES.md" -Destination $package -Force
if (-not $AppOnly) {
    $source = Join-Path $PSScriptRoot '..\..\duelframe'
    $dest = Join-Path $package 'duelframe'
    if (Test-Path $dest) { throw 'Please choose a new empty output directory' }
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
    }
}
Write-Output "Built $package\DuelFrame.exe"
