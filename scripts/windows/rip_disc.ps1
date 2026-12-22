<#
.SYNOPSIS
Make a raw (still-scrambled) archive image of a DVD on Windows, plus its title-key cache (plan D15).

.DESCRIPTION
Writes the archive set to <Root>\<Category>\:
  <stem>.raw.iso, <stem>.map (ddrescue mapfile), <stem>.ddrescue-pass<N>.log,
  <stem>.dvdcss\<LABEL>-<serial>-0000000000\ (title keys) + original-cache-dir.txt,
  <stem>.rip.json (label, serial, sizes, ddrescue totals, drive, tool versions, timings).
<stem> is -Name or the volume label, through the dvdup filename whitelist. A generic label
(DVD_VIDEO, DVDVIDEO, DVD, VIDEO_TS, DISC, any case, or one with no usable characters) needs -Name:
without it the script stops before authenticating (gate 'name').

Steps: read the PVD from the drive; find the drive's Cygwin /dev/srN by matching label and serial;
refuse a mismatched or completed set (an existing matching .raw.iso + .map is resumed); authenticate
and cache every title key (dvdcss_keys.py), then immediately ddrescue -b 2048 -n; if anything is
unrescued, re-authenticate and ddrescue -b 2048 -r3 on the same mapfile; then the gates (zero
non-rescued bytes in the mapfile; image size >= PVD size, with every sector past the PVD volume all
zero, as drive-capacity padding; last PVD sector non-zero, or all zero only as blank slack after
the UDF partition's non-zero last sector; .rip.json gates records trailing_zero_sectors,
udf_partition_end and volume_slack_sectors); then archive the key cache under its image name
(never overwriting a differing file) and write .rip.json. A disc that is not CSS-scrambled has no title keys, so it gets
no .dvdcss folder (.rip.json keys.archived records skipped: unscrambled).
Exit 1 names the failed gate. The disc must stay in the drive, and the drive connected, from
authentication to the end of imaging. Nothing in a completed set is deleted or overwritten.

-AllowBadSectors makes a partial image of a damaged disc with an unreadable band. A failed title-key
seek is tolerated (with a warning, recorded in .rip.json keys.failed_vobs) only if each failed VOB
is part 2-9 of a title set whose VTS_nn_1.VOB key was read; imaging is one quick pass,
ddrescue -b 2048 -n -N (no scraping, no sweeping), with no -r3 retry pass. If the unrescued-bytes
gate is the only one that fails, the keys are still archived and .rip.json gets status 'incomplete'
with unrescued_bytes, unrescued_ranges (inclusive 2048-byte sectors) and unrescued_vobs; exit 0.
Any other failed gate still exits 1. Titles in the unread sectors are refused later by
dvdup ingest --allow-unrescued. Without the switch, a tolerable key failure stops at gate
'css-auth' as before, and the message suggests the switch. An 'incomplete' set resumes like an
interrupted one: with the switch, another quick pass; without it, -n then -r3 on the same mapfile.

.EXAMPLE
.\rip_disc.ps1 -Drive F: -Root D:\ISOs -Category Movies
.\rip_disc.ps1 -Drive F: -Root D:\ISOs -Category Movies -Name FILM_B   # label is DVD_VIDEO
.\rip_disc.ps1 -Drive F: -Root D:\ISOs -Category "TV shows" -AllowBadSectors   # damaged disc
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z]:?$')][string]$Drive,
    [Parameter(Mandatory)][string]$Root,
    [Parameter(Mandatory)][ValidateSet('Movies', 'TV shows')][string]$Category,
    [string]$Name,
    [switch]$AllowBadSectors
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\common.ps1"

$started = Get-Date
$letter = $Drive.Substring(0, 1).ToUpper()
$script:ripJsonPath = $null
$script:rip = $null

function Save-Rip {
    if ($script:ripJsonPath -and $script:rip) {
        Write-Utf8File -Path $script:ripJsonPath -Text ($script:rip | ConvertTo-Json -Depth 8)
    }
}

function Stop-Rip([string]$Gate, [string]$Message) {
    Write-Host "rip_disc: FAILED gate '$Gate': $Message" -ForegroundColor Red
    if ($script:rip) {
        $script:rip.failed_gate = $Gate
        $script:rip.failed_message = $Message
        Save-Rip
    }
    exit 1
}

