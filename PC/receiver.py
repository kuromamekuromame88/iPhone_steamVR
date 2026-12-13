"""Linux desktop video and iPhone pose bridge for the iPhoneVR SteamVR driver."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import threading
import time

import mss
from PIL import Image

HOST = os.environ.get("IPHONEVR_HOST")
PORT = int(os.environ.get("IPHONEVR_PORT", "8765"))
FPS = max(1, min(60, int(os.environ.get("IPHONEVR_FPS", "30"))))
MONITOR = int(os.environ.get("IPHONEVR_MONITOR", "1"))
MAX_WIDTH = int(os.environ.get("IPHONEVR_MAX_WIDTH", "1920"))
latest_pose = None
pose_lock = threading.Lock()


class X11Capture:
    """Capture X11 displays with MSS."""
    def __init__(self):
        self.capture = mss.MSS()
        self.monitors = self.capture.monitors

    def grab(self, monitor):
        shot = self.capture.grab(monitor)
        return Image.frombytes("RGB", shot.size, shot.rgb)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.capture.close()


class WaylandCapture:
    """Capture Wayland outputs with grim, including Hyprland."""
    def __init__(self):
        self.grim = shutil.which("grim")
        if not self.grim:
            raise RuntimeError("Wayland capture requires grim; install it with: sudo apt install grim")
        self.monitors = []
        hyprctl = shutil.which("hyprctl")
        if hyprctl:
            try:
                result = subprocess.run(
                    [hyprctl, "-j", "monitors"], capture_output=True, text=True,
                    check=True, timeout=3,
                )
                self.monitors = [{"name": item["name"]} for item in json.loads(result.stdout)]
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
                self.monitors = []
        # Without compositor-specific monitor discovery, grim captures the
        # full Wayland output layout as monitor 1.
        if not self.monitors:
            self.monitors = [{"name": None}]

    def grab(self, monitor):
        command = [self.grim, "-t", "ppm"]
        if monitor.get("name"):
            command.extend(["-o", monitor["name"]])
        command.append("-")
        result = subprocess.run(command, capture_output=True, check=True, timeout=10)
        with Image.open(BytesIO(result.stdout)) as image:
            return image.convert("RGB")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        pass


def create_capture():
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" or os.environ.get("WAYLAND_DISPLAY"):
        return WaylandCapture()
    return X11Capture()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self.path == "/pose":
            with pose_lock:
                pose = latest_pose
            body = json.dumps(pose or {"connected": False}, separators=(",", ":")).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path != "/stream":
            body = b"iPhoneVR bridge is running. Open /stream for video and POST /pose for tracking."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        try:
            capture = create_capture()
            if MONITOR < 1 or MONITOR >= len(capture.monitors):
                raise ValueError(f"Monitor {MONITOR} is unavailable; found {len(capture.monitors)-1} display(s)")
            monitor = capture.monitors[MONITOR]
            first_image = capture.grab(monitor)
            if isinstance(capture, WaylandCapture):
                source = monitor.get("name") or "all outputs"
                print(f"Video capture: Wayland/grim, {source}, {first_image.width}x{first_image.height}")
            else:
                print(f"Video capture: X11/MSS, monitor {MONITOR}, {first_image.width}x{first_image.height}")
        except Exception as error:
            self.send_error(503, f"Screen capture is unavailable: {error}")
            print(f"Video capture unavailable: {error}")
            return

        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        interval = 1.0 / FPS
        try:
            with capture:
                while True:
                    started = time.monotonic()
                    if first_image is not None:
                        image, first_image = first_image, None
                    else:
                        image = capture.grab(monitor)
                    if image.width > MAX_WIDTH:
                        height = round(image.height * MAX_WIDTH / image.width)
                        image = image.resize((MAX_WIDTH, height), Image.Resampling.BILINEAR)
                    output = BytesIO()
                    image.save(output, format="JPEG", quality=75, optimize=True)
                    frame = output.getvalue()
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n")
                    self.wfile.flush()
                    time.sleep(max(0, interval - (time.monotonic() - started)))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as error:
            print(f"Video capture stopped: {error}")

    def do_POST(self):
        global latest_pose
        if self.path != "/pose":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                raise ValueError("Invalid request size")
            payload = json.loads(self.rfile.read(length))
            values = [float(payload[key]) for key in ("qx", "qy", "qz", "qw")]
            norm = sum(value * value for value in values) ** 0.5
            if not 0.5 < norm < 1.5:
                raise ValueError("Invalid quaternion")
            payload = {key: value for key, value in zip(("qx", "qy", "qz", "qw"), (v / norm for v in values))}
            payload["timestamp"] = float(payload.get("timestamp", time.time()))
            with pose_lock:
                latest_pose = payload
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
            self.send_error(400, str(error))

    def log_message(self, *_args):
        pass


if __name__ == "__main__":
    private_networks = (
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"),
    )
    def is_private_lan_ipv4(candidate):
        return any(candidate in network for network in private_networks)

    if HOST is None:
        # Ask the local routing table which source address it would use for
        # an external route. UDP connect only selects the route; it sends no packet.
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("192.0.2.1", 9))
            detected = probe.getsockname()[0]
            HOST = detected if is_private_lan_ipv4(ipaddress.IPv4Address(detected)) else "127.0.0.1"
        except OSError:
            HOST = "127.0.0.1"
        finally:
            probe.close()

    address = ipaddress.ip_address(HOST)
    if not isinstance(address, ipaddress.IPv4Address) or not (
        address == ipaddress.IPv4Address("127.0.0.1")
        or is_private_lan_ipv4(address)
    ):
        raise SystemExit("IPHONEVR_HOST must be 127.0.0.1 or this PC's private IPv4 address; wildcard/public binds are disabled.")

    lan_server = ThreadingHTTPServer((str(address), PORT), Handler)
    if address != ipaddress.IPv4Address("127.0.0.1"):
        # The SteamVR driver reads pose data over loopback; expose the same
        # handler locally while the iPhone-facing listener binds only to LAN IP.
        local_server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        threading.Thread(target=local_server.serve_forever, daemon=True).start()
        print(f"iPhoneVR bridge: http://{address}:{PORT} and http://127.0.0.1:{PORT} (monitor {MONITOR}, {FPS} fps)")
    else:
        print(f"iPhoneVR bridge: http://127.0.0.1:{PORT} only (monitor {MONITOR}, {FPS} fps)")
        print("No private LAN address was detected. Set IPHONEVR_HOST to this PC's private LAN IPv4 address for iPhone access.")
    print("Ctrl+C stops the bridge.")
    lan_server.serve_forever()
