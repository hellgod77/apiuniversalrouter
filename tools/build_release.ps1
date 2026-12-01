param(
    [string]$Version = "15.6.3-r5.20.8",
    [string]$OutputZip = (Join-Path $PSScriptRoot "..\4My-Model-Router-15.6.3-r5.20.8-full.zip")
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$manifestPath = Join-Path $root "RELEASE-MANIFEST.json"
$excludedDirectoryNames = @(".git", ".venv", "__pycache__", ".pytest_cache", "node_modules", "runtime", "data")
$files = Get-ChildItem -LiteralPath $root -File -Recurse -Force | Where-Object {
    $relative = [IO.Path]::GetRelativePath($root, $_.FullName)
    $parts = $relative -split "[\\/]"
    $relative -ne "RELEASE-MANIFEST.json" -and
    $excludedDirectoryNames -notcontains $parts[0] -and
        -not ($parts | Where-Object { $excludedDirectoryNames -contains $_ }) -and
        $_.Name -notmatch '(?i)(\.sqlite3?(?:-(?:shm|wal))?|\.log|\.jsonl|\.key|\.orig|\.zip|\.pyc|\.unredacted)' -and
        $_.Name -notmatch '(?i)^(?:tank\.v15\.(?:control\.sqlite3|encryption\.key)|image\.v15\.dashboard\.sqlite3)'
} | Sort-Object FullName

$records = foreach ($file in $files) {
    $relative = [IO.Path]::GetRelativePath($root, $file.FullName).Replace("\", "/")
    [ordered]@{
        path = $relative
        sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        bytes = $file.Length
    }
}
$manifest = [ordered]@{
    version = $Version
    created_date = (Get-Date -Format "yyyy-MM-dd")
    runtime_data_included = $false
    files = @($records)
}
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manifestPath -Encoding utf8

$absoluteZip = [IO.Path]::GetFullPath($OutputZip)
$zipDirectory = Split-Path -Parent $absoluteZip
New-Item -ItemType Directory -Path $zipDirectory -Force | Out-Null
if (Test-Path -LiteralPath $absoluteZip) { Remove-Item -LiteralPath $absoluteZip -Force }
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [IO.Compression.ZipFile]::Open($absoluteZip, [IO.Compression.ZipArchiveMode]::Create)
try {
    foreach ($file in $files) {
        $relative = [IO.Path]::GetRelativePath($root, $file.FullName).Replace("\", "/")
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $file.FullName, $relative, [IO.Compression.CompressionLevel]::Optimal) | Out-Null
    }
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $manifestPath, "RELEASE-MANIFEST.json", [IO.Compression.CompressionLevel]::Optimal) | Out-Null
} finally {
    $archive.Dispose()
}
Write-Output "Created $absoluteZip"
Write-Output "Included $($files.Count) files; runtime databases, logs, keys, and media were excluded."
