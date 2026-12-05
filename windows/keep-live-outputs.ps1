[CmdletBinding()]
param(
  [ValidateSet('watch', 'once', 'stop')]
  [string] $Action = 'watch'
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSCommandPath
Set-Location $Root
$StateDir = Join-Path $Root '.router-state'
$Ffmpeg = Join-Path $Root 'bin\ffmpeg\ffmpeg.exe'
$Ffprobe = Join-Path $Root 'bin\ffmpeg\ffprobe.exe'
$ConfigPath = Join-Path $Root 'router.config.json'
$SecretsPath = Join-Path $Root 'secrets.env'
$KeeperPid = Join-Path $StateDir 'keep-live-outputs.pid'
$KeeperLog = Join-Path $StateDir 'keep-live-outputs.log'
$SourcePath = Join-Path $StateDir 'fanout-source.txt'
$FanoutPid = Join-Path $StateDir 'obs-wide-fanout.pid'
$FanoutLog = Join-Path $StateDir 'obs-wide-fanout.log'
$FeederPid = Join-Path $StateDir 'obs-wide-feeder.pid'
$FeederLog = Join-Path $StateDir 'obs-wide-feeder.log'
$SnapPid = Join-Path $StateDir 'obs-wide-snap.pid'
$FramePath = Join-Path $StateDir 'last-frame.jpg'
$Bus = 'udp://127.0.0.1:5600'
$ObsUrl = 'rtmp://127.0.0.1:1935/live2'

function Write-Keeper([string] $Message) {
  $line = "$(Get-Date -Format 'HH:mm:ss') $Message"
  Add-Content -Path $KeeperLog -Value $line -Encoding utf8
  Write-Output $line
}

function Read-Secrets {
  $values = @{}
  foreach ($line in Get-Content $SecretsPath) {
    if ($line -match '^set\s+"([A-Za-z_][A-Za-z0-9_]*)=(.*)"$') { $values[$matches[1]] = $matches[2] }
  }
  return $values
}

function Get-FanoutUrls {
  $cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json
  $route = $cfg.routes | Where-Object id -eq 'obs-wide-fanout' | Select-Object -First 1
  if ($null -eq $route) { throw 'Route obs-wide-fanout is missing from router.config.json.' }
  $secrets = Read-Secrets
  foreach ($outputId in @($route.outputs)) {
    $output = $cfg.outputs | Where-Object id -eq $outputId | Select-Object -First 1
    $url = $secrets[$output.destinationVar]
    if ([string]::IsNullOrWhiteSpace($url)) { throw "Output '$outputId' has no local destination." }
    $url
  }
}

function ConvertTo-TeeSpec([string[]] $Urls) {
  ($Urls | ForEach-Object {
    $escaped = $_ -replace '\\','\\' -replace ':','\:'
    "[onfail=ignore:f=flv:flvflags=no_duration_filesize]$escaped"
  }) -join '|'
}

function Test-PidFile([string] $Path) {
  if (-not (Test-Path $Path)) { return $false }
  return $null -ne (Get-Process -Id ([int](Get-Content $Path -Raw)) -ErrorAction SilentlyContinue)
}

function Stop-PidFile([string] $Path) {
  if (-not (Test-Path $Path)) { return }
  Stop-Process -Id ([int](Get-Content $Path -Raw)) -Force -ErrorAction SilentlyContinue
  Remove-Item $Path -Force -ErrorAction SilentlyContinue
}

function Test-ObsInput {
  $previous = $ErrorActionPreference
  try {
    $ErrorActionPreference = 'Continue'
    $output = & $Ffprobe -v error -rw_timeout 2000000 -show_entries stream=codec_type -of csv=p=0 $ObsUrl 2>$null
    return $LASTEXITCODE -eq 0 -and ($output -match 'video')
  }
  finally { $ErrorActionPreference = $previous }
}

function Start-Fanout {
  if (Test-PidFile $FanoutPid) { return }
  if (Test-Path $FanoutLog) { Copy-Item $FanoutLog "$FanoutLog.prev" -Force }
  $tee = ConvertTo-TeeSpec (Get-FanoutUrls)
  $args = @(
    '-hide_banner','-nostdin',
    '-fflags','+genpts+discardcorrupt+igndts',
    '-err_detect','ignore_err',
    '-i',"$Bus`?overrun_nonfatal=1&fifo_size=65535",
    '-map','0:v:0','-map','0:a:0?',
    '-vf','scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,setpts=N/(30*TB)',
    '-af','aresample=44100:async=1,asetpts=N/SR/TB',
    '-fps_mode','cfr',
    '-c:v','libx264','-preset','veryfast','-profile:v','high','-pix_fmt','yuv420p','-bf','2',
    '-b:v','6000k','-minrate','6000k','-maxrate','6000k','-bufsize','12000k',
    '-g','60','-keyint_min','60','-sc_threshold','0',
    '-x264-params','nal-hrd=cbr:force-cfr=1',
    '-c:a','aac','-ar','44100','-ac','2','-b:a','128k',
    '-muxdelay','0','-muxpreload','0','-max_muxing_queue_size','1024',
    '-f','tee',$tee
  )
  $process = Start-Process -FilePath $Ffmpeg -ArgumentList $args -WorkingDirectory $Root -RedirectStandardError $FanoutLog -PassThru
  Set-Content $FanoutPid $process.Id -NoNewline
  foreach ($outputId in 'vk-vertical','youtube-vertical') {
    Set-Content (Join-Path $StateDir "obs-wide-fanout--$outputId.pid") $process.Id -NoNewline
  }
  Write-Keeper "Fan-out started. One input, VK and YouTube, PID $($process.Id)."
}

function Start-Snapshot {
  Stop-PidFile $SnapPid
  $args = @('-hide_banner','-nostdin','-rw_timeout','5000000','-f','live_flv','-i',$ObsUrl,'-vf','fps=1,scale=1920:1080','-q:v','3','-update','1',$FramePath)
  $process = Start-Process -FilePath $Ffmpeg -ArgumentList $args -WorkingDirectory $Root -RedirectStandardError (Join-Path $StateDir 'obs-wide-snap.log') -PassThru
  Set-Content $SnapPid $process.Id -NoNewline
}

function Start-Feeder([string] $Mode) {
  Stop-PidFile $FeederPid
  if ($Mode -eq 'obs') {
    Set-Content $SourcePath 'OBS /live2 wide 1920x1080' -NoNewline
    $args = @('-hide_banner','-nostdin','-rw_timeout','5000000','-fflags','+genpts+discardcorrupt','-f','live_flv','-i',$ObsUrl,'-c','copy','-bsf:v','h264_mp4toannexb','-f','mpegts',"$Bus`?pkt_size=1316&localport=5601")
    Write-Keeper 'Input: OBS /live2. Platform sessions stay open.'
    $script:FeederProcess = Start-Process -FilePath $Ffmpeg -ArgumentList $args -WorkingDirectory $Root -RedirectStandardError $FeederLog -PassThru
    Set-Content $FeederPid $script:FeederProcess.Id -NoNewline
    Start-Snapshot
    return
  }
  Stop-PidFile $SnapPid
  if (-not (Test-Path $FramePath)) {
    & $Ffmpeg -hide_banner -y -f lavfi -i color=c=black:s=1920x1080 -frames:v 1 $FramePath 2>$null
  }
  Set-Content $SourcePath 'holding last OBS frame' -NoNewline
  $args = @(
    '-hide_banner','-nostdin','-re','-loop','1','-framerate','30','-i',$FramePath,
    '-f','lavfi','-i','anullsrc=r=44100:cl=stereo',
    '-map','0:v:0','-map','1:a:0',
    '-vf','scale=1920:1080,format=yuv420p',
    '-c:v','libx264','-preset','veryfast','-tune','stillimage','-pix_fmt','yuv420p','-g','60','-b:v','800k',
    '-c:a','aac','-ar','44100','-ac','2','-b:a','128k',
    '-f','mpegts',"$Bus`?pkt_size=1316&localport=5601"
  )
  Write-Keeper 'OBS dropped. Holding the last frame on the same VK and YouTube sessions.'
  $script:FeederProcess = Start-Process -FilePath $Ffmpeg -ArgumentList $args -WorkingDirectory $Root -RedirectStandardError $FeederLog -PassThru
  Set-Content $FeederPid $script:FeederProcess.Id -NoNewline
}

function Test-PlatformSessions {
  if (-not (Test-PidFile $FanoutPid)) { return $false }
  $id = [int](Get-Content $FanoutPid -Raw)
  $process = Get-Process -Id $id -ErrorAction SilentlyContinue
  if (-not $process) { return $false }
  if (((Get-Date) - $process.StartTime).TotalSeconds -lt 20) { return $true }
  $live = @(netstat -ano | Select-String ':1935' | Select-String 'ESTABLISHED' | Select-String "\s$id\s*$")
  return $live.Count -ge 2
}

function Stop-OldSeparateWorkers {
  foreach ($name in 'obs-vertical-to-vk-vertical--vk-vertical','obs-vertical-to-youtube-vertical--youtube-vertical') {
    Stop-PidFile (Join-Path $StateDir "$name.pid")
  }
}

if ($Action -eq 'stop') {
  Stop-PidFile $FeederPid
  Stop-PidFile $SnapPid
  Stop-PidFile $FanoutPid
  if (Test-Path $KeeperPid) {
    $keeperId = [int](Get-Content $KeeperPid -Raw)
    if ($keeperId -ne $PID) { Stop-Process -Id $keeperId -Force -ErrorAction SilentlyContinue }
    Remove-Item $KeeperPid -Force -ErrorAction SilentlyContinue
  }
  Write-Output 'Live fan-out stopped.'
  exit 0
}

New-Item -ItemType Directory -Force $StateDir | Out-Null
Set-Content $KeeperPid $PID -NoNewline
Write-Keeper 'Fan-out keeper started. One OBS input feeds VK and YouTube together.'
Stop-OldSeparateWorkers

$mode = ''
do {
  try {
    $obsUp = Test-ObsInput
    if ($obsUp -and $mode -ne 'obs') {
      Start-Feeder 'obs'
      $mode = 'obs'
    }
    elseif (-not $obsUp -and $mode -ne 'freeze') {
      Start-Feeder 'freeze'
      $mode = 'freeze'
    }
    Start-Fanout
    if ($mode -eq 'obs') {
      if (-not (Test-PidFile $SnapPid)) { Start-Snapshot }
      while ((Test-PidFile $FeederPid) -and $script:FeederProcess -and -not $script:FeederProcess.HasExited) {
        Start-Sleep -Seconds 1
        $script:FeederProcess.Refresh()
      }
      if (Test-PidFile $FeederPid) { continue }
      Start-Feeder 'freeze'
      $mode = 'freeze'
    }
    else {
      if (-not (Test-PidFile $FeederPid)) {
        Start-Feeder 'freeze'
        $mode = 'freeze'
      }
      Start-Sleep -Seconds 5
    }
  }
  catch {
    Write-Keeper "Keeper step failed: $($_.Exception.Message)"
    Start-Sleep -Seconds 3
  }
} while ($Action -eq 'watch')
