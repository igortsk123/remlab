#!/usr/bin/env python3
"""Вместо программы claude (OPUS_AGENT_CLAUDE): выбор учётки по запасу лимита и перебор при отказе по лимиту. Устройство — uchetki.py."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import uchetki  # noqa: E402

sys.exit(uchetki.main_claude(sys.argv[1:]))
