# Install the portable Blender 5.3.0 for Windows into
# %LOCALAPPDATA%\blender-tools\blender\ when it is absent, and print the path
# of its binary. Needs no administrator rights.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$Dir = Join-Path $env:LOCALAPPDATA "blender-tools\blender"
$Bin = Join-Path $Dir "blender-5.3.0-windows-x64\blender.exe"
$Url = "https://download.blender.org/release/Blender5.3/blender-5.3.0-windows-x64.zip"
$Sha = "3ac567a63d59d9934f7b9213bfb27ba05760e1fb366f8f55c381573ec3eabfa8"

if (Test-Path $Bin) {
    Write-Output $Bin
    exit 0
}

New-Item -ItemType Directory -Force $Dir | Out-Null
$Zip = Join-Path $Dir "blender.zip"
Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Zip
if ((Get-FileHash -Algorithm SHA256 $Zip).Hash -ne $Sha.ToUpper()) {
    Remove-Item $Zip
    throw "blender.zip does not match its SHA-256"
}
# tar.exe unpacks a 400 MB zip in seconds; Expand-Archive takes minutes.
tar -xf $Zip -C $Dir
if ($LASTEXITCODE) { throw "tar could not unpack blender.zip" }
Remove-Item $Zip
Write-Output $Bin