function Get-PvdFromFile([string]$Path, [long]$Offset = 0, [string]$NameOverride) {
    $pyArgs = @('pvd', $Path, '--offset', "$Offset")
    if ($NameOverride) { $pyArgs += @('--name', $NameOverride) }
    $json = Invoke-DvdupPy $tools.uv 'riplib.py' $pyArgs
    if ($LASTEXITCODE -ne 0) { return $null }
    return $json | ConvertFrom-Json
}

function Invoke-Keys([int]$Attempt) {
    $t0 = Get-Date
    $json = Invoke-DvdupPy $tools.uv 'dvdcss_keys.py' @("${letter}:")
    $code = $LASTEXITCODE
    $keysFile = Join-Path $tmp "keys-$Attempt.json"
    Write-Utf8File -Path $keysFile -Text $json
    if ($code -ne 0) {
        # A failed key seek is tolerable only on a later part of a title set whose first part's key
        # was read (riplib.py key-failures), and only with -AllowBadSectors.
        $failure = $null
        if ($json) {
            $failureJson = Invoke-DvdupPy $tools.uv 'riplib.py' @('key-failures', '--keys-json', $keysFile)
            if ($failureJson) { $failure = $failureJson | ConvertFrom-Json }
        }
        if (-not ($failure -and $failure.tolerable -and @($failure.failed_vobs).Count -gt 0)) {
            Stop-Rip 'css-auth' "dvdcss_keys.py exited $code (see the libdvdcss messages above)"
        }
        if (-not $AllowBadSectors) {
            Stop-Rip 'css-auth' ("dvdcss_keys.py exited $code (see the libdvdcss messages above); no title key for " +
                "$(@($failure.failed_vobs) -join ', '); rerun with -AllowBadSectors to image the rest of the disc")
        }
        Write-Warning ("-AllowBadSectors: no title key for $(@($failure.failed_vobs) -join ', ') (unreadable sector?); " +
            "continuing, since $($failure.reason)")
        $script:rip.keys['failed_vobs'] = @($failure.failed_vobs)
    }
    $keys = $json | ConvertFrom-Json
    $uncached = @($keys.vobs | Where-Object { $_.size -gt 0 -and -not $_.cached } | ForEach-Object { $_.name })
    if ($uncached.Count -gt 0) { Write-Warning "no cached key file for: $($uncached -join ', ')" }
    $script:rip.keys.auth_runs += , ([ordered]@{
        started = $t0.ToString('o'); seconds = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1)
        cache_root = $keys.cache_root; cache_dir = $keys.cache_dir; key_files = $keys.key_files
        scrambled = $keys.scrambled
    })
    return [pscustomobject]@{ Keys = $keys; File = $keysFile }
}

function Invoke-Ddrescue([string[]]$Mode) {
    $n = 1
    while (Test-Path -LiteralPath (Join-Path $dir "$stem.ddrescue-pass$n.log")) { $n++ }
    $log = "$stem.ddrescue-pass$n.log"
    $arguments = @('-b', '2048') + $Mode + @($device, "$stem.raw.iso", "$stem.map")
    Write-Host "ddrescue $($arguments -join ' ')  (log: $log)"
    $t0 = Get-Date
    $code = Invoke-Logged -Exe $tools.ddrescue -Arguments $arguments -LogPath (Join-Path $dir $log)
    $script:rip.ddrescue.passes += , ([ordered]@{
        log = $log; argv = @('ddrescue') + $arguments; exit_code = $code
        started = $t0.ToString('o'); seconds = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1)
    })
    Save-Rip
    if ($code -ne 0) { Stop-Rip 'ddrescue' "ddrescue exited $code (log: $log)" }
}

function Get-DdrescuelogT {
    $r = Invoke-Native $tools.ddrescuelog @('-t', "$stem.map")
    $text = $r.Output -join "`n"
    Write-Host $text
    $file = Join-Path $tmp 'ddrescuelog-t.txt'
    Write-Utf8File -Path $file -Text $text
    $json = Invoke-DvdupPy $tools.uv 'riplib.py' @('ddrescuelog-t', $file)
    if ($r.Code -ne 0 -or $LASTEXITCODE -ne 0) { Stop-Rip 'ddrescuelog' "ddrescuelog -t failed: $text" }
    return $json | ConvertFrom-Json
}

# --- tools ---------------------------------------------------------------------------------------
$tools = Get-DvdupTools -NeedRip
if ($tools.Missing.Count -gt 0) {
    Stop-Rip 'tools' "missing: $(($tools.Missing | ForEach-Object { $_.Tool }) -join '; ') (run check_tools.ps1)"
}
$tmp = New-DvdupTempDir

