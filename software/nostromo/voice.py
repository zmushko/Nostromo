"""
Nostromo Terminal — speech output.

Mother and Claude read their answers aloud through piper (local neural TTS,
https://github.com/OHF-Voice/piper1-gpl).  Everything runs on the Pi: no
network, no API key.  The voice is optional; without piper or without the
model files this module stays silent and the terminal works as before.

Setup on the device:
    python3 -m pip install --user --break-system-packages piper-tts
    mkdir -p ~/mother-voices && cd ~/mother-voices
    python3 -m piper_tts.download_voices ru_RU-irina-medium en_US-lessac-medium

Environment (set in local.env):
    NOSTROMO_VOICE=0            disable speech at startup (default 1)
    NOSTROMO_VOICE_DIR=path     where the .onnx voices live (~/mother-voices)
    NOSTROMO_VOICE_RU=name      Russian voice   (ru_RU-irina-medium)
    NOSTROMO_VOICE_EN=name      English voice   (en_US-lessac-medium)
    NOSTROMO_VOICE_VOLUME=0.4   speech gain, 0..1

Text is spoken sentence by sentence as it streams in from the API, so the
first words come out while the typewriter is still printing.  speak() is
safe to call from any thread; synthesis runs in a worker thread and playback
goes through a reserved pygame mixer channel, resampled from the 22050 Hz
mono the medium piper voices produce to whatever the mixer runs at.
"""

import os
import re
import sys
import queue
import threading
import time

import numpy as np
import pygame

_ENABLED_DEFAULT = os.environ.get("NOSTROMO_VOICE", "1") != "0"
_VOICE_DIR = os.path.expanduser(
    os.environ.get("NOSTROMO_VOICE_DIR", "~/mother-voices"))
_VOICE_RU = os.environ.get("NOSTROMO_VOICE_RU", "ru_RU-irina-medium")
_VOICE_EN = os.environ.get("NOSTROMO_VOICE_EN", "en_US-lessac-medium")
try:
    _VOLUME = min(1.0, max(0.0, float(
        os.environ.get("NOSTROMO_VOICE_VOLUME", "0.4"))))
except ValueError:
    _VOLUME = 0.4

SAMPLE_RATE = 22050
_CHANNEL_ID = 0          # reserved in sound.init(); see _channel()

# Sentence ends: punctuation followed by whitespace, but not "1. " of a menu.
_SENTENCE_END = re.compile(
    r"(?<=[^\d\s][.!?…])\s+"        # end of sentence
    r"|(?<=:)\n"                      # heading line
    r"|\n(?=\s*\d+[.)]\s)"            # before a numbered item
    r"|\n{2,}")
_HAS_LETTERS = re.compile(r"[A-Za-z\u0400-\u04ff]")
_CYRILLIC = re.compile(r"[Ѐ-ӿ]")
_LONG_NUMBER = re.compile(r"\d{5,}")


