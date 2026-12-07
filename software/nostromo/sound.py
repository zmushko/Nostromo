"""
Nostromo Terminal — audio mixer setup.

The terminal itself is silent; the mixer is kept open for speech
(nostromo.voice), which plays through reserved channel 0.
"""

import pygame
from . import config as cfg

# Mixer settings
SAMPLE_RATE = 22050      # requested; pygame.init() usually wins with 44100
CHANNELS = 1

_initialized = False


def init():
    """Open the mixer and reserve the speech channel."""
    global _initialized
    if not cfg.SOUND or _initialized:
        return

    try:
        pygame.mixer.pre_init(SAMPLE_RATE, -16, CHANNELS, 256)
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        pygame.mixer.set_reserved(1)
        _initialized = True
    except Exception as e:
        print(f"[sound] init failed: {e}")


def reinit():
    """Re-initialize after mixer was released (e.g. for video playback)."""
    global _initialized
    _initialized = False
    init()


def quit():
    """Release sound resources."""
    global _initialized
    _initialized = False
