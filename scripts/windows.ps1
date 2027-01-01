#Requires -Version 7.3
[CmdletBinding()]
param([switch]$Install)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if (!$IsWindows -or [Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'X64') {
    throw 'Build from x64 PowerShell on Windows.'
}

if (!$env:VCToolsInstallDir -or $env:VSCMD_ARG_TGT_ARCH -ne 'x64') {
    $locator = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    $vs = & $locator -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (!$vs) { throw 'Install Visual Studio Build Tools with Desktop development with C++.' }
    Import-Module "$vs\Common7\Tools\Microsoft.VisualStudio.DevShell.dll"
    Enter-VsDevShell -VsInstallPath $vs -Arch amd64 -HostArch amd64 -SkipAutomaticLocation | Out-Null
}

function Expand-VerifiedSource($Url, $Hash, $Directory) {
    $archive = "$Directory.zip"
    Invoke-WebRequest -Uri $Url -OutFile $archive
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $Hash) {
        throw "SHA-256 mismatch for $Url"
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $Directory
}

$stage = (New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid()))).FullName
$oldLib, $oldCpu = $env:LIB, $env:BLOOD_CPU
Push-Location "$PSScriptRoot\.."
try {
    Expand-VerifiedSource 'https://github.com/anomalyco/blood/releases/download/v0.0.30/blood-0.0.30-windows-x86_64.zip' `
        'cd2afe5aeeb4a63d72cf7800b27bb349a99b069ddbae7592852778dbf9fddbec' "$stage\blood"
    Expand-VerifiedSource 'https://www.sqlite.org/2025/sqlite-amalgamation-3500400.zip' `
        '1d3049dd0f830a025a53105fc79fd2ab9431aea99e137809d064d8ee8356b032' "$stage\sqlite"
    Expand-VerifiedSource 'https://codeload.github.com/JuliaStrings/utf8proc/zip/refs/tags/v2.10.0' `
        '5819f5b122181e0f60a0e69621023633343ef1257ab2c3b2a9a8e2f427664bee' "$stage\utf8"

    # Match Blood's UCRT so utf8proc allocations can be released by the CLI.
    $utf8 = "$stage\utf8\utf8proc-2.10.0"
    clang.exe -O2 -fms-runtime-lib=dll -DSQLITE_ENABLE_FTS5 -c "$stage\sqlite\sqlite-amalgamation-3500400\sqlite3.c" -o "$stage\sqlite3.obj"
    clang.exe -O2 -fms-runtime-lib=dll -DUTF8PROC_STATIC -c "$utf8\utf8proc.c" -o "$stage\utf8proc.obj"
    foreach ($lib in 'sqlite3', 'utf8proc') {
        llvm-ar.exe rcs "$stage\$lib.lib" "$stage\$lib.obj"
    }
    $env:LIB = "$stage;$oldLib"
    $env:BLOOD_CPU = 'x86-64'
    New-Item -ItemType Directory -Force bin | Out-Null
    & "$stage\blood\bin\blood.exe" build cli.main -o bin\bloodmem.exe
    Copy-Item scripts\update.py bin\bloodmem-update.py
    Copy-Item "$utf8\LICENSE.md" bin\utf8proc-LICENSE.md
    & .\bin\bloodmem.exe version
    if ($Install) {
        $dest = "$env:LOCALAPPDATA\Programs\Bloodmem"
        New-Item -ItemType Directory -Force $dest | Out-Null
        Copy-Item bin\bloodmem.exe, bin\bloodmem-update.py, bin\utf8proc-LICENSE.md $dest
        Write-Output "Installed in $dest. Add that directory to your user PATH."
    }
} finally {
    $env:LIB, $env:BLOOD_CPU = $oldLib, $oldCpu
    Pop-Location
    Remove-Item -LiteralPath $stage -Recurse -Force
}
