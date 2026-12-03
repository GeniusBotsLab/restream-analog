<#
Fetches the agent-board branch every five minutes and records pending tasks.

The installed Cursor CLI is a desktop CLI: `cursor agent --help` exposes no
documented non-interactive prompt or task-file option. A scheduled task must
not guess such an option or execute arbitrary Markdown as shell commands.
Consequently this dispatcher safely synchronizes and detects work; a Cursor
agent session must claim and complete each task following AGENT_INSTRUCTIONS.md.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot
$logPath = Join-Path $PSScriptRoot 'worker.log'

function Write-WorkerLog([string] $Message) {
  "$( [DateTime]::UtcNow.ToString('o') ) $Message" |
    Add-Content -LiteralPath $logPath -Encoding utf8
}

try {
  git fetch origin agent-board | Out-Null
  git checkout agent-board | Out-Null

  # Do not discard a task an agent has already claimed or a result awaiting push.
  if (-not (git status --porcelain)) {
    git reset --hard origin/agent-board | Out-Null
  }
  else {
    Write-WorkerLog 'sync: local changes present; skipped reset'
  }

  $tasks = Get-ChildItem (Join-Path $PSScriptRoot 'inbox') -Filter '*.md' -File |
    Where-Object { (Get-Content $_.FullName -Raw) -match '(?m)^status:\s*new\s*$' }

  foreach ($task in $tasks) {
    Write-WorkerLog "detected: $($task.Name); requires Cursor agent session"
  }

  if (-not $tasks) {
    Write-WorkerLog 'check: no new tasks'
  }
}
catch {
  Write-WorkerLog "error: $($_.Exception.Message)"
  exit 1
}
