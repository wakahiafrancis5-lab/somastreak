@echo off
setlocal
title Slides to PDF
set "SELF=%~f0"
set "TARGET=%~1"
if not defined TARGET set "TARGET=%~dp0."
powershell -NoProfile -ExecutionPolicy Bypass -Command "$parts = (Get-Content -LiteralPath $env:SELF -Raw) -split ('#P'+'S#'),2; Invoke-Expression $parts[1]"
echo.
pause
exit /b
#PS#
# Uses the PowerPoint and Word on this computer. The original files are never changed.
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath($env:TARGET).TrimEnd('\', '/')
$outRoot = Join-Path $root 'PDF'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('slides-' + [Guid]::NewGuid().ToString('N'))
$slides = '.ppt', '.pptx', '.pps', '.ppsx'
$docs = '.doc', '.docx'
$files = @(Get-ChildItem -LiteralPath $root -Recurse -File | Where-Object {
    (($slides + $docs) -contains $_.Extension.ToLower()) -and -not $_.Name.StartsWith('~$') -and
    -not $_.FullName.StartsWith($outRoot + [IO.Path]::DirectorySeparatorChar)
} | Sort-Object FullName)

Write-Host ''
if ($files.Count -eq 0) {
    Write-Host ' No PowerPoint or Word files here.'
    Write-Host ' Put this file in the folder with your slides, then double-click it again.'
    return
}
Write-Host " Found $($files.Count) files in $root"
Write-Host ' Leave PowerPoint alone until this finishes.'
Write-Host ''

$ppt = $null; $word = $null; $quitPpt = $false
$made = 0; $skipped = 0; $n = 0
$failed = @(); $used = @{}
[void](New-Item -ItemType Directory -Force -Path $tmp)
try {
    foreach ($f in $files) {
        $n++
        $sub = $f.DirectoryName.Substring($root.Length).TrimStart('\', '/')
        $dir = $outRoot
        if ($sub) { $dir = Join-Path $outRoot $sub }
        $name = $f.BaseName
        # Notes.ppt and Notes.pptx in one folder must not overwrite each other.
        if ($used.ContainsKey("$dir|$name")) { $name = $name + ' ' + $f.Extension.TrimStart('.') }
        $used["$dir|$name"] = 1
        $pdf = Join-Path $dir ($name + '.pdf')
        $label = " [$n/$($files.Count)] $($f.Name)"
        if ((Test-Path -LiteralPath $pdf) -and ((Get-Item -LiteralPath $pdf).LastWriteTime -ge $f.LastWriteTime)) {
            Write-Host "$label  already done"
            $skipped++
            continue
        }
        Write-Host $label
        $doc = $null
        try {
            [void](New-Item -ItemType Directory -Force -Path $dir)
            # Work on a copy with a simple name: no trouble with odd names, long paths or "blocked" downloads.
            $in = Join-Path $tmp ("in$n" + $f.Extension.ToLower())
            $out = Join-Path $tmp "out$n.pdf"
            Copy-Item -LiteralPath $f.FullName -Destination $in
            Set-ItemProperty -LiteralPath $in -Name IsReadOnly -Value $false
            Unblock-File -LiteralPath $in -ErrorAction SilentlyContinue
            if ($slides -contains $f.Extension.ToLower()) {
                if (-not $ppt) {
                    $ppt = New-Object -ComObject PowerPoint.Application
                    $quitPpt = ($ppt.Presentations.Count -eq 0)
                    $ppt.DisplayAlerts = 1
                }
                $doc = $ppt.Presentations.Open($in, -1, 0, 0)
                $doc.SaveAs($out, 32)
                $doc.Saved = -1
            } else {
                if (-not $word) {
                    $word = New-Object -ComObject Word.Application
                    $word.Visible = $false
                    $word.DisplayAlerts = 0
                }
                $doc = $word.Documents.Open($in, $false, $true, $false)
                $doc.ExportAsFixedFormat($out, 17)
                $doc.Saved = $true
            }
            $doc.Close()
            $doc = $null
            if (-not (Test-Path -LiteralPath $out)) { throw 'No PDF came out.' }
            Move-Item -LiteralPath $out -Destination $pdf -Force
            (Get-Item -LiteralPath $pdf).LastWriteTime = Get-Date
            $made++
        } catch {
            $why = $_.Exception.Message
            Write-Host "      FAILED: $why" -ForegroundColor Red
            $failed += $f.FullName
            if ($doc) { try { $doc.Close() } catch { } }
            if ($why -match '80040154') {
                Write-Host ' Microsoft Office is not installed on this computer.' -ForegroundColor Red
                break
            }
            # If Office itself crashed, start it again for the next file.
            if ($ppt) { try { [void]$ppt.Presentations.Count } catch { $ppt = $null } }
            if ($word) { try { [void]$word.Documents.Count } catch { $word = $null } }
        }
    }
} finally {
    if ($ppt -and $quitPpt) { try { $ppt.Quit() } catch { } }
    if ($word) { try { $word.Quit() } catch { } }
    $ppt = $null; $word = $null
    [GC]::Collect()
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
Write-Host ''
Write-Host " $made converted, $skipped already done, $($failed.Count) failed."
if ($failed.Count) {
    Write-Host ' These did not convert:'
    $failed | ForEach-Object { Write-Host "   $_" }
    Write-Host ' Run this again to retry only those.'
}
if (Test-Path -LiteralPath $outRoot) {
    Write-Host " Your PDFs are in: $outRoot"
    if ($env:OS -eq 'Windows_NT') { Invoke-Item -LiteralPath $outRoot }
}
