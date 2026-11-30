#!/usr/bin/env python3
"""T-20261130-proverka-gpt (владелец TG 2530–2543, «внедряй на сайт»): проверяльщик ФОРМЫ плана на /try — GPT-6 через Codex.

Зачем. Владелец (TG 2537): «если форма вектора не как на фото, восстановить её точно как на фото, а площади все мы программно подгоним потом». Opus читает лист,
код чистит план (`plan-clean.json`) — дальше сюда: лист и план уходят в GPT-6 (`codex-sol`, шлюз Vercel, платно по токенам), он правит стены, комнаты и проёмы так, чтобы вектор
лёг на фото. Пользователь видит план ПОСЛЕ его правок. Площади проверяльщик НЕ подгоняет (их подгоняет наш код, ADR-0519); сдвигов и других ограничений не вводим («меньше
ограничений» — слово владельца).

Место в цепочке (`try_etazhi.run_job`): агент Opus → полный путь сторожа (`try_polnyj.step`: чистка, наложение, сторож) → ЭТОТ ШАГ → привязка, подгонка, результат.
Что делает `step(ctx)`:
  1. Выключатель `tools/scout/rules/try-proverka-gpt.json#proverka_gpt.enabled` (по умолчанию false). Выкл — шаг ничего не открывает на запись: цепочка побайтно как была.
  2. План Opus после чистки сохраняется: `plan-clean.opus.json`, `guard-opus.json`, `overlay-opus.json` (+ `overlay-opus/`) — файлы не перетираются без копии.
  3. Папка `<opus>/proverka-gpt/`: `list.png` (лист), `plan.json` (без мебели и лестниц), `zadanie.txt` (английское задание + что известно: общая площадь, комнаты ответа Opus,
     подписи читателя). Запуск `codex-sol -c model_reasoning_effort=… -s read-only --skip-git-repo-check --ephemeral -C <папка> -i list.png -o otvet.txt -` (stdin — задание).
     Ключ шлюза читает сам `codex-sol` (мы `.env` не открываем). Сырой ответ — `otvet.txt` (+ `codex.log`).
  4. Разбор: последний блок ```json → verdict (ok | fixed | cannot_check), edits, plan. Сломан — один повтор, снова — отказ (остаётся план Opus).
  5. Проверка схемы (plan.v1: стены, проёмы на существующих стенах, комнаты ≥ 3 точек, числа конечные). Невалидный — остаётся план Opus. Мебель и лестницы возвращаются из плана Opus.
  6. Тот же полный путь (чистка, наложение, сторож) считается и для плана GPT (`try_polnyj`, папка `proverka-gpt/polnyj/`). Сторож — ТОЛЬКО наложение на лист ДО и ПОСЛЕ теми
     же мерками (на_линии + покрыто): стало хуже по сумме больше чем на `dopusk_pp` п.п. (или после — не проверено) → остаётся план Opus, причина в справку.
     Лучше или в допуске → план GPT становится итоговым (`plan-clean.json`, `overlay*`, `guard.json` в `<opus>/`), дальше обычный путь.
  7. Потолок в сутки (`max_v_sutki`, счёт — `proverka-gpt-runs.jsonl` рядом с `etazhi-runs.jsonl`). Расход — токены из журнала codex в справку.
Справка: `<opus>/proverka-gpt/itog.json` и ключ `proverka_gpt` в `guard.json` итога — «правок N, принято/отказ (причина), время, токены». Шаг ничего не бросает наружу: любой сбой
= остаётся план Opus, причина в `itog.json`. Ничего не удаляет. Во время работы стадия задания — `repair` (экран «Проверяем план…»)."""
from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE.parent / 'scout' / 'rules' / 'try-proverka-gpt.json'
TASK_PATH = HERE / 'try_proverka_gpt_task.txt'
DIR = 'proverka-gpt'
ITOG = 'itog.json'
RUNS_FILE = 'proverka-gpt-runs.jsonl'
OPUS_SAVED = ('plan-clean.opus.json', 'guard-opus.json', 'overlay-opus.json')
KEY = 'proverka_gpt'
VERDICTS = ('ok', 'fixed', 'cannot_check')
OPENING_TYPES = ('door', 'window', 'passage')
DEFAULTS = {'enabled': False, 'model_cmd': '/home/pakar/.local/bin/codex-sol', 'effort': 'high', 'timeout_s': 900, 'max_v_sutki': 30, 'dopusk_pp': 2.0, 'povtor': 1}
COORD_MAX = 10000.0                         # метры; всё, что дальше, — мусор (защита от неконечных и взорванных чисел, не правило формы)


