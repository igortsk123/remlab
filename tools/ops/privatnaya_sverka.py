#!/usr/bin/env python3
"""Z118 · сверка копий: что вынесено в закрытую папку/репо ↔ что осталось в основном репо — побайтно (sha256).

Печатает ТОЛЬКО счёт и пути — содержимое файлов не показывается. Пока копии есть и там и там (шаги Э0–Э2), они обязаны быть равны.
После удаления из основного репо (Э3) запускать с `--posle`: расхождений и «только в основном» быть не должно, «только в закрытом» — ожидаемо.

Запуск:
  python3 tools/ops/privatnaya_sverka.py --private <папка закрытого репо или рабочей копии> [--repo ~/igor/remlab] [--rev origin/main] [--prefix <путь> ...] [--posle]
Что сверяем по умолчанию (первая волна Z118): tools/floorplan/prompty/ и tools/floorplan/labels_try/PRAVILA-*.
Код: 0 — всё сходится и сверено не меньше одного файла; 1 — есть расхождения или нечего сверять; 2 — ошибка запуска."""
import argparse
import hashlib
import os
import subprocess
import sys

PREFIXES = ['tools/floorplan/prompty/', 'tools/floorplan/labels_try/PRAVILA-']


def git(repo, *args):
    p = subprocess.run(['git', '-C', repo] + list(args), capture_output=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise RuntimeError('git %s: %s' % (' '.join(args[:2]), p.stderr.decode('utf-8', 'replace').strip()[:200]))
    return p.stdout


def v_osnovnom(repo, rev, prefixes):
    """{путь: sha256} файлов основного репо на rev по префиксам."""
    names = git(repo, '-c', 'core.quotepath=off', 'ls-tree', '-r', '--name-only', rev).decode('utf-8').splitlines()
    return {n: hashlib.sha256(git(repo, 'show', '%s:%s' % (rev, n))).hexdigest() for n in names if any(n.startswith(p) for p in prefixes)}


def v_zakrytom(root, prefixes):
    """{путь: sha256} файлов закрытой папки по тем же префиксам (пути внутри те же, что в репо)."""
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != '.git']
        for f in files:
            full = os.path.join(d, f)
            rel = os.path.relpath(full, root).replace(os.sep, '/')
            if any(rel.startswith(p) for p in prefixes):
                with open(full, 'rb') as fh:
                    out[rel] = hashlib.sha256(fh.read()).hexdigest()
    return out


def sverit(osn, zakr):
    both = sorted(set(osn) & set(zakr))
    return {'ravny': [p for p in both if osn[p] == zakr[p]], 'raznye': [p for p in both if osn[p] != zakr[p]],
            'tolko_osn': sorted(set(osn) - set(zakr)), 'tolko_zakr': sorted(set(zakr) - set(osn))}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--private', required=True, help='папка закрытого репо или рабочей копии (те же пути, что в основном)')
    ap.add_argument('--repo', default=os.path.expanduser('~/igor/remlab'))
    ap.add_argument('--rev', default='origin/main')
    ap.add_argument('--prefix', action='append', help='префикс пути (можно несколько); по умолчанию — первая волна Z118')
    ap.add_argument('--posle', action='store_true', help='после удаления из основного репо: «только в закрытом» — норма')
    a = ap.parse_args()
    prefixes = a.prefix or PREFIXES
    root = os.path.abspath(os.path.expanduser(a.private))
    if not os.path.isdir(root):
        print('ОШИБКА · нет папки закрытого репо: %s' % root)
        return 2
    try:
        osn = v_osnovnom(os.path.expanduser(a.repo), a.rev, prefixes)
    except RuntimeError as e:
        print('ОШИБКА · %s' % e)
        return 2
    r = sverit(osn, v_zakrytom(root, prefixes))
    print('сверка Z118 · основной %s %s ↔ закрытый %s · префиксы %s' % (a.repo, a.rev, root, ', '.join(prefixes)))
    print('равны: %d · разные: %d · только в основном: %d · только в закрытом: %d' % (len(r['ravny']), len(r['raznye']), len(r['tolko_osn']), len(r['tolko_zakr'])))
    for k, t in (('raznye', 'РАЗНЫЕ БАЙТЫ'), ('tolko_osn', 'ТОЛЬКО В ОСНОВНОМ (не скопировано)'), ('tolko_zakr', 'только в закрытом')):
        if r[k] and not (k == 'tolko_zakr' and a.posle):
            for p in r[k][:40]:
                print('  %s: %s' % (t, p))
            if len(r[k]) > 40:
                print('  … и ещё %d' % (len(r[k]) - 40))
    плохо = bool(r['raznye'] or r['tolko_osn'] or (r['tolko_zakr'] and not a.posle))
    if not (r['ravny'] or r['tolko_zakr']):
        print('НЕЧЕГО СВЕРЯТЬ: ни одного файла по префиксам')
        return 1
    print('ИТОГ: %s' % ('РАСХОЖДЕНИЯ' if плохо else 'копии сходятся'))
    return 1 if плохо else 0


if __name__ == '__main__':
    sys.exit(main())
