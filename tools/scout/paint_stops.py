#!/usr/bin/env python3
"""Остановки товара в конвейере покраски — строка с НОМЕРОМ ПРИЧИНЫ в журнал прогона + сводка «новых причин на 10 товаров» (T-20261127-175/11; Fable 24 § 4, ступень В).

ЗАЧЕМ. Главное число экзамена на 100 товарах — «сколько новых причин остановки на 10 товаров» (Fable 24 § 4, число 3): сходится ли путь к масштабу. Без записи каждой остановки с номером
причины его нечем посчитать. Здесь ничего не красится и не меряется заново: код читает то, что конвейер уже оставил (check.json этапов, run_all.json, 09-check), и называет каждую остановку номером
из ОДНОГО справочника `rules/paint-stop-reasons.json`. Причины, которой в справочнике нет, не теряется: строка «новая: <этап/мерка или текст>» без номера; сводка считает различные новые.

ЧТО ТАКОЕ ОСТАНОВКА (строка журнала, поле `kind`):
  refused     этап не прошёл жёстко (по мерке на каждую непрошедшую; своё слово этапа вроде `shape_mismatch:` — отдельной строкой);  soft — этап/сторож «мягко» (пометка, не блок)
  abstain     воздержание ВКЛЮЧЁННОГО шага (`stopped` в run_all.json; текст режется по «; » — у ворот бывает две причины сразу)
  crash       шаг упал (rc ≠ 0) и check.json этапа не записан;  missing — журнал прогона говорит «этап запускался», шаги не падали, а check.json нет (без run_all.json о попытке неизвестно — не пишем)
  refused/soft на сторожах 09 (охват, палитра, поверхность, кадр страницы) — этапом «coverage», «surface» и т. д.
  consequence этап не запускался из-за остановки раньше — пишется, но остановкой и причиной не считается (один товар = одна первопричина)
  start / bypass  отказ проверки входа круга (T-175/10, `origin`) / обход её ключом;  manual — разбор человеком (`note`): номер из слоя «причина» (101–111 = № 1–11 из ответа Fable 24)
ЖУРНАЛ. Автоматические строки — `<run>/<sku>/run_all.json` → `stops` (пишет `paint_run_all.execute` в конце; `journal` — задним числом по готовому прогону); ручные и отказы старта — `<run>/<sku>/stops.jsonl`
(дописывается построчно, ничего не перезаписывает). Сводка всегда пересчитывает автоматические строки заново по файлам этапов (одинаково для старых и новых прогонов) и добавляет ручные.

  paint_stops.py summary ПАПКА… [--no-recursive] [--json ФАЙЛ] [--fable] [--expected-reasons-hash ХЕШ]   сводка по набору прогонов: товаров, остановки по номерам, новые причины, «новых на 10 товаров»; --fable — таблица «Fable 24 ↔ сводка»;
                                     --expected-reasons-hash — хеш справочника, записанный в момент заморозки (его печатает `check` и каждая сводка): не совпал → сводка красная, код 3, с причиной;
                                     ключ не дан — как раньше (хеш только печатается). Эталона в репо нет: хеш подаётся на каждом запуске сводки на экзамене
  paint_stops.py stops ПРОГОН ТОВАР                                          строки остановок одного товара
  paint_stops.py journal ПРОГОН ТОВАР                                        записать автоматические строки в run_all.json (прогоны, завершённые до этой правки)
  paint_stops.py note ПРОГОН ТОВАР (--reason N | --text ТЕКСТ) [--stage …] [--explains этап/мерка|№ признака]   ручная строка (разбор человеком); без номера — «новая: ТЕКСТ»
  paint_stops.py check                                                       проверка справочника (номера, формат); код 1 — сломан
Тесты: `python3 tools/scout/tests/test_paint_stops.py`. Только стандартная библиотека и paint_check/paint_stage (без numpy); сети, платного, секретов нет.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REASONS = os.path.join(HERE, 'rules', 'paint-stop-reasons.json')
MANUAL = 'stops.jsonl'
MANUAL_STAGE = 'ручной разбор'                                            # этап ручной строки без --stage: разбор относится ко всему товару
sys.path.insert(0, HERE)
import paint_check as PC  # noqa: E402  (классификация этапов — тот же код, что в этапе 9 и в обвязке)
import paint_stage as PS  # noqa: E402

KINDS = ('refused', 'soft', 'missing', 'crash', 'abstain', 'consequence', 'start', 'bypass', 'manual')
HARD = ('refused', 'missing', 'crash', 'abstain', 'start', 'manual')      # жёсткая остановка
SOFT = ('soft', 'bypass')                                                  # пометка
GATES = ('coverage', 'palette', 'surface', 'frame_gate')                   # сторожа этапа 9 (в extra его check.json)
MATCH_KEYS = ('stage', 'metric', 'text_re', 'kind', 'item')
_METRIC = re.compile(r'\b([a-z][a-z0-9_]{2,})\s+-?\d[\d.,]*\s*(?:>=|<=|>|<)')   # «lighter_than_photo_pct 30.5 > 0.2»


# ----------------------------------------------------------------------------------------- справочник ---------
def load_reasons(path: str = REASONS) -> dict:
    """Справочник причин + проверка формата: номера целые и уникальные, имя есть, `match` из известных ключей, регулярные выражения собираются. Ошибка — ValueError со списком."""
    with open(path, 'rb') as f:
        raw = f.read()
    doc = json.loads(raw.decode('utf-8'))
    bad, ids = [], set()
    for r in doc.get('reasons') or []:
        i = r.get('id')
        if not isinstance(i, int) or isinstance(i, bool):
            bad.append(f'номер не целое: {r}')
            continue
        if i in ids:
            bad.append(f'номер {i} повторён')
        ids.add(i)
        if not (r.get('name') or '').strip():
            bad.append(f'№{i}: нет имени')
        if r.get('layer') not in ('признак', 'причина'):
            bad.append(f'№{i}: layer должен быть «признак» или «причина»')
        m = r.get('match')
        if not isinstance(m, dict) or not m:
            bad.append(f'№{i}: нет match')
            continue
        for k in m:
            if k not in MATCH_KEYS:
                bad.append(f'№{i}: неизвестный ключ match {k!r}')
        for k in m.get('kind') or []:
            if k not in KINDS:
                bad.append(f'№{i}: неизвестный kind {k!r}')
        if 'text_re' in m:
            try:
                re.compile(m['text_re'])
            except re.error as e:
                bad.append(f'№{i}: text_re не собирается: {e}')
    if not ids:
        bad.append('справочник пуст')
    if bad:
        raise ValueError('paint-stop-reasons.json: ' + '; '.join(bad))
    doc['by_id'] = {r['id']: r for r in doc['reasons']}
    doc['hash'] = hashlib.sha256(raw).hexdigest()[:12]                      # хеш ФАЙЛА справочника: он вне метки набора правил (rules-label.json:exclude) — сводка печатает его сама
    return doc


def _as_list(v) -> list:
    return v if isinstance(v, list) else [v]


def find_reason(R: dict, kind: str, stage: str, metric: str, text: str, item: str = '') -> dict | None:
    """Первая подходящая строка справочника (слой «признак»; «причина» назначает только человек по номеру)."""
    for r in R['reasons']:
        m = r['match']
        if r.get('retired') or r['layer'] != 'признак':
            continue
        if 'kind' in m and kind not in m['kind']:
            continue
        if 'stage' in m and stage not in _as_list(m['stage']):
            continue
        if 'metric' in m and metric not in m['metric']:
            continue
        if 'item' in m and item != m['item']:
            continue
        if 'text_re' in m and not re.search(m['text_re'], text or ''):
            continue
        return r
    return None


def norm(text: str, n: int = 80) -> str:
    """Ключ различия новых причин по тексту: без чисел, лишних пробелов и регистра — «0.03» и «0.01» не разные причины."""
    t = re.sub(r'\d+(?:[.,]\d+)?', '#', (text or '').lower())
    return re.sub(r'\s+', ' ', t).strip()[:n]


def make_line(R: dict, sku: str, stage: str, kind: str, metric: str = '', text: str = '', item: str = '', src: str = 'auto',
              reason_id: int | None = None, explains: str | None = None) -> dict:
    """Строка журнала. Номер — по справочнику (или явный, у ручных); нет в справочнике → `reason: None`, `new: True`, имя «новая: …»."""
    r = R['by_id'].get(reason_id) if reason_id is not None else find_reason(R, kind, stage, metric, text, item)
    key = f'{stage}/{metric}' if metric else (f'{stage}/{item}' if item else f'{stage}/{norm(text)}')
    ln = {'sku': sku, 'stage': stage, 'kind': kind, 'metric': metric, 'text': (text or '')[:300], 'reason': r['id'] if r else None,
          'name': r['name'] if r else 'новая: ' + (f'{stage}/{metric}' if metric else f'{stage}: {norm(text)}'), 'new': r is None, 'key': key, 'src': src}
    if item:
        ln['item'] = item
    if explains:
        ln['explains'] = explains
    return ln


# ----------------------------------------------------------------------------------------- вывод строк --------
def _read_json(path: str):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _lab(d) -> str:
    return (d.get('id') if isinstance(d, dict) else d) or ''


def label_of(run: str, sku: str, stage: str = '', log: dict | None = None) -> str:
    """Метка набора правил (T-175/12) рядом с остановкой: из check.json остановившегося этапа (там её пишет `write_check`), иначе из журнала прогона, иначе из 09; нет нигде — «нет» (прогон до метки)."""
    sd = os.path.join(run, PS.safe_name(sku))
    log = log if log is not None else (_read_json(os.path.join(sd, 'run_all.json')) or {})
    for src in (_read_json(os.path.join(sd, stage, 'check.json')) if stage and os.path.isdir(os.path.join(sd, stage)) else None, log, _read_json(os.path.join(sd, '09-check', 'check.json'))):
        v = _lab((src or {}).get('rules_label'))
        if v:
            return v
    return 'нет'


def metric_names(text: str) -> list:
    """Имена мерок из текста причины («охват: a 58 > 45; b 1 > 0.2» → [a, b]); пусто, если в тексте их нет."""
    return list(dict.fromkeys(_METRIC.findall(text or '')))


def _entry_for(entries: dict, stage: str) -> dict | None:
    for k, e in entries.items():
        if stage in (e.get('status') or {}):
            return e
    for k, e in entries.items():
        if k == stage or stage.startswith(k + '-'):
            return e
    return None


def _dedupe(lines: list) -> list:
    seen, out = set(), []
    for ln in lines:
        k = (ln['stage'], ln['kind'], ln['reason'] if ln['reason'] is not None else ln['key'])
        if k not in seen:
            seen.add(k)
            out.append(ln)
    return out


def derive_auto(run: str, sku: str, R: dict | None = None, cr: dict | None = None, log: dict | None = None) -> list:
    """Автоматические строки остановок товара по файлам прогона (`log` — журнал в памяти, если файла ещё нет). Порядок — по этапам; первопричина одна, дальнейшее — consequence."""
    R = R or load_reasons()
    cr = cr or PC.load_rules()
    sd = os.path.join(run, PS.safe_name(sku))
    log = log if log is not None else (_read_json(os.path.join(sd, 'run_all.json')) or {})
    entries = {e['stage']: e for e in log.get('stages') or [] if isinstance(e, dict) and 'stage' in e}
    lines = []

    def add(**kw):
        ln = make_line(R, sku, **kw)
        ln['rules_label'] = label_of(run, sku, kw['stage'] if kw['stage'] in cr['required_stages'] else '09-check', log)
        lines.append(ln)

    stopped = log.get('stopped') if isinstance(log.get('stopped'), dict) else None
    abs_stages = set()
    if stopped:
        key = str(stopped.get('stage'))                                                  # ключ порядка («06»); этапы — из статуса записи журнала, иначе по префиксу имени
        abs_stages = set((entries.get(key) or {}).get('status') or {}) or {s for s in cr['required_stages'] if s == key or s.startswith(key + '-')}
    root = False
    for st in cr['required_stages']:
        c = PC.classify_stage(st, PS.read_check(os.path.join(sd, st)), cr, run)
        if c['status'] == 'soft':
            for m in c['soft_failed'] or ['']:
                add(stage=st, kind='soft', metric=m, text=c['reason'])
        elif c['status'] == 'refused':
            hard = c['hard_failed'] or ['']
            for m in hard:
                add(stage=st, kind='refused', metric=m, text=c['reason'])
            code = re.match(r'^([a-z][a-z0-9_]+):', c['reason'] or '')                   # своё слово этапа: «shape_mismatch: …», «bottom_shape_mismatch: …»
            if code and code.group(1) not in hard:
                add(stage=st, kind='refused', metric=code.group(1), text=c['reason'])
            root = True
        elif c['status'] == 'missing':
            ent = _entry_for(entries, st)
            failed = [s for s in (ent or {}).get('steps') or [] if s.get('rc') not in (0, None)]
            if root:
                add(stage=st, kind='consequence', text=c['reason'])
            elif failed:
                f = failed[0]
                add(stage=st, kind='crash', text=f"rc={f.get('rc')}: {(f.get('tail') or '').strip()[-200:]}")
                root = True
            elif ent and ent.get('action') in ('blocked', 'pending'):
                add(stage=st, kind='consequence', text=ent.get('why') or c['reason'])
            elif ent and ent.get('action') == 'run':                                      # запускался, шаги не падали, а check.json нет
                add(stage=st, kind='missing', text=c['reason'])
                root = True
            # иначе журнала об этом этапе нет (старый поэтапный прогон, --only): пытались ли — неизвестно, остановкой не считаем
        if st in abs_stages:                                                              # воздержание включённого шага — стоп всего прогона
            text = str(stopped.get('abstain') or '')
            for clause in [x for x in re.split(r';\s+', text) if x.strip()] or [text]:
                add(stage=st, kind='abstain', text=clause)
            root = True
    c9 = PS.read_check(os.path.join(sd, '09-check'))
    ex = (c9 or {}).get('extra') or {}
    for g in GATES:                                                                       # сторожа 09: не «измерено» (missing) — не остановка, только refused/soft
        v = ex.get(g)
        if not isinstance(v, dict) or v.get('status') not in ('refused', 'soft'):
            continue
        ms = metric_names(v.get('reason') or '') or [k for k, m in (v.get('metrics') or {}).items() if isinstance(m, dict) and m.get('ok') is False] or ['']
        for m in ms:
            add(stage=g, kind=v['status'], metric=m, text=v.get('reason') or '')
    byp = (log.get('origin') or {}).get('bypass') if isinstance(log.get('origin'), dict) else None
    if isinstance(byp, dict):                                                              # проверка входа круга обойдена ключом: видно в журнале, не прячется
        for i, item in enumerate(byp.get('items') or []):
            reasons = byp.get('reasons') or []
            add(stage='вход круга', kind='bypass', item=item, text=(reasons[i] if i < len(reasons) else '') + ' · обход: ' + str(byp.get('reason') or ''))
    return _dedupe(lines)


def read_manual(run: str, sku: str, R: dict | None = None) -> list:
    """Ручные строки и отказы старта из `stops.jsonl` товара (файл пишет только `append_line`; недописанная/битая строка пропускается)."""
    p = os.path.join(run, PS.safe_name(sku), MANUAL)
    out = []
    try:
        with open(p, encoding='utf-8') as f:
            for s in f:
                if s.strip():
                    try:
                        out.append(json.loads(s))
                    except ValueError:
                        continue
    except OSError:
        pass
    return out


def derive_stops(run: str, sku: str, R: dict | None = None, cr: dict | None = None, log: dict | None = None, manual: bool = True) -> list:
    """Все строки товара: автоматические + ручные (`explains` ручной строки заменяет автоматическую с тем же ключом или номером признака)."""
    R = R or load_reasons()
    auto = derive_auto(run, sku, R, cr, log)
    if not manual:
        return auto
    hand = read_manual(run, sku, R)
    drop = {str(h.get('explains')) for h in hand if h.get('explains')}
    kept = [a for a in auto if a['key'] not in drop and str(a['reason']) not in drop]
    return kept + hand


def write_journal(run: str, sku: str, lines: list) -> bool:
    """Записать автоматические строки в `run_all.json` → `stops` (журнал прогона). Файла нет — False (нечего дополнять)."""
    p = os.path.join(run, PS.safe_name(sku), 'run_all.json')
    log = _read_json(p)
    if not isinstance(log, dict):
        return False
    log['stops'] = lines
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(log, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    return True


def append_line(run: str, sku: str, line: dict, who: str = '') -> dict:
    """Дописать одну строку в `stops.jsonl` (папку товара создаёт, если её нет — отказ старта круга до первого шага тоже должен оставить след)."""
    d = os.path.join(run, PS.safe_name(sku))
    os.makedirs(d, exist_ok=True)
    line = dict(line, ts=time.strftime('%Y-%m-%d %H:%M:%S'), **({'who': who} if who else {}))
    line.setdefault('rules_label', label_of(run, sku))
    with open(os.path.join(d, MANUAL), 'a', encoding='utf-8') as f:
        f.write(json.dumps(line, ensure_ascii=False) + '\n')
    return line


def append_start(run: str, sku: str, items: list, R: dict | None = None) -> list:
    """Отказ проверки входа круга (T-175/10): каждый пункт со статусом `refuse` → строка kind=start с номером по пункту. Зовёт `paint_run_all.main` до первого шага (круг не стартовал — журнала прогона ещё нет)."""
    R = R or load_reasons()
    out = []
    for it in items or []:
        if it.get('status') == 'refuse':
            out.append(append_line(run, sku, make_line(R, sku, 'вход круга', 'start', item=it.get('item', ''), text=it.get('reason', ''), src='start'), who='paint_run_all'))
    return out


def add_note(run: str, sku: str, reason: int | None, text: str = '', stage: str = '', explains: str | None = None, who: str = '', R: dict | None = None) -> dict:
    """Ручная строка (разбор человеком). `reason` — номер из справочника (101–111 — причины Fable 24); None + текст — «новая: текст» (не теряется)."""
    R = R or load_reasons()
    if reason is not None and reason not in R['by_id']:
        raise ValueError(f'номера {reason} нет в справочнике (rules/paint-stop-reasons.json); новая причина — без --reason, с --text')
    if reason is None and not text.strip():
        raise ValueError('нужен --reason или --text')
    return append_line(run, sku, make_line(R, sku, stage or MANUAL_STAGE, 'manual', text=text, src='manual', reason_id=reason, explains=explains), who=who)


# ----------------------------------------------------------------------------------------------- набор --------
def _is_product_dir(d: str, cr: dict) -> bool:
    return os.path.exists(os.path.join(d, 'run_all.json')) or any(os.path.exists(os.path.join(d, st, 'check.json')) for st in cr['required_stages'])


def find_products(root: str, cr: dict, recursive: bool = True, depth: int = 3) -> list:
    """[(папка прогона, товар)] под `root`: папка товара — где есть `run_all.json` или check.json этапа. Спускается до `depth` уровней, не заходит в папки товаров и в `_…`, `frames-…`."""
    out = []

    def walk(d: str, level: int):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            return
        for n in names:
            p = os.path.join(d, n)
            if n.startswith('_') or n.startswith('frames-') or '.before' in n or not os.path.isdir(p) or os.path.islink(p) and not os.path.isdir(os.path.realpath(p)):
                continue
            if _is_product_dir(p, cr):
                out.append((d, n))
            elif recursive and level < depth:
                walk(p, level + 1)

    if _is_product_dir(root, cr):
        return [(os.path.dirname(os.path.abspath(root)), os.path.basename(os.path.abspath(root)))]
    walk(root, 1)
    return out


def _title(run: str, sku: str) -> str:
    """Короткое имя товара из его карточки (work/product.json | work/card.json): «Лори-2»; нет — хвост номера."""
    for fn in ('product.json', 'card.json'):
        d = _read_json(os.path.join(run, PS.safe_name(sku), 'work', fn))
        name = (d or {}).get('name') if isinstance(d, dict) else None
        if name:
            m = re.search(r'divan\.ru\s+(\S+)', name)
            return m.group(1) if m else name[:24]
    return '…' + sku[-6:]


def collect(paths: list, R: dict | None = None, cr: dict | None = None, recursive: bool = True) -> list:
    R, cr = R or load_reasons(), cr or PC.load_rules()
    recs, seen = [], set()
    for p in paths:
        for run, sku in find_products(p, cr, recursive):
            key = os.path.realpath(os.path.join(run, sku))
            if key in seen:
                continue
            seen.add(key)
            c9 = PS.read_check(os.path.join(run, sku, '09-check')) or {}
            ls = derive_stops(run, sku, R, cr)
            lab = _lab((_read_json(os.path.join(run, sku, 'run_all.json')) or {}).get('rules_label')) or _lab(c9.get('rules_label')) \
                or next((l['rules_label'] for l in ls if l.get('rules_label') not in (None, '', 'нет')), '') or 'нет'
            recs.append({'run': run, 'sku': sku, 'title': _title(run, sku), 'final': ((c9.get('extra') or {}).get('final_ru') or 'нет итога 09'), 'rules_label': lab, 'lines': ls})
    return recs


def count_bypass_runs(recs: list) -> int:
    """Кругов с обходом проверки входа: сколько записей (товар × прогон) стартовали с обходом (есть строка `bypass` — ключ «старое происхождение» и др.).
    ЕДИНСТВЕННЫЙ счёт: его зовут сводка остановок (`summarize`) и страж правил (`tools/ops/rules_guard.py`) — не дублировать (T-175 хвост, Fable proverka-t175-10 § 3)."""
    return sum(1 for r in recs if any(l['kind'] == 'bypass' for l in r['lines']))


def summarize(recs: list, R: dict) -> dict:
    """Счёт по набору: товаров, остановки по номерам (один товар×этап = одна остановка), новые причины (различные ключи), «новых на 10 товаров» = различных новых / товаров × 10."""
    skus = sorted({r['sku'] for r in recs})
    by_id, new = {}, {}
    hard_ev = soft_ev = cons = clean = 0
    for r in recs:
        ls = r['lines']
        hs, ss = {l['stage'] for l in ls if l['kind'] in HARD}, {l['stage'] for l in ls if l['kind'] in SOFT}
        hard_ev, soft_ev = hard_ev + len(hs), soft_ev + len(ss)
        cons += sum(1 for l in ls if l['kind'] == 'consequence')
        clean += 0 if (hs or ss) else 1
        seen = set()
        for l in ls:
            if l['kind'] == 'consequence':
                continue
            hard = l['kind'] in HARD
            tag = (l['reason'] if l['reason'] is not None else l['key'], hard)
            if tag in seen:
                continue
            seen.add(tag)
            if l['reason'] is None:
                n = new.setdefault(l['key'], {'name': l['name'], 'text': l['text'], 'hard': 0, 'soft': 0, 'skus': set()})
                n['hard' if hard else 'soft'] += 1
                n['skus'].add(r['sku'])
            else:
                e = by_id.setdefault(l['reason'], {'id': l['reason'], 'name': l['name'], 'hard': 0, 'soft': 0, 'skus': set()})
                e['hard' if hard else 'soft'] += 1
                e['skus'].add(r['title'] if r.get('title') else r['sku'])
    nh = sum(1 for n in new.values() if n['hard'])
    by_sku = {}
    for r in recs:
        by_sku.setdefault(r['sku'], []).append(r)
    clean_skus = sum(1 for rs in by_sku.values() if not any(l['kind'] in HARD + SOFT for x in rs for l in x['lines']))     # товар без остановки и пометки ни в одном из его прогонов
    unrev = []                                                              # жёсткая остановка (товар × этап) без ручного разбора: нет ручной строки ни с этим этапом, ни «на весь товар»
    for r in recs:
        man = {l['stage'] for l in r['lines'] if l['kind'] == 'manual'}
        for st in sorted({l['stage'] for l in r['lines'] if l['kind'] in HARD and l['kind'] != 'manual'}):
            if MANUAL_STAGE not in man and st not in man:
                unrev.append(f"{r.get('title') or r['sku']}/{st}")
    bypass_runs = count_bypass_runs(recs)
    per10 = round(len(new) / len(skus) * 10, 2) if skus else 0.0
    per10_hard = round(nh / len(skus) * 10, 2) if skus else 0.0
    return {'products': len(skus), 'product_runs': len(recs), 'clean_products': clean, 'hard_events': hard_ev, 'soft_events': soft_ev, 'consequences': cons,
            'by_reason': dict(sorted(by_id.items())), 'new': new, 'new_distinct': len(new), 'new_hard': nh, 'new_soft': len(new) - nh,
            'new_per_10': per10, 'new_per_10_hard': per10_hard, 'labels': sorted({r['rules_label'] for r in recs}),
            'clean_skus': clean_skus, 'hard_unreviewed': len(unrev), 'hard_unreviewed_list': unrev, 'bypass_runs': bypass_runs, 'reasons_hash': R.get('hash') or 'нет'}


def render(S: dict) -> str:
    out = [f"Сводка остановок покраски: {S['product_runs']} прогонов товара, {S['products']} различных товаров",
           f"Товаров без единой остановки {S['clean_skus']} из {S['products']}",
           f"Остановок (товар × этап): жёстких {S['hard_events']}, мягких {S['soft_events']}; следствий (этап не запускался из-за остановки раньше, не считаются) — {S['consequences']}",
           '', '  №    жёстк. мягк.  причина (товары)']
    for i, e in S['by_reason'].items():
        out.append(f"{i:>4}  {e['hard']:>6} {e['soft']:>5}  {e['name']}  [{', '.join(sorted(e['skus']))}]")
    out.append('')
    if S['new']:
        out.append(f"Новые причины (нет в справочнике, различных {S['new_distinct']}: жёстких {S['new_hard']}, только мягких {S['new_soft']}):")
        for k, n in sorted(S['new'].items()):
            out.append(f"  {n['name']}  — {n['hard']} жёстк., {n['soft']} мягк.; товаров {len(n['skus'])}")
    else:
        out.append('Новых причин нет — все остановки набора есть в справочнике.')
    out.append('')
    out.append(f"Жёстких остановок без разбора: {S['hard_unreviewed']}" + (' — ' + ', '.join(S['hard_unreviewed_list'][:10]) + (' …' if S['hard_unreviewed'] > 10 else '') + ' (разбор — note --reason 101…111 или --text, директор после круга)' if S['hard_unreviewed'] else ''))
    out.append(f"Кругов с обходом проверки входа: {S['bypass_runs']}")
    out.append(f"Справочник причин: хеш {S['reasons_hash']} (файл вне метки набора правил; на экзамене заморожен — между наборами с разным хешем «новые» не сравнивать)")
    if S.get('reasons_hash_ok') is True:
        out.append(f"Хеш справочника совпал с ожидаемым ({S['reasons_hash_expected']}): справочник с заморозки не менялся")
    elif S.get('reasons_hash_ok') is False:
        out.append(f"КРАСНАЯ СВОДКА: хеш справочника {S['reasons_hash']} ≠ ожидаемого {S['reasons_hash_expected']} — справочник причин менялся после заморозки, «новые причины» и «на 10» с прежними запусками сравнивать нельзя (код возврата 3)")
    out.append(f"НОВЫХ ПРИЧИН НА 10 ТОВАРОВ: {S['new_per_10']} ({S['new_distinct']} различных на {S['products']} товаров); только жёстких: {S['new_per_10_hard']}")
    real = [x for x in S['labels'] if x != 'нет']
    out.append('Метка набора правил в журналах (T-175/12, пишется и в каждую строку остановки): ' + ', '.join(S['labels'])
               + (' — поля в этих журналах нет (прогоны до метки)' if not real else '')
               + (' — ВНИМАНИЕ: набор считался под РАЗНЫМИ наборами правил, «новых на 10» между ними сравнивать нельзя' if len(real) > 1 else ''))
    return '\n'.join(out)


def render_fable(S: dict, R: dict) -> str:
    """Таблица «причина из ответа Fable 24 ↔ сводка»: какие признаки справочника к ней относятся и у каких товаров набора они видны."""
    out = ['Fable 24 ↔ сводка (признаки — то, что код видит сам; «причина» — разбор человеком, команда note):', '']
    for n in range(1, 12):
        root = R['by_id'].get(100 + n)
        sym = [r for r in R['reasons'] if r['layer'] == 'признак' and n in (r.get('fable24') or [])]
        seen = []
        for r in sym:
            e = S['by_reason'].get(r['id'])
            if e:
                seen.append(f"№{r['id']} у " + ', '.join(sorted(e['skus'])))
        hand = S['by_reason'].get(100 + n)
        out.append(f"{n:>2}. {root['name'] if root else '?'}")
        out.append('      признаки: ' + (', '.join(f"№{r['id']}" for r in sym) or 'нет (код этой причины в check.json не видит)') + ' · в наборе: ' + ('; '.join(seen) or 'не видно'))
        if hand:
            out.append(f"      разбор человеком (№{100 + n}): " + ', '.join(sorted(hand['skus'])))
    return '\n'.join(out)


# ----------------------------------------------------------------------------------------------- CLI ----------
def main(argv: list) -> int:
    import argparse
    ap = argparse.ArgumentParser(description='Остановки товара с номером причины и сводка «новых причин на 10 товаров»')
    sp = ap.add_subparsers(dest='cmd', required=True)
    s = sp.add_parser('summary')
    s.add_argument('paths', nargs='+')
    s.add_argument('--no-recursive', action='store_true')
    s.add_argument('--json', default='')
    s.add_argument('--fable', action='store_true')
    s.add_argument('--expected-reasons-hash', default=None, help='хеш справочника причин с момента заморозки (12 знаков из `check`/сводки); не совпал — сводка красная, код 3')
    t = sp.add_parser('stops')
    t.add_argument('run')
    t.add_argument('sku')
    j = sp.add_parser('journal')
    j.add_argument('run')
    j.add_argument('sku')
    n = sp.add_parser('note')
    n.add_argument('run')
    n.add_argument('sku')
    n.add_argument('--reason', type=int, default=None)
    n.add_argument('--text', default='')
    n.add_argument('--stage', default='')
    n.add_argument('--explains', default=None)
    n.add_argument('--who', default='')
    sp.add_parser('check')
    a = ap.parse_args(argv)
    try:
        R = load_reasons()
    except (ValueError, OSError) as e:
        print(f'справочник сломан: {e}', file=sys.stderr)
        return 1
    if a.cmd == 'check':
        print(f"справочник причин: {len(R['reasons'])} строк, номера уникальны, форматы верны; хеш {R['hash']}")
        return 0
    if a.cmd == 'summary':
        exp = a.expected_reasons_hash
        if exp is not None:
            exp = exp.strip().lower()
            if not re.fullmatch(r'[0-9a-f]{12}', exp):
                print(f'--expected-reasons-hash: нужно 12 знаков 0-9a-f (хеш из `paint_stops.py check`), дано «{a.expected_reasons_hash}» — сводка не построена', file=sys.stderr)
                return 2
        recs = collect(a.paths, R, recursive=not a.no_recursive)
        if not recs:
            print('в указанных папках нет прогонов покраски (нет run_all.json и check.json этапов)', file=sys.stderr)
            return 2
        S = summarize(recs, R)
        S['reasons_hash_expected'] = exp
        S['reasons_hash_ok'] = None if exp is None else exp == S['reasons_hash']
        print(render(S))
        if a.fable:
            print('\n' + render_fable(S, R))
        if a.json:
            with open(a.json, 'w', encoding='utf-8') as f:
                json.dump({**S, 'by_reason': {str(k): {**v, 'skus': sorted(v['skus'])} for k, v in S['by_reason'].items()}, 'new': {k: {**v, 'skus': sorted(v['skus'])} for k, v in S['new'].items()},
                           'products_detail': [{'run': r['run'], 'sku': r['sku'], 'title': r['title'], 'final': r['final'], 'lines': r['lines']} for r in recs]}, f, ensure_ascii=False, indent=1)
        return 3 if S['reasons_hash_ok'] is False else 0
    if a.cmd == 'stops':
        for ln in derive_stops(a.run, a.sku, R):
            print(f"{ln['kind']:11} {ln['stage']:12} №{ln['reason'] if ln['reason'] is not None else '—':<4} {ln['name']}" + (f"  | {ln['text'][:110]}" if ln['text'] else ''))
        return 0
    if a.cmd == 'journal':
        ok = write_journal(a.run, a.sku, derive_auto(a.run, a.sku, R))
        print('записано в run_all.json → stops' if ok else 'нет run_all.json у товара — журнал прогона не к чему дописывать', file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 2
    try:
        ln = add_note(a.run, a.sku, a.reason, a.text, a.stage, a.explains, a.who, R)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    print(f"записано: №{ln['reason'] if ln['reason'] is not None else '—'} {ln['name']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
