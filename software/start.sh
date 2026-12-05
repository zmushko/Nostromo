#!/bin/bash
# Nostromo Systems — startup script
#
# Device-specific values (API key, audio device) live in local.env next to
# this script. That file is git-ignored; see local.env.example.
export SDL_VIDEODRIVER=kmsdrm
export SDL_AUDIODRIVER=alsa
export AUDIODEV=plughw:2
cd /home/pi/mother

if [ -f ./local.env ]; then
    # shellcheck disable=SC1091
    . ./local.env
fi

mkdir -p logs

while true; do
    python3 main.py --fullscreen >> logs/nostromo.log 2>&1
    echo "$(date): exited ($?), restarting in 3s..." >> logs/nostromo.log
    sleep 3
done
