SWITCHNEST AIO — START HERE
============================

Portable Windows app for Nintendo Switch 2

1. EXTRACT AND LAUNCH
   Extract the downloaded ZIP first. Open the SwitchNest folder and
   double-click SwitchNest-AIO.exe.
   Keep _internal and SwitchNest-Service-Helper.exe in the same folder.
   Run the main application normally (not as administrator).
   Approve a UAC prompt only if you trust the build and are starting
   a feature that requires the separate service helper.

2. SET UP YOUR HOTSPOT FIRST (IMPORTANT)
   Before starting the hotspot, open SwitchNest AIO > Settings.
   Set your preferred Wi-Fi name (SSID) and Wi-Fi password.
   Apply/save those settings while the hotspot and services are stopped.
   The Wi-Fi settings may be locked while the hotspot is running.

3. PREPARE WINDOWS MOBILE HOTSPOT
   Open Windows Settings > Network & internet > Mobile hotspot.
   Set Power saving to Off so Windows does not stop the hotspot
   automatically when no device is connected.
   Windows Mobile Hotspot requires a compatible Wi-Fi adapter and a
   working source network connection. Keep Windows Firewall enabled.

4. START AND CONNECT
   Return to SwitchNest AIO and start the hotspot using its controls.
   On your Switch 2, select the SSID you configured and enter its password.
   Check the Overview/diagnostics for service and connection status.

5. USE FTP AND HOMEBREW
   Start an FTP server on the Switch 2 first.
   Open FTP Manager or Homebrew Manager and click Find Switch IP.
   Confirm the IP and port, then click Connect.
   Back up important files before transferring or installing homebrew.

IMPORTANT NETWORK SAFETY
   Windows Mobile Hotspot/Internet Connection Sharing may route internet
   traffic. Local DNS/HTTP responses do not prove that the console is
   isolated from the internet. Independently verify offline isolation
   with a separate test device before connecting your console.
   If external access is possible, stop the hotspot and services.

TROUBLESHOOTING
   - Cannot find Switch IP? Confirm Switch 2 is connected to the hotspot
     and its FTP server is running.
   - Hotspot settings locked? Stop the hotspot and services first.
   - Hotspot shuts off? Disable Windows Mobile Hotspot Power saving.
   - FTP error? Verify FTP server, IP, port, and destination permissions.
   - Do not disable Windows Firewall or open router ports to fix issues.

PROJECT AND FEEDBACK
   https://github.com/blueshockz47/SwitchNest-AIO

SwitchNest AIO is an independent community project and is not
affiliated with or endorsed by Nintendo.
