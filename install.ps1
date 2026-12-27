param(
  [Parameter(Mandatory=$true)][string]$ReleaseZip,
  [Parameter(Mandatory=$true)][string]$Target,
  [int]$SshPort = 22,
  [int]$AppPort = 8766,
  [string]$InstallDir = "/opt/4my-model-router-15.6.3-r5.20.25"
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $ReleaseZip -PathType Leaf)) { throw "ZIP not found: $ReleaseZip" }
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("tank-router-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
  Expand-Archive -LiteralPath $ReleaseZip -DestinationPath $tmp
  $script = Join-Path $tmp 'install.sh'
  if (-not (Test-Path -LiteralPath $script)) { throw 'The ZIP does not contain install.sh.' }
  if ($InstallDir -notmatch '^/opt/[A-Za-z0-9._-]+$' -or $Target -notmatch '^[A-Za-z0-9_][A-Za-z0-9_.@:-]+$') { throw "Use a standard Linux target and installation directory." }
  $remoteDir = '/tmp/tank-' + [guid]::NewGuid().ToString('N')
  & ssh -p $SshPort $Target "mkdir -m 700 '$remoteDir'"
  if ($LASTEXITCODE -ne 0) { throw 'Could not create the remote staging directory.' }
  & scp -P $SshPort $ReleaseZip "${Target}:$remoteDir/release.zip"
  if ($LASTEXITCODE -ne 0) { throw 'Could not copy the release ZIP.' }
  & scp -P $SshPort $script "${Target}:$remoteDir/install.sh"
  if ($LASTEXITCODE -ne 0) { throw 'Could not copy the installer.' }
  & ssh -p $SshPort $Target "sudo bash '$remoteDir/install.sh' --archive '$remoteDir/release.zip' --port $AppPort --install-dir '$InstallDir'"
  if ($LASTEXITCODE -ne 0) { throw 'Remote installation failed; inspect the installer output above.' }
} finally {
  $resolved = [IO.Path]::GetFullPath($tmp)
  $parent = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\','/')
  if ((Split-Path -Parent $resolved) -eq $parent -and (Split-Path -Leaf $resolved) -match '^tank-router-[a-f0-9]{32}$') {
    Remove-Item -LiteralPath $resolved -Recurse -Force
  }
}
