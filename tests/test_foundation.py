import ctypes
import json
import socket
import ssl
import sys
import tempfile
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import qrcode
from PySide6.QtWidgets import QApplication
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from pocketbridge.desktop import MainWindow
from pocketbridge.desktop_style import STYLE
from pocketbridge.network import local_ipv4
from pocketbridge.server import ConnectionServer
from pocketbridge.sessions import REVOKED, PairingLimits, Sessions
from pocketbridge.settings import DEFAULT_PORT, Settings
from pocketbridge.tls import identity
from pocketbridge.touchpad import windows_mouse
from pocketbridge.keyboard import Input as KeyInput, parse as parse_key, send_windows
from pocketbridge.web import COOKIE


def wait_for(condition, pause=time.sleep):
    deadline = time.monotonic() + 5
    while not condition():
        if time.monotonic() >= deadline:
            raise AssertionError("Timed out waiting for PocketBridge state")
        pause(0.02)


def stop(server):
    server.stop()
    wait_for(lambda: server.status == "stopped")


class HTTP:
    def __init__(self, server, certificate=None):
        self.server = server
        self.cookie = ""
        self.tls = ssl.create_default_context(cafile=str(certificate)) if certificate else None

    def send(self, path, *, method="GET", body=None, origin=None, headers=None):
        url = urlsplit(self.server.url)
        defaults = {"Origin": origin or self.server.url, "User-Agent": "Test browser iPhone"}
        if self.cookie:
            defaults["Cookie"] = self.cookie
        if body is not None:
            defaults["Content-Type"] = "application/json"
        client = HTTPSConnection(url.hostname, url.port, timeout=3, context=self.tls) if self.tls else HTTPConnection(url.hostname, url.port, timeout=3)
        with closing(client) as connection:
            connection.request(method, path, body, defaults | (headers or {}))
            response = connection.getresponse()
            return response.status, response.headers, response.read()

    def pair(self, code):
        result = self.send("/api/pair", method="POST", body=json.dumps({"code": code}))
        if result[0] == 200:
            self.cookie = result[1]["Set-Cookie"].split(";", 1)[0]
        return result

    def websocket(self, origin=None):
        headers = {"Cookie": self.cookie} if self.cookie else None
        url = "ws" + self.server.url[4:]
        options = {"ssl": self.tls} if self.tls else {}
        return connect(f"{url}/ws", origin=origin or self.server.url, additional_headers=headers,
                       proxy=None, open_timeout=3, close_timeout=2, **options)


