"""
Nostromo Terminal — persistent preferences.

Settings changed on the CONFIG screen (screensaver, video scale, voice)
used to live only in the running process and were lost on restart.  They
are now kept in a small JSON file:

    ~/.config/nostromo/prefs.json       (override: NOSTROMO_PREFS=path)

load() is called once at startup and pushes the stored values into
nostromo.config and nostromo.voice; set() stores one value and writes the
file.  Anything missing from the file keeps its default from config.py or
local.env, so the file never needs to be complete.
"""

import json
import os
import sys

from . import config as cfg

PATH = os.path.expanduser(
    os.environ.get("NOSTROMO_PREFS", "~/.config/nostromo/prefs.json"))

_data = {}


def load():
    """Read the file and apply what it holds.  Safe to call without a file."""
    global _data
    try:
        with open(PATH, encoding="utf-8") as f:
            _data = json.load(f) or {}
    except FileNotFoundError:
        _data = {}
    except Exception as e:
        print(f"[prefs] cannot read {PATH}: {e}", file=sys.stderr)
        _data = {}
    _apply()
    if _data:
        print(f"[prefs] loaded {', '.join(sorted(_data))}", file=sys.stderr)


def get(key, default=None):
    return _data.get(key, default)


def set(key, value):
    """Store one preference, apply it and write the file."""
    _data[key] = value
    _apply()
    try:
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        tmp = PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, PATH)
    except Exception as e:
        print(f"[prefs] cannot write {PATH}: {e}", file=sys.stderr)


def _apply():
    """Push stored values into the live config and the voice."""
    if "screensaver_mode" in _data:
        cfg.SCREENSAVER_MODE = str(_data["screensaver_mode"])
    if "screensaver_timeout" in _data:
        try:
            cfg.SCREENSAVER_TIMEOUT = max(5, int(_data["screensaver_timeout"]))
        except (TypeError, ValueError):
            pass
    if "video_scale" in _data:
        cfg.VIDEO_SCALE = str(_data["video_scale"])

    # Voice is imported lazily: prefs must work even without pygame/piper.
    try:
        from .voice import voice
    except Exception:
        return
    if "voice_enabled" in _data:
        voice.enabled = bool(_data["voice_enabled"])
    if "voice_volume" in _data:
        try:
            voice.volume = float(_data["voice_volume"])
        except (TypeError, ValueError):
            pass
    if "voice_ru" in _data:
        voice.set_ru_voice(str(_data["voice_ru"]))