# --- 1. PVD from the drive -------------------------------------------------------------------------
try {
    $sector = Read-DeviceSector -Letter $letter -Sector 16
} catch {
    Stop-Rip 'drive' "cannot read sector 16 of ${letter}: ($($_.Exception.Message))"
}
$drivePvdFile = Join-Path $tmp 'drive-pvd.bin'
[IO.File]::WriteAllBytes($drivePvdFile, $sector)
$pvd = Get-PvdFromFile -Path $drivePvdFile -NameOverride $Name
if (-not $pvd) { Stop-Rip 'drive' "sector 16 of ${letter}: is not an ISO 9660 primary volume descriptor" }
if (-not $Name -and $pvd.generic_label) {
    Stop-Rip 'name' "the volume label '$($pvd.label)' does not name the disc; rerun with -Name <stem> (e.g. -Name THE_TITLE)"
}
$stem = $pvd.stem
$dir = Join-Path $Root $Category
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$iso = Join-Path $dir "$stem.raw.iso"
$map = Join-Path $dir "$stem.map"
$keysDest = Join-Path $dir "$stem.dvdcss"
$script:ripJsonPath = Join-Path $dir "$stem.rip.json"
Write-Host "disc: label $($pvd.label), serial $($pvd.serial), $($pvd.volume_bytes) bytes -> $dir\$stem.*"

# --- 2. drive letter -> Cygwin /dev/srN ----------------------------------------------------------
$device = $null
foreach ($n in 0..3) {
    $winOut = Join-Path $tmp "sr$n.bin"
    $cygOut = ((Invoke-Native $tools.cygpath @('-u', $winOut)).Output | Select-Object -First 1)
    $r = Invoke-Native $tools.dd @("if=/dev/sr$n", 'bs=2048', 'skip=16', 'count=1', "of=$cygOut", 'status=none')
    if ($r.Code -ne 0 -or -not (Test-Path -LiteralPath $winOut) -or (Get-Item -LiteralPath $winOut).Length -ne 2048) { continue }
    $candidate = Get-PvdFromFile -Path $winOut
    if ($candidate -and $candidate.label -eq $pvd.label -and $candidate.serial -eq $pvd.serial) {
        $device = "/dev/sr$n"
        break
    }
}
if (-not $device) { Stop-Rip 'device' "no Cygwin /dev/sr0..sr3 shows label $($pvd.label) serial $($pvd.serial)" }
Write-Host "drive ${letter}: is $device"

# --- 3. refuse, resume or start ------------------------------------------------------------------
$resume = $false
if (Test-Path -LiteralPath $script:ripJsonPath) {
    $previous = Get-Content -Raw -LiteralPath $script:ripJsonPath | ConvertFrom-Json
    if ($previous.status -eq 'complete') {
        $script:ripJsonPath = $null
        Stop-Rip 'complete-set' "$stem.rip.json marks a completed set; it is never overwritten"
    }
    if ($previous.serial -ne $pvd.serial -or $previous.label -ne $pvd.label) {
        $script:ripJsonPath = $null
        Stop-Rip 'serial' "$stem.rip.json belongs to $($previous.label) $($previous.serial), the drive holds $($pvd.label) $($pvd.serial)"
    }
}
if (Test-Path -LiteralPath $iso) {
    if (-not (Test-Path -LiteralPath $map)) { Stop-Rip 'resume' "$stem.raw.iso exists without $stem.map" }
    if (-not (Test-Path -LiteralPath $script:ripJsonPath)) {
        $imagePvd = Get-PvdFromFile -Path $iso -Offset 32768
        if (-not $imagePvd -or $imagePvd.label -ne $pvd.label -or $imagePvd.serial -ne $pvd.serial) {
            Stop-Rip 'serial' "$stem.raw.iso does not hold this disc's PVD (label $($pvd.label), serial $($pvd.serial))"
        }
    }
    $resume = $true
} elseif (Test-Path -LiteralPath $map) {
    Stop-Rip 'resume' "$stem.map exists without $stem.raw.iso"
}

