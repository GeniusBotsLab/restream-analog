[CmdletBinding()]
param(
  [switch] $Watch,
  [string] $PublisherIp
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSCommandPath
$ConnectionFile = Join-Path $Root 'remote-obs-connection.local.env'
$LogPaths = @(
  (Join-Path $Root 'mediamtx-receiver.out.log'),
  (Join-Path $Root 'mediamtx-receiver.err.log')
)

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

$AllowedIp = Resolve-PublisherIp $PublisherIp

function Show-ReceiverStatus {
  Clear-Host
  Write-Host 'REMOTE OBS RECEIVER — LIVE STATUS' -ForegroundColor Cyan
  Write-Host "Updated: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" -ForegroundColor DarkGray
  Write-Host "Allowed source IP: $AllowedIp" -ForegroundColor DarkGray
  Write-Host ''

  $media = Get-Process mediamtx -ErrorAction SilentlyContinue
  $listener = netstat -ano -p tcp | Select-String '0\.0\.0\.0:1935.*LISTENING'
  $connections = netstat -ano -p tcp | Select-String ':1935' | Where-Object { $_ -notmatch 'LISTENING' }
  $allowedConnection = @($connections | Where-Object { $_ -match [regex]::Escape($AllowedIp) }).Count -gt 0

  Write-Host "MediaMTX process: $(if ($media) { 'RUNNING' } else { 'STOPPED' })" -ForegroundColor $(if ($media) { 'Green' } else { 'Red' })
  Write-Host "RTMP port 1935:    $(if ($listener) { 'LISTENING' } else { 'NOT LISTENING' })" -ForegroundColor $(if ($listener) { 'Green' } else { 'Red' })
  Write-Host "OBS IP connection: $(if ($allowedConnection) { 'CONNECTED' } else { 'WAITING' })" -ForegroundColor $(if ($allowedConnection) { 'Green' } else { 'Yellow' })
  Write-Host ''
  Write-Host 'Last MediaMTX events:' -ForegroundColor Yellow

  $events = foreach ($path in $LogPaths) {
    if (Test-Path $path) { Get-Content $path -Tail 12 }
  }
  if ($events) { $events | Select-Object -Last 12 } else { Write-Host 'No log file yet.' -ForegroundColor DarkGray }

  Write-Host ''
  Write-Host 'Legend: opened + authentication failed = OBS reached server but credentials are wrong.' -ForegroundColor DarkGray
  Write-Host '        publish started = OBS is accepted and sending /live or /live2.' -ForegroundColor DarkGray
}

do {
  Show-ReceiverStatus
  if ($Watch) { Start-Sleep -Seconds 1 }
} while ($Watch)