class ScreenTests(unittest.TestCase):
    def test_balanced_gpu_capture(self):
        from pocketbridge.web import gpu_screen_command
        command = gpu_screen_command("ffmpeg", "1080p", fps=30)
        self.assertEqual(command[command.index("-framerate") + 1], "30")
        self.assertEqual(command[command.index("-b:v") + 1], "5M")
        self.assertEqual(command[command.index("-preset") + 1], "p2")
        self.assertEqual(command[command.index("-filter_threads") + 1], "1")

    def test_projection_uses_windows_standard_modes(self):
        from pocketbridge.web import change_projection
        with patch("pocketbridge.web.ctypes.windll.user32.SetDisplayConfig", return_value=0) as config:
            change_projection("extend")
            config.assert_called_with(0, None, 0, None, 0x84)
            change_projection("internal")
            config.assert_called_with(0, None, 0, None, 0x81)
            with self.assertRaises(ValueError):
                change_projection("external")

    def test_monitor_specific_gpu_capture(self):
        from pocketbridge.web import gpu_screen_command
        monitor = {"id": r"\\.\DISPLAY2", "primary": False, "bounds": (-1920, 80, 0, 1160)}
        command = gpu_screen_command("ffmpeg", "1080p", monitor)
        self.assertEqual(command[command.index("-offset_x") + 1], "-1920")
        self.assertEqual(command[command.index("-offset_y") + 1], "80")
        self.assertEqual(command[command.index("-video_size") + 1], "1920x1080")

    def test_display_selection(self):
        from pocketbridge.web import selected_display
        primary = {"id": "DISPLAY1", "primary": True, "bounds": (0, 0, 1920, 1080)}
        second = {"id": "DISPLAY2", "primary": False, "bounds": (-1280, 0, 0, 720)}
        with patch("pocketbridge.web.active_displays", return_value=[primary, second]):
            self.assertIs(selected_display("primary"), primary)
            self.assertIs(selected_display("DISPLAY2"), second)
            self.assertIsNone(selected_display("DISPLAY3"))

    def test_monitor_jpeg_capture_and_cursor_coordinates(self):
        from PIL import Image
        from pocketbridge.web import capture_screen
        import io
        monitor = {"id": "DISPLAY2", "primary": False, "bounds": (-1280, 50, 0, 770)}
        with patch("PIL.ImageGrab.grab", return_value=Image.new("RGB", (1280, 720))) as grab, \
             patch("pocketbridge.web.draw_screen_cursor") as cursor:
            data = capture_screen("native", monitor)
            grab.assert_called_once_with(bbox=(-1280, 50, 0, 770), all_screens=True)
            with Image.open(io.BytesIO(data)) as frame:
                self.assertEqual(frame.size, (1280, 720))
            self.assertTrue(cursor.called)

    def test_gpu_command_targets_60fps_and_nvenc(self):
        from pocketbridge.web import gpu_screen_command
        command = gpu_screen_command("ffmpeg", "2k")
        self.assertEqual(command[command.index("-framerate") + 1], "60")
        self.assertEqual(command[command.index("-c:v") + 1], "h264_nvenc")
        self.assertIn("2560", command[command.index("-vf") + 1])
        self.assertEqual(command[command.index("-draw_mouse") + 1], "1")
        self.assertEqual(command[-1], "pipe:1")

    def test_quality_modes_preserve_native_detail(self):
        import io
        from PIL import Image
        from pocketbridge.web import capture_screen
        for mode, expected in (("720p", (1280, 720)), ("1080p", (1920, 1080)),
                               ("2k", (2560, 1440)), ("4k", (3840, 2160)),
                               ("native", (3840, 2160))):
            with patch("PIL.ImageGrab.grab", return_value=Image.new("RGB", (3840, 2160))):
                with Image.open(io.BytesIO(capture_screen(mode))) as frame:
                    self.assertEqual(frame.size, expected)
        with patch("PIL.ImageGrab.grab", return_value=Image.new("RGB", (1920, 1080))):
            with Image.open(io.BytesIO(capture_screen("4k"))) as frame:
                self.assertEqual(frame.size, (1920, 1080))

    def test_cursor_scaled_and_clipped(self):
        from PIL import Image
        from pocketbridge.web import draw_screen_cursor
        image = Image.new("RGB", (640, 360), "gray")
        draw_screen_cursor(image, (960, 540), (1920, 1080))
        self.assertEqual(image.getpixel((320, 180)), (0, 0, 0))
        self.assertEqual(image.getpixel((323, 190)), (255, 255, 255))
        before = image.tobytes()
        draw_screen_cursor(image, (-1, 20), (1920, 1080))
        draw_screen_cursor(image, (1920, 20), (1920, 1080))
        self.assertEqual(image.tobytes(), before)

    def test_screen_requires_secure_live_authorized_session(self):
        with tempfile.TemporaryDirectory() as directory:
            certificate, _ = identity(Path(directory), "127.0.0.1")
            server = ConnectionServer()
            server.start("127.0.0.1", 0, certificate)
            try:
                wait_for(lambda: server.status == "running")
                client = HTTP(server, certificate)
                with patch("pocketbridge.web.capture_screen", return_value=b"test-jpeg") as capture:
                    self.assertEqual(client.send("/api/screen", method="POST")[0], 403)
                    self.assertEqual(client.pair(server.code)[0], 200)
                    self.assertEqual(client.send("/api/screen", method="POST")[0], 403)
                    with client.websocket() as live:
                        live.recv(timeout=3)
                        self.assertEqual(client.send("/api/screen", method="POST", origin="https://other.test")[0], 403)
                        self.assertEqual(client.send("/api/screen?quality=invalid", method="POST")[0], 400)
                        self.assertEqual(client.send("/api/displays")[0], 200)
                        status, headers, body = client.send("/api/screen", method="POST")
                        self.assertEqual(status, 200)
                        self.assertEqual(headers["Content-Type"], "image/jpeg")
                        self.assertEqual(body, b"test-jpeg")
                        server.grant_control(False)
                        live.recv(timeout=3)
                        self.assertEqual(client.send("/api/screen", method="POST")[0], 403)
                    self.assertEqual(client.send("/api/screen", method="POST")[0], 403)
                    capture.assert_called_once_with("2k")
            finally:
                stop(server)


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.server = ConnectionServer()
        self.addCleanup(stop, self.server)
        self.server.start("127.0.0.1", 0)
        wait_for(lambda: self.server.status == "running")
        self.client = HTTP(self.server)

    def test_setup_assets_host_and_origin(self):
        for path, marker in (("/", b"Pair your"), ("/style.css", b"prefers-reduced-motion"), ("/app.js", b"WebSocket")):
            status, headers, body = self.client.send(path)
            self.assertEqual(status, 200)
            self.assertIn(marker, body)
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
            self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(self.client.send("/docs")[0], 404)
        self.assertEqual(self.client.send("/", headers={"Host": "different.test"})[0], 400)
        self.assertEqual(self.client.send("/api/pair", method="POST", origin="http://elsewhere.test")[0], 403)
        self.assertEqual(self.client.send("/api/logout", method="POST", origin="http://elsewhere.test")[0], 403)
        self.assertEqual(self.client.send("/api/session")[0], 401)
        with self.assertRaises(InvalidStatus):
            self.client.websocket()

    def test_pair_presence_and_desktop_disconnect(self):
        self.assertRegex(self.server.code, r"^[0-9]{6}$")
        wrong = "111111" if self.server.code != "111111" else "222222"
        self.assertEqual(self.client.pair(wrong)[0], 401)
        result, headers, _ = self.client.pair(self.server.code)
        self.assertEqual(result, 200)
        self.assertTrue(self.client.cookie.startswith(f"{COOKIE}="))
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=strict", headers["Set-Cookie"])
        self.assertEqual(self.client.send("/api/session")[0], 200)
        device, = self.server.devices
        self.assertEqual(device.name, "iPhone")
        self.assertFalse(device.online)
        with self.assertRaises(InvalidStatus):
            self.client.websocket(origin="http://elsewhere.test")
        with self.client.websocket() as live:
            connected = json.loads(live.recv(timeout=3))
            self.assertEqual(connected["type"], "connected")
            self.assertFalse(connected["enabled"])
            self.assertTrue(self.server.devices[0].online)
        wait_for(lambda: not self.server.devices[0].online)
        with self.client.websocket() as live:
            live.recv(timeout=3)
            self.server.disconnect(device.id)
            with self.assertRaises(ConnectionClosed) as closed:
                live.recv(timeout=3)
            self.assertEqual(closed.exception.rcvd.code, REVOKED)
        self.assertEqual(self.client.send("/api/session")[0], 401)
        self.assertEqual(self.server.devices, ())
        with self.assertRaises(InvalidStatus):
            self.client.websocket()

    def test_phone_logout_code_rotation_and_restart(self):
        old_code = self.server.code
        self.server.refresh_code()
        wait_for(lambda: self.server.code != old_code)
        self.assertEqual(self.client.pair(old_code)[0], 401)
        self.assertEqual(self.client.pair(self.server.code)[0], 200)
        with self.client.websocket() as live:
            live.recv(timeout=3)
            result, headers, _ = self.client.send("/api/logout", method="POST")
            self.assertEqual(result, 204)
            self.assertIn("Max-Age=0", headers["Set-Cookie"])
            with self.assertRaises(ConnectionClosed):
                live.recv(timeout=3)
        self.assertEqual(self.client.send("/api/session")[0], 401)
        self.assertEqual(self.client.pair(self.server.code)[0], 200)
        url = urlsplit(self.server.url)
        stop(self.server)
        self.assertEqual(self.server.devices, ())
        self.assertEqual(self.server.code, "")
        self.server.start(url.hostname, url.port)
        wait_for(lambda: self.server.status == "running")
        self.assertEqual(self.client.send("/api/session")[0], 401)

    def test_pair_validation_and_rate_limits(self):
        self.assertEqual(self.client.send("/api/pair", method="POST", body="x" * 257)[0], 413)
        self.assertEqual(self.client.pair("１２３４５６")[0], 400)
        self.assertEqual(self.client.pair("12345")[0], 400)
        for _ in range(2):
            self.assertEqual(self.client.send("/api/pair", method="POST", body="{")[0], 400)
        status, headers, _ = self.client.pair(self.server.code)
        self.assertEqual(status, 429)
        self.assertGreater(int(headers["Retry-After"]), 0)

    def test_expiry_closes_live_session(self):
        self.assertEqual(self.client.pair(self.server.code)[0], 200)
        token = self.client.cookie.split("=", 1)[1]
        with self.client.websocket() as live:
            live.recv(timeout=3)
            self.server._schedule(lambda: setattr(self.server._sessions.get(token), "expires", 0))
            with self.assertRaises(ConnectionClosed) as closed:
                live.recv(timeout=3)
            self.assertEqual(closed.exception.rcvd.code, REVOKED)
        self.assertEqual(self.client.send("/api/session")[0], 401)

    def test_start_recovers_after_port_conflict(self):
        other = ConnectionServer()
        self.addCleanup(stop, other)
        address = urlsplit(self.server.url)
        with self.assertRaises(OSError):
            other.start(address.hostname, address.port)
        self.assertEqual(other.status, "stopped")
        other.start(address.hostname, 0)
        wait_for(lambda: other.status == "running")