$driveInfo = Get-CimInstance Win32_CDROMDrive | Where-Object { $_.Drive -eq "${letter}:" } | Select-Object -First 1
$script:rip = [ordered]@{
    schema = 1
    status = 'in_progress'
    stem = $stem
    label = $pvd.label
    serial = $pvd.serial
    image_cache_dirname = $pvd.image_cache_dirname
    pvd_bytes = $pvd.volume_bytes
    iso_bytes = $null
    resumed = $resume
    drive = [ordered]@{
        letter = "${letter}:"; cygwin_device = $device
        model = $(if ($driveInfo) { $driveInfo.Caption } else { $null })
        firmware = $(if ($driveInfo) { $driveInfo.MfrAssignedRevisionLevel } else { $null })
        pnp_device_id = $(if ($driveInfo) { $driveInfo.PNPDeviceID } else { $null })
    }
    keys = [ordered]@{ auth_runs = @(); original_cache_dir = $null; archived = $null }
    ddrescue = [ordered]@{ passes = @(); mapfile_totals = $null; ddrescuelog_t = $null }
    gates = $null
    tools = [ordered]@{}
    timings = [ordered]@{ started = $started.ToString('o'); ended = $null; seconds = $null }
    failed_gate = $null
    failed_message = $null
}
Save-Rip

# --- 4. authenticate, then image ----------------------------------------------------------------
Push-Location -LiteralPath $dir
try {
    $auth = Invoke-Keys 1
    $prefix = "$($pvd.label)-$($pvd.serial)-"
    if (-not $auth.Keys.cache_dir -or -not $auth.Keys.cache_dir.StartsWith($prefix)) {
        Stop-Rip 'cache-name' "libdvdcss cache dir '$($auth.Keys.cache_dir)' does not start with '$prefix'; the container would not find the keys"
    }
    if ($AllowBadSectors) {
        # One quick pass: no scraping, no sweeping, and no -r3 retry (days on an unreadable band).
        Invoke-Ddrescue @('-n', '-N')
    } else {
        Invoke-Ddrescue @('-n')
    }
    $logT = Get-DdrescuelogT
    if (-not $AllowBadSectors -and ($logT.non_tried + $logT.non_trimmed + $logT.non_scraped + $logT.bad_sector) -gt 0) {
        Write-Host 'unrescued blocks remain: re-authenticating, then ddrescue -r3 on the same mapfile'
        $auth = Invoke-Keys 2
        Invoke-Ddrescue @('-r3')
        $logT = Get-DdrescuelogT
    }
    $script:rip.ddrescue.ddrescuelog_t = $logT
} finally {
    Pop-Location
}

# --- 5. gates (exact bytes from the mapfile) ----------------------------------------------------
$gatesJson = Invoke-DvdupPy $tools.uv 'riplib.py' @('gates', '--iso', $iso, '--map', $map,
    '--pvd-bytes', "$($pvd.volume_bytes)", '--keys-json', $auth.File)
$gatesCode = $LASTEXITCODE
$gates = $gatesJson | ConvertFrom-Json
$script:rip.gates = $gates
$script:rip.iso_bytes = $gates.file_bytes
$script:rip.ddrescue.mapfile_totals = $gates.totals
$incomplete = $null
if ($gatesCode -ne 0) {
    $names = @($gates.failures | ForEach-Object { ($_ -split ':')[0] })
    # The unrescued-bytes gate is one line per ddrescue state (riplib.py UNRESCUED).
    $otherGates = @($names | Where-Object { $_ -notin @('non_tried', 'non_trimmed', 'non_scraped', 'bad_sector') })
    if ($AllowBadSectors -and $names.Count -gt 0 -and $otherGates.Count -eq 0) {
        $unrescuedJson = Invoke-DvdupPy $tools.uv 'riplib.py' @('unrescued', '--map', $map)
        if ($LASTEXITCODE -ne 0 -or -not $unrescuedJson) { Stop-Rip 'unrescued' "riplib.py unrescued failed on $stem.map" }
        $incomplete = $unrescuedJson | ConvertFrom-Json
    } else {
        if ($gates.unrescued_vobs -and $gates.unrescued_vobs.Count -gt 0) {
            Write-Host "unrescued blocks fall inside: $($gates.unrescued_vobs -join ', ')"
            Write-Host 'Fallback for a disc this route cannot finish (structural protection or damage):'
            Write-Host "  `"C:\Program Files (x86)\MakeMKV\makemkvcon64.exe`" backup --decrypt --cache=128 --noscan -r --progress=-same disc:0 `"$dir\$stem.makemkv\`""
            Write-Host '  then build the ISO in the container with genisoimage -dvd-video (decrypted, IFO-guided, not sector-faithful).'
        }
        Stop-Rip ($names -join ',') ($gates.failures -join '; ')
    }
}

