$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$LogDir = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir ("setup_{0}.log" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))
Start-Transcript -Path $LogFile -Append | Out-Null

function Write-Step([string]$Message) { Write-Host "`n[PMAY] $Message" -ForegroundColor Cyan }
function Refresh-UserPath {
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $env:Path = "$machinePath;$userPath"
}
function Get-PythonCandidate {
    Refresh-UserPath
    $launcher = Get-Command 'py.exe' -ErrorAction SilentlyContinue
    if ($launcher) {
        foreach ($minor in @('3.13','3.12','3.11')) {
            try {
                $exe = & $launcher.Source "-$minor" -c "import sys;print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $exe) {
                    return [pscustomobject]@{ Command = $launcher.Source; Args = @("-$minor"); Exe = ([string]$exe | Select-Object -Last 1).Trim(); Version = $minor }
                }
            } catch { }
        }
    }
    $python = Get-Command 'python.exe' -ErrorAction SilentlyContinue
    if ($python) {
        try {
            $info = & $python.Source -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}|{sys.executable}')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $info) {
                $parts = ([string]$info | Select-Object -Last 1).Trim().Split('|')
                if ($parts.Count -eq 2 -and $parts[0] -in @('3.11','3.12','3.13')) {
                    return [pscustomobject]@{ Command = $python.Source; Args = @(); Exe = $parts[1]; Version = $parts[0] }
                }
            }
        } catch { }
    }
    return $null
}

