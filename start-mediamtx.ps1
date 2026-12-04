[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSCommandPath
$TemplatePath = Join-Path $Root 'mediamtx.yml'
$SecretsPath = Join-Path $Root 'secrets.env'
$RuntimePath = Join-Path $Root 'mediamtx.runtime.yml'
$BinaryPath = Join-Path $Root 'bin\mediamtx\mediamtx.exe'

if (-not (Test-Path $TemplatePath)) { throw 'Missing mediamtx.yml.' }
if (-not (Test-Path $SecretsPath)) { throw 'Missing local secrets.env.' }
if (-not (Test-Path $BinaryPath)) { throw 'Missing MediaMTX binary.' }

$values = @{}
foreach ($line in Get-Content $SecretsPath) {
  if ($line -match '^set\s+"([A-Za-z_][A-Za-z0-9_]*)=(.*)"$') {
    $values[$matches[1]] = $matches[2]
  }
}
foreach ($name in 'RTMP_PUBLISH_USER', 'RTMP_PUBLISH_PASS') {
  if (-not $values.ContainsKey($name) -or [string]::IsNullOrWhiteSpace($values[$name])) {
    throw "Missing $name in local secrets.env."
  }
}

$config = Get-Content $TemplatePath -Raw
$config = $config.Replace('${RTMP_PUBLISH_USER}', $values['RTMP_PUBLISH_USER'])
$config = $config.Replace('${RTMP_PUBLISH_PASS}', $values['RTMP_PUBLISH_PASS'])
[System.IO.File]::WriteAllText($RuntimePath, $config, (New-Object System.Text.UTF8Encoding($false)))

Get-Process mediamtx -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Process -FilePath $BinaryPath -ArgumentList 'mediamtx.runtime.yml' -WorkingDirectory $Root -WindowStyle Hidden | Out-Null
