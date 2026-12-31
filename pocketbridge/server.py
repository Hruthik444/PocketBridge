import asyncio
import socket
from ipaddress import IPv4Address
from pathlib import Path
from threading import Thread

import uvicorn

from .sessions import Device, Sessions
from .touchpad import windows_mouse
from .keyboard import send_windows
from .web import create_app


class ConnectionServer:
    def __init__(self):
        self._server: uvicorn.Server | None = None
        self._thread: Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._sessions: Sessions | None = None
        self.url = ""
        self.error = ""

    @property
    def status(self) -> str:
        if not self._thread or not self._thread.is_alive():
            return "stopped"
        if self._server.should_exit:
            return "stopping"
        return "running" if self._server.started else "starting"

    @property
    def devices(self) -> tuple[Device, ...]:
        return self._sessions.devices if self.status == "running" else ()

    @property
    def code(self) -> str:
        return self._sessions.code if self.status == "running" else ""

    @property
    def control(self) -> bool:
        return self.status == "running" and self._sessions.control

    def start(self, address: str, port: int, certificate=None, *, database: Path | None = None,
              mouse=windows_mouse, keyboard=send_windows, control_enabled=True) -> None:
        if self.status != "stopped":
            raise RuntimeError("The connection server is already active.")
        self.error = ""
        address = str(IPv4Address(address))
        if not certificate and not IPv4Address(address).is_loopback:
            raise ValueError("A certificate is required for LAN connections.")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((address, port))
            port = listener.getsockname()[1]
            sessions = Sessions(control=bool(certificate) and control_enabled, database=database if certificate else None)
            def gated_input(callback, *args):
                if self._server.should_exit:
                    return False
                return callback(*args)

            config = uvicorn.Config(
                create_app(address, port, sessions, bool(certificate),
                           lambda *args: gated_input(mouse, *args),
                           lambda *args: gated_input(keyboard, *args)), host=address, port=port,
                ssl_certfile=str(certificate) if certificate else None, loop="asyncio", http="h11",
                ws="websockets-sansio", ws_max_size=16 * 1024, ws_per_message_deflate=False,
                ws_ping_interval=15, ws_ping_timeout=10, proxy_headers=False, access_log=False,
                server_header=False, log_config=None, timeout_graceful_shutdown=2,
                timeout_keep_alive=3, limit_concurrency=64, lifespan="on",
            )
            self._sessions = sessions
            self._server = uvicorn.Server(config)
            self.url = f"{'https' if certificate else 'http'}://{address}:{port}"
            self._thread = Thread(target=self._run, args=(listener,), daemon=True, name="PocketBridge server")
            self._thread.start()
        except BaseException:
            listener.close()
            raise

    def _run(self, listener: socket.socket) -> None:
        async def serve():
            self._loop = asyncio.get_running_loop()
            await self._server.serve(sockets=[listener])

        try:
            # A selector loop avoids Windows Proactor transport errors when a TLS peer resets during shutdown.
            with listener, asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(serve())
            if not self._server.should_exit:
                self.error = "The connection server stopped unexpectedly. Try starting it again."
        except (Exception, SystemExit) as error:
            self.error = f"The server could not run. {error}"
        finally:
            self._loop = None

    def stop(self) -> None:
        if self._server:
            self._server.should_exit = True

    def grant_control(self, enabled: bool) -> None:
        if self._server and self._server.config.is_ssl:
            self._schedule(lambda: asyncio.create_task(self._sessions.grant_control(enabled)))

    def _schedule(self, callback) -> None:
        loop = self._loop
        if self.status == "running" and loop:
            try:
                loop.call_soon_threadsafe(callback)
            except RuntimeError:
                pass  # The server completed shutdown before the action was queued.

    def refresh_code(self) -> None:
        if self._sessions:
            self._schedule(self._sessions.rotate_code)

    def disconnect(self, device_id: str) -> None:
        self._schedule(lambda: asyncio.create_task(self._sessions.disconnect(device_id)))
