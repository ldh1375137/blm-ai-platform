param(
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.config\blm-ai-platform\local'),
    [string]$EnvironmentDirectory = (Join-Path $env:LOCALAPPDATA 'blm-ai-platform\prototypes\agent-m0-venv')
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $EnvironmentDirectory 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw '请先按原型说明安装锁定依赖' }
$savedEnvironment = @{}
foreach ($name in @('BLM_M0_MYSQL','BLM_M0_RUNNER','BLM_M0_RUNNER_PASSWORD','PYTHONPATH',
                     'LANGSMITH_TRACING','LANGCHAIN_TRACING_V2')) {
    $savedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
try {
    $suffix = [Guid]::NewGuid().ToString('N').Substring(0,8)
    $database = 'blm_ai_m0_' + (Get-Date -Format 'yyyyMMdd') + '_' + $suffix
    $runner = 'blmai_m0_' + $suffix
    $runnerPassword = [Convert]::ToBase64String([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
    $credential = Import-Clixml -LiteralPath (Join-Path $CredentialDirectory 'mysql-root.credential.xml')
    $mysqlConfig = @{host='127.0.0.1';port=3306;database=$database;username=$credential.UserName;
        password=$credential.GetNetworkCredential().Password;
        public_key_file=(Join-Path $CredentialDirectory 'mysql-server-public-key.pem')}
    $env:PYTHONPATH = Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) 'src'
    $env:LANGSMITH_TRACING = 'false'
    $env:LANGCHAIN_TRACING_V2 = 'false'
    $env:BLM_M0_MYSQL = $mysqlConfig | ConvertTo-Json -Compress
    $env:BLM_M0_RUNNER = $runner
    $env:BLM_M0_RUNNER_PASSWORD = $runnerPassword
    & $python -B -X utf8 (Join-Path $PSScriptRoot 'database.py')
    if ($LASTEXITCODE -ne 0) { throw '原型初始化失败，保留现状供核对，不自动清理数据库' }
    $mysqlConfig.username = $runner
    $mysqlConfig.password = $runnerPassword
    $env:BLM_M0_MYSQL = $mysqlConfig | ConvertTo-Json -Compress
    [Environment]::SetEnvironmentVariable('BLM_M0_RUNNER_PASSWORD', $null, 'Process')
    $credential = $null
    & $python -B -X utf8 -m unittest discover -s $PSScriptRoot -p 'test_m0.py' -v
    if ($LASTEXITCODE -ne 0) { throw 'M0验证存在失败，未清理原型证据' }
} finally {
    foreach ($name in $savedEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $savedEnvironment[$name], 'Process')
    }
    $runnerPassword = $null
    $mysqlConfig = $null
}
