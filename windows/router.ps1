[CmdletBinding()]
param(
  [ValidateSet('validate', 'start', 'stop', 'status')]
  [string] $Action = 'validate',
  [string] $Config = 'router.config.json',
  [string] $Route
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSCommandPath
Set-Location $Root
$StateDir = Join-Path $Root '.router-state'
$Ffmpeg = Join-Path $Root 'bin\ffmpeg\ffmpeg.exe'

function Stop-RouterWorkers {
  if (-not (Test-Path $StateDir)) { return }
  Get-ChildItem $StateDir -Filter '*.pid' -File | ForEach-Object {
    Stop-Process -Id ([int](Get-Content $_.FullName -Raw)) -Force -ErrorAction SilentlyContinue
    Remove-Item $_.FullName -Force -ErrorAction SilentlyContinue
  }
}

function Read-LocalEnv {
  $path = Join-Path $Root 'secrets.env'
  if (-not (Test-Path $path)) { throw 'Missing local secrets.env.' }
  $values = @{}
  foreach ($line in Get-Content $path) {
    if ($line -match '^set\s+"([A-Za-z_][A-Za-z0-9_]*)=(.*)"$') { $values[$matches[1]] = $matches[2] }
  }
  return $values
}

function Get-InputArgs($streamInput) {
  if ($streamInput.type -eq 'file') {
    $path = Join-Path $Root $streamInput.path
    if (-not (Test-Path $path)) { throw "Input '$($streamInput.id)' file is missing: $($streamInput.path)" }
    $args = @()
    if ($streamInput.loop -eq $true) { $args += '-stream_loop', '-1', '-re' }
    return $args + @('-i', $path)
  }
  if ($streamInput.type -eq 'rtmp' -or $streamInput.type -eq 'ffmpeg') {
    if ([string]::IsNullOrWhiteSpace($streamInput.url)) { throw "Input '$($streamInput.id)' has no url." }
    return @('-rw_timeout','5000000','-i',$streamInput.url)
  }
  throw "Input '$($streamInput.id)' has unsupported type '$($streamInput.type)'."
}

function Get-OutputArgs($output, $destination) {
  switch ($output.profile) {
    'copy' { return @('-map','0:v:0','-map','0:a?','-c','copy','-f','flv',$destination) }
    'horizontal-720' { return @('-map','0:v:0','-map','0:a?','-vf','scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1','-c:v','libx264','-preset','veryfast','-pix_fmt','yuv420p','-g','60','-c:a','aac','-ar','48000','-b:a','128k','-f','flv',$destination) }
    'vertical-720' { return @('-map','0:v:0','-map','0:a?','-vf','scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,setsar=1','-c:v','libx264','-preset','veryfast','-pix_fmt','yuv420p','-g','60','-c:a','aac','-ar','48000','-b:a','128k','-f','flv',$destination) }
    default { throw "Output '$($output.id)' has unsupported profile '$($output.profile)'." }
  }
}

function Read-ValidatedConfig {
  $configPath = Join-Path $Root $Config
  if (-not (Test-Path $configPath)) { throw "Missing configuration '$Config'. Copy router.config.example.json first." }
  $cfg = Get-Content $configPath -Raw | ConvertFrom-Json
  foreach ($section in 'inputs','outputs','routes') { if ($null -eq $cfg.$section) { throw "Configuration is missing '$section'." } }
  $inputIds = @($cfg.inputs | ForEach-Object id)
  $outputIds = @($cfg.outputs | ForEach-Object id)
  if ($inputIds.Count -ne (@($inputIds | Select-Object -Unique).Count)) { throw 'Input IDs must be unique.' }
  if ($outputIds.Count -ne (@($outputIds | Select-Object -Unique).Count)) { throw 'Output IDs must be unique.' }
  foreach ($configRoute in $cfg.routes) {
    if ($inputIds -notcontains $configRoute.input) { throw "Route '$($configRoute.id)' references unknown input '$($configRoute.input)'." }
    if (-not $configRoute.outputs -or @($configRoute.outputs).Count -eq 0) { throw "Route '$($configRoute.id)' has no outputs." }
    foreach ($id in $configRoute.outputs) { if ($outputIds -notcontains $id) { throw "Route '$($configRoute.id)' references unknown output '$id'." } }
  }
  return $cfg
}

try {
  if ($Action -eq 'stop') { Stop-RouterWorkers; Write-Output 'Router workers stopped.'; exit 0 }
  if ($Action -eq 'status') {
    if (-not (Test-Path $StateDir)) { Write-Output 'No router workers are recorded.' }
    else {
      Get-ChildItem $StateDir -Filter '*.pid' -File | ForEach-Object {
        $processId = [int](Get-Content $_.FullName -Raw)
        $state = if (Get-Process -Id $processId -ErrorAction SilentlyContinue) { 'running' } else { 'stopped' }
        Write-Output "$($_.BaseName): $state (PID $processId)"
      }
    }
    exit 0
  }
  if (-not (Test-Path $Ffmpeg)) { throw 'FFmpeg binary is missing from bin\ffmpeg\ffmpeg.exe.' }
  $cfg = Read-ValidatedConfig
  $routesToRun = @($cfg.routes)
  if (-not [string]::IsNullOrWhiteSpace($Route)) {
    $routesToRun = @($cfg.routes | Where-Object id -eq $Route)
    if ($routesToRun.Count -ne 1) { throw "Route '$Route' does not exist." }
  }
  $envValues = Read-LocalEnv
  $activeOutputIds = @($routesToRun | ForEach-Object { $_.outputs } | Select-Object -Unique)
  foreach ($output in ($cfg.outputs | Where-Object { $activeOutputIds -contains $_.id })) {
    if ([string]::IsNullOrWhiteSpace($output.destinationVar)) { throw "Output '$($output.id)' has no destinationVar." }
    if (-not $envValues.ContainsKey($output.destinationVar) -or [string]::IsNullOrWhiteSpace($envValues[$output.destinationVar])) { throw "Output '$($output.id)' requires local secret '$($output.destinationVar)'." }
  }
  if ($Action -eq 'validate') { Write-Output "Configuration '$Config' is valid."; exit 0 }
  New-Item -ItemType Directory -Force $StateDir | Out-Null
  foreach ($selectedRoute in $routesToRun) {
    $routeInput = $cfg.inputs | Where-Object { $_.id -eq $selectedRoute.input } | Select-Object -First 1
    $routeOutputs = @($selectedRoute.outputs | ForEach-Object { $cfg.outputs | Where-Object id -eq $_ | Select-Object -First 1 })
    $copyOnly = @($routeOutputs | Where-Object profile -ne 'copy').Count -eq 0
    if ($routeOutputs.Count -gt 1 -and $copyOnly) {
      $tee = ($routeOutputs | ForEach-Object {
        $url = $envValues[$_.destinationVar] -replace '\\','\\' -replace ':','\:'
        "[onfail=ignore:f=flv:flvflags=no_duration_filesize]$url"
      }) -join '|'
      $args = @('-hide_banner','-nostdin') + (Get-InputArgs $routeInput) + @('-map','0:v:0','-map','0:a?','-c','copy','-f','tee',$tee)
      $logPath = Join-Path $StateDir "$($selectedRoute.id).log"
      $process = Start-Process -FilePath $Ffmpeg -ArgumentList $args -WorkingDirectory $Root -RedirectStandardError $logPath -PassThru
      Set-Content (Join-Path $StateDir "$($selectedRoute.id).pid") $process.Id -NoNewline
      foreach ($output in $routeOutputs) {
        Set-Content (Join-Path $StateDir "$($selectedRoute.id)--$($output.id).pid") $process.Id -NoNewline
      }
      Write-Output "Started $($selectedRoute.id) -> $($routeOutputs.id -join ', ') as one process (PID $($process.Id))."
      continue
    }
    foreach ($output in $routeOutputs) {
      $args = @('-hide_banner','-nostdin') + (Get-InputArgs $routeInput) + (Get-OutputArgs $output $envValues[$output.destinationVar])
      $logPath = Join-Path $StateDir "$($selectedRoute.id)--$($output.id).log"
      $process = Start-Process -FilePath $Ffmpeg -ArgumentList $args -WorkingDirectory $Root -RedirectStandardError $logPath -PassThru
      Set-Content (Join-Path $StateDir "$($selectedRoute.id)--$($output.id).pid") $process.Id -NoNewline
      Write-Output "Started $($selectedRoute.id) -> $($output.id) (PID $($process.Id))."
    }
  }
}
catch { Write-Error $_.Exception.Message; exit 1 }
