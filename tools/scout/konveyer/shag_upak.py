"""Шаг «упаковка» конвейера 75 (P0-7, план konveyer-75-plan-itog.md): несжатый цветной GLB (`glb_cvet`) → основной файл ≤ 5 000 000 байт (`glb`) и телефонная копия (`glb_tel`).

Не переписывает упаковку, а собирает готовое в один шаг с проверкой:
  1. текстуры → JPEG до стороны/качества лестницы `TEX_LADDER` (`runtime_mesh.optimise`, как `glb_slim.py`);
  2. геометрия: от густой копии к редкой, на каждой доле — сторож мелких деталей (`detail_guard.shrink_keep_details`): ручка Торвалля, канавки Морриса;
     копия берётся, только если влезла в предел И сторож не нашёл пропавшей детали;
  3. SSIM цветовых текстур несжатой и сжатой копии (по каждой, берём худшую) ≥ `SSIM_MIN` — иначе «не прошла»; не сошлось число текстур или нет их — «не проверено»/«не применяется»,
     «не проверено» НЕ равно «прошла» (договор частей);
  4. телефонная копия (`phone_copy.make`, ≤ 150 тыс. граней, KTX2): её габариты и детали проверяет сам `phone_copy`; кадр копии сверяется с кадром основной (`kadr_tel`, тот же рендер и ракурс) — ниже порога пометка, не стоп.

Статус шага — одно из четырёх (`proshla` / `ne_proshla` / `ne_provereno` / `ne_primenyaetsya`), причина — слово из таблицы «дефект → действие» плана P0-8
(«ручка пропала после сжатия → другая ступень упаковки»). Шаг НЕ пишет паспорт и не зовёт другие шаги: возвращает словарь; `run(tovar, kontekst)` — тонкая обёртка под договор `kontrakt.py`.

Без платного; тяжёлое (упрощение + сторож на 700 тыс. граней) — под `tools/ops/heavy-slot.sh`.
Запуск без конвейера: `python -m tools.scout.konveyer.shag_upak <вход.glb> <выход.glb>` → строка JSON, код 0 при `proshla`.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.abspath(os.path.join(HERE, '..', '..', 'assets'))
if ASSETS not in sys.path:
    sys.path.insert(0, ASSETS)

with open(os.path.join(HERE, '..', 'rules', 'model-ves.json'), encoding='utf-8') as _f:
    LIMIT_BYTES = int(json.load(_f)['limit_bajt'])      # предел веса основной копии — общий со страницей
SSIM_MIN = 0.95                               # сжатая и несжатая картинка цвета не расходятся сильнее
STUPENI = ((2048, 82), (1536, 80), (1024, 78))   # лестница при ОТКАЗЕ (совет 91): (сторона текстуры, качество JPEG); дальше по ней — меньше места под текстуру, больше граней, пока деталь не сохранится
MAX_STUPENEY = 3                              # не больше трёх ступеней на товар (совет 91); больше задаёт только параметр `stupeni`, и он тоже режется до этого числа
SSIM_Q_UP = 10                                # SSIM низкий на ступени — одна перепробовка той же стороны с качеством выше на столько (не ниже по лестнице: ткань хуже не станет лучше)
SSIM_Q_MAX = 95
SSIM_SIDE = 1024                              # обе картинки приводятся к этой стороне перед сравнением (скорость; мелкий рисунок ткани живёт и на 1024)
SSIM_WIN = 7                                  # окно, как у skimage.metrics.structural_similarity по умолчанию

PROSHLA, NE_PROSHLA, NE_PROVERENO, NE_PRIMENYAETSYA = 'proshla', 'ne_proshla', 'ne_provereno', 'ne_primenyaetsya'
# причины — слова таблицы P0-8; povtor.py (р.1) берёт из них действие
P_DETAL = 'detal_poteryana_pri_szhatii'       # → другая ступень упаковки
P_RAZMER = 'bolshe_predela'                   # не влезло даже при самом редком упрощении
P_SSIM = 'ssim_nizkiy'                        # ткань испорчена сжатием
P_SSIM_TEL = 'ssim_tel_nizkiy'              # кадр телефонной копии заметно не тот: пометка, не стоп
P_VHOD = 'net_vhoda'


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for blk in iter(lambda: f.read(1 << 20), b''):
            h.update(blk)
    return h.hexdigest()


# ---------- SSIM ----------

def _ssim_karta(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """SSIM в каждой точке двух серых картинок одного размера (0..255), равномерное окно `SSIM_WIN`, K1=0,01, K2=0,03 — как skimage по умолчанию (без skimage в venv scout)."""
    from scipy.ndimage import uniform_filter
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    n = SSIM_WIN * SSIM_WIN
    cov_norm = n / (n - 1)
    ux, uy = uniform_filter(a, SSIM_WIN), uniform_filter(b, SSIM_WIN)
    uxx, uyy, uxy = uniform_filter(a * a, SSIM_WIN), uniform_filter(b * b, SSIM_WIN), uniform_filter(a * b, SSIM_WIN)
    vx, vy, vxy = cov_norm * (uxx - ux * ux), cov_norm * (uyy - uy * uy), cov_norm * (uxy - ux * uy)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    return ((2 * ux * uy + c1) * (2 * vxy + c2)) / ((ux ** 2 + uy ** 2 + c1) * (vx + vy + c2))


def ssim_gray(a: np.ndarray, b: np.ndarray) -> float:
    """Средний SSIM двух серых картинок (без кромки в полокна)."""
    s = _ssim_karta(a, b)
    pad = (SSIM_WIN - 1) // 2
    return float(s[pad:-pad, pad:-pad].mean()) if min(s.shape) > 2 * pad else float(s.mean())


def ssim_images(img_a, img_b, side: int = SSIM_SIDE) -> float:
    """SSIM двух PIL-картинок: оба в RGB на фоне серого, к стороне `side` (одинаковый размер), по яркости и по трём каналам — берём худшее из четырёх."""
    from PIL import Image
    a, b = (_flat_rgb(i).resize((side, side), Image.LANCZOS) for i in (img_a, img_b))
    wa, wb = np.asarray(a), np.asarray(b)
    gray = lambda x: x.astype(np.float64) @ np.array([0.299, 0.587, 0.114])
    vals = [ssim_gray(gray(wa), gray(wb))] + [ssim_gray(wa[..., c], wb[..., c]) for c in range(3)]
    return min(vals)


def _flat_rgb(im):
    from PIL import Image
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGBA', im.size, (128, 128, 128, 255))
        bg.alpha_composite(im)
        return bg.convert('RGB')
    return im.convert('RGB')


def color_images(glb_path: str) -> list:
    """[(ключ, PIL-картинка)] цветовых текстур (baseColorTexture) по материалам в порядке материалов; ключ — индекс материала. Нет текстур — пусто. KTX2/другой формат, который PIL
    не открывает, — исключение ValueError (шаг тогда пишет «не проверено»)."""
    import runtime_mesh as RM
    from PIL import Image
    js, bin_chunk = RM.parse_glb(open(glb_path, 'rb').read())
    out = []
    for mi, m in enumerate(js.get('materials', [])):
        t = (m.get('pbrMetallicRoughness') or {}).get('baseColorTexture')
        if not t:
            continue
        tex = js['textures'][t['index']]
        src = RM.texture_source(tex)                         # basisu / AVIF / WebP / обычная — одно место (glb_teksturi, Z167-n21)
        if src is None:
            raise ValueError('текстура без source (расширение сжатия) — декодера нет')
        im = js['images'][src]
        if im.get('mimeType') not in ('image/png', 'image/jpeg', 'image/webp', 'image/avif'):    # PIL открывает все четыре; KTX2 — нет
            raise ValueError(f"формат текстуры {im.get('mimeType')} — декодера нет")
        bv = js['bufferViews'][im['bufferView']]
        raw = bin_chunk[bv.get('byteOffset', 0): bv.get('byteOffset', 0) + bv['byteLength']]
        out.append((mi, Image.open(io.BytesIO(raw))))
    return out


def ssim_glb(before: str, after: str) -> dict:
    """{'status': proshla|ne_proshla|ne_provereno|ne_primenyaetsya, 'prichina', 'ssim_min', 'tekstur', 'po_tekstoram': [..]}."""
    try:
        a = color_images(before)
    except (ValueError, OSError, KeyError) as e:
        return {'status': NE_PROVERENO, 'prichina': f'несжатая копия: {e}'[:160], 'ssim_min': None, 'tekstur': 0, 'po_tekstoram': []}
    if not a:
        return {'status': NE_PRIMENYAETSYA, 'prichina': 'в модели нет цветовых текстур', 'ssim_min': None, 'tekstur': 0, 'po_tekstoram': []}
    try:
        b = color_images(after)
    except (ValueError, OSError, KeyError) as e:
        return {'status': NE_PROVERENO, 'prichina': f'сжатая копия: {e}'[:160], 'ssim_min': None, 'tekstur': len(a), 'po_tekstoram': []}
    if len(a) != len(b):
        return {'status': NE_PROVERENO, 'prichina': f'число цветовых текстур разное: {len(a)} → {len(b)}', 'ssim_min': None, 'tekstur': len(a), 'po_tekstoram': []}
    rows = [round(ssim_images(x[1], y[1]), 4) for x, y in zip(a, b)]
    worst = min(rows)
    return {'status': PROSHLA if worst >= SSIM_MIN else NE_PROSHLA, 'prichina': '' if worst >= SSIM_MIN else P_SSIM, 'ssim_min': worst, 'tekstur': len(rows), 'po_tekstoram': rows}


# ---------- упаковка ----------

def ssim_kadrov(a, b) -> float:
    """SSIM двух кадров на прозрачном фоне: обрезка по общему силуэту (пустой фон не завышает число), дальше — `ssim_images`."""
    a, b = a.convert('RGBA'), b.convert('RGBA')
    ramki = [x.getchannel('A').getbbox() for x in (a, b)]
    if a.size != b.size or not all(ramki):
        return 0.0
    r = (min(k[0] for k in ramki), min(k[1] for k in ramki), max(k[2] for k in ramki), max(k[3] for k in ramki))
    return round(ssim_images(a.crop(r), b.crop(r), side=max(r[2] - r[0], r[3] - r[1])), 4)


def ssim_vnutri(a, b) -> float | None:
    """SSIM по яркости только внутри общего силуэта (окно целиком на предмете в обоих кадрах): фон и кромка не разбавляют порчу текстуры.
    Предмет тоньше окна (проволока) — мерить нечего, None."""
    from scipy.ndimage import binary_erosion
    x, y = (np.asarray(k.convert('RGBA')).astype(np.float64) for k in (a, b))
    if x.shape != y.shape:
        return 0.0
    maska = binary_erosion((x[..., 3] > 250) & (y[..., 3] > 250), np.ones((SSIM_WIN, SSIM_WIN)))
    if maska.sum() < 4 * SSIM_WIN * SSIM_WIN:
        return None
    ves = np.array([0.299, 0.587, 0.114])
    return round(float(_ssim_karta(x[..., :3] @ ves, y[..., :3] @ ves)[maska].mean()), 4)


def kadr_tel(main: str, tel: str, rule: dict | None = None, snyat=None) -> dict:
    """Кадр телефонной копии против кадра основной: один рендер (`render_frames.js`, model-viewer — KTX2 декодирует он), один ракурс.
    Ракурс и порог — `rt-phone.json:kadr`; свет и библиотеки — `material-recipes.json:frame_render`. `snyat(spec_path, timeout)` подменяется тестами.
    Два числа: по рамке предмета (яркость и R, G, B) и по яркости внутри силуэта; любое ниже своего порога — пометка.
    → {status: proshla|ne_proshla|ne_provereno, ssim, ssim_vnutri, prichina}."""
    try:
        from PIL import Image

        import frames_stage as FS
        import phone_copy as PC
        kad = (rule or PC.rule())['kadr']
        fr = FS.load_rules()
        with tempfile.TemporaryDirectory(prefix='kadr-tel-', dir=_tmp_dir()) as td:
            spec = {'out': td, 'orbit': kad['orbit'], 'light': fr['light'], 'viewer': fr['viewer'], 'chromium_args': fr['chromium_args'],
                    'libs': {k: v for k, v in fr['libs'].items() if not k.startswith('_')},
                    'views': [{'tag': t, 'glb': os.path.abspath(g), 'transparent': True} for t, g in (('osn', main), ('tel', tel))]}
            put = os.path.join(td, 'spec.json')
            with open(put, 'w', encoding='utf-8') as f:
                json.dump(spec, f)
            run = (snyat or FS.run_node)(put, int(kad['timeout_s']))
            kadry = [os.path.join(td, t + '.png') for t in ('osn', 'tel')]
            if not all(os.path.isfile(k) for k in kadry):
                return {'status': NE_PROVERENO, 'ssim': None, 'prichina': f"кадры не сняты: rc={run.get('rc')} {str(run.get('tail'))[-100:]}"}
            para = [Image.open(k) for k in kadry]
            val, vnutri = ssim_kadrov(*para), ssim_vnutri(*para)
    except Exception as e:  # noqa: BLE001 — проверка не имеет права ронять упаковку
        return {'status': NE_PROVERENO, 'ssim': None, 'prichina': f'{type(e).__name__}: {e}'[:160]}
    ok = val >= kad['ssim_min'] and (vnutri is None or vnutri >= kad['ssim_vnutri_min'])
    return {'status': PROSHLA if ok else NE_PROSHLA, 'ssim': val, 'ssim_vnutri': vnutri, 'prichina': '' if ok else P_SSIM_TEL}


def _tmp_dir():
    """Где лежит промежуточный файл упаковки (≈ размер несжатой модели): SLIM_TMP, иначе TMPDIR. Не папка товара — там остаются только файлы шага."""
    return os.environ.get('SLIM_TMP') or None


def upakovat(src: str, dst: str, limit: int = LIMIT_BYTES, stupeni: tuple = STUPENI, optimise=None, shrink=None, ssim=None, phone=None, kadr=None) -> dict:
    """Обёртка: считает `_upakovat`, потом убирает свой промежуточный файл `<dst>.try.glb`."""
    try:
        return _upakovat(src, dst, limit, stupeni, optimise, shrink, ssim, phone, kadr)
    finally:
        try:
            os.remove(dst + '.try.glb')
        except OSError:
            pass


def _upakovat(src: str, dst: str, limit, stupeni, optimise, shrink, ssim, phone, kadr=None) -> dict:
    """Основная копия + SSIM + телефон. Параметры `optimise`, `shrink`, `ssim`, `phone` — подмена для тестов (по умолчанию настоящие `runtime_mesh.optimise`,
    `detail_guard.shrink_keep_details`, `ssim_glb`, `phone_copy.make`). Возврат: {status, prichina, chisla{}, vyhod{}, popytki[], detali[]}."""
    t0 = time.time()
    res = {'status': NE_PROVERENO, 'prichina': '', 'chisla': {}, 'vyhod': {}, 'popytki': [], 'detali': []}
    if not os.path.exists(src):
        res.update(prichina=P_VHOD)
        return res
    kadr = kadr or (kadr_tel if phone is None else None)          # с подменённым телефоном (тесты) кадры снимает только подменённый `kadr`
    if optimise is None or shrink is None or phone is None:
        import detail_guard as DG
        import phone_copy as PC
        import runtime_mesh as RM
        optimise = optimise or RM.optimise
        shrink = shrink or DG.shrink_keep_details
        phone = phone or PC.make
    ssim = ssim or ssim_glb
    data = open(src, 'rb').read()
    res['chisla']['bytes_vhod'] = len(data)
    stupeni = tuple(stupeni)[:MAX_STUPENEY]
    res['chisla']['stupeni_dopusk'] = len(stupeni)

    def popytka(side, q, nomer):
        """Одна упаковка: текстуры (side, q) → сторож деталей → предел. → (r сторожа, строка попытки)."""
        out, _info = optimise(data, side, q)
        with tempfile.TemporaryDirectory(prefix='upak-', dir=_tmp_dir()) as td:
            tmp = os.path.join(td, 'tekstury.glb')
            open(tmp, 'wb').write(out)
            r = shrink(tmp, dst, limit)
        row = {'stupen': nomer, 'storona': side, 'kachestvo': q, 'ok': bool(r['ok']), 'bayt': r.get('bytes'), 'dolya_granej': r.get('ratio'), 'lest_shagov': len(r.get('tried') or [])}
        if not r['ok']:
            row['prichina'] = P_DETAL if r.get('lost') else P_RAZMER
        res['popytki'].append(row)
        return r, row

    for i, (side, q) in enumerate(stupeni, 1):
        r, row = popytka(side, q, i)
        if not r['ok']:                                  # деталь пропала / не влезло → следующая ступень: текстура меньше, граней больше
            res['status'], res['prichina'] = NE_PROSHLA, row['prichina']
            res['detali'] = [f"{x.get('где')} {x.get('размер_см')}" for x in (r.get('lost') or [])]
            continue
        res['detali'] = []
        sr = ssim(src, dst)
        row['ssim'] = sr.get('ssim_min')
        if sr['status'] == NE_PROSHLA and q + SSIM_Q_UP <= SSIM_Q_MAX:    # ткань испорчена сжатием: та же сторона, качество выше (одна перепробовка)
            r2, row2 = popytka(side, q + SSIM_Q_UP, i)
            if r2['ok']:
                r, row, sr = r2, row2, ssim(src, dst)
                row['ssim'] = sr.get('ssim_min')
        res['chisla'].update(bytes=r['bytes'], dolya_granej=r['ratio'], ssim_min=sr.get('ssim_min'), tekstur=sr.get('tekstur'), ssim_po_tekstoram=sr.get('po_tekstoram'),
                             storona_tekstur=row['storona'], kachestvo_jpeg=row['kachestvo'], stupen=i)
        res['status'], res['prichina'] = sr['status'], sr['prichina']
        break                                            # прошла / не проверено / не применяется / SSIM низкий — дальше вниз по текстурам не идём (ткань хуже не станет лучше)
    have = any(x['ok'] for x in res['popytki']) and os.path.exists(dst)      # dst — последняя удавшаяся копия (неудавшаяся его не трогает)
    if have:
        res['vyhod']['glb'] = [dst, sha256_file(dst)]
        res['chisla']['bytes'] = os.path.getsize(dst)
        if res['chisla']['bytes'] > limit:                  # сторож предела на слово не берём
            res['status'], res['prichina'] = NE_PROSHLA, P_RAZMER
    if have and res['status'] != NE_PROSHLA:
        _telefon(res, dst, phone, kadr)
    res['chisla']['vremya_s'] = round(time.time() - t0, 1)
    return res


def _telefon(res: dict, dst: str, phone, kadr) -> None:
    """Телефонная копия основной (`dst`) + SSIM кадра; дописывает `res` (общая для прежней упаковки и `upak_kak_nesz.upakovat`)."""
    p = phone(dst)
    res['chisla']['telefon'] = p.get('used')
    if p.get('used') == 'phone' and p.get('path') and os.path.exists(p['path']):
        res['vyhod']['glb_tel'] = [p['path'], sha256_file(p['path'])]
        res['chisla'].update(bytes_tel=os.path.getsize(p['path']), granej_tel=p.get('phone_tris'))
        k = kadr(dst, p['path']) if kadr else {'status': NE_PROVERENO, 'ssim': None, 'prichina': 'кадр не снимался'}
        res['chisla']['ssim_tel'] = k['ssim'] if k['ssim'] is not None else f"ne_provereno: {k['prichina']}"
        if k.get('ssim_vnutri') is not None:
            res['chisla']['ssim_tel_vnutri'] = k['ssim_vnutri']
        if k['status'] == NE_PROSHLA:
            res['chisla']['tel_pometka'] = P_SSIM_TEL          # пометка, не стоп: статус шага и копия остаются
    else:
        res['chisla']['telefon_prichina'] = p.get('reason') or ''


def _postavlennyj(tovar) -> str:
    """`glb_postavlen` товара (форма «на глаз»), если есть и он, и сырая, от которой считать перенос; иначе пусто."""
    post, syr = tovar.fayly.get('glb_postavlen'), tovar.fayly.get('glb_syroy')
    return post if post and syr and os.path.isfile(post) and os.path.isfile(syr) else ''


def dop_vhod(tovar, kontekst):
    """Вход сверх файлов (run.py `vhod_shaga`): поставленный файл — от него зависит размер упакованной модели; нет его, а вход — сырая сетка не в размере MCP — меры MCP.
    Иначе None: хеш прежний, готовое не пересчитывается."""
    from . import kontrakt as K  # noqa: PLC0415
    d = None
    post = _postavlennyj(tovar)
    if post:
        d = {'postavlen': K.sha_fayla(post)}
    else:
        syraya = _syraya_ne_v_razmer(tovar, tovar.fayly.get('glb_cvet'))
        d = {'syraya_po_razmeru_mcp': syraya[0]} if syraya else None
    if kak_nesz(kontekst):                                  # другой способ упаковки — другой результат: готовое прежним способом не берётся
        from . import upak_kak_nesz as UN  # noqa: PLC0415
        d = {**(d or {}), 'upak_kak_nesz': UN.VERSIYA}
        if kodek_nesz(kontekst) != 'jpeg':                  # другой кодек картинки — другой результат; у JPEG хеш прежний (готовое не пересчитывается)
            d['upak_kodek'] = kodek_nesz(kontekst)
    return d


def kodek_nesz(kontekst) -> str:
    """Кодек картинки упаковки «как несжатый»: настройка конвейера `upak_kodek` ('jpeg' по умолчанию | 'avif' | 'webp'; Z167-n21). Неизвестное значение — ошибка в `upak_kak_nesz.szhat`."""
    return str((getattr(kontekst, 'dop', None) or {}).get('upak_kodek') or 'jpeg').lower()


def kak_nesz(kontekst) -> bool:
    """Настройка конвейера `upak_kak_nesz` (dop графа или --dop; Z167-n13): упаковка «как несжатый» (`upak_kak_nesz.upakovat`) вместо лестницы `upakovat`. Включается настройкой, не кодом по товару."""
    return bool((getattr(kontekst, 'dop', None) or {}).get('upak_kak_nesz'))


def _syraya_ne_v_razmer(tovar, src: str | None) -> tuple[list, float] | None:
    """Вход — сама сырая сетка нейросети (форму забраковали до постановки, 011458: 1,99 м вместо 41 см) и она не в размере MCP → (меры [Ш, В, Г] см, множитель); иначе None.
    Множитель один на все оси — по высоте (без неё — по большей горизонтали): по осям не растягиваем, брак пропорций должен остаться виден на листе."""
    from . import kontrakt as K, shag_forma as F  # noqa: PLC0415
    syr = tovar.fayly.get('glb_syroy')
    if not (src and syr and os.path.isfile(src) and os.path.isfile(syr)) or K.sha_fayla(src) != K.sha_fayla(syr):
        return None
    nado = F._pasport_razmery(tovar) or F._pasport_razmery_2(tovar)
    f = mnozhitel_mcp(src, nado) if nado else None
    return (nado, f) if f else None


def vyrovnennaya(src: str) -> tuple:
    """(поворот на пол 3×3, низ, верх) сетки в метрах, уже стоящей на полу: у наклонённой коробка по осям файла выше самой вещи, и множитель по ней занижен.
    Вершины не читаются — коробка как в файле."""
    from . import na_polu as NP, postavit as PS  # noqa: PLC0415
    v = NP.vershiny(src)
    if v is None:
        lo, hi = NP.granicy(NP._chitat(src)[0])
        return np.eye(3), lo, hi
    M, _ = PS.k_polu(v, PS.pravila())
    v = v @ M.T
    return M, v.min(0), v.max(0)


def mnozhitel_mcp(src: str, nado: list) -> float | None:
    """Во сколько раз изменить сетку (сырая бывает и крупнее, и мельче), чтобы вышли меры MCP [Ш, В, Г] см (неизвестная — None); уже в размере или мерить не с чем — None.
    Меры берём у сетки, поставленной на пол (`vyrovnennaya`): высота тогда равна MCP точно, а расхождение по Ш/Г — настоящий брак. Его же берёт страница конвейеров."""
    from . import sverka_razmera as SR  # noqa: PLC0415
    try:
        _, lo, hi = vyrovnennaya(src)
        model = [round(float(x) * 100, 1) for x in hi - lo]
        if SR.sravnit(model, nado)[0] != 'ne_tot':
            return None
        f = nado[1] / model[1] if nado[1] else max(n for n in (nado[0], nado[2]) if n) / max(model[0], model[2])
    except (OSError, ValueError, KeyError, IndexError, TypeError, ZeroDivisionError):
        return None
    return f if abs(f - 1) > 0.02 else None


def po_mnozhitelyu(src: str, f: float, out: str, po: str = 'высоте') -> str:
    """Копия GLB с узлом над корнями: поставить на пол, умножить на `f`, низ на y=0, середина в x=z=0. Геометрия, сжатие и материалы не трогаются."""
    from . import na_polu as NP  # noqa: PLC0415
    povorot, lo, hi = vyrovnennaya(src)
    j, hvost = NP._chitat(src)
    M = np.eye(4)
    M[:3, :3] = f * povorot
    M[:3, 3] = [-f * (lo[0] + hi[0]) / 2, -f * lo[1], -f * (lo[2] + hi[2]) / 2]
    j['nodes'].append({'name': UZEL_RAZMERA, 'children': list(NP._korni(j)), 'matrix': [float(x) for x in M.T.ravel()], 'extras': {'mnozhitel': round(float(f), 3), 'po': po}})
    j['scenes'][j.get('scene', 0)]['nodes'] = [len(j['nodes']) - 1]
    NP._zapisat(out, j, hvost)
    return out


UZEL_RAZMERA = 'razmer-mcp'


def po_chemu(nado: list) -> str:
    return 'высоте' if nado[1] else 'большей стороне'


def razmer_v_fajle(put: str) -> list | None:
    """[множитель, 'по чему'] из узла `po_mnozhitelyu`; файл не подгоняли — None."""
    from . import na_polu as NP  # noqa: PLC0415
    try:
        x = next(n['extras'] for n in NP._chitat(put)[0]['nodes'] if n.get('name') == UZEL_RAZMERA)
        return [x['mnozhitel'], x['po']]
    except (OSError, ValueError, KeyError, StopIteration):
        return None


def _v_razmer_kartochki(tovar, src: str, td: str) -> tuple[str, str]:
    """Что паковать → (путь, '') или ('', причина «не проверено»). Форма «на глаз» и частей нет (или покраска не дала файла) — вход ещё в кадре сырой (≈2 м вместо карточки,
    10 товаров к4 14.12): переносим его той же постановкой, что шаг цвета переносит модель с частями; сеткой меток служит сама модель. Вход уже в кадре поставленного и товар
    без `glb_postavlen` — как есть, кроме самой сырой сетки не в размере MCP: её приводим к размеру одним множителем (`_syraya_ne_v_razmer`)."""
    post = _postavlennyj(tovar)
    if not post:
        syraya = _syraya_ne_v_razmer(tovar, src)
        return (po_mnozhitelyu(src, syraya[1], os.path.join(td, 'po-razmeru.glb'), po_chemu(syraya[0])), '') if syraya else (src, '')
    from . import shag_cvet as SC  # noqa: PLC0415
    kadr = SC._kadr_setki(src, tovar.fayly['glb_syroy'], post)
    if kadr == 'post':
        return src, ''
    if kadr is None:
        return '', 'кадр сетки не определён — размер по карточке не поставлен'
    p = SC._po_postavlennomu(tovar, src, {'mesh': src}, td)
    return (p[0], '') if p else ('', 'сырая и поставленная не аффинны — размер по карточке не поставлен')


def run(tovar, kontekst=None):
    """Шаг по договору частей (`kontrakt.py`): вход — `glb_cvet` (несжатый, цвет принят), выход — `glb` и `glb_tel` в папке товара. Паспорт не пишет.
    Файлы отдаются только при `proshla`/`ne_primenyaetsya`: «не проверено» и отказ не выглядят готовыми (договор: ne_provereno без файлов).
    В отданные файлы пишется метка происхождения (`proishozhdenie.py`), поэтому предел веса упаковке даётся с запасом на неё."""
    from . import kodom as KD  # noqa: PLC0415
    from . import kontrakt as K  # noqa: PLC0415
    from . import proishozhdenie as PR  # noqa: PLC0415
    if KD.est(tovar):
        return _qa_materialov(_s_metkoj(KD.upakovka(tovar, LIMIT_BYTES - PR.ZAPAS_METKI), tovar, kontekst), None)
    try:
        src = tovar.fayl('glb_cvet')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    with tempfile.TemporaryDirectory(prefix='upak-post-') as td:
        try:
            vhod, pochemu = _v_razmer_kartochki(tovar, src, td)
        except Exception as e:  # noqa: BLE001 — молча отдать модель в 2 м нельзя
            return K.ne_provereno(f'не вышло поставить по размеру карточки: {type(e).__name__}: {str(e)[:160]}')
        if not vhod:
            return K.ne_provereno(pochemu)
        po_kartochke = vhod != src
        dop = getattr(kontekst, 'dop', None) or {}
        nm = None
        if dop.get('upak_normali_izlom'):                        # Z167-n2: сглаженные нормали до сжатия (у сетки TRELLIS их нет — плоские грани «царапинами»)
            from . import normali as NM  # noqa: PLC0415
            b, nm = NM.dobavit(open(vhod, 'rb').read(), float(dop['upak_normali_izlom']))
            if nm['dobavleno']:
                vhod = os.path.join(td, 'normali.glb')
                open(vhod, 'wb').write(b)
        kontrol = _kontrol_vhoda(vhod)                                   # sha и длинная сторона входа упаковки — для обязательного QA в конце (materialy_modul.qa_glb)
        if kak_nesz(kontekst):
            from . import upak_kak_nesz as UN  # noqa: PLC0415
            r = UN.upakovat(vhod, tovar.novyj_put('glb'), limit=LIMIT_BYTES - PR.ZAPAS_METKI, **({'kodek': kodek_nesz(kontekst)} if kodek_nesz(kontekst) != 'jpeg' else {}))
        else:
            r = upakovat(vhod, tovar.novyj_put('glb'), limit=LIMIT_BYTES - PR.ZAPAS_METKI, stupeni=tuple(map(tuple, ((getattr(kontekst, 'dop', None) or {}).get('upak_stupeni') or STUPENI))))            # телефонная копия ляжет рядом: glb-tel.glb = IMYA_FAYLA['glb_tel']
        kontrol['sha_posle'] = _sha_ili_none(vhod)
        if nm is not None:
            r['chisla']['normali'] = nm
        if po_kartochke:
            r['chisla']['поставлена_по_карточке'] = True
            if razmer := razmer_v_fajle(vhod):
                r['chisla']['razmer_mcp'] = razmer               # подпись на странице
    vyhod = dict(r['vyhod']) if r['status'] in (PROSHLA, NE_PRIMENYAETSYA) else {}
    prichina = r['prichina'] or ''
    if r['status'] != PROSHLA and not prichina.strip():
        prichina = 'ssim не посчитан' if r['status'] == NE_PROVERENO else 'проверка не нужна'
    if r['detali']:
        prichina += ': ' + '; '.join(r['detali'])
    popytki = [f"ступень {x['stupen']}: текстуры {x['storona']}/q{x['kachestvo']}, доля граней {x['dolya_granej']}: " + ('влезло' if x['ok'] else str(x.get('prichina')))
               + (f", ssim {x['ssim']}" if x.get('ssim') is not None else '') for x in r['popytki']]
    rez = K.Rezultat(status=r['status'], prichina=prichina, chisla=r['chisla'], vyhod=vyhod, vremya_s=r['chisla'].get('vremya_s', 0.0), dollary=0.0, popytki=popytki)
    if rez.vyhod:
        _rovno(rez, tovar, kontekst)
    return _qa_materialov(_s_metkoj(rez, tovar, kontekst), kontrol).proverit()


def _materialy_modul():
    """`tools/scout/materialy_modul.py` (QA файла) — модуль лежит рядом с конвейером, не в пакете."""
    scout = os.path.abspath(os.path.join(HERE, '..'))
    if scout not in sys.path:
        sys.path.insert(0, scout)
    import materialy_modul as MM  # noqa: PLC0415
    return MM


def _sha_ili_none(put: str) -> str | None:
    try:
        return _materialy_modul().sha256_fajla(put)
    except Exception:  # noqa: BLE001 — не посчитался: QA потом скажет «оригинал не проверен», шаг не падает здесь
        return None


def _kontrol_vhoda(vhod: str) -> dict:
    """До упаковки: sha входного файла и его длинная сторона (метры) — с чем сверять результат."""
    k = {'sha_do': _sha_ili_none(vhod), 'dlinnaya': None}
    try:
        k['dlinnaya'] = _materialy_modul().masshtab_fajla(vhod)
    except Exception as e:  # noqa: BLE001
        k['dlinnaya_oshibka'] = f'{type(e).__name__}: {str(e)[:100]}'
    return k


def _qa_materialov(rez, kontrol):
    """ОБЯЗАТЕЛЬНЫЙ QA отданных файлов (Z167-ночь, директор 28.12; `materialy_modul.qa_glb`; флаг `materialy_modul` на него НЕ действует — он включает только разметку частей).
    Проверяет каждый отдаваемый GLB (основной и телефонный): вес ≤ предела, оригинал/вход не изменён (sha до и после), GLB разбирается, расширения объявлены, картинки открываются,
    карты данных не в AVIF/WebP, длинная сторона модели = длинной стороне входа упаковки (±3 %) и sha256 финального файла — в `chisla.qa_materialov` (его сверяют страница и манифест).
    fail → `ne_proshla` без файлов; review (не измерено) → остаётся `proshla`, причина — в `chisla` и `popytki`; сам QA упал → `ne_provereno` без файлов (не «прошёл»).
    Где входа нет (путь `kodom`) масштаб не сверяется — эталона нет."""
    if not rez.vyhod:
        return rez
    kontrol = kontrol or {}
    try:
        MM = _materialy_modul()
        fajly, tekst_fail, tekst_review = {}, [], []
        for imya, put in sorted(rez.vyhod.items()):
            if imya not in ('glb', 'glb_tel'):
                continue
            with open(put, 'rb') as f:
                b = f.read()
            q = MM.qa_glb(b, original_sha_ozhid=kontrol.get('sha_do'), original_sha_posle=kontrol.get('sha_posle'), limit=LIMIT_BYTES, masshtab_ozhid=kontrol.get('dlinnaya'))
            fajly[imya] = {'status': q['status'], 'sha256': q['sha256'], 'razmer_bajt': q['razmer_bajt'], 'masshtab_dlinnaya_m': q['masshtab_dlinnaya_m']}
            for p in q['proverki']:
                if p['status'] == 'fail':
                    tekst_fail.append(f"{imya}: {p['imya']} — {p['tekst']}")
                elif p['status'] == 'review':
                    tekst_review.append(f"{imya}: {p['imya']} — {p['tekst']}")
        if kontrol.get('sha_do') and not kontrol.get('sha_posle'):
            tekst_review.append('вход упаковки: sha после работы не посчитан — «оригинал не изменён» не проверено')
    except Exception as e:  # noqa: BLE001 — QA обязателен: не отработал — не «прошёл»
        rez.chisla['qa_materialov'] = {'status': 'ne_provereno', 'oshibka': f'{type(e).__name__}: {str(e)[:160]}'}
        rez.status, rez.prichina, rez.vyhod = NE_PROVERENO, f'qa_materialov не отработал: {type(e).__name__}: {str(e)[:120]}', {}
        return rez
    status = 'fail' if tekst_fail else 'review' if tekst_review else 'pass'
    rez.chisla['qa_materialov'] = {'status': status, 'fajly': fajly, 'masshtab_vhoda_m': kontrol.get('dlinnaya'), **({'fail': tekst_fail} if tekst_fail else {}), **({'review': tekst_review} if tekst_review else {})}
    if status == 'fail':
        rez.status, rez.prichina, rez.vyhod = NE_PROSHLA, ('qa_materialov: ' + '; '.join(tekst_fail))[:400], {}
    elif status == 'review':
        rez.popytki = [*rez.popytki, 'qa_materialov review: ' + '; '.join(tekst_review)]
    return rez


def _rovno(rez, tovar, kontekst) -> None:
    """Доворот — в сам файл (директор 14.12): любой потребитель видит модель ровной, а не только страница. Затем «криво» по готовому файлу: не прошла → решает
    глаз, файлы остаются. Мягкое без плоского дна не трогаем."""
    from . import krivo as KR  # noqa: PLC0415
    from . import na_polu as NP  # noqa: PLC0415
    try:
        from . import shag_forma as F  # noqa: PLC0415
        from . import postanovka as PO  # noqa: PLC0415
        kar = F.kartochka(tovar, kontekst)
        rol, imya, myagkie = (kar.get('role') or '').lower(), kar.get('name') or '', PO.rules().get('niz_po_karte_roli', [])
    except Exception:  # noqa: BLE001 — роли не узнать: проверяем как обычный товар
        rol, imya, myagkie = '', '', []
    if NP.myagkij(imya) or any(rol.startswith(w) for w in myagkie):
        return
    put = rez.vyhod.get('glb') or next(iter(rez.vyhod.values()))
    modeli = [getattr(tovar, 'fayly', {}).get('glb_syroy'), *sorted(set(rez.vyhod.values()))]
    ne = KR.pochemu_ne_trogat(tovar, kontekst, modeli)
    if ne and KR.dovernuta_ranshe(tovar):
        ne = ''
    if ne:
        rez.chisla['bez_dovorota'] = ne
    M, sboj = (None, '') if ne else KR.dovorot_fajla(put)
    if M is not None:
        for p in sorted(set(rez.vyhod.values())):
            NP.dovernut(p, M)
        rez.chisla['dovorot_grad'] = round(math.degrees(math.acos(max(-1.0, min(1.0, (float(M.trace()) - 1) / 2)))), 1)
    zamer = {'oshibka': sboj} if sboj else KR.izmerit(put)
    rez.chisla['krivo'] = zamer
    why = KR.prichiny(zamer)
    if why and ne and KR.odobrena(tovar, kontekst, modeli):     # слово человека об этой модели главнее: только пометка
        rez.chisla['krivo_ostavleno'] = f'годен по слову человека; по замеру криво: {", ".join(why)}'
        return
    if why and rez.status in (PROSHLA, NE_PRIMENYAETSYA):
        rez.status, rez.prichina = NE_PROSHLA, f'решает глаз: криво: {", ".join(why)}' + (f' | {rez.prichina}' if rez.prichina else '')
        rez.chisla['polosa'] = 'glazom'


def _s_metkoj(rez, tovar, kontekst):
    """Метка происхождения в каждый отданный GLB (основной и телефонный). Не записалась — файл всё равно идёт дальше с пометкой «без метки» (совет 315 P2):
    метка не ворота, «готово» считается по sha файла в паспорте."""
    from . import proishozhdenie as PR  # noqa: PLC0415
    if not rez.vyhod:
        return rez
    try:
        m = PR.metka(tovar, kontekst)
        for put in set(rez.vyhod.values()):
            PR.postavit(put, m)
    except Exception as e:  # noqa: BLE001 — товар из-за метки не теряем
        pometka = f'без метки: {type(e).__name__}: {str(e)[:160]}'
        rez.chisla['метка'] = pometka
        rez.prichina = ' | '.join(x for x in (rez.prichina, pometka) if x)
    for imya, kluch in (('glb', 'bytes'), ('glb_tel', 'bytes_tel')):
        if kluch in rez.chisla and imya in rez.vyhod:
            rez.chisla[kluch] = os.path.getsize(rez.vyhod[imya])
    return rez


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__.split('\n')[0])
        return 2
    r = upakovat(argv[0], argv[1])
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r['status'] == PROSHLA else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
