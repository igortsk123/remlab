#!/usr/bin/env python3
"""Сторож ЖИВОГО снимка кода /try (T-20261206-02, после аварии 06.12 01:21–01:25: чужой прогон записал `words_flags.json` в папку снимка, снимок перестал сходиться
с SHA256SUMS, и каждое задание сайта упало с pipeline_error).

Берёт снимок ТАК ЖЕ, как боевой /try: `try_etazhi.snapshot_dir` — TRIAL_ETAZHI_SNAP (папка или указатель), иначе указатель ZHIVOY (TRIAL_ETAZHI_ZHIVOY, умолчание
`ZHIVOY_DEFAULT` там же): одно место решает, какой снимок живой — ни ID, ни путей в этом файле. Сверяет то же, что `resolve_snapshot`: каждый файл из SHA256SUMS
(лишние файлы в папке не мешают, как и в бою), хеш самого SHA256SUMS с указателем, наличие `SNAP_NUZHNYE`. Модель, сеть и запись не использует — только чтение.

    python3 tools/ops/snimok_sverka.py [--snap ПУТЬ] [--zhivoy УКАЗАТЕЛЬ] [--json]
Выход: 0 — сошлось; 1 — нет (список файлов и причин: человеку — строками, `--json` — {"ok", "dir", "name", "files", "bad", "prichiny", "sums_sha"})."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'floorplan'))
import try_etazhi as TE  # noqa: E402  (чтения в нём нет: только разбор путей и sha256; тяжёлого при импорте не берёт)


def proverit(spec: str | None = None, zhivoy: str | None = None) -> dict:
    """→ {'ok', 'dir', 'name', 'files', 'bad': [файлы, не сошедшиеся], 'prichiny': [строки], 'sums_sha'}; не бросает (снимка нет — ok False с причиной)."""
    r = {'ok': False, 'dir': None, 'name': None, 'files': None, 'bad': [], 'prichiny': [], 'sums_sha': None}
    try:
        d, ptr_sha = TE.snapshot_dir(spec, zhivoy)
    except TE.EtazhiError as e:
        r['prichiny'].append(e.detail)
        return r
    r['dir'], r['name'] = str(d), d.name
    n, bad = TE.verify_snapshot(d)
    r['files'], r['bad'] = n, list(bad)
    if n is None:
        r['prichiny'].append('нет SHA256SUMS: сверять нечем')
        return r
    if bad:
        r['prichiny'].append('не сошлось с SHA256SUMS: %d файл(ов)' % len(bad))
    r['sums_sha'] = TE.sha_file(d / 'SHA256SUMS')
    if ptr_sha and r['sums_sha'] != ptr_sha:
        r['prichiny'].append('SHA256SUMS снимка (%s…) ≠ указатель (%s…)' % (r['sums_sha'][:12], ptr_sha[:12]))
    for need in TE.SNAP_NUZHNYE:
        if not (d / need).exists():
            r['prichiny'].append('в снимке нет %s' % need)
    r['ok'] = not r['prichiny']
    return r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='сверка ЖИВОГО снимка /try с его SHA256SUMS (как боевой resolve_snapshot)')
    ap.add_argument('--snap', help='папка снимка или указатель (по умолчанию — как у боевого /try: TRIAL_ETAZHI_SNAP, иначе ZHIVOY)')
    ap.add_argument('--zhivoy', help='указатель ZHIVOY (по умолчанию — TRIAL_ETAZHI_ZHIVOY или ZHIVOY_DEFAULT)')
    ap.add_argument('--json', action='store_true', help='вывод одним JSON')
    a = ap.parse_args(argv)
    r = proverit(a.snap or os.environ.get('TRIAL_ETAZHI_SNAP') or None, a.zhivoy)
    if a.json:
        print(json.dumps(r, ensure_ascii=False))
    elif r['ok']:
        print('снимок %s сошёлся: %d файлов, SHA256SUMS %s…' % (r['name'], r['files'], r['sums_sha'][:12]))
    else:
        print('❗ снимок %s НЕ сходится: %s' % (r['name'] or '(не найден)', '; '.join(r['prichiny'])))
        for f in r['bad']:
            print('  - ' + f)
    return 0 if r['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
