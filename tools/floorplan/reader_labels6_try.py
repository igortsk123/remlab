#!/usr/bin/env python3
"""Читатель подписей листа для таблицы комнат /try — версия задания `labels6-try` (план try-dva-hoda-01 этап 1а; владелец TG 1980:
«OCR пока не надо… достаточно хорошего промпта, как делали ранее, чтоб не выдумывать»).

ОТДЕЛЬНАЯ версия рядом с labels5: задание labels5 (снимок voronka `reader_v2.py`) НЕ меняется — на нём откалиброваны сторож и проверки
Этажей (уроки 1105, 1120, 1123). labels6-try = то же задание labels5 слово в слово (`PROMPT_LABELS5`, тот же вид ответа JSON) + запреты на
выдумку из задания A8 (`proba-perer/ZADANIE-A8.md`): главное правило (только видимое, не уверен — не угадывай), площадь ровно как на листе
(не считать, не округлять), нечитаемая цифра — «?», названия не переводить, нет на листе — пусто.
T-try-ne-plan (ответ советника 97): версия задания `labels7-try` = PROVERKA_PLANA («план ли это», ключи plan/kind/what) + ZAPRETY_A8 + PROMPT_LABELS5 + FORMAT_PLANA;
имена файлов и шага трейса прежние (`FAIL = 'labels6-try'`), чтобы try_etazhi/try_trace/тесты /try не менялись.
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
VERSIYA = 'labels7-try'                                              # версия ЗАДАНИЯ (trace promptVersion, calls.jsonl `versiya`); T-try-ne-plan: + проверка «план ли это»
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

PROMPT = PROVERKA_PLANA + ZAPRETY_A8 + PROMPT_LABELS5 + FORMAT_PLANA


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


def read_one(sid, plans, out, chat=None) -> dict:
    """Один вызов читателя по листу → запись журнала {'id','usd','json_ok',…}; ответ — <out>/<id>/labels6-try.json."""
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
    shag = {'stepName': 'try_labels6', 'kind': 'vision', 'provider': 'vercel-gateway', 'model': MODEL, 'promptId': FAIL, 'promptVersion': VERSIYA,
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
        json.dump(j, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(d, '%s.json' % FAIL))
    rec = {'id': sid, 'versiya': VERSIYA, 'finish': ch.get('finish_reason'), 'sec': round(time.time() - t0, 1), 'usd': usd, 'json_ok': j is not None,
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
    ap.add_argument('ids', nargs='+')
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    run_usd = 0.0
    worst = 3000 * PRICE_IN + MAX_TOK * PRICE_OUT                       # худший случай одного вызова
    for sid in a.ids:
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
        rec = read_one(sid, a.plans, a.out, chat)
        run_usd += rec['usd']
        print(sid, json.dumps(rec, ensure_ascii=False), '| запуск $%.4f' % run_usd, flush=True)
    print('РАСХОД запуска $%.4f из $%s (%s)' % (run_usd, a.cap, VERSIYA))
    return 0


if __name__ == '__main__':
    sys.exit(main())
