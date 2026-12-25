param(
    [string]$RepoUrl = "https://github.com/mpe1425-ops/ZBR.git",
    [string]$BaseBranch = "main",
    [string]$LegacyBranch = "legacy-zbr-before-azs-20261225",
    [string]$ImportBranch = "azs-server-import-20261225"
)

$ErrorActionPreference = "Stop"
$SourcePath = $PSScriptRoot
$WorkDir = Join-Path (Split-Path -Parent $SourcePath) "ZBR-GitHub-migration"

function Invoke-Git {
    param([string[]]$GitArgs)
    & git @GitArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Git command failed: git $($GitArgs -join ' ')"
    }
}

if (-not (Test-Path (Join-Path $SourcePath "server.py"))) {
    throw "server.py was not found. Run this script from the extracted server-version folder."
}
if (Test-Path $WorkDir) {
    throw "Working folder already exists: $WorkDir. Rename it or remove it after checking."
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Git was not found. Install Git for Windows and try again."
}

Write-Host "1/7 Cloning the existing repository..." -ForegroundColor Cyan
Invoke-Git @("clone", $RepoUrl, $WorkDir)
Push-Location $WorkDir
try {
    Invoke-Git @("fetch", "origin")
    & git show-ref --verify --quiet "refs/remotes/origin/$BaseBranch"
    if ($LASTEXITCODE -ne 0) {
        throw "Base branch '$BaseBranch' was not found on origin."
    }

    Write-Host "2/7 Creating the legacy backup branch..." -ForegroundColor Cyan
    & git ls-remote --exit-code --heads origin $LegacyBranch *> $null
    if ($LASTEXITCODE -eq 0) {
        throw "Remote branch $LegacyBranch already exists. It will not be overwritten."
    }
    Invoke-Git @("switch", "-c", $LegacyBranch, "origin/$BaseBranch")
    Invoke-Git @("push", "-u", "origin", $LegacyBranch)

    Write-Host "3/7 Creating the server import branch..." -ForegroundColor Cyan
    & git ls-remote --exit-code --heads origin $ImportBranch *> $null
    if ($LASTEXITCODE -eq 0) {
        throw "Remote branch $ImportBranch already exists. It will not be overwritten."
    }
    Invoke-Git @("switch", "-c", $ImportBranch, "origin/$BaseBranch")

    Write-Host "4/7 Replacing files in the import branch only..." -ForegroundColor Cyan
    Get-ChildItem -Force $WorkDir |
        Where-Object { $_.Name -ne ".git" } |
        Remove-Item -Recurse -Force

    Get-ChildItem -Force $SourcePath |
        Where-Object {
            $_.Name -notin @("__pycache__", ".pytest_cache", ".venv", "venv", "node_modules") -and
            $_.Name -notmatch '^(\.env($|\.)|.*\.(dump|backup|sqlite|sqlite3|db|pyc)$)'
        } |
        ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination $WorkDir -Recurse -Force
        }

    Write-Host "5/7 Checking for forbidden secret and database files..." -ForegroundColor Cyan
    $forbidden = Get-ChildItem -Force $WorkDir -Recurse -File |
        Where-Object {
            $_.Name -in @(".env", ".env.panel") -or
            $_.Name -match '^(\.env\.)' -or
            $_.Extension -in @(".dump", ".backup", ".sqlite", ".sqlite3", ".db")
        }
    if ($forbidden) {
        $forbidden | ForEach-Object { Write-Host $_.FullName -ForegroundColor Red }
        throw "Forbidden files were found. Import stopped."
    }

    Invoke-Git @("add", "-A")
    & git diff --cached --quiet
    if ($LASTEXITCODE -eq 0) {
        throw "There are no staged changes to commit."
    }
    & git diff --cached --stat
    if ($LASTEXITCODE -ne 0) {
        throw "Could not display the staged diff."
    }

    Write-Host ""
    Write-Host "Review the change summary above. The main branch is NOT changed." -ForegroundColor Yellow
    $approval = Read-Host "Type IMPORT to create a commit and push the import branch"
    if ($approval -cne "IMPORT") {
        Write-Host "Stopped by user. The legacy backup branch exists; import branch remains local."
        return
    }

    Write-Host "6/7 Creating the import commit..." -ForegroundColor Cyan
    Invoke-Git @("commit", "-m", "Import current server version for AZS modernization")
    Write-Host "7/7 Pushing the import branch to GitHub..." -ForegroundColor Cyan
    Invoke-Git @("push", "-u", "origin", $ImportBranch)

    Write-Host ""
    Write-Host "DONE. GitHub branches created:" -ForegroundColor Green
    Write-Host "  $LegacyBranch  - previous GitHub ZBR"
    Write-Host "  $ImportBranch  - current server version"
    Write-Host "The main branch was not changed. Review the diff and open a Pull Request."
}
finally {
    Pop-Location
}
