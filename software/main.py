#!/usr/bin/env python3
"""
NOSTROMO SYSTEMS
=================
Multi-screen terminal for Raspberry Pi 5.

Screens:
    Ctrl+1  — CLAUDE (AI assistant)
    Ctrl+2  — MU-TH-UR 6000 (ship mainframe)
    Ctrl+3  — MEDIA (YouTube player)
    Ctrl+4  — CONFIG (system settings)
    Ctrl+5  — CARTOONS (loops the videos in ~/Videos/loop)
    Ctrl+Q  — shutdown

Remote API (port 8080):
    GET  /ping, /status, /screens, /loop, /text?key=1&tail=200
    POST /play      {"url": "https://youtube.com/watch?v=..."}
    POST /seek      {"seconds": 10}  (negative to rewind)
    POST /volume    {"delta": 0.1}   (negative to lower)
    POST /pause
    POST /stop
    POST /screen    {"key": "5"}     (switch screen, same as Ctrl+key)
    POST /say       {"text": "...", "key": "2"}  (type into Claude/Mother/MEDIA)
    POST /voice     {"enabled": false} / {"stop": true}  (speech output)
    POST /loop/play {"index": 3}     (start a CARTOONS playlist entry)
    POST /loop/next, /loop/prev

Usage:
    export ANTHROPIC_API_KEY="your-key"
    python3 main.py [--fullscreen]
"""

import os
import sys
import faulthandler
faulthandler.enable()

# Verify API key early
if not os.environ.get("ANTHROPIC_API_KEY"):
    print("ERROR: ANTHROPIC_API_KEY not set", file=sys.stderr)
    sys.exit(1)

from nostromo import app
from nostromo.manager import ScreenManager

from screens import claude, mother, ytplay, settings, loopplay
from api.server import RemoteAPI
from nostromo.voice import voice
from nostromo import prefs


def main():
    prefs.load()        # screensaver / video / voice choices from last run
    screen, renderer, clock = app.init_display("NOSTROMO SYSTEMS")

    mgr = ScreenManager(renderer, clock)

    # Register screens — first one becomes active
    mgr.add("1", claude.create())
    mgr.add("2", mother.create())
    mgr.add("3", ytplay.create())
    mgr.add("4", settings.create())
    mgr.add("5", loopplay.create())

    # Force-init media and loop screens so the Remote API works from any screen
    media_screen = mgr.screens["3"]
    loop_screen = mgr.screens["5"]
    for s in (media_screen, loop_screen):
        if not s.initialized:
            s.init(renderer)

    def _on_remote_play(vid, url):
        media_screen.terminal.queue_play(vid, url)
        mgr.post(lambda: mgr.set_active("3"))

    def _active_player():
        # Whatever is on screen is what the remote's transport keys control
        if mgr.active_key == "5":
            return loop_screen.video_player
        return media_screen.terminal.video_player

    def _switch_screen(key):
        mgr.post(lambda: mgr.set_active(key))

    def _loop_jump(index):
        def run():
            mgr.set_active("5")
            loop_screen.jump(index)
        mgr.post(run)

    def _say(key, text):
        screen = mgr.screens.get(key)
        if screen is None or not screen.accepts_text:
            return False

        def run():
            mgr.set_active(key)
            screen.say(text)
        mgr.post(run)
        return True

    def _get_text(key):
        screen = mgr.screens.get(key)
        if screen is None or not screen.initialized:
            return None
        return screen.text_lines()

    def _stop_playback():
        """Same as ESC on the device: stop the video of the active screen."""
        def run():
            if mgr.active_key == "5":
                loop_screen.video_player.stop()
                return
            term = media_screen.terminal
            if term.video_player.playing:
                term.video_player.stop()
                term.add_line("  PLAYBACK STOPPED.")
                term.add_line("")
        mgr.post(run)

    def _loop_step(step):
        def run():
            mgr.set_active("5")
            loop_screen._skip(step)
        mgr.post(run)

    api = RemoteAPI(
        port=8080,
        play_callback=_on_remote_play,
        get_player=_active_player,
        get_screens=lambda: (mgr.active_key,
                             [(k, s.name) for k, s in mgr.screens.items()]),
        switch_screen=_switch_screen,
        loop=loop_screen,
        loop_jump=_loop_jump,
        loop_step=_loop_step,
        say=_say,
        voice=voice,
        get_text=_get_text,
        stop_playback=_stop_playback,
    )
    api.start()

    # Start with Claude
    mgr.set_active("1")

    print("[nostromo] ready — Ctrl+1/2/3/4/5 switch, Ctrl+Q quit",
          file=sys.stderr)

    mgr.run()


if __name__ == "__main__":
    main()
    