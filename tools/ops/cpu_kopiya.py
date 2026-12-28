"""Z172-n18 · что НЕ едет на cpu1 — перенесено: один источник `tools/azure/cpu/cpu_zadanie.py` (isklyuchen, pathspec_isklyuchenij, IMYA_RX).
Здесь только повтор имён для старых вызовов; новый код берёт из cpu_zadanie напрямую. Файл можно убрать, когда вызовов не останется (git grep cpu_kopiya)."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'azure', 'cpu'))
from cpu_zadanie import IMYA_RX, KATALOGI, MASKI, isklyuchen, pathspec_isklyuchenij  # noqa: E402,F401
