# Windows PowerShell 5.1 / PowerShell 7. Keep this file ASCII for both hosts.
# Invoked by Codex. No administrator, shell profile, PATH or registry changes.
$ErrorActionPreference = 'Stop'
$reportArgs = @($args)
if ($reportArgs.Count -eq 0) { $reportArgs = @('setup') }
if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') {
    throw 'Automatic setup requires Windows x64. Use file import on other platforms.'
}
$runtimeRoot = if ($env:WBR_HOME) {
    [IO.Path]::GetFullPath($env:WBR_HOME)
} else {
    Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'WechatBubbleReport'
}
$skillPath = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot)).TrimEnd('\') + '\'
if (($runtimeRoot.TrimEnd('\') + '\').StartsWith($skillPath,[StringComparison]::OrdinalIgnoreCase)) {
    throw 'Keep WBR_HOME outside the skill directory.'
}
$release = '3.13.17'
$portablePath = Join-Path $runtimeRoot "python-$release"
$portableExe = Join-Path $portablePath 'tools\python.exe'
$archiveHash = 'dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5'
$exeHash = '7c2fc2b303a4ee3cc14cc17b47bc6e8bca98c78792edd123b846a560da44b203'

function Test-BubblePython([string]$Binary) {
    if (-not $Binary -or -not (Test-Path -LiteralPath $Binary -PathType Leaf)) { return $false }
    if ($Binary -match '\\Microsoft\\WindowsApps\\' -or (Split-Path -Parent $Binary) -eq $PWD.Path) { return $false }
    $probe = "import sys,sysconfig,venv,ensurepip,ssl,pathlib;assert sys.implementation.name=='cpython' and (3,12)<=sys.version_info[:2]<=(3,14) and sysconfig.get_platform()=='win-amd64' and not sysconfig.get_config_var('Py_GIL_DISABLED');assert (pathlib.Path(venv.__file__).parent/'scripts'/'nt').is_dir()"
    try {
        & $Binary -I -B -S -c $probe 2>$null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

function Find-BubblePython {
    if (Test-Path -LiteralPath $portableExe -PathType Leaf) {
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $portableExe).Hash -ne $exeHash) {
            throw 'Private Python integrity check failed. Select a fresh private WBR_HOME.'
        }
        if (Test-BubblePython $portableExe) { return $portableExe }
    }
    $candidates = @()
    if ($env:WBR_PYTHON -ne 'portable') {
        foreach ($cmdName in 'python.exe','python3.exe') {
            $candidates += @(Get-Command $cmdName -CommandType Application -All -ErrorAction SilentlyContinue | ForEach-Object { $_.Source })
        }
        foreach ($minor in '313','314','312') {
            $candidates += Join-Path $env:LOCALAPPDATA "Programs\Python\Python$minor\python.exe"
            $candidates += Join-Path $env:ProgramFiles "Python$minor\python.exe"
        }
    }
    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if (Test-BubblePython $candidate) { return $candidate }
    }
    if (Test-Path -LiteralPath $portablePath) { throw 'Private Python is incomplete. Select a fresh private WBR_HOME.' }
    if ($env:WBR_OFFLINE -eq '1') { throw 'No compatible Python found in offline mode.' }
    Write-Host "Installing private Python $release (NuGet, Windows x64)..."
    [void][IO.Directory]::CreateDirectory($runtimeRoot)
    $nonce = [guid]::NewGuid().ToString('N')
    $zip = Join-Path $runtimeRoot "$nonce.nupkg"
    $stage = Join-Path $runtimeRoot "$nonce.partial"
    $address = "https://api.nuget.org/v3-flatcontainer/python/$release/python.$release.nupkg"
    $previousProtocol = [Net.ServicePointManager]::SecurityProtocol
    $ProgressPreference = 'SilentlyContinue'
    try {
        [Net.ServicePointManager]::SecurityProtocol = $previousProtocol -bor [Net.SecurityProtocolType]::Tls12
        for ($attempt=1; $attempt -le 3; $attempt++) {
            try {
                Invoke-WebRequest -Uri $address -UseBasicParsing -TimeoutSec 120 -OutFile $zip
                break
            } catch {
                if ($attempt -eq 3) { throw }
                Start-Sleep -Seconds 2
            }
        }
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash -ne $archiveHash) {
            throw 'Python package integrity check failed. Nothing was installed.'
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $stage)
        $candidate = Join-Path $stage 'tools\python.exe'
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $candidate).Hash -ne $exeHash -or -not (Test-BubblePython $candidate)) {
            throw 'Private Python did not pass the startup test.'
        }
        if (-not (Test-Path -LiteralPath $portablePath)) { [IO.Directory]::Move($stage, $portablePath) }
    } finally {
        [Net.ServicePointManager]::SecurityProtocol = $previousProtocol
        if (Test-Path -LiteralPath $zip -PathType Leaf) { Remove-Item -LiteralPath $zip -Force }
    }
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $portableExe).Hash -ne $exeHash -or -not (Test-BubblePython $portableExe)) {
        throw 'Private Python could not be verified.'
    }
    return $portableExe
}

$selected = Find-BubblePython
$oldRoot = $env:WBR_HOME
try {
    $env:WBR_HOME = $runtimeRoot
    & $selected -I -B -X utf8 (Join-Path $PSScriptRoot 'report.py') @reportArgs
    $code = $LASTEXITCODE
} finally {
    $env:WBR_HOME = $oldRoot
}
exit $code
