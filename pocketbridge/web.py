import asyncio
import json
import re
import os
import subprocess
import ctypes
import socket
from urllib.parse import urlsplit
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.requests import ClientDisconnect
from starlette.websockets import WebSocketDisconnect

from .sessions import REVOKED, Sessions
from .touchpad import command_message
from .keyboard import parse_message as parse_keyboard

COOKIE = "pocketbridge_session"
ASSETS = Path(__file__).with_name("mobile")
CSP = "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"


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


def create_app(address: str, port: int, sessions: Sessions, encrypted: bool, mouse, keyboard) -> FastAPI:
    host = f"{address}:{port}"
    origin = f"{'https' if encrypted else 'http'}://{host}"
    websocket_origin = f"{'wss' if encrypted else 'ws'}://{host}"
    laptop = socket.gethostname().strip() or "Your laptop"

    @asynccontextmanager
    async def lifespan(_app):
        maintenance = asyncio.create_task(sessions.maintain())
        try:
            yield
        finally:
            maintenance.cancel()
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

    @app.get("/app.js")
    async def script():
        return FileResponse(ASSETS / "app.js", media_type="application/javascript")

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
