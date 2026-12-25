#!/usr/bin/env python3
"""Читатель подписей листа для таблицы комнат /try — версия задания `labels6-try` (план try-dva-hoda-01 этап 1а; владелец TG 1980:
«OCR пока не надо… достаточно хорошего промпта, как делали ранее, чтоб не выдумывать»).

ОТДЕЛЬНАЯ версия рядом с labels5: задание labels5 (снимок voronka `reader_v2.py`) НЕ меняется — на нём откалиброваны сторож и проверки
Этажей (уроки 1105, 1120, 1123). labels6-try = то же задание labels5 слово в слово (`PROMPT_LABELS5`, тот же вид ответа JSON) + запреты на
выдумку из задания A8 (`proba-perer/ZADANIE-A8.md`): главное правило (только видимое, не уверен — не угадывай), площадь ровно как на листе
(не считать, не округлять), нечитаемая цифра — «?», названия не переводить, нет на листе — пусто.
T-try-ne-plan (ответ советника 97): версия задания `labels7-try` = PROVERKA_PLANA («план ли это», ключи plan/kind/what) + ZAPRETY_A8 + PROMPT_LABELS5 + FORMAT_PLANA;
имена файлов и шага трейса прежние (`FAIL = 'labels6-try'`), чтобы try_etazhi/try_trace/тесты /try не менялись.
T-gemini-labels8b (ответы советника 98 § 3.2 и 98б, ADR-0508): ещё две версии задания, выбор — словарём `ZADANIYA` и одной строкой `VERSIYA`
(включена `labels8b-try` — после мерки против живого `labels7-try`, совет 106 § 2.1; откат — та же строка на `labels7-try`):
  `labels8-try`  = … + PROMPT_LABELS5 + PRAVILA_RF (`labels_try/PRAVILA-labels7.txt`, md5 e61ceea1) + FORMAT_PLANA2 (unlabeled, ceiling_height_text);
  `labels8b-try` = PROVERKA_PLANA + ZAPRETY_A8 + PRAVILA_RF 8b (`labels_try/PRAVILA-labels8b.txt`, md5 d1850e46: несколько целых квартир без
                   выделения — все, с номером "apt"; ПОСЛЕ запретов, урок 1105) + PROMPT_LABELS5 + FORMAT_PLANA3 (= FORMAT_PLANA2 + "apt" и "apartments").
Несколько квартир → в таблицу /try комнаты одной (`try_etazhi.odna_kvartira`, правило `labels_try/kvartira-vybor.json`).
Ответ без "apt"/"apartments" (старые версии) → apt = 1, apartments = 1 (`kvartiry`, при записи ответа и у потребителя).
Мерка: `--versiya`; отказы подряд — счётчик, стоп на `--stop-otkazov` (3).
Платно (Gemini flash через шлюз, ≈ $0,003 за лист; ключ берёт `llm_gateway`, сам ключ здесь не читается). Потолок `--cap` на весь запуск;
уже лежащий ответ не перезапрашивается.

  python3 -I tools/floorplan/reader_labels6_try.py --cap 0.30 [--dry] --plans <папка листов <id>/plan.*> --out <папка> <id> [...]
     → <out>/<id>/{raw-T-labels6-try.txt, labels6-try.json, calls.jsonl}; общий журнал расхода <out>/ledger-labels6-try.jsonl
"""
import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FAIL = 'labels6-try'                                                 # имя ФАЙЛОВ (labels6-try.json, raw-T-…, ledger-…) и шага трейса (promptId) — прежнее, потребители не трогаются
MODEL = 'google/gemini-3.8-flash'                                    # как у labels5
PRICE_IN, PRICE_OUT = 0.75e-6, 3.75e-6
MAX_TOK = 16000