def _load(p):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _write(p, text: str) -> None:
    p = Path(p)
    tmp = p.with_name('.' + p.name + '.tmp')
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp, p)


def rules(path=None) -> dict:
    """Правила проверяльщика с умолчаниями. Нет файла / битый → умолчания (выключено)."""
    d = _load(path or RULES_PATH)
    blk = d.get(KEY) if isinstance(d, dict) and isinstance(d.get(KEY), dict) else {}
    r = dict(DEFAULTS)
    for k, v in blk.items():
        if k not in DEFAULTS:
            continue
        d = DEFAULTS[k]
        if isinstance(d, bool):
            ok = isinstance(v, bool)
        elif isinstance(d, (int, float)):
            ok = isinstance(v, (int, float)) and not isinstance(v, bool)
        else:
            ok = isinstance(v, str) and v != ''
        if ok:
            r[k] = v
    return r


def vklyucheno(r: dict | None = None) -> bool:
    return (r or rules()).get('enabled') is True


# ── задание и папка ────────────────────────────────────────────────────────────────────────────────────────────────

def bez_mebeli(plan: dict) -> dict:
    """Копия плана без мебели и лестниц (проверяльщику они не нужны: «Furniture and stairs have been removed»)."""
    p = copy.deepcopy(plan)
    for lv in p.get('levels') or []:
        if isinstance(lv, dict):
            lv.pop('furniture', None)
            lv.pop('stairs', None)
    return p


def izvestno(plan: dict, m2=None, istochnik: str | None = None, labels5: dict | None = None) -> list:
    """Строки «что мы уже знаем» для проверяльщика: общая площадь (объявление/человек), комнаты ответа Opus (id, имя, площадь), подписи читателя листа."""
    out = []
    if isinstance(m2, (int, float)) and not isinstance(m2, bool):
        out.append(f'- Total area of the apartment: {m2:g} m2' + (f' (source: {istochnik})' if istochnik else '') + '.')
    rooms = []
    for lv in plan.get('levels') or []:
        for rm in lv.get('rooms') or []:
            rooms.append(f"{rm.get('id')}: name={rm.get('name')!r}, area={rm.get('area')}")
    if rooms:
        out.append('- Rooms in the input plan (id: printed name and area as read): ' + '; '.join(rooms))
    labs = []
    for lb in (labels5 or {}).get('rooms') or []:
        if isinstance(lb, dict):
            labs.append(f"{lb.get('name') or '-'} / {lb.get('type') or '-'} / printed area {lb.get('area_text') or lb.get('area_m2') or '-'}")
    if labs:
        out.append('- Labels the sheet reader found on the image (name / type / printed area): ' + '; '.join(labs))
    tot = [str(t.get('text')) for t in (labels5 or {}).get('totals') or [] if isinstance(t, dict) and t.get('text')]
    if tot:
        out.append('- Printed totals on the sheet: ' + '; '.join(tot))
    return out


def zadanie(plan: dict, m2=None, istochnik=None, labels5=None) -> str:
    task = TASK_PATH.read_text(encoding='utf-8').strip()
    known = izvestno(plan, m2, istochnik, labels5)
    return task + '\n\n### What we already know (context; use it to understand the plan, do not fit areas)\n' + '\n'.join(known or ['- Nothing beyond the plan itself.']) + '\n'


