#!/usr/bin/env python3
"""Сверка ПРАВИЛ снимка кода с main (T-20261219-staryj-snimok, TG 8103: проба балкона шла из старого снимка с порогом недели 60 % вместо принятого 97 %).

Снимок может быть цел (SHA256SUMS сошёлся), но держать старые значения правил. По умолчанию ВСЕ правила снимка обязаны совпадать с main:
  • JSON-файлы правил по образцам из `tools/floorplan/snimok_pravila.json` (rules/*.json, *_rules.json, sroki.json …);
  • числа и строки-константы (WEEK_STOP и др.) в файлах, названных там же (opus_agent.py, uchetki.py).
Исключение — только явной строкой в `isklyucheniya` с причиной (снимок нарочно старше: промпты, код чтения). Сверяются файлы, которые ЕСТЬ в снимке и в main
по одному пути; файла нет в снимке или нет в main — не расхождение. Читает только чтение: main берётся из git (`git show <ref>:<путь>`), в снимок ничего не пишется.

    python3 tools/ops/snimok_pravila.py <папка-снимка> [--ref origin/main] [--otstavanie "TG 1234: причина"] [--json]
Выход: 0 — сошлось; 1 — расходится (строки «что в снимке, что в main» и готовая команда пересборки); 2 — не сверено (нет снимка, main не читается).
Осознанное отставание — флагом `--otstavanie` или env `SNIMOK_OTSTAVANIE`: «TG <номер>: причина» (слово владельца); расхождения тогда печатаются, но rc 0."""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SPISOK = REPO / 'tools' / 'floorplan' / 'snimok_pravila.json'
OTSTAVANIE_RX = re.compile(r'^TG\s+\d+\s*:\s*\S.{3,}$')
KOMANDA = 'python3 -I tools/ops/make_snapshot_sha.py <SHA main> <новая-папка> --ne-dlya-vklyucheniya  (сборка снимка из репо; включение — tools/ops/zhivoy_set.py)'


class NeSvereno(Exception):
    pass


def zagruzit_spisok(path: Path = SPISOK) -> dict:
    d = json.loads(Path(path).read_text(encoding='utf-8'))
    for x in d.get('isklyucheniya', []):
        if not x.get('put') or not str(x.get('prichina', '')).strip():
            raise NeSvereno('в %s исключение без пути или причины: %r' % (Path(path).name, x))
    return d


def chitat_main_git(ref: str, repo: Path = REPO):
    """→ функция путь → bytes | None (файла нет в main). Ref проверяется при ПЕРВОМ чтении (нечего сверять — git не нужен); не читается — NeSvereno."""
    sostoyanie = {'ok': False}

    def chitat(put: str):
        if not sostoyanie['ok']:
            r = subprocess.run(['git', '-C', str(repo), 'rev-parse', '--verify', '--quiet', ref + '^{commit}'], capture_output=True, text=True)
            if r.returncode != 0:
                raise NeSvereno('в репозитории %s нет %s: сверять не с чем (git fetch)' % (repo, ref))
            sostoyanie['ok'] = True
        p = subprocess.run(['git', '-C', str(repo), 'show', '%s:%s' % (ref, put)], capture_output=True)
        return p.stdout if p.returncode == 0 else None
    return chitat


def konstanty(src: str) -> dict:
    """Верхнеуровневые `ИМЯ = <литерал>` с именем из заглавных; не литерал (вызов, выражение) пропускается."""
    out = {}
    for n in ast.parse(src).body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and re.fullmatch(r'[A-Z][A-Z0-9_]+', n.targets[0].id):
            try:
                out[n.targets[0].id] = ast.literal_eval(n.value)
            except (ValueError, SyntaxError):
                continue
    return out


def _json_ravny(a: bytes, b: bytes) -> bool:
    try:
        return json.loads(a) == json.loads(b)
    except ValueError:
        return a == b


