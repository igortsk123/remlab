#!/usr/bin/env python3
"""Вместо счётчика limit-tekst (OPUS_AGENT_LIMIT_CMD): «п5 сброс5 п7 сброс7» лучшей учётки. Устройство — uchetki.py."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import uchetki  # noqa: E402

sys.exit(uchetki.main_limit(sys.argv[1:]))