def sobrat(papka, sheet, plan: dict, m2=None, istochnik=None, labels5=None) -> Path:
    """Папка проверяльщика: list.png, plan.json (без мебели/лестниц), zadanie.txt. → папка."""
    papka = Path(papka)
    papka.mkdir(parents=True, exist_ok=True)
    sheet = Path(sheet)
    dst = papka / 'list.png'
    if sheet.suffix.lower() == '.png':
        shutil.copyfile(sheet, dst)
    else:
        try:
            from PIL import Image
            Image.open(sheet).convert('RGB').save(dst)
        except Exception:  # noqa: BLE001 — нет PIL/не открылся: кладём как есть (codex читает и jpg)
            shutil.copyfile(sheet, dst)
    _write(papka / 'plan.json', json.dumps(bez_mebeli(plan), ensure_ascii=False, indent=1))
    _write(papka / 'zadanie.txt', zadanie(plan, m2, istochnik, labels5))
    return papka


# ── ответ проверяльщика ─────────────────────────────────────────────────────────────────────────────────────────────

def razobrat(text: str) -> tuple[dict | None, str]:
    """Последний блок ```json … ``` → словарь с verdict (ok|fixed|cannot_check), edits (список), plan (словарь). → (ответ, '') или (None, причина)."""
    blocks = re.findall(r'```json\s*(.*?)```', text or '', re.S)
    if not blocks:
        return None, 'в ответе нет блока json'
    try:
        d = json.loads(blocks[-1])
    except ValueError as e:
        return None, f'json не разобран: {str(e)[:80]}'
    if not isinstance(d, dict) or d.get('verdict') not in VERDICTS:
        return None, 'нет verdict ok|fixed|cannot_check'
    if not isinstance(d.get('edits') or [], list):
        return None, 'edits не список'
    if not isinstance(d.get('plan'), dict):
        return None, 'нет plan'
    d['edits'] = d.get('edits') or []
    return d, ''


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) <= COORD_MAX


def _pt(v) -> bool:
    return isinstance(v, (list, tuple)) and len(v) >= 2 and _num(v[0]) and _num(v[1])


def proverit(plan, ishod: dict) -> list:
    """Схема plan.v1 в объёме, нужном дальше (стены, проёмы на существующих стенах, комнаты); те же уровни и единицы, что у входного плана. → список ошибок (пусто — годен)."""
    err = []
    if not isinstance(plan, dict):
        return ['план не словарь']
    if plan.get('units') != ishod.get('units'):
        err.append(f'единицы {plan.get("units")!r} вместо {ishod.get("units")!r}')
    lv_in = [lv.get('id') for lv in ishod.get('levels') or []]
    lv = plan.get('levels')
    if not isinstance(lv, list) or [x.get('id') if isinstance(x, dict) else None for x in lv] != lv_in:
        return err + [f'уровни не те же: {lv_in}']
    for L in lv:
        ws, ops, rms = L.get('walls'), L.get('openings') or [], L.get('rooms') or []
        if not isinstance(ws, list) or not ws:
            err.append(f'{L.get("id")}: нет стен')
            continue
        ids = set()
        for w in ws:
            if not isinstance(w, dict) or not isinstance(w.get('id'), str) or w['id'] in ids:
                err.append(f'{L.get("id")}: стена без id или id повторён ({w.get("id") if isinstance(w, dict) else w})')
                continue
            ids.add(w['id'])
            if not (_pt(w.get('from')) and _pt(w.get('to'))):
                err.append(f'стена {w["id"]}: from/to не пары чисел')
            if 'thickness' in w and not (_num(w['thickness']) and w['thickness'] > 0):
                err.append(f'стена {w["id"]}: толщина не число > 0')
        if not isinstance(ops, list) or not isinstance(rms, list):
            err.append(f'{L.get("id")}: openings/rooms не списки')
            continue
        oids = set()
        for o in ops:
            if not isinstance(o, dict) or not isinstance(o.get('id'), str) or o['id'] in oids:
                err.append(f'{L.get("id")}: проём без id или id повторён')
                continue
            oids.add(o['id'])
            if o.get('wall') not in ids:
                err.append(f'проём {o["id"]}: стены {o.get("wall")!r} нет')
            if o.get('type') not in OPENING_TYPES:
                err.append(f'проём {o["id"]}: тип {o.get("type")!r}')
            if not (_num(o.get('offset')) and _num(o.get('width')) and o['width'] > 0):
                err.append(f'проём {o["id"]}: offset/width')
        rids = set()
        for r in rms:
            if not isinstance(r, dict) or not isinstance(r.get('id'), str) or r['id'] in rids:
                err.append(f'{L.get("id")}: комната без id или id повторён')
                continue
            rids.add(r['id'])
            pg = r.get('polygon')
            if not (isinstance(pg, list) and len(pg) >= 3 and all(_pt(p) for p in pg)):
                err.append(f'комната {r["id"]}: polygon < 3 точек или не числа')
        if not rms:
            err.append(f'{L.get("id")}: нет комнат')
    return err


