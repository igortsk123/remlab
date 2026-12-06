#!/usr/bin/env python3
"""T-20261206-19 (уборка /try, Astra otvet-1 § 1 Г): паспорт задания — «на каком коде и на каких правилах прошло это задание».

`<opus>/pasport.json` пишется рядом с итогом после установки результата полного пути (`try_polnyj.step`). ТОЛЬКО ЗАПИСЬ: ни один шаг по паспорту ничего не решает.
Что в нём:
  • `start`  — когда и где снят код/правила (`snyat_start`: в начале полного пути задания, не при записи); `kod_pri_zapisi` и `sdvig` — сверка при записи: сдвинули ли рабочую копию за время задания;
  • `kod`    — (на старте) SHA HEAD рабочей копии, из которой запущен этот код (`git rev-parse HEAD` в корне репо файла), ветка, «грязная ли» (`git status --porcelain -- tools/`:
               есть незакоммиченные или новые файлы в `tools/`) и первые имена таких файлов; нет git/репо — поля `None` и причина в `oshibka`;
  • `prompt` — снимок чтения (ZHIVOY): папка, имя, `sums_sha` (хеш SHA256SUMS снимка) и sha256 самого текста промпта `docs/PROMPT.md` снимка (его нет — `None`);
  • `pravila` — (на старте) хеш эффективных правил — маски `PRAVILA_MASKI` (rules/*.json, etazhi/*.json вкл. zamena.json, floorplan/*.json, scout/rules/try-*.json и ещё три); что не входит — там же в комментарии;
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
# Какие файлы настроек входят в хеш (Astra otvet-9: раньше не было etazhi/zamena.json и ещё десятка). Маски — от корня репо; файла нет — просто не входит (в `fajly` его не будет).
PRAVILA_MASKI = (
    'tools/floorplan/etazhi/rules/*.json',          # пороги и выключатели шагов (podtyazhka, steny, nomera, …)
    'tools/floorplan/etazhi/*.json',                # настройки модулей рядом с кодом: zamena.json (ворота замены), storozh_rules.json, proemy_lista.json, dveri_min.json, okna_balkona.json, …
    'tools/floorplan/*.json',                       # правила уровнем выше: try_scale_rules, try_sverka_rules, uvelich_rules, komnaty_rules, …
    'tools/scout/rules/try-*.json',                 # try-vtoroj-prohod, try-effort-…, try-pripiska, try-po-mestu, try-proverka-gpt, try-ramka
    'tools/scout/rules/okno-lodzhiya.json',
    'tools/scout/rules/rule-registry.json',
    'tools/scout/rules/etazhi-spalni.json',
)
# НЕ входит в хеш (честно): остальные tools/scout/rules/*.json (их /try не читает, кроме перечисленных), переменные окружения (`SB_RULES` подменяет storozh_rules.json),
# числа, зашитые в код (их держит SHA кода), `ZHIVOY` и сам снимок чтения (они в `prompt`).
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
    paths = sorted({p for maska in PRAVILA_MASKI for p in repo.glob(maska) if p.is_file()})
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


def snyat_start(repo: Path | None = None, gde: str = 'start') -> dict:
    """Снимок «на старте задания»: SHA HEAD, грязная ли, хеш правил и время — ДО долгой работы (агент и сторож идут десятки минут, за это время рабочую копию могут сдвинуть).
    Звать как можно раньше (`try_polnyj.step` — в самом начале; хук в начале процесса задания — дело try_etazhi, не этого модуля). Ничего не бросает. `gde` — где снято (в паспорт)."""
    repo = Path(repo or REPO)
    oshibki: list = []
    return {'kogda': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'gde': gde, 'kod': kod(repo, oshibki), 'pravila': pravila(repo, oshibki), 'oshibki': oshibki}


def sobrat(snap: dict | None = None, sheet=None, repo: Path | None = None, start: dict | None = None) -> dict:
    """`start` — снимок со старта (`snyat_start`): код и правила берутся из него, а при записи только сверяются (`kod_pri_zapisi`, `sdvig`). Не передан — снимаем сейчас и пишем `start.gde='pri-zapisi'`."""
    repo = Path(repo or REPO)
    oshibki: list = []
    if start is None:
        start = snyat_start(repo, gde='pri-zapisi')
    oshibki += start.get('oshibki', [])
    sejchas = kod(repo, oshibki)
    pr_sejchas = pravila(repo, oshibki)
    return {
        'versiya': VERSIYA,
        'kogda': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'start': {'kogda': start.get('kogda'), 'gde': start.get('gde')},
        'kod': start['kod'],
        'prompt': prompt(snap, oshibki),
        'pravila': start['pravila'],
        'kod_pri_zapisi': {'sha': sejchas.get('sha'), 'gryaznaya': sejchas.get('gryaznaya')},
        'sdvig': (sejchas.get('sha') != start['kod'].get('sha') or sejchas.get('gryaznaya') != start['kod'].get('gryaznaya') or pr_sejchas.get('hesh') != start['pravila'].get('hesh')),
        'vhod': vhod(sheet, oshibki),
        'oshibki': oshibki,
    }


def zapisat(opus, snap: dict | None = None, sheet=None, repo: Path | None = None, start: dict | None = None) -> dict:
    """Собрать паспорт и положить `<opus>/pasport.json` (временный файл рядом + `os.replace`). → паспорт. Ничего решать по нему нельзя."""
    p = sobrat(snap, sheet, repo, start)
    dst = Path(opus) / PASPORT
    tmp = dst.with_name(f'.{PASPORT}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(p, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    os.replace(tmp, dst)
    return p
