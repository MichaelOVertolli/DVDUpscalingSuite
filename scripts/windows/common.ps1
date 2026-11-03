# Shared helpers for the Windows ISO tooling (plan D15). Dot-source it: . "$PSScriptRoot\common.ps1"
# Windows PowerShell 5.1 compatible. Tool locations can be overridden with DVDUP_MSYS2_BIN,
# DVDUP_CYGWIN_BIN and DVDUP_FFMPEG_BIN. All decisions are made by riplib.py; this file only finds
# tools and runs them.

$script:DvdupInstall = @{
    msys2   = 'winget install --id MSYS2.MSYS2 -e; then: C:\msys64\usr\bin\pacman.exe -S --noconfirm mingw-w64-ucrt-x86_64-libdvdcss mingw-w64-ucrt-x86_64-libdvdread'
    cygwin  = 'winget install --id Cygwin.Cygwin -e; then: Invoke-WebRequest https://cygwin.com/setup-x86_64.exe -OutFile $env:TEMP\setup-x86_64.exe; & $env:TEMP\setup-x86_64.exe -q --no-admin -R C:\cygwin64 -s https://mirrors.kernel.org/sourceware/cygwin/ -P ddrescue'
    ffmpeg  = 'winget install --id BtbN.FFmpeg.GPL.8.0 -e'
    uv      = 'winget install --id astral-sh.uv -e'
    python  = 'uv python install 3.12'
}

function Invoke-Native {
    # Run a native program; return its exit code and its stdout+stderr lines. PowerShell 5.1 turns
    # redirected stderr into error records, so the preference is relaxed for the call.
    param([Parameter(Mandatory)][string]$Exe, [string[]]$Arguments = @())
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $lines = @(& $Exe @Arguments 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $old
    }
    [pscustomobject]@{ Code = $code; Output = $lines }
}

function Invoke-Logged {
    # Run a native program, echo its output to the console and write it to a UTF-8 log file.
    param([Parameter(Mandatory)][string]$Exe, [string[]]$Arguments = @(), [Parameter(Mandatory)][string]$LogPath)
    $writer = New-Object IO.StreamWriter($LogPath, $false, (New-Object Text.UTF8Encoding $false))
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Exe @Arguments 2>&1 | ForEach-Object {
            $line = "$_"
            $writer.WriteLine($line)
            $writer.Flush()
            Write-Host $line
        }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $old
        $writer.Dispose()
    }
    return $code
}

function Get-MsysBin {
    if ($env:DVDUP_MSYS2_BIN) { return $env:DVDUP_MSYS2_BIN }
    return 'C:\msys64\ucrt64\bin'
}

function Get-CygwinBin {
    if ($env:DVDUP_CYGWIN_BIN) { return $env:DVDUP_CYGWIN_BIN }
    return 'C:\cygwin64\bin'
}

function Test-FfmpegBin {
    # A usable ffmpeg directory has ffmpeg.exe and ffprobe.exe, version 8.0, and the dvdvideo demuxer.
    param([string]$Dir)
    $ffmpeg = Join-Path $Dir 'ffmpeg.exe'
    $ffprobe = Join-Path $Dir 'ffprobe.exe'
    if (-not ((Test-Path -LiteralPath $ffmpeg) -and (Test-Path -LiteralPath $ffprobe))) { return $false }
    $version = Invoke-Native $ffmpeg @('-hide_banner', '-version')
    $firstLine = [string]($version.Output | Select-Object -First 1)
    if ($version.Code -ne 0 -or -not ($firstLine -match '^ffmpeg version n?8\.0')) {
        return $false
    }
    $demuxer = Invoke-Native $ffmpeg @('-hide_banner', '-h', 'demuxer=dvdvideo')
    return ($demuxer.Code -eq 0 -and ($demuxer.Output -join "`n") -match 'Demuxer dvdvideo')
}

