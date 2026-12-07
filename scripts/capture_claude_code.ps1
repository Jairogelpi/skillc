<#
.SYNOPSIS
    Captura una ejecución real de Claude Code como eventos JSONL (stream-json).

.DESCRIPTION
    Ejecuta `claude -p` en modo de solo lectura (Read, Glob, Grep; sin MCP) sobre el directorio
    indicado y guarda:
      data/raw/claude-code/<Name>.jsonl       eventos de la ejecución (no se versiona)
      data/raw/claude-code/<Name>.meta.json   metadatos de la captura (no se versiona)

    Las trazas en bruto pueden contener rutas locales: por eso quedan en data/raw/ (ignorado por git).

.EXAMPLE
    .\scripts\capture_claude_code.ps1 -Name trace_001
#>
param(
    [Parameter(Mandatory)] [string] $Name,
    [string] $Prompt = "Inspecciona la estructura de este proyecto Rust, identifica los tipos definidos y explica sus relaciones.",
    [string] $WorkDir,
    [int] $MaxTurns = 30
)

$ErrorActionPreference = "Stop"
# En Windows PowerShell 5.1, $PSScriptRoot está vacío dentro de los valores por defecto de param():
# se resuelve aquí para no ejecutar el agente en un directorio equivocado.
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (-not $WorkDir) { $WorkDir = $repoRoot }
$WorkDir = (Resolve-Path $WorkDir).Path
$outDir = Join-Path $repoRoot "data\raw\claude-code"
New-Item -ItemType Directory -Force $outDir | Out-Null
$trace = Join-Path $outDir "$Name.jsonl"
$meta = Join-Path $outDir "$Name.meta.json"

$claudeArgs = @(
    "-p", $Prompt,
    "--output-format", "stream-json",
    "--verbose",
    "--allowedTools", "Read,Glob,Grep",
    "--disallowedTools", "Bash,Edit,Write,NotebookEdit,WebFetch,WebSearch,Agent",
    "--strict-mcp-config",
    "--max-turns", "$MaxTurns"
)

$started = Get-Date
Push-Location $WorkDir
try {
    $lines = & claude @claudeArgs
    $exitCode = $LASTEXITCODE
    $gitCommit = (& git rev-parse HEAD 2>$null)
}
finally {
    Pop-Location
}
$finished = Get-Date

$init = $lines | Select-Object -First 1 | ConvertFrom-Json
if ($init.cwd -ne $WorkDir) {
    throw "La sesión se ejecutó en '$($init.cwd)' en lugar de '$WorkDir'."
}

# UTF-8 sin BOM para que cualquier lector JSONL lo procese sin sorpresas.
[System.IO.File]::WriteAllLines($trace, [string[]]$lines, [System.Text.UTF8Encoding]::new($false))

[ordered]@{
    agent          = "claude-code"
    agent_version  = (& claude --version)
    prompt         = $Prompt
    workdir        = Split-Path $WorkDir -Leaf
    git_commit     = $gitCommit
    args           = $claudeArgs | Where-Object { $_ -ne $Prompt }
    started_at     = $started.ToString("o")
    finished_at    = $finished.ToString("o")
    exit_code      = $exitCode
    events         = $lines.Count
} | ConvertTo-Json | Set-Content -Encoding utf8 $meta

Write-Output "Eventos: $($lines.Count) -> $trace (exit $exitCode)"
