# Installs uv 0.11.23 if missing, then notostack from this clone, then runs notostack doctor.
param(
    [switch]$Yes,
    [switch]$DryRun,
    [switch]$Secrets,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'

$UvVersion = '0.11.23'
$UvInstallerUrl = 'https://astral.sh/uv/0.11.23/install.ps1'
$UvInstallerSha256 = '3f0d49a6eb9953866012065b6f119e2431d9e93d51455f7a55543002207d0183'
$LocalBin = Join-Path $env:USERPROFILE '.local\bin'
$LocalUv = Join-Path $LocalBin 'uv.exe'
if ($env:NOTOSTACK_SOURCE) {
    $Source = $env:NOTOSTACK_SOURCE
} else {
    $Source = $PSScriptRoot
}

function Find-Uv {
    $command = Get-Command uv -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }
    if (Test-Path -LiteralPath $LocalUv) {
        return $LocalUv
    }
    return $null
}

function Test-UvOnPath {
    return [bool](Get-Command uv -ErrorAction SilentlyContinue)
}

function Show-PathHint {
    Write-Host 'Add this directory to your user PATH so uv and notostack resolve:'
    Write-Host "  $LocalBin"
}

function Invoke-Checked([scriptblock]$Command, [string]$Message) {
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Message (exit $LASTEXITCODE)"
    }
}

# The tool requirement: the clone, or with -Secrets the pinned extra (a PEP 508 file URL).
function Get-InstallSpec {
    if (-not $Secrets) {
        return $Source
    }
    return "notostack[secrets] @ $(([Uri]$Source).AbsoluteUri)"
}

function Show-InstallPlan {
    if (Test-UvOnPath) {
        $uvStep = 'uv is already on PATH; leave it unchanged'
    } elseif (Test-Path -LiteralPath $LocalUv) {
        $uvStep = "uv found at $LocalUv but not on PATH; use it, do not reinstall"
    } else {
        $uvStep = "install uv $UvVersion from $UvInstallerUrl (SHA-256 verified) into $LocalBin"
    }
    Write-Host 'Plan:'
    Write-Host "  1. $uvStep"
    Write-Host "  2. uv tool install --force `"$(Get-InstallSpec)`""
    Write-Host '  3. run notostack doctor'
    Write-Host 'This does not edit ~/.claude. Afterwards run: notostack install --dry-run'
    Write-Host "Network: with uv $UvVersion, step 2 uses uv's built-in build backend and downloads nothing for the build."
    Write-Host "         With another uv version, step 2 fetches uv_build==$UvVersion from PyPI (pinned by version, not hash)."
}

function Show-UninstallPlan {
    Write-Host 'Plan:'
    Write-Host '  1. notostack uninstall --yes (removes what the manifest records: the hook group, the CLAUDE.md block,'
    Write-Host '     the gateway; stored secrets are kept; skipped if the tool is not installed)'
    Write-Host '  2. uv tool uninstall notostack (if installed)'
    Write-Host 'uv is left in place.'
}

function Install-Uv {
    if ($PSVersionTable.PSVersion.Major -lt 6) {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    }
    $tmpDir = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
    New-Item -ItemType Directory -Path $tmpDir | Out-Null
    try {
        $installer = Join-Path $tmpDir 'install.ps1'
        Invoke-WebRequest -UseBasicParsing -Uri $UvInstallerUrl -OutFile $installer
        $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $installer).Hash
        if ($actual -ne $UvInstallerSha256) {
            throw "uv installer SHA-256 mismatch: expected $UvInstallerSha256, got $actual"
        }
        $env:UV_NO_MODIFY_PATH = '1'
        $env:UV_INSTALL_DIR = $LocalBin
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer
        if ($LASTEXITCODE -ne 0) {
            throw "uv installer failed (exit $LASTEXITCODE)"
        }
    } finally {
        Remove-Item -LiteralPath $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Invoke-Install {
    if (-not (Test-Path -LiteralPath (Join-Path $Source 'pyproject.toml'))) {
        throw "no pyproject.toml in source directory: $Source"
    }
    $uv = Find-Uv
    if (-not $uv) {
        Install-Uv
        $uv = $LocalUv
        Show-PathHint
    } elseif (-not (Test-UvOnPath)) {
        Show-PathHint
    }
    $spec = Get-InstallSpec
    Invoke-Checked { & $uv tool install --force $spec } 'uv tool install failed'
    $toolBin = (& $uv tool dir --bin).Trim()
    Write-Host 'Running notostack doctor:'
    & (Join-Path $toolBin 'notostack.exe') doctor
    if ($LASTEXITCODE -ne 0) {
        throw 'notostack doctor reported FAIL'
    }
    Write-Host 'next: notostack install --dry-run'
}

function Invoke-Uninstall {
    $uv = Find-Uv
    if (-not $uv) {
        Write-Host 'notostack is not installed (uv not found).'
        return
    }
    $ErrorActionPreference = 'Continue'
    & $uv --version *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "uv could not be executed: $uv"
    }
    $listing = @(& $uv tool list 2>&1 | ForEach-Object { "$_" })
    if (-not ($listing | Where-Object { $_ -match '^notostack ' })) {
        Write-Host 'notostack is not installed.'
        return
    }
    $toolBin = ((& $uv tool dir --bin 2>$null) | Out-String).Trim()
    $exe = if ($toolBin) { Join-Path $toolBin 'notostack.exe' } else { $null }
    if ($exe -and (Test-Path -LiteralPath $exe)) {
        # First: the hook command points into the tool's own Python, so it must go before the tool does.
        & $exe uninstall --yes
        if ($LASTEXITCODE -ne 0) {
            throw 'notostack uninstall failed; the tool was left in place'
        }
    }
    Invoke-Checked { & $uv tool uninstall notostack } 'uv tool uninstall failed'
    Write-Host 'notostack removed. uv was left in place.'
}

function Confirm-Plan {
    if ($Yes) {
        return $true
    }
    if ([Console]::IsInputRedirected -or -not [Environment]::UserInteractive) {
        throw 'non-interactive: pass -Yes to continue'
    }
    $answer = [string](Read-Host 'Proceed? [y/N]')
    return (@('y', 'yes') -contains $answer.Trim().ToLowerInvariant())
}

try {
    if ($Uninstall) {
        Show-UninstallPlan
    } else {
        Show-InstallPlan
    }
    if ($DryRun) {
        Write-Host 'Dry run: nothing was changed.'
        exit 0
    }
    if (-not (Confirm-Plan)) {
        throw 'aborted; nothing was changed'
    }
    if ($Uninstall) {
        Invoke-Uninstall
    } else {
        Invoke-Install
    }
} catch {
    [Console]::Error.WriteLine("error: $($_.Exception.Message)")
    exit 1
}
