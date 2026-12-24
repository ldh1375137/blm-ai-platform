param(
    [switch]$Apply,
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.config\blm-ai-platform\local'),
    [string]$BackupDirectory = (Join-Path $env:LOCALAPPDATA 'blm-ai-platform\backups\phase1-business-catalog')
)

$ErrorActionPreference = 'Stop'
$backendDirectory = Split-Path $PSScriptRoot -Parent
$credential = Import-Clixml -LiteralPath (Join-Path $CredentialDirectory 'blmai_migrate.credential.xml')
$previousConfig = [Environment]::GetEnvironmentVariable('BLM_MIGRATION_MYSQL', 'Process')
try {
    $config = @{ host = '127.0.0.1'; port = 3306; database = 'blm_ai_platform'; username = $credential.UserName; password = $credential.GetNetworkCredential().Password; server_public_key_file = (Join-Path $CredentialDirectory 'mysql-server-public-key.pem') } | ConvertTo-Json -Compress
    [Environment]::SetEnvironmentVariable('BLM_MIGRATION_MYSQL', $config, 'Process')
    $arguments = @('-X', 'utf8', '-B', (Join-Path $PSScriptRoot 'configure-business-catalog.py'), '--backup-directory', $BackupDirectory)
    if ($Apply) { $arguments += '--apply' }
    & (Join-Path $backendDirectory '.venv\Scripts\python.exe') @arguments
    if ($LASTEXITCODE -ne 0) { throw '业务目录配置未成功，请核对输出；不要直接重复执行替换' }
} finally {
    [Environment]::SetEnvironmentVariable('BLM_MIGRATION_MYSQL', $previousConfig, 'Process')
    $credential = $null
    $config = $null
}
