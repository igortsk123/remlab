"""Указатель «живого» снимка кода Этажей — voronka/ZHIVOY (решение директора ❓27, 28.11; rab-9).
Правило для ВСЕХ, кто запускает прогон: `--snap` берут из ZHIVOY, на старте сверяют sha256(SHA256SUMS снимка) с указателем (и каждый файл снимка с SHA256SUMS);
не сошлось — СТОП (код 1), прогон не начинается.

ZHIVOY — 2 строки: 1) путь снимка (`versii/20261128-0400` — относительно voronka/ — или абсолютный); 2) sha256 файла SHA256SUMS снимка (64 hex).

Использование:
  SNAP=$(~/venvs/planner/bin/python -I zhivoy.py --print-snap) || exit 1       # путь проверенного снимка; не сошлось — код 1 и «СТОП · …» в stderr
  zhivoy.py [--pointer ФАЙЛ] [--quick]     # --quick — без построчной сверки файлов (только sha256 самого SHA256SUMS)
Модуль: `import zhivoy; snap, sha = zhivoy.verify()`; при несовпадении — `zhivoy.ZhivoyError`.
Файл указателя по умолчанию — env ZHIVOY_FILE или ~/remlab-logs/etazhi-walls/voronka/ZHIVOY. Ничего не пишет."""
import argparse
import hashlib
import os
import re
import sys

VORONKA = os.path.expanduser('~/remlab-logs/etazhi-walls/voronka')
POINTER = os.environ.get('ZHIVOY_FILE') or VORONKA + '/ZHIVOY'


class ZhivoyError(Exception):
    pass


def sha_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for ch in iter(lambda: f.read(1 << 20), b''):
            h.update(ch)
    return h.hexdigest()


def read_pointer(path=None):
    """→ (абсолютный путь снимка, sha256 из указателя); не файл / не две строки / sha не 64 hex — ZhivoyError"""
    p = os.path.abspath(path or POINTER)
    if not os.path.isfile(p):
        raise ZhivoyError('указателя нет: %s' % p)
    lines = [x.strip() for x in open(p, encoding='utf-8').read().splitlines() if x.strip()]
    if len(lines) != 2:
        raise ZhivoyError('указатель %s: нужно ровно 2 строки (путь, sha256), найдено %d' % (p, len(lines)))
    where, sha = lines
    if not re.fullmatch(r'[0-9a-f]{64}', sha):
        raise ZhivoyError('указатель %s: вторая строка — не sha256 (64 hex): %r' % (p, sha[:70]))
    snap = where if os.path.isabs(where) else os.path.join(os.path.dirname(p), where)
    return os.path.realpath(snap), sha


def verify(path=None, files=True):
    """сверка на старте: папка есть, sha256(SHA256SUMS) == указателю, (files) каждый файл из SHA256SUMS на месте и совпал. → (снимок, sha256)"""
    snap, want = read_pointer(path)
    if not os.path.isdir(snap):
        raise ZhivoyError('снимок из указателя не найден: %s' % snap)
    sums = os.path.join(snap, 'SHA256SUMS')
    if not os.path.isfile(sums):
        raise ZhivoyError('в снимке %s нет SHA256SUMS' % snap)
    got = sha_file(sums)
    if got != want:
        raise ZhivoyError('sha256(SHA256SUMS) снимка %s = %s ≠ указателю %s — снимок не тот или изменён' % (snap, got, want))
    if files:
        bad = []
        n = 0
        for line in open(sums, encoding='utf-8'):
            m = re.match(r'^([0-9a-f]{64})\s{2}(\S.*)$', line.rstrip('\n'))
            if not m:
                continue
            n += 1
            fp = os.path.join(snap, m.group(2))
            if not os.path.isfile(fp):
                bad.append('нет файла %s' % m.group(2))
            elif sha_file(fp) != m.group(1):
                bad.append('изменён %s' % m.group(2))
        if not n:
            raise ZhivoyError('SHA256SUMS снимка %s пуст' % snap)
        if bad:
            raise ZhivoyError('файлы снимка %s не сходятся с SHA256SUMS (%d из %d): %s' % (snap, len(bad), n, '; '.join(bad[:5])))
    return snap, want


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--pointer', help='файл указателя (по умолчанию ZHIVOY_FILE или voronka/ZHIVOY)')
    ap.add_argument('--quick', action='store_true', help='без построчной сверки файлов')
    ap.add_argument('--print-snap', action='store_true', help='печатать только путь снимка (для $(…))')
    a = ap.parse_args()
    try:
        snap, sha = verify(a.pointer, files=not a.quick)
    except ZhivoyError as e:
        sys.stderr.write('СТОП · ZHIVOY: %s\n' % e)
        return 1
    print(snap if a.print_snap else 'ЖИВОЙ снимок: %s · sha256(SHA256SUMS) %s · сверка %s' % (snap, sha, 'только SHA256SUMS' if a.quick else 'всех файлов — сошлась'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
