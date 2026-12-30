param(
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.config\blm-ai-platform\local'),
    [switch]$PasswordKey
)

$ErrorActionPreference = 'Stop'
$purpose = if ($PasswordKey) { 'business-password' } else { 'business-token' }
$secretFile = Join-Path $CredentialDirectory "$purpose.master.credential.xml"
if (Test-Path -LiteralPath $secretFile) {
    throw '本机已有对应加密主密钥，不覆盖原文件'
}
New-Item -ItemType Directory -Path $CredentialDirectory -Force | Out-Null
$randomBytes = New-Object byte[] 32
$generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $generator.GetBytes($randomBytes) } finally { $generator.Dispose() }
$encodedKey = [Convert]::ToBase64String($randomBytes).Replace('+', '-').Replace('/', '_')
$secureKey = ConvertTo-SecureString $encodedKey -AsPlainText -Force
try {
    $credential = New-Object System.Management.Automation.PSCredential("$purpose-master", $secureKey)
    $credential | Export-Clixml -LiteralPath $secretFile -NoClobber
} finally {
    [Array]::Clear($randomBytes, 0, $randomBytes.Length)
    $encodedKey = $null
    $credential = $null
    $secureKey.Dispose()
}
Write-Output '业务授权加密主密钥已保存为当前Windows用户保护的本机凭据；重启MCP服务后生效'