# --- 6. archive the key cache under its image name ----------------------------------------------
$copyJson = Invoke-DvdupPy $tools.uv 'riplib.py' @('copy-keys', '--cache-root', $auth.Keys.cache_root,
    '--cache-dir', $auth.Keys.cache_dir, '--dest', $keysDest, '--image-dirname', $pvd.image_cache_dirname,
    '--keys-json', $auth.File)
$copyCode = $LASTEXITCODE
$copy = $(if ($copyJson) { $copyJson | ConvertFrom-Json } else { $null })
$script:rip.keys.original_cache_dir = $auth.Keys.cache_dir
$script:rip.keys.archived = $copy
if ($copyCode -ne 0) {
    if ($copy -and $copy.conflicts -and @($copy.conflicts).Count -gt 0) {
        Stop-Rip 'keys' "archived key files differ from this disc's keys, left untouched: $($copy.conflicts -join ', ')"
    }
    Stop-Rip 'keys' "copy-keys failed (exit $copyCode); see the riplib.py error above"
}
if ($copy.skipped) {
    Write-Host 'keys: disc is not CSS-scrambled; no title keys to archive'
} else {
    Write-Host ("keys: {0} copied, {1} identical, {2} extra -> {3}" -f $copy.copy.Count, $copy.identical.Count, $copy.extra.Count, $keysDest)
}

# --- tools and timings, then done ---------------------------------------------------------------
$script:rip.tools = [ordered]@{
    ddrescue = ((Invoke-Native $tools.ddrescue @('--version')).Output | Select-Object -First 1)
    ddrescuelog = ((Invoke-Native $tools.ddrescuelog @('--version')).Output | Select-Object -First 1)
    libdvdcss = $auth.Keys.libdvdcss_version
    libdvdread = $auth.Keys.libdvdread_version
    uv = ((Invoke-Native $tools.uv @('--version')).Output | Select-Object -First 1)
    powershell = $PSVersionTable.PSVersion.ToString()
}
$ended = Get-Date
$script:rip.timings.ended = $ended.ToString('o')
$script:rip.timings.seconds = [math]::Round(($ended - $started).TotalSeconds, 1)
if ($incomplete) {
    $script:rip.status = 'incomplete'
    $script:rip['unrescued_bytes'] = $incomplete.unrescued_bytes
    $script:rip['unrescued_ranges'] = @($incomplete.unrescued_ranges)
    $script:rip['unrescued_vobs'] = @($gates.unrescued_vobs)
    Save-Rip
    Remove-Item -LiteralPath $tmp -Recurse -Force
    $ranges = @($incomplete.unrescued_ranges | ForEach-Object { "$($_[0])-$($_[1])" })
    $shown = ($ranges | Select-Object -First 20) -join ', '
    if ($ranges.Count -gt 20) { $shown += " ... ($($ranges.Count) ranges in all; see .rip.json)" }
    $vobs = $(if (@($gates.unrescued_vobs).Count -gt 0) { @($gates.unrescued_vobs) -join ', ' } else { 'none' })
    $rerun = ".\rip_disc.ps1 -Drive ${letter}: -Root `"$Root`" -Category `"$Category`""
    if ($Name) { $rerun += " -Name `"$Name`"" }
    $mb = [math]::Round($incomplete.unrescued_bytes / 1MB, 1)
    Write-Host "rip_disc: INCOMPLETE (-AllowBadSectors): $($incomplete.unrescued_bytes) bytes ($mb MiB) were never read" -ForegroundColor Yellow
    Write-Host "  unread sectors (2048-byte, inclusive): $shown" -ForegroundColor Yellow
    Write-Host "  VOBs touching them: $vobs" -ForegroundColor Yellow
    Write-Host '  every other gate passed and the keys are archived; the pipeline needs dvdup ingest --allow-unrescued,' -ForegroundColor Yellow
    Write-Host '  which refuses the titles in the unread sectors.' -ForegroundColor Yellow
    Write-Host "  full-effort retry later, e.g. on another drive (same mapfile, -n then -r3; can take days): $rerun" -ForegroundColor Yellow
    Write-Host "rip_disc: incomplete -> $($script:ripJsonPath)" -ForegroundColor Yellow
    exit 0
}
$script:rip.status = 'complete'
Save-Rip
Remove-Item -LiteralPath $tmp -Recurse -Force
Write-Host "rip_disc: complete, every gate passed -> $($script:ripJsonPath)"
exit 0
