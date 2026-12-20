param(
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.config\blm-ai-platform\local')
)

$ErrorActionPreference = 'Stop'
$backendDirectory = Split-Path $PSScriptRoot -Parent
$credential = Import-Clixml -LiteralPath (Join-Path $CredentialDirectory 'blmai_migrate.credential.xml')
$previousConfig = [Environment]::GetEnvironmentVariable('BLM_MIGRATION_MYSQL', 'Process')
try {
    $config = @{ host = '127.0.0.1'; port = 3306; database = 'blm_ai_platform'; username = $credential.UserName; password = $credential.GetNetworkCredential().Password; server_public_key_file = (Join-Path $CredentialDirectory 'mysql-server-public-key.pem') } | ConvertTo-Json -Compress
    [Environment]::SetEnvironmentVariable('BLM_MIGRATION_MYSQL', $config, 'Process')
    Push-Location -LiteralPath $backendDirectory
    try {
        & (Join-Path $backendDirectory '.venv\Scripts\python.exe') -X utf8 -B -m blm_ai_platform.auth_service.bootstrap --local
        if ($LASTEXITCODE -ne 0) { throw '管理员初始化失败，请检查迁移版本和账号状态' }
    } finally {
        Pop-Location
    }
} finally {
    [Environment]::SetEnvironmentVariable('BLM_MIGRATION_MYSQL', $previousConfig, 'Process')
    $config = $null
    $credential = $null
}
