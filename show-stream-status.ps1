[CmdletBinding()]
param([switch] $Watch)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSCommandPath
$StateDir = Join-Path $Root '.router-state'
$SecretsPath = Join-Path $Root 'secrets.env'

$routes = @(
  [pscustomobject]@{ Worker = 'obs-vertical-to-vk-vertical--vk-vertical'; Variable = 'VK_URL'; Source = 'OBS vertical /live2'; Destination = 'VK Live'; Format = 'OBS input -> 720x1280, H.264/AAC' },
  [pscustomobject]@{ Worker = 'obs-vertical-to-youtube-vertical--youtube-vertical'; Variable = 'YOUTUBE_VERTICAL_URL'; Source = 'OBS vertical /live2'; Destination = 'YouTube vertical'; Format = 'OBS input -> 720x1280, H.264/AAC' },
  [pscustomobject]@{ Worker = 'placeholder-to-youtube-horizontal--youtube-horizontal'; Variable = 'YOUTUBE_URL'; Source = 'placeholder.mp4 (horizontal test video)'; Destination = 'YouTube horizontal'; Format = '1280x720, H.264/AAC' }
)

function Get-SecretHost([string] $variableName) {
  if (-not (Test-Path $SecretsPath)) { return 'missing secrets.env' }
  $line = Get-Content $SecretsPath | Where-Object { $_ -match "^set\s+`"$variableName=" } | Select-Object -First 1
  if ($null -eq $line) { return 'variable missing' }
  $value = ([regex]::Match($line, "^set\s+`"$variableName=(.*)`"\s*$")).Groups[1].Value
  if ([string]::IsNullOrWhiteSpace($value)) { return 'not configured' }
  try { return ([uri]$value).Host } catch { return 'invalid address format' }
}

function Get-WorkerTelemetry([string] $logPath, [string] $state) {
  if ($state -ne 'RUNNING' -or -not (Test-Path $logPath)) {
    return [pscustomobject]@{ Log = '-'; MediaTime = '-'; Fps = '-'; Bitrate = '-' }
  }

  $age = ((Get-Date) - (Get-Item $logPath).LastWriteTime).TotalSeconds
  $tail = Get-Content $logPath -Tail 20 -ErrorAction SilentlyContinue
  $progress = @($tail | Where-Object { $_ -match 'frame=\s*\d+' } | Select-Object -Last 1)
  $logStatus = if ($age -lt 5) { 'updating' } else { "stale: $([math]::Round($age))s" }
  if ($progress.Count -eq 0) {
    return [pscustomobject]@{ Log = $logStatus; MediaTime = 'starting'; Fps = '-'; Bitrate = '-' }
  }

  $line = $progress[0]
  $time = if ($line -match 'time=\s*([^\s]+)') { $matches[1] } else { '-' }
  $fps = if ($line -match 'fps=\s*([^\s]+)') { $matches[1] } else { '-' }
  $bitrate = if ($line -match 'bitrate=\s*([^\s]+)') { $matches[1] } else { '-' }
  return [pscustomobject]@{ Log = $logStatus; MediaTime = $time; Fps = $fps; Bitrate = $bitrate }
}

function Show-Status {
  Clear-Host
  Write-Host 'STREAM ROUTER — LIVE STATUS' -ForegroundColor Cyan
  Write-Host "Updated: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" -ForegroundColor DarkGray
  Write-Host 'Destination host is displayed; stream keys and complete RTMP URLs are hidden.' -ForegroundColor DarkGray
  Write-Host ''

  $rows = foreach ($route in $routes) {
    $pidPath = Join-Path $StateDir "$($route.Worker).pid"
    $processId = $null
    $state = 'NOT STARTED'
    if (Test-Path $pidPath) {
      $processId = [int](Get-Content $pidPath -Raw)
      if (Get-Process -Id $processId -ErrorAction SilentlyContinue) { $state = 'RUNNING' }
      else { $state = 'STOPPED' }
    }
    $logPath = Join-Path $StateDir "$($route.Worker).log"
    $telemetry = Get-WorkerTelemetry $logPath $state
    [pscustomobject]@{
      State = $state
      Destination = $route.Destination
      Host = Get-SecretHost $route.Variable
      Source = $route.Source
      Format = $route.Format
      Log = $telemetry.Log
      'Stream time' = $telemetry.MediaTime
      FPS = $telemetry.Fps
      Bitrate = $telemetry.Bitrate
      PID = if ($null -eq $processId) { '-' } else { $processId }
    }
  }
  foreach ($row in $rows) {
    $color = if ($row.State -eq 'RUNNING' -and $row.Log -eq 'updating') { 'Green' } elseif ($row.State -eq 'RUNNING') { 'Yellow' } else { 'Red' }
    Write-Host "[$($row.State)] $($row.Destination)" -ForegroundColor $color
    Write-Host "  Source:  $($row.Source)"
    Write-Host "  Format:  $($row.Format)"
    Write-Host "  Host:    $($row.Host)"
    Write-Host "  Process: PID $($row.PID); log $($row.Log)"
    Write-Host "  Metrics: stream time=$($row.'Stream time'); FPS=$($row.FPS); bitrate=$($row.Bitrate)"
    Write-Host ''
  }
  Write-Host ''
  Write-Host 'Commands:' -ForegroundColor Yellow
  Write-Host '  router.ps1 -Action status                    Show raw worker status'
  Write-Host '  router.ps1 -Action stop                      Stop external workers'
  Write-Host '  router.ps1 -Action start -Route <route-id>  Start one route'
  Write-Host '  Host shows the destination server only; keys stay hidden.'
  Write-Host '  Stream time/FPS/bitrate come from the live FFmpeg log: updating means data is leaving this computer.'
  if (-not $Watch) { Write-Host '  .\show-stream-status.ps1 -Watch             Refresh this display every 2 seconds' }
}

do {
  Show-Status
  if ($Watch) { Start-Sleep -Seconds 2 }
} while ($Watch)