def proverit(snap, chitat, spisok: dict | None = None) -> dict:
    """→ {'ok', 'rashozhdeniya': [строки], 'sveren': число файлов, 'propushcheno': [(путь, причина)]}. Не бросает на отсутствующем файле; снимка нет — NeSvereno."""
    snap = Path(snap)
    if not snap.is_dir():
        raise NeSvereno('снимок %s не найден' % snap)
    spisok = spisok or zagruzit_spisok()
    iskl = {x['put']: x['prichina'] for x in spisok.get('isklyucheniya', [])}
    r = {'ok': True, 'rashozhdeniya': [], 'sveren': 0, 'propushcheno': []}
    puti: dict[str, str] = {}
    for obrazec in spisok['pravila_json']:
        for p in sorted(snap.glob(obrazec)):
            if p.is_file():
                puti[p.relative_to(snap).as_posix()] = 'json'
    for f in spisok['konstanty_v']:
        if (snap / f).is_file():
            puti.setdefault(f, 'py')
    for put, vid in sorted(puti.items()):
        if put in iskl:
            r['propushcheno'].append((put, iskl[put]))
            continue
        main = chitat(put)
        if main is None:
            continue
        mine = (snap / put).read_bytes()
        r['sveren'] += 1
        if vid == 'json':
            if not _json_ravny(mine, main):
                r['rashozhdeniya'].append('%s: файл правил в снимке не такой, как в main' % put)
            continue
        a, b = konstanty(mine.decode('utf-8')), konstanty(main.decode('utf-8'))
        for k in sorted(set(a) | set(b)):
            if a.get(k, '<нет>') != b.get(k, '<нет>'):
                r['rashozhdeniya'].append('%s: %s — в снимке %r, в main %r' % (put, k, a.get(k, '<нет>'), b.get(k, '<нет>')))
    r['ok'] = not r['rashozhdeniya']
    return r


def otstavanie(arg: str | None = None, env=None) -> str | None:
    s = (arg if arg is not None else (os.environ if env is None else env).get('SNIMOK_OTSTAVANIE') or '').strip()
    return s if OTSTAVANIE_RX.match(s) else None


def tekst_otkaza(name: str, r: dict, ref: str) -> str:
    return ('снимок %s держит правила не такие, как в %s: %s. Пересобрать снимок из main: %s. '
            'Осознанное отставание — только со словом владельца: SNIMOK_OTSTAVANIE="TG <номер>: причина"'
            % (name, ref, '; '.join(r['rashozhdeniya'][:6]) + (' …(+%d)' % (len(r['rashozhdeniya']) - 6) if len(r['rashozhdeniya']) > 6 else ''), KOMANDA))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='сверка правил снимка кода с main')
    ap.add_argument('snap', help='папка снимка')
    ap.add_argument('--ref', default=os.environ.get('SNIMOK_PRAVILA_REF') or 'origin/main')
    ap.add_argument('--otstavanie', help='«TG <номер>: причина» — осознанное отставание (слово владельца)')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    try:
        r = proverit(a.snap, chitat_main_git(a.ref))
    except (NeSvereno, OSError, ValueError, SyntaxError) as e:
        print('❗ правила снимка не сверены: %s' % e)
        return 2
    otst = otstavanie(a.otstavanie)
    if a.json:
        print(json.dumps({**r, 'otstavanie': otst}, ensure_ascii=False))
    elif r['ok']:
        print('правила снимка %s совпадают с %s: сверено %d файлов, исключений %d' % (Path(a.snap).name, a.ref, r['sveren'], len(r['propushcheno'])))
    else:
        print('❗ снимок %s держит правила не такие, как в %s (%d расхождений):' % (Path(a.snap).name, a.ref, len(r['rashozhdeniya'])))
        for s in r['rashozhdeniya']:
            print('  - ' + s)
        print('Пересобрать снимок из main: %s.\nОсознанное отставание — только со словом владельца: SNIMOK_OTSTAVANIE="TG <номер>: причина".' % KOMANDA)
        if otst:
            print('допущено отставанием: %s' % otst)
    return 0 if (r['ok'] or otst) else 1


if __name__ == '__main__':
    sys.exit(main())
