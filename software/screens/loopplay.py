"""
NOSTROMO Loop screen.
Plays every video file found in a folder, forever.
The playlist is shuffled once per application start (set
NOSTROMO_LOOP_SHUFFLE=0 for name order), so power-on never begins with
the same file. Playback runs only while this screen is active: switching
away stops it, switching back resumes with the file that was playing.
"""

import os
import sys
import random
import pygame

from nostromo.screen import Screen
from nostromo import config as cfg
from screens.ytplay import VideoPlayer, OSD_BG, OSD_TEXT, OSD_DIM

# ─── Configuration ──────────────────────────────────────────────────────────

LOOP_DIR = os.environ.get("NOSTROMO_LOOP_DIR",
                          os.path.expanduser("~/Videos/loop"))
LOOP_NAME = os.environ.get("NOSTROMO_LOOP_NAME", "CARTOONS")
LOOP_SHUFFLE = os.environ.get("NOSTROMO_LOOP_SHUFFLE", "1") != "0"
VIDEO_EXTS = (".mp4", ".m4v", ".mkv", ".mov", ".webm", ".avi", ".mpg", ".vob")
TITLE_MS = 4000                 # how long the file name stays on screen
GAP_MS = 400                    # pause between files (lets the mixer settle)


class LoopScreen(Screen):
    """Folder playlist on repeat."""

    def __init__(self):
        super().__init__(LOOP_NAME, "C-5")
        self.video_player = None
        self.files = []
        self.index = 0
        self._title_until = 0
        self._next_at = 0
        self._failures = 0
        self._halted = False

    # ── lifecycle ─────────────────────────────────────────────────────────

    def init(self, renderer):
        super().init(renderer)
        self.video_player = VideoPlayer(cfg.SCREEN_W, cfg.SCREEN_H)
        self._scan()

    def on_activate(self):
        super().on_activate()
        self.video_player.decode_video = True
        self._failures = 0
        self._halted = False
        if not self.files:
            self._scan()
        if self.files and not self.video_player.playing:
            self._play(self.index)

    def on_deactivate(self):
        super().on_deactivate()
        if self.video_player.playing:
            self.video_player.stop()

    def cleanup(self):
        if self.video_player and self.video_player.playing:
            self.video_player.stop()

    def is_video_playing(self):
        return bool(self.video_player and self.video_player.playing)

    @property
    def show_status_bar(self):
        return not self.is_video_playing()

    # ── playlist ──────────────────────────────────────────────────────────

    def _scan(self):
        try:
            names = sorted(n for n in os.listdir(LOOP_DIR)
                           if n.lower().endswith(VIDEO_EXTS)
                           and not n.startswith("."))
        except OSError:
            names = []
        if LOOP_SHUFFLE:
            random.shuffle(names)
        self.files = [os.path.join(LOOP_DIR, n) for n in names]
        if self.files:
            self.index %= len(self.files)
        print(f"[loop] {len(self.files)} file(s) in {LOOP_DIR}"
              f"{' (shuffled)' if LOOP_SHUFFLE else ''}", file=sys.stderr)

    def _play(self, index):
        if not self.files:
            return
        self.index = index % len(self.files)
        path = self.files[self.index]
        print(f"[loop] playing {os.path.basename(path)}", file=sys.stderr)
        self.video_player.start([path])
        self._title_until = pygame.time.get_ticks() + TITLE_MS
        self._next_at = 0
        if not self.video_player.playing:
            self._failures += 1

    def _skip(self, step):
        self._failures = 0
        self._halted = False
        self._play(self.index + step)

    def jump(self, index):
        """Start the file at playlist position `index` (main thread only)."""
        self._failures = 0
        self._halted = False
        self._play(index)

    def playlist(self):
        """Playlist as the API reports it: names in playback order."""
        return [os.path.splitext(os.path.basename(p))[0] for p in self.files]

    @property
    def current_name(self):
        if not self.files:
            return ""
        return os.path.splitext(os.path.basename(self.files[self.index]))[0]

    # ── per-frame ─────────────────────────────────────────────────────────

    def update(self):
        if not self.active or not self.files or self._halted:
            return
        vp = self.video_player

        if vp.playing:
            # ffpyplayer learns the duration a moment after start
            if vp.duration == 0 and vp.player:
                try:
                    d = vp.player.get_metadata().get("duration")
                    if d:
                        vp.duration = d
                except Exception:
                    pass
            return

        # Current file finished (or failed): schedule the next one
        now = pygame.time.get_ticks()
        if self._next_at == 0:
            self._next_at = now + GAP_MS
            return
        if now < self._next_at:
            return
        if self._failures >= len(self.files):
            self._halted = True
            print("[loop] every file failed, giving up until reactivated",
                  file=sys.stderr)
            return
        self._play(self.index + 1)

    def handle_event(self, event):
        if event.type != pygame.KEYDOWN or not self.files:
            return False
        vp = self.video_player
        if event.key == pygame.K_SPACE:
            vp.toggle_pause()
        elif event.key == pygame.K_LEFT:
            vp.seek(-10)
        elif event.key == pygame.K_RIGHT:
            vp.seek(10)
        elif event.key in (pygame.K_UP, pygame.K_EQUALS, pygame.K_PLUS):
            vp.set_volume(0.1)
        elif event.key in (pygame.K_DOWN, pygame.K_MINUS):
            vp.set_volume(-0.1)
        elif event.key == pygame.K_m:
            vp.toggle_mute()
        elif event.key in (pygame.K_n, pygame.K_PAGEDOWN):
            self._skip(+1)
        elif event.key in (pygame.K_p, pygame.K_PAGEUP):
            self._skip(-1)
        elif event.key == pygame.K_r:
            self._scan()
            self._skip(0)
        else:
            return False
        return True

    def render(self):
        screen = pygame.display.get_surface()
        if screen is None:
            return
        font = self.renderer.font

        if not self.files:
            screen.fill(cfg.COLOR_BG)
            lines = ["  NO VIDEO FILES", f"  {LOOP_DIR}", "", "  R = RESCAN"]
            for i, text in enumerate(lines):
                self.renderer.render_text_line(text, 2 + i)
            return

        self.video_player.render(screen, font)

        if pygame.time.get_ticks() < self._title_until:
            name = os.path.splitext(os.path.basename(self.files[self.index]))[0]
            label = f"{self.index + 1}/{len(self.files)}  {name}"
            text = font.render(label[:cfg.COLS], True, OSD_TEXT)
            bar = pygame.Surface((cfg.SCREEN_W, text.get_height() + 8),
                                 pygame.SRCALPHA)
            bar.fill(OSD_BG)
            bar.blit(text, (8, 4))
            screen.blit(bar, (0, 0))

        if self.video_player.error:
            text = font.render(f"ERROR: {self.video_player.error[:cfg.COLS - 8]}",
                               True, OSD_DIM)
            screen.blit(text, (8, 40))

def create():
    """Factory function."""
    return LoopScreen()
