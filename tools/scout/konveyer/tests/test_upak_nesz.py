"""Z167-n8: `upak_kak_nesz.py` (упаковка «как несжатый») и `upak_priemka.py` (автоприёмка §3 совета Astra) — синтетика без Chromium и без gltfpack.
Упаковка: команда gltfpack как в совете; JPEG 4:4:4 один раз из PNG; лестница q95 → q94 → q92 при весе выше предела (предел включительно); доля упрощения = цель / граней, не больше 1;
файл результата — тот же JPEG (перекодировки нет), цвет атласа почти не меняется; не влезло на последней ступени — «не прошла», не молча.
Приёмка: ΔE2000 по таблице Sharma; тот же кадр — проходит; новое светлое/тёмное пятно, сдвиг силуэта, чужая яркость — красный; выбор самого лёгкого прошедшего; окно крупного плана внутри кадра;
проблемное место — где СТАРОЕ дальше всего. Не измерено ≠ прошло (Z167-n32): SSIM/цвет None или NaN — review с причиной «не измерено: <мерка>», вариант не выбирается,
шаг упаковки — ne_provereno; тонкие детали (IoU маски) — отдельной строкой. Мутанты (правка кода → проверка краснеет).
  python3 tools/scout/konveyer/tests/test_upak_nesz.py      (нужны numpy, scipy, PIL)"""
from __future__ import annotations

import io
import json
import os
import sys
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
KON = os.path.dirname(HERE)
sys.path.insert(0, KON)
sys.path.insert(0, os.path.dirname(KON))
sys.path.insert(0, os.path.dirname(KON))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_upak_nesz')
import upak_kak_nesz as U0  # noqa: E402
import upak_priemka as P0  # noqa: E402

PUT_U = os.path.join(KON, 'upak_kak_nesz.py')
PUT_P = os.path.join(KON, 'upak_priemka.py')
RNG = np.random.default_rng(11)


# ── вход: маленький GLB с текстурой ─────────────────────────────────────────────────────────────────────
def _png(side=256):
    from PIL import Image
    yy, xx = np.mgrid[0:side, 0:side]
    rgb = np.stack([120 + 60 * np.sin(xx / 17.0), 90 + 50 * np.cos(yy / 23.0), 60 + 40 * np.sin((xx + yy) / 31.0)], -1) + RNG.normal(0, 6, (side, side, 3))
    b = io.BytesIO()
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).save(b, 'PNG')
    return b.getvalue()


def _glb(path, n=12):
    import a1_tone as A
    g = np.linspace(0, 1, n)
    X, Y = np.meshgrid(g, g)
    pos = np.column_stack([X.ravel(), Y.ravel(), np.zeros(n * n)]).astype('<f4')
    uv = np.column_stack([X.ravel(), Y.ravel()]).astype('<f4')
    i = (np.arange(n - 1)[:, None] * n + np.arange(n - 1)[None, :]).ravel()
    idx = np.concatenate([np.column_stack([i, i + 1, i + n]), np.column_stack([i + 1, i + n + 1, i + n])]).astype('<u4')
    png = _png()
    parts = [pos.tobytes(), uv.tobytes(), idx.tobytes(), png]
    binc, views, off = b'', [], 0
    for p in parts:
        pad = (4 - off % 4) % 4
        binc += b'\0' * pad
        off += pad
        views.append({'buffer': 0, 'byteOffset': off, 'byteLength': len(p)})
        binc += p
        off += len(p)
    j = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}, 'indices': 2, 'material': 0}]}],
         'materials': [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}}}], 'textures': [{'source': 0}], 'images': [{'bufferView': 3, 'mimeType': 'image/png'}],
         'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': len(pos), 'type': 'VEC3', 'min': [0, 0, 0], 'max': [1, 1, 0]},
                       {'bufferView': 1, 'componentType': 5126, 'count': len(uv), 'type': 'VEC2'},
                       {'bufferView': 2, 'componentType': 5125, 'count': idx.size, 'type': 'SCALAR'}],
         'bufferViews': views, 'buffers': [{'byteLength': len(binc)}]}
    A.write_glb(path, j, binc)
    return len(idx), png


