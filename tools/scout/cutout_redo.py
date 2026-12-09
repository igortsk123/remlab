#!/usr/bin/env python3
"""ПЕРЕВЫРЕЗКА ВСЕХ ТОВАРОВ ЖИВОГО /demo (T-20261119-104, владелец TG 2098/2102): список → маски на Salad → цепочка у нас → папка на проверку.

ЗАЧЕМ. Владелец: «сначала демо только укомплектовать, вырезать и дать мне на проверку визуально, что косяков нет». Меши не делаем — только вырезка.

УСТРОЙСТВО (три шага, каждый можно гонять отдельно и повторять на той же папке):
  list   — какие товары показывает живое /demo (`demo-data.json`, обход карточек как у `product_names.cards`), у каждого роль, адрес фото (то же
           правило, что у хеша фото и меша: `product_photo_current`, нет — `mesh_photo.photo_sql`) и есть ли вырезка текущей версии (`photo_assessment`).
  masks  — ОДНА машина Salad в режиме `MASK_ONLY` (группа-канарейка `mesh-q-mask-canary`, образ — слой поверх боевого, `salad/image_append.py`):
           нода считает ТОЛЬКО маску BiRefNet (Hunyuan не грузится), мы кладём её рядом (`masks/<sha>.png`, сырая, как пришла). Деньги — по времени
           `running` × тариф группы, потолок `--cap` ($3), стоп по потолку/времени/серии отказов; в конце группа ГАСИТСЯ и проверяется `stopped`.
  chain  — цепочка вырезки `cutout_sync.chain` (гибрид → связность → заливка → чистка ореола → обрезка) по сохранённым маскам, на нашем ЦП: правка цепочки
           после отметок владельца перегоняется БЕЗ новой оплаты Salad. Вырезки — в `cut/<sha>.png` ЭТОЙ папки; боевой кэш `~/scout-scenes/cutouts`
           и таблица `photo_assessment` не трогаются (откат тривиален: ничего не менялось).

Папка прогона — `~/remlab-logs/t104-1119/<метка>/` (метка по умолчанию — время старта; повтор — `--run <метка>`). Всё в ней: products.json, photos/, masks/, cut/,
masks.jsonl (результат каждого фото), chain.jsonl, summary-*.json, log.txt.

  ~/venvs/scout/bin/python cutout_redo.py list
  ~/venvs/scout/bin/python cutout_redo.py masks --run <метка> --trial 5           # проба: 5 товаров (комод, диван, люстра с тросами — первыми)
  ~/venvs/scout/bin/python cutout_redo.py masks --run <метка> --all               # все, чего ещё нет в masks/
  ~/venvs/scout/bin/python ../ops/heavy-slot.sh … cutout_redo.py chain --run <метка> [--only sku,sku]   # цепочка на ЦП — под heavy-slot
  ~/venvs/scout/bin/python cutout_redo.py masks --run <метка> --all --precision fp32 --replicas-start 2 --ladder-to 5 --ladder-min 30 --cap 2 --workers 10
                                                                                  # несколько машин: старт 2, через 30 мин от старта — до 5 (ворота предела `salad_ceiling`),
                                                                                  # деньги — по машино-секундам, держатель в реестре, пересадка при тишине > 10 мин (T-20261208-42)
  ~/venvs/scout/bin/python cutout_redo.py --selftest                              # без сети и базы
"""
import argparse
import base64
import collections
import hashlib
import io
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'salad'))
sys.path.insert(0, os.path.join(HERE, 'render_gpu'))
import mesh_photo as MP        # noqa: E402 — единое правило «какое фото брать»
import product_names as PN     # noqa: E402 — обход карточек демо

# Общее правило чтения фото магазинов: у части PNG огромный текстовый блок метаданных (XMP/описание), Pillow по умолчанию отказывает
# («Decompressed data too large … MAX_TEXT_CHUNK», 1 из 1295, 19.11). Текст нам не нужен, пиксели целы — лимит поднят для всех товаров.
from PIL import PngImagePlugin  # noqa: E402
PngImagePlugin.MAX_TEXT_CHUNK = 256 * 1024 * 1024

ROOT = os.path.expanduser('~/remlab-logs/t104-1119')
DEMO = os.path.expanduser('~/scout-scenes/flat215-demo/demo-data.json')
GROUP = 'mesh-q-mask-canary'
QUEUE = 'mesh-q-mask'
# Первыми в пробе — товары, названные в задании (`--first sku,sku`; ID в коде не держим), затем люстры с тросами (проверка 8-связности T-99) — по роли ниже.
STREAK_MAX = 10              # отказов подряд — стоп (как у `cutout_sync.run_jobs`)
POLL_S = 2.0
PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']


def say(*a) -> None:
    print(time.strftime('%H:%M:%S', time.gmtime()), *a, flush=True)


def db(sql: str) -> list[list[str]]:
    r = subprocess.run(PSQL, capture_output=True, text=True, input=sql)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:400])
    return [ln.split('\x1f') for ln in r.stdout.strip().split('\n') if ln]


def q(v) -> str:
    return 'null' if v is None else "'" + str(v).replace("'", "''") + "'"


def run_dir(label: str | None) -> str:
    d = os.path.join(ROOT, label or time.strftime('%Y%m%d-%H%M%S'))
    for sub in ('photos', 'masks', 'cut'):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    return d