# задание labels5 — СЛОВО В СЛОВО как в снимке voronka/versii/20261128-0400/reader_v2.py (тест сверяет со снимком, где он есть)
PROMPT_LABELS5 = (
    "This is a real-estate floor plan sheet. Use a normalized coordinate grid 0-1000 on both axes (x: 0 = left edge, 1000 = right edge; "
    "y: 0 = top edge, 1000 = bottom edge). TRANSCRIBE, do not calculate. Never compute, derive or estimate any number from other numbers: "
    "if a number is not printed on the sheet, give null. "
    "PART 1, rooms. List EVERY room that has a printed label: a room name, or only a printed room area number. For each room give: "
    "name exactly as printed (null if none); area_text = the printed room area copied character by character exactly as it appears (keep the decimal "
    "comma or point, keep any unit); if any character is too small or blurred to read, put '?' in its place (example '12,?'); null if no area is printed "
    "for this room - NEVER fill it from the room dimensions; area_m2 = the number from area_text, or null if area_text contains '?'; "
    "area_reduced_text = a second area printed in brackets under it (balcony/loggia) copied the same way, else null; pt = [x, y] centre of the room "
    "(of its name text, or of the area number when no name); type = one of living, kitchen, kitchen_living, bedroom, bathroom, wc, hall, corridor, "
    "wardrobe, storage, study, balcony, other (from the printed name, else from drawn furniture and fixtures); unsure = true if the room's text is "
    "blurred. "
    "PART 2, dimensions. List EVERY printed dimension number on the sheet (wall lengths, room sizes, 'a x b' pairs - write each number separately), "
    "including those that belong to no named room. For each give: text = copied as printed, character by character, '?' for an unreadable character; "
    "value_m = the number in metres (null if text contains '?'); pt = [x, y] centre of that number's text; dir = 'h' if the text is written horizontally "
    "along a horizontal wall or edge, 'v' if it is written vertically along a vertical wall or edge, 'other' otherwise; room = the index (0-based, from "
    "PART 1) of the room it belongs to, or null. "
    "PART 3, totals: only printed TOTAL areas of the whole apartment (label as printed, text copied the same way). "
    "Answer with JSON only: {\"rooms\": [{\"name\": str|null, \"area_text\": str|null, \"area_m2\": number|null, \"area_reduced_text\": str|null, "
    "\"pt\": [x, y], \"type\": str, \"unsure\": bool}], \"dims\": [{\"text\": str, \"value_m\": number|null, \"pt\": [x, y], \"dir\": str, "
    "\"room\": int|null}], \"totals\": [{\"label\": str, \"text\": str}]}")

# запреты на выдумку — из задания A8 (ГЛАВНОЕ ПРАВИЛО, «Подписи помещений», «Цифры и надписи»), по списку директора (TG 1980)
ZAPRETY_A8 = (
    "MAIN RULE: write down only what you can see on this image. What is not visible - leave out. If you are not sure what something is - "
    "do not guess. Add nothing of your own and correct nothing. "
    "AREAS: copy every area exactly as it is printed on the sheet - the same digits, the same decimal comma or point. Do not calculate an area, "
    "do not round it and do not correct it. "
    "UNREADABLE DIGIT: a digit you cannot read with confidence - do not guess it, put '?' in its place (example '1?,5'): this shows that the digit "
    "was there but could not be read. "
    "NAMES: copy room names exactly as printed, in the original language and spelling; do not translate and do not replace them "
    "('Кухня' stays 'Кухня', 'с/у' stays 'с/у'). "
    "NOT ON THE SHEET - EMPTY: a name, area, dimension or total that is not printed on the sheet is null; never fill it in. ")

# T-try-ne-plan (ответ советника 97 ❓2, текст ДОСЛОВНО): сперва «план ли это» (до слов «This is a real-estate floor plan sheet»), в конце — три ключа в формат ответа
PROVERKA_PLANA = (
    "STEP 0 - IS THIS AN APARTMENT FLOOR PLAN? Look at the whole image before reading anything. "
    "It IS a floor plan (plan = \"yes\") if it shows the layout of an apartment or a house from above: walls drawn as lines or filled bands "
    "that enclose rooms. All of these ARE floor plans: a scan or a clean digital drawing; a phone photo of a paper plan, even tilted, shadowed, "
    "pale, blurred or small in the frame; a screenshot of a listing, website or messenger that contains a floor plan anywhere in it; a plan with "
    "no text at all (walls only - no names, no numbers); a plan with drawn furniture; a 3D top-down render of an apartment; a technical inventory "
    "sheet with stamps, tables or text around the plan; a hand-drawn sketch of rooms; a plan of a building floor or section where one apartment "
    "is highlighted or outlined. "
    "It is NOT a floor plan (plan = \"no\") only if you clearly see one of these and no apartment layout anywhere in the image: a screenshot of "
    "an app or a web page without a floor plan (text, buttons, icons, lists); a photo of a room, interior, furniture, kitchen or building; a text "
    "document, form, contract, table or receipt; a map; a site plan of a residential complex (buildings, roads, yards seen from above); a plan "
    "of a whole building floor with many apartments and none of them highlighted; a picture of anything else. "
    "If you are not sure, answer plan = \"unsure\", never \"no\": a wrong \"no\" turns a real customer away, a wrong \"yes\" costs nothing. "
    "If plan is \"no\": do NOT read anything, answer only {\"plan\": \"no\", \"kind\": ..., \"what\": ..., \"rooms\": [], \"dims\": [], "
    "\"totals\": []} and stop. If plan is \"yes\" or \"unsure\": do the whole task below exactly as written. ")

