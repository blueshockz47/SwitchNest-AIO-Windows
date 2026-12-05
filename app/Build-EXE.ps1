# Build SwitchNest Windows v1.1.4.9 (Windows, Python 3.13 x64).
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
# Pin the tested Python version; do not silently fall back to Python 3.15.
py -3.13 -c 'import struct,sys; assert struct.calcsize(chr(80)) == 8; print(sys.version)'
if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.13 x64 first' }
py -3.13 -m pip install -r .\requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
py -3.13 -c 'from winrt.windows.networking.connectivity import NetworkInformation; from winrt.windows.networking.networkoperators import NetworkOperatorTetheringManager'
if ($LASTEXITCODE -ne 0) { throw 'WinRT bindings import failed' }
py -3.13 -m pip install 'pyinstaller>=6,<7'
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller installation failed' }
# Main GUI deliberately does NOT request UAC elevation; Explorer drag/drop requires same integrity level.
py -3.13 -m PyInstaller --noconfirm --clean --onedir --windowed --name SwitchNest-Windows --icon switchnest.ico --add-data "switchnest-logo.png;." --collect-all pydivert --collect-all tkinterdnd2 --hidden-import dns_server --hidden-import http_server --hidden-import dns_bridge --hidden-import offline_guard --hidden-import dnslib --hidden-import updater --hidden-import ftp_icons --hidden-import homebrew_manager --hidden-import hotspot_control --collect-submodules winrt switchnest.py
if ($LASTEXITCODE -ne 0) { throw 'Main EXE build failed' }
# Helper requests elevation and launches service children from the main EXE in elevated context.
py -3.13 -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin --name SwitchNest-Service-Helper --hidden-import hotspot_control --collect-submodules winrt service_helper.py
if ($LASTEXITCODE -ne 0) { throw 'Helper EXE build failed' }
Copy-Item .\dist\SwitchNest-Service-Helper.exe .\dist\SwitchNest-Windows\SwitchNest-Service-Helper.exe -Force
Write-Host 'Built: dist\SwitchNest-Windows\SwitchNest-Windows.exe'
Write-Host 'Launch the main GUI normally (NOT Run as Administrator).'
Write-Host 'Starting services prompts for UAC once, for the separate helper.'
