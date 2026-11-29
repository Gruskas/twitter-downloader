param(
    [ValidateSet("all", "portable", "installer")]
    [string]$Mode = "all",
    [string]$FfmpegPath = "",
    [switch]$SkipFfmpeg
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

function Resolve-Python {
    $venvPython = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path $venvPython) {
        return $venvPython
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    throw "Python executable not found. Create .venv or install Python 3.10+."
}

function Resolve-RealFile([string]$Path) {
    $item = Get-Item $Path -ErrorAction Stop
    if ($item.LinkType -and $item.Target) {
        $target = @($item.Target)[0]
        if (Test-Path $target) {
            return (Resolve-Path $target).Path
        }
    }
    return (Resolve-Path $Path).Path
}

function Test-RealFfmpegBinary([string]$Path) {
    if (-not $Path -or -not (Test-Path $Path -PathType Leaf)) {
        return $false
    }
    $item = Get-Item $Path -ErrorAction SilentlyContinue
    # Reject tiny Chocolatey/Scoop shim executables (< 5 MB)
    return ($null -ne $item -and $item.Length -ge 5MB)
}

function Resolve-Ffmpeg([string]$ExplicitPath) {
    if ($ExplicitPath) {
        if (-not (Test-Path $ExplicitPath)) {
            throw "Specified FFmpeg path does not exist: $ExplicitPath"
        }
        $resolved = Resolve-RealFile $ExplicitPath
        if (-not (Test-RealFfmpegBinary $resolved)) {
            throw "Specified FFmpeg binary looks like a shim or invalid file (< 5 MB): $resolved"
        }
        return $resolved
    }

    $candidates = New-Object System.Collections.Generic.List[string]

    $cmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if ($cmd) {
        $candidates.Add((Resolve-RealFile $cmd.Source))
    }

    # Chocolatey puts a tiny shim in chocolatey\bin; locate the real binary in lib\ffmpeg*
    $chocoLib = if ($env:ChocolateyInstall) { Join-Path $env:ChocolateyInstall "lib" } else { "C:\ProgramData\chocolatey\lib" }
    if (Test-Path $chocoLib) {
        $chocoBins = Get-ChildItem -Path $chocoLib -Filter "ffmpeg.exe" -Recurse -File -ErrorAction SilentlyContinue |
            Sort-Object Length -Descending
        foreach ($bin in $chocoBins) {
            $candidates.Add($bin.FullName)
        }
    }

    foreach ($candidate in @(
        "C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        "C:\ffmpeg\bin\ffmpeg.exe"
    )) {
        if (Test-Path $candidate) {
            $candidates.Add((Resolve-RealFile $candidate))
        }
    }

    foreach ($candidate in $candidates) {
        if (Test-RealFfmpegBinary $candidate) {
            return $candidate
        }
    }

    if ($candidates.Count -gt 0) {
        throw "Found only FFmpeg shim/stub (< 5 MB), refusing to bundle broken binary: $($candidates[0]). Pass -FfmpegPath with the real ffmpeg.exe."
    }
    return $null
}

function Resolve-Iscc {
    $cmd = Get-Command iscc -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    foreach ($candidate in @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }
    return $null
}

$Python = Resolve-Python
Write-Host "Using Python: $Python"

$AppVersion = (& $Python -c "import version; print(version.APP_VERSION)").Trim()
if (-not $AppVersion) {
    throw "Could not read APP_VERSION from version.py."
}
Write-Host "Building version: $AppVersion"

& $Python -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing build dependencies from requirements-build.txt..."
    & $Python -m pip install -r (Join-Path $Root "requirements-build.txt")
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install PyInstaller."
    }
}

New-Item -ItemType Directory -Force -Path (Join-Path $Root "build") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $Root "dist") | Out-Null

$CommonPyInstallerArgs = @(
    "--noconfirm",
    "--clean",
    "--windowed",
    "--collect-all", "customtkinter",
    "--collect-all", "yt_dlp",
    "--hidden-import", "PIL._tkinter_finder"
)