class SettingsAndLimitsTests(unittest.TestCase):
    def test_settings_survive_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.sqlite3"
            settings = Settings(path)
            self.assertEqual(settings.port, DEFAULT_PORT)
            settings.port = 9005
            self.assertEqual(Settings(path).port, 9005)
            with self.assertRaises(ValueError):
                settings.port = 80

    def test_local_ip_matches_an_active_interface(self):
        from ipaddress import IPv4Address
        from PySide6.QtNetwork import QNetworkInterface

        address = local_ipv4()
        if address is None:
            self.skipTest("No active LAN interface is available")
        self.assertFalse(IPv4Address(address).is_loopback)
        self.assertFalse(IPv4Address(address).is_link_local)
        self.assertIn(address, [entry.toString() for entry in QNetworkInterface.allAddresses()])

    def test_global_rate_limit_and_recovery(self):
        limits = PairingLimits()
        for peer in range(limits.total):
            self.assertEqual(limits.attempt(str(peer), 0), 0)
        self.assertEqual(limits.attempt("new-peer", 5), 55)
        self.assertEqual(limits.attempt("new-peer", 60), 0)

    def test_expired_code_rotates(self):
        sessions = Sessions()
        expired = sessions.code
        sessions.code_expires = 0
        self.assertFalse(sessions.valid_code(expired))
        self.assertTrue(sessions.valid_code(sessions.code))


