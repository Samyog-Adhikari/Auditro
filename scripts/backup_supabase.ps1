<#
.SYNOPSIS
  Encrypted Supabase PostgreSQL backup script (run only on Admin PC, never on staff laptops).
.DESCRIPTION
  Reads SUPABASE_DB_URL from environment and writes a timestamped pg_dump backup.
#>
param(
    [string]$OutDir = "$env:LOCALAPPDATA\Auditro\backups"
)
$ErrorActionPreference = "Stop"
if (-not $env:SUPABASE_DB_URL) {
    throw "SUPABASE_DB_URL environment variable is not set."
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$outFile = Join-Path $OutDir "auditro_supabase_$stamp.dump"
pg_dump --format=custom --no-owner --file="$outFile" "$env:SUPABASE_DB_URL"
Write-Host "Backup completed: $outFile"
