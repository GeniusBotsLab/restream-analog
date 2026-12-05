[CmdletBinding()]
param(
  [string] $PublisherIp
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSCommandPath
$TemplatePath = Join-Path $Root 'mediamtx.yml'
$SecretsPath = Join-Path $Root 'secrets.env'
$ConnectionPath = Join-Path $Root 'remote-obs-connection.local.env'
$RuntimePath = Join-Path $Root 'mediamtx.runtime.yml'
$BinaryPath = Join-Path $Root 'bin\mediamtx\mediamtx.exe'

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
    $connection = Read-SetFile $ConnectionPath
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

if (-not (Test-Path $TemplatePath)) { throw 'Missing mediamtx.yml.' }
if (-not (Test-Path $SecretsPath)) { throw 'Missing local secrets.env.' }
if (-not (Test-Path $BinaryPath)) { throw 'Missing MediaMTX binary.' }

$values = Read-SetFile $SecretsPath
foreach ($name in 'RTMP_PUBLISH_USER', 'RTMP_PUBLISH_PASS') {
  if (-not $values.ContainsKey($name) -or [string]::IsNullOrWhiteSpace($values[$name])) {
    throw "Missing $name in local secrets.env."
  }
}

$publisherIp = Resolve-PublisherIp $PublisherIp
$config = Get-Content $TemplatePath -Raw
$config = $config.Replace('${RTMP_PUBLISH_USER}', $values['RTMP_PUBLISH_USER'])
$config = $config.Replace('${RTMP_PUBLISH_PASS}', $values['RTMP_PUBLISH_PASS'])

$publisherIpPattern = [regex]'(?m)(# OBS_PUBLISHER_IP:.*\r?\n\s*ips:\s*)\["127\.0\.0\.1"\]'
$config = $publisherIpPattern.Replace(
  $config,
  [System.Text.RegularExpressions.MatchEvaluator]{
    param($match)
    $match.Groups[1].Value + '["' + $publisherIp + '"]'
  }
)

if ($config -match '\$\{[A-Za-z_][A-Za-z0-9_]*\}') {
  throw 'MediaMTX configuration still contains an unresolved environment placeholder.'
}

[System.IO.File]::WriteAllText($RuntimePath, $config, (New-Object System.Text.UTF8Encoding($false)))

Get-Process mediamtx -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Process -FilePath $BinaryPath -ArgumentList 'mediamtx.runtime.yml' -WorkingDirectory $Root -WindowStyle Hidden | Out-Null
Write-Output "MediaMTX started; OBS publisher IP: $publisherIp"
