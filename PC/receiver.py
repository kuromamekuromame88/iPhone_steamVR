"""Linux desktop video and iPhone pose bridge for the iPhoneVR SteamVR driver."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
import threading
import time

import mss
from PIL import Image

HOST = os.environ.get("IPHONEVR_HOST", "0.0.0.0")
PORT = int(os.environ.get("IPHONEVR_PORT", "8765"))
FPS = max(1, min(60, int(os.environ.get("IPHONEVR_FPS", "30"))))
MONITOR = int(os.environ.get("IPHONEVR_MONITOR", "1"))
MAX_WIDTH = int(os.environ.get("IPHONEVR_MAX_WIDTH", "1920"))
latest_pose = None
pose_lock = threading.Lock()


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

        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        interval = 1.0 / FPS
        try:
            with mss.mss() as capture:
                if MONITOR < 1 or MONITOR >= len(capture.monitors):
                    raise ValueError(f"Monitor {MONITOR} is unavailable; found {len(capture.monitors)-1} display(s)")
                monitor = capture.monitors[MONITOR]
                while True:
                    started = time.monotonic()
                    shot = capture.grab(monitor)
                    image = Image.frombytes("RGB", shot.size, shot.rgb)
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
    print(f"iPhoneVR bridge: http://{HOST}:{PORT} (monitor {MONITOR}, {FPS} fps)")
    print("Use the PC's LAN address in the iPhone app. Ctrl+C stops the bridge.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
