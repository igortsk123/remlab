#!/usr/bin/env python3
"""T-20261206-19 (уборка /try, Astra otvet-1 § 1 Г): паспорт задания — «на каком коде и на каких правилах прошло это задание».

`<opus>/pasport.json` пишется рядом с итогом после установки результата полного пути (`try_polnyj.step`). ТОЛЬКО ЗАПИСЬ: ни один шаг по паспорту ничего не решает.
Что в нём:
  • `kod`    — SHA HEAD рабочей копии, из которой запущен этот код (`git rev-parse HEAD` в корне репо файла), ветка, «грязная ли» (`git status --porcelain -- tools/`:
               есть незакоммиченные или новые файлы в `tools/`) и первые имена таких файлов; нет git/репо — поля `None` и причина в `oshibka`;
  • `prompt` — снимок чтения (ZHIVOY): папка, имя, `sums_sha` (хеш SHA256SUMS снимка) и sha256 самого текста промпта `docs/PROMPT.md` снимка (его нет — `None`);
  • `pravila` — хеш эффективных правил: `tools/floorplan/etazhi/rules/*.json` + `tools/scout/rules/try-vtoroj-prohod.json` (хеш по именам и содержимому, и по файлу);
  • `vhod`   — sha256 и размер входной картинки (листа задания).
Сбор паспорта ничего не бросает: что не удалось прочитать — `None` + строка в `oshibki`; сама запись — временный файл рядом и один `os.replace`."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

PASPORT = 'pasport.json'
VERSIYA = 1
REPO = Path(__file__).resolve().parents[3]                      # <репо>/tools/floorplan/etazhi/<этот файл>
PRAVILA_DIR = ('tools', 'floorplan', 'etazhi', 'rules')
PRAVILA_EXTRA = (('tools', 'scout', 'rules', 'try-vtoroj-prohod.json'),)
PROMPT_V_SNIMKE = ('planwalk-src', 'repo', 'docs', 'PROMPT.md')
GIT_TIMEOUT_S = 15
IZMENENO_MAX = 20                                               # сколько имён изменённых файлов класть в паспорт


def sha_faila(p) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def _git(repo: Path, *args: str) -> str:
    """Вывод git в `repo` (строка без хвостового перевода) или исключение — вызывающий превращает его в `oshibki`."""
    env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0', 'GIT_TERMINAL_PROMPT': '0', 'LC_ALL': 'C'}           # status не пишет index.lock (воркер читает рабочую копию, не чинит её)
    r = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, timeout=GIT_TIMEOUT_S, env=env)
    if r.returncode != 0:
        raise RuntimeError(f'git {args[0]}: rc={r.returncode} {r.stderr.strip()[:200]}')
    return r.stdout.rstrip('\n')


def kod(repo: Path, oshibki: list) -> dict:
    out = {'repo': str(repo), 'sha': None, 'vetka': None, 'gryaznaya': None, 'izmeneno_chislo': None, 'izmeneno': []}
    try:
        out['sha'] = _git(repo, 'rev-parse', 'HEAD')
    except Exception as e:  # noqa: BLE001 — паспорт ничего не ломает
        oshibki.append(f'kod.sha: {type(e).__name__}: {e}')
        return out
    try:
        out['vetka'] = _git(repo, 'rev-parse', '--abbrev-ref', 'HEAD')
    except Exception as e:  # noqa: BLE001
        oshibki.append(f'kod.vetka: {type(e).__name__}: {e}')
    try:
        st = [ln for ln in _git(repo, 'status', '--porcelain', '--', 'tools/').split('\n') if ln.strip()]
        out['gryaznaya'] = bool(st)
        out['izmeneno_chislo'] = len(st)
        out['izmeneno'] = [ln[3:] for ln in st[:IZMENENO_MAX]]
    except Exception as e:  # noqa: BLE001
        oshibki.append(f'kod.gryaznaya: {type(e).__name__}: {e}')
    return out


def pravila(repo: Path, oshibki: list) -> dict:
    """Хеш правил: sha256 от строк «относительный путь + sha256 файла» в порядке путей; по файлам — словарь."""
    paths = sorted((repo.joinpath(*PRAVILA_DIR)).glob('*.json')) if repo.joinpath(*PRAVILA_DIR).is_dir() else []
    paths += [repo.joinpath(*p) for p in PRAVILA_EXTRA]
    fajly, bad = {}, False
    for p in paths:
        rel = p.relative_to(repo).as_posix()
        try:
            fajly[rel] = sha_faila(p)
        except OSError as e:
            fajly[rel] = None
            bad = True
            oshibki.append(f'pravila.{rel}: {type(e).__name__}: {e}')
    h = hashlib.sha256()
    for rel in sorted(fajly):
        h.update(f'{rel}\t{fajly[rel]}\n'.encode('utf-8'))
    return {'hesh': None if bad or not fajly else h.hexdigest(), 'chislo': len(fajly), 'fajly': fajly}


def prompt(snap: dict | None, oshibki: list) -> dict:
    """Снимок чтения (то, что указывал ZHIVOY к началу задания): `snap` — словарь из `try_etazhi.Ctx.snap` (`dir`, `name`, `sums_sha`)."""
    snap = snap or {}
    out = {'snimok': snap.get('name'), 'papka': snap.get('dir'), 'sums_sha': snap.get('sums_sha'), 'prompt_sha': None}
    if not snap.get('dir'):
        oshibki.append('prompt: нет папки снимка')
        return out
    p = Path(snap['dir']).joinpath(*PROMPT_V_SNIMKE)
    try:
        out['prompt_sha'] = sha_faila(p)
    except OSError as e:
        oshibki.append(f'prompt.PROMPT.md: {type(e).__name__}: {e}')
    return out


def vhod(sheet, oshibki: list) -> dict:
    out = {'fajl': None, 'sha256': None, 'bajt': None}
    if not sheet:
        oshibki.append('vhod: нет пути картинки')
        return out
    p = Path(sheet)
    out['fajl'] = p.name
    try:
        out['sha256'] = sha_faila(p)
        out['bajt'] = p.stat().st_size
    except OSError as e:
        oshibki.append(f'vhod: {type(e).__name__}: {e}')
    return out


def sobrat(snap: dict | None = None, sheet=None, repo: Path | None = None) -> dict:
    repo = Path(repo or REPO)
    oshibki: list = []
    return {
        'versiya': VERSIYA,
        'kogda': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'kod': kod(repo, oshibki),
        'prompt': prompt(snap, oshibki),
        'pravila': pravila(repo, oshibki),
        'vhod': vhod(sheet, oshibki),
        'oshibki': oshibki,
    }


def zapisat(opus, snap: dict | None = None, sheet=None, repo: Path | None = None) -> dict:
    """Собрать паспорт и положить `<opus>/pasport.json` (временный файл рядом + `os.replace`). → паспорт. Ничего решать по нему нельзя."""
    p = sobrat(snap, sheet, repo)
    dst = Path(opus) / PASPORT
    tmp = dst.with_name(f'.{PASPORT}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(p, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    os.replace(tmp, dst)
    return p
