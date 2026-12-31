#!/usr/bin/env python3
"""photo_same — «та же картинка?» для привязки меша к фото товара (T-20261209-04, a2, ветка t04-a2-photohash).

ЗАЧЕМ. Привязка меша (`room_bindings.asset_of`) годна, пока хеш БАЙТОВ текущего фото совпадает с хешем фото, по которому
сделан меш (`ok(sha16)`). Магазин перезалил те же картинки на другой хост (cdn0.divan.ru → cdn.servicecdn.ru): байты другие,
картинка та же — и 40 из 40 кроватей/тумб спальни стали `photo_changed`, спальня пустела («нет товаров»). Меш при этом верен.
ПРАВИЛО (одно, без списков товаров). Привязка остаётся годной, если фото ревизии меша и текущее фото — ОДНА картинка:
  • перцептивный хеш pHash (DCT 32→8×8) и dHash (9×8) на сером, фон — белый: расстояния из 64 бит ≤ P_MAX и ≤ D_MAX;
  • цвет предмета: средний цвет не-белых пикселей отличается не больше COLOUR_MAX по каждому каналу (серый хеш цвета не
    видит — тот же диван другого цвета НЕ та же картинка).
Иначе — `photo_changed`, как раньше. Порог — по разметке глазом (`photohash/*.png` в отчёте): те же картинки 0…6 / 0…6,
перекроенные и другие — от 14 и выше (по худшему из двух хешей); пограничное (кадр другого масштаба того же товара,
тень) отклоняется — это безопасная сторона: лишняя блокировка = как сейчас, лишнее пропускание = чужой меш на товаре.
КЭШ. Хеши лежат в `~/scout-scenes/photo-phash.json`, ключ — sha байтов картинки (`source_sha` текущего фото; у ревизии меша —
sha её `input.png`). Пишет их тот, кто и так держит байты: `photo_hash._hash_rows` (текущее фото, бесплатно, без второй
загрузки) и `photo_same.py --fill` (досчитать недостающее: фото ревизий — с диска, текущие — скачать). Сторож
(`room_bindings.load_facts`) только ЧИТАЕТ кэш: хеша нет — «не знаю» → `photo_changed` (закрыто, как до правила).

    python tools/scout/photo_same.py --selftest      # тест без сети и без БД
    python tools/scout/photo_same.py --fill [--limit N] [--dry]   # досчитать хеши для привязок с photo_changed
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

P_MAX = 10          # pHash: расстояние из 64
D_MAX = 12          # dHash: расстояние из 64
COLOUR_MAX = 24     # цвет предмета: макс. разница по каналу R/G/B из 255
BG = 235            # пиксель светлее по всем каналам — фон/блик (фон кадров товара белый)
CACHE = os.path.expanduser(os.environ.get('PHOTO_PHASH_CACHE', '~/scout-scenes/photo-phash.json'))


def _img(data: bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGBA', im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        im = bg
    return im.convert('RGB')


def _dct_basis(n: int = 32):
    import numpy as np
    return np.cos(np.pi / n * (np.arange(n)[:, None] + 0.5) * np.arange(n)[None, :])


def hashes(data: bytes) -> dict:
    """Байты картинки → {'p': 16 hex (64 бита pHash), 'd': 16 hex (dHash), 'c': [R, G, B] средний цвет не-фона | None}."""
    import numpy as np
    from PIL import Image
    im = _img(data)
    g = im.convert('L')
    a = np.asarray(g.resize((32, 32), Image.LANCZOS), dtype=np.float64)
    B = _dct_basis(32)
    blk = (B.T @ a @ B)[:8, :8].flatten()
    p = blk > np.median(blk[1:])
    b = np.asarray(g.resize((9, 8), Image.LANCZOS), dtype=np.float64)
    d = (b[:, 1:] > b[:, :-1]).flatten()
    rgb = np.asarray(im.resize((64, 64), Image.LANCZOS), dtype=np.float64).reshape(-1, 3)
    fg = rgb[~(rgb.min(axis=1) > BG)]
    c = [round(float(x), 1) for x in fg.mean(axis=0)] if len(fg) >= 20 else None
    return {'p': _hex(p), 'd': _hex(d), 'c': c}


def _hex(bits) -> str:
    n = 0
    for v in bits:
        n = (n << 1) | int(bool(v))
    return f'{n:016x}'


def _ham(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count('1')


def same_picture(a: dict | None, b: dict | None) -> tuple[bool, str]:
    """(та же ли картинка, причина). Нет хеша у любой стороны — False («не знаю» = закрыто)."""
    if not a or not b or not a.get('p') or not b.get('p'):
        return False, 'нет хеша'
    dp, dd = _ham(a['p'], b['p']), _ham(a['d'], b['d'])
    if dp > P_MAX or dd > D_MAX:
        return False, f'форма: pHash {dp}/{P_MAX}, dHash {dd}/{D_MAX}'
    ca, cb = a.get('c'), b.get('c')
    if ca and cb:
        dc = max(abs(x - y) for x, y in zip(ca, cb))
        if dc > COLOUR_MAX:
            return False, f'цвет: разница {dc:.0f}/{COLOUR_MAX}'
    elif bool(ca) != bool(cb):
        return False, 'цвет: у одной стороны не определён'
    return True, f'pHash {dp}, dHash {dd}'


def load_cache(path: str | None = None) -> dict:
    try:
        return json.load(open(path or CACHE, encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def save_cache(cache: dict, path: str | None = None) -> None:
    p = path or CACHE
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + f'.{os.getpid()}.tmp'
    json.dump(cache, open(tmp, 'w', encoding='utf-8'))
    os.replace(tmp, p)


def put(cache: dict, data: bytes, sha: str | None = None) -> str:
    """Посчитать и положить хеши картинки в кэш под sha её байтов (полный sha256, если не дан)."""
    sha = sha or hashlib.sha256(data).hexdigest()
    cache[sha] = hashes(data)
    return sha


def get(cache: dict, sha: str | None) -> dict | None:
    """Хеши по sha картинки; ключ — полный sha или его префикс (sha16 ревизии меша): ищем по началу."""
    if not sha:
        return None
    if sha in cache:
        return cache[sha]
    hit = [v for k, v in cache.items() if k.startswith(sha) or sha.startswith(k)]
    return hit[0] if len(hit) == 1 else None


def current(cache: dict, cur_sha: str | None, url: str | None = None) -> dict | None:
    """Хеши ТЕКУЩЕГО фото товара: по `source_sha` из `product_photo_current`; нет — по адресу (`url:<адрес>` → sha байтов,
    скачанных досчётом). Второй путь — для устаревшего `source_sha`: адрес давно отдаёт другие байты той же картинки (CDN
    перекодировал: у кроватей спальни 12.2026 три разных sha на одну картинку), а `product_photo_current` пишет только
    `photo_hash` — ночной писатель, он перехеширует сам; здесь его не трогаем (новый sha запускает заявки на меши)."""
    h = get(cache, cur_sha)
    if h is None and url:
        al = cache.get('url:' + url)
        h = get(cache, al.get('sha')) if isinstance(al, dict) else None
    return h


def rescue(cache: dict, rev_sha: str | None, cur_sha: str | None, url: str | None = None) -> tuple[bool, str]:
    """Годна ли ревизия меша (по sha исходного фото, хеши — с её input.png) при текущем фото (по sha, иначе по адресу)."""
    return same_picture(get(cache, rev_sha), current(cache, cur_sha, url))


# ------------------------------------------------------------------ Z450: «то же фото» вместо сравнения байтов (ворота Z191, cutout_sync)
# divan.ru CDN пережимает фото на лету: одна ссылка за секунды отдаёт 2–3 набора байтов (59 ссылок × 3 загрузки, 30.12: у 36 байты плавали, все версии — одна
# картинка; 57 из 57 «хеш ≠ БД» — то же фото, разница с вырезкой ≤ 6 из 255, настоящих замен 0; отчёт a3 hesh-divan.md). Хеш байтов даёт
# ложное «устарело» (hesh_ne_tot, moved), поэтому спрашиваем «та же картинка?» — сперва по пикселям готовой вырезки (точно), потом по хешам кэша; нет эталона — «не знаю».
PIXEL_TOL = 6.0     # средняя |разница| яркости (0–255) на непрозрачных пикселях вырезки: ≤ 6 — та же картинка (пережатие 0,2–5; другое фото — десятки)
_SAMPLE = 30000     # сколько непрозрачных пикселей берём для точной сверки (равномерно, без случайности)


def _locate(frame, tpl, opaque):
    """Где в кадре (H×W×3) лежит вырезка (h×w×3, маска opaque h×w): грубо на уменьшенных копиях, точно ±(k+1) px. → (x, y, средняя |разница|) | None."""
    import numpy as np
    H, W = frame.shape[:2]
    h, w = opaque.shape
    if h > H or w > W or int(opaque.sum()) < 500:
        return None
    k = max(1, max(h, w) // 96)

    def down(a):
        n, m = a.shape[0] // k * k, a.shape[1] // k * k
        return a[:n, :m].reshape(n // k, k, m // k, k, *a.shape[2:]).mean(axis=(1, 3))
    gs, gt = down(frame.mean(axis=2)), down(tpl.mean(axis=2))
    gm = down(opaque.astype(np.float64)) > 0.5
    th, tw = gt.shape
    if gs.shape[0] < th or gs.shape[1] < tw or not gm.any():
        return None
    best = None
    for y in range(gs.shape[0] - th + 1):
        win = np.lib.stride_tricks.sliding_window_view(gs[y:y + th], tw, axis=1)            # (th, nx, tw)
        d = (np.abs(win.transpose(1, 0, 2) - gt[None]) * gm[None]).sum(axis=(1, 2))         # по каждому x
        x = int(d.argmin())
        if best is None or d[x] < best[0]:
            best = (float(d[x]), x, y)
    ys, xs = np.nonzero(opaque)
    sel = slice(None, None, max(1, len(ys) // _SAMPLE))
    ys, xs = ys[sel], xs[sel]
    ref = tpl[ys, xs, :]
    out = None
    for dy in range(-k - 1, k + 2):
        for dx in range(-k - 1, k + 2):
            y0, x0 = best[2] * k + dy, best[1] * k + dx
            if y0 < 0 or x0 < 0 or y0 + h > H or x0 + w > W:
                continue
            e = float(np.abs(frame[y0 + ys, x0 + xs, :] - ref).mean())
            if out is None or e < out[2]:
                out = (x0, y0, e)
    return out


def same_as_cutout(data: bytes, cut_path: str, tol: float = PIXEL_TOL) -> tuple[bool, str]:
    """Та же ли картинка, из которой сделана готовая вырезка `cut_path` (PNG RGBA, обрезана по предмету, пиксели предмета = пикселям фото)?
    Ищем вырезку в новом кадре и сверяем яркость на непрозрачных пикселях. Другой размер кадра / вырезка не найдена — (False, причина)."""
    import numpy as np
    from PIL import Image
    try:
        cut = np.asarray(Image.open(cut_path).convert('RGBA'))
    except (OSError, ValueError):
        return False, 'нет вырезки-эталона'
    frame = np.asarray(_img(data), dtype=np.float64)
    hit = _locate(frame, cut[:, :, :3].astype(np.float64), cut[:, :, 3] > 200)
    if hit is None:
        return False, 'вырезка в кадре не найдена (другой размер кадра)'
    return (hit[2] <= tol), f'пиксели вырезки: разница {hit[2]:.1f}/{tol:g}'


NO_REF = 'нет эталона'     # причина «не знаю»: ни готовой вырезки, ни хешей кэша по прежнему sha (Z2707: по ней cutout_sync перехеширует фото)


def unchanged(data: bytes, sha: str | None, cut_dir: str | None = None, cache: dict | None = None) -> tuple[bool, str]:
    """Байты `data` ≠ хешу `sha`, но фото то же? Эталоны по порядку: готовая вырезка `<cut_dir>/<sha>.png` (пиксели) → хеши кэша по `sha` (форма+цвет).
    Нет ни того ни другого — (False, 'нет эталона'): «не знаю» = как раньше (фото считается сменившимся)."""
    if sha and cut_dir:
        p = os.path.join(cut_dir, sha + '.png')
        if os.path.exists(p):
            return same_as_cutout(data, p)
    ref = get(load_cache() if cache is None else cache, sha)
    if ref is None:
        return False, NO_REF
    return same_picture(ref, hashes(data))


def same_by_sha(cache: dict, a: str | None, b: str | None) -> bool:
    """Два sha — одна картинка по хешам кэша (для ворот, где байтов нет, только два хеша из базы)? Нет хеша у любого — False."""
    return same_picture(get(cache, a), get(cache, b))[0]


# ------------------------------------------------------------------ досчёт кэша (CLI)
def _fill(limit: int, dry: bool) -> int:
    import photo_hash as PH
    cache = load_cache()
    revs = PH.db("select r.sku, split_part(r.revision_key,'|',2), g.path, p.image_url, p.source_sha from asset_revisions r "
                 "join mesh_generations g on g.generation_key=r.current_generation_key "
                 "join product_photo_current p on p.sku=r.sku where p.source_sha is not null")
    todo, seen = [], set()
    for sku, sha16, path, url, cur in revs:
        if cur.startswith(sha16) or sku in seen:
            continue                                   # байты те же — рескью не нужен
        seen.add(sku)
        todo.append((sku, sha16, path, url, cur))
    print(f'привязок с другим хешем байтов: {len(todo)}; в кэше хеши уже есть у {sum(1 for t in todo if get(cache, t[1]) and get(cache, t[4]))}',
          flush=True)
    n_new = n_fail = stale = 0
    for sku, sha16, path, url, cur in todo[:limit or None]:
        try:
            if not get(cache, sha16):
                # sha16 ревизии — хеш байтов ИСХОДНОГО фото (проверено: 368 из 400 = source_sha текущего); картинка меша — её
                # input.png (паспорт `input_hash` = sha16). Кладём хеши input.png под ключом sha16.
                cache[sha16] = hashes(open(os.path.join(path, 'input.png'), 'rb').read())
            if not current(cache, cur, url):
                data = PH.fetch(url)
                now = hashlib.sha256(data).hexdigest()
                put(cache, data, now)
                if now != cur:                         # source_sha в таблице устарел: адрес отдаёт другие байты той же (или другой) картинки
                    cache['url:' + url] = {'sha': now, 'at': int(time.time())}
                    stale += 1
            n_new += 1
        except Exception as e:  # noqa: BLE001 — мёртвое фото не валит досчёт, но не молчит
            n_fail += 1
            print(f'  {sku}: {type(e).__name__}: {str(e)[:90]}', flush=True)
    if not dry:
        save_cache(cache)
    print(f'из посчитанных у {stale} source_sha в product_photo_current устарел (адрес отдаёт другие байты) — хеши сохранены по адресу', flush=True)
    print(f'готово: посчитано {n_new}, отказов {n_fail}, кэш {len(cache)} картинок{" (dry — не записан)" if dry else ""}', flush=True)
    return 0


# ------------------------------------------------------------------ селфтест
def _selftest() -> int:
    from PIL import Image, ImageDraw, ImageFilter
    bad = []

    def ok(name, cond):
        print(('ok   ' if cond else 'FAIL ') + name)
        if not cond:
            bad.append(name)

    def png(im):
        b = io.BytesIO()
        im.save(b, 'PNG')
        return b.getvalue()

    def sofa(colour=(150, 60, 70), w=640, h=480, shadow=False, box=(80, 160, 560, 380), arm=True):
        im = Image.new('RGB', (w, h), 'white')
        d = ImageDraw.Draw(im)
        if shadow:
            d.ellipse((box[0] + 10, box[3] - 10, box[2] - 10, box[3] + 25), fill=(215, 215, 215))
        d.rounded_rectangle(box, 40, fill=colour)
        d.rounded_rectangle((box[0] + 30, box[1] - 60, box[2] - 30, box[1] + 30), 30, fill=tuple(int(c * 0.85) for c in colour))
        if arm:
            d.rounded_rectangle((box[0] - 25, box[1] + 20, box[0] + 45, box[3]), 25, fill=tuple(int(c * 0.9) for c in colour))
        return im

    a = hashes(png(sofa()))
    ok('хеш: 16 hex pHash и dHash, цвет предмета', len(a['p']) == 16 and len(a['d']) == 16 and a['c'] and abs(a['c'][0] - a['c'][2]) > 20)
    ok('та же картинка другого размера (800×600 → 400×300) — одна', same_picture(a, hashes(png(sofa().resize((400, 300)))))[0])
    ok('та же картинка, пережатая JPEG q=60 — одна',
       same_picture(a, hashes((lambda b: (sofa().save(b, 'JPEG', quality=60), b.getvalue())[1])(io.BytesIO()))) [0])
    ok('та же картинка с лёгким размытием (другой кодек/масштаб) — одна', same_picture(a, hashes(png(sofa().filter(ImageFilter.GaussianBlur(1.2)))))[0])
    ok('PNG с прозрачным фоном и тот же предмет на белом — одна (фон белый в обоих случаях)',
       same_picture(a, hashes(png(sofa().convert('RGBA'))))[0])
    ok('другая форма (другой предмет) — не та', not same_picture(a, hashes(png(sofa(box=(200, 100, 440, 400), arm=False))))[0])
    ok('тот же предмет другого цвета (серый хеш цвета не видит) — не та', not same_picture(a, hashes(png(sofa(colour=(60, 90, 160)))))[0])
    ok('цвет почти тот же (±8 из 255, перекодирование) — одна', same_picture(a, hashes(png(sofa(colour=(156, 66, 62)))))[0])
    ok('нет хеша у любой стороны → не та (закрыто)', not same_picture(None, a)[0] and not same_picture(a, {})[0])
    ok('пустая картинка (нет предмета) не роняет хеш и не равна предмету', not same_picture(a, hashes(png(Image.new('RGB', (200, 200), 'white'))))[0])
    ok('расстояния: сам с собой 0, причина названа', same_picture(a, a) == (True, 'pHash 0, dHash 0'))
    ok('отказ называет причину (форма/цвет)', 'форма' in same_picture(a, hashes(png(sofa(box=(200, 100, 440, 400), arm=False))))[1]
       and 'цвет' in same_picture(a, hashes(png(sofa(colour=(60, 90, 160)))))[1])
    # кэш: ключ — sha картинки; префикс (sha16 ревизии) находит запись; неоднозначный префикс — «не знаю»
    c = {}
    s_full = put(c, png(sofa()))
    ok('кэш: полный sha и префикс 16 находят запись', get(c, s_full) and get(c, s_full[:16]) == get(c, s_full))
    ok('кэш: неизвестный sha и пусто → None', get(c, 'ab' * 8) is None and get(c, None) is None)
    c2 = {'ab12' + '0' * 60: a, 'ab12' + '1' * 60: a}
    ok('кэш: префикс, под который попали две записи — не угадываем', get(c2, 'ab12') is None)
    s2 = put(c, png(sofa().resize((400, 300))))
    ok('рескью: sha ревизии ↔ sha текущего фото по кэшу', rescue(c, s_full[:16], s2)[0] and not rescue(c, s_full[:16], 'f' * 64)[0])
    # текущее фото: source_sha устарел (в кэше его нет), но адрес в кэше → хеши по адресу; другой адрес — не знаем
    c3 = {}
    old_sha = put(c3, png(sofa()))
    now_sha = put(c3, png(sofa().resize((400, 300))))
    c3['url:https://cdn/x.jpg'] = {'sha': now_sha, 'at': 1}
    ok('текущее фото по адресу, когда source_sha устарел: рескью годно',
       rescue(c3, old_sha[:16], 'e' * 64, 'https://cdn/x.jpg')[0])
    ok('другой адрес и устаревший sha — «не знаю», закрыто', not rescue(c3, old_sha[:16], 'e' * 64, 'https://cdn/y.jpg')[0]
       and not rescue(c3, old_sha[:16], 'e' * 64)[0])
    c3['url:https://cdn/z.jpg'] = {'sha': put(c3, png(sofa(box=(200, 100, 440, 400), arm=False))), 'at': 1}
    ok('по адресу лежит ДРУГАЯ картинка — не та (проверка по существу, не по ключу)', not rescue(c3, old_sha[:16], 'e' * 64, 'https://cdn/z.jpg')[0])
    ok('ключ-адрес с битой записью не падает', not rescue({'url:u': 'мусор'}, old_sha[:16], 'e' * 64, 'u')[0])
    p = os.path.join(os.environ.get('TMPDIR', '/tmp'), f'photo-same-selftest-{os.getpid()}.json')
    save_cache(c, p)
    ok('кэш: запись и чтение файлом (атомарно)', load_cache(p) == c and not os.path.exists(p + f'.{os.getpid()}.tmp'))
    os.replace(p, p + '.old')
    ok('кэш: файла нет → пусто, не падение', load_cache(p) == {})
    print('итог: ' + ('чисто' if not bad else f'{len(bad)} ошибок — ' + '; '.join(bad)))
    return 1 if bad else 0


def main() -> int:
    a = sys.argv[1:]
    if '--selftest' in a:
        return _selftest()
    if '--fill' in a:
        lim = int(a[a.index('--limit') + 1]) if '--limit' in a else 0
        return _fill(lim, '--dry' in a)
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
