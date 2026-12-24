#!/usr/bin/env python3
"""«Готовая альфа магазина» — источник маски вырезки для divan.ru (план `plans/divan-mcp-01.md`, фаза 2; владелец TG 4770–4798).

ЗАЧЕМ. Магазин divan.ru отдаёт то же фото товара PNG с прозрачным фоном (RGBA, до 2400 px): готовая вырезка, без BiRefNet. Адрес — тот же образ,
что в нашем каталоге (`products.image_url_hd`), в imgproxy-пути меняются только параметры: `rs:fit:2400:2400` и расширение `.png`. Ключ образа — base64-путь
в хранилище магазина (`s3://divan/product/…`); он один и тот же на `cdn0.divan.ru` и на `cdn.servicecdn.ru`, поэтому PNG берём с `png_base` по токену.
Это НЕ запрос к MCP: обычное скачивание картинки. MCP нужен только для списка ракурсов (`divan_get_product.images`).

ТЕНЬ. В PNG у предмета бывает мягкая тень у пола — полупрозрачные тёмные пиксели. Снимаем ПОРОГОМ АЛЬФЫ: α < `threshold` → 0 (подбор — на 10 товарах, кадры до/после;
96: тень подушек уходит, края целы; 160 уже подрезает мягкий край, 24–48 оставляют след). Дальше как у любой вырезки: обрезка и вердикт — `cutout_one.chain_native`.

КОГДА ПРИМЕНЯЕТСЯ. Только если правило включено (`rules/divan-alpha.json`, по умолчанию ВЫКЛ), адрес фото — divan.ru с токеном образа, и в PNG настоящая вырезка:
края холста прозрачны (`border_transparent_min`) и прозрачного не меньше `transparent_share_min`. «Прямоугольник заполнен» не признак — шкаф и полка заполняют рамку сами;
у фото интерьера края непрозрачны. Любое «нет» — вернуть None: вызывающий идёт своим путём (BiRefNet), как до правила.

Модуль лёгкий (stdlib + PIL): его читают сторожа без torch/numpy.

  python tools/scout/salad/divan_alpha.py --selftest
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
from urllib.parse import urlparse

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(os.path.dirname(HERE), 'rules', 'divan-alpha.json')
MASK_SOURCE = 'divan-mcp-alpha'            # источник маски в метке происхождения входа формы (`cutout_origin`, допуск — `rules/cutout-mask-sources.json`)
MASK_REPO = 'divan.ru/product-png-alpha'   # «репозиторий» источника в метке
_TOKEN_RE = re.compile(r'/([A-Za-z0-9_-]{16,})\.[A-Za-z0-9]{3,4}\Z')   # \Z, не $: «…\n» в конце не проходит
_HOST_DEFAULT = (r'^cdn\.servicecdn\.ru$', r'^cdn\d*\.divan\.ru$')


def load_rules(path: str = RULES_PATH) -> dict:
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}       # нет файла / битый — правило выключено: ничего нового молча не включаем


def enabled(cfg: dict) -> bool:
    return bool(cfg.get('enabled')) and os.environ.get('DIVAN_ALPHA', '1') != '0'


def mask_revision(cfg: dict) -> str:
    """«Ревизия» источника для метки: версия правила и порог — вход, снятый другим порогом, не равен входу этого."""
    return f"{cfg.get('rule_version', 'v2')}-thr{int(cfg.get('threshold', 96))}-c{int(cfg.get('shadow_core', 235))}-r{int(cfg.get('shadow_reach', 6))}"


def image_token(url: str | None, cfg: dict | None = None) -> str | None:
    """Токен образа (base64-путь `s3://divan/product/…`) из адреса фото divan.ru; чужой хост / нет токена / токен не из `s3://divan/product/` — None."""
    if not url or not isinstance(url, str):
        return None
    cfg = cfg or {}
    if url.startswith('//'):
        url = 'https:' + url
    host = (urlparse(url).hostname or '').lower()
    if not any(re.fullmatch(p, host) for p in cfg.get('host_patterns', _HOST_DEFAULT)):
        return None
    m = _TOKEN_RE.search(urlparse(url).path)
    if not m:
        return None
    tok = m.group(1)
    try:
        path = base64.urlsafe_b64decode(tok + '=' * (-len(tok) % 4)).decode('ascii')
    except Exception:  # noqa: BLE001
        return None
    return tok if path.startswith('s3://divan/product/') else None


def png_url(url: str | None, cfg: dict | None = None) -> str | None:
    """Адрес PNG с прозрачным фоном для фото divan.ru (по токену образа); None — не наш случай."""
    cfg = cfg or {}
    tok = image_token(url, cfg)
    if not tok:
        return None
    base = cfg.get('png_base') or 'https://cdn.servicecdn.ru/@wmp-core/img/v1/rs:fit:2400:2400/'
    return f'{base}{tok}.png'


def token_allowed(cfg: dict, tok: str | None) -> bool:
    """Ограничение «сперва только партия 75» (директор, divan-mcp-01 ❓2): `only_tokens_file` в правиле — файл рядом с правилом, по токену образа на строку
    (`#` — комментарий). Ключа нет или пусто — без ограничения (весь divan.ru). Ключ есть, а файл не читается — никому: сбой не расширяет допуск."""
    name = (cfg or {}).get('only_tokens_file')
    if not name:
        return bool(tok)
    try:
        with open(os.path.join(os.path.dirname(RULES_PATH), name), encoding='utf-8') as f:
            allowed = {ln.split('#')[0].strip() for ln in f}
    except OSError:
        return False
    return bool(tok) and tok in allowed


def alpha_report(img: Image.Image, threshold: int) -> dict:
    """Что за картинка по альфе: доля прозрачного (α < порога) и доля прозрачного на кольце краёв холста. Без альфы — has_alpha False."""
    if img.mode not in ('RGBA', 'LA', 'PA') and not (img.mode == 'P' and 'transparency' in img.info):
        return {'has_alpha': False}
    a = img.convert('RGBA').getchannel('A')
    w, h = a.size
    t = max(1, int(threshold))

    def clear(im):      # (прозрачных пикселей α < порога, всего) по гистограмме альфы
        h_ = im.histogram()
        return sum(h_[:t]), sum(h_)
    total, n = clear(a)
    ring = max(2, round(min(w, h) * 0.01))
    strips = [a.crop((0, 0, w, ring)), a.crop((0, h - ring, w, h)), a.crop((0, ring, ring, h - ring)), a.crop((w - ring, ring, w, h - ring))]
    b = [clear(s) for s in strips]
    return {'has_alpha': True, 'transparent_share': round(total / max(n, 1), 4),
            'border_transparent': round(sum(x[0] for x in b) / max(sum(x[1] for x in b), 1), 4)}


def is_cutout(rep: dict, cfg: dict) -> bool:
    return bool(rep.get('has_alpha')) and rep.get('border_transparent', 0) >= cfg.get('border_transparent_min', 0.90) \
        and rep.get('transparent_share', 0) >= cfg.get('transparent_share_min', 0.02)


def cut_shape(img: Image.Image, threshold: int, shadow_core: int = 0, shadow_reach: int = 0) -> Image.Image:
    """Полнокадровая RGBA-вырезка: α < порога → 0, остальное как есть (RGB не трогаем).
    Второй шаг (shadow_core > 0): плотная тень на полу (α 100–220, шире края) переживает порог. Пиксель с α < shadow_core оставляем,
    только если в квадрате shadow_reach px (на кадре 2400) есть почти непрозрачный (α ≥ shadow_core): мягкий край, ворс и букле — в полосе, тень — шире.
    Проверено глазом на 26 типах и по площади на 61 главном фото (plans/divan-mcp-01.md, лист кадров): предмет и тонкие ножки целы."""
    from PIL import ImageChops, ImageFilter
    im = img.convert('RGBA')
    a = im.getchannel('A').point([0 if v < threshold else v for v in range(256)])
    if shadow_core > 0 and shadow_reach > 0:
        r = max(1, round(shadow_reach * max(im.size) / 2400))
        core = a.point([255 if v >= shadow_core else 0 for v in range(256)])
        keep = core.filter(ImageFilter.MaxFilter(2 * r + 1))          # «рядом с плотным» (квадрат); сам плотный входит
        a = ImageChops.multiply(a, keep.point([0] + [255] * 255))     # вне полосы — 0, в полосе — α как есть (multiply делит на 255)
    im.putalpha(a)
    return im


def native_cut(raw_png: bytes, cfg: dict):
    """(shape RGBA полного кадра, meta) по байтам PNG; None — это не вырезка (нет альфы / края непрозрачны / слишком мало прозрачного) или не открывается."""
    import io
    try:
        img = Image.open(io.BytesIO(raw_png))
        img.load()
    except Exception:  # noqa: BLE001
        return None
    thr = int(cfg.get('threshold', 96))
    rep = alpha_report(img, thr)
    if not is_cutout(rep, cfg):
        return None
    shape = cut_shape(img, thr, int(cfg.get('shadow_core', 235)), int(cfg.get('shadow_reach', 6)))
    meta = {'source': MASK_SOURCE, 'repo': MASK_REPO, 'revision': mask_revision(cfg), 'threshold': thr,
            'shadow_core': int(cfg.get('shadow_core', 235)), 'shadow_reach': int(cfg.get('shadow_reach', 6)),
            'frame_wh': [shape.width, shape.height], **{k: rep[k] for k in ('transparent_share', 'border_transparent')}}
    return shape, meta


def native_for(url: str | None, fetch, cfg: dict):
    """Вход конвейера: адрес фото товара → (байты PNG, shape, meta) или None (правило выключено / не divan.ru / сеть / не вырезка). `fetch(url)` → bytes."""
    if not enabled(cfg):
        return None
    pu = png_url(url, cfg)
    if not pu or not token_allowed(cfg, image_token(url, cfg)):
        return None
    try:
        raw = fetch(pu)
    except Exception as e:  # noqa: BLE001 — сеть не должна ронять шаг: идём путём BiRefNet
        print(f'WARN:divan_alpha_fetch {type(e).__name__}: {str(e)[:80]}', flush=True)
        return None
    got = native_cut(raw, cfg)
    return (raw, got[0], got[1]) if got else None


def _selftest() -> int:
    import io
    fails = []

    def ok(name, cond):
        print(('  ✓ ' if cond else '  ✗ ') + name)
        if not cond:
            fails.append(name)
    tok = base64.urlsafe_b64encode(b's3://divan/product/6269652.png').decode().rstrip('=')
    cfg = {'enabled': True, 'threshold': 96}
    ok('токен из servicecdn', image_token(f'https://cdn.servicecdn.ru/@wmp-core/img/v1/rs:fit:800:600:1:1:ce:0:0/g:ce:0:0/bg:ffffff/q:85/{tok}.jpg') == tok)
    ok('токен из cdn0.divan.ru (подписанный путь)', image_token(f'https://cdn0.divan.ru/img/v1/TC7oyt5hKji08EhrCikX9g9kr_ZNFXcK1NbARAyrxQw/rs:fit:800:600/{tok}.jpg') == tok)
    ok('чужой хост — None', image_token(f'https://example.com/img/{tok}.jpg') is None)
    ok('токен не из s3://divan/product — None', image_token('https://cdn.servicecdn.ru/x/' + base64.urlsafe_b64encode(b's3://other/product/1.png').decode().rstrip('=') + '.jpg') is None)
    ok('адрес PNG', png_url(f'https://cdn0.divan.ru/img/v1/AAAA/{tok}.jpg', cfg) == f'https://cdn.servicecdn.ru/@wmp-core/img/v1/rs:fit:2400:2400/{tok}.png')

    def mk(w, h, border_opaque=False, shadow=False):
        im = Image.new('RGBA', (w, h), (255, 255, 255, 0))
        for x in range(w // 4, 3 * w // 4):
            for y in range(h // 4, 3 * h // 4):
                im.putpixel((x, y), (200, 30, 30, 255))
        if shadow:
            for x in range(w // 4, 3 * w // 4):
                for y in range(3 * h // 4, 3 * h // 4 + 6):
                    im.putpixel((x, y), (20, 20, 20, 60))
        if border_opaque:
            im = Image.new('RGBA', (w, h), (240, 240, 240, 255))
        return im
    def png(im):
        b = io.BytesIO()
        im.save(b, 'PNG')
        return b.getvalue()
    g = native_cut(png(mk(80, 60, shadow=True)), cfg)
    ok('вырезка принята', g is not None)
    shape, meta = g
    ok('тень (α=60 < 96) снята', shape.getpixel((40, 46))[3] == 0 and shape.getpixel((40, 30))[3] == 255)
    ok('метка источника', meta['source'] == MASK_SOURCE and meta['revision'] == 'v2-thr96-c235-r6' and meta['border_transparent'] == 1.0)
    ok('фото интерьера (края непрозрачны) — не вырезка', native_cut(png(mk(80, 60, border_opaque=True)), cfg) is None)
    ok('нет альфы (RGB) — не вырезка', native_cut(png(Image.new('RGB', (40, 30), (9, 9, 9))), cfg) is None)
    ok('мусор вместо PNG — None, не исключение', native_cut(b'not a png', cfg) is None)
    full = Image.new('RGBA', (80, 60), (10, 10, 10, 255))        # предмет на весь кадр, края непрозрачны
    ok('предмет на весь кадр без прозрачных краёв — не вырезка', native_cut(png(full), cfg) is None)
    calls = []
    fx = lambda u: calls.append(u) or png(mk(80, 60))   # noqa: E731
    ok('выключено — None и ни одного запроса', native_for(f'https://cdn.servicecdn.ru/a/{tok}.jpg', fx, {'enabled': False}) is None and not calls)
    ok('не divan.ru — None и ни одного запроса', native_for('https://other.example/a.jpg', fx, cfg) is None and not calls)
    r = native_for(f'https://cdn.servicecdn.ru/a/{tok}.jpg', fx, cfg)
    ok('включено + divan.ru — PNG-адрес запрошен, результат есть', r is not None and calls == [png_url(f'https://cdn.servicecdn.ru/a/{tok}.jpg', cfg)])
    boom = lambda u: (_ for _ in ()).throw(OSError('нет сети'))   # noqa: E731
    ok('сбой сети — None (путь BiRefNet), не исключение', native_for(f'https://cdn.servicecdn.ru/a/{tok}.jpg', boom, cfg) is None)
    ok('нет файла правил — выключено', load_rules('/нет/такого.json') == {} and not enabled(load_rules('/нет/такого.json')))
    print(f'divan_alpha: ошибок {len(fails)}')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(_selftest() if '--selftest' in sys.argv else 0)
