<#
.SYNOPSIS
    E1.04.02.02 — Ejecuta la evaluación completa de parsers (reproducible).
.DESCRIPTION
    1. evaluate_parsers.py prepare     (Python, Windows)
    2. parser_eval bash + outer         (Rust, Linux en Docker: tree-sitter necesita un compilador de C)
    3. evaluate_parsers.py derive
    4. parser_eval python + pwsh-ts     (Rust, Docker)
    5. parse_powershell.ps1             (parser oficial, Windows PowerShell 5.1: el dialecto que usó Codex)
    6. evaluate_parsers.py report
    Ningún paso ejecuta los comandos o payloads analizados.
    Requisitos: Docker con la imagen rust:1; .venv con Python 3.14; data/raw/e1_04_02/commands.jsonl (E1.04.02.01).
#>
param(
    # Además compila y ejecuta los parsers de forma nativa en Windows GNU. Los frontends de Python son Rust puro.
    # tree-sitter necesita un compilador de C: se incluye si existe MinGW-w64 en -MinGW (WinLibs MSVCRT portable,
    # E1.04.02.03.01). Docker Linux sigue siendo la referencia reproducible.
    [switch] $WindowsNative,
    [string] $MinGW = (Join-Path $env:LOCALAPPDATA 'skillc-exp\toolchains\winlibs-16.2.0-msvcrt-r3\mingw64\bin')
)
$ErrorActionPreference = 'Stop'
$exp = $PSScriptRoot
$root = (Resolve-Path (Join-Path $exp '..\..')).Path
$python = Join-Path $root '.venv\Scripts\python.exe'
$work = Join-Path $root 'data\raw\e1_04_02\parsers'
$evaluate = Join-Path $exp 'evaluate_parsers.py'

function Invoke-Step([string] $name, [scriptblock] $block) {
    Write-Host "== $name"
    # PS 5.1 convierte el stderr de programas nativos en errores; el fallo se detecta por el código de salida.
    $ErrorActionPreference = 'Continue'
    # Sin este reinicio, un paso que no llega a lanzar ningún programa nativo heredaría el 0 del paso anterior.
    $global:LASTEXITCODE = 0
    & $block 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { throw "falló: $name (código $LASTEXITCODE)" }
}

function Invoke-ParserEval([string] $commands) {
    # El repo se monta en /repo; el registro de cargo y target/ van en volúmenes con nombre (caché entre ejecuciones).
    docker run --rm `
        -v "${root}:/repo" -v skillc-cargo:/usr/local/cargo/registry -v skillc-target:/target `
        -e CARGO_TARGET_DIR=/target -e RUSTUP_TOOLCHAIN=1.100.1-x86_64-unknown-linux-gnu `
        -w /repo/experiments/e1_04_02/parser_eval rust:1 `
        sh -c "cargo build --release --locked -q && $commands"
}

$w = '/repo/data/raw/e1_04_02/parsers'
Invoke-Step 'prepare' { & $python -I $evaluate prepare }
Invoke-Step 'bash + outer (Docker)' {
    Invoke-ParserEval "/target/release/parser_eval bash $w/bash_in.jsonl $w/bash_out.jsonl && /target/release/parser_eval outer $w/outer_in.jsonl $w/outer_out.jsonl"
}
Invoke-Step 'derive' { & $python -I $evaluate derive }
Invoke-Step 'python + pwsh-ts (Docker)' {
    Invoke-ParserEval "/target/release/parser_eval python $w/python_in.jsonl $w/python_out.jsonl && /target/release/parser_eval pwsh-ts $w/pwsh_in.jsonl $w/pwsh_ts_out.jsonl"
}
Invoke-Step 'PowerShell oficial (5.1)' {
    & "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass `
        -File (Join-Path $exp 'parse_powershell.ps1') (Join-Path $work 'pwsh_in.jsonl') (Join-Path $work 'pwsh_official.jsonl')
}
if ($WindowsNative) {
    Invoke-Step 'parsers (Windows GNU nativo)' {
        $env:CARGO_TARGET_DIR = Join-Path $env:LOCALAPPDATA 'skillc-exp\parser_eval_target'
        $manifest = Join-Path $exp 'parser_eval\Cargo.toml'
        # rustup instala cargo en ~/.cargo/bin, que no siempre está en el PATH de PowerShell.
        $cargo = (Get-Command cargo -ErrorAction SilentlyContinue).Source
        if (-not $cargo) { $cargo = Join-Path $env:USERPROFILE '.cargo\bin\cargo.exe' }
        if (-not (Test-Path $cargo)) { throw "no se encuentra cargo ($cargo)" }
        $withC = Test-Path (Join-Path $MinGW 'gcc.exe')
        if ($withC) {
            # Solo para este proceso: el compilador de C no se instala en el sistema.
            $env:PATH = "$MinGW;$env:PATH"
            & $cargo build --release --locked -q --manifest-path $manifest
        } else {
            Write-Host "sin MinGW en ${MinGW}: solo los frontends de Python"
            & $cargo build --release --locked -q --manifest-path $manifest --no-default-features --features rustpython,ruff
        }
        if ($LASTEXITCODE -ne 0) { throw "falló cargo build (código $LASTEXITCODE)" }
        $exe = Join-Path $env:CARGO_TARGET_DIR 'release\parser_eval.exe'
        & $exe python (Join-Path $work 'python_in.jsonl') (Join-Path $work 'python_out_windows.jsonl')
        if ($withC) {
            & $exe bash (Join-Path $work 'bash_in.jsonl') (Join-Path $work 'bash_out_windows.jsonl')
            & $exe pwsh-ts (Join-Path $work 'pwsh_in.jsonl') (Join-Path $work 'pwsh_ts_out_windows.jsonl')
        }
    }
}
Invoke-Step 'report' { & $python -I $evaluate report }
Invoke-Step 'inventario IR' { & $python -I (Join-Path $exp 'ir_inventory.py') }
