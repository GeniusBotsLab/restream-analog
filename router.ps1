[CmdletBinding()]
param(
  [ValidateSet('validate', 'start', 'stop', 'status')]
  [string] $Command = 'validate',
  [string] $Config = 'router.config.json'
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

function Get-InputArgs($input) {
  if ($input.type -eq 'file') {
    $path = Join-Path $Root $input.path
    if (-not (Test-Path $path)) { throw "Input '$($input.id)' file is missing: $($input.path)" }
    $args = @()
    if ($input.loop -eq $true) { $args += '-stream_loop', '-1', '-re' }
    return $args + @('-i', $path)
  }
  if ($input.type -eq 'rtmp' -or $input.type -eq 'ffmpeg') {
    if ([string]::IsNullOrWhiteSpace($input.url)) { throw "Input '$($input.id)' has no url." }
    return @('-i', $input.url)
  }
  throw "Input '$($input.id)' has unsupported type '$($input.type)'."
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
  foreach ($route in $cfg.routes) {
    if ($inputIds -notcontains $route.input) { throw "Route '$($route.id)' references unknown input '$($route.input)'." }
    if (-not $route.outputs -or @($route.outputs).Count -eq 0) { throw "Route '$($route.id)' has no outputs." }
    foreach ($id in $route.outputs) { if ($outputIds -notcontains $id) { throw "Route '$($route.id)' references unknown output '$id'." } }
  }
  return $cfg
}

try {
  if ($Command -eq 'stop') { Stop-RouterWorkers; Write-Output 'Router workers stopped.'; exit 0 }
  if ($Command -eq 'status') {
    if (-not (Test-Path $StateDir)) { Write-Output 'No router workers are recorded.'; exit 0 }
    Get-ChildItem $StateDir -Filter '*.pid' -File | ForEach-Object { Write-Output "$($_.BaseName): $(Get-Content $_.FullName -Raw)" }
    exit 0
  }
  if (-not (Test-Path $Ffmpeg)) { throw 'FFmpeg binary is missing from bin\ffmpeg\ffmpeg.exe.' }
  $cfg = Read-ValidatedConfig
  $envValues = Read-LocalEnv
  $activeOutputIds = @($cfg.routes | ForEach-Object { $_.outputs } | Select-Object -Unique)
  foreach ($output in ($cfg.outputs | Where-Object { $activeOutputIds -contains $_.id })) {
    if ([string]::IsNullOrWhiteSpace($output.destinationVar)) { throw "Output '$($output.id)' has no destinationVar." }
    if (-not $envValues.ContainsKey($output.destinationVar) -or [string]::IsNullOrWhiteSpace($envValues[$output.destinationVar])) { throw "Output '$($output.id)' requires local secret '$($output.destinationVar)'." }
  }
  if ($Command -eq 'validate') { Write-Output "Configuration '$Config' is valid."; exit 0 }
  New-Item -ItemType Directory -Force $StateDir | Out-Null
  foreach ($route in $cfg.routes) {
    $input = $cfg.inputs | Where-Object id -eq $route.input | Select-Object -First 1
    foreach ($outputId in $route.outputs) {
      $output = $cfg.outputs | Where-Object id -eq $outputId | Select-Object -First 1
      $args = @('-hide_banner','-nostdin') + (Get-InputArgs $input) + (Get-OutputArgs $output $envValues[$output.destinationVar])
      $process = Start-Process -FilePath $Ffmpeg -ArgumentList $args -WorkingDirectory $Root -PassThru
      Set-Content (Join-Path $StateDir "$($route.id)--$($output.id).pid") $process.Id -NoNewline
      Write-Output "Started $($route.id) -> $($output.id) (PID $($process.Id))."
    }
  }
}
catch { Write-Error $_.Exception.Message; exit 1 }