FORMAT_PLANA = (
    " ANSWER FORMAT ADDITION: the JSON starts with three more keys before \"rooms\": \"plan\": \"yes\" | \"no\" | \"unsure\"; "
    "\"kind\": one of floor_plan, photo_of_floor_plan, screenshot_with_floor_plan, render_3d, screenshot, room_photo, document, map, "
    "site_plan, building_floor, other; \"what\": what the image shows, at most 8 words, in Russian.")

# ответ советника 98 § 3.2 — текст ДОСЛОВНО: заменяет FORMAT_PLANA в labels8-try (два ключа: unlabeled у комнаты, ceiling_height_text)
FORMAT_PLANA2 = (
    " ANSWER FORMAT ADDITION: the JSON starts with three more keys before \"rooms\": \"plan\": \"yes\" | \"no\" | \"unsure\"; "
    "\"kind\": one of floor_plan, photo_of_floor_plan, screenshot_with_floor_plan, render_3d, screenshot, room_photo, document, map, "
    "site_plan, building_floor, other; \"what\": what the image shows, at most 8 words, in Russian. "
    "Every room in \"rooms\" also has \"unlabeled\": true | false. After \"totals\" add \"ceiling_height_text\": the printed ceiling height "
    "copied as printed (example 'H=2,55'), or null if it is not printed.")

# ответ советника 98б § «Gemini» — FORMAT_PLANA3 = FORMAT_PLANA2 + в конце (ДОСЛОВНО)
FORMAT_PLANA3 = FORMAT_PLANA2 + (
    " Every room also has \"apt\": int (1 when there is one apartment). After \"ceiling_height_text\" add \"apartments\": int, "
    "the number of complete apartments drawn (1 when one apartment or one is highlighted).")

# T-20261207-16 (владелец TG 4079): концы отрезка каждого размера — тем же вызовом; слова про концы — из ZADANIE пробы T-20261204-19/proba_koncov.py, сетка та же 0–1000
KONCY_RAZMEROV = (
    " ANSWER FORMAT ADDITION, ENDS OF EVERY DIMENSION: every entry of \"dims\" also has \"p1\": [x, y]|null and \"p2\": [x, y]|null, on the same "
    "0-1000 grid. For each number find the straight segment on the drawing that this number measures and give its two end points p1 and p2. The ends "
    "are where the measured length starts and stops on the drawing: normally the inner faces of the two walls on both sides of the number, or the "
    "ticks / arrows of a dimension line if there is one. On a straight sheet a horizontal segment has the same y at both ends and a vertical one the same x; on a rotated sheet or a photo taken at an angle, give each end exactly where you see it and do not straighten the segment. An \"a x b\" pair gives two entries, each with its own segment. Walk over door "
    "openings and thin partitions only if the measured length really continues past them. Take the end points ONLY from the lines you see; never use "
    "the value of the number to decide how long the segment is. If you cannot see both ends, give null for p1 and p2.")

# «как читать российские планы» — файлы советника слово в слово (одна строка); md5 сверяется при сборке задания: файл поправили — задание не собирается
PRAVILA_DIR = os.path.join(HERE, 'labels_try')
PRAVILA_DIR_REPO = PRAVILA_DIR   # подмена PRAVILA_DIR (тесты) читается как есть; иначе — закрытая папка, если файл там есть (Z118)
PRAVILA_FAJLY = {
    'labels7': ('PRAVILA-labels7.txt', 'e61ceea196761225fa12ccb8f32cdc5d'),     # ответ 98 § 3.2 (`common-sovetnik/v98/PRAVILA-labels7.txt`)
    'labels8b': ('PRAVILA-labels8b.txt', 'd1850e4669fd51b42e270c31845543bb'),   # ответ 98б: несколько целых квартир — все, "apt"/"apartments"
}