def soedinit(ishod: dict, gpt: dict) -> dict:
    """План для дальше: копия плана Opus, у каждого уровня стены, проёмы и комнаты — от проверяльщика; мебель, лестницы и прочие поля уровня — от Opus."""
    out = copy.deepcopy(ishod)
    for L, G in zip(out.get('levels') or [], gpt.get('levels') or []):
        for k in ('walls', 'openings', 'rooms'):
            L[k] = copy.deepcopy(G.get(k) or [])
    return out


def pravok(otvet: dict) -> int:
    return len([e for e in otvet.get('edits') or [] if isinstance(e, dict)])


# ── сторож: наложение ДО и ПОСЛЕ ────────────────────────────────────────────────────────────────────────────────────

def mera(ov) -> dict | None:
    """Мерки наложения (`overlay_status.column`): на_линии, покрыто — доли 0…1; лишнее_м, пропущено_м — справкой. Не проверено / нет чисел → None."""
    if not isinstance(ov, dict) or ov.get('overlay_status') in (None, 'не проверено'):
        return None
    a, b = ov.get('на_линии'), ov.get('покрыто')
    if not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        return None
    return {'на_линии': float(a), 'покрыто': float(b), 'лишнее_м': ov.get('лишнее_м'), 'пропущено_м': ov.get('пропущено_м'), 'статус': ov.get('overlay_status')}


def khuzhe(do, posle, dopusk_pp: float = 2.0) -> tuple[bool, str, dict]:
    """Стало ли хуже по сумме (на_линии + покрыто, в процентных пунктах) с допуском. → (хуже, причина, числа). Не проверено «после» — хуже; «до» — сравнить нечем, остаётся Opus."""
    md, mp = mera(do), mera(posle)
    det = {'до': md, 'после': mp, 'допуск_пп': dopusk_pp}
    if mp is None:
        return True, 'после правок GPT наложение не проверено', det
    if md is None:
        return True, 'у плана Opus наложение не проверено — сравнить нечем', det
    d = round(((mp['на_линии'] + mp['покрыто']) - (md['на_линии'] + md['покрыто'])) * 100.0, 2)
    det['дельта_суммы_пп'] = d
    if d < -float(dopusk_pp):
        return True, f'наложение хуже на {-d:g} п.п. по сумме (на_линии {md["на_линии"]:.3f}→{mp["на_линии"]:.3f}, покрыто {md["покрыто"]:.3f}→{mp["покрыто"]:.3f}; допуск {dopusk_pp:g})', det
    return False, f'наложение {"лучше" if d > 0 else "не хуже"} ({d:+g} п.п. по сумме)', det


