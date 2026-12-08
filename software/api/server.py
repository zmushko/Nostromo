"""
NOSTROMO Remote API — HTTP server for receiving commands from mobile app.
Runs in a background thread alongside the main pygame loop.

Usage:
    from api.server import RemoteAPI
    api = RemoteAPI(port=8080, play_callback=my_func)
    api.start()
"""

import re
import sys
import time
import json
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs


def extract_video_id(text):
    """Extract YouTube video ID from URL or raw 11-char ID."""
    patterns = [
        r'(?:youtube\.com/watch\?.*v=|youtu\.be/|youtube\.com/shorts/)([a-zA-Z0-9_-]{11})',
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            return m.group(1)
    if re.match(r'^[a-zA-Z0-9_-]{11}$', text.strip()):
        return text.strip()
    return None


class _Handler(BaseHTTPRequestHandler):
    """HTTP request handler for Nostromo Remote API."""

    def do_POST(self):
        routes = {
            "/play": self._handle_play,
            "/seek": self._handle_seek,
            "/volume": self._handle_volume,
            "/pause": self._handle_pause,
            "/stop": self._handle_stop,
            "/screen": self._handle_screen,
            "/say": self._handle_say,
            "/voice": self._handle_voice,
            "/loop/play": self._handle_loop_play,
            "/loop/next": lambda: self._handle_loop_step(+1),
            "/loop/prev": lambda: self._handle_loop_step(-1),
        }
        handler = routes.get(self.path)
        if handler:
            handler()
        else:
            self._respond(404, {"error": "not found"})

    def do_GET(self):
        if self.path == "/ping":
            self._respond(200, {"status": "ok", "name": "NOSTROMO"})
        elif self.path == "/status":
            self._handle_status()
        elif self.path == "/screens":
            self._handle_screens()
        elif self.path == "/loop":
            self._handle_loop()
        elif self.path.startswith("/text"):
            self._handle_text()
        else:
            self._respond(404, {"error": "not found"})

    def _handle_play(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8")
            data = json.loads(body)
        except Exception:
            self._respond(400, {"error": "bad request"})
            return

        url = data.get("url", "")
        video_id = extract_video_id(url)
        if not video_id:
            self._respond(400, {"error": "no video ID found", "url": url})
            return

        # Queue play command for MediaTerminal (thread-safe)
        api = self.server.api
        if api and api.play_callback:
            api.play_callback(video_id, url)
            print(f"[api] queued play: {video_id}", file=sys.stderr)
            self._respond(200, {"status": "queued", "video_id": video_id})
        else:
            self._respond(503, {"error": "media terminal not ready"})

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8")
            return json.loads(body)
        except Exception:
            return None

    def _get_player(self):
        api = self.server.api
        return api.get_player() if api and api.get_player else None

    def _handle_seek(self):
        data = self._read_json()
        if not data or "seconds" not in data:
            self._respond(400, {"error": "need 'seconds' field"})
            return
        player = self._get_player()
        if not player or not player.playing:
            self._respond(503, {"error": "nothing playing"})
            return
        try:
            player.seek(float(data["seconds"]))
            self._respond(200, {"status": "ok"})
        except Exception as e:
            self._respond(500, {"error": str(e)})

    def _handle_volume(self):
        data = self._read_json()
        if not data or "delta" not in data:
            self._respond(400, {"error": "need 'delta' field"})
            return
        player = self._get_player()
        if not player:
            self._respond(503, {"error": "player not ready"})
            return
        try:
            player.set_volume(float(data["delta"]))
            self._respond(200, {"status": "ok", "volume": int(player.volume * 100)})
        except Exception as e:
            self._respond(500, {"error": str(e)})

    def _handle_pause(self):
        player = self._get_player()
        if not player or not player.playing:
            self._respond(503, {"error": "nothing playing"})
            return
        try:
            player.toggle_pause()
            self._respond(200, {"status": "ok", "paused": player.paused})
        except Exception as e:
            self._respond(500, {"error": str(e)})

    def _handle_stop(self):
        api = self.server.api
        if not api.stop_playback:
            self._respond(501, {"error": "stop not supported"})
            return
        player = self._get_player()
        if not player or not player.playing:
            self._respond(503, {"error": "nothing playing"})
            return
        api.stop_playback()
        self._respond(200, {"status": "queued"})

    # ── screens ──────────────────────────────────────────────────────

    def _screens_info(self):
        api = self.server.api
        if not api.get_screens:
            return None, []
        return api.get_screens()

    def _handle_screens(self):
        active, screens = self._screens_info()
        self._respond(200, {
            "active": active,
            "screens": [{"key": k, "name": n} for k, n in screens],
        })

    def _handle_screen(self):
        data = self._read_json()
        key = str(data.get("key", "")) if data else ""
        _, screens = self._screens_info()
        if key not in [k for k, _ in screens]:
            self._respond(400, {"error": "unknown screen", "key": key})
            return
        api = self.server.api
        if not api.switch_screen:
            self._respond(503, {"error": "screen switching not available"})
            return
        api.switch_screen(key)
        print(f"[api] switch screen: {key}", file=sys.stderr)
        self._respond(200, {"status": "ok", "key": key})

    def _handle_say(self):
        """Type a line into a screen's prompt (Claude, Mother or MEDIA)."""
        api = self.server.api
        data = self._read_json()
        text = (data or {}).get("text", "")
        if not isinstance(text, str) or not text.strip():
            self._respond(400, {"error": "need non-empty 'text' field"})
            return
        text = " ".join(text.split())[:500]
        active, screens = self._screens_info()
        key = str((data or {}).get("key") or active or "")
        if key not in [k for k, _ in screens]:
            self._respond(400, {"error": "unknown screen", "key": key})
            return
        if not api.say:
            self._respond(503, {"error": "say not available"})
            return
        if not api.say(key, text):
            self._respond(400, {"error": "screen has no text prompt",
                                "key": key})
            return
        print(f"[api] say -> {key}: {text[:60]}  "
              f"(src={data.get('src', '-')} n={data.get('n', '-')}, "
              f"from {self.client_address[0]}:{self.client_address[1]}, "
              f"{self.headers.get('User-Agent', '?')}, "
              f"{time.strftime('%H:%M:%S')})", file=sys.stderr)
        self._respond(200, {"status": "queued", "key": key, "text": text})

    def _handle_text(self):
        """GET /text?key=1&tail=200 -> what a text screen currently shows."""
        api = self.server.api
        qs = parse_qs(urlparse(self.path).query)
        active, screens = self._screens_info()
        key = (qs.get("key") or [active or ""])[0]
        try:
            tail = max(1, min(1000, int((qs.get("tail") or ["200"])[0])))
        except ValueError:
            tail = 200
        if key not in [k for k, _ in screens]:
            self._respond(400, {"error": "unknown screen", "key": key})
            return
        lines = api.get_text(key) if api.get_text else None
        if lines is None:
            self._respond(200, {"key": key, "text": False, "lines": [],
                                "total": 0})
            return
        self._respond(200, {"key": key, "text": True,
                            "lines": lines[-tail:], "total": len(lines)})

    def _handle_voice(self):
        """Speech output: {"enabled": true/false} toggles, {"stop": true} cuts."""
        v = self.server.api.voice
        if v is None:
            self._respond(503, {"error": "voice not available"})
            return
        data = self._read_json() or {}
        if "enabled" in data:
            v.set_enabled(bool(data["enabled"]))
            print(f"[api] voice {'on' if v.enabled else 'off'}", file=sys.stderr)
        if data.get("stop"):
            v.stop()
        self._respond(200, self._voice_state())

    def _voice_state(self):
        v = self.server.api.voice
        if v is None:
            return None
        return {"enabled": bool(v.enabled), "available": bool(v.available),
                "speaking": bool(v.speaking)}

    # ── loop (CARTOONS) ──────────────────────────────────────────────

    def _loop_state(self):
        loop = self.server.api.loop
        if loop is None:
            return None
        return {
            "index": loop.index,
            "name": loop.current_name,
            "playing": bool(loop.is_video_playing()),
            "count": len(loop.files),
        }

    def _handle_loop(self):
        loop = self.server.api.loop
        if loop is None:
            self._respond(503, {"error": "loop screen not available"})
            return
        state = self._loop_state()
        state["files"] = loop.playlist()
        self._respond(200, state)

    def _handle_loop_play(self):
        api = self.server.api
        data = self._read_json()
        if api.loop is None or not api.loop_jump:
            self._respond(503, {"error": "loop screen not available"})
            return
        try:
            index = int(data["index"])
        except (TypeError, KeyError, ValueError):
            self._respond(400, {"error": "need integer 'index' field"})
            return
        if not api.loop.files or not 0 <= index < len(api.loop.files):
            self._respond(400, {"error": "index out of range", "index": index})
            return
        api.loop_jump(index)
        print(f"[api] loop play: {index}", file=sys.stderr)
        self._respond(200, {"status": "queued", "index": index,
                            "name": api.loop.playlist()[index]})

    def _handle_loop_step(self, step):
        api = self.server.api
        if api.loop is None or not api.loop_step:
            self._respond(503, {"error": "loop screen not available"})
            return
        if not api.loop.files:
            self._respond(503, {"error": "no files"})
            return
        api.loop_step(step)
        self._respond(200, {"status": "queued", "step": step})

    # ── status ───────────────────────────────────────────────────────

    def _handle_status(self):
        active, screens = self._screens_info()
        names = dict(screens)
        out = {"playing": False,
               "screen": active, "screen_name": names.get(active, "")}
        loop = self._loop_state()
        if loop is not None:
            out["loop"] = loop
        voice = self._voice_state()
        if voice is not None:
            out["voice"] = voice
        player = self._get_player()
        if player:
            try:
                out.update({
                    "playing": player.playing,
                    "paused": player.paused if player.playing else False,
                    "position": round(player.position, 1) if player.playing else 0,
                    "duration": round(player.duration, 1) if player.playing else 0,
                    "volume": int(player.volume * 100),
                    "muted": player.muted,
                })
            except Exception:
                pass
        self._respond(200, out)

    def _respond(self, code, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        """Redirect HTTP logs to stderr (suppress noisy status polls)."""
        if "/status" not in str(args[0]):
            print(f"[api] {args[0]}", file=sys.stderr)


class RemoteAPI:
    """HTTP API server running in a background thread."""

    def __init__(self, port=8080, play_callback=None, get_player=None,
                 get_screens=None, switch_screen=None,
                 loop=None, loop_jump=None, loop_step=None, say=None,
                 voice=None, get_text=None, stop_playback=None):
        self.port = port
        self.play_callback = play_callback
        self.get_player = get_player
        self.get_screens = get_screens      # () -> (active_key, [(key, name)])
        self.switch_screen = switch_screen  # (key) -> None, queued to main thread
        self.loop = loop                    # LoopScreen instance (read-only here)
        self.loop_jump = loop_jump          # (index) -> None, queued
        self.loop_step = loop_step          # (+1/-1) -> None, queued
        self.say = say                      # (key, text) -> bool, queued
        self.voice = voice                  # nostromo.voice.Voice or None
        self.get_text = get_text            # (key) -> list[str] | None
        self.stop_playback = stop_playback  # () -> None, queued; stop active video
        self._server = None
        self._thread = None

    def start(self):
        """Start the API server in a daemon thread."""
        self._server = HTTPServer(("0.0.0.0", self.port), _Handler)
        self._server.api = self  # pass reference to handler
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True
        )
        self._thread.start()
        print(f"[api] listening on port {self.port}", file=sys.stderr)

    def stop(self):
        """Shutdown the server."""
        if self._server:
            self._server.shutdown()
            print("[api] stopped", file=sys.stderr)
            