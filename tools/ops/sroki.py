#!/usr/bin/env python3
"""Сроки слоёв /try и допустимые значения TRIAL_* — сверка (T-20261130-r2-uchet-pravil-try; совет 122 § 4.3, § 4.4).

ЗАЧЕМ. Сроки слоёв (агент 600, этажи 2400, задание 900, сверка 600; срок улучшателя 180 убран 17.12.2026) лежали в четырёх файлах, и ни один тест не проверял их порядок:
поднять срок агента выше срока задания — и срок агента не наступит никогда. Неверное значение переменной окружения прода (`TRIAL_AGENT_EFFORT=maks`)
тесты не видят, а снимок на нём откажет на КАЖДОМ задании. Здесь — один файл `tools/floorplan/sroki.json` и проверки:
  • `kod_sverka` — копия срока в sroki.json = число в коде (ссылка `файл:ИМЯ` или `файл:Класс.поле`);
  • `env_v_kode` — каждое TRIAL_*, которое читает Python /try (tools/floorplan/*.py, etazhi/*.py), описано в sroki.json, и наоборот;
  • `poryadok` — порядок слоёв на действующих значениях (переменная окружения главнее числа из файла);
  • `env_proverka` — значения TRIAL_* окружения по списку допустимых (секреты не печатаются).
Стандартная библиотека. Отдельно не зовётся: обход и старт воркера — `tools/ops/snimok_dogovor.py --env` (там же код выхода)."""
from __future__ import annotations

import ast
import glob
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SROKI = os.path.join(ROOT, 'tools', 'floorplan', 'sroki.json')
ENV_GLOBS = ('tools/floorplan/*.py', 'tools/floorplan/etazhi/*.py')
TIPY = ('odno_iz', 'chislo', 'celoe', 'url', 'put', 'tekst', 'sekret')
ZNAKI = {'<': lambda a, b: a < b, '<=': lambda a, b: a <= b}


def load(path: str = SROKI) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def _num(node):
    try:
        v = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError):
        return None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def kod_znachenie(root: str, ref: str):
    """`путь:ИМЯ` (присваивание на уровне модуля) или `путь:Класс.поле` (значение по умолчанию поля класса) → число | None."""
    path, _, name = ref.rpartition(':')
    try:
        tree = ast.parse(open(os.path.join(root, path), encoding='utf-8').read())
    except (OSError, SyntaxError, ValueError):
        return None
    cls, _, field = name.rpartition('.')
    body = tree.body
    if cls:
        node = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls), None)
        if node is None:
            return None
        body, name = node.body, field
    for n in body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
            return _num(n.value)
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == name and n.value is not None:
            return _num(n.value)
    return None


def kod_sverka(cfg: dict, root: str = ROOT) -> list:
    """→ [ошибка]: число срока в sroki.json ≠ числу в коде, или ссылка не находит число."""
    out = []
    for k, s in (cfg.get('sroki') or {}).items():
        v = kod_znachenie(root, s.get('kod') or '')
        if v is None:
            out.append('срок %s: в коде не найдено число по ссылке %s' % (k, s.get('kod')))
        elif float(v) != float(s.get('s')):
            out.append('срок %s: в sroki.json %s с, в коде (%s) %s с — копия разошлась с кодом' % (k, s.get('s'), s.get('kod'), v))
    return out


def env_v_kode(root: str = ROOT) -> dict:
    """{TRIAL_*: ['файл:строка', …]} — имена, которые читает Python /try: первый строковый аргумент вызова (`env.get('TRIAL_X')`, `f('TRIAL_X', 1.0)`) или ключ `environ['TRIAL_X']`. Тесты не в счёт."""
    out = {}
    for pat in ENV_GLOBS:
        for f in sorted(glob.glob(os.path.join(root, pat))):
            if os.path.basename(f).startswith('test'):
                continue
            try:
                tree = ast.parse(open(f, encoding='utf-8').read())
            except (OSError, SyntaxError, ValueError):
                continue
            rel = os.path.relpath(f, root).replace(os.sep, '/')
            for n in ast.walk(tree):
                k = None
                if isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                    k = n.args[0].value
                elif isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and isinstance(n.slice.value, str):
                    k = n.slice.value
                if k and re.fullmatch(r'TRIAL_[A-Z0-9_]+', k):
                    out.setdefault(k, []).append('%s:%d' % (rel, n.lineno))
    return out


