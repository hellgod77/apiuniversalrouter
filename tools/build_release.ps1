param([Parameter(Mandatory=$true)][string]$OutputZip)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$manifest = Get-Content -Raw -LiteralPath (Join-Path $root 'RELEASE-MANIFEST.json') | ConvertFrom-Json
$members = @('RELEASE-MANIFEST.json','RELEASE-SIGNATURE.txt')
foreach ($entry in $manifest.sha256.PSObject.Properties) {
    $file = Join-Path $root $entry.Name
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $entry.Value) { throw "Changed source needs a new signed release. $file" }
    $members += $entry.Name
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::Open($OutputZip,'Create')
try {
  foreach ($name in $members) {
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip,(Join-Path $root $name),$name) | Out-Null
  }
} finally { $zip.Dispose() }