# ── запуск codex ───────────────────────────────────────────────────────────────────────────────────────────────────

def komanda(r: dict) -> list:
    return [os.path.expanduser(str(r['model_cmd'])), '-c', f'model_reasoning_effort="{r["effort"]}"', '-s', 'read-only', '--skip-git-repo-check', '--ephemeral',
            '-C', '{papka}', '-i', 'list.png', '-o', '{otvet}', '-']


def tokeny(log_text: str) -> int | None:
    """Токены из журнала codex («tokens used» и следующая строка «199,276»); нет — None."""
    m = re.findall(r'tokens used\s*\n\s*([\d,\.\s]+?)\s*(?:\n|$)', log_text or '')
    if not m:
        return None
    try:
        return int(re.sub(r'\D', '', m[-1]))
    except ValueError:
        return None


def zapusk(papka, r: dict, otvet_name: str = 'otvet.txt', run=subprocess.run) -> dict:
    """Один вызов проверяльщика. → {'rc', 'sec', 'tokeny', 'tekst' (ответ или ''), 'timeout': bool}. Ничего не бросает (нет программы → rc=127)."""
    papka = Path(papka)
    otvet = papka / otvet_name
    cmd = [c.format(papka=str(papka), otvet=str(otvet)) if '{' in c else c for c in komanda(r)]
    t0 = time.time()
    out = {'rc': None, 'sec': 0.0, 'tokeny': None, 'tekst': '', 'timeout': False}
    try:
        with open(papka / 'zadanie.txt', 'rb') as zin, open(papka / ('codex.log' if otvet_name == 'otvet.txt' else 'codex-' + otvet_name + '.log'), 'wb') as lg:
            out['rc'] = run(cmd, stdin=zin, stdout=lg, stderr=subprocess.STDOUT, timeout=float(r['timeout_s']), env={**os.environ, 'NO_COLOR': '1'}).returncode
    except subprocess.TimeoutExpired:
        out['timeout'] = True
    except OSError as e:
        out['rc'] = 127
        out['oshibka'] = f'{type(e).__name__}: {str(e)[:100]}'
    out['sec'] = round(time.time() - t0, 1)
    try:
        out['tokeny'] = tokeny((papka / ('codex.log' if otvet_name == 'otvet.txt' else 'codex-' + otvet_name + '.log')).read_text(encoding='utf-8', errors='replace'))
        out['tekst'] = otvet.read_text(encoding='utf-8', errors='replace') if otvet.exists() else ''
    except OSError:
        pass
    return out


def sutki(base, now: float | None = None) -> int:
    """Сколько вызовов проверяльщика за последние 24 ч (по `proverka-gpt-runs.jsonl` в `base`)."""
    now = time.time() if now is None else now
    n = 0
    try:
        for ln in open(Path(base) / RUNS_FILE, encoding='utf-8'):
            try:
                if now - float(json.loads(ln).get('t', 0)) < 86400:
                    n += 1
            except (ValueError, TypeError, AttributeError):
                continue
    except OSError:
        pass
    return n


def zapisat_vyzov(base, job_id: str, now: float | None = None) -> None:
    try:
        Path(base).mkdir(parents=True, exist_ok=True)
        with open(Path(base) / RUNS_FILE, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'t': time.time() if now is None else now, 'job': job_id}) + '\n')
    except OSError:
        pass


# ── шаг цепочки ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _save_opus(opus: Path) -> None:
    """План Opus после чистки — отдельными файлами. К этому моменту полный путь сторожа только что пересчитал `plan-clean.json` из ответа Opus (и при повторе задания тоже),
    поэтому копия всегда свежая; план GPT предыдущей попытки в копию попасть не может."""
    pairs = (('plan-clean.json', OPUS_SAVED[0]), ('guard.json', OPUS_SAVED[1]), ('overlay.json', OPUS_SAVED[2]))
    for src, dst in pairs:
        if (opus / src).exists():
            shutil.copyfile(opus / src, opus / dst)
    if (opus / 'overlay').exists():
        shutil.copytree(opus / 'overlay', opus / 'overlay-opus', dirs_exist_ok=True)


