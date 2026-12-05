[CmdletBinding()]
param(
  [ValidateSet('once', 'watch', 'status', 'stop')]
  [string] $Action = 'watch',
  [int] $IntervalSeconds = 5
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSCommandPath
Set-Location $Root
$StateDir = Join-Path $Root '.router-state'
$StatePath = Join-Path $StateDir 'auto-source-router.json'
$Ffprobe = Join-Path $Root 'bin\ffmpeg\ffprobe.exe'
$Router = Join-Path $Root 'router.ps1'

$groups = @(
  [pscustomobject]@{ Id = 'youtube-horizontal'; Probe = 'rtmp://127.0.0.1:1935/live'; ObsRoute = 'obs-horizontal-to-youtube-horizontal'; FallbackRoute = 'placeholder-to-youtube-horizontal'; Workers = @('obs-horizontal-to-youtube-horizontal--youtube-horizontal', 'placeholder-to-youtube-horizontal--youtube-horizontal') },
  [pscustomobject]@{ Id = 'vk-vertical'; Probe = 'rtmp://127.0.0.1:1935/live2'; ObsRoute = 'obs-vertical-to-vk-vertical'; FallbackRoute = 'vertical-test-to-platforms'; Workers = @('obs-vertical-to-vk-vertical--vk-vertical', 'vertical-test-to-platforms--vk-vertical') },
  [pscustomobject]@{ Id = 'youtube-vertical'; Probe = 'rtmp://127.0.0.1:1935/live2'; ObsRoute = 'obs-vertical-to-youtube-vertical'; FallbackRoute = 'vertical-test-to-youtube-vertical'; Workers = @('obs-vertical-to-youtube-vertical--youtube-vertical', 'vertical-test-to-youtube-vertical--youtube-vertical') }
)

function Test-ObsInput([string] $Url) {
  if (-not (Test-Path $Ffprobe)) { throw 'ffprobe.exe is missing.' }
  $previousPreference = $ErrorActionPreference
  try {
    $ErrorActionPreference = 'Continue'
    $output = & $Ffprobe -v error -rw_timeout 2000000 -show_entries stream=codec_type -of csv=p=0 $Url 2>$null
    return $LASTEXITCODE -eq 0 -and ($output -match 'video')
  }
  finally {
    $ErrorActionPreference = $previousPreference
  }
}

function Stop-Worker([string] $Worker) {
  $pidPath = Join-Path $StateDir "$Worker.pid"
  if (Test-Path $pidPath) {
    Stop-Process -Id ([int](Get-Content $pidPath -Raw)) -Force -ErrorAction SilentlyContinue
    Remove-Item $pidPath -Force -ErrorAction SilentlyContinue
  }
}

function Get-WorkerState([string] $Worker) {
  $pidPath = Join-Path $StateDir "$Worker.pid"
  if (-not (Test-Path $pidPath)) { return $false }
  return $null -ne (Get-Process -Id ([int](Get-Content $pidPath -Raw)) -ErrorAction SilentlyContinue)
}

function Apply-Sources {
  New-Item -ItemType Directory -Force $StateDir | Out-Null
  $status = @()
  foreach ($group in $groups) {
    $obsAvailable = Test-ObsInput $group.Probe
    $targetRoute = if ($obsAvailable) { $group.ObsRoute } else { $group.FallbackRoute }
    $activeWorker = if ($obsAvailable) { $group.Workers[0] } else { $group.Workers[1] }
    $otherWorker = if ($obsAvailable) { $group.Workers[1] } else { $group.Workers[0] }
    Stop-Worker $otherWorker
    if (-not (Get-WorkerState $activeWorker)) {
      & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $Router -Action start -Route $targetRoute
      if ($LASTEXITCODE -ne 0) { throw "Could not start '$targetRoute'." }
    }
    $status += [pscustomobject]@{ output = $group.Id; source = if ($obsAvailable) { 'OBS' } else { 'test fallback' }; route = $targetRoute }
  }
  $status | ConvertTo-Json | Set-Content $StatePath -Encoding utf8
  $status | ForEach-Object { Write-Output "$($_.output): $($_.source) via $($_.route)" }
}

if ($Action -eq 'stop') {
  foreach ($group in $groups) { foreach ($worker in $group.Workers) { Stop-Worker $worker } }
  Remove-Item $StatePath -Force -ErrorAction SilentlyContinue
  exit 0
}
if ($Action -eq 'status') {
  if (Test-Path $StatePath) { Get-Content $StatePath -Raw } else { Write-Output 'Auto source router has not run yet.' }
  exit 0
}
do {
  Apply-Sources
  if ($Action -eq 'watch') { Start-Sleep -Seconds $IntervalSeconds }
} while ($Action -eq 'watch')
