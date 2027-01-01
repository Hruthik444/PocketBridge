import asyncio
import io
import json
import re
import os
import subprocess
import shutil
import tempfile
import ctypes
import socket
from urllib.parse import urlsplit
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.requests import ClientDisconnect
from starlette.websockets import WebSocketDisconnect

from .sessions import REVOKED, Sessions
from .touchpad import command_message
from .keyboard import parse_message as parse_keyboard

COOKIE = "pocketbridge_session"
ASSETS = Path(__file__).with_name("mobile")
CSP = "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"


async def read_code(request: Request) -> str:
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise HTTPException(415, "Send a JSON pairing code.")
    body = bytearray()
    try:
        async with asyncio.timeout(4):
            async for chunk in request.stream():
                if len(body) + len(chunk) > 256:
                    raise HTTPException(413, "Pairing request is too large.")
                body.extend(chunk)
    except (TimeoutError, ClientDisconnect):
        raise HTTPException(408, "Pairing request timed out.") from None
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise HTTPException(400, "Enter the six-digit code shown on your laptop.") from None
    code = data.get("code") if isinstance(data, dict) else None
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
        raise HTTPException(400, "Enter the six-digit code shown on your laptop.")
    return code


def launch_target(kind, value):
    if not isinstance(value, str) or len(value) > 2048:
        return "invalid"
    if kind == "launch_url":
        try:
            url = urlsplit(value)
            if (url.scheme not in ("http", "https") or not url.hostname
                    or url.username or url.password or any(c.isspace() or ord(c) < 32 for c in value)
                    or "\\" in value):
                return "invalid"
            _ = url.port
        except ValueError:
            return "invalid"
        app = "chrome"
    else:
        app = value
    roots = [Path(os.environ[k]) for k in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)") if os.environ.get(k)]
    candidates = {
        "chrome": [p / "Google/Chrome/Application/chrome.exe" for p in roots],
        "vscode": [p / "Programs/Microsoft VS Code/Code.exe" for p in roots] + [p / "Microsoft VS Code/Code.exe" for p in roots],
        "spotify": [p / "Spotify/Spotify.exe" for p in roots] + [p / "Microsoft/WindowsApps/Spotify.exe" for p in roots],
        "calculator": [Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/calc.exe"],
        "explorer": [Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe"],
        "terminal": [p / "Microsoft/WindowsApps/wt.exe" for p in roots],
    }
    if app not in candidates:
        return "invalid"
    executable = next((str(p) for p in candidates[app] if p.is_file()), None)
    if not executable:
        return "not_installed"
    try:
        subprocess.Popen([executable] + ([value] if kind == "launch_url" else []), shell=False)
    except OSError:
        return "failed"
    return "sent"


def power_action(value):
    if value not in ("lock", "sleep", "restart", "shutdown"):
        return "invalid"
    try:
        if value == "lock":
            return "sent" if ctypes.windll.user32.LockWorkStation() else "failed"
        if value == "sleep":
            return "sent" if ctypes.windll.powrprof.SetSuspendState(False, False, False) else "failed"
        executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/shutdown.exe"
        result = subprocess.run([str(executable), "/r" if value == "restart" else "/s", "/t", "0"], capture_output=True, timeout=5)
        return "sent" if result.returncode == 0 else "failed"
    except (OSError, AttributeError, subprocess.TimeoutExpired):
        return "failed"


def clipboard_action(kind, value):
    # Qt clipboard belongs to the desktop GUI thread; use Windows clipboard APIs here.
    from ctypes import wintypes
    user = ctypes.windll.user32
    kernel = ctypes.windll.kernel32
    user.GetClipboardData.restype = wintypes.HANDLE
    user.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user.SetClipboardData.restype = wintypes.HANDLE
    kernel.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel.GlobalAlloc.restype = wintypes.HANDLE
    kernel.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = [wintypes.HANDLE]
    kernel.GlobalFree.argtypes = [wintypes.HANDLE]
    kernel.GlobalFree.restype = wintypes.HANDLE
    kernel.GlobalSize.argtypes = [wintypes.HANDLE]
    kernel.GlobalSize.restype = ctypes.c_size_t
    if kind == "clipboard_write" and (not isinstance(value, str) or len(value) > 16000 or "\x00" in value):
        return "invalid", None
    # A real owner window is required when replacing clipboard data.
    user.GetDesktopWindow.restype = wintypes.HWND
    user.OpenClipboard.argtypes = [wintypes.HWND]
    if not user.OpenClipboard(user.GetDesktopWindow()):
        return "failed", None
    try:
        if kind == "clipboard_read":
            handle = user.GetClipboardData(13)
            if not handle:
                return "sent", ""
            size = kernel.GlobalSize(handle)
            if size > 64004:
                return "invalid", None
            pointer = kernel.GlobalLock(handle)
            if not pointer:
                return "failed", None
            try:
                content = ctypes.string_at(pointer, size).decode("utf-16-le", errors="replace").split("\x00", 1)[0]
                return ("sent", content) if len(content) <= 16000 else ("invalid", None)
            finally:
                kernel.GlobalUnlock(handle)
        data = (value + "\x00").encode("utf-16-le")
        handle = kernel.GlobalAlloc(2, len(data))
        if not handle:
            return "failed", None
        try:
            pointer = kernel.GlobalLock(handle)
            if not pointer:
                return "failed", None
            try:
                ctypes.memmove(pointer, data, len(data))
            finally:
                kernel.GlobalUnlock(handle)
            if not user.EmptyClipboard() or not user.SetClipboardData(13, handle):
                return "failed", None
            handle = None
            return "sent", None
        finally:
            if handle:
                kernel.GlobalFree(handle)
    finally:
        user.CloseClipboard()


def draw_screen_cursor(image, position, source_size):
    from PIL import ImageDraw
    x, y = position
    width, height = source_size
    if not (0 <= x < width and 0 <= y < height):
        return
    x = round(x * image.width / width)
    y = round(y * image.height / height)
    # Draw after resizing so the pointer stays readable on a phone.
    points = [(x + dx, y + dy) for dx, dy in
              ((0, 0), (0, 21), (6, 15), (11, 25), (15, 23), (10, 13), (19, 13))]
    ImageDraw.Draw(image).polygon(points, fill="white", outline="black", width=2)


SCREEN_QUALITIES = {
    "720p": ((1280, 720), 80),
    "1080p": ((1920, 1080), 90),
    "2k": ((2560, 1440), 95),
    "4k": ((3840, 2160), 95),
    "native": (None, 95),
}


def find_ffmpeg():
    executable = shutil.which("ffmpeg")
    if executable:
        return executable
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    link = local / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"
    if link.is_file():
        return str(link)
    for candidate in (local / "Microsoft" / "WinGet" / "Packages").glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe"):
        if candidate.is_file():
            return str(candidate)
    return None


def active_displays():
    """Enumerate active Windows desktop monitors in physical coordinates."""
    from ctypes import wintypes
    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                    ("szDevice", wintypes.WCHAR * 32)]
    user = ctypes.windll.user32
    displays = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE,
                                      wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    @callback_type
    def collect(handle, dc, rect, data):
        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(info)
        if user.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.rcMonitor
            displays.append({"id": info.szDevice, "primary": bool(info.dwFlags & 1),
                             "bounds": (r.left, r.top, r.right, r.bottom)})
        return True
    user.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    user.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), callback_type, wintypes.LPARAM]
    if not user.EnumDisplayMonitors(None, None, collect, 0):
        raise OSError("Unable to enumerate displays")
    return sorted(displays, key=lambda d: (not d["primary"], d["id"]))