def stroka(itog: dict) -> str:
    """Строка справки: проверка GPT: правок N, принято/отказ (причина), время, токены."""
    return (f'проверка GPT: правок {itog.get("pravok", 0)}, {"принято" if itog.get("prinyato") else "отказ"} ({itog.get("pochemu") or "—"}), '
            f'{itog.get("sec", 0):g} с, токенов {itog.get("tokeny") if itog.get("tokeny") is not None else "—"}')


def _final(opus: Path, itog: dict, ctx=None) -> dict:
    itog['stroka'] = stroka(itog)
    wd = opus / DIR
    wd.mkdir(parents=True, exist_ok=True)
    _write(wd / ITOG, json.dumps(itog, ensure_ascii=False, indent=1))
    g = _load(opus / 'guard.json')
    if isinstance(g, dict):                                    # справка рядом с признаками сторожа (как ploshchad_p4)
        g[KEY] = {k: itog.get(k) for k in ('verdict', 'pravok', 'prinyato', 'pochemu', 'sec', 'tokeny', 'stroka')}
        try:
            _write(opus / 'guard.json', json.dumps(g, ensure_ascii=False, indent=1))
        except OSError:
            pass
    if ctx is not None and isinstance(getattr(ctx, 't', None), dict):
        ctx.t[KEY] = itog.get('sec')
    print(f'[try_etazhi] {itog["stroka"]}', flush=True)
    return itog


def _ploshchad(opus: Path):
    p4 = (_load(opus / 'guard.json') or {}).get('ploshchad_p4') or {}
    return p4.get('m2'), p4.get('istochnik')


def step(ctx, zapusk_fn=None, polnyj_fn=None, install_fn=None, r: dict | None = None) -> dict | None:
    """Шаг проверяльщика после полного пути сторожа Opus (см. шапку). → itog (словарь) или None, если шаг не нужен (выкл, нет плана Opus). Ничего не бросает наружу."""
    r = r or rules()
    if not vklyucheno(r):
        return None
    opus = Path(ctx.opus)
    if not (opus / 'plan-clean.json').exists():
        return None
    t_all = time.time()
    itog = {'prinyato': False, 'verdict': None, 'pravok': 0, 'pochemu': '', 'sec': 0.0, 'tokeny': None, 'popytok': 0}
    try:
        return _step(ctx, opus, r, itog, t_all, zapusk_fn or zapusk, polnyj_fn, install_fn)
    except Exception as e:  # noqa: BLE001 — любой сбой шага = остаётся план Opus, причина в справке
        itog['pochemu'] = f'сбой шага: {type(e).__name__}: {str(e)[:120]}'
        itog['sec'] = round(time.time() - t_all, 1)
        try:
            return _final(opus, itog, ctx)
        except Exception:  # noqa: BLE001
            return itog


