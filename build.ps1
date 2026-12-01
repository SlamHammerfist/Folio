# Builds dist\FolioApp (signed Python runtime + Folio), and with -Installer also
# dist\Folio-Setup-<version>.exe
# Usage:  .\build.ps1            (stage the app only)
#         .\build.ps1 -Installer (stage + build installer; needs Inno Setup 6)
#
# Folio is started by the bundled, signed pythonw.exe instead of a PyInstaller .exe,
# because Windows Smart App Control blocks unsigned, newly built executables.
param([switch]$Installer)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path .venv)) { python -m venv .venv }
# (call pip through python: Windows app control may block the pip.exe launcher)
.\.venv\Scripts\python -m pip install -q -r requirements.txt

.\.venv\Scripts\python installer\stage.py
if ($LASTEXITCODE -ne 0) { throw "Staging failed" }

if ($Installer) {
    $iscc = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { throw "Inno Setup 6 not found. Install it with: winget install JRSoftware.InnoSetup" }
    # Map a short drive letter so deep paths stay under Windows' 260-char limit.
    $used = (Get-PSDrive -PSProvider FileSystem).Name
    $L = 70..90 | ForEach-Object { [char]$_ } | Where-Object { $used -notcontains "$_" } | Select-Object -Last 1
    subst "${L}:" "$PSScriptRoot"
    try {
        $version = (Select-String -Path folio\__init__.py -Pattern 'APP_VERSION = "([^"]+)"').Matches[0].Groups[1].Value
        & $iscc /Q "/DAppVersion=$version" "${L}:\installer\folio.iss"
        if ($LASTEXITCODE -ne 0) { throw "Installer build failed" }
    } finally {
        subst "${L}:" /D
    }
    Write-Host "Built installer in $PSScriptRoot\dist"
}
