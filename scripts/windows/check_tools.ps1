<#
.SYNOPSIS
Check the Windows tools the ISO scripts need (plan D15) and print the install command for each
missing one. Exit 1 if anything is missing.

.DESCRIPTION
Checks: MSYS2 UCRT64 libdvdcss-2.dll and libdvdread-8.dll (C:\msys64\ucrt64\bin, or
DVDUP_MSYS2_BIN); Cygwin ddrescue, ddrescuelog, dd and cygpath (C:\cygwin64\bin, or
DVDUP_CYGWIN_BIN); ffmpeg/ffprobe 8.0 with the dvdvideo demuxer (DVDUP_FFMPEG_BIN, PATH, or the
winget BtbN.FFmpeg.GPL.8.0 package directory); uv and a Python 3.12 that uv can run.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\common.ps1"

$tools = Get-DvdupTools -NeedRip -NeedFfmpeg

function Show-Version([string]$Label, [string]$Exe, [string[]]$Arguments) {
    $r = Invoke-Native $Exe $Arguments
    Write-Host ("ok       {0,-12} {1}  [{2}]" -f $Label, $Exe, ([string]($r.Output | Select-Object -First 1)).Trim())
}

if ($tools.uv) { Show-Version 'uv' $tools.uv @('--version') }
if ($tools.MsysBin) {
    foreach ($pc in 'libdvdcss', 'dvdread') {
        $file = Join-Path (Split-Path -Parent $tools.MsysBin) "lib\pkgconfig\$pc.pc"
        $ver = if (Test-Path -LiteralPath $file) { (Select-String -LiteralPath $file -Pattern '^Version:\s*(\S+)').Matches[0].Groups[1].Value } else { 'version unknown' }
        if (Test-Path -LiteralPath (Join-Path $tools.MsysBin $(if ($pc -eq 'dvdread') { 'libdvdread-8.dll' } else { 'libdvdcss-2.dll' }))) {
            Write-Host ("ok       {0,-12} {1}  [{2}]" -f $pc, $tools.MsysBin, $ver)
        }
    }
}
if ($tools.ddrescue) { Show-Version 'ddrescue' $tools.ddrescue @('--version') }
if ($tools.ddrescuelog) { Show-Version 'ddrescuelog' $tools.ddrescuelog @('--version') }
if ($tools.dd) { Show-Version 'dd' $tools.dd @('--version') }
if ($tools.ffmpeg) { Show-Version 'ffmpeg' $tools.ffmpeg @('-hide_banner', '-version') }
if ($tools.ffprobe) { Show-Version 'ffprobe' $tools.ffprobe @('-hide_banner', '-version') }

if ($tools.Missing.Count -gt 0) {
    foreach ($m in $tools.Missing) {
        Write-Host ("MISSING  {0}" -f $m.Tool) -ForegroundColor Red
        Write-Host ("         install: {0}" -f $m.Install)
    }
    exit 1
}
Write-Host 'All tools present.'
exit 0