def jl_append(path: str, rec: dict, lock: threading.Lock) -> None:
    with lock, open(path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def jl_read(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    return [json.loads(ln) for ln in open(path, encoding='utf-8') if ln.strip()]


# ------------------------------------------------------------------ list

def demo_cards(path: str = DEMO) -> dict:
    """{sku: карточка} — по одной на товар; sku в форме `shop:id` (в данных демо `sid` — через `_`)."""
    data = json.load(open(path, encoding='utf-8'))
    out = {}
    for c in PN.cards(data):
        out.setdefault(PN.key(c['sid']).replace('_', ':', 1), c)
    return out


def assessor_version() -> str:
    """Версия оценщика — из `salad/preprocess.py` разбором текста (импорт тянет torch; здесь он нужен только шагу chain)."""
    import re
    m = re.search(r"^ASSESSOR_VERSION = '([^']+)'", open(os.path.join(HERE, 'salad', 'preprocess.py'), encoding='utf-8').read(), re.M)
    return m.group(1) if m else 'a1'


def build_list(cards: dict) -> list[dict]:
    """Строка на товар /demo: роль, адрес фото и признак «вырезка текущей версии уже есть». Адреса нет → `photo_url: null` (отказ учтём в отчёте)."""
    vals = ','.join(q(s) for s in cards)
    ppc = {r[0]: (r[1], r[2]) for r in db(f"select sku, image_url, source_sha from product_photo_current where sku in ({vals})") if len(r) == 3}
    prod = {r[0]: (r[1], r[2]) for r in db(
        f"select p.shop_mid||':'||p.external_id, p.cat_role, {MP.photo_sql('p')} from products p "
        f"where p.shop_mid||':'||p.external_id in ({vals})") if len(r) == 3}
    room = {r[0]: (r[1], r[2]) for r in db(
        f"select r.shop_mid||':'||r.external_id, r.role, {MP.photo_sql('r')} from room_catalog r "
        f"where r.shop_mid||':'||r.external_id in ({vals})") if len(r) == 3}
    shas = {s for _, s in ppc.values() if s}
    have = set()
    if shas:
        have = {r[0] for r in db("select source_sha from photo_assessment where assessor_version = " + q(assessor_version())
                                 + " and source_sha in (" + ','.join(q(s) for s in shas) + ')')}
    rows = []
    for sku, c in sorted(cards.items()):
        role = (prod.get(sku) or room.get(sku) or ('', ''))[0] or None
        url = (ppc.get(sku) or (None, None))[0] or (prod.get(sku) or room.get(sku) or ('', ''))[1] or None
        sha = (ppc.get(sku) or (None, None))[1]
        rows.append({'sku': sku, 'sid': c.get('sid'), 'role': role, 'name': c.get('name'), 'name_en': c.get('name_en'), 'shop': c.get('shop'),
                     'price': c.get('price'), 'shop_url': c.get('url'), 'demo_img': c.get('img'), 'photo_url': url,
                     'db_sha': sha, 'has_current': bool(sha and sha in have)})
    return rows


def cmd_list(a) -> int:
    d = run_dir(a.run)
    cards = demo_cards()
    rows = build_list(cards)
    json.dump(rows, open(os.path.join(d, 'products.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    no_url = [r['sku'] for r in rows if not r['photo_url']]
    roles = collections.Counter(r['role'] or '—' for r in rows)
    say(f'папка {d}')
    say(f'товаров /demo: {len(rows)} (карточек в данных: {sum(1 for _ in PN.cards(json.load(open(DEMO, encoding="utf-8"))))}), '
        f'с вырезкой текущей версии: {sum(r["has_current"] for r in rows)}, без адреса фото: {len(no_url)}')
    say('роли:', dict(roles.most_common()))
    return 0


def light_score(rgb) -> float | None:
    """Насколько фото — «светлый товар на белом фоне» (самый трудный случай для вырезки): край кадра почти белый, а сам товар светлый.
    rgb — numpy-массив H×W×3. None — фон не белый (случай не тот). Иначе средняя яркость 0..255 пикселей товара (не белых): чем выше, тем труднее."""
    import numpy as np
    a = np.asarray(rgb).astype(float)
    edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    if edge.mean() < 245 or edge.min() < 200:
        return None
    lum = a.mean(axis=2)
    obj = lum < 245
    if obj.mean() < 0.05:
        return None  # почти пустой кадр
    return float(lum[obj].mean())


def cmd_light(a) -> int:
    """Для каждой роли — светлый товар на белом фоне из живого списка: качаем до `--per` фото роли, берём с наибольшим light_score."""
    from PIL import Image
    import numpy as np
    d = run_dir(a.run)
    rows = json.load(open(os.path.join(d, 'products.json'), encoding='utf-8'))
    best = {}
    for role in a.roles.split(','):
        cand = [r for r in rows if r['role'] == role and r['photo_url']][:a.per]
        scored = []

        def one(r):
            try:
                im = Image.open(io.BytesIO(fetch_photo(r['photo_url']))).convert('RGB')
                im.thumbnail((200, 200))
                return r['sku'], light_score(np.asarray(im))
            except Exception as e:  # noqa: BLE001 — не скачалось: пропуск с причиной
                say(f'  ✗ {r["sku"]}: {type(e).__name__}: {str(e)[:80]}')
                return r['sku'], None
        with ThreadPoolExecutor(max_workers=6) as ex:
            scored = [x for x in ex.map(one, cand) if x[1] is not None]
        scored.sort(key=lambda x: -x[1])
        say(f'{role}: проверено {len(cand)}, на белом фоне {len(scored)}, лучший {scored[0] if scored else None}')
        if scored:
            best[role] = scored[0][0]
    out = os.path.join(d, 'light-pick.json')
    json.dump(best, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(','.join(best.values()))
    return 0


def edge_roughness(alpha):
    """Рваность кромки: сколько «выщербин» (вмятин и щелей до 6 px, которые закрытие кругом r=3 заполняет) приходится на длину кромки.
    alpha — numpy H×W (0..255). Возвращает (оценка, карта выщербин bool). Ровная кромка и острые углы ≈ 0; зубцы, щербинки, щели — растут."""
    import numpy as np
    from scipy import ndimage as ndi
    a = np.asarray(alpha) > 127
    yy, xx = np.ogrid[-3:4, -3:4]
    disk = (xx * xx + yy * yy) <= 9
    notch = ndi.binary_closing(np.pad(a, 4), disk)[4:-4, 4:-4] & ~a
    edge_len = int((a ^ ndi.binary_erosion(a)).sum())
    return float(notch.sum()) / max(1, edge_len), notch


def solidity(alpha) -> float:
    """Доля площади товара в его габаритной рамке: сплошные предметы (диван, комод, ковёр) высокие, ажурные (торшер, люстра) — низкие."""
    import numpy as np
    a = np.asarray(alpha) > 127
    ys, xs = np.where(a)
    return float(a.sum()) / max(1, (ys.max() - ys.min() + 1) * (xs.max() - xs.min() + 1)) if len(ys) else 0.0


LIGHT_MIN = 170  # светлый товар: средняя яркость не-белых пикселей фото ≥ этого (по light_score)


def cmd_edges(a) -> int:
    """Список «светлое на белом» (по яркости фото) и 5 худших кромок крупно: для каждой — окно с наибольшим числом выщербин, ×4, вырезка на тёмном рядом с фото."""
    from PIL import Image
    import numpy as np
    from scipy import ndimage as ndi
    d = run_dir(a.run)
    rows = {r['sku']: r for r in json.load(open(os.path.join(d, 'products.json'), encoding='utf-8'))}
    last = {}
    for ln in open(os.path.join(d, 'chain.jsonl'), encoding='utf-8'):
        try:
            c = json.loads(ln)
        except ValueError:
            continue
        last[c['sku']] = c
    res, fails = [], 0
    for sku, c in last.items():
        if c.get('status') != 'ok' or sku not in rows:
            continue
        try:
            ph = Image.open(os.path.join(d, 'photos', c['sha'] + '.img')).convert('RGB')
            ph.thumbnail((200, 200))
            ls = light_score(np.asarray(ph))
            cut = Image.open(os.path.join(d, 'cut', c['sha'] + '.png')).convert('RGBA')
            rough, _ = edge_roughness(np.asarray(cut)[..., 3])
            sol = solidity(np.asarray(cut)[..., 3])
        except Exception as e:  # noqa: BLE001 — счётчик отказов с причиной
            fails += 1
            say(f'  ✗ {sku}: {type(e).__name__}: {str(e)[:80]}')
            continue
        res.append({'sku': sku, 'sha': c['sha'], 'role': rows[sku].get('role'), 'name': rows[sku].get('name'), 'light': ls, 'rough': round(rough, 4), 'solid': round(sol, 3)})
    light = sorted([r for r in res if r['light'] is not None and r['light'] >= LIGHT_MIN], key=lambda r: -r['rough'])
    json.dump({'light_min': LIGHT_MIN, 'total': len(res), 'light_count': len(light), 'fails': fails, 'light': light, 'all_rough': sorted(res, key=lambda r: -r['rough'])[:30]},
              open(os.path.join(d, 'edges.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    out = os.path.join(d, f'edges-{time.strftime("%H%M")}' + ('-мебель' if a.skip_roles else ''))
    os.makedirs(out, exist_ok=True)
    say(f'проверено {len(res)}, отказов {fails}, «светлое на белом» (яркость ≥ {LIGHT_MIN}): {len(light)}')
    # крупно — только сплошные предметы: у ажурных (торшер, люстра) «щели» между частями — это форма, а не брак
    skip_roles = {x for x in a.skip_roles.split(',') if x}   # --skip-roles: роли, чья «рваность» — рисунок (картины, ковры), а не кромка
    seen_sha: set[str] = set()   # одно фото у нескольких товаров (размеры одного ковра) — показываем один раз
    shown = []
    for r in light:
        if r['solid'] >= a.solid_min and r['sha'] not in seen_sha and r['role'] not in skip_roles:
            seen_sha.add(r['sha'])
            shown.append(r)
    shown = shown[: a.top]
    for i, r in enumerate(shown, 1):
        cut = Image.open(os.path.join(d, 'cut', r['sha'] + '.png')).convert('RGBA')
        _, diff = edge_roughness(np.asarray(cut)[..., 3])
        dens = ndi.uniform_filter(diff.astype(float), size=41)
        cy, cx = np.unravel_index(int(np.argmax(dens)), dens.shape)
        W, H = 200, 120
        x0 = int(min(max(0, cx - W // 2), max(0, cut.width - W)))
        y0 = int(min(max(0, cy - H // 2), max(0, cut.height - H)))
        box = (x0, y0, min(cut.width, x0 + W), min(cut.height, y0 + H))
        bg = Image.new('RGBA', cut.size, (27, 27, 31, 255))
        bg.alpha_composite(cut)
        plain = bg.convert('RGB')
        marked = np.asarray(plain).copy()
        marked[diff] = (255, 40, 40)  # выщербины — красным (сверка для глаза; сам кадр сверху без разметки)
        sz = ((box[2] - box[0]) * 4, (box[3] - box[1]) * 4)
        crop = plain.crop(box).resize(sz, Image.NEAREST)
        mcrop = Image.fromarray(marked).crop(box).resize(sz, Image.NEAREST)
        sheet = Image.new('RGB', (crop.width, crop.height * 2 + 6), (90, 90, 90))
        sheet.paste(crop, (0, 0))
        sheet.paste(mcrop, (0, crop.height + 6))
        fn = os.path.join(out, f'{i}-{r["role"] or "x"}-rough{r["rough"]}.png')
        sheet.save(fn)
        say(f'  {i}. {r["role"]} {r["sku"]} рваность {r["rough"]} сплошность {r["solid"]} яркость {r["light"]:.0f} → {fn}')
    return 0


# ------------------------------------------------------------------ masks (Salad)

def classify(out: dict | None, raw_sha: str, want: str | None = None) -> tuple[str, str]:
    """Ответ ноды → ('ok'|'moved'|'fail', причина). Чистая: маска есть и sha совпал — ok; фото подменили — moved; прочее — fail с причиной."""
    if not isinstance(out, dict):
        return 'fail', 'нет ответа воркера'
    st = out.get('status')
    if st != 'mask':
        return 'fail', f'{st}: {str(out.get("error") or "")[:160]}'
    if not out.get('mask_png_b64'):
        return 'fail', 'mask: пустая маска'
    if want and out.get('precision') != want:       # попросили fp32, а старый образ молча посчитал fp16 — такую маску не берём
        return 'fail', f'нода не вернула precision={want} (образ без fp32-режима?)'
    if out.get('sha256') != raw_sha:
        return 'moved', f'фото изменилось (наш sha {raw_sha[:8]}, у ноды {str(out.get("sha256"))[:8]})'
    return 'ok', ''


STALL_S = 600                # нет ни одного итога задания дольше — пересадка нод (T-20261208-42, директор)
REALLOC_MAX = 4              # пересадок за прогон; не помогли — стоп
LADDER_RETRY_S = 300         # ворота предела отказали — спросить ещё раз через столько


def patch_replicas(MG, group: str, n: int) -> tuple[int, dict]:
    """Число машин группы: PATCH `replicas`. Salad принимает только merge-patch (обычный json отвечает 415, 09.12). → (HTTP, тело ошибки)."""
    import urllib.error
    import urllib.request
    req = urllib.request.Request(f'{MG.API}/{group}', data=json.dumps({'replicas': n}).encode(), method='PATCH',
                                 headers={'Salad-Api-Key': os.environ['SALAD_API_KEY'], 'User-Agent': 'remlab-mesh/1.0', 'Content-Type': 'application/merge-patch+json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, {}
    except urllib.error.HTTPError as e:
        return e.code, {'error': e.read()[:200].decode('utf-8', 'replace')}


def ladder_due(now: float, ladder_at: float, cur: int, to: int, pending: bool) -> bool:
    """Пора ли поднимать группу до `to` машин: ступень задана, ещё не поднята, срок вышел и работа осталась."""
    return bool(to) and cur < to and pending and now >= ladder_at


def accrue(paid_s: float, last_t: float, now: float, running: int) -> float:
    """Деньги считаются по машино-секундам: сколько машин было `running` за прошедший круг (одна машина — как раньше)."""
    return paid_s + max(0.0, now - last_t) * max(0, running)


def stalled(now: float, last_progress: float, ready: int, running: int, pending: bool) -> bool:
    """Нет хода: машины running и ready, работа осталась, а итогов заданий нет дольше STALL_S."""
    return bool(pending and ready and running and now - last_progress > STALL_S)


def cost_usd(paid_s: float, price_h: float) -> float:
    return paid_s / 3600.0 * price_h


def pick_trial(rows: list[dict], n: int, first: tuple = ()) -> list[dict]:
    """Проба: названные в задании товары, затем люстры, затем разные роли по одному — чтобы увидеть и массивное, и тонкое."""
    by = {r['sku']: r for r in rows if r['photo_url']}
    out = [by[s] for s in first if s in by]
    seen = {r['sku'] for r in out}
    for want in ('комод', 'диван', 'люстра', 'торшер', 'ковёр', 'стул', 'кровать', 'ваза'):
        for r in rows:
            if len(out) >= n:
                break
            if r['photo_url'] and r['sku'] not in seen and r['role'] == want:
                out.append(r)
                seen.add(r['sku'])
                break
    for r in rows:
        if len(out) >= n:
            break
        if r['photo_url'] and r['sku'] not in seen:
            out.append(r)
            seen.add(r['sku'])
    return out[:n]


def fetch_photo(url: str, tries: int = 3) -> bytes:
    import cutout_sync as CS
    last = None
    for i in range(tries):
        try:
            return CS.fetch(url, 60)
        except Exception as e:  # noqa: BLE001 — повтор, затем отказ с причиной (в счётчик)
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f'скачивание: {type(last).__name__}: {str(last)[:100]}')


def cmd_masks(a) -> int:
    import bench_run as BR
    import migrate_groups as MG
    import queue_run as QR
    import salad_groups as SG
    MG.env_from_file()
    # Замок конвейера на время прогона: по нему heartbeat.sh (крон, раз в 3 мин) ставит на сервере отметку жизни. Без неё «мёртвая рука»
    # сервера (infra/server/salad-deadman.py) через 30 мин гасит любую группу `mesh-*`, где есть машины, — даже пока нода только качает
    # образ (так погасла группа полного прогона 19.11 в 22:31, отметка стояла с 21:54). 'busy' — замок держит чужой конвейер, отметка и так идёт.
    lock = QR.hold_lock()
    say(f'замок конвейера для отметки жизни (мёртвая рука сервера): {lock}')
    if lock == 'none':
        sys.exit('замок не открылся — сервер погасит группу через 30 мин; чини ~/scout-scenes/.batch_show.lock')
    d = run_dir(a.run)
    rows = json.load(open(os.path.join(d, 'products.json'), encoding='utf-8'))
    done = {r['sha'] for r in jl_read(os.path.join(d, 'masks.jsonl')) if r.get('status') == 'ok'}
    todo = pick_trial(rows, a.trial, tuple(x for x in a.first.split(',') if x)) if a.trial else [r for r in rows if r['photo_url']]
    price = SG.price(a.group)
    import holder_registry as HR
    import node_health as NH
    HR.write(a.group)     # держатель группы (задача — REMLAB_TASK из окружения): сторож salad_live знает, чья она и жив ли драйвер
    if not price:
        sys.exit(f'{a.group}: нет цены в rules/salad-groups.json — деньги без цены не считаем')
    lock = threading.Lock()
    mpath = os.path.join(d, 'masks.jsonl')
    have = {r['sku'] for r in jl_read(mpath) if r.get('status') == 'ok'}
    stat = collections.Counter()
    reasons = collections.Counter()
    state = {'streak': 0, 'stop': None}

    def one(r: dict) -> None:
        if state['stop']:
            stat['skipped'] += 1
            return
        sku = r['sku']
        try:
            raw = fetch_photo(r['photo_url'])
        except Exception as e:  # noqa: BLE001
            return fail(r, None, f'photo: {e}')
        sha = hashlib.sha256(raw).hexdigest()
        if sha in done or os.path.exists(os.path.join(d, 'masks', sha + '.png')):
            stat['already'] += 1
            # то же фото (байт в байт) у другого товара (размеры одного ковра, цвета одной кровати): маска общая, но товару нужна своя
            # строка «sku → sha», иначе цепочка и страница его не увидят (19.11: 50 из 1295 товаров выпали)
            if sku not in have:
                jl_append(mpath, {'sku': sku, 'sha': sha, 'status': 'ok', 'dup_photo': True, 'photo_url': r['photo_url']}, lock)
            return
        open(os.path.join(d, 'photos', sha + '.img'), 'wb').write(raw)
        for attempt in (1, 2):
            qid, why = QR.submit(a.queue, {'sku': sku, 'image_url': r['photo_url'], 'role': r['role'], **({'mask_precision': a.precision} if a.precision else {})},
                                 {'t': 'T-104', 'sku': sku})
            if not qid:
                reason = f'submit: {why}'
                continue
            out = wait_job(a.queue, qid)
            st, reason = classify(out, sha, a.precision)
            if st == 'ok':
                open(os.path.join(d, 'masks', sha + '.png'), 'wb').write(base64.b64decode(out['mask_png_b64']))
                with lock:
                    stat['ok'] += 1
                    state['streak'] = 0
                jl_append(mpath, {'sku': sku, 'sha': sha, 'status': 'ok', 'secs': out.get('secs'), 'photo_url': r['photo_url'],
                                  **({'node': {k: out.get(k) for k in ('precision', 'device', 'torch', 'weights')}} if a.precision else {})}, lock)
                return
            if st == 'moved':
                break
        return fail(r, sha, reason)

    def fail(r, sha, reason) -> None:
        with lock:
            stat['fail'] += 1
            reasons[reason.split(':')[0][:40] + ':' + reason.split(':', 1)[-1][:60]] += 1
            state['streak'] += 1
            if state['streak'] >= STREAK_MAX and not state['stop']:
                state['stop'] = f'{STREAK_MAX} отказов подряд — последний: {r["sku"]}: {reason}'
        jl_append(mpath, {'sku': r['sku'], 'sha': sha, 'status': 'fail', 'error': reason, 'photo_url': r['photo_url']}, lock)
        say(f'  ✗ {r["sku"]}: {reason}')

    def wait_job(queue: str, qid: str) -> dict | None:
        t0 = time.time()
        while time.time() - t0 < a.job_max_s:
            code, qj = QR.get(queue, qid)
            if code == 200 and qj.get('status') in ('succeeded', 'failed', 'cancelled'):
                return QR.to_result(qj, {'sku': None})
            time.sleep(POLL_S)
        QR.cancel(queue, qid)
        return {'status': 'transport_failed', 'error': f'queue/timeout {a.job_max_s:.0f} c'}

    say(f'к вырезке масок: {len(todo)} (папка {d}, группа {a.group}, тариф ${price}/ч, потолок ${a.cap})')
    code, g = MG.api(f'/{a.group}')
    st0 = (g.get('current_state') or {}).get('status') if code == 200 else None
    if st0 != 'stopped' and not a.adopt:
        sys.exit(f'группа {a.group}: статус {st0!r}, нужен stopped (создаётся/уже запущена) — не стартую')
    t_start = time.time()
    if a.adopt:
        say(f'группа уже запущена (статус {st0}) — подхватываю без нового /start (деньги считаю с первого running)')
    else:
        import salad_ceiling as SC                                 # предел живых машин Salad перед /start (T-20261124-58/2)
        if a.replicas_start:
            okc, why = SC.admit(MG, a.group, a.replicas_start)
            say(why)
            if not okc:
                HR.clear(a.group)
                sys.exit(1)
            code, _ = patch_replicas(MG, a.group, a.replicas_start)
            code2, g2 = MG.api(f'/{a.group}')
            say(f'реплик на старте {a.replicas_start}: PATCH HTTP {code}, GET реплик {g2.get("replicas")}')
            if code >= 300 or g2.get('replicas') != a.replicas_start:
                HR.clear(a.group)
                sys.exit('реплики не выставились — не стартую')
        okc, why = SC.admit(MG, a.group, a.replicas_start or None)
        say(why)
        if not okc:
            sys.exit(1)
        code, _ = MG.api(f'/{a.group}/start', 'POST')
        say('start HTTP', code)
        if code >= 300:
            sys.exit(1)
    run_since, paid, stopped_by, ok_stop = None, 0.0, None, False
    last_t, last_prog, prog_n, cur_rep, reallocs = time.time(), time.time(), 0, a.replicas_start or 1, 0
    ladder_at = t_start + a.ladder_min * 60
    pool = ThreadPoolExecutor(max_workers=a.workers)
    futs = []
    try:
        while True:
            t = time.time()
            c, stt, cnt = BR.group_state(a.group)
            HR.beat(a.group)
            nrun = (cnt or {}).get('running_count', 0) if isinstance(cnt, dict) else 0
            ready = QR.ready_by_group([a.group])[a.group]
            _, ins = BR.instances(a.group)
            if any(i.get('state') == 'running' for i in ins) and run_since is None:
                run_since = t
                say(f'первый running: t+{t - t_start:.0f} с от /start')
            paid = accrue(paid, last_t, t, nrun)                  # деньги — по машино-секундам (машин может быть несколько)
            last_t = t
            pending = bool(futs) and not all(f.done() for f in futs)
            if stat['ok'] + stat['fail'] != prog_n:
                prog_n, last_prog = stat['ok'] + stat['fail'], t
            if ladder_due(t, ladder_at, cur_rep, a.ladder_to, pending):
                okl, whyl = SC.admit(MG, a.group, a.ladder_to)
                say(f'лестница {cur_rep} → {a.ladder_to}: {whyl}')
                if okl:
                    codel, _ = patch_replicas(MG, a.group, a.ladder_to)
                    say(f'лестница: PATCH replicas={a.ladder_to} HTTP {codel}')
                    if codel < 300:
                        cur_rep = a.ladder_to
                    else:
                        ladder_at = t + LADDER_RETRY_S
                else:
                    ladder_at = t + LADDER_RETRY_S
            if stalled(t, last_prog, ready, nrun, pending):
                _, insts = BR.instances(a.group)
                for i in insts:
                    if i.get('state') == 'running' and reallocs < REALLOC_MAX and NH.take_cull_slot(1):
                        NH.reallocate(a.group, i['id'], f'нет хода по маскам > {STALL_S // 60} мин')
                        reallocs += 1
                say(f'нет хода > {STALL_S // 60} мин (ready {ready}, running {nrun}) — пересадка нод, всего {reallocs}')
                last_prog = t
                if reallocs >= REALLOC_MAX:
                    stopped_by = f'нет хода: {REALLOC_MAX} пересадки не помогли'
                    break
            if stt in ('failed',):
                stopped_by = f'группа в статусе {stt}'
                break
            if ready and not futs:
                say(f'машина готова (ready={ready}) — кладу задания')
                futs = [pool.submit(one, r) for r in todo]
            if futs and all(f.done() for f in futs):
                stopped_by = 'готово'
                break
            if state['stop']:
                stopped_by = state['stop']
                break
            if cost_usd(paid, price) >= a.cap:
                stopped_by = f'потолок денег ${a.cap}'
                break
            if run_since is None and t - t_start > a.ready_max_s:
                stopped_by = f'за {a.ready_max_s / 60:.0f} мин машина не вышла в running (платили 0)'
                break
            if run_since is not None and not ready and t - run_since > a.ready_max_s:
                stopped_by = f'running есть, но ready нет {a.ready_max_s / 60:.0f} мин (прогрев не прошёл) — причина в журнале контейнера'
                break
            if int(t - t_start) % 60 < 10:
                say(f'ход: статус {stt} {cnt}, ready {ready}, ok {stat["ok"]}, отказов {stat["fail"]}, платных минут {paid / 60:.1f} (≈${cost_usd(paid, price):.3f})')
            time.sleep(10)
    finally:
        state['stop'] = state['stop'] or (stopped_by or 'прервано')
        pool.shutdown(wait=True, cancel_futures=True)
        ok_stop = BR.stop_and_verify(a.group)
        if ok_stop:
            HR.clear(a.group)
    summary = {'group': a.group, 'todo': len(todo), 'ok': stat['ok'], 'fail': stat['fail'], 'already': stat['already'], 'skipped': stat['skipped'],
               'reasons': dict(reasons), 'running_s': round(paid, 1), 'price_usd_h': price, 'cost_usd_est': round(cost_usd(paid, price), 3),
               'stopped_by': stopped_by, 'stop_verified': ok_stop, 'to_first_running_s': round(run_since - t_start, 1) if run_since else None}
    json.dump(summary, open(os.path.join(d, f'summary-masks-{time.strftime("%H%M%S")}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    say('ИТОГ', json.dumps(summary, ensure_ascii=False))
    return 0 if ok_stop and not stat['fail'] else 2


# ------------------------------------------------------------------ chain (наш ЦП)

def cmd_dups(a) -> int:
    """Достроить `masks.jsonl` для товаров с общим фото: sha фото уже есть в masks/, строки у товара нет. Salad не нужен (фото тянем с магазина)."""
    d = run_dir(a.run)
    rows = json.load(open(os.path.join(d, 'products.json'), encoding='utf-8'))
    mpath = os.path.join(d, 'masks.jsonl')
    have = {r['sku'] for r in jl_read(mpath) if r.get('status') == 'ok'}
    lock = threading.Lock()
    stat = collections.Counter()
    for r in rows:
        if r['sku'] in have or not r['photo_url']:
            continue
        try:
            sha = hashlib.sha256(fetch_photo(r['photo_url'])).hexdigest()
        except Exception as e:  # noqa: BLE001
            stat['fail'] += 1
            say(f'  ✗ {r["sku"]}: photo: {e}')
            continue
        if not os.path.exists(os.path.join(d, 'masks', sha + '.png')):
            stat['no_mask'] += 1
            say(f'  ✗ {r["sku"]}: маски этого фото нет — нужна проба через Salad, не дубль')
            continue
        jl_append(mpath, {'sku': r['sku'], 'sha': sha, 'status': 'ok', 'dup_photo': True, 'photo_url': r['photo_url']}, lock)
        stat['added'] += 1
    say(f'дубли фото: добавлено {stat["added"]}, без маски {stat["no_mask"]}, отказов {stat["fail"]}')
    return 1 if stat['fail'] or stat['no_mask'] else 0


def cmd_chain(a) -> int:
    from PIL import Image
    import cutout_sync as CS
    from photo_fit import verdict_from_metrics
    d = run_dir(a.run)
    rows = json.load(open(os.path.join(d, 'products.json'), encoding='utf-8'))
    only = set(a.only.split(',')) if a.only else None
    ok_masks = {r['sku']: r['sha'] for r in jl_read(os.path.join(d, 'masks.jsonl')) if r.get('status') == 'ok'}
    todo = [r for r in rows if r['sku'] in ok_masks and (not only or r['sku'] in only)]
    lock = threading.Lock()
    cpath = os.path.join(d, 'chain.jsonl')
    stat = collections.Counter()
    say(f'цепочка по сохранённым маскам: {len(todo)} (папка {d}, потоков {a.workers})')

    def one(r: dict) -> None:
        sku, sha = r['sku'], ok_masks[r['sku']]
        try:
            src = Image.open(os.path.join(d, 'photos', sha + '.img')).convert('RGB')
            mask = Image.open(os.path.join(d, 'masks', sha + '.png')).convert('L')
            if mask.size != src.size:
                mask = mask.resize(src.size, Image.LANCZOS)
            net = src.convert('RGBA')
            net.putalpha(mask)
            cut, info = CS.chain(src, net, role=r['role'])
            cut.save(os.path.join(d, 'cut', sha + '.png'))
            verdict, reason = verdict_from_metrics(r['role'], info)[:2]
            rec = {'sku': sku, 'sha': sha, 'status': 'ok', 'verdict': verdict, 'reason': reason, 'cut_wh': list(cut.size), 'frame_wh': list(src.size),
                   'mask_verdict': info.get('verdict'), 'hybrid_error': info.get('hybrid_error')}
            if getattr(a, 'guards', False):
                import numpy as np
                import cutout_guards as CG
                # измерительный инструмент: тот же `evaluate`, что и тень; исходник и смещение вырезки — из этого прогона
                rec['guards'] = CG.evaluate(r['role'], np.asarray(cut.convert('RGBA')), np.asarray(src),
                                            (info.get('photo') or {}).get('object_xy'))
            with lock:
                stat['ok'] += 1
        except Exception as e:  # noqa: BLE001 — отказ считаем и пишем с причиной
            rec = {'sku': sku, 'sha': sha, 'status': 'fail', 'error': f'{type(e).__name__}: {str(e)[:160]}'}
            with lock:
                stat['fail'] += 1
            say(f'  ✗ {sku}: {rec["error"]}')
        jl_append(cpath, rec, lock)

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        list(ex.map(one, todo))
    say(f'цепочка: готово {stat["ok"]}, отказов {stat["fail"]}')
    return 0 if not stat['fail'] else 2


# ------------------------------------------------------------------ selftest / main

def _selftest() -> int:
    bad = 0

    def ok(name: str, cond: bool) -> None:
        nonlocal bad
        print(('  ✓ ' if cond else '  ✗ ') + name)
        bad += 0 if cond else 1

    sha = hashlib.sha256(b'x').hexdigest()
    good = {'status': 'mask', 'sha256': sha, 'mask_png_b64': 'AAAA'}
    ok('маска и sha совпали — ok', classify(good, sha)[0] == 'ok')
    ok('sha разошёлся — moved (фото подменили)', classify({**good, 'sha256': 'ff' * 32}, sha)[0] == 'moved')
    ok('input_failed — fail с причиной', classify({'status': 'input_failed', 'error': 'HTTP 404'}, sha) == ('fail', 'input_failed: HTTP 404'))
    ok('пустой ответ и пустая маска — fail', classify(None, sha)[0] == 'fail' and classify({**good, 'mask_png_b64': ''}, sha)[0] == 'fail')
    ok('деньги: 30 мин по $0.10/ч = $0.05', abs(cost_usd(1800, 0.10) - 0.05) < 1e-9)
    rows = [{'sku': s, 'role': r, 'photo_url': 'u'} for s, r in [('a', 'диван'), ('s_komod', 'комод'), ('s_divan', 'диван'),
                                                                 ('l1', 'люстра'), ('l2', 'люстра'), ('t', 'торшер'), ('n', None)]]
    p = pick_trial(rows, 5)
    ok('проба по ролям: комод, диван, люстра (тросы), торшер, затем любой; ровно 5', [r['role'] for r in p][:4] == ['комод', 'диван', 'люстра', 'торшер'] and len(p) == 5)
    ok('--first: названные товары идут первыми', [r['sku'] for r in pick_trial(rows, 5, ('l2', 'n'))][:2] == ['l2', 'n'])
    ok('проба без фото-адреса такие товары пропускает', len(pick_trial([{'sku': 'z', 'role': 'диван', 'photo_url': None}], 3)) == 0)
    import numpy as np
    white = np.full((40, 40, 3), 255, dtype=np.uint8)
    light = white.copy(); light[10:30, 10:30] = (225, 220, 210)
    dark = white.copy(); dark[10:30, 10:30] = (60, 50, 40)
    grey_bg = np.full((40, 40, 3), 128, dtype=np.uint8)
    ok('светлый товар на белом — оценка выше тёмного', light_score(light) is not None and light_score(dark) is not None and light_score(light) > light_score(dark))
    ok('серый фон и пустой кадр — не тот случай (None)', light_score(grey_bg) is None and light_score(white) is None)
    rough_smooth, _ = edge_roughness(np.pad(np.full((30, 30), 255, dtype=np.uint8), 10))
    jag = np.pad(np.full((30, 30), 255, dtype=np.uint8), 10)
    jag[10, 12:20] = 0
    jag[10, 22:25] = 0
    jag[9, 14] = 255
    rough_jag, _ = edge_roughness(jag)
    ok('рваность: ровный прямоугольник = 0, с выщербинами больше', rough_smooth == 0 and rough_jag > 0)
    ok('сплошность: прямоугольник 1.0, тонкая линия мала', solidity(np.pad(np.full((30, 30), 255, dtype=np.uint8), 10)) == 1.0 and solidity(np.pad(np.full((2, 30), 255, dtype=np.uint8), 10)) <= 1.0)
    from PIL import Image
    big = io.BytesIO()
    meta = PngImagePlugin.PngInfo()
    meta.add_text('xmp', 'x' * (3 * 1024 * 1024), zip=True)  # текстовый блок 3 МБ — дефолтный лимит Pillow (1 МБ) его не читает
    Image.new('RGB', (8, 8), (200, 200, 200)).save(big, 'PNG', pnginfo=meta)
    try:
        Image.open(io.BytesIO(big.getvalue())).convert('RGB')
        got = True
    except ValueError:
        got = False
    ok('PNG с огромным текстовым блоком метаданных открывается (общее правило чтения фото)', got)
    # --- лестница машин, деньги по машино-секундам, пересадка (T-20261208-42)
    ok('лестница: срок вышел, работа есть, ступень не поднята → пора', ladder_due(100, 90, 2, 5, True))
    ok('лестница: срок не вышел → не пора', not ladder_due(80, 90, 2, 5, True))
    ok('лестница: уже на верхней ступени → не пора', not ladder_due(100, 90, 5, 5, True))
    ok('лестница: работы не осталось → не пора', not ladder_due(100, 90, 2, 5, False))
    ok('лестница: ступень не задана (0) → не пора', not ladder_due(100, 90, 1, 0, True))
    ok('деньги: 2 машины × 30 с = 60 машино-секунд', accrue(0.0, 100.0, 130.0, 2) == 60.0)
    ok('деньги: 0 машин running — не копится (ждём прогрев бесплатно)', accrue(5.0, 100.0, 130.0, 0) == 5.0)
    ok('деньги: время назад не отнимает', accrue(5.0, 130.0, 100.0, 3) == 5.0)
    ok('деньги: одна машина — как прежде (секунды работы)', accrue(0.0, 0.0, 144.0, 1) == 144.0 and cost_usd(accrue(0.0, 0.0, 3600.0, 5), 0.1) == 0.5)
    ok('пересадка: running+ready, работа есть, итогов нет > 10 мин → да', stalled(1000, 300, 1, 2, True))
    ok('пересадка: итог был недавно → нет', not stalled(1000, 700, 1, 2, True))
    ok('пересадка: машина не ready (прогрев) → нет', not stalled(1000, 300, 0, 2, True))
    ok('пересадка: работы не осталось → нет', not stalled(1000, 300, 1, 2, False))
    import types as _types
    import urllib.request as _ur
    seen = {}

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *e):
            return False

    def fake_open(req, timeout=0):
        seen['m'], seen['ct'], seen['body'], seen['url'] = req.get_method(), req.get_header('Content-type'), req.data, req.full_url
        return _Resp()
    real_open, key0 = _ur.urlopen, os.environ.get('SALAD_API_KEY')
    os.environ['SALAD_API_KEY'] = 'k'
    _ur.urlopen = fake_open
    try:
        code, _ = patch_replicas(_types.SimpleNamespace(API='https://x/g'), 'grp', 5)
    finally:
        _ur.urlopen = real_open
        if key0 is None:
            os.environ.pop('SALAD_API_KEY')
        else:
            os.environ['SALAD_API_KEY'] = key0
    ok('PATCH реплик: метод, merge-patch (иначе Salad даёт 415), тело, адрес', code == 200 and seen['m'] == 'PATCH' and seen['ct'] == 'application/merge-patch+json'
       and json.loads(seen['body']) == {'replicas': 5} and seen['url'] == 'https://x/g/grp')
    print('ИТОГ:', 'ВСЁ ЗЕЛЁНОЕ' if not bad else f'{bad} провалов')
    return 1 if bad else 0


def main() -> int:
    if '--selftest' in sys.argv:
        return _selftest()
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('list', 'masks', 'chain', 'light', 'edges', 'dups'):
        p = sub.add_parser(name)
        p.add_argument('--run', default=None, help='метка папки прогона (по умолчанию — время старта)')
    m = sub.choices['masks']
    m.add_argument('--trial', type=int, default=0, help='проба: N товаров')
    m.add_argument('--first', default='', help='sku через запятую: идут в пробе первыми (названные в задании)')
    m.add_argument('--adopt', action='store_true', help='группа уже запущена прошлым прогоном этого драйвера (его убили до готовности): без нового /start')
    m.add_argument('--all', action='store_true')
    m.add_argument('--group', default=GROUP)
    m.add_argument('--replicas-start', type=int, default=0, help='сколько машин на старте (PATCH replicas до /start); 0 — как создана группа')
    m.add_argument('--ladder-to', type=int, default=0, help='лестница: до скольких машин поднять через --ladder-min мин от старта (ворота предела `salad_ceiling`); 0 — без лестницы')
    m.add_argument('--ladder-min', type=float, default=30)
    m.add_argument('--precision', choices=('fp32',), default=None, help='fp32 — маска в float32, как на ядрах (T-20261208-42); без ключа — прежний fp16 образа')
    m.add_argument('--queue', default=QUEUE)
    m.add_argument('--cap', type=float, default=3.0, help='потолок денег, $')
    m.add_argument('--workers', type=int, default=4)
    m.add_argument('--job-max-s', type=float, default=900)
    m.add_argument('--ready-max-s', type=float, default=5400, help='сколько ждать running/ready, с (холодная закачка образа — до ~60 мин)')
    ed = sub.choices['edges']
    ed.add_argument('--solid-min', dest='solid_min', type=float, default=0.35, help='крупно показывать только предметы с долей площади в рамке не ниже')
    ed.add_argument('--skip-roles', dest='skip_roles', default='', help='роли через запятую, которые не показывать крупно')
    ed.add_argument('--top', type=int, default=5, help='сколько худших кромок показать крупно')
    lt = sub.choices['light']
    lt.add_argument('--roles', default='комод,диван,люстра,торшер,ковёр', help='роли через запятую')
    lt.add_argument('--per', type=int, default=25, help='сколько фото роли смотреть')
    c = sub.choices['chain']
    c.add_argument('--only', default=None)
    c.add_argument('--workers', type=int, default=4)
    c.add_argument('--guards', action='store_true', help='сторожа паспортов (К1/К3) по роли: метрики и вердикты в chain.jsonl (поле guards); в БД не пишет')
    a = ap.parse_args()
    if a.cmd == 'masks' and not (a.trial or a.all):
        sys.exit('нужен --trial N или --all')
    return {'list': cmd_list, 'masks': cmd_masks, 'chain': cmd_chain, 'light': cmd_light, 'edges': cmd_edges, 'dups': cmd_dups}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