def _step(ctx, opus: Path, r: dict, itog: dict, t_all: float, zapusk_fn, polnyj_fn, install_fn) -> dict:
    base = getattr(ctx, 'runs_base', None)
    if base and sutki(base) >= int(r['max_v_sutki']):
        itog['pochemu'] = f'потолок {int(r["max_v_sutki"])} проверок в сутки'
        return _final(opus, itog, ctx)
    _save_opus(opus)
    ishod = _load(opus / 'plan-clean.json')
    if not isinstance(ishod, dict):
        itog['pochemu'] = 'plan-clean.json не читается'
        return _final(opus, itog, ctx)
    st = getattr(ctx, 'stage', None)
    if callable(st):
        st('repair')                                           # экран «Проверяем план…»
    wd = opus / DIR
    sheet = next((p for p in sorted((Path(ctx.plans) / ctx.sid).glob('plan.*'))), None) or Path(ctx.sheet)
    m2, ist = _ploshchad(opus)
    labels5 = _load(Path(ctx.run) / 'vlm2' / ctx.sid / 'labels5.json')
    sobrat(wd, sheet, ishod, m2, ist, labels5)
    otvet, why = None, ''
    for k in range(1 + max(0, int(r['povtor']))):
        name = 'otvet.txt' if k == 0 else f'otvet-{k + 1}.txt'
        if base:
            zapisat_vyzov(base, ctx.job_id)
        z = zapusk_fn(wd, r, name)
        itog['popytok'] = k + 1
        if z.get('tokeny') is not None:
            itog['tokeny'] = (itog['tokeny'] or 0) + z['tokeny']
        if z.get('timeout'):
            why = f'не ответил за {int(r["timeout_s"])} с'
            break
        otvet, why = razobrat(z.get('tekst') or '')
        if otvet is not None:
            break
        why = f'ответ не разобран ({why}; rc={z.get("rc")})'
    itog['sec'] = round(time.time() - t_all, 1)
    if otvet is None:
        itog['pochemu'] = why
        return _final(opus, itog, ctx)
    itog['verdict'] = otvet['verdict']
    itog['pravok'] = pravok(otvet)
    itog['edits'] = otvet['edits'][:30]
    if otvet['verdict'] != 'fixed':
        itog['pochemu'] = 'форма совпала, правок нет' if otvet['verdict'] == 'ok' else 'проверяльщик не смог проверить: ' + str((otvet['edits'] or [{}])[0].get('what') or '')[:150]
        return _final(opus, itog, ctx)
    err = proverit(otvet['plan'], ishod)
    if err:
        itog['pochemu'] = 'план GPT не по схеме: ' + '; '.join(err[:3])
        return _final(opus, itog, ctx)
    plan = soedinit(ishod, otvet['plan'])
    if plan == ishod:
        itog['pochemu'] = 'план не изменился'
        return _final(opus, itog, ctx)
    _write(wd / 'plan-gpt.json', json.dumps(plan, ensure_ascii=False, indent=1))
    if polnyj_fn is None:
        import try_polnyj as TP
        polnyj_fn = TP.schitat
        install_fn = install_fn or TP.install
    elif install_fn is None:
        import try_polnyj as TP
        install_fn = TP.install
    e = polnyj_fn(ctx, plan_path=wd / 'plan-gpt.json', out=DIR + '/polnyj')
    itog['sec'] = round(time.time() - t_all, 1)
    if e:
        itog['pochemu'] = 'счёт плана GPT: ' + str(e)[:150]
        return _final(opus, itog, ctx)
    ov_gpt = _load(wd / 'polnyj' / 'overlay.json')
    ov_opus = _load(opus / OPUS_SAVED[2])
    hudshe, pochemu, det = khuzhe(ov_opus, ov_gpt, float(r['dopusk_pp']))
    itog['storozh'] = det
    itog['pochemu'] = pochemu
    if hudshe:
        return _final(opus, itog, ctx)
    install_fn(opus, Path(ctx.run), DIR + '/polnyj')
    p4 = (_load(opus / OPUS_SAVED[1]) or {}).get('ploshchad_p4')
    g = _load(opus / 'guard.json')
    if p4 and isinstance(g, dict):                             # источник площади П4 не теряется при смене guard.json
        g['ploshchad_p4'] = p4
        _write(opus / 'guard.json', json.dumps(g, ensure_ascii=False, indent=1))
    itog['prinyato'] = True
    itog['sec'] = round(time.time() - t_all, 1)
    return _final(opus, itog, ctx)


if __name__ == '__main__':
    print(json.dumps(rules(), ensure_ascii=False))