function Find-FfmpegBin {
    $candidates = New-Object System.Collections.Generic.List[string]
    if ($env:DVDUP_FFMPEG_BIN) { $candidates.Add($env:DVDUP_FFMPEG_BIN) }
    $onPath = Get-Command ffmpeg.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($onPath) { $candidates.Add((Split-Path -Parent $onPath.Source)) }
    $packages = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages'
    Get-ChildItem -LiteralPath $packages -Directory -Filter 'BtbN.FFmpeg.GPL.8.0_*' -ErrorAction SilentlyContinue |
        ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -Directory -Filter 'ffmpeg-*' } |
        ForEach-Object { $candidates.Add((Join-Path $_.FullName 'bin')) }
    foreach ($dir in $candidates) {
        if (Test-FfmpegBin $dir) { return $dir }
    }
    return $null
}

function Get-DvdupTools {
    # Resolve every tool; .Missing lists what is absent with its install command.
    param([switch]$NeedFfmpeg, [switch]$NeedRip)
    $tools = [ordered]@{ Missing = New-Object System.Collections.Generic.List[object] }
    $uv = Get-Command uv.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    $tools.uv = if ($uv) { $uv.Source } else { $null }
    if (-not $tools.uv) {
        $tools.Missing.Add([pscustomobject]@{ Tool = 'uv'; Install = $script:DvdupInstall.uv })
    } else {
        $py = Invoke-Native $tools.uv @('python', 'find', '3.12')
        if ($py.Code -ne 0) {
            $tools.Missing.Add([pscustomobject]@{ Tool = 'Python 3.12 (uv)'; Install = $script:DvdupInstall.python })
        }
    }
    if ($NeedRip) {
        $msys = Get-MsysBin
        foreach ($dll in 'libdvdcss-2.dll', 'libdvdread-8.dll') {
            if (-not (Test-Path -LiteralPath (Join-Path $msys $dll))) {
                $tools.Missing.Add([pscustomobject]@{ Tool = "MSYS2 $dll ($msys)"; Install = $script:DvdupInstall.msys2 })
            }
        }
        $tools.MsysBin = $msys
        $cyg = Get-CygwinBin
        foreach ($exe in 'ddrescue', 'ddrescuelog', 'dd', 'cygpath') {
            $path = Join-Path $cyg "$exe.exe"
            if (Test-Path -LiteralPath $path) { $tools[$exe] = $path }
            else { $tools.Missing.Add([pscustomobject]@{ Tool = "Cygwin $exe ($cyg)"; Install = $script:DvdupInstall.cygwin }) }
        }
    }
    if ($NeedFfmpeg) {
        $bin = Find-FfmpegBin
        if ($bin) {
            $tools.ffmpeg = Join-Path $bin 'ffmpeg.exe'
            $tools.ffprobe = Join-Path $bin 'ffprobe.exe'
        } else {
            $tools.Missing.Add([pscustomobject]@{ Tool = 'ffmpeg/ffprobe 8.0 with the dvdvideo demuxer'; Install = $script:DvdupInstall.ffmpeg })
        }
    }
    return $tools
}

function Invoke-DvdupPy {
    # Run one of this directory's Python scripts with uv (stdlib only, isolated); returns stdout.
    param([Parameter(Mandatory)][string]$Uv, [Parameter(Mandatory)][string]$Script, [string[]]$Arguments = @())
    $path = Join-Path $PSScriptRoot $Script
    $out = & $Uv run --no-project --python 3.12 python -I $path @Arguments
    return ($out -join "`n")
}

function Read-DeviceSector {
    # One 2048-byte sector from the raw volume \\.\X: (read-only).
    param([Parameter(Mandatory)][string]$Letter, [Parameter(Mandatory)][long]$Sector)
    $fs = [IO.File]::Open("\\.\${Letter}:", 'Open', 'Read', 'ReadWrite')
    try {
        $fs.Position = $Sector * 2048
        $buf = New-Object byte[] 2048
        $n = $fs.Read($buf, 0, 2048)
        if ($n -ne 2048) { throw "short read at sector $Sector of ${Letter}: ($n bytes)" }
        return , $buf
    } finally {
        $fs.Dispose()
    }
}

function New-DvdupTempDir {
    $dir = Join-Path ([IO.Path]::GetTempPath()) ('dvdup-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Path $dir | Out-Null
    return $dir
}

function Write-Utf8File {
    param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)][AllowEmptyString()][string]$Text)
    [IO.File]::WriteAllText($Path, $Text, (New-Object Text.UTF8Encoding $false))
}
