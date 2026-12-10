param([Parameter(Mandatory)][string]$Python,[Parameter(Mandatory)][string]$Build)
$ErrorActionPreference='Stop'
$repo=Split-Path $PSScriptRoot
$Build=[IO.Path]::GetFullPath($Build)
New-Item -ItemType Directory -Force -Path $Build | Out-Null
$compiler=Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$wpf=Join-Path (Split-Path $compiler) 'WPF'
$media=Join-Path $Build 'ArtArchiveMedia.exe'
Push-Location $repo
try {
    $mediaSource=(Resolve-Path -LiteralPath 'desktop/ArtArchiveMedia.cs').Path
    & $compiler '/nologo' '/codepage:65001' '/target:winexe' '/optimize+' "/reference:$wpf\WindowsBase.dll" "/reference:$wpf\PresentationCore.dll" "/reference:$wpf\PresentationFramework.dll" '/reference:System.Xaml.dll' "/out:$media" $mediaSource
    if ($LASTEXITCODE -ne 0) { throw 'Media helper compilation failed.' }
    & $Python -m PyInstaller --noconfirm --clean --onefile --windowed --name ArtArchive-Public --paths $repo `
        --icon "$PSScriptRoot/ArtArchive.ico" --add-binary "$media;desktop" `
        --add-data "$PSScriptRoot/ArtArchive.ico;desktop" --add-data "$PSScriptRoot/sidebar_icons;desktop/sidebar_icons" --add-data "$PSScriptRoot/skills_bundle;desktop/skills_bundle" `
        --add-data "$PSScriptRoot/public-config.json;desktop" --add-data "$PSScriptRoot/update-public.key;desktop" `
        --add-data "$PSScriptRoot/portable/portable-public.xml;desktop/portable" `
        --distpath $Build --workpath "$Build/pyi" --specpath $Build "$PSScriptRoot/main.py"
    if ($LASTEXITCODE -ne 0) { throw 'Public test build failed.' }
} finally { Pop-Location }
