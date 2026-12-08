param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$WorkflowArgs
)

$ErrorActionPreference = "Continue"

$repoRoot = Split-Path -Parent $PSScriptRoot
$preferredPython = "E:\Python\python.exe"
if (Test-Path -LiteralPath $preferredPython) {
    $pythonExe = $preferredPython
} else {
    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($null -eq $pythonCmd) {
        Write-Error "Could not locate Python executable (checked E:\Python\python.exe and PATH)."
        exit 1
    }
    $pythonExe = $pythonCmd.Source
}

if (-not $WorkflowArgs -or $WorkflowArgs.Count -eq 0) {
    $WorkflowArgs = @("--help")
}

Push-Location $repoRoot
try {
    & $pythonExe -m automation.pr_workflow @WorkflowArgs
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