$IconPngPath = Join-Path $Root "icon.png"
$IconIcoPath = Join-Path $Root "build\icon.ico"
if (Test-Path $IconPngPath) {
    Write-Host "Generating Windows icon from icon.png..."
    & $Python -c "import sys; from PIL import Image; img = Image.open(sys.argv[1]).convert('RGBA'); img.save(sys.argv[2], format='ICO', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])" $IconPngPath $IconIcoPath
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to generate icon.ico from icon.png."
    }
    $CommonPyInstallerArgs += @(
        "--icon", $IconIcoPath,
        "--add-data", "$IconIcoPath;.",
        "--add-data", "$IconPngPath;."
    )
} else {
    Write-Warning "icon.png not found. Building with default icon."
    $IconIcoPath = $null
}

if (-not $SkipFfmpeg) {
    $ResolvedFfmpeg = Resolve-Ffmpeg $FfmpegPath
    if ($ResolvedFfmpeg) {
        $ffmpegMb = [math]::Round(((Get-Item $ResolvedFfmpeg).Length / 1MB), 2)
        Write-Host "Bundling FFmpeg ($ffmpegMb MB): $ResolvedFfmpeg"
        $CommonPyInstallerArgs += @("--add-binary", "$ResolvedFfmpeg;.")
    } else {
        Write-Warning "FFmpeg not found. Building without bundled ffmpeg.exe (users will need FFmpeg in PATH)."
    }
} else {
    Write-Host "Skipping FFmpeg bundling (-SkipFfmpeg)."
}

function Remove-DirSafe([string]$Path) {
    if (-not (Test-Path $Path)) {
        return
    }
    for ($attempt = 1; $attempt -le 5; $attempt++) {
        try {
            Remove-Item -Path $Path -Recurse -Force -ErrorAction Stop
            return
        } catch {
            if ($attempt -eq 5) {
                throw "Could not clean directory '$Path' (file may be locked by antivirus or running app): $($_.Exception.Message)"
            }
            Start-Sleep -Milliseconds 300
        }
    }
}

if ($Mode -in @("all", "portable")) {
    Write-Host "`n=== Building Portable (.exe) ==="
    $PortableWork = Join-Path $Root "build\portable"
    Remove-DirSafe $PortableWork
    $PortableArgs = @(
        "-m", "PyInstaller",
        "--onefile",
        "--name", "TwitterDownloader-Portable",
        "--workpath", $PortableWork,
        "--specpath", (Join-Path $Root "build")
    ) + $CommonPyInstallerArgs + @((Join-Path $Root "app.py"))

    & $Python @PortableArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Portable build failed."
    }
    Write-Host "Portable build created: dist\TwitterDownloader-Portable.exe"
}

if ($Mode -in @("all", "installer")) {
    Write-Host "`n=== Building Installer App Bundle (--onedir) ==="
    $OnedirWork = Join-Path $Root "build\onedir"
    Remove-DirSafe $OnedirWork
    $OnedirArgs = @(
        "-m", "PyInstaller",
        "--onedir",
        "--name", "TwitterDownloader",
        "--workpath", $OnedirWork,
        "--specpath", (Join-Path $Root "build")
    ) + $CommonPyInstallerArgs + @((Join-Path $Root "app.py"))

    & $Python @OnedirArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Installer app bundle build failed."
    }

    $MarkerPath = Join-Path $Root "build\.installed"
    Set-Content -Path $MarkerPath -Value "installed" -NoNewline

    $Iscc = Resolve-Iscc
    if (-not $Iscc) {
        throw "Inno Setup 6 (ISCC.exe) not found. Install it via: winget install JRSoftware.InnoSetup"
    }

    $IsccArgs = @("/DMyAppVersion=$AppVersion")
    if ($IconIcoPath -and (Test-Path $IconIcoPath)) {
        $IsccArgs += "/DMyAppIcon=$IconIcoPath"
    }
    $IsccArgs += (Join-Path $Root "installer.iss")

    Write-Host "Compiling Inno Setup installer using: $Iscc"
    & $Iscc @IsccArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Inno Setup compilation failed."
    }
    Write-Host "Installer created: dist\TwitterDownloader-Setup.exe"
}

Write-Host "`nBuild completed successfully."
