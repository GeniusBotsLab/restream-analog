[CmdletBinding()]
param(
  [string] $PublisherIp
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSCommandPath
$Secrets = Join-Path $Root 'secrets.env'
$MediaMtxConfig = Join-Path $Root 'mediamtx.yml'
$ConnectionFile = Join-Path $Root 'remote-obs-connection.local.env'

function Read-SetFile([string] $Path) {
  $values = @{}
  if (-not (Test-Path $Path)) { return $values }

  foreach ($line in Get-Content $Path) {
    if ($line -match '^set\s+"([A-Za-z_][A-Za-z0-9_]*)=(.*)"$') {
      $values[$matches[1]] = $matches[2]
    }
  }
  return $values
}

function Resolve-PublisherIp([string] $RequestedIp) {
  $candidate = $RequestedIp
  if ([string]::IsNullOrWhiteSpace($candidate)) {
    $connection = Read-SetFile $ConnectionFile
    $candidate = $connection['OBS_REMOTE_PUBLISHER_IP']
  }
  if ([string]::IsNullOrWhiteSpace($candidate)) {
    $candidate = $env:OBS_REMOTE_PUBLISHER_IP
  }
  if ([string]::IsNullOrWhiteSpace($candidate)) {
    return '127.0.0.1'
  }

  $parsedIp = $null
  if (-not [System.Net.IPAddress]::TryParse($candidate, [ref] $parsedIp)) {
    throw 'PublisherIp must be a valid IP address.'
  }
  return $parsedIp.ToString()
}

Write-Host 'REMOTE OBS RECEIVER — READINESS CHECK' -ForegroundColor Cyan

$allowedIp = Resolve-PublisherIp $PublisherIp
$media = Get-Process mediamtx -ErrorAction SilentlyContinue
Write-Host "MediaMTX process: $(if ($media) { 'RUNNING' } else { 'STOPPED' })"

$config = Get-Content $MediaMtxConfig -Raw
Write-Host "RTMP listener configured: $($config -match 'rtmpAddress:\s*0\.0\.0\.0:1935')"
Write-Host "Allowed OBS source IP: $allowedIp"

$ruleName = 'Stream Router RTMP from approved OBS'
$rule = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
if ($rule) {
  $address = $rule | Get-NetFirewallAddressFilter
  $port = $rule | Get-NetFirewallPortFilter
  Write-Host "Firewall rule: ENABLED; TCP $($port.LocalPort); remote IP $($address.RemoteAddress)" -ForegroundColor Green
} else {
  Write-Host 'Firewall rule: MISSING' -ForegroundColor Red
}

if (Test-Path $Secrets) {
  $secretsText = Get-Content $Secrets -Raw
  foreach ($name in 'RTMP_PUBLISH_USER', 'RTMP_PUBLISH_PASS') {
    $match = [regex]::Match($secretsText, "(?m)^set\s+`"$name=(.*)`"\s*$")
    Write-Host "$name configured: $($match.Success -and -not [string]::IsNullOrWhiteSpace($match.Groups[1].Value))"
  }
} else {
  Write-Host 'secrets.env: MISSING' -ForegroundColor Red
}

Write-Host "Local OBS connection file: $(if (Test-Path $ConnectionFile) { 'READY' } else { 'MISSING (loopback-only default)' })"
Write-Host ''
Write-Host 'OBS settings are in remote-obs-connection.local.env:' -ForegroundColor Yellow
Write-Host '  Server:       OBS_REMOTE_RTMP_SERVER'
Write-Host '  Stream key:   OBS_REMOTE_RTMP_KEY'
Write-Host '  Publisher IP: OBS_REMOTE_PUBLISHER_IP'
Write-Host 'The key is deliberately not printed by this check.' -ForegroundColor DarkGray