class Voice:
    """Sentence queue + piper synthesis + mixer playback, in one worker."""

    def __init__(self):
        self.enabled = _ENABLED_DEFAULT
        self.volume = _VOLUME            # 0..1, applied at playback
        self.voice_ru = _VOICE_RU        # model name, see set_ru_voice()
        self.voice_en = _VOICE_EN
        self._queue = queue.Queue()
        self._generation = 0          # bumped by stop(); stale items are dropped
        self._lock = threading.Lock()
        self._voices = {}             # "ru"/"en" -> PiperVoice or None
        self._available = None        # None = not probed yet
        self._thread = None
        self._speaking = False

    # ── public ────────────────────────────────────────────────────────

    @property
    def available(self):
        """True when piper is importable and at least one voice file exists."""
        if self._available is None:
            self._available = self._probe()
        return self._available

    @property
    def speaking(self):
        return self._speaking or not self._queue.empty()

    def speak(self, text):
        """Queue a piece of text (usually one sentence).  Non-blocking."""
        if not self.enabled or not text or not _HAS_LETTERS.search(text):
            return
        if not self.available:
            return
        self._ensure_thread()
        with self._lock:
            self._queue.put((self._generation, text))

    def stop(self):
        """Drop everything queued and cut the current utterance."""
        with self._lock:
            self._generation += 1
            while True:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break
        ch, _, _ = self._channel()
        if ch is not None:
            try:
                ch.stop()
            except Exception:
                pass

    def set_enabled(self, on):
        self.enabled = bool(on)
        if not self.enabled:
            self.stop()
        return self.enabled

    def set_volume(self, value):
        self.volume = min(1.0, max(0.0, float(value)))
        return self.volume

    def set_ru_voice(self, name):
        """Switch the Russian model (e.g. ru_RU-irina-medium); loads lazily."""
        if name != self.voice_ru:
            self.stop()
            self.voice_ru = name
            self._voices.pop("ru", None)
            self._available = None
        return self.voice_ru

    def available_voices(self):
        """Model names present in the voice directory."""
        try:
            return sorted(f[:-5] for f in os.listdir(_VOICE_DIR)
                          if f.endswith(".onnx"))
        except OSError:
            return []

    # ── internals ─────────────────────────────────────────────────────

    def _probe(self):
        try:
            import piper_tts  # noqa: F401
        except Exception as e:
            print(f"[voice] piper not available: {e}", file=sys.stderr)
            return False
        found = [n for n in (self.voice_ru, self.voice_en)
                 if os.path.exists(os.path.join(_VOICE_DIR, n + ".onnx"))]
        if not found:
            print(f"[voice] no voice models in {_VOICE_DIR}", file=sys.stderr)
            return False
        print(f"[voice] voices: {', '.join(found)}", file=sys.stderr)
        return True

    def _ensure_thread(self):
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._worker, daemon=True,
                                            name="voice")
            self._thread.start()

    def _load(self, lang):
        if lang in self._voices:
            return self._voices[lang]
        name = self.voice_ru if lang == "ru" else self.voice_en
        path = os.path.join(_VOICE_DIR, name + ".onnx")
        voice = None
        if os.path.exists(path):
            try:
                from piper_tts import PiperVoice
                t0 = time.time()
                voice = PiperVoice.load(path)
                print(f"[voice] loaded {name} in {time.time() - t0:.1f}s",
                      file=sys.stderr)
            except Exception as e:
                print(f"[voice] failed to load {name}: {e}", file=sys.stderr)
        self._voices[lang] = voice
        return voice

    def _worker(self):
        while True:
            gen, text = self._queue.get()
            if gen != self._generation:
                continue
            try:
                self._speaking = True
                self._say(gen, text)
            except Exception as e:
                print(f"[voice] error: {e}", file=sys.stderr)
            finally:
                self._speaking = False

    def _say(self, gen, text):
        lang = "ru" if _CYRILLIC.search(text) else "en"
        voice = self._load(lang) or self._load("en" if lang == "ru" else "ru")
        if voice is None:
            return
        spoken = _prepare(text, lang)
        if not spoken:
            return

        chunks = []
        for chunk in voice.synthesize(spoken):
            if gen != self._generation:
                return
            chunks.append(chunk.audio_float_array.astype(np.float32))
        if not chunks:
            return
        ch, rate, nch = self._channel()
        if ch is None or gen != self._generation:
            return
        pcm = _to_mixer(np.concatenate(chunks), rate, nch, self.volume)
        snd = pygame.mixer.Sound(buffer=pcm.tobytes())
        print(f"[voice] {lang} {len(pcm) / (rate * nch):.1f}s: {spoken[:50]}",
              file=sys.stderr)
        ch.play(snd)
        while ch.get_busy():
            if gen != self._generation:
                ch.stop()
                return
            time.sleep(0.03)

    @staticmethod
    def _channel():
        """(reserved channel, mixer rate, mixer channels) or (None, 0, 0).

        pygame.init() opens the mixer at its default (44100 Hz stereo) before
        sound.init() can ask for 22050 mono, so the speech is resampled to
        whatever the mixer actually runs at.  While a video owns the audio
        device the mixer is closed and there is nothing to play through.
        """
        try:
            init = pygame.mixer.get_init()
            if not init:
                return None, 0, 0
            return pygame.mixer.Channel(_CHANNEL_ID), init[0], init[2]
        except Exception:
            return None, 0, 0


# ── text and audio shaping ───────────────────────────────────────────

# Ship vocabulary the Russian voice would otherwise spell letter by letter.
_RU_WORDS = {
    "MU-TH-UR": "Мазер", "MU/TH/UR": "Мазер", "MOTHER": "Мазер",
    "NOSTROMO": "Ностромо", "USCSS": "Ю-Эс-Си-Эс-Эс",
    "WEYLAND-YUTANI": "Вейланд-Ютани", "WEYLAND": "Вейланд",
    "LV-426": "Эл-Ви 426", "HYPERDYNE": "Хайпердайн",
    "SOL": "Сол", "OK": "окей", "ONLINE": "онлайн", "OFFLINE": "офлайн",
}
_RU_WORD_RE = re.compile("|".join(re.escape(k) for k in
                                  sorted(_RU_WORDS, key=len, reverse=True)))


def _prepare(text, lang):
    """Make terminal output readable: drop decorations, spell long numbers."""
    if lang == "ru":
        t = _RU_WORD_RE.sub(lambda m: _RU_WORDS[m.group(0)], text)
    else:
        t = text.replace("MU-TH-UR", "Mother").replace("MU/TH/UR", "Mother")
    t = re.sub(r"[─━═=_-]{3,}", " ", t)        # rulers
    t = re.sub(r"\.{3,}", ". ", t)              # dot leaders
    t = re.sub(r"^\s*\d+[.)]\s+", "", t, flags=re.M)   # menu numbering
    t = _LONG_NUMBER.sub(lambda m: " ".join(m.group(0)), t)   # 180924609
    t = re.sub(r"\s+", " ", t).strip()
    # Lowercase: espeak reads ALL-CAPS words as abbreviations in places.
    return t.lower() if lang == "en" else t


def _to_mixer(x, rate, nch, volume=1.0):
    """Resample 22050 mono piper output to the mixer format, int16 frames.
    The voice is left as piper made it; only the gain is applied."""
    n = int(len(x) * rate / SAMPLE_RATE)
    x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    x = x.astype(np.float32) * volume
    # A short silent tail so the utterance doesn't stop dead.
    x = np.concatenate([x, np.zeros(int(rate * 0.15), np.float32)])
    x = np.clip(x, -1.0, 1.0)
    pcm = (x * 32767).astype(np.int16)
    if nch == 2:
        pcm = np.repeat(pcm, 2)          # interleave L/R
    return pcm


def split_sentences(buffer):
    """Split streaming text into (complete_sentences, remainder)."""
    parts = _SENTENCE_END.split(buffer)
    if len(parts) <= 1:
        return [], buffer
    return [p for p in parts[:-1] if p.strip()], parts[-1]


# Module-level singleton: one voice for the whole terminal.
voice = Voice()
