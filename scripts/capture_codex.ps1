<#
.SYNOPSIS
    Captura una ejecución real de Codex CLI como eventos JSONL (`codex exec --json`).

.DESCRIPTION
    Ejecuta `codex exec` con el sandbox de solo lectura sobre el directorio indicado y guarda:
      data/raw/codex/<Name>.jsonl       eventos de la ejecución (no se versiona)
      data/raw/codex/<Name>.meta.json   metadatos de la captura (no se versiona)

    Requiere Codex CLI instalado (npm install -g @openai/codex) y una sesión iniciada (codex login).

.EXAMPLE
    .\scripts\capture_codex.ps1 -Name trace_001
#>
param(
    [Parameter(Mandatory)] [string] $Name,
    [string] $Prompt = "Inspecciona la estructura de este proyecto Rust, identifica los tipos definidos y explica sus relaciones.",
    [string] $WorkDir
)

$ErrorActionPreference = "Stop"
# En Windows PowerShell 5.1, $PSScriptRoot está vacío dentro de los valores por defecto de param().
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (-not $WorkDir) { $WorkDir = $repoRoot }
$WorkDir = (Resolve-Path $WorkDir).Path
$outDir = Join-Path $repoRoot "data\raw\codex"
New-Item -ItemType Directory -Force $outDir | Out-Null
$trace = Join-Path $outDir "$Name.jsonl"
$meta = Join-Path $outDir "$Name.meta.json"

$stderrLog = Join-Path $outDir "$Name.stderr.log"
$emptyStdin = Join-Path $outDir "$Name.stdin.empty"
Set-Content -Path $emptyStdin -Value $null -NoNewline

$codexArgs = @("exec", "--json", "--sandbox", "read-only", "--cd", $WorkDir, $Prompt)
# Start-Process recibe una sola cadena: se entrecomilla cada argumento y se escapan las comillas internas.
$argString = ($codexArgs | ForEach-Object { '"' + ($_ -replace '"', '\"') + '"' }) -join " "
# Se usa el shim .cmd de npm (no codex.ps1) para que stderr no se convierta en errores de PowerShell.
$codexCmd = (Get-Command codex.cmd -ErrorAction Stop).Source

$started = Get-Date
# Codex lee stdin si no es una terminal: se le da un fichero vacío para que no espere entrada.
# Los eventos JSONL van a stdout (la traza); el progreso va a stderr (log aparte).
$process = Start-Process -FilePath $codexCmd -ArgumentList $argString -WorkingDirectory $WorkDir `
    -RedirectStandardInput $emptyStdin -RedirectStandardOutput $trace -RedirectStandardError $stderrLog `
    -NoNewWindow -Wait -PassThru
$exitCode = $process.ExitCode
$finished = Get-Date
Remove-Item $emptyStdin -Confirm:$false
$gitCommit = (& git -C $WorkDir rev-parse HEAD 2>$null)

$lines = @(Get-Content -Encoding utf8 $trace)

[ordered]@{
    agent         = "codex"
    agent_version = (& codex --version 2>$null)
    prompt        = $Prompt
    workdir       = Split-Path $WorkDir -Leaf
    git_commit    = $gitCommit
    args          = $codexArgs | Where-Object { $_ -ne $Prompt -and $_ -ne $WorkDir }
    started_at    = $started.ToString("o")
    finished_at   = $finished.ToString("o")
    exit_code     = $exitCode
    events        = $lines.Count
} | ConvertTo-Json | Set-Content -Encoding utf8 $meta

Write-Output "Eventos: $($lines.Count) -> $trace (exit $exitCode)"
