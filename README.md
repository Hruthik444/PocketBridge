# PocketBridge

Pair a phone with your Windows laptop and use its touchpad, keyboard, and media controls over your local network.

## Launch on Windows

1. Double-click [PocketBridge.exe](dist/PocketBridge.exe). The bundled launcher runs without Python or an internet connection.
2. Connect both devices to the same Wi-Fi network. The server starts when PocketBridge opens. If Windows Firewall asks, allow PocketBridge on your private network.
3. Scan the new HTTPS QR code with your phone’s camera. PocketBridge uses a self-signed certificate for the local IP address. If your browser shows a certificate warning, open **Certificate** on the laptop and compare the SHA-256 fingerprint in the browser’s certificate details. Proceed only if they match and your browser allows a site exception. Then enter the six-digit pairing code.
4. Phone controls are ready as soon as you pair. Drag one finger to move the pointer, tap to left-click, tap with two fingers to right-click, or drag two fingers to scroll. Focus a field on the laptop, then type or paste in the phone's Keyboard card and select **Send text**. Navigation and media keys act immediately when tapped. Use **Revoke phone control** to pause controls for all paired devices and **Resume phone control** to turn them back on. **Disconnect** forgets a paired phone. **Stop server** ends active connections and remembers your paired phones.

**Paste from phone** reads text from your phone’s clipboard into the Keyboard field. Some browsers require a paste prompt. You can also paste directly into the field. Text is sent as Unicode keystrokes to the focused Windows app. The phone clipboard and laptop clipboard remain independent. Send up to 1,000 characters at a time.

Use **Pointer speed** on the phone dashboard to adjust sensitivity. PocketBridge remembers it in that browser. Short, slow movements give you finer control and fast swipes move the pointer farther.

Open **Touch diagnostics** under the touchpad, select **Start touch test**, and drag one finger for eight seconds. The report counts which touch events the phone used and times browser event delivery, app processing, the round trip to the laptop, and the Windows mouse API call. The round trip includes the reply to the phone. It cannot isolate one-way Wi-Fi delay or the time until the cursor appears on the laptop display. Use **Copy results** to share the report.

If the phone cannot reach the URL, check that the Wi-Fi network allows devices to communicate and that Windows Firewall permits PocketBridge on the active private network. If the port is occupied, choose another under **Settings** while the server is stopped.

PocketBridge serves all dashboard files over HTTPS and uses encrypted WebSockets for device status and control. The local certificate is reused for the same IP address and renewed when it expires. Some mobile browsers or managed devices may block self-signed certificates. Phone control starts enabled for paired devices each time you start the server. The pairing code refreshes every 10 minutes. Pairing lasts up to one year in the same phone browser at the same laptop IP address. SQLite stores the server port and remembered devices in `%LOCALAPPDATA%\PocketBridge\settings.sqlite3`.

## Develop and test

Use 64-bit Python 3.11 or newer on Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Build the standalone launcher on Windows.

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe build_windows.py
```