class TouchpadTests(unittest.TestCase):
    def test_windows_right_click_injects_right_button_down_and_up(self):
        with patch("pocketbridge.touchpad.ctypes.windll", create=True) as libraries:
            windows_mouse("right_click", 0, 0)
            count, events, _ = libraries.user32.SendInput.call_args.args
        self.assertEqual(count, 2)
        self.assertEqual([event.mouse.flags for event in events], [0x0008, 0x0010])

    def test_keyboard_commands_and_windows_unicode_events(self):
        if sys.platform == "win32":
            self.assertEqual(ctypes.sizeof(KeyInput), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
        self.assertEqual(parse_key('{"type":"text","value":"A😀"}'), ("text", "A😀"))
        text = "👩\u200d💻\N{NO-BREAK SPACE}é"
        self.assertEqual(parse_key(json.dumps({"type": "text", "value": text})), ("text", text))
        for invalid in ('{"type":"text","value":""}', '{"type":"key","value":"win"}',
                        '{"type":"media","value":"power"}', '{"type":"text","value":"\\u0000"}'):
            self.assertIsNone(parse_key(invalid))
        batches = []

        def record(count, events, size):
            self.assertEqual(size, ctypes.sizeof(KeyInput))
            batches.append([(events[index].value.keyboard.vk, events[index].value.keyboard.scan,
                             events[index].value.keyboard.flags) for index in range(count)])
            return count

        with patch("pocketbridge.keyboard.ctypes.windll", create=True) as libraries:
            libraries.user32.SendInput.side_effect = record
            send_windows("text", "A😀")
            send_windows("key", "left")
            send_windows("media", "play_pause")
            libraries.user32.SendInput.side_effect = None
            libraries.user32.SendInput.return_value = 1
            with self.assertRaises(OSError):
                send_windows("media", "mute")
        self.assertEqual([event[1] for event in batches[0][::2]], [ord("A"), 0xD83D, 0xDE00])
        self.assertEqual([event[2] for event in batches[0]], [4, 6, 4, 6, 4, 6])
        self.assertEqual([event[0] for event in batches[1]], [0x25, 0x25])
        self.assertEqual([event[0] for event in batches[2]], [0xB3, 0xB3])

    def test_keyboard_and_media_work_after_pairing_and_stop_on_revoke(self):
        with tempfile.TemporaryDirectory() as directory:
            certificate, _ = identity(Path(directory), "127.0.0.1")
            server = ConnectionServer()
            keys = []

            def keyboard(kind, value):
                if kind == "media" and value == "mute":
                    raise OSError("Windows rejected the input")
                keys.append((kind, value))

            long_text = "😀" * 1000
            server.start("127.0.0.1", 0, certificate, keyboard=keyboard)
            try:
                wait_for(lambda: server.status == "running")
                client = HTTP(server, certificate)
                self.assertEqual(client.pair(server.code)[0], 200)
                with client.websocket() as live:
                    self.assertTrue(json.loads(live.recv(timeout=3))["enabled"])

                    def send_input(kind, value, request_id, expected):
                        live.send(json.dumps({"type": kind, "value": value, "id": request_id}))
                        self.assertEqual(json.loads(live.recv(timeout=3)),
                                         {"type": "input-result", "id": request_id, "result": expected})

                    for payload in ('{"type":"text","value":"Hello 😀"}',
                                    '{"type":"key","value":"enter"}',
                                    '{"type":"media","value":"volume_up"}',
                                    '{"type":"media","value":"power"}'):
                        live.send(payload)
                    live.ping().wait(2)
                    wait_for(lambda: len(keys) == 3)
                    send_input("text", long_text, 2, "sent")
                    send_input("text", long_text + "x", 3, "invalid")
                    send_input("media", "mute", 4, "failed")
                    send_input("media", "next", 5, "sent")
                    server.grant_control(False)
                    self.assertFalse(json.loads(live.recv(timeout=3))["enabled"])
                    send_input("key", "escape", 6, "disabled")
                    self.assertEqual(keys, [("text", "Hello 😀"), ("key", "enter"), ("media", "volume_up"),
                                            ("text", long_text), ("media", "next")])
                with client.websocket() as live:
                    self.assertFalse(json.loads(live.recv(timeout=3))["enabled"])
                    server.disconnect(server.devices[0].id)
                    with self.assertRaises(ConnectionClosed):
                        live.recv(timeout=3)
                self.assertEqual(client.send("/api/session")[0], 401)
            finally:
                stop(server)

    def test_windows_movement_uses_native_relative_input(self):
        user = Mock()
        from pocketbridge.touchpad import Input
        def check_event(count, pointer, size):
            event = ctypes.cast(pointer, ctypes.POINTER(Input)).contents
            self.assertEqual(count, 1)
            self.assertEqual(size, ctypes.sizeof(Input))
            self.assertEqual((event.mouse.dx, event.mouse.dy), (37, -12))
            self.assertEqual(event.mouse.flags, 0x0001)
            return 1
        user.SendInput.side_effect = check_event
        with patch("pocketbridge.touchpad.ctypes.windll", create=True) as libraries:
            libraries.user32 = user
            windows_mouse("move", 37, -12)
            user.SendInput.assert_called_once()
            user.SetCursorPos.assert_not_called()

    def test_verified_tls_and_control_lifecycle(self):
        with tempfile.TemporaryDirectory() as directory:
            certificate, fingerprint = identity(Path(directory), "127.0.0.1")
            self.assertEqual(identity(Path(directory), "127.0.0.1"), (certificate, fingerprint))
            server = ConnectionServer()
            inputs = []
            server.start("127.0.0.1", 0, certificate, mouse=lambda *event: inputs.append(event))
            try:
                wait_for(lambda: server.status == "running")
                client = HTTP(server, certificate)
                with self.assertRaises(ssl.SSLCertVerificationError):
                    with closing(HTTPSConnection("127.0.0.1", urlsplit(server.url).port, timeout=3)) as connection:
                        connection.request("GET", "/")
                status, headers, _ = client.pair(server.code)
                self.assertEqual(status, 200)
                self.assertIn("; Secure", headers["Set-Cookie"])
                with client.websocket() as live:
                    self.assertTrue(json.loads(live.recv(timeout=3))["enabled"])
                    for payload in ('{"type":"move","x":37,"y":-12}', '{"type":"click"}',
                                    '{"type":"scroll","x":120,"y":-240}', '{"type":"move","x":900,"y":1}'):
                        live.send(payload)
                    wait_for(lambda: len(inputs) >= 3)
                    live.send('{"type":"move","x":1,"y":2,"sample":7}')
                    report = json.loads(live.recv(timeout=3))
                    self.assertEqual((report["type"], report["id"]), ("touch-sample", 7))
                    self.assertGreaterEqual(report["handlerMs"], 0)
                    server.grant_control(False)
                    self.assertFalse(json.loads(live.recv(timeout=3))["enabled"])
                    live.send('{"type":"click"}')
                    self.assertTrue(live.ping().wait(2))
                    self.assertEqual(inputs, [("move", 37, -12), ("click", 0, 0), ("scroll", 120, -240), ("move", 1, 2)])
                    server.grant_control(True)
                    self.assertTrue(json.loads(live.recv(timeout=3))["enabled"])
                    live.send('{"type":"click"}')
                    wait_for(lambda: len(inputs) == 5)
                    self.assertEqual(inputs[-1], ("click", 0, 0))
            finally:
                stop(server)


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["PocketBridge tests", "-platform", "offscreen"])
        cls.app.setStyleSheet(STYLE)

    def process_events(self, delay):
        time.sleep(delay)
        self.app.processEvents()

    def test_gui_server_qr_clipboard_and_device_row(self):
        with tempfile.TemporaryDirectory() as directory, patch("pocketbridge.desktop.local_ipv4", return_value="127.0.0.1"):
            settings = Settings(Path(directory) / "settings.sqlite3")
            with closing(socket.socket()) as reserve:
                reserve.bind(("127.0.0.1", 0))
                settings.port = reserve.getsockname()[1]
            window = MainWindow(settings)
            self.addCleanup(stop, window.server)
            window.show()
            self.assertFalse(window.copy_button.isEnabled())
            window.toggle.click()
            wait_for(lambda: window.copy_button.isEnabled(), self.process_events)
            self.assertEqual(window.control_button.text(), "Revoke phone control")
            client = HTTP(window.server, settings.path.parent / "local-127.0.0.1.pem")
            expected = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
            expected.add_data(window.server.url)
            self.assertEqual(window.qr.matrix, expected.get_matrix())
            window.copy_button.click()
            self.assertEqual(QApplication.clipboard().text(), window.server.url)
            self.assertEqual(client.pair(window.server.code)[0], 200)
            device_id = window.server.devices[0].id
            stop(window.server)
            window.scan_network()
            wait_for(lambda: window.copy_button.isEnabled(), self.process_events)
            self.assertEqual(client.send("/api/session")[0], 200)
            self.assertEqual(HTTP(window.server, settings.path.parent / "local-127.0.0.1.pem").send("/api/session")[0], 401)
            self.assertEqual(window.server.devices[0].id, device_id)
            self.assertFalse(window.server.devices[0].online)
            with client.websocket() as live:
                self.assertTrue(json.loads(live.recv(timeout=3))["enabled"])
                window.render()
                self.assertEqual(window.device_count.text(), "1 online")
                row = window.device_rows.itemAt(0).widget()
                row.layout().itemAt(2).widget().click()
                with self.assertRaises(ConnectionClosed):
                    live.recv(timeout=3)
            window.toggle.click()
            wait_for(lambda: window.server.status == "stopped")
            window.render()
            self.assertEqual(window.qr.matrix, [])
            window.toggle.click()
            wait_for(lambda: window.copy_button.isEnabled(), self.process_events)
            self.assertEqual(client.send("/api/session")[0], 401)
            self.assertEqual(window.server.devices, ())
            stop(window.server)
            window.close()


if __name__ == "__main__":
    unittest.main()
