# Installs RoleRadar on Windows, for your user account only and without an administrator password.
# Running it again repairs the program. Your data stays as it is.
# Plain letters only, because older versions of PowerShell read others wrongly.
$ErrorActionPreference = 'Stop'

$Version = '@VERSION@'
$Files = "https://github.com/rohan-hulage/RoleRadar/releases/download/v$Version"
if ($env:ROLERADAR_FILES) { $Files = $env:ROLERADAR_FILES }

function Assert-Worked([string]$Problem) {
    if ($LASTEXITCODE -ne 0) { throw "RoleRadar was not installed: $Problem" }
}

# In a function, so that nothing runs if the download of this script stops halfway.
function Install-RoleRadar {
    Write-Host "This installs RoleRadar $Version. It needs about 700 MB, and can take a few minutes."
    $chrome = 'HKLM:', 'HKCU:' | Where-Object { Test-Path "$_\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe" }
    if (-not $chrome) {
        Write-Host 'Google Chrome was not found. RoleRadar needs it to fill in application forms: https://www.google.com/chrome/'
    }
    $atLogin = (Read-Host 'Should RoleRadar start by itself whenever you log in? [y/N]') -match '^\s*y'

    $known = $env:Path # The folders that your window already knows.
    $env:Path = "$env:USERPROFILE\.local\bin;$known"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host 'Getting uv, the program that installs RoleRadar and Python.'
        powershell -NoProfile -ExecutionPolicy ByPass -Command 'irm https://astral.sh/uv/@UV@/install.ps1 | iex'
        Assert-Worked 'uv could not be installed. The reason is above.'
    }

    $program = Join-Path (uv tool dir --bin) 'roleradar.exe'
    if (Test-Path $program) {
        & $program stop
        Start-Sleep -Seconds 2 # Windows keeps the files of a program for a moment after it has ended.
    }
    uv tool install --force --managed-python --python '@PYTHON@' --constraints "$Files/libraries.txt" "$Files/roleradar-$Version-py3-none-any.whl"
    Assert-Worked 'the reason is above. You can paste the same line again.'
    $uv = (Get-Command uv).Source
    $env:Path = $known
    & $uv tool update-shell # So that a new window knows the command.
    & $program start
    Assert-Worked 'it is installed, but it did not start. The reason is above.'
    & $program at-login $(if ($atLogin) { 'on' } else { 'off' })
    Write-Host 'Later, open a new window to use: roleradar start, stop, status, update or remove'
}

Install-RoleRadar
