param(
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.config\blm-ai-platform\local'),
    [ValidatePattern('^(head|[0-9]{8}_[0-9]{4})$')][string]$Revision = 'head',
    [string]$BusinessToolsFile
)

$ErrorActionPreference = 'Stop'
$backendDirectory = Split-Path $PSScriptRoot -Parent
$credential = Import-Clixml -LiteralPath (Join-Path $CredentialDirectory 'blmai_migrate.credential.xml')
$options = @()
if ($BusinessToolsFile) {
    $source = (Resolve-Path -LiteralPath $BusinessToolsFile -ErrorAction Stop).Path
    $options = @('-x', "business_tools_file=$source")
}
$previousConfig = [Environment]::GetEnvironmentVariable('BLM_MIGRATION_MYSQL', 'Process')
try {
    $config = @{ host = '127.0.0.1'; port = 3306; database = 'blm_ai_platform'; username = $credential.UserName; password = $credential.GetNetworkCredential().Password; server_public_key_file = (Join-Path $CredentialDirectory 'mysql-server-public-key.pem') } | ConvertTo-Json -Compress
    [Environment]::SetEnvironmentVariable('BLM_MIGRATION_MYSQL', $config, 'Process')
    Push-Location -LiteralPath $backendDirectory
    try {
        & (Join-Path $backendDirectory '.venv\Scripts\python.exe') -X utf8 -B -m alembic @options upgrade $Revision
        if ($LASTEXITCODE -ne 0) { throw '迁移未成功，请检查数据库配置和迁移日志' }
    } finally {
        Pop-Location
    }
} finally {
    [Environment]::SetEnvironmentVariable('BLM_MIGRATION_MYSQL', $previousConfig, 'Process')
    $config = $null
}