try {
    Write-Step 'Checking supported Python runtime (3.11–3.13).'
    $Python = Get-PythonCandidate
    if (-not $Python) {
        Write-Step 'Python is not installed. Installing official Python 3.13.17 for this Windows user.'
        $arch = $env:PROCESSOR_ARCHITECTURE
        if ($arch -eq 'ARM64') {
            $winget = Get-Command 'winget.exe' -ErrorAction SilentlyContinue
            if (-not $winget) { throw 'ARM64 Windows detected. Install Python 3.13 with the official Python Install Manager, then run this file again.' }
            & $winget.Source install --id Python.Python.3.13 --exact --scope user --silent --accept-package-agreements --accept-source-agreements
            if ($LASTEXITCODE -ne 0) { throw 'Python installation through winget failed. See the setup log.' }
        } elseif ($arch -eq 'AMD64') {
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $installer = Join-Path $env:TEMP 'pmay-python-3.13.17-amd64.exe'
            $url = 'https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe'
            Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing
            $expected = '5da012101ba2e17113a9a1cd901e9ce1441086f2b7ecb5de06ec94163899a190'
            $actual = (Get-FileHash -Path $installer -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($actual -ne $expected) { throw 'Python installer checksum did not match python.org. Installer was not run.' }
            $proc = Start-Process -FilePath $installer -ArgumentList @('/quiet','InstallAllUsers=0','PrependPath=1','Include_launcher=1','Include_pip=1','Include_test=0','Shortcuts=0','Include_doc=0') -Wait -PassThru
            if ($proc.ExitCode -notin @(0,3010)) { throw "Python installer exited with code $($proc.ExitCode)." }
        } else {
            throw "Unsupported Windows architecture '$arch'. This Windows installer requires 64-bit Windows. Use Docker on a supported 64-bit computer."
        }
        Start-Sleep -Seconds 3
        $Python = Get-PythonCandidate
        if (-not $Python) {
            $expectedExe = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'
            if (Test-Path $expectedExe) { $Python = [pscustomobject]@{ Command = $expectedExe; Args = @(); Exe = $expectedExe; Version = '3.13' } }
        }
        if (-not $Python) { throw 'Python installation completed but the interpreter could not be found. Restart Windows once and run again.' }
    }
    Write-Host "Using Python $($Python.Version): $($Python.Exe)"

    # Windows package installation can exceed MAX_PATH when the project is
    # extracted beneath a deeply nested office folder. Keep the virtual
    # environment outside long project roots while leaving source/data in place.
    # A per-project hash prevents two PMAY copies from accidentally sharing a venv.
    $VenvToken = '.venv'
    if ($Root.Length -gt 90) {
        $normalizedRoot = $Root.TrimEnd('\').ToLowerInvariant()
        $sha = [System.Security.Cryptography.SHA256]::Create()
        try {
            $rootHashBytes = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($normalizedRoot))
        } finally {
            $sha.Dispose()
        }
        $rootHash = ([BitConverter]::ToString($rootHashBytes).Replace('-', '').Substring(0, 10)).ToLowerInvariant()
        $venvParent = Join-Path $env:LOCALAPPDATA 'PMAY'
        New-Item -ItemType Directory -Force -Path $venvParent | Out-Null
        $VenvToken = "v9_5_$rootHash"
        $Venv = Join-Path $venvParent $VenvToken
        Write-Step "Long project folder detected ($($Root.Length) characters). Using the short environment path: $Venv"
    } else {
        $Venv = Join-Path $Root '.venv'
    }
    $VenvPython = Join-Path $Venv 'Scripts\python.exe'
    # Store only an ASCII token (not a full user-profile path) so the BAT helper
    # can resolve non-ASCII Windows profile names safely through %LOCALAPPDATA%.
    $VenvPointer = Join-Path $Root '.pmay_venv_path.txt'
    [System.IO.File]::WriteAllText($VenvPointer, $VenvToken, [System.Text.Encoding]::ASCII)
    $ReuseVenv = $false
    if (Test-Path $VenvPython) {
        $venvVer = & $VenvPython -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        if ($LASTEXITCODE -eq 0 -and ([string]$venvVer).Trim() -in @('3.11','3.12','3.13')) { $ReuseVenv = $true }
        else {
            $backupName = "venv_incompatible_{0}" -f (Get-Date -Format 'yyyyMMdd_HHmmss')
            if ($VenvToken -eq '.venv') {
                $backupPath = Join-Path $Root (".venv_incompatible_{0}" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))
            } else {
                $backupPath = Join-Path (Split-Path -Parent $Venv) ("$VenvToken`_$backupName")
            }
            Move-Item -Path $Venv -Destination $backupPath
            Write-Host "Old virtual environment preserved at $backupPath"
        }
    }
    if (-not $ReuseVenv) {
        Write-Step 'Creating an isolated project environment.'
        $baseArgs = @($Python.Args)
        & $Python.Command @baseArgs -m venv $Venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the virtual environment.' }
    }

    Write-Step 'Repairing pip locally and checking the pinned project dependencies.'
    & $VenvPython -m ensurepip --upgrade
    if ($LASTEXITCODE -ne 0) { throw 'Could not initialise pip inside the project environment.' }
    & $VenvPython -m pip install --disable-pip-version-check --no-warn-script-location -r (Join-Path $Root 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. The setup log contains the package error.' }
    & $VenvPython -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Python dependency conflict detected by pip check.' }

    Write-Step 'Running application environment diagnostics.'
    & $VenvPython (Join-Path $Root 'diagnostics.py')
    if ($LASTEXITCODE -ne 0) { throw 'Environment diagnostics failed. Read logs and restore the required project files.' }

    Write-Step 'Running the project regression tests.'
    & $VenvPython -m unittest discover -s tests -v
    if ($LASTEXITCODE -ne 0) { throw 'Project regression tests failed. Dashboard was not started.' }

    Write-Step 'Starting PMAY NMRDA Dashboard at http://localhost:8501'
    Write-Host 'Keep this window open while using the dashboard. Press Ctrl+C to stop it.' -ForegroundColor Yellow
    & $VenvPython -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless false --browser.gatherUsageStats false
    if ($LASTEXITCODE -ne 0) { throw 'Streamlit stopped with an error. See the setup log and terminal output.' }
} catch {
    Write-Host "`nPMAY STARTUP FAILED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Diagnostic log: $LogFile" -ForegroundColor Yellow
    Write-Host 'Do not delete the database or encryption key while troubleshooting.' -ForegroundColor Yellow
    try { Stop-Transcript | Out-Null } catch { }
    Read-Host 'Press Enter to close'
    exit 1
}

try { Stop-Transcript | Out-Null } catch { }
