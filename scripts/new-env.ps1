# Create .env from .env.example, replacing every "change-me" with a random secret.
# Run from the repository folder:  powershell -ExecutionPolicy Bypass -File scripts\new-env.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (Test-Path .env) { Write-Error ".env already exists; not overwriting." }
function New-Secret {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    -join ($bytes | ForEach-Object { $_.ToString("x2") })
}
$lines = Get-Content .env.example | ForEach-Object {
    if ($_ -match '^([A-Z_]+)=change-me$') { "$($Matches[1])=$(New-Secret)" } else { $_ }
}
# UTF-8 without BOM and LF endings, which Docker Compose reads reliably.
[System.IO.File]::WriteAllText((Join-Path (Get-Location) ".env"), (($lines -join "`n") + "`n"))
Write-Host "Created .env with random secrets. First administrator: user admin, password in HUB_PASSWORD."
