# SwitchNest AIO — v1.0.0-Beta source

This source package contains the Windows application, its build script,
supporting modules, bundled UI assets, and regression tests.

## Build on Windows

Requirements: Windows 10/11 x64, Python 3.13 x64, network access to
install dependencies, and a supported Windows networking environment.

Run in PowerShell from the extracted source directory:

```powershell
powershell -ExecutionPolicy Bypass -File .\Build-EXE.ps1
```

The build script uses PyInstaller to create the application and a
separately elevated service helper. The development script still names
the raw output `SwitchNest-Windows.exe`; the release packaging step
renames the main executable to `SwitchNest-AIO.exe`. The service helper
remains `SwitchNest-Service-Helper.exe`.

The source ZIP is intended for review and local builds. The prebuilt
Windows ZIP is the recommended option for beta testers.

## First-run setup

Read `README-FIRST.txt` before using the hotspot. In SwitchNest AIO
Settings, set the SSID and Wi-Fi password before starting services.
Keep Windows Firewall enabled and independently verify offline
isolation before connecting a console.

## Source and licensing

Third-party packages and their licenses remain with their respective
authors. Original SwitchNest AIO code is available under the MIT License (see
LICENSE). Third-party packages, assets, and dependencies retain their
own licensing requirements; verify notices before redistribution.

Project: https://github.com/blueshockz47/SwitchNest-AIO