def _pravila_put(f: str) -> str:
    if PRAVILA_DIR != PRAVILA_DIR_REPO:
        return os.path.join(PRAVILA_DIR, f)
    import importlib.util
    pd = os.path.join(HERE, 'private_dir.py')
    if not os.path.isfile(pd):
        return os.path.join(PRAVILA_DIR, f)
    spec = importlib.util.spec_from_file_location('remlab_private_dir', pd)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return str(m.put('tools/floorplan/labels_try/' + f))


def pravila_rf(kod: str) -> str:
    """Текст правил из файла (md5 — как у советника) → ' ' + текст одной строкой: стоит после PROMPT_LABELS5 (тот кончается «}]}» без пробела)."""
    f, md5 = PRAVILA_FAJLY[kod]
    p = _pravila_put(f)
    if not os.path.isfile(p):                                 # Z118: файла нет ни в закрытой папке, ни в репо — понятная остановка, не голый FileNotFoundError
        raise PA.ne_najden('правила %s' % f)
    b = open(p, 'rb').read()
    if hashlib.md5(b).hexdigest() != md5:
        raise ValueError('задание %s: md5 файла %s не %s — текст советника изменён' % (kod, f, md5[:8]))
    return ' ' + b.decode('utf-8').strip()


sys.path.insert(0, HERE)                                             # запуск `python -I`: своей папки в пути нет
import prompty_aktivnye as PA  # noqa: E402


def zadanie_vladelca(versiya: str) -> str:
    """Текст владельца из `prompty/gemini/<версия>.md` как есть; у активной версии сверяется sha256 из AKTIVNYE.json."""
    return PA.bajty('gemini', versiya).decode('utf-8')


TIPY_FILE = os.path.join(HERE, 'rules', 'tipy_pomeshchenij.json')


def tip_chitatelya(t):
    """Тип задания v3 (по-русски) → код вида читателя, которым пользуются потребители (`rules/tipy_pomeshchenij.json`). «Помещение 3» → other;
    не из списка (в том числе прежние английские коды) — None: значение не меняется."""
    s = re.sub(r'\s+', ' ', str(t or '')).strip()
    if re.fullmatch(r'помещение( (\d+|n))?', s, re.I):
        s = 'Помещение N'
    with open(TIPY_FILE, encoding='utf-8') as fh:
        tipy = {x['tip'].lower(): x['chitatel'] for x in json.load(fh)['tipy']}
    return tipy.get(s.lower())


ZADANIYA = {                                                         # версия → сборка задания (файлы правил читаются только у выбранной)
    'labels7-try': lambda: PROVERKA_PLANA + ZAPRETY_A8 + PROMPT_LABELS5 + FORMAT_PLANA,
    'labels8-try': lambda: PROVERKA_PLANA + ZAPRETY_A8 + PROMPT_LABELS5 + pravila_rf('labels7') + FORMAT_PLANA2,
    # совет 106 § 2.1 (урок 1105): правила 8b — сразу ПОСЛЕ запретов и ДО задания labels5: их исключение («тип можно вывести») идёт за общим запретом
    'labels8b-try': lambda: PROVERKA_PLANA + ZAPRETY_A8 + pravila_rf('labels8b').strip() + ' ' + PROMPT_LABELS5 + FORMAT_PLANA3,
    # labels8c = labels8b слово в слово + концы p1/p2 каждого размера (точки для подтяжки стен, T-20261207-17)
    'labels8c-try': lambda: ZADANIYA['labels8b-try']() + KONCY_RAZMEROV,
}
# задания владельца (T-20261207-32; править только с его согласия, TG 4408) — все версии каталога prompty/gemini: labels9-<версия>-try (T-20261208-12)
ZADANIYA.update({'labels9-%s-try' % v: (lambda v=v: zadanie_vladelca(v)) for v in PA.versii('gemini')})
# версия ЗАДАНИЯ (trace promptVersion, calls.jsonl `versiya`) — активная из prompty/AKTIVNYE.json; замена и откат — tools/ops/prompt_swap.py --gemini
VERSIYA = 'labels9-%s-try' % PA.aktivnye()['gemini']['versiya']


def zadanie(versiya: str | None = None) -> str:
    return ZADANIYA[versiya or VERSIYA]()


