# Windows version of the Makefile targets (no `make` needed).
#
#   powershell -ExecutionPolicy Bypass -File .\make.ps1 setup
#   powershell -ExecutionPolicy Bypass -File .\make.ps1 check
#   powershell -ExecutionPolicy Bypass -File .\make.ps1 data -Seed 42 -Out data/out
#   powershell -ExecutionPolicy Bypass -File .\make.ps1 eval -DataDir data/out
#   powershell -ExecutionPolicy Bypass -File .\make.ps1 demo -DataDir data/out
#   powershell -ExecutionPolicy Bypass -File .\make.ps1 live
#
# Like the Makefile, settings in .env (copy .env.example) are passed to every
# target when the file exists; tests always run with no model.

param(
    [Parameter(Position = 0)]
    [ValidateSet("help", "setup", "check", "format", "data", "eval", "demo", "live", "clean")]
    [string]$Target = "help",
    [int]$Seed = 42,
    [string]$Out = "data/out",
    [string]$DataDir = "data/out"
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$env:PYTHONUTF8 = "1"   # policy text contains the section sign; use UTF-8 everywhere

if (($Target -ne "help") -and (-not (Get-Command uv -ErrorAction SilentlyContinue))) {
    Write-Host "uv is not installed or not on PATH. Install it, then open a new terminal:" -ForegroundColor Red
    Write-Host '  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
    Write-Host "See https://docs.astral.sh/uv/ - Python 3.11+ is also required."
    exit 1
}

function Invoke-Uv {
    param([string[]]$UvArgs, [switch]$NoEnv)
    $prefix = @("run")
    if ((-not $NoEnv) -and (Test-Path ".env")) { $prefix += @("--env-file", ".env") }
    & uv @prefix @UvArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

switch ($Target) {
    "help" {
        Write-Host "make.ps1 setup | check | format | data [-Seed n -Out dir] | eval [-DataDir dir] | demo [-DataDir dir] | live | clean"
    }
    "setup" {
        & uv sync --all-extras
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    "check" {
        Invoke-Uv @("ruff", "format", "--check", ".")
        Invoke-Uv @("ruff", "check", ".")
        Invoke-Uv @("mypy")
        $env:MODEL_PROVIDER = ""
        Invoke-Uv -NoEnv @("pytest")
    }
    "format" {
        Invoke-Uv @("ruff", "format", ".")
        Invoke-Uv @("ruff", "check", "--fix", ".")
    }
    "data" { Invoke-Uv @("python", "data/generate.py", "--seed", "$Seed", "--out", $Out) }
    "eval" { Invoke-Uv @("python", "-m", "research.eval", "--data-dir", $DataDir) }
    "demo" { Invoke-Uv @("python", "-m", "usecase.run", "usecase/usecase.yaml", "--dry-run", "--data-dir", $DataDir) }
    "live" { Invoke-Uv @("python", "-m", "usecase.run", "usecase/usecase.yaml", "--no-dry-run", "--approve", "ask", "--data-dir", $DataDir) }
    "clean" {
        foreach ($p in @("runs", "outbox", ".mypy_cache", ".ruff_cache", ".pytest_cache")) {
            if (Test-Path $p) { Remove-Item -Recurse -Force $p }
        }
    }
}
