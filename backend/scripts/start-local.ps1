param(
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.config\blm-ai-platform\local'),
    [string]$WmsTestPropertiesFile = 'C:\IdeaProject\blm\wms-api\blm-wms\wms-run\src\main\resources\application-dev.properties'
)

$ErrorActionPreference = 'Stop'
$featureFile = Join-Path $CredentialDirectory 'features.config.json'
$agentDefinitionsEnabled = $false
$agentSandboxEnabled = $false
$agentRuntimeEnabled = $false
if (Test-Path -LiteralPath $featureFile) {
    $features = Get-Content -LiteralPath $featureFile -Raw | ConvertFrom-Json
    if ($features.agent_definitions_enabled -isnot [bool]) { throw '本机功能配置 agent_definitions_enabled 必须为布尔值' }
    $agentDefinitionsEnabled = $features.agent_definitions_enabled
    if ($null -ne $features.agent_sandbox_enabled) {
        if ($features.agent_sandbox_enabled -isnot [bool]) { throw '本机功能配置 agent_sandbox_enabled 必须为布尔值' }
        $agentSandboxEnabled = $features.agent_sandbox_enabled
    }
    if ($null -ne $features.agent_runtime_enabled) {
        if ($features.agent_runtime_enabled -isnot [bool]) { throw '本机功能配置 agent_runtime_enabled 必须为布尔值' }
        $agentRuntimeEnabled = $features.agent_runtime_enabled
    }
}
if ($agentSandboxEnabled -and -not $agentDefinitionsEnabled) { throw '沙箱任务须先启用Agent定义管理' }
if ($agentRuntimeEnabled -and -not $agentDefinitionsEnabled) { throw '正式任务须先启用Agent定义管理' }
$backendDirectory = Split-Path $PSScriptRoot -Parent
$pythonExecutable = Join-Path $backendDirectory '.venv\Scripts\python.exe'
$serviceDefinitions = @(
    @{ Name = 'platform-gateway'; Module = 'platform_gateway'; Port = 9000; Account = 'blmai_platform' },
    @{ Name = 'auth-service'; Module = 'auth_service'; Port = 9001; Account = 'blmai_auth' },
    @{ Name = 'mcp-gateway'; Module = 'mcp_gateway'; Port = 9002; Account = 'blmai_mcp' },
    @{ Name = 'business-mcp'; Module = 'business_mcp'; Port = 9004 }
)
if ($agentRuntimeEnabled) {
    $serviceDefinitions += @{ Name = 'agent-worker'; Module = 'workers.agent_runtime'; Port = 0; Account = 'blmai_agent_worker' }
}
foreach ($service in $serviceDefinitions) {
    if ($service.Port -and (Get-NetTCPConnection -LocalPort $service.Port -State Listen -ErrorAction SilentlyContinue)) {
        throw ('端口已被占用，请先停止对应服务：' + $service.Port)
    }
}
$redisCredential = Import-Clixml -LiteralPath (Join-Path $CredentialDirectory 'redis.credential.xml')
$publicKeyFile = Join-Path $CredentialDirectory 'mysql-server-public-key.pem'
if (-not (Test-Path -LiteralPath $pythonExecutable) -or -not (Test-Path -LiteralPath $publicKeyFile)) {
    throw '虚拟环境或服务器公钥文件不存在'
}
$serviceSecrets = @{}
$random = [Security.Cryptography.RandomNumberGenerator]::Create()
try {
    foreach ($source in $serviceDefinitions) {
        foreach ($target in $serviceDefinitions) {
            if ($source.Name -ne $target.Name) {
                $bytes = New-Object byte[] 32
                $random.GetBytes($bytes)
                $serviceSecrets[$source.Name + '>' + $target.Name] = [Convert]::ToBase64String($bytes)
            }
        }
    }
} finally {
    $random.Dispose()
}
$preparedServices = @()
foreach ($service in $serviceDefinitions) {
    $callers = @{}
    $targets = @{}
    foreach ($peer in $serviceDefinitions) {
        if ($peer.Name -ne $service.Name) {
            if ($service.Name -eq 'business-mcp' -or $peer.Name -eq 'business-mcp') {
                if ($service.Name -eq 'mcp-gateway' -or $peer.Name -eq 'mcp-gateway') {
                    $outbound = if ($service.Name -eq 'mcp-gateway') { 'business:tools' } else { 'business:catalog:read' }
                    $inbound = if ($service.Name -eq 'mcp-gateway') { 'business:catalog:read' } else { 'business:tools' }
                    $callers[$peer.Name] = @{ secret = $serviceSecrets[$peer.Name + '>' + $service.Name]; scopes = @($inbound) }
                    $targets[$peer.Name] = @{ url = ('http://127.0.0.1:' + $peer.Port); secret = $serviceSecrets[$service.Name + '>' + $peer.Name]; scopes = @($outbound) }
                }
                continue
            }
            if ($peer.Name -eq 'agent-worker') {
                if ($service.Name -eq 'platform-gateway') { $callers[$peer.Name] = @{ secret = $serviceSecrets['agent-worker>platform-gateway']; scopes = @('agent:execute') } }
                continue
            }
            if ($service.Name -eq 'agent-worker') {
                if ($peer.Name -eq 'platform-gateway') { $targets[$peer.Name] = @{ url = ('http://127.0.0.1:' + $peer.Port); secret = $serviceSecrets['agent-worker>platform-gateway']; scopes = @('agent:execute') } }
                continue
            }
            $callerScopes = @('service:inspect')
            $targetScopes = @('service:inspect')
            if ($service.Name -eq 'auth-service' -and $peer.Name -eq 'platform-gateway') { $callerScopes += 'auth:session:inspect', 'auth:principal:inspect' }
            if ($service.Name -eq 'platform-gateway' -and $peer.Name -eq 'auth-service') { $targetScopes += 'auth:session:inspect', 'auth:principal:inspect' }
            if ($service.Name -eq 'platform-gateway' -and $peer.Name -eq 'mcp-gateway') { $targetScopes += 'mcp:gateway'; $callerScopes += 'mcp:principal:inspect' }
            if ($service.Name -eq 'mcp-gateway' -and $peer.Name -eq 'platform-gateway') { $callerScopes += 'mcp:gateway'; $targetScopes += 'mcp:principal:inspect' }
            if ($service.Name -eq 'platform-gateway' -and $peer.Name -eq 'mcp-gateway') { $targetScopes += 'agent:tools'; $callerScopes += 'agent:principal:inspect' }
            if ($service.Name -eq 'mcp-gateway' -and $peer.Name -eq 'platform-gateway') { $callerScopes += 'agent:tools'; $targetScopes += 'agent:principal:inspect' }
            $callers[$peer.Name] = @{ secret = $serviceSecrets[$peer.Name + '>' + $service.Name]; scopes = $callerScopes }
            $targets[$peer.Name] = @{ url = ('http://127.0.0.1:' + $peer.Port); secret = $serviceSecrets[$service.Name + '>' + $peer.Name]; scopes = $targetScopes }
        }
    }
    if ($service.Name -eq 'agent-worker') {
        $callers = @{}
        foreach ($peerName in @($targets.Keys)) { if ($peerName -ne 'platform-gateway') { $targets.Remove($peerName) } }
    }
    $prefix = 'BLM_' + $service.Name.ToUpper().Replace('-', '_') + '_'
    $variables = @{}
    $variables[$prefix + 'ENVIRONMENT'] = 'local'
    $variables[$prefix + 'STORAGE_REQUIRED'] = 'true'
    $variables[$prefix + 'AGENT_DEFINITIONS_ENABLED'] = $agentDefinitionsEnabled.ToString().ToLowerInvariant()
    $variables[$prefix + 'AGENT_RUNTIME_ENABLED'] = $agentRuntimeEnabled.ToString().ToLowerInvariant()
    if ($service.Name -eq 'platform-gateway') {
        $variables[$prefix + 'AGENT_SANDBOX_ENABLED'] = $agentSandboxEnabled.ToString().ToLowerInvariant()
    }
    if ($service.Name -ne 'business-mcp') {
        $mysqlCredential = Import-Clixml -LiteralPath (Join-Path $CredentialDirectory ($service.Account + '.credential.xml'))
        $variables[$prefix + 'MYSQL'] = @{ host = '127.0.0.1'; port = 3306; database = 'blm_ai_platform'; username = $mysqlCredential.UserName; password = $mysqlCredential.GetNetworkCredential().Password; server_public_key_file = $publicKeyFile } | ConvertTo-Json -Compress
        $variables[$prefix + 'REDIS'] = @{ host = '127.0.0.1'; port = 6379; database = 0; username = $redisCredential.UserName; password = $redisCredential.GetNetworkCredential().Password } | ConvertTo-Json -Compress
    }
    $variables[$prefix + 'TRUSTED_CALLERS'] = $callers | ConvertTo-Json -Depth 4 -Compress
    $variables[$prefix + 'INTERNAL_TARGETS'] = $targets | ConvertTo-Json -Depth 4 -Compress
    if ($service.Name -eq 'mcp-gateway' -and (Test-Path -LiteralPath $WmsTestPropertiesFile)) {
        $variables[$prefix + 'WMS_TEST_PROPERTIES_FILE'] = $WmsTestPropertiesFile
    }
    $masterCredentialFile = Join-Path $CredentialDirectory 'models.master.credential.xml'
    $passwordMasterFile = Join-Path $CredentialDirectory 'business-password.master.credential.xml'
    if ($service.Name -eq 'mcp-gateway' -and (Test-Path -LiteralPath $passwordMasterFile)) {
        $variables[$prefix + 'BUSINESS_PASSWORD_MASTER_KEY'] = (Import-Clixml -LiteralPath $passwordMasterFile).GetNetworkCredential().Password
    }
    $businessMasterFile = Join-Path $CredentialDirectory 'business-token.master.credential.xml'
    if ($service.Name -eq 'mcp-gateway' -and (Test-Path -LiteralPath $businessMasterFile)) {
        $businessMaster = Import-Clixml -LiteralPath $businessMasterFile
        $variables[$prefix + 'BUSINESS_TOKEN_MASTER_KEY'] = $businessMaster.GetNetworkCredential().Password
        $businessMaster = $null
    }
    if ($service.Name -eq 'platform-gateway' -and (Test-Path -LiteralPath $masterCredentialFile)) {
        $masterCredential = Import-Clixml -LiteralPath $masterCredentialFile
        $variables[$prefix + 'MODEL_CREDENTIALS_MASTER_KEY'] = $masterCredential.GetNetworkCredential().Password
        $masterCredential = $null
    }
    if ($service.Name -eq 'auth-service') {
        $feishuConfigFile = Join-Path $CredentialDirectory 'feishu.config.json'
        $feishuSecretFile = Join-Path $CredentialDirectory 'feishu.app.credential.xml'
        if (Test-Path -LiteralPath $feishuConfigFile) {
            $feishuConfig = Get-Content -LiteralPath $feishuConfigFile -Raw | ConvertFrom-Json
            foreach ($field in @('app_id', 'tenant_key', 'redirect_uri', 'bootstrap_admin_open_id')) {
                if ($null -ne $feishuConfig.$field) {
                    $variables[$prefix + 'FEISHU_' + $field.ToUpper()] = [string]$feishuConfig.$field
                }
            }
        }
        if (Test-Path -LiteralPath $feishuSecretFile) {
            $feishuCredential = Import-Clixml -LiteralPath $feishuSecretFile
            $variables[$prefix + 'FEISHU_APP_SECRET'] = $feishuCredential.GetNetworkCredential().Password
            $feishuCredential = $null
        }
    }
    $preparedServices += @{ Service = $service; Variables = $variables }
}
$runDirectory = Join-Path $env:LOCALAPPDATA ('blm-ai-platform\runs\' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $runDirectory -Force | Out-Null
$startedServices = @()
try {
    foreach ($prepared in $preparedServices) {
        $service = $prepared.Service
        $previousVariables = @{}
        try {
            foreach ($name in $prepared.Variables.Keys) {
                $previousVariables[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
                [Environment]::SetEnvironmentVariable($name, $prepared.Variables[$name], 'Process')
            }
            $stdout = Join-Path $runDirectory ($service.Name + '.stdout.log')
            $stderr = Join-Path $runDirectory ($service.Name + '.stderr.log')
            $arguments = if ($service.Name -eq 'agent-worker') { @('-X', 'utf8', '-B', '-m', 'blm_ai_platform.workers.agent_runtime') } else { @('-X', 'utf8', '-m', 'uvicorn', ('blm_ai_platform.' + $service.Module + '.app:app'), '--host', '127.0.0.1', '--port', [string]$service.Port, '--no-access-log') }
            $process = Start-Process -FilePath $pythonExecutable -ArgumentList $arguments -WorkingDirectory $backendDirectory -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
            $startedServices += [pscustomobject]@{ Service = $service.Name; Port = $service.Port; ProcessId = $process.Id; Stdout = $stdout; Stderr = $stderr }
        } finally {
            foreach ($name in $previousVariables.Keys) {
                [Environment]::SetEnvironmentVariable($name, $previousVariables[$name], 'Process')
            }
        }
    }
} finally {
    $startedServices | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath (Join-Path $runDirectory 'processes.json') -Encoding utf8
    foreach ($prepared in $preparedServices) { $prepared.Variables.Clear() }
    $serviceSecrets.Clear()
}
$startedServices | Select-Object Service, Port, ProcessId | Format-Table -AutoSize
Write-Output ('启动已发起，使用 /readyz 确认存储就绪；日志目录：' + $runDirectory)
