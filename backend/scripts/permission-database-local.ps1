param(
    [ValidateSet('backup','grants','readback')][string]$Operation = 'backup',
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.config\blm-ai-platform\local')
)

$ErrorActionPreference = 'Stop'
$backendDirectory = Split-Path $PSScriptRoot -Parent
$accountFile = if ($Operation -eq 'grants') { 'mysql-root.credential.xml' } else { 'blmai_migrate.credential.xml' }
$credential = Import-Clixml -LiteralPath (Join-Path $CredentialDirectory $accountFile)
$previousConfig = [Environment]::GetEnvironmentVariable('BLM_MIGRATION_MYSQL','Process')
try {
    $config = @{ host='127.0.0.1';port=3306;database='blm_ai_platform';username=$credential.UserName;password=$credential.GetNetworkCredential().Password;server_public_key_file=(Join-Path $CredentialDirectory 'mysql-server-public-key.pem') } | ConvertTo-Json -Compress
    [Environment]::SetEnvironmentVariable('BLM_MIGRATION_MYSQL',$config,'Process')
    & (Join-Path $backendDirectory '.venv\Scripts\python.exe') -X utf8 -B (Join-Path $PSScriptRoot 'permission-database-local.py') $Operation
    if ($LASTEXITCODE -ne 0) { throw '权限数据库操作未完成，不应直接重试迁移，请先核对回读结果' }
} finally {
    [Environment]::SetEnvironmentVariable('BLM_MIGRATION_MYSQL',$previousConfig,'Process')
    $credential=$null
    $config=$null
}
