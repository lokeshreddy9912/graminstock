<#
.SYNOPSIS
    Builds a clean, distributable ZIP of this project -- source and
    project files only, no dev-environment cruft.

.DESCRIPTION
    A plain "zip this folder" (Explorer's Send to > Compressed folder,
    or zipping the parent directory that also holds .venv/.idea/.claude)
    has no concept of .gitignore -- that file only means something to
    git itself, so a generic zip tool includes .env, .venv/, .idea/,
    .git/, .claude/, __pycache__/, and everything else .gitignore says
    doesn't belong, right along with the real project. This script asks
    git for the same file list .gitignore already defines, and zips
    exactly that.

    Deliberately reads `git ls-files --cached --others --exclude-standard`
    rather than `git archive HEAD`: archive only packages committed
    content, so if there's uncommitted work in the working tree (there
    usually is, mid-development) it would silently produce a stale ZIP.
    `git ls-files` here lists tracked files (their current on-disk
    content, edits included) plus new files that aren't gitignored --
    everything that would be included if you committed everything right
    now -- while only ever *reading* the repository. It never runs `git
    add` or `git commit`, so it's safe to run at any point.

.PARAMETER OutputPath
    Where to write the ZIP. Defaults to graminstock-release.zip one
    directory above this repo (so it doesn't itself become an untracked
    file inside the repo it's packaging).

.EXAMPLE
    powershell -File scripts\package_release.ps1
    powershell -File scripts\package_release.ps1 -OutputPath C:\Temp\graminstock.zip
#>

param(
    [string]$OutputPath = "$PSScriptRoot\..\..\graminstock-release.zip"
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $repoRoot

$files = git ls-files --cached --others --exclude-standard
if (-not $files) {
    Write-Error "No files found -- is $repoRoot a git repository?"
    exit 1
}

$OutputPath = [System.IO.Path]::GetFullPath($OutputPath)
if (Test-Path $OutputPath) {
    Remove-Item $OutputPath -Force
}

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

$zip = [System.IO.Compression.ZipFile]::Open($OutputPath, [System.IO.Compression.ZipArchiveMode]::Create)
$written = 0
try {
    foreach ($relPath in $files) {
        $fullPath = Join-Path $repoRoot $relPath
        if (Test-Path -LiteralPath $fullPath -PathType Leaf) {
            # Zip entries always use forward slashes regardless of host OS.
            $entryName = $relPath.Replace('\', '/')
            [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $fullPath, $entryName) | Out-Null
            $written++
        }
    }
} finally {
    $zip.Dispose()
}

Write-Host "Created $OutputPath ($written files)"

$devFiles = $files | Where-Object { $_ -match '^\.env$|^\.venv/|^\.idea/|^\.claude/|^\.git/' }
if ($devFiles) {
    Write-Warning "Dev files ended up in the file list -- .gitignore may need a rule added for:"
    $devFiles | ForEach-Object { Write-Warning "  $_" }
} else {
    Write-Host "No .env, .venv/, .idea/, .claude/, or .git/ entries -- clean."
}
