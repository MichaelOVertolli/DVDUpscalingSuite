<#
.SYNOPSIS
Pre-rip cadence triage of the disc in a drive (plan P7). No rip, a few minutes per disc.

.DESCRIPTION
Uses the BtbN Windows ffmpeg/ffprobe 8.0, which reads CSS discs straight from the drive.
1. Read the title count N from <drive>\VIDEO_TS\VIDEO_TS.IFO; ffprobe each title (-f dvdvideo
   -title 1..N), skipping any title ffprobe cannot open; keep the longest (ties: lowest number).
2. The prior: repeat_pict and interlaced_frame over the first 600 s. Pass 1: idet (per-frame
   metadata, summed) over two 120-s windows starting at 25% and 60% of the title.
3. riplib.py triage computes the verdict (soft_telecine, progressive, hard_telecine-like,
   interlaced-like or unclear), prints one line and, with -Root, appends a row to <Root>\triage.csv.
The verdict is a hint for choosing discs, not the classifier.

.EXAMPLE
.\triage_disc.ps1 -Drive F: -Root D:\ISOs
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z]:?$')][string]$Drive,
    [string]$Root
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\common.ps1"

function Stop-Triage([string]$Message) {
    Write-Host "triage_disc: $Message" -ForegroundColor Red
    exit 1
}

$tools = Get-DvdupTools -NeedFfmpeg
if ($tools.Missing.Count -gt 0) { Stop-Triage 'tools missing; run check_tools.ps1' }
$letter = $Drive.Substring(0, 1).ToUpper()
$input_ = "${letter}:"
$tmp = New-DvdupTempDir

$sector = Read-DeviceSector -Letter $letter -Sector 16
[IO.File]::WriteAllBytes((Join-Path $tmp 'pvd.bin'), $sector)
$pvd = Invoke-DvdupPy $tools.uv 'riplib.py' @('pvd', (Join-Path $tmp 'pvd.bin')) | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { Stop-Triage "sector 16 of $input_ is not an ISO 9660 volume descriptor" }

# 1. titles: the count comes from VIDEO_TS.IFO (never scrambled); unreadable titles are skipped
$ifo = "${letter}:\VIDEO_TS\VIDEO_TS.IFO"
if (-not (Test-Path -LiteralPath $ifo)) { Stop-Triage "$ifo not found; is this a DVD-Video disc?" }
$countJson = Invoke-DvdupPy $tools.uv 'riplib.py' @('title-count', $ifo)
if ($LASTEXITCODE -ne 0) { Stop-Triage "cannot read the title count from $ifo" }
$titleCount = [int]($countJson | ConvertFrom-Json).titles
Write-Host "VIDEO_TS.IFO: $titleCount title(s)"
$titles = @()
for ($t = 1; $t -le $titleCount; $t++) {
    $r = Invoke-Native $tools.ffprobe @('-v', 'error', '-f', 'dvdvideo', '-title', "$t", '-i', $input_,
        '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1')
    $value = $r.Output | Where-Object { $_ -match '^\d+(\.\d+)?$' } | Select-Object -Last 1
    if ($r.Code -ne 0 -or -not $value) {
        Write-Host ("title {0,2}: unreadable, skipped" -f $t)
        continue
    }
    $titles += [pscustomobject]@{ Title = $t; Duration = [double]::Parse($value, [Globalization.CultureInfo]::InvariantCulture) }
    Write-Host ("title {0,2}: {1,8:N1} s" -f $t, $titles[-1].Duration)
}
if ($titles.Count -eq 0) { Stop-Triage "no readable title on $input_" }
$longest = $titles | Sort-Object -Property @{ Expression = 'Duration'; Descending = $true }, Title | Select-Object -First 1
$title = $longest.Title
$duration = $longest.Duration
$durationText = $duration.ToString('0.###', [Globalization.CultureInfo]::InvariantCulture)
Write-Host "longest: title $title ($durationText s)"

# 2. prior (ffprobe frame flags over the first 600 s)
$priorFile = Join-Path $tmp 'prior.txt'
$r = Invoke-Native $tools.ffprobe @('-v', 'error', '-f', 'dvdvideo', '-title', "$title", '-i', $input_,
    '-read_intervals', '%+600', '-select_streams', 'v:0',
    '-show_entries', 'frame=interlaced_frame,top_field_first,repeat_pict', '-of', 'compact=p=0', '-o', $priorFile)
if ($r.Code -ne 0) { Stop-Triage "ffprobe prior failed: $($r.Output -join ' ')" }

# 2. pass 1 (idet) over two 120-s windows; metadata files are written relative to the temp dir
$idetArgs = @()
Push-Location -LiteralPath $tmp
try {
    foreach ($fraction in 0.25, 0.60) {
        $start = [math]::Floor($duration * $fraction)
        $name = 'idet-{0:D2}.txt' -f [int]($fraction * 100)
        $r = Invoke-Native $tools.ffmpeg @('-hide_banner', '-nostdin', '-v', 'error', '-f', 'dvdvideo',
            '-title', "$title", '-ss', "$start", '-i', $input_, '-t', '120', '-map', '0:v:0',
            '-vf', "idet,metadata=mode=print:file=$name", '-an', '-f', 'null', '-')
        if ($r.Code -ne 0) { Stop-Triage "ffmpeg idet window at $start s failed: $($r.Output -join ' ')" }
        $idetArgs += @('--idet', (Join-Path $tmp $name))
    }
} finally {
    Pop-Location
}

# 3. verdict
$triageArgs = @('triage', '--prior', $priorFile) + $idetArgs + @('--label', $pvd.label,
    '--serial', $pvd.serial, '--title', "$title", '--duration', $durationText)
if ($Root) { $triageArgs += @('--csv', (Join-Path $Root 'triage.csv')) }
$line = Invoke-DvdupPy $tools.uv 'riplib.py' $triageArgs
if ($LASTEXITCODE -ne 0) { Stop-Triage 'riplib.py triage failed' }
Write-Output $line
Remove-Item -LiteralPath $tmp -Recurse -Force
exit 0
