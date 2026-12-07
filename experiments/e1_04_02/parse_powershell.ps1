<#
.SYNOPSIS
    E1.04.02.02 — Parser oficial de PowerShell sobre los scripts internos de Codex.
.DESCRIPTION
    Usa [System.Management.Automation.Language.Parser]::ParseInput, que construye el AST sin ejecutar nada.
    NO usa Invoke-Expression, ni & sobre el texto, ni ScriptBlock.Invoke. Ejecutar con el mismo intérprete que
    usó Codex (Windows PowerShell 5.1) para respetar su dialecto:
        powershell.exe -NoProfile -ExecutionPolicy Bypass -File parse_powershell.ps1 <in.jsonl> <out.jsonl>
    Entrada: JSONL {"id", "text"}. Salida: JSONL con errores, comandos, redirecciones, llamadas .NET y latencia.
#>
param(
    [Parameter(Mandatory)] [string] $InputPath,
    [Parameter(Mandatory)] [string] $OutputPath
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2

$utf8 = New-Object System.Text.UTF8Encoding($false)
$writer = New-Object System.IO.StreamWriter($OutputPath, $false, $utf8)
$stopwatch = New-Object System.Diagnostics.Stopwatch
$count = 0
try {
    foreach ($line in [System.IO.File]::ReadAllLines($InputPath, $utf8)) {
        if (-not $line.Trim()) { continue }
        $record = $line | ConvertFrom-Json
        $tokens = $null
        $errors = $null
        $stopwatch.Restart()
        $ast = [System.Management.Automation.Language.Parser]::ParseInput([string]$record.text, [ref]$tokens, [ref]$errors)
        $stopwatch.Stop()
        $parseUs = [long]($stopwatch.Elapsed.TotalMilliseconds * 1000)

        $commands = @()
        foreach ($c in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.CommandAst] }, $true)) {
            $args_ = @()
            foreach ($e in $c.CommandElements | Select-Object -Skip 1) {
                if ($e -is [System.Management.Automation.Language.StringConstantExpressionAst]) {
                    $args_ += , @{ static = $true; value = $e.Value }
                } elseif ($e -is [System.Management.Automation.Language.CommandParameterAst]) {
                    $args_ += , @{ static = $true; value = '-' + $e.ParameterName; parameter = $true }
                } else {
                    $args_ += , @{ static = $false; text = $e.Extent.Text; type = $e.GetType().Name }
                }
            }
            $commands += , @{
                name = $c.GetCommandName()          # $null si el nombre es dinámico (& $exe)
                invocation = [string]$c.InvocationOperator
                args = $args_
                redirections = @($c.Redirections | ForEach-Object { $_.Extent.Text })
            }
        }
        $dotnet = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.InvokeMemberExpressionAst] -and $n.Static }, $true) |
            ForEach-Object { $_.Extent.Text })
        $result = [ordered]@{
            id = $record.id
            parse_us = $parseUs
            error_count = @($errors).Count
            errors = @($errors | Select-Object -First 3 | ForEach-Object { @{ id = $_.ErrorId; message = $_.Message; text = $_.Extent.Text } })
            token_count = @($tokens).Count
            statements = @($ast.EndBlock.Statements).Count
            pipelines = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.PipelineAst] }, $true)).Count
            script_blocks = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.ScriptBlockExpressionAst] }, $true)).Count
            loops = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.LoopStatementAst] }, $true)).Count
            commands = $commands
            static_dotnet_calls = $dotnet
            ps_version = $PSVersionTable.PSVersion.ToString()
            ps_edition = $PSVersionTable.PSEdition
        }
        $writer.WriteLine(($result | ConvertTo-Json -Compress -Depth 8))
        $count++
    }
} finally {
    $writer.Dispose()
}
Write-Host "$count scripts -> $OutputPath"
