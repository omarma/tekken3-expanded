#!/bin/bash
# Tekken 3 Expanded on Linux: the program players start (the release ships it;
# the setup also puts it in the applications menu). No option, or only
# --setup and --settings: the game once it is set up, else the setup (Setup
# Tekken 3.sh). Any other option: the command line without a window,
# launcher/headless.py (README, "Command line").
cd "$(dirname "$(readlink -f "$0")")" || exit 1
python=""
for p in runtime/python/bin/python3 .setup/venv/bin/python; do
    [ -x "$p" ] && { python=$p; break; }
done
window=1
for a in "$@"; do
    case "$a" in --setup|--settings) ;; *) window=0 ;; esac
done
if [ $window -eq 0 ]; then
    [ -n "$python" ] || { echo "Tekken 3 Expanded: its Python is missing from this folder (runtime/python). Extract the whole release again."; exit 1; }
    exec "$python" -I -u launcher/headless.py "$@"
fi
[[ " $* " == *" --setup "* ]] && exec ./"Setup Tekken 3.sh" "$@"
# 3: not ready (an update needs the setup); any other failure (no usable
# Python, as in a Steam Deck set up inside Distrobox) plays the game as built.
"$python" -I -c 'import sys; sys.path.insert(0, "launcher"); import setup_backend as b; sys.exit(0 if b.ready() else 3)' 2>/dev/null
[ $? -eq 3 ] && exec ./"Setup Tekken 3.sh" "$@"
# In the foreground, so Steam sees the game running.
launcher=(); [[ " $* " == *" --settings "* ]] && launcher=(--launcher)
exec build-release/Tekken_3_Expanded "${launcher[@]}" --game "$PWD/game.toml" --disc "$PWD/disc/Tekken 3 (USA).cue"