def env_spisok_sverka(cfg: dict, root: str = ROOT) -> list:
    """Код читает TRIAL_*, которого нет в sroki.json (новая переменная без допустимых значений), или в sroki.json имя, которого код не читает (устарело)."""
    kod = env_v_kode(root)
    opis = cfg.get('env') or {}
    out = ['код читает %s (%s), а в sroki.json её нет — впиши тип и допустимые значения' % (k, ', '.join(v[:3])) for k, v in sorted(kod.items()) if k not in opis]
    out += ['в sroki.json %s, а код /try её не читает — убери строку' % k for k in sorted(opis) if k not in kod]
    for k, d in sorted(opis.items()):
        if not isinstance(d, dict) or d.get('tip') not in TIPY:
            out.append('%s: tip не из %s' % (k, ', '.join(TIPY)))
        elif d['tip'] == 'odno_iz' and not d.get('znacheniya'):
            out.append('%s: odno_iz без списка znacheniya' % k)
    for k, s in (cfg.get('sroki') or {}).items():
        if s.get('env') and s['env'] not in opis:
            out.append('срок %s: переменная %s не описана в env' % (k, s['env']))
    return out


def _chislo(v: str):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def znachenie_ok(spec: dict, v: str) -> str | None:
    """Пустое значение — не задано (действует умолчание кода): ок. → None (ок) или причина."""
    if v is None or v == '':
        return None
    t = spec.get('tip')
    if t == 'odno_iz':
        return None if v in spec['znacheniya'] else 'не из %s' % '|'.join(spec['znacheniya'])
    if t in ('chislo', 'celoe'):
        x = _chislo(v)
        if x is None or (t == 'celoe' and not re.fullmatch(r'-?\d+', v.strip())):
            return 'не %s' % ('целое' if t == 'celoe' else 'число')
        if 'min' in spec and x < spec['min']:
            return 'меньше %s' % spec['min']
        if 'max' in spec and x > spec['max']:
            return 'больше %s' % spec['max']
        return None
    if t == 'url':
        return None if v.startswith('https://') else 'не https://'
    return None


def deistvuyushchie(cfg: dict, env: dict) -> dict:
    """Действующие сроки: переменная окружения (если задана и число > 0) главнее числа из файла — как в коде."""
    out = {}
    for k, s in (cfg.get('sroki') or {}).items():
        v = _chislo(env.get(s['env'])) if s.get('env') and env.get(s['env']) else None
        out[k] = v if (v is not None and v > 0) else float(s['s'])
    return out


def poryadok(cfg: dict, env: dict | None = None) -> list:
    """→ [ошибка] порядка слоёв (sroki.json → poryadok) на действующих значениях."""
    d = deistvuyushchie(cfg, env or {})
    out = []
    for p in cfg.get('poryadok') or []:
        try:
            a = sum(d[x] for x in p['levo'])
            b = sum(d[x] for x in p['pravo'])
            ok = ZNAKI[p['znak']](a, b)
        except KeyError as e:
            out.append('порядок %s: нет срока или знака %s' % (p, e))
            continue
        if not ok:
            out.append('порядок сроков нарушен: %s = %g %s %s = %g — неверно (%s)' % ('+'.join(p['levo']), a, p['znak'], '+'.join(p['pravo']), b, p.get('pochemu', '')))
    return out


def env_proverka(cfg: dict, env: dict) -> tuple:
    """→ (ошибки, заметки). Ошибка — значение TRIAL_* из списка sroki.json не допустимо; заметка — TRIAL_* окружения, которого в списке нет (сайтовые и прочие — не ошибка)."""
    opis = cfg.get('env') or {}
    errs, notes = [], []
    for k in sorted(x for x in env if x.startswith('TRIAL_')):
        spec = opis.get(k)
        if spec is None:
            notes.append('%s — нет в sroki.json (не про воркер /try?)' % k)
            continue
        why = znachenie_ok(spec, env[k])
        if why:
            shown = '***' if spec.get('tip') == 'sekret' else repr(env[k])
            errs.append('%s=%s: %s — %s' % (k, shown, why, spec.get('chto', '')))
    return errs + poryadok(cfg, env), notes
