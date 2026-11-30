#!/usr/bin/env python3
"""Договор «репо ↔ снимок рисующего» и настройки воркера /try — проверка (T-20261130-r2-uchet-pravil-try; совет 122 § 4.1, § 4.3, § 4.4).

ЗАЧЕМ. Снимок кода чтения (`ZHIVOY` → `versii-kandidat/…`) лежит вне репо, CI его не видит. Репо передаёт ему ключи раннера, переменные окружения,
ключи `listing.json` и ждёт от него файлы ответа. Разошлось — каждое задание падает (новый ключ, которого снимок не знает) или молча теряет данные
(флаг K of N вкл, а раннер не читает `kvartira_kn`). Договор записан в `tools/floorplan/snimok_dogovor.json`; здесь — проверка обеих сторон:
  • РЕПО (`proverka_repo`): ключи `--…` и переменные окружения, которые код try_etazhi передаёт скрипту, = договору; ключи listing.json пишет код репо;
    имена файлов ответа код репо читает. Новый ключ в коде без строки в договоре — ошибка (тест CI tools/ops/tests/test_snimok_dogovor.py);
  • СНИМОК (`proverka_snimka`): скрипты есть; каждый ключ договора объявлен в argparse скрипта (а значение из `choices`, если задано); переменные
    окружения скрипт читает; `addendum` раннера читает ключи listing.json (ключ с `esli_flag` — только при включённом флаге: обобщение kn_flag_check);
    файлы ответа пишет снимок; допустимые значения env (sroki.json) снимок принимает (`EFFORTS` у opus_agent);
  • НАСТРОЙКИ (`--env`, `--systemd`): значения TRIAL_* по списку допустимых и порядок сроков слоёв (tools/ops/sroki.py; секреты не печатаются).
Код выхода: 0 — сходится; 1 — РАСХОЖДЕНИЕ (воркеру не брать задания, обходу — тревога); 2 — не прочитано (снимок, указатель, файл договора — тоже тревога).
Стандартная библиотека; снимок только читается (разбор ast, ничего не исполняется).

  python3 tools/ops/snimok_dogovor.py                       # снимок по ZHIVOY (или TRIAL_ETAZHI_ZHIVOY) + сторона репо
  python3 tools/ops/snimok_dogovor.py --snap <папка снимка> # другой снимок (кандидат перед переключением ZHIVOY)
  python3 tools/ops/snimok_dogovor.py --env                 # + TRIAL_* текущего окружения — строка для старта воркера (ExecStartPre)
  python3 tools/ops/snimok_dogovor.py --systemd remlab-trial-worker.service   # + TRIAL_* из Environment= юнита и drop-in'ов — строка обхода
  python3 tools/ops/snimok_dogovor.py --repo                # только сторона репо (без снимка)"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DOGOVOR = os.path.join(ROOT, 'tools', 'floorplan', 'snimok_dogovor.json')
sys.path.insert(0, HERE)
import sroki as SR  # noqa: E402

KEY_RE = re.compile(r'^--[a-z0-9][a-z0-9-]*$')


def _tree(path: str):
    try:
        with open(path, encoding='utf-8') as f:
            return ast.parse(f.read())
    except (OSError, SyntaxError, ValueError):
        return None


def _func(tree, name: str):
    return next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name), None) if tree else None


def _strs(node) -> set:
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def flag_vkl(root: str, ref: str) -> bool | None:
    """`файл.json#a.b` → True только при литерале true (как try_pripiska.vklyucheno); файл не прочитан — None."""
    f, _, key = ref.partition('#')
    try:
        with open(os.path.join(root, f), encoding='utf-8') as fh:
            cur = json.load(fh)
    except (OSError, ValueError):
        return None
    for k in [x for x in key.split('.') if x]:
        if not isinstance(cur, dict):
            return False
        cur = cur.get(k)
    return cur is True


# ── сторона репо ──────────────────────────────────────────────────────────────────────────────────

def repo_vyzov(root: str, ref: str) -> tuple:
    """`путь:функция` → (ключи `--…` в теле функции, имена переменных окружения в вызовах `_env(ctx, ИМЯ=…)`) | (None, None)."""
    path, _, fn = ref.rpartition(':')
    node = _func(_tree(os.path.join(root, path)), fn)
    if node is None:
        return None, None
    keys = {s for s in _strs(node) if KEY_RE.match(s)}
    env = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == '_env':
            env.update(k.arg for k in n.keywords if k.arg)
    return keys, env


def proverka_repo(dog: dict, root: str = ROOT) -> list:
    out = []
    for skr, d in (dog.get('skripty') or {}).items():
        keys, env = repo_vyzov(root, d.get('repo_vyzov') or '')
        if keys is None:
            out.append('репо: функция %s не найдена (договор %s)' % (d.get('repo_vyzov'), skr))
            continue
        for k in sorted(keys - set(d.get('klyuchi') or [])):
            out.append('репо: %s передаёт %s ключ %s, которого нет в договоре — впиши в snimok_dogovor.json (и проверь, что снимок его знает)' % (d['repo_vyzov'], skr, k))
        for k in sorted(set(d.get('klyuchi') or []) - keys):
            out.append('репо: в договоре %s ключ %s, а %s его не передаёт — убери из договора' % (skr, k, d['repo_vyzov']))
        if env != set(d.get('env') or []):
            out.append('репо: %s передаёт %s переменные %s, в договоре %s' % (d['repo_vyzov'], skr, sorted(env), sorted(d.get('env') or [])))
    for x in dog.get('listing') or []:
        t = _tree(os.path.join(root, x['pishet']))
        if t is None or not any(x['klyuch'] in s for s in _strs(t)):
            out.append('репо: ключ listing.json %s не найден в %s' % (x['klyuch'], x['pishet']))
    for x in dog.get('otvet') or []:
        t = _tree(os.path.join(root, x['chitaet']))
        if t is None or not any(x['imya'] in s for s in _strs(t)):
            out.append('репо: файл ответа %s не читается в %s — убери из договора или поправь имя' % (x['imya'], x['chitaet']))
    return out


# ── сторона снимка ────────────────────────────────────────────────────────────────────────────────

def snap_dir(dog: dict, zhivoy: str | None = None, snap: str | None = None) -> tuple:
    """→ (папка снимка | None, откуда). Указатель: строка 1 — папка от папки указателя (как try_etazhi.resolve_snapshot)."""
    if snap:
        return os.path.expanduser(snap), 'папка %s' % snap
    zp = os.path.expanduser(zhivoy or os.environ.get(dog.get('zhivoy_env') or '') or dog.get('zhivoy') or '')
    try:
        with open(zp, encoding='utf-8') as f:
            first = f.readline().strip()
    except OSError:
        return None, 'указатель %s не прочитан' % zp
    return (os.path.join(os.path.dirname(zp), first) if first else None), 'указатель %s' % zp


def argparse_klyuchi(tree) -> dict:
    """{'--ключ': choices | None} из вызовов `*.add_argument('--ключ', …)` скрипта."""
    out = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'add_argument':
            names = [a.value for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith('--')]
            ch = next((k.value for k in n.keywords if k.arg == 'choices'), None)
            try:
                ch = ast.literal_eval(ch) if ch is not None else None
            except (ValueError, TypeError, SyntaxError):
                ch = None
            for nm in names:
                out[nm] = ch
    return out


def konst(tree, name: str):
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
            try:
                return ast.literal_eval(n.value)
            except (ValueError, TypeError, SyntaxError):
                return None
    return None


def proverka_snimka(dog: dict, sd: str, root: str = ROOT, sroki_cfg: dict | None = None) -> tuple:
    """→ (ошибки-расхождения, не прочитано). Снимок только читается."""
    errs, unread = [], []
    trees = {}

    def tree(rel):
        if rel not in trees:
            trees[rel] = _tree(os.path.join(sd, rel))
        return trees[rel]
    for skr, d in (dog.get('skripty') or {}).items():
        t = tree(skr)
        if t is None:
            unread.append('в снимке нет %s (или не разбирается)' % skr)
            continue
        ak = argparse_klyuchi(t)
        for k in d.get('klyuchi') or []:
            if k not in ak:
                errs.append('%s снимка не знает ключ %s — каждое задание упадёт на разборе ключей' % (skr, k))
        for k, v in (d.get('znacheniya') or {}).items():
            if ak.get(k) is not None and v not in ak[k]:
                errs.append('%s снимка: %s %s не из choices %s' % (skr, k, v, ak[k]))
        s = _strs(t)
        for e in d.get('env') or []:
            if e not in s:
                errs.append('%s снимка не читает переменную %s — значение от репо не дойдёт' % (skr, e))
    for x in dog.get('listing') or []:
        fl = flag_vkl(root, x['esli_flag']) if x.get('esli_flag') else True
        if fl is None:
            unread.append('флаг %s не прочитан' % x['esli_flag'])
            continue
        if not fl:
            continue                                                       # флаг выкл — ключ снимку не нужен (раннер любой)
        rel, _, fn = x['chitaet'].rpartition(':')
        node = _func(tree(rel), fn)
        if node is None:
            unread.append('в снимке нет функции %s' % x['chitaet'])
        elif not any(x['klyuch'] in s for s in _strs(node)):
            errs.append('%s снимка не читает ключ listing.json %s%s — %s молча не доходит' % (x['chitaet'], x['klyuch'], (' (флаг %s ВКЛ)' % x['esli_flag']) if x.get('esli_flag') else '', x.get('chto', '')))
    for x in dog.get('otvet') or []:
        if not any(tree(p) is not None and any(x['imya'] in s for s in _strs(tree(p))) for p in x['pishet']):
            errs.append('файл ответа %s не пишет ни один из %s снимка — код репо его не дождётся (%s)' % (x['imya'], ', '.join(x['pishet']), x.get('chto', '')))
    for x in dog.get('znacheniya_snimka') or []:
        t = tree(x['fajl'])
        v = konst(t, x['imya']) if t is not None else None
        if v is None:
            unread.append('в снимке не прочитано %s:%s' % (x['fajl'], x['imya']))
            continue
        spec = ((sroki_cfg or {}).get('env') or {}).get(x['env']) or {}
        lishnie = [z for z in spec.get('znacheniya') or [] if z not in v]
        if lishnie:
            errs.append('%s: допустимые в sroki.json %s снимок не принимает (%s:%s = %s)' % (x['env'], lishnie, x['fajl'], x['imya'], list(v)))
    return errs, unread


# ── окружение воркера ─────────────────────────────────────────────────────────────────────────────

def env_iz_systemd(unit: str) -> dict | None:
    """Environment= юнита и его drop-in'ов (`systemctl --user show -p Environment`); EnvironmentFile не раскрывается (файл с секретами не читаем)."""
    try:
        p = subprocess.run(['systemctl', '--user', 'show', unit, '-p', 'Environment', '--value'], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    out = {}
    for tok in shlex.split(p.stdout.strip()):
        k, sep, v = tok.partition('=')
        if sep:
            out[k] = v
    return out


def proverit(root: str = ROOT, dogovor: str = DOGOVOR, zhivoy: str | None = None, snap: str | None = None, env: dict | None = None,
             tolko_repo: bool = False, sroki_path: str | None = None) -> dict:
    res = {'rc': 0, 'oshibki': [], 'ne_prochitano': [], 'zametki': [], 'snimok': None}
    try:
        with open(dogovor, encoding='utf-8') as f:
            dog = json.load(f)
        sroki_cfg = SR.load(sroki_path or os.path.join(root, 'tools', 'floorplan', 'sroki.json'))
    except (OSError, ValueError) as e:
        res['ne_prochitano'].append('договор или sroki.json не прочитан: %s' % e)
        res['rc'] = 2
        return res
    res['oshibki'] += proverka_repo(dog, root)
    if not tolko_repo:
        sd, otkuda = snap_dir(dog, zhivoy, snap)
        res['snimok'] = os.path.basename(sd.rstrip('/')) if sd else None
        if not sd or not os.path.isdir(sd):
            res['ne_prochitano'].append('снимок не найден (%s)' % otkuda)
        else:
            e, u = proverka_snimka(dog, sd, root, sroki_cfg)
            res['oshibki'] += e
            res['ne_prochitano'] += u
    if env is not None:
        e, n = SR.env_proverka(sroki_cfg, env)
        res['oshibki'] += e
        res['zametki'] += n
    res['rc'] = 1 if res['oshibki'] else (2 if res['ne_prochitano'] else 0)
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--root', default=ROOT)
    ap.add_argument('--dogovor', default=None)
    ap.add_argument('--zhivoy', default=None, help='указатель снимка (по умолчанию TRIAL_ETAZHI_ZHIVOY или zhivoy из договора)')
    ap.add_argument('--snap', default=None, help='папка снимка вместо указателя')
    ap.add_argument('--repo', action='store_true', help='только сторона репо')
    ap.add_argument('--env', action='store_true', help='+ TRIAL_* текущего окружения (старт воркера)')
    ap.add_argument('--systemd', default=None, metavar='ЮНИТ', help='+ TRIAL_* из Environment= юнита (обход)')
    ap.add_argument('--json', default='', metavar='ФАЙЛ')
    a = ap.parse_args(argv)
    env = None
    if a.systemd:
        env = env_iz_systemd(a.systemd)
        if env is None:
            print('snimok_dogovor: не прочитано окружение юнита %s' % a.systemd)
            return 2
    elif a.env:
        env = dict(os.environ)
    res = proverit(a.root, a.dogovor or os.path.join(a.root, 'tools', 'floorplan', 'snimok_dogovor.json'), a.zhivoy, a.snap, env, a.repo)
    head = {0: 'сходится', 1: 'РАСХОЖДЕНИЕ', 2: 'не проверено'}[res['rc']]
    print('snimok_dogovor: %s · снимок %s%s' % (head, res['snimok'] or ('—' if a.repo else '?'), ' · окружение проверено' if env is not None else ''))
    for e in res['oshibki']:
        print('  ✗ %s' % e)
    for e in res['ne_prochitano']:
        print('  ? %s' % e)
    for e in res['zametki']:
        print('  · %s' % e)
    print('ИТОГ: rc=%d' % res['rc'])
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    return res['rc']


if __name__ == '__main__':
    sys.exit(main())
