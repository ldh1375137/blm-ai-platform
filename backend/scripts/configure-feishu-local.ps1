param(
    [string]$TenantKey = '',
    [string]$AdminOpenId = '',
    [string]$AppId = 'cli_aba2518c4bf8dd1b',
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.config\blm-ai-platform\local')
)

$ErrorActionPreference = 'Stop'
$configFile = Join-Path $CredentialDirectory 'feishu.config.json'
$secretFile = Join-Path $CredentialDirectory 'feishu.app.credential.xml'
if (Test-Path -LiteralPath $configFile) {
    $existing = Get-Content -LiteralPath $configFile -Raw | ConvertFrom-Json
    if (-not $TenantKey) { $TenantKey = [string]$existing.tenant_key }
    if (-not $AdminOpenId) { $AdminOpenId = [string]$existing.bootstrap_admin_open_id }
    if ($existing.app_id -cne $AppId -or $existing.tenant_key -cne $TenantKey -or
        $existing.bootstrap_admin_open_id -cne $AdminOpenId) {
        throw '参数与已有飞书身份配置不一致，请先核对原文件'
    }
}
if ($AdminOpenId -notmatch '^ou_[A-Za-z0-9_-]+$' -or $AdminOpenId.Length -gt 80 -or
    [string]::IsNullOrWhiteSpace($TenantKey) -or $TenantKey.Length -gt 80 -or
    $AppId -notmatch '^cli_[A-Za-z0-9]+$' -or $AppId.Length -gt 80) {
    throw '请提供有效的应用ID、企业tenant_key及该应用内管理员open_id'
}
if (Test-Path -LiteralPath $secretFile) {
    throw '本机已有飞书加密凭据；请先核对并自行备份原文件后再配置'
}
$secret = Read-Host '飞书 App Secret（隐藏输入，仅保存在本机加密凭据中）' -AsSecureString
if ($secret.Length -eq 0) { throw 'App Secret不能为空' }
New-Item -ItemType Directory -Path $CredentialDirectory -Force | Out-Null
$credential = New-Object System.Management.Automation.PSCredential($AppId, $secret)
try {
    $credential | Export-Clixml -LiteralPath $secretFile
    @{
        app_id = $AppId
        tenant_key = $TenantKey
        bootstrap_admin_open_id = $AdminOpenId
        redirect_uri = 'http://192.168.2.235:5137/api/v1/auth/feishu/callback'
    } | ConvertTo-Json | Set-Content -LiteralPath $configFile -Encoding utf8
} finally {
    $credential = $null
    $secret.Dispose()
}
Write-Output '飞书本机配置已保存；需完成数据库迁移和最小授权后再重启服务。'
