param([string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.config\blm-ai-platform\local'))

$ErrorActionPreference = 'Stop'
$backendDirectory = Split-Path $PSScriptRoot -Parent
$migrationCredential = Import-Clixml -LiteralPath (Join-Path $CredentialDirectory 'blmai_migrate.credential.xml')
$adminCredential = Import-Clixml -LiteralPath (Join-Path $CredentialDirectory 'admin-login-20261222-151846.credential.xml')
$previousMigration = [Environment]::GetEnvironmentVariable('BLM_MIGRATION_MYSQL', 'Process')
$previousAdmin = [Environment]::GetEnvironmentVariable('BLM_VERIFY_ADMIN', 'Process')
try {
    $env:BLM_MIGRATION_MYSQL = @{host='127.0.0.1';port=3306;database='blm_ai_platform';username=$migrationCredential.UserName;password=$migrationCredential.GetNetworkCredential().Password;server_public_key_file=(Join-Path $CredentialDirectory 'mysql-server-public-key.pem')} | ConvertTo-Json -Compress
    $env:BLM_VERIFY_ADMIN = @{username=$adminCredential.UserName;password=$adminCredential.GetNetworkCredential().Password} | ConvertTo-Json -Compress
    Push-Location -LiteralPath (Split-Path $backendDirectory -Parent)
    try {
        & (Join-Path $backendDirectory '.venv\Scripts\python.exe') -X utf8 -B (Join-Path $PSScriptRoot 'verify-permissions-local.py')
        if ($LASTEXITCODE -ne 0) { throw '权限验收未全部通过，请查看脱敏results.json' }
    } finally { Pop-Location }
} finally {
    [Environment]::SetEnvironmentVariable('BLM_MIGRATION_MYSQL', $previousMigration, 'Process')
    [Environment]::SetEnvironmentVariable('BLM_VERIFY_ADMIN', $previousAdmin, 'Process')
    $migrationCredential = $null
    $adminCredential = $null
}