def selected_display(monitor=None):
    """Resolve a client display choice against current Windows monitors."""
    displays = active_displays()
    if not displays:
        raise OSError("No active display found")
    if monitor in (None, "", "primary"):
        return next((display for display in displays if display["primary"]), displays[0])
    return next((display for display in displays if display["id"] == monitor), None)


def change_projection(mode):
    if mode not in ("extend", "internal"):
        raise ValueError("Unknown projection mode")
    # Windows applies the standard projection mode without modifying drivers.
    result = ctypes.windll.user32.SetDisplayConfig(0, None, 0, None,
                                                  0x80 | (0x4 if mode == "extend" else 0x1))
    if result:
        raise OSError(result, "Windows projection change failed")


def gpu_screen_command(executable, quality, monitor=None, fps=60):
    if fps not in (24, 30, 60):
        raise ValueError("Unsupported frame rate")
    bitrate = "16M" if fps == 60 else {"720p": "3M", "1080p": "5M", "2k": "8M", "4k": "12M", "native": "10M"}[quality]
    bounds, _ = SCREEN_QUALITIES[quality]
    scale = ("scale=w='min(iw,%d)':h='min(ih,%d)':force_original_aspect_ratio=decrease:force_divisible_by=2" % bounds
             if bounds else "scale=trunc(iw/2)*2:trunc(ih/2)*2")
    capture = ["-i", "desktop"]
    if monitor is not None:
        left, top, right, bottom = monitor["bounds"]
        capture = ["-offset_x", str(left), "-offset_y", str(top),
                   "-video_size", f"{right-left}x{bottom-top}", "-i", "desktop"]
    return [executable, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "1", *capture,
            "-filter_threads", "1", "-vf", scale, "-c:v", "h264_nvenc", "-preset", "p4" if fps == 60 else "p2", "-tune", "ull",
            "-profile:v", "high", "-level:v", "5.1" if quality in ("720p", "1080p", "2k") else "5.2", "-pix_fmt", "yuv420p",
            "-rc", "cbr", "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", "2M",
            "-g", str(fps // 2), "-bf", "0", "-zerolatency", "1", "-an",
            "-movflags", "empty_moov+default_base_moof+frag_keyframe",
            "-frag_duration", "100000", "-flush_packets", "1", "-f", "mp4", "pipe:1"]


def capture_screen(quality="2k", monitor=None):
    from ctypes import wintypes
    from PIL import Image, ImageGrab
    bounds, jpeg_quality = SCREEN_QUALITIES[quality]
    grab_args = {"all_screens": False}
    if monitor is not None:
        grab_args = {"bbox": monitor["bounds"], "all_screens": True}
    with ImageGrab.grab(**grab_args) as image:
        source_size = image.size
        if bounds:
            image.thumbnail(bounds, Image.Resampling.LANCZOS)
        position = wintypes.POINT()
        user = ctypes.windll.user32
        # Physical coordinates match ImageGrab even with Windows display scaling.
        if user.GetPhysicalCursorPos(ctypes.byref(position)):
            x, y = position.x, position.y
            if monitor is not None:
                x -= monitor["bounds"][0]
                y -= monitor["bounds"][1]
            draw_screen_cursor(image, (x, y), source_size)
        with io.BytesIO() as output:
            image.convert("RGB").save(output, format="JPEG", quality=jpeg_quality,
                                      subsampling=0 if jpeg_quality >= 90 else 2)
            return output.getvalue()


def create_app(address: str, port: int, sessions: Sessions, encrypted: bool, mouse, keyboard) -> FastAPI:
    host = f"{address}:{port}"
    origin = f"{'https' if encrypted else 'http'}://{host}"
    websocket_origin = f"{'wss' if encrypted else 'ws'}://{host}"
    laptop = socket.gethostname().strip() or "Your laptop"
    projection_lock = asyncio.Lock()
    projection_owner = None
    projection_deadline = 0.0

    async def restore_projection():
        nonlocal projection_owner
        if projection_owner is not None:
            await asyncio.to_thread(change_projection, "internal")
            projection_owner = None

    async def projection_watch():
        while True:
            await asyncio.sleep(1)
            async with projection_lock:
                if projection_owner is not None:
                    owner = sessions.get(projection_owner)
                    if not sessions.control or not owner or not owner.sockets or time.monotonic() > projection_deadline:
                        try:
                            await restore_projection()
                        except OSError:
                            pass

    @asynccontextmanager
    async def lifespan(_app):
        maintenance = asyncio.create_task(sessions.maintain())
        watcher = asyncio.create_task(projection_watch())
        try:
            yield
        finally:
            maintenance.cancel()
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
            async with projection_lock:
                with suppress(OSError):
                    await restore_projection()
            with suppress(asyncio.CancelledError):
                await maintenance

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def secure_headers(request: Request, call_next):
        if request.headers.getlist("host") == [host]:
            response = await call_next(request)
        else:
            response = JSONResponse({"detail": "Open the address shown in PocketBridge."}, status_code=400)
        response.headers.update({
            "Cache-Control": "no-store",
            "Content-Security-Policy": f"{CSP}; connect-src 'self' {websocket_origin}",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        })
        return response

    def require_origin(request: Request) -> None:
        if request.headers.getlist("origin") != [origin]:
            raise HTTPException(403, "Open the dashboard using the address shown on your laptop.")

    @app.get("/")
    async def index():
        return FileResponse(ASSETS / "index.html", media_type="text/html")

    @app.get("/style.css")
    async def style():
        return FileResponse(ASSETS / "style.css", media_type="text/css")

    @app.get("/dashboard.css")
    async def dashboard_style():
        return FileResponse(ASSETS / "dashboard.css", media_type="text/css")

    @app.get("/app.js")
    async def script():
        return FileResponse(ASSETS / "app.js", media_type="application/javascript")

    @app.get("/dashboard-ui.js")
    async def dashboard_script():
        return FileResponse(ASSETS / "dashboard-ui.js", media_type="application/javascript")

    @app.post("/api/pair")
    async def pair(request: Request):
        require_origin(request)
        address = request.client.host if request.client else "Unknown address"
        retry = sessions.limits.attempt(address, time.monotonic())
        if retry:
            raise HTTPException(429, "Too many attempts. Try again shortly.", {"Retry-After": str(retry)})
        if not sessions.valid_code(await read_code(request)):
            raise HTTPException(401, "That code doesn’t match. Check the code on your laptop.")
        token = request.cookies.get(COOKIE)
        if not sessions.get(token):
            if len(sessions.sessions) >= sessions.max_devices:
                raise HTTPException(409, "Disconnect a device on your laptop and try again.")
            token = sessions.create(address, request.headers.get("user-agent", ""))
        response = JSONResponse({"laptop": laptop})
        response.set_cookie(COOKIE, token, max_age=sessions.lifetime, httponly=True, samesite="strict", secure=encrypted)
        return response

    @app.get("/api/session")
    async def status(request: Request):
        if not sessions.get(request.cookies.get(COOKIE)):
            raise HTTPException(401, "Pair this phone to continue.")
        return {"laptop": laptop}

    @app.get("/api/displays")
    async def displays(request: Request):
        token = request.cookies.get(COOKIE)
        session = sessions.get(token)
        if not (encrypted and sessions.control and session is not None
                and sessions.get(token) is session and session.sockets):
            raise HTTPException(403, "Connect and enable phone control first.")
        try:
            monitors = await asyncio.to_thread(active_displays)
        except (OSError, AttributeError):
            raise HTTPException(503, "Windows display information unavailable.") from None
        return {"displays": [{"id": display["id"], "primary": display["primary"],
                              "width": display["bounds"][2] - display["bounds"][0],
                              "height": display["bounds"][3] - display["bounds"][1]}
                             for display in monitors]}

    @app.post("/api/projection/{mode}")
    async def projection(request: Request, mode: str):
        nonlocal projection_owner, projection_deadline
        require_origin(request)
        token = request.cookies.get(COOKIE)
        session = sessions.get(token)
        async with projection_lock:
            if not (encrypted and sessions.control and session and session.sockets and sessions.get(token) is session):
                raise HTTPException(403, "Connect and enable phone control first.")
            if projection_owner is not None and projection_owner != token:
                raise HTTPException(409, "Another device owns the extended screen.")
            try:
                if mode == "stop":
                    await restore_projection()
                    return {"display": "primary"}
                if mode == "keep":
                    if projection_owner == token:
                        projection_deadline = time.monotonic() + 20
                    return {"display": "primary"}
                if mode != "extend":
                    raise HTTPException(400, "Unknown projection mode.")
                monitors = await asyncio.to_thread(active_displays)
                if len(monitors) == 1:
                    projection_owner = token
                    projection_deadline = time.monotonic() + 20
                    await asyncio.to_thread(change_projection, "extend")
                    for _ in range(20):
                        await asyncio.sleep(.25)
                        monitors = await asyncio.to_thread(active_displays)
                        if len(monitors) > 1:
                            break
                extra = [d for d in monitors if not d["primary"]]
                if len(extra) != 1:
                    await restore_projection()
                    raise HTTPException(409, "Exactly one additional display is required. Check Windows display settings.")
                return {"display": extra[0]["id"]}
            except OSError:
                with suppress(OSError):
                    await restore_projection()
                raise HTTPException(503, "Windows projection failed. Check Windows display settings.") from None

    capture_lock = asyncio.Lock()
    last_frame = 0.0

    @app.post("/api/screen")
    async def screen(request: Request):
        nonlocal last_frame
        require_origin(request)
        token = request.cookies.get(COOKIE)
        session = sessions.get(token)
        def permitted():
            return encrypted and sessions.control and session is not None and sessions.get(token) is session and bool(session.sockets)
        if not permitted():
            raise HTTPException(403, "Connect and enable phone control first.")
        quality = request.query_params.get("quality", "2k")
        if quality not in SCREEN_QUALITIES:
            raise HTTPException(400, "Unknown screen quality.")
        display_id = request.query_params.get("display", "primary")
        try:
            monitor = await asyncio.to_thread(selected_display, display_id)
        except (OSError, AttributeError):
            raise HTTPException(503, "Windows display information unavailable.") from None
        if monitor is None:
            raise HTTPException(404, "Selected display is no longer available.")
        if capture_lock.locked() or time.monotonic() - last_frame < 0.1:
            raise HTTPException(429, "Screen capture busy.")
        async with capture_lock:
            last_frame = time.monotonic()
            try:
                frame = await asyncio.to_thread(capture_screen, quality, monitor) if display_id != "primary" else await asyncio.to_thread(capture_screen, quality)
            except (OSError, ImportError, RuntimeError):
                raise HTTPException(503, "Screen capture unavailable.") from None
            if not permitted():
                raise HTTPException(403, "Screen access ended.")
            return Response(frame, media_type="image/jpeg")

    gpu_lock = asyncio.Lock()

    @app.post("/api/screen/video")
    async def screen_video(request: Request):
        require_origin(request)
        token = request.cookies.get(COOKIE)
        session = sessions.get(token)

        def permitted():
            return encrypted and sessions.control and session is not None and sessions.get(token) is session and bool(session.sockets)

        if not permitted():
            raise HTTPException(403, "Connect and enable phone control first.")
        quality = request.query_params.get("quality", "2k")
        if quality not in SCREEN_QUALITIES:
            raise HTTPException(400, "Unknown screen quality.")
        display_id = request.query_params.get("display", "primary")
        try:
            monitor = await asyncio.to_thread(selected_display, display_id)
        except (OSError, AttributeError):
            raise HTTPException(503, "Windows display information unavailable.") from None
        if monitor is None:
            raise HTTPException(404, "Selected display is no longer available.")
        executable = find_ffmpeg()
        fps = request.query_params.get("fps", "60")
        if fps not in ("24", "30", "60"):
            raise HTTPException(400, "Unsupported frame rate.")
        if not permitted():
            raise HTTPException(403, "Screen access ended.")
        if not executable:
            raise HTTPException(503, "FFmpeg unavailable.")
        if gpu_lock.locked():
            raise HTTPException(429, "GPU stream busy.")
        await gpu_lock.acquire()
        errors = tempfile.TemporaryFile()
        try:
            process = subprocess.Popen(gpu_screen_command(executable, quality, monitor, int(fps)),
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=errors,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        except OSError:
            errors.close()
            gpu_lock.release()
            raise HTTPException(503, "GPU encoder unavailable.") from None

        def cleanup_gpu():
            try:
                if process.poll() is None:
                    with suppress(OSError):
                        process.kill()
                process.stdout.close()
                process.wait(timeout=3)
            finally:
                errors.close()
                gpu_lock.release()

        try:
            first = await asyncio.wait_for(asyncio.to_thread(process.stdout.read1, 65536), 12)
            if not first:
                errors.seek(0)
                detail = errors.read(4096).decode("utf-8", errors="replace").strip()
                raise HTTPException(503, detail or "FFmpeg exited before producing video.")
            if not permitted():
                raise HTTPException(403, "Screen access ended.")
        except BaseException:
            cleanup_gpu()
            raise

        async def stream():
            try:
                if permitted():
                    yield first
                while permitted():
                    chunk = await asyncio.to_thread(process.stdout.read1, 65536)
                    if not chunk or not permitted():
                        break
                    yield chunk
            finally:
                cleanup_gpu()

        return StreamingResponse(stream(), media_type="video/mp4")

    @app.post("/api/logout", status_code=204)
    async def logout(request: Request):
        require_origin(request)
        token = request.cookies.get(COOKIE)
        if token:
            await sessions.revoke(token)
        response = Response(status_code=204)
        response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=encrypted)
        return response

    @app.websocket("/ws")
    async def live(websocket: WebSocket):
        token = websocket.cookies.get(COOKIE)
        session = sessions.get(token)
        if (
            websocket.headers.getlist("host") != [host]
            or websocket.headers.getlist("origin") != [origin]
            or not session
        ):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        if sessions.get(token) is not session:
            await websocket.close(code=REVOKED)
            return
        if len(session.sockets) >= sessions.max_tabs:
            await websocket.close(code=1013)
            return
        session.sockets.add(websocket)
        if websocket.client:
            session.address = websocket.client.host
        sessions.publish()
        try:
            await websocket.send_json({"type": "connected", "laptop": laptop, "enabled": sessions.control})
            window, count = time.monotonic(), 0
            while (event := await websocket.receive())["type"] == "websocket.receive":
                now = time.monotonic()
                if now - window >= 1:
                    window, count = now, 0
                count += 1
                if count > 180:
                    await websocket.close(code=1008)
                    break
                raw = event.get("text")
                if not raw:
                    continue
                try:
                    message = json.loads(raw)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(message, dict):
                    continue
                allowed = encrypted and sessions.control and sessions.get(token) is session
                event_command = command_message(message) if allowed else None
                if event_command:
                    action, x, y, sample = event_command
                    if sample is None:
                        mouse(action, x, y)
                    else:
                        started = time.perf_counter()
                        mouse(action, x, y)
                        await websocket.send_json({"type": "touch-sample", "id": sample,
                                                   "handlerMs": (time.perf_counter() - started) * 1000})
                    cursor_id = message.get("cursor")
                    if action == "move" and type(cursor_id) is int and 0 <= cursor_id <= 2**53 - 1:
                        await websocket.send_json({"type": "cursor-applied", "id": cursor_id})
                    continue

                if message.get("type") not in ("text", "key", "media", "launch_app", "launch_url", "power", "clipboard_read", "clipboard_write"):
                    continue
                result = "disabled"
                content = None
                if allowed and message.get("type") == "power":
                    result = power_action(message.get("value"))
                elif allowed and message.get("type") in ("clipboard_read", "clipboard_write"):
                    try:
                        result, content = clipboard_action(message["type"], message.get("value"))
                    except (OSError, AttributeError, UnicodeError):
                        result = "failed"
                elif allowed and message.get("type") in ("launch_app", "launch_url"):
                    result = launch_target(message["type"], message.get("value"))
                elif allowed:
                    keyboard_command = parse_keyboard(message)
                    result = "invalid"
                    if keyboard_command:
                        kind, value = keyboard_command
                        if kind == "text":
                            count += (len(value) - 1) // 120
                        if count > 180:
                            await websocket.close(code=1008)
                            break
                        try:
                            result = "disabled" if keyboard(kind, value) is False else "sent"
                        except OSError:
                            result = "failed"
                request_id = message.get("id")
                if type(request_id) is int and 0 <= request_id <= 2**53 - 1:
                    reply = {"type": "input-result", "id": request_id, "result": result}
                    if content is not None:
                        reply["content"] = content
                    await websocket.send_json(reply)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            session.sockets.discard(websocket)
            sessions.publish()

    return app