def _podmena(log='ok'):
    """Вместо gltfpack: копия входа как «результат» (вес = вес входа с JPEG); запоминает команды."""
    vyzovy = []

    def zapusk(cmd):
        vyzovy.append(cmd)
        with open(cmd[2], 'rb') as f, open(cmd[4], 'wb') as g:
            g.write(f.read())
        return 0, log + ' 100 triangles'
    return zapusk, vyzovy


# ── упаковка ───────────────────────────────────────────────────────────────────────────────────────────
def check_komanda(U):
    c = U.komanda('/a.glb', '/b.glb', 0.75, '/gp')
    assert c[:5] == ['/gp', '-i', '/a.glb', '-o', '/b.glb'] and c[c.index('-si') + 1] == '0.750000'
    for k, v in (('-se', '0.0015'), ('-vp', '14'), ('-vt', '16'), ('-vn', '12')):
        assert c[c.index(k) + 1] == v, (k, c)
    assert '-cc' in c and '-sv' in c and '-slb' in c, 'сжатие, вес атрибутов, запертые границы — как в совете'
    assert U.komanda('/a', '/b', 1.7)[5:7] == ['-si', '1.000000'], 'доля не больше 1 (цель больше граней — упрощения нет)'


def check_jpeg(U):
    from PIL import Image, JpegImagePlugin
    png = _png()
    j95, j92 = U.jpeg_iz_png(png, 95), U.jpeg_iz_png(png, 92)
    im = Image.open(io.BytesIO(j95))
    assert im.format == 'JPEG' and JpegImagePlugin.get_sampling(im) == 0, 'JPEG 4:4:4 (без прореживания цвета)'
    assert len(j95) > len(j92), 'качество выше — файл больше'
    a = np.asarray(Image.open(io.BytesIO(png)).convert('RGB')).astype(int)
    b = np.asarray(im.convert('RGB')).astype(int)
    assert np.abs(a - b).mean() < 4.5, ('цвет атласа почти не меняется', float(np.abs(a - b).mean()))


