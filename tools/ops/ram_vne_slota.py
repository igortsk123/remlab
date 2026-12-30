#!/usr/bin/env python3
"""Шаг обхода: процесс больше 4 ГБ памяти вне очереди тяжёлых прогонов → ❗.

Зачем: 14.12 рендер рабочего мимо `heavy-slot` разросся до 9 ГБ — защита от нехватки памяти (earlyoom) сняла вместе с ним ночную проверку кадров,
воркеры /try, рендер демо и сборщик образов. Очередь считает память только у тех, кто в неё встал.

«В очереди» — сам процесс или его предок записан держателем (`holder*` в папке замков `heavy_slot.slot_dir()`). Смотрим только свои процессы
(службы в docker идут под другими пользователями), память = VmRSS + VmSwap.

  python3 tools/ops/ram_vne_slota.py [--gb 4]     # тихо «✓» и код 0; найдено — ❗-строки и код 1
Честно: это снимок раз в обход — всплеск между обходами он не увидит.
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import heavy_slot as HS  # noqa: E402

POROG_GB = 4.0


def derzhateli(papka: str) -> set:
    """pid всех держателей очереди."""
    out = set()
    for f in glob.glob(os.path.join(papka, 'holder*')):
        kv = HS._read_kv(f) or {} if '.tmp-' not in os.path.basename(f) else {}
        if str(kv.get('pid', '')).isdigit():
            out.add(int(kv['pid']))
    return out


def protsessy(proc: str = '/proc') -> dict:
    """{pid: (ppid, ГБ, cwd, начало команды)} — только процессы текущего пользователя."""
    out = {}
    for d in os.listdir(proc):
        if not d.isdigit():
            continue
        try:
            if os.stat(os.path.join(proc, d)).st_uid != os.getuid():
                continue
            with open(os.path.join(proc, d, 'status'), encoding='utf-8', errors='replace') as f:
                st = dict(ln.split(':', 1) for ln in f if ':' in ln)
            gb = sum(int(st.get(k, '0 kB').split()[0]) for k in ('VmRSS', 'VmSwap')) / 1024 ** 2
            with open(os.path.join(proc, d, 'cmdline'), 'rb') as f:
                cmd = ' '.join(f.read().decode('utf-8', 'replace').split('\0')[:4]).strip()
            try:
                cwd = os.readlink(os.path.join(proc, d, 'cwd'))
            except OSError:
                cwd = '?'
            out[int(d)] = (int(st['PPid']), gb, cwd, cmd[:160])
        except (OSError, KeyError, ValueError, IndexError):
            continue                                    # процесс ушёл, пока читали
    return out


def naiti(procs: dict, holders: set, porog_gb: float = POROG_GB) -> list:
    """[(pid, ГБ, cwd, команда)] — тяжёлые вне очереди, самые большие сверху."""
    def v_ocheredi(pid):
        videl = set()
        while pid in procs and pid not in videl:
            if pid in holders:
                return True
            videl.add(pid)
            pid = procs[pid][0]
        return pid in holders
    out = [(p, v[1], v[2], v[3]) for p, v in procs.items() if v[1] > porog_gb and not v_ocheredi(p)]
    return sorted(out, key=lambda x: -x[1])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--gb', type=float, default=POROG_GB)
    a = ap.parse_args(argv)
    found = naiti(protsessy(), derzhateli(HS.slot_dir()), a.gb)
    for pid, gb, cwd, cmd in found:
        print(f'❗ {gb:.1f} ГБ вне heavy-slot: pid {pid} · {cwd} · {cmd}')
    if not found:
        print(f'[ram-vne-slota] ✓ вне очереди тяжелее {a.gb:g} ГБ никого')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
