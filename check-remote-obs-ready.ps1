[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSCommandPath
$Secrets = Join-Path $Root 'secrets.env'
$MediaMtxConfig = Join-Path $Root 'mediamtx.yml'
$ConnectionFile = Join-Path $Root 'remote-obs-connection.local.env'

Write-Host 'REMOTE OBS RECEIVER — READINESS CHECK' -ForegroundColor Cyan

$media = Get-Process mediamtx -ErrorAction SilentlyContinue
Write-Host "MediaMTX process: $(if ($media) { 'RUNNING' } else { 'STOPPED' })"

$config = Get-Content $MediaMtxConfig -Raw
Write-Host "RTMP listener configured: $($config -match 'rtmpAddress:\s*0\.0\.0\.0:1935')"
Write-Host "Allowed OBS source IP: $($config -match 'ips:\s*\[""89\.149\.89\.28""\]')"

$ruleName = 'Stream Router RTMP from approved OBS'
$rule = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
if ($rule) {
  $address = $rule | Get-NetFirewallAddressFilter
  $port = $rule | Get-NetFirewallPortFilter
  Write-Host "Firewall rule: ENABLED; TCP $($port.LocalPort); remote IP $($address.RemoteAddress)" -ForegroundColor Green
} else {
  Write-Host 'Firewall rule: MISSING' -ForegroundColor Red
}

$secretsText = Get-Content $Secrets -Raw
foreach ($name in 'RTMP_PUBLISH_USER', 'RTMP_PUBLISH_PASS') {
  $match = [regex]::Match($secretsText, "(?m)^set\s+`"$name=(.*)`"\s*$")
  Write-Host "$name configured: $($match.Success -and -not [string]::IsNullOrWhiteSpace($match.Groups[1].Value))"
}

Write-Host "Local OBS connection file: $(if (Test-Path $ConnectionFile) { 'READY' } else { 'MISSING' })"
Write-Host ''
Write-Host 'OBS settings are in remote-obs-connection.local.env:' -ForegroundColor Yellow
Write-Host '  Server:     OBS_REMOTE_RTMP_SERVER'
Write-Host '  Stream key: OBS_REMOTE_RTMP_KEY'
Write-Host 'The key is deliberately not printed by this check.' -ForegroundColor DarkGray