def check_szhat_prostoj(U, tmp):
    vh = os.path.join(tmp, 'syroj.glb')
    n, _ = _glb(vh)
    zap, vyz = _podmena()
    r = U.szhat(vh, os.path.join(tmp, 'o1'), celi=(n // 2, n // 4), predel=10 ** 9, zapusk=zap)
    assert r['granej_vhod'] == n, r['granej_vhod']
    for cel, v in r['varianty'].items():
        assert v['status'] == 'proshla' and v['q'] == 95 and v['jpeg_bez_perekodirovki'] is True, (cel, v)
    d = [c[c.index('-si') + 1] for c in vyz]
    assert d == [f'{min(1.0, int(c) / n):.6f}' for c in r['varianty']], ('доля = цель / граней', d)
    import a1_tone as A
    assert len({v['put'] for v in r['varianty'].values()}) == 2, 'у каждой цели свой файл'
    j, b = A.read_glb(r['varianty'][str(n // 2)]['put'])
    assert j['images'][0]['mimeType'] == 'image/jpeg', 'картинка в файле помечена как JPEG'


def check_lestnica(U, tmp):
    vh = os.path.join(tmp, 'syroj2.glb')
    n, _ = _glb(vh)
    zap, _ = _podmena()
    r0 = U.szhat(vh, os.path.join(tmp, 'o2'), celi=(n // 2,), predel=10 ** 9, zapusk=zap)
    v95 = r0['varianty'][str(n // 2)]['bajt']
    r1 = U.szhat(vh, os.path.join(tmp, 'o3'), celi=(n // 2,), predel=v95, zapusk=zap)
    assert r1['varianty'][str(n // 2)]['q'] == 95, 'вес ровно в предел — проходит (предел включительно)'
    r2 = U.szhat(vh, os.path.join(tmp, 'o4'), celi=(n // 2,), predel=v95 - 1, zapusk=zap)
    v = r2['varianty'][str(n // 2)]
    assert v['q'] in (94, 92) and v['status'] == 'proshla' and [p['q'] for p in v['popytki']][:2] == [95, 94], v
    r3 = U.szhat(vh, os.path.join(tmp, 'o5'), celi=(n // 2,), predel=1000, zapusk=zap)
    v3 = r3['varianty'][str(n // 2)]
    assert v3['status'] == 'ne_proshla' and v3['prichina'] == 'bolshe_predela' and [p['q'] for p in v3['popytki']] == [95, 94, 92], ('не влезло — не молча', v3)
    r4 = U.szhat(vh, os.path.join(tmp, 'o6'), celi=(n // 2,), predel=10 ** 9, zapusk=lambda c: (1, 'упал'))
    assert r4['varianty'][str(n // 2)]['prichina'] == 'gltfpack_upal'


def check_cvet_ne_trogaem(U, tmp):
    """Атлас в файле результата = исходный PNG ± ошибка JPEG; цвет шагом не правится."""
    from PIL import Image
    import a1_tone as A
    vh = os.path.join(tmp, 'syroj3.glb')
    _glb(vh)
    zap, _ = _podmena()
    r = U.szhat(vh, os.path.join(tmp, 'o7'), celi=(100,), predel=10 ** 9, zapusk=zap)
    j0, b0 = A.read_glb(vh)
    j1, b1 = A.read_glb(r['varianty']['100']['put'])
    a = np.asarray(Image.open(io.BytesIO(A.image_bytes(j0, b0, 0))).convert('RGB')).astype(int)
    b = np.asarray(Image.open(io.BytesIO(A.image_bytes(j1, b1, 0))).convert('RGB')).astype(int)
    assert np.abs(a - b).mean() < 4.5 and np.abs(a - b).max() < 60, 'цвет атласа не правился'


# ── приёмка ────────────────────────────────────────────────────────────────────────────────────────────
def _kadr(s=200, L=None):
    yy, xx = np.mgrid[0:s, 0:s]
    krug = ((xx - s / 2) ** 2 + (yy - s / 2) ** 2) < (s * 0.4) ** 2
    rgb = np.zeros((s, s, 4), np.uint8)
    base = np.stack([150 + 30 * np.sin(xx / 9.0), 110 + 20 * np.cos(yy / 11.0), 80 + 0 * xx], -1)
    rgb[..., :3] = np.clip(base, 0, 255)
    rgb[..., 3] = np.where(krug, 255, 0)
    return rgb


def check_upakovat_review(U, tmp):
    """Z167-n32: приёмка вернула review (мерка не измерена) — шаг упаковки `ne_provereno` с причиной «не измерено: ssim», файла нет; не proshla и не «деталь потеряна»."""
    d = os.path.join(tmp, 'rv')
    os.makedirs(d)
    src, dst = os.path.join(d, 'syroj.glb'), os.path.join(d, 'vyhod.glb')
    open(src, 'wb').write(b'g' * 100)

    def szhat_f(s, papka, predel=0, **kw):
        os.makedirs(papka, exist_ok=True)
        put = os.path.join(papka, 'szhatyj-100k.glb')
        open(put, 'wb').write(b'z' * 50)
        return {'granej_vhod': 400000, 'varianty': {'100000': {'status': 'proshla', 'bajt': 50, 'q': 95, 'granej': 100000, 'put': put}}}

    def priemka_f(s, papka, rab=None, **kw):
        return {'varianty': {'100k': {'put': os.path.join(papka, 'szhatyj-100k.glb'), 'bajt': 50, 'status': 'review', 'vse_kadry_prochli': False, 'plohie_kadry': [],
                                      'ne_izmereno_kadry': ['a000:ssim', 'sverhu:ssim']}},
                'vybor': {'vybran': None, 'status': 'review', 'na_review': ['100k']}}
    r = U.upakovat(src, dst, szhat_f=szhat_f, priemka_f=priemka_f, rab=os.path.join(d, 'rab'))
    assert r['status'] == 'ne_provereno' and r['prichina'] == 'не измерено: ssim', ('не измерено — на проверку, не «прошла» и не «деталь потеряна»', r['status'], r['prichina'])
    assert r['detali'] == ['a000:ssim', 'sverhu:ssim'] and not os.path.exists(dst), r


def check_deltae(P):
    a = np.array([[50.0, 2.6772, -79.7751], [50.0, 2.5, 0.0], [50.0, 0.0, 0.0]])
    b = np.array([[50.0, 0.0, -82.7485], [73.0, 25.0, -18.0], [50.0, 0.0, 0.0]])
    d = P.ciede2000(a, b)
    assert abs(d[0] - 2.0425) < 1e-3 and abs(d[1] - 27.1492) < 1e-3 and d[2] == 0.0, ('таблица Sharma 2005', d.tolist())


def check_merka_odinakovye(P):
    k = _kadr()
    r = P.merka_pary(k, k.copy())
    assert r['prochla'] and r['de_med'] == 0.0 and r['iou'] == 1.0 and r['svetloe_pyatno'] == 0.0 and r['temnoe_pyatno'] == 0.0, r


def check_merka_pyatno(P):
    k = _kadr()
    for znak, kl in ((+1, 'svetloe_pyatno'), (-1, 'temnoe_pyatno')):
        c = k.copy()
        c[60:100, 60:100, :3] = np.clip(c[60:100, 60:100, :3].astype(int) + znak * 40, 0, 255)
        r = P.merka_pary(k, c)
        assert r[kl] > 0.001 and not r['prochla'] and kl in r['plohie'], (kl, r)
    c = k.copy()
    c[60:63, 60:63, :3] = np.clip(c[60:63, 60:63, :3].astype(int) + 40, 0, 255)
    assert P.merka_pary(k, c)['svetloe_pyatno'] <= 0.001, 'точечный след меньше 0,1 % предмета — не пятно'
    from scipy.ndimage import binary_erosion
    krug = k[..., 3] > 250
    kont = krug & ~binary_erosion(krug, iterations=1)
    c = k.copy()
    c[kont, :3] = np.clip(c[kont, :3].astype(int) + 25, 0, 255)
    r = P.merka_pary(k, c)
    assert r['prochla'], 'внешний контур (3 px) исключён из мерки: кромка с фоном не считается'
    assert r['pikselej'] < 0.96 * int(krug.sum()), ('контур отступлен на 3 px: в мерке меньше точек, чем в силуэте', r['pikselej'], int(krug.sum()))


def check_merka_cvet_i_kontur(P):
    k = _kadr()
    c = k.copy()
    c[..., :3] = np.clip(c[..., :3].astype(int) + 9, 0, 255)
    r = P.merka_pary(k, c)
    assert not r['prochla'] and 'de_med' in r['plohie'], ('общий сдвиг цвета ΔE>1 — красный', r)
    s = np.zeros_like(k)
    s[:, 4:] = k[:, :-4]
    r2 = P.merka_pary(k, s)
    assert r2['iou'] < 0.995 and 'iou' in r2['plohie'], ('сдвиг силуэта', r2)
    assert P.merka_pary(k, np.zeros_like(k))['prochla'] is False, 'пустой кадр — не проход'


def check_vybor(P):
    v = {'200k': dict(bajt=4900000, vse_kadry_prochli=True), '150k': dict(bajt=4700000, vse_kadry_prochli=True), '100k': dict(bajt=4400000, vse_kadry_prochli=False)}
    assert P.vybrat(v) == {'vybran': '150k', 'status': 'proshla'}, 'самый лёгкий из ПРОШЕДШИХ, не самый лёгкий вообще'
    assert P.vybrat({'100k': dict(bajt=1, vse_kadry_prochli=False)}) == {'vybran': None, 'status': 'ne_proshla'}
    assert P.vybrat({}) == {'vybran': None, 'status': 'ne_proshla'}


def _polosa(h, w, s=200):
    k = _kadr(s)
    k[..., 3] = 0
    y0, x0 = s // 2 - h // 2, s // 2 - w // 2
    k[y0:y0 + h, x0:x0 + w, 3] = 255
    return k


def check_ne_izmereno_ssim(P):
    """Z167-n32 (находка Astra, урок 923): SSIM=None — не «прошло». Полоса 10×40 px: цвет мерить есть где (после отступа 3 px ≥ 100 точек), окна SSIM 7×7 мало → None."""
    k = _polosa(10, 40)
    r = P.merka_pary(k, k.copy())
    assert r['ssim'] is None and r['de_med'] == 0.0, ('полоса: SSIM не мерится, цвет мерится', r)
    assert r['status'] == 'review' and r['prochla'] is False, ('не измерено ≠ прошло', r)
    assert r['ne_izmereno'] == ['ssim'] and 'не измерено: ssim' in r['prichiny'] and r['plohie'] == [], r
    assert r['tonkie_detali'] == {'iou_maski': 1.0, 'porog': 0.995, 'status': 'ok'}, ('тонкие детали — отдельной строкой', r['tonkie_detali'])


def check_ne_izmereno_tonkij(P):
    """Проволока 4 px: после отступа цвет мерить негде — все мерки цвета/пятен/SSIM «не измерено», статус review; сдвиг проволоки ловит IoU маски — красный."""
    k = _kadr()
    k[..., 3] = 0
    k[40:44, 20:180, 3] = 255
    k[20:180, 100:104, 3] = 255
    r = P.merka_pary(k, k.copy())
    assert r['status'] == 'review' and not r['prochla'], r
    assert set(r['ne_izmereno']) == {'de_med', 'de_p95', 'ssim', 'svetloe_pyatno', 'temnoe_pyatno'}, r['ne_izmereno']
    assert r['tonkie_detali']['status'] == 'ok', r['tonkie_detali']
    c = np.zeros_like(k)
    c[:, 6:] = k[:, :-6]
    r2 = P.merka_pary(k, c)
    assert r2['status'] == 'ne_proshla' and 'iou' in r2['plohie'] and r2['tonkie_detali']['status'] == 'ne_proshla', ('порог нарушен — красный главнее «не измерено»', r2)
    pusto = np.zeros_like(k)
    r3 = P.merka_pary(pusto, pusto.copy())
    assert r3['status'] == 'ne_proshla' and r3['plohie'] == ['net_predmeta'], ('пустые кадры — «предмет не найден», не review', r3)


def check_ocenit_nan(P):
    zn = dict(iou=1.0, de_med=0.1, de_p95=0.5, ssim=0.99, svetloe_pyatno=0.0, temnoe_pyatno=0.0)
    assert P.ocenit(zn)['status'] == 'ok'
    for m in zn:
        for plohoe in (None, float('nan'), float('inf')):
            r = P.ocenit({**zn, m: plohoe})
            assert r['status'] == 'review' and r['prochla'] is False and r['ne_izmereno'] == [m] and f'не измерено: {m}' in r['prichiny'], (m, plohoe, r)
    r = P.ocenit({**zn, 'ssim': None, 'de_med': 5.0})
    assert r['status'] == 'ne_proshla' and r['plohie'] == ['de_med'] and r['ne_izmereno'] == ['ssim'], ('красный главнее; «не измерено» всё равно в причинах', r)


def check_status_i_vybor_review(P):
    ok, rv, ne = {'status': 'ok', 'prochla': True}, {'status': 'review', 'prochla': False}, {'status': 'ne_proshla', 'prochla': False}
    assert P.status_varianta({'a': ok, 'b': ok}) == 'ok'
    assert P.status_varianta({'a': ok, 'b': rv}) == 'review', 'один не измеренный кадр — весь вариант на проверку'
    assert P.status_varianta({'a': rv, 'b': ne}) == 'ne_proshla'
    assert P.status_varianta({}) == 'ne_proshla', 'нет кадров — не проход'
    v = {'100k': dict(bajt=1, vse_kadry_prochli=False, status='review')}
    assert P.vybrat(v) == {'vybran': None, 'status': 'review', 'na_review': ['100k']}, 'review не выбирается и не выдаётся за «не прошла»'
    v['200k'] = dict(bajt=9, vse_kadry_prochli=True, status='ok')
    assert P.vybrat(v) == {'vybran': '200k', 'status': 'proshla', 'na_review': ['100k']}, 'лёгкий не измеренный не выбран вместо проверенного'


def _priemka_sintetika(P, kadr_f):
    """priemka() целиком без Chromium: съёмка и чтение кадров подменены синтетикой (kadr_f(tag, name) → RGBA); один вариант 100k."""
    star_snyat, star_kadr = P.snyat, P.kadr
    P.snyat = lambda rab, modeli, vidy, **kw: {'kamera': None, 'oshibki': []}
    P.kadr = lambda rab, tag, name: kadr_f(tag, name)
    try:
        with remlab_tmp.tmpdir('upak-priemka-') as d:
            open(os.path.join(d, 'syroj.glb'), 'wb').write(b'g' * 100)
            open(os.path.join(d, 'szhatyj-100k.glb'), 'wb').write(b'z' * 50)
            return P.priemka(os.path.join(d, 'syroj.glb'), d, rab=os.path.join(d, 'rab'))
    finally:
        P.snyat, P.kadr = star_snyat, star_kadr


def check_priemka_review_celikom(P):
    """a4 (приёмка n32): сборка варианта в priemka() — полоса тоньше окна SSIM на всех кадрах → вариант review, НЕ «все кадры прошли», vybor review, ничего не выбрано."""
    def kadr_f(tag, name):
        if name.startswith('krupno'):
            k = np.zeros((P.KRUPNO, P.KRUPNO, 4), np.uint8)
            k[..., :3] = 140
            k[500:510, 500:540, 3] = 255
            return k
        return _polosa(10, 40)
    res = _priemka_sintetika(P, kadr_f)
    v = res['varianty']['100k']
    assert v['status'] == 'review' and v['vse_kadry_prochli'] is False, ('не измеренный вариант — не «прошёл»', v['status'], v['vse_kadry_prochli'])
    assert v['ne_izmereno_kadry'] and all(x.endswith(':ssim') for x in v['ne_izmereno_kadry']) and v['plohie_kadry'] == [], v['ne_izmereno_kadry'][:4]
    assert v['tonkie_detali'] == {'iou_maski_min': 1.0, 'kadry_nizhe_poroga': []}, v['tonkie_detali']
    assert res['vybor'] == {'vybran': None, 'status': 'review', 'na_review': ['100k']}, res['vybor']


def check_priemka_ok_celikom(P):
    """Контроль: тот же путь, предмет — круг (все мерки измерены, кадры одинаковые) → ok, выбран 100k."""
    def kadr_f(tag, name):
        return _kadr(P.KRUPNO) if name.startswith('krupno') else _kadr()
    res = _priemka_sintetika(P, kadr_f)
    v = res['varianty']['100k']
    assert v['status'] == 'ok' and v['vse_kadry_prochli'] is True and not v['ne_izmereno_kadry'], (v['status'], v['ne_izmereno_kadry'][:4], v['plohie_kadry'][:4])
    assert res['vybor'] == {'vybran': '100k', 'status': 'proshla'}, res['vybor']


def check_okno_i_goryachee(P):
    y0, y1, x0, x1 = P.okno(5, 2040, 2048)
    assert (y0, x1) == (0, 2048) and y1 - y0 == 1024 and x1 - x0 == 1024, 'окно целиком внутри кадра'
    y0, y1, x0, x1 = P.okno(2040, 5, 2048)
    assert (y1, x0) == (2048, 0), 'и у нижнего/левого края'
    k = _kadr(300)
    o = k.copy()
    o[200:260, 40:100, :3] = np.clip(o[200:260, 40:100, :3].astype(int) + 60, 0, 255)
    cy, cx, sc = P.goryachee(k, o, {'okno_goryachee': 40})
    assert 190 <= cy <= 270 and 30 <= cx <= 110 and sc > 3, ('проблемное место — где старое дальше всего', cy, cx, sc)


def check_pyatno_size(P):
    m = np.zeros((20, 20), bool)
    m[2:5, 2:5] = True
    m[10:12, 10:12] = True
    assert P.najbolshee_pyatno(m) == 9 and P.najbolshee_pyatno(np.zeros((5, 5), bool)) == 0


PROVERKI_U = [check_komanda, check_jpeg]
PROVERKI_UT = [check_szhat_prostoj, check_lestnica, check_cvet_ne_trogaem, check_upakovat_review]
PROVERKI_P = [check_deltae, check_merka_odinakovye, check_merka_pyatno, check_merka_cvet_i_kontur, check_vybor, check_okno_i_goryachee, check_pyatno_size,
              check_ne_izmereno_ssim, check_ne_izmereno_tonkij, check_ocenit_nan, check_status_i_vybor_review, check_priemka_review_celikom, check_priemka_ok_celikom]

MUTANTY_U = [
    ("KLJUCHI = ['-cc', '-sv', '-slb', '-se', '0.0015', '-vp', '14', '-vt', '16', '-vn', '12']", "KLJUCHI = ['-cc', '-sv', '-se', '0.0015', '-vp', '14', '-vt', '12', '-vn', '12']"),
    ("'-si', f'{min(1.0, dolya):.6f}']", "'-si', f'{dolya:.6f}']"),
    ("im.save(b, 'JPEG', quality=int(q), subsampling=0, optimize=True)", "im.save(b, 'JPEG', quality=int(q), subsampling=2, optimize=True)"),
    ("LESTNICA = (95, 94, 92)", "LESTNICA = (92, 94, 95)"),
    ("            if ves <= predel:", "            if ves < predel:"),
    ("    nj['images'][A.base_color_image(nj)]['mimeType'] = 'image/jpeg'\n", ""),
    ("            if q not in jpgs:\n                jpgs[q] = kartinka_iz_png(png, kodek, q)", "            jpgs[q] = kartinka_iz_png(png, kodek, 80)"),
    ("            info.update(status='ne_proshla', prichina='bolshe_predela', bajt=info['popytki'][-1]['bajt'])", "            info.update(status='proshla', bajt=info['popytki'][-1]['bajt'])"),
    ("rc, log = zapusk(komanda(vh, imya, cel / n0, gltfpack))", "rc, log = zapusk(komanda(vh, imya, cel / n0 / 2, gltfpack))"),
    ("        if not vyb and (m.get('vybor') or {}).get('status') == 'review':", "        if False:"),
]
MUTANTY_P = [
    ("PORO = dict(ssim=0.985, de_med=1.0, de_p95=3.0, iou=0.995, pyatno=0.001, dl_pyatna=5.0,", "PORO = dict(ssim=0.985, de_med=1.0, de_p95=3.0, iou=0.995, pyatno=0.5, dl_pyatna=5.0,"),
    ("PORO = dict(ssim=0.985, de_med=1.0, de_p95=3.0, iou=0.995, pyatno=0.001, dl_pyatna=5.0,", "PORO = dict(ssim=0.985, de_med=50.0, de_p95=3.0, iou=0.995, pyatno=0.001, dl_pyatna=5.0,"),
    ("PORO = dict(ssim=0.985, de_med=1.0, de_p95=3.0, iou=0.995, pyatno=0.001, dl_pyatna=5.0,", "PORO = dict(ssim=0.985, de_med=1.0, de_p95=3.0, iou=0.2, pyatno=0.001, dl_pyatna=5.0,"),
    ("    r['temnoe_pyatno'] = round(najbolshee_pyatno((dl < -P['dl_pyatna']) & vn) / predmet, 5)", "    r['temnoe_pyatno'] = 0.0"),
    ("    r['svetloe_pyatno'] = round(najbolshee_pyatno((dl > P['dl_pyatna']) & vn) / predmet, 5)", "    r['svetloe_pyatno'] = 0.0"),
    ("    if (ur | uc).sum() < 100:", "    if False:"),
    ("    if vn.sum() >= 100:", "    if True:"),
    # Z167-n32: «не измерено» → ok (повтор урока 923) — каждый путь красный
    ("    status = STATUS_NE if plohie else (STATUS_REVIEW if ne_izm else STATUS_OK)", "    status = STATUS_NE if plohie else STATUS_OK"),
    ("        return x is not None and bool(np.isfinite(float(x)))", "        return x is not None"),
    ("    return STATUS_NE if STATUS_NE in st or not kadry else (STATUS_REVIEW if STATUS_REVIEW in st else STATUS_OK)", "    return STATUS_NE if STATUS_NE in st or not kadry else STATUS_OK"),
    ("        return {'vybran': None, 'status': STATUS_REVIEW if na_review else 'ne_proshla', **dop}", "        return {'vybran': None, 'status': 'ne_proshla', **dop}"),
    ("    r['tonkie_detali'] = dict(iou_maski=round(iou, 5), porog=P['iou'], status=STATUS_OK if iou >= P['iou'] else STATUS_NE)", "    r['tonkie_detali'] = dict(iou_maski=round(iou, 5), porog=P['iou'], status=STATUS_OK)"),
    # a4 (приёмка n32): сборка варианта в priemka() — review не должен стать «все кадры прошли»
    ("vse_kadry_prochli=st == STATUS_OK", "vse_kadry_prochli=st != STATUS_NE"),
    ("        st = status_varianta(kadry)", "        st = STATUS_OK if all(c['prochla'] or c.get('status') == STATUS_REVIEW for c in kadry.values()) else STATUS_NE"),
    ("    return {'vybran': min(proshli)[2], 'status': 'proshla', **dop}", "    return {'vybran': min((v['bajt'], k) for k, v in varianty.items())[1], 'status': 'proshla', **dop}"),
    ("    y0 = int(min(max(cy - okno_px // 2, 0), razmer - okno_px))", "    y0 = int(max(cy - okno_px // 2, 0))"),
    ("    cy, cx = np.unravel_index(int(np.argmax(sm)), sm.shape)", "    cy, cx = np.unravel_index(int(np.argmin(sm)), sm.shape)"),
    ("    Sl = 1 + 0.015 * (Lb - 50) ** 2 / np.sqrt(20 + (Lb - 50) ** 2)", "    Sl = 1.0"),
    ("    vn = binary_erosion(obshch, iterations=int(P['otstup']))", "    vn = obshch"),
]


def _mut(put, star, nov, imya):
    src = open(put, encoding='utf-8').read()
    assert src.count(star) == 1, ('мутант не нашёл место ровно один раз', star, src.count(star))
    mod = types.ModuleType(imya)
    mod.__file__ = put
    exec(compile(src.replace(star, nov), put, 'exec'), mod.__dict__)
    return mod


def _prognat(M, spisok, tmp=None):
    padeniya = []
    for ch in spisok:
        try:
            ch(M, tmp) if tmp is not None else ch(M)
        except Exception as e:                                                      # noqa: BLE001
            padeniya.append((ch.__name__, repr(e)[:200]))
    return padeniya


def _vse(U, P, tmp):
    return _prognat(U, PROVERKI_U) + _prognat(U, PROVERKI_UT, tmp) + _prognat(P, PROVERKI_P)


def test_proverki(tmp_path):
    p = _vse(U0, P0, str(tmp_path))
    assert not p, p


def test_mutanty(tmp_path):
    zhivye = []
    for i, (star, nov) in enumerate(MUTANTY_U):
        d = tmp_path / f'u{i}'
        d.mkdir()
        if not (_prognat(_mut(PUT_U, star, nov, 'upak_mut'), PROVERKI_U) + _prognat(_mut(PUT_U, star, nov, 'upak_mut'), PROVERKI_UT, str(d))):
            zhivye.append(star)
    for i, (star, nov) in enumerate(MUTANTY_P):
        if not _prognat(_mut(PUT_P, star, nov, 'priemka_mut'), PROVERKI_P):
            zhivye.append(star)
    assert not zhivye, ('мутанты остались зелёными', zhivye)


if __name__ == '__main__':
    with remlab_tmp.tmpdir('upak-nesz-test-') as tmp:
        p = _vse(U0, P0, tmp)
        for n, e in p:
            print('КРАСНЫЙ', n, e)
        zh = []
        for i, (star, nov) in enumerate(MUTANTY_U):
            d = os.path.join(tmp, f'u{i}')
            os.makedirs(d)
            M = _mut(PUT_U, star, nov, 'upak_mut')
            if not (_prognat(M, PROVERKI_U) + _prognat(M, PROVERKI_UT, d)):
                zh.append(star)
                print('МУТАНТ ЗЕЛЁНЫЙ:', star)
        for star, nov in MUTANTY_P:
            if not _prognat(_mut(PUT_P, star, nov, 'priemka_mut'), PROVERKI_P):
                zh.append(star)
                print('МУТАНТ ЗЕЛЁНЫЙ:', star)
        n = len(PROVERKI_U) + len(PROVERKI_UT) + len(PROVERKI_P)
        print(f'проверок {n} · красных {len(p)} · мутантов {len(MUTANTY_U) + len(MUTANTY_P)} · зелёных мутантов {len(zh)}')
        sys.exit(1 if (p or zh) else 0)
