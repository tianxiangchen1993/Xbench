#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
printf '\nOpen http://127.0.0.1:8765 in your browser.\n'
exec .venv/bin/python app.py