PROMPT = zadanie(VERSIYA)
APT_MAX = 20                                                         # больше квартир на листе — не число квартир (мусор ответа)


def _cel(v):
    """Целое 1…APT_MAX (int или float без дробной части; bool — нет) или None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float('inf'), float('-inf')) or v != int(v):
        return None
    v = int(v)
    return v if 1 <= v <= APT_MAX else None


def kvartiry(d):
    """Ответ читателя → копия с "apt" у каждой комнаты и "apartments" (ответ 98б): нет ключа или мусор → 1; квартир не меньше наибольшего apt
    (модель назвала apt 2, а apartments 1 — квартир 2). Не dict — как есть; вход не меняется."""
    if not isinstance(d, dict):
        return d
    d = dict(d)
    rooms = []
    for r in d.get('rooms') if isinstance(d.get('rooms'), list) else []:
        if isinstance(r, dict):
            r = dict(r, apt=_cel(r.get('apt')) or 1)
            kod = tip_chitatelya(r.get('type'))          # T-20261207-32: русский тип задания v3 → код; слова модели — в type_ru
            if kod:
                r.update(type=kod, type_ru=r.get('type'))
        rooms.append(r)
    if 'rooms' in d:
        d['rooms'] = rooms
    d['apartments'] = max([_cel(d.get('apartments')) or 1] + [r['apt'] for r in rooms if isinstance(r, dict)])
    return d


def utc_iso() -> str:
    """Время шага трейса — UTC ISO «…Z» с миллисекундами (как komnaty_tablica.utc_iso; директор 29.11)."""
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def jpeg(path):
    from PIL import Image
    im = Image.open(path)
    if im.mode in ('RGBA', 'LA', 'PA') or (im.mode == 'P' and 'transparency' in im.info):
        rgba = im.convert('RGBA')
        bg = Image.new('RGBA', rgba.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, rgba)
    im = im.convert('RGB')
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=92)
    return buf.getvalue(), im.size


def sheet_path(plans, sid):
    for n in ('plan.jpeg', 'plan.png', 'plan.jpg'):
        p = os.path.join(plans, sid, n)
        if os.path.exists(p):
            return p
    return None


def parse(raw: str):
    """Ответ модели → dict (первый JSON-объект в тексте) или None."""
    m = re.search(r'\{.*\}', raw or '', re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def read_one(sid, plans, out, chat=None, versiya: str | None = None) -> dict:
    """Один вызов читателя по листу → запись журнала {'id','usd','json_ok',…}; ответ — <out>/<id>/labels6-try.json (с "apt"/"apartments", `kvartiry`;
    сырой ответ — raw-T-…). `versiya` — версия задания (мерка), по умолчанию VERSIYA."""
    versiya = versiya or VERSIYA
    PROMPT = zadanie(versiya)  # noqa: N806 — то же имя, что у модуля: текст задания этого вызова
    img = sheet_path(plans, sid)
    data, _wh = jpeg(img)
    if chat is None:
        sys.path.insert(0, os.path.join(HERE, '..', 'scout'))
        import llm_gateway
        chat = llm_gateway.chat
    msg = [{'role': 'user', 'content': [{'type': 'text', 'text': PROMPT},
                                        {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + base64.b64encode(data).decode()}}]}]
    t0 = time.time()
    d = os.path.join(out, sid)
    os.makedirs(d, exist_ok=True)
    params = {'temperature': 0, 'max_tokens': MAX_TOK, 'reasoning_effort': 'low'}
    # шаг трейсинга /try (владелец TG 2011): поля generation_steps, картинка — путём и sha256 (base64 в лог не идёт)
    shag = {'stepName': 'try_labels6', 'kind': 'vision', 'provider': 'vercel-gateway', 'model': MODEL, 'promptId': FAIL, 'promptVersion': versiya,
            'promptText': PROMPT, 'params': params,
            'inputText': json.dumps({'list': sid, 'kartinka': str(img), 'sha256': hashlib.sha256(data).hexdigest(), 'bajt': len(data)}, ensure_ascii=False),
            'startedAt': utc_iso()}
    tr = os.path.join(d, 'trace-try.jsonl')
    try:
        resp = chat(MODEL, msg, timeout=180, tries=3, direct_fallback=False, **params)
    except Exception as e:  # noqa: BLE001 — шаг с ошибкой в трейс, исключение наверх
        open(tr, 'a', encoding='utf-8').write(json.dumps({**shag, 'outputText': None, 'status': 'error', 'errorKind': type(e).__name__,
                                                          'errorMessage': str(e)[:500], 'latencyMs': int((time.time() - t0) * 1000), 'costUsd': 0.0,
                                                          'finishedAt': utc_iso()}, ensure_ascii=False) + '\n')
        raise
    ch = resp['choices'][0]
    usage = resp.get('usage') or {}
    usd = float(usage.get('cost') or usage.get('total_cost') or 0.0)
    raw = ch['message']['content'] or ''
    open(os.path.join(d, 'raw-T-%s.txt' % FAIL), 'w', encoding='utf-8').write(raw)
    j = parse(raw)
    open(tr, 'a', encoding='utf-8').write(json.dumps({**shag, 'outputText': raw, 'status': 'ok' if j is not None else 'error',
                                                      'errorKind': None if j is not None else 'json', 'errorMessage': None,
                                                      'latencyMs': int((time.time() - t0) * 1000), 'costUsd': usd,
                                                      'finishedAt': utc_iso()}, ensure_ascii=False) + '\n')
    if j is not None:
        tmp = os.path.join(d, '.%s.json.tmp' % FAIL)
        json.dump(kvartiry(j), open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(d, '%s.json' % FAIL))
    rec = {'id': sid, 'versiya': versiya, 'finish': ch.get('finish_reason'), 'sec': round(time.time() - t0, 1), 'usd': usd, 'json_ok': j is not None,
           'at': time.strftime('%H:%M:%S')}
    open(os.path.join(d, 'calls.jsonl'), 'a', encoding='utf-8').write(json.dumps(rec, ensure_ascii=False) + '\n')
    open(os.path.join(out, 'ledger-%s.jsonl' % FAIL), 'a', encoding='utf-8').write(json.dumps(rec, ensure_ascii=False) + '\n')
    return rec


def main(argv=None, chat=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--cap', type=float, required=True, help='потолок $ на ЭТОТ запуск')
    ap.add_argument('--plans', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--versiya', default=VERSIYA, choices=sorted(ZADANIYA), help='версия задания (мерка); по умолчанию — VERSIYA')
    ap.add_argument('--stop-otkazov', type=int, default=3, help='стоп после стольких отказов ПОДРЯД (сбой вызова или ответ не JSON)')
    ap.add_argument('ids', nargs='+')
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    zadanie(a.versiya)                                                  # задание собирается до первого платного вызова (md5 файлов правил)
    run_usd = 0.0
    worst = 3000 * PRICE_IN + MAX_TOK * PRICE_OUT                       # худший случай одного вызова
    otkazov = otkazov_vsego = 0
    for sid in a.ids:
        if otkazov >= a.stop_otkazov:
            print('СТОП: %d отказов подряд — дальше не зову' % otkazov)
            break
        if os.path.exists(os.path.join(a.out, sid, '%s.json' % FAIL)):
            print(sid, 'уже есть — пропуск')
            continue
        if not sheet_path(a.plans, sid):
            print(sid, 'нет картинки листа — пропуск')
            continue
        if run_usd + worst > a.cap:
            print(sid, 'ПОТОЛОК: запуск $%.4f из %s, худший случай вызова $%.3f — стоп' % (run_usd, a.cap, worst))
            break
        if a.dry:
            print(sid, 'сухо: худший случай $%.3f' % worst)
            continue
        try:
            rec = read_one(sid, a.plans, a.out, chat, a.versiya)
        except Exception as e:  # noqa: BLE001 — сбой вызова = отказ (шаг с ошибкой уже в трейсе); счётчик подряд решает, идти ли дальше
            otkazov += 1
            otkazov_vsego += 1
            print(sid, 'ОТКАЗ %s: %s' % (type(e).__name__, str(e)[:200]), '| подряд %d' % otkazov, flush=True)
            continue
        run_usd += rec['usd']
        otkazov = 0 if rec['json_ok'] else otkazov + 1
        otkazov_vsego += 0 if rec['json_ok'] else 1
        print(sid, json.dumps(rec, ensure_ascii=False), '| запуск $%.4f' % run_usd, flush=True)
    print('РАСХОД запуска $%.4f из $%s (%s), отказов %d' % (run_usd, a.cap, a.versiya, otkazov_vsego))
    return 0


if __name__ == '__main__':
    sys.exit(main())
