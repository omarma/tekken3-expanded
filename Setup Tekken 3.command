#!/bin/bash
# Tekken 3 Expanded on macOS: first setup, then play. Double-click it, or run it
# from Terminal. Game files stay on this Mac. The release brings its own
# Python (runtime/python-arm64 and -x86_64); a source build downloads only
# Python packages (tools/requirements-import.txt), into .setup/venv.
cd "$(dirname "$0")" || exit 1

. launcher/prepare_python.sh || exit 1

# The window if Tk is there (brew install python-tk@3.13), else questions here.
if "$python" -c 'import tkinter' 2>/dev/null; then
    exec "$python" launcher/easy_launcher.py --setup "$@"
fi
# --settings: the game's launcher; otherwise always the setup (Tekken 3 Expanded.app plays).
if [[ " $* " == *" --settings "* ]] && "$python" -c 'import sys; sys.path.insert(0, "launcher"); import setup_backend as b; sys.exit(not b.ready())'; then
    exec "$python" -c 'import sys; sys.path.insert(0, "launcher"); import setup_backend as b; b.launch_game(settings="--settings" in sys.argv)' "$@"
fi
# An earlier setup: an update, with the files it was set up with; --choose-files asks for them again.
if [ -f .setup/ready.json ] && [ -f .setup/last-inputs.json ] && [[ " $* " != *" --choose-files "* ]]; then
    echo "Tekken 3 Expanded: setup with the files you chose before (to choose other files: \"Setup Tekken 3.command\" --choose-files)."
    update=(--text --play --update)
    [[ " $* " == *" --settings "* ]] && update+=(--settings)
    "$python" launcher/setup_backend.py "${update[@]}" && exit 0
    echo "The update stopped (log: .setup/setup.log). If a file moved, give it again:"
fi
# The questions are setup_backend.py's (--ask): the setup window's files and add-ons.
echo "Tekken 3 Expanded: setup. Drag each file onto this window, then press Return."
args=(--text --play --ask)
[[ " $* " == *" --settings "* ]] && args+=(--settings)
"$python" launcher/setup_backend.py "${args[@]}"
status=$?
[ $status -ne 0 ] && read -r -p "Setup stopped (log: .setup/setup.log). Press Return to close." _
exit $status
