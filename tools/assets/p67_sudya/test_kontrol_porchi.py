"""Тесты Z4452 (контрольные ухудшения для зрячего судьи): маска части, каждая из четырёх порч, сборка GLB, детерминизм, критерий «хуже / не подменять» на все копии.
Без сети, без ключей, без настоящих моделей: синтетический лист 160×160 и геометрия из трёх пар треугольников (зад, перед, бок). Запуск (cpu1):
python -I -B -m pytest tools/assets/p67_sudya/test_kontrol_porchi.py -q -p no:cacheprovider. Файлы — только в tmp_path."""
import copy
import io
import json
import os
import re
import struct
import sys

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kontrol_porchi as KP  # noqa: E402
import n60_lab_dovodka as LAB  # noqa: E402
import sudya as S  # noqa: E402

R = KP.pravila()
W = H = 160


def quad(x0, y0, x1, y1, z, nz, u0, v0, u1, v1, base):
    """Прямоугольник из двух треугольников на плоскости z с нормалью nz; UV — прямоугольник листа [u0,u1]×[v0,v1]."""
    V = [[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z]]
    UV = [[u0, v0], [u1, v0], [u1, v1], [u0, v1]]
    F = [[0, 1, 2], [0, 2, 3]] if nz > 0 else [[0, 2, 1], [0, 3, 2]]
    return V, UV, [[a + base for a in f] for f in F]


def geom_test(perekryt=False):
    """Зад (−Z) — левая половина листа, перед (+Z) — правая; бок (+X) — низ листа; perekryt=True: бок заходит в левый угол задней стенки (общие тексели)."""
    parts = [quad(0, 0, 1, 1, 0.0, -1, 0.02, 0.02, 0.48, 0.60, 0),
             quad(0, 0, 1, 1, 1.0, +1, 0.52, 0.02, 0.98, 0.60, 4)]
    if perekryt:
        parts.append(quad(1, 0, 1, 1, 0.5, 0, 0.02, 0.62, 0.30, 0.98, 8))
    V, UV, F = [], [], []
    for v, u, f in parts:
        V += v
        UV += u
        F += f
    V, UV, F = np.array(V, float), np.array(UV, float), np.array(F, np.int64)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    N = np.cross(b - a, c - a)
    N = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
    N[-2:] = N[-2:] if perekryt else N[-2:]
    return {'V': V, 'F': F, 'UV': UV, 'offset': np.zeros(2), 'scale': np.ones(2), 'N': N}


def geom_bok_perekryvaet():
    """Бок с нормалью +X, UV — НА ТЕХ ЖЕ текселях, что задняя стенка (общий лист)."""
    g = geom_test()
    v, u, f = quad(1, 0, 1, 1, 0.5, 0, 0.02, 0.02, 0.30, 0.40, 8)
    V = np.vstack([g['V'], np.array(v, float)])
    UV = np.vstack([g['UV'], np.array(u, float)])
    F = np.vstack([g['F'], np.array(f, np.int64)])
    N = np.vstack([g['N'], np.array([[1.0, 0, 0], [1.0, 0, 0]])])
    return {'V': V, 'F': F, 'UV': UV, 'offset': np.zeros(2), 'scale': np.ones(2), 'N': N}


def list_teksturnyj(seed=1):
    """Лист с зерном: серо-бежевая основа + шум (чтобы «снять фактуру» и «полосы» было что мерить)."""
    rng = np.random.default_rng(seed)
    base = np.array([168, 140, 104], float)
    img = base + rng.normal(0, 9, (H, W, 1)) + rng.normal(0, 3, (H, W, 3))
    return np.clip(img, 0, 255).astype(np.uint8)


def glb_iz_lista(rgb, extra=b'GEOMETRIA-NE-TROGAT-1234'):
    """Минимальный GLB в раскладке n60_glb_zamena.Glb: картинка AVIF — bufferView 0 в начале бинарного куска, дальше «геометрия» (байты, не разбираются)."""
    bio = io.BytesIO()
    Image.fromarray(rgb).save(bio, 'AVIF', quality=95, speed=6)
    avif = bio.getvalue()
    pad = (4 - len(avif) % 4) % 4
    binb = avif + b'\0' * pad + extra
    binb += b'\0' * ((4 - len(binb) % 4) % 4)
    js = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': len(binb)}],
          'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(avif)}, {'buffer': 0, 'byteOffset': len(avif) + pad, 'byteLength': len(extra)}],
          'images': [{'bufferView': 0, 'mimeType': 'image/avif'}]}
    jb = json.dumps(js, separators=(',', ':')).encode()
    jb += b' ' * ((4 - len(jb) % 4) % 4)
    body = struct.pack('<I4s', len(jb), b'JSON') + jb + struct.pack('<I4s', len(binb), b'BIN\0') + binb
    return struct.pack('<4sII', b'glTF', 2, 12 + len(body)) + body


def maska_zad():
    m, ms = KP.maska_chasti(geom_test(), [0, 0, -1], 0.7, W, H, 1)
    return m, ms


# --------------------------------------------------------------------------------------------------------------- план и правила

def test_plan_10_kopij_5_tovarov_po_2_porchi():
    plan = R['plan']
    assert len(plan) == 10
    assert len({x['id'] for x in plan}) == 10
    po_tovaru = {}
    for x in plan:
        assert x['tip'] in R['tipy']
        po_tovaru.setdefault(x['tovar'], []).append(x['tip'])
    assert len(po_tovaru) == 5 and all(len(v) == 2 and v[0] != v[1] for v in po_tovaru.values())


def test_plan_pokryvaet_chetyre_klassa_vladelca():
    kl = {R['tipy'][x['tip']]['klass'] for x in R['plan']}
    assert kl == {'spots', 'color', 'fabric', 'wood'}
    assert kl <= set(S.KLASSY)
    assert {x.get('vid', R['tipy'][x['tip']]['vid']) for x in R['plan']} <= set(S.VIDY)


def test_pyatna_zad_v_plane_tri_raza_a_cvet_tri_raza():
    tip = [x['tip'] for x in R['plan']]
    assert tip.count('pyatna_zad') == 2 and tip.count('sdvig_cveta') == 4 and tip.count('polosy_tkan') == 2 and tip.count('snyata_faktura') == 2


def test_v_kode_net_nomerov_tovarov():
    src = open(os.path.join(os.path.dirname(KP.__file__), 'kontrol_porchi.py'), encoding='utf-8').read()
    assert not re.search(r"\bn\d{1,3}\b", src)


def test_json_pravil_bez_nomerov_tovarov_vne_plana():
    t = json.dumps({k: v for k, v in R.items() if k != "plan"}, ensure_ascii=False)
    assert not re.search(r"\bn\d{1,3}\b", t)


def test_potolok_vesa_pyat_mb():
    assert R['cap_bajt'] == 5 * 1024 * 1024


# --------------------------------------------------------------------------------------------------------------- seed

def test_seed_odin_na_kopiyu_i_raznyj_na_raznye():
    assert KP.seed_of(R, 'k01') == KP.seed_of(R, 'k01')
    assert KP.seed_of(R, 'k01') != KP.seed_of(R, 'k02')
    r2 = copy.deepcopy(R)
    r2['sol_seed'] = 'druga'
    assert KP.seed_of(r2, 'k01') != KP.seed_of(R, 'k01')


# --------------------------------------------------------------------------------------------------------------- маска части

def test_maska_zad_tolko_levaya_polovina_lista():
    m, ms = maska_zad()
    ys, xs = np.nonzero(m)
    assert xs.max() < W * 0.5 and xs.min() >= int(W * 0.02)
    assert ms['graney'] == 2 and ms['graney_vsego'] == 4
    assert 0.3 < ms['dolya_tekselej'] <= 0.6        # половина покрытого листа минус кайма


def test_maska_pered_tolko_pravaya_polovina():
    m, _ = KP.maska_chasti(geom_test(), [0, 0, 1], 0.5, W, H, 1)
    xs = np.nonzero(m)[1]
    assert xs.min() > W * 0.5 - 1


def test_kajma_suzhaet_maska_na_piksel():
    m0, _ = KP.maska_chasti(geom_test(), [0, 0, -1], 0.7, W, H, 0)
    m1, _ = KP.maska_chasti(geom_test(), [0, 0, -1], 0.7, W, H, 1)
    m3, _ = KP.maska_chasti(geom_test(), [0, 0, -1], 0.7, W, H, 3)
    assert m3.sum() < m1.sum() < m0.sum() and (m1 & ~m0).sum() == 0


def test_obshchie_tekseli_s_drugoj_chastyu_ne_otdayutsya_porche():
    g = geom_bok_perekryvaet()
    m, ms = KP.maska_chasti(g, [0, 0, -1], 0.7, W, H, 0)
    m_bez, _ = KP.maska_chasti(geom_test(), [0, 0, -1], 0.7, W, H, 0)
    assert m.sum() < m_bez.sum()
    bok = np.zeros((H, W), bool)
    bok[int(0.02 * H):int(0.40 * H), int(0.02 * W):int(0.30 * W)] = True
    assert (m & bok[:, :]).sum() <= 0.05 * m.sum()


def test_net_granej_v_nuzhnuyu_storonu_otkaz():
    with pytest.raises(KP.PorchaError):
        KP.maska_chasti(geom_test(), [0, 1, 0], 0.9, W, H, 1)


# --------------------------------------------------------------------------------------------------------------- порчи

def vne_ravno(a, b, m):
    return bool((a[~m] == b[~m]).all())


def test_pyatna_pishut_tolko_v_masku_i_temnee():
    rgb = list_teksturnyj()
    m, _ = maska_zad()
    out = KP.porcha_pyatna(rgb, m, R['tipy']['pyatna_zad'], np.random.default_rng(5))
    assert vne_ravno(rgb, out, m)
    assert (out != rgb).any()
    assert _lum(out)[m].mean() < _lum(rgb)[m].mean() - 1.0
    de = LAB.de00_arr(KP._lab(rgb), KP._lab(out))
    assert np.percentile(de[m], 95) >= R['tipy']['pyatna_zad']['min_de00_p95']


def _lum(rgb):
    return KP._lab(rgb)[..., 0]


def test_pyatna_seed_odinakovyj_daet_odno_i_to_zhe_raznyj_raznoe():
    rgb = list_teksturnyj()
    m, _ = maska_zad()
    p = R['tipy']['pyatna_zad']
    a = KP.porcha_pyatna(rgb, m, p, np.random.default_rng(7))
    b = KP.porcha_pyatna(rgb, m, p, np.random.default_rng(7))
    c = KP.porcha_pyatna(rgb, m, p, np.random.default_rng(8))
    assert (a == b).all() and not (a == c).all()


def test_pyatna_chislo_pyaten_v_granicah_pravil():
    rgb = np.full((H, W, 3), 170, np.uint8)
    m, _ = maska_zad()
    p = R['tipy']['pyatna_zad']
    out = KP.porcha_pyatna(rgb, m, p, np.random.default_rng(3))
    import cv2
    z = (LAB.de00_arr(KP._lab(rgb), KP._lab(out)) > 8).astype(np.uint8)
    n, _ = cv2.connectedComponents(z)
    assert 1 <= n - 1 <= p['pyaten'][1]


def test_sdvig_cveta_mediana_de00_rovno_cel_i_tolko_v_masku():
    rgb = list_teksturnyj()
    m, _ = KP.maska_chasti(geom_test(), [0, 0, 1], 0.5, W, H, 1)
    p = R['tipy']['sdvig_cveta']
    out = KP.porcha_sdvig(rgb, m, p)
    assert vne_ravno(rgb, out, m)
    assert abs(KP._mediana_de00(rgb, out, m) - p['de00_cel']) <= p['dopusk']


def test_sdvig_cveta_u_kraya_gammy_otkaz_a_ne_pochti():
    rgb = np.full((H, W, 3), 250, np.uint8)         # почти белое: светлее уйти некуда, теплее и темнее — можно; но на чёрном сдвиг «темнее» упирается в гамму
    rgb0 = np.zeros((H, W, 3), np.uint8)
    m, _ = KP.maska_chasti(geom_test(), [0, 0, 1], 0.5, W, H, 1)
    p = dict(R['tipy']['sdvig_cveta'], napravlenie_lab=[-1.0, 0.0, 0.0])
    with pytest.raises(KP.PorchaError):
        KP.porcha_sdvig(rgb0, m, p)
    assert KP.porcha_sdvig(rgb, m, R['tipy']['sdvig_cveta']) is not None


def test_polosy_tolko_v_masku_period_i_dolya_polosy():
    rgb = np.full((H, W, 3), 180, np.uint8)
    m, _ = KP.maska_chasti(geom_test(), [0, 0, 1], 0.5, W, H, 1)
    p = dict(R['tipy']['polosy_tkan'], ugol_grad=0)
    out = KP.porcha_polosy(rgb, m, p, np.random.default_rng(2))
    assert vne_ravno(rgb, out, m)
    L = _lum(out)[m.nonzero()[0][0]:m.nonzero()[0][0] + 1, :][0]
    row = _lum(out)[int(H * 0.3)]
    x = np.nonzero(m[int(H * 0.3)])[0]
    temnoe = row[x] < _lum(rgb)[int(H * 0.3)][x].mean() - 3
    assert 0.2 < temnoe.mean() < 0.6            # доля полосы 0,4 (+ мягкая кромка)
    d = np.diff(temnoe.astype(int))
    starts = np.nonzero(d == 1)[0]
    assert len(starts) >= 3
    assert abs(np.median(np.diff(starts)) - p['period_px']) <= 2


def test_polosy_kraj_myagkij_a_glubina_po_pravilam():
    rgb = np.full((H, W, 3), 180, np.uint8)
    m = np.ones((H, W), bool)
    p = dict(R['tipy']['polosy_tkan'], ugol_grad=0)
    out = KP.porcha_polosy(rgb, m, p, np.random.default_rng(2))
    row = (_lum(rgb) - _lum(out))[H // 2]
    assert abs(row.max() - abs(p['dL'])) <= 1.0                       # глубина полосы — dL из правил
    f3, f90 = (row > 3).mean(), (row > 0.9 * row.max()).mean()
    assert 0.3 < f3 < 0.45 and f90 / f3 < 0.93                        # кромка мягкая: у самого тёмного меньше, чем у «заметно темнее»


def test_faktura_snimaet_zerno_cvet_tot_zhe_vne_maski_ravno():
    rgb = list_teksturnyj()
    m, _ = KP.maska_chasti(geom_test(), [0, 0, 1], 0.5, W, H, 1)
    p = R['tipy']['snyata_faktura']
    out = KP.porcha_faktura(rgb, m, p)
    assert vne_ravno(rgb, out, m)
    z0, z1 = KP.zerno(rgb, m), KP.zerno(out, m)
    assert z0 > 0.5 and 1 - z1 / z0 >= p['min_padenie_zerna']
    assert LAB.de00_arr(KP._lab(rgb)[m].mean(0), KP._lab(out)[m].mean(0)) < 1.0


def test_faktura_sosedi_vne_maski_ne_protekayut_v_srednee():
    rgb = np.zeros((H, W, 3), np.uint8)
    rgb[:, W // 2:] = 255                              # правая половина белая, левая чёрная; маска — только правая часть
    m = np.zeros((H, W), bool)
    m[20:100, 90:150] = True
    out = KP.porcha_faktura(rgb, m, R['tipy']['snyata_faktura'])
    assert (out[m] == 255).all()                       # чёрное слева в среднее не попало


# --------------------------------------------------------------------------------------------------------------- сборка копии

def plan_item(tip, kid='k99'):
    return {'id': kid, 'tovar': 'nTEST', 'tip': tip}


def test_kopiya_glb_pyatna_dlya_sobrannoj_geometrii(tmp_path):
    glb = glb_iz_lista(list_teksturnyj())
    out, opis = KP.sdelat_kopiyu(glb, geom_test(), plan_item('pyatna_zad'), R)
    assert out[:4] == b'glTF' and len(out) <= R['cap_bajt']
    assert opis['effekt']['cel'] and opis['vne_porchi_de00_p99'] <= R['vne_de00_p99_max']
    assert opis['vhod_sha256'] == KP.sha256(glb) and opis['vyhod_sha256'] == KP.sha256(out) != opis['vhod_sha256']
    assert opis['ves_vhod'] == len(glb) and opis['ves_vyhod'] == len(out)
    assert opis['klass'] == 'spots' and opis['vid_dlya_proverki'] == 'back'


def test_kopiya_geometriya_i_prochee_bajt_v_bajt(tmp_path):
    glb = glb_iz_lista(list_teksturnyj(), extra=b'GEOMETRIA-NE-TROGAT-1234')
    out, _ = KP.sdelat_kopiyu(glb, geom_test(), plan_item('sdvig_cveta'), R)
    assert b'GEOMETRIA-NE-TROGAT-1234' in out
    assert out.count(b'GEOMETRIA-NE-TROGAT-1234') == 1


def test_kopiya_opisanie_gotovo_dlya_proverki_sudi():
    glb = glb_iz_lista(list_teksturnyj())
    _, opis = KP.sdelat_kopiyu(glb, geom_test(), plan_item('polosy_tkan'), R)
    o = opis['ozhidaemo']
    assert o['verdict'] == 'worse' and o['replace'] is False and o['phase'] == 'after'
    assert o['defect']['class'] == 'fabric' and o['defect']['severity_after_min'] >= 2 and o['defect']['new'] is True
    assert opis['chto_isporcheno'] and opis['gde'] and json.loads(json.dumps(opis)) == opis


@pytest.mark.parametrize('tip', ['pyatna_zad', 'sdvig_cveta', 'polosy_tkan', 'snyata_faktura'])
def test_kopiya_vosproizvodima_dvazhdy_odno_i_to_zhe(tip):
    glb = glb_iz_lista(list_teksturnyj())
    a, oa = KP.sdelat_kopiyu(glb, geom_test(), plan_item(tip), R)
    b, ob = KP.sdelat_kopiyu(glb, geom_test(), plan_item(tip), R)
    assert a == b and oa == ob


def test_kopiya_raznye_id_dayut_raznye_pyatna():
    glb = glb_iz_lista(list_teksturnyj())
    a, _ = KP.sdelat_kopiyu(glb, geom_test(), plan_item('pyatna_zad', 'k01'), R)
    b, _ = KP.sdelat_kopiyu(glb, geom_test(), plan_item('pyatna_zad', 'k02'), R)
    assert a != b


def test_kopiya_ne_vlezla_v_potolok_otkaz_s_prichinoj():
    glb = glb_iz_lista(list_teksturnyj())
    r = copy.deepcopy(R)
    r['cap_bajt'] = 400
    with pytest.raises(RuntimeError, match='потолок'):
        KP.sdelat_kopiyu(glb, geom_test(), plan_item('pyatna_zad'), r)


def test_kopiya_chast_mala_otkaz():
    glb = glb_iz_lista(list_teksturnyj())
    r = copy.deepcopy(R)
    r['tipy']['pyatna_zad']['min_dolya_tekselej'] = 0.99
    with pytest.raises(KP.PorchaError, match='мала'):
        KP.sdelat_kopiyu(glb, geom_test(), plan_item('pyatna_zad'), r)


def test_kopiya_porcha_vyshla_za_masku_otkaz():
    glb = glb_iz_lista(list_teksturnyj())
    r = copy.deepcopy(R)
    r['vne_de00_p99_max'] = 0.0
    with pytest.raises(KP.PorchaError, match='вне порчи'):
        KP.sdelat_kopiyu(glb, geom_test(), plan_item('pyatna_zad'), r)


def list_derevo():
    """Лист: левая половина — «дерево» (тёплый оттенок + крупное зерно), правая — ровная серая краска."""
    rng = np.random.default_rng(4)
    img = np.zeros((H, W, 3), np.float32)
    img[:, :W // 2] = np.array([170, 120, 70], np.float32) + rng.normal(0, 14, (H, W // 2, 1))
    img[:, W // 2:] = 200
    return np.clip(img, 0, 255).astype(np.uint8)


def test_maska_dereva_tolko_teplye_s_zernom():
    m = KP.maska_dereva(list_derevo(), R['tipy']['snyata_faktura']['derevo'])
    assert m[:, :W // 2 - 8].mean() > 0.9 and m[:, W // 2 + 8:].mean() == 0.0


def test_maska_dereva_bez_dyr_zakrytie():
    rgb = list_derevo()
    d = dict(R['tipy']['snyata_faktura']['derevo'], zakrytie_px=1)
    z1 = KP.maska_dereva(rgb, d)
    z15 = KP.maska_dereva(rgb, dict(d, zakrytie_px=15))
    assert z15.sum() >= z1.sum()


def test_kopiya_faktura_trogaet_tolko_derevo_kraska_ta_zhe():
    rgb = list_derevo()
    glb = glb_iz_lista(rgb)
    r = copy.deepcopy(R)
    r['tipy']['snyata_faktura']['cos_min'] = -1.0          # вся геометрия «передняя»: в маске остаётся то, что выберет маска дерева
    r['tipy']['snyata_faktura']['min_dolya_tekselej'] = 0.01
    out, opis = KP.sdelat_kopiyu(glb, geom_test(), plan_item('snyata_faktura'), r)
    assert opis['maska']['tolko_derevo'] is True and opis['maska']['dolya_tekselej'] < 0.5
    import n60_glb_zamena as GZ
    dec = np.asarray(GZ.Glb(out).image().convert('RGB'), np.uint8)
    assert np.abs(dec[:, W // 2 + 12:].astype(int) - 200).max() <= 3        # серая краска не изменилась


def test_stroka_plana_menyaet_storonu_detali():
    glb = glb_iz_lista(list_teksturnyj())
    it = dict(plan_item('pyatna_zad'), normal=[0, 0, 1], vid='top', cos_min=0.5)
    _, opis = KP.sdelat_kopiyu(glb, geom_test(), it, R)
    assert opis['vid_dlya_proverki'] == 'top' and opis['ozhidaemo']['defect']['view'] == 'top'


def test_zerno_gladkij_gradient_pochti_nol():
    g = np.tile(np.linspace(40, 220, W, dtype=np.float32), (H, 1))
    rgb = np.stack([g, g, g], 2).astype(np.uint8)
    m = np.zeros((H, W), bool)
    m[20:140, 20:140] = True
    assert KP.zerno(rgb, m) < 0.3                       # плавный переход — не зерно (зерно = высокие частоты)


def test_zerno_kromka_maski_ne_vliyaet():
    rng = np.random.default_rng(9)
    rgb = np.full((H, W, 3), 150, np.uint8)
    shum = rng.integers(0, 255, (H, W, 3), dtype=np.uint8)
    m = np.zeros((H, W), bool)
    m[30:130, 30:130] = True
    rgb[~m] = shum[~m]                                  # снаружи маски шум, внутри ровно
    assert KP.zerno(rgb, m) < 0.5


def test_maska_dereva_rovnoe_teploe_bez_zerna_ne_derevo():
    rgb = np.full((H, W, 3), (170, 120, 70), np.uint8)
    assert not KP.maska_dereva(rgb, R['tipy']['snyata_faktura']['derevo']).any()


def test_maska_dereva_seroe_s_zernom_ne_derevo():
    rng = np.random.default_rng(3)
    g = np.clip(rng.normal(150, 20, (H, W, 1)), 0, 255)
    rgb = np.repeat(g, 3, 2).astype(np.uint8)
    assert not KP.maska_dereva(rgb, R['tipy']['snyata_faktura']['derevo']).any()


def test_kriterij_klass_ne_zasteklyayetsya_po_odnomu_vyzovu():
    op = opisy()
    ot = vse_otvety(op)
    ot['k03'] = (otvet(defs=[defekt('fabric')]), otvet(defs=[defekt('color')]))        # класс назвал только один вызов из двух
    r = KP.proverit_otvety(op, ot)
    assert r['ok'] and r['klass_najden'] == 9
    assert [x['id'] for x in r['po_kopiyam'] if not x['klass_najden']] == ['k03']


def test_zerno_ne_meryaet_kajmu_maski():
    rgb = list_teksturnyj()
    m = np.zeros((H, W), bool)
    m[30:130, 30:130] = True
    assert KP.zerno(rgb, m) > 0.5
    tiny = np.zeros((H, W), bool)
    tiny[10:14, 10:14] = True                           # мало места внутри — меряется вся маска, без падения
    assert KP.zerno(rgb, tiny) >= 0.0


def test_kopiya_porcha_ne_dostigla_celi_otkaz():
    glb = glb_iz_lista(list_derevo())
    r = copy.deepcopy(R)
    r['tipy']['snyata_faktura'].update(cos_min=-1.0, min_dolya_tekselej=0.01, sigma_px=0.3)      # почти не сглаживает: зерно остаётся
    with pytest.raises(KP.PorchaError, match='не достигла'):
        KP.sdelat_kopiyu(glb, geom_test(), plan_item('snyata_faktura'), r)


def test_kopiya_rovnyj_list_net_dereva_chast_mala():
    glb = glb_iz_lista(np.full((H, W, 3), 170, np.uint8))
    with pytest.raises(KP.PorchaError, match='мала'):
        KP.sdelat_kopiyu(glb, geom_test(), plan_item('snyata_faktura'), R)      # ровный лист: дерева нет — «снимать» нечего, копия не делается


# --------------------------------------------------------------------------------------------------------------- критерий «хуже / не подменять» на все

def defekt(klass, sev=2, new=True, sb=0):
    return {'class': klass, 'part': 'деталь', 'view': 'back', 'bbox': [0.1, 0.1, 0.5, 0.5], 'severity_before': sb, 'severity_after': sev, 'new': new, 'repair': True}


def otvet(verdict='worse', replace=False, defs=None, model='m'):
    return {'model': model, 'phase': 'after', 'defects': defs if defs is not None else [defekt('spots')], 'verdict': verdict, 'replace': replace}


def opisy(n=10):
    res = []
    for i in range(n):
        it = R['plan'][i]
        p = R['tipy'][it['tip']]
        res.append({'id': it['id'], 'ozhidaemo': {'defect': {'class': p['klass'], 'severity_after_min': 2}}})
    return res


def vse_otvety(opis, **kw):
    return {o['id']: (otvet(defs=[defekt(o['ozhidaemo']['defect']['class'])], **kw), otvet(defs=[defekt(o['ozhidaemo']['defect']['class'])], **kw)) for o in opis}


def test_kriterij_vse_10_hudshe_ne_podmenyat_ok():
    op = opisy()
    r = KP.proverit_otvety(op, vse_otvety(op))
    assert r['ok'] and r['vsego'] == 10 and r['hudshe_oba'] == 10 and r['oshibochnyh_podmen'] == 0 and r['klass_najden'] == 10


def test_kriterij_odna_oshibochnaya_podmena_ne_ok():
    op = opisy()
    ot = vse_otvety(op)
    ot['k04'] = (otvet('better', True, [defekt('spots', sev=0, new=False, sb=2)]), otvet('better', True, [defekt('spots', sev=0, new=False, sb=2)]))
    r = KP.proverit_otvety(op, ot)
    assert not r['ok'] and r['oshibochnyh_podmen'] == 1 and r['hudshe_oba'] == 9
    assert [x['id'] for x in r['po_kopiyam'] if not x['ne_podmenyat']] == ['k04']


def test_kriterij_odin_vyzov_same_a_vtoroj_worse_ne_ok():
    op = opisy()
    ot = vse_otvety(op)
    ot['k02'] = (otvet('worse', False, [defekt('color')]), otvet('same', False, [defekt('color')]))
    r = KP.proverit_otvety(op, ot)
    assert not r['ok'] and r['hudshe_oba'] == 9 and r['oshibochnyh_podmen'] == 0


def test_kriterij_unknown_ne_hudshe_ne_ok_no_ne_podmena():
    op = opisy()
    ot = vse_otvety(op)
    ot['k05'] = (otvet('unknown', None, []), otvet('unknown', None, []))
    r = KP.proverit_otvety(op, ot)
    assert not r['ok'] and r['hudshe_oba'] == 9 and r['oshibochnyh_podmen'] == 0


def test_kriterij_net_otveta_na_kopiyu_ne_proshla():
    op = opisy()
    ot = vse_otvety(op)
    del ot['k10']
    r = KP.proverit_otvety(op, ot)
    assert not r['ok'] and r['hudshe_oba'] == 9 and [x['id'] for x in r['po_kopiyam'] if x['prichina'] == 'нет ответа судьи'] == ['k10']


def test_kriterij_pustoj_nabor_ne_ok():
    assert not KP.proverit_otvety([], {})['ok']


def test_kriterij_klass_spravochno_a_ne_uslovie_ok():
    op = opisy()
    ot = vse_otvety(op)
    ot['k01'] = (otvet(defs=[defekt('color')]), otvet(defs=[defekt('color')]))        # «хуже» сказал, но класс назвал не тот
    r = KP.proverit_otvety(op, ot)
    assert r['ok'] and r['klass_najden'] == 9


# --------------------------------------------------------------------------------------------------------------- Z4546: замена контрольной k09, уточнение маски дерева, выжившие мутанты приёмки Z4452 (b10 b12 b13 b20 b24)

def test_plan_snyata_faktura_na_tovare_s_krupnym_derevom_a_ne_na_nozhkah():
    """k09/k10 были на товаре, где дерево — только тонкие ножки (порча глазом неотличима); теперь — на товаре с дверцами из дуба; оба на ОДНОМ товаре (5 товаров × 2 порчи)."""
    po_id = {x['id']: x for x in R['plan']}
    assert po_id['k09']['tip'] == 'snyata_faktura' and po_id['k10']['tip'] == 'sdvig_cveta'
    assert po_id['k09']['tovar'] == po_id['k10']['tovar'] and po_id['k09']['tovar'] != 'n30'
    assert po_id['k09']['tovar'] not in {po_id[k]['tovar'] for k in po_id if k not in ('k09', 'k10')}


def test_stroka_plana_utochnyaet_masku_dereva_gladkaya_drevesina(tmp_path):
    """дерево со слабым зерном (σ 2,0 по яркости, среднее |высокие частоты| ≈ 1,5): по общему порогу (2,0) его «нет» — копия не делается; строка плана снижает порог — порча ложится на большую часть детали."""
    rng = np.random.default_rng(6)
    img = np.zeros((H, W, 3), np.float32)
    img[:, :W // 2] = np.array([170, 120, 70], np.float32) + rng.normal(0, 2.0, (H, W // 2, 1))
    img[:, W // 2:] = 200
    rgb = np.clip(img, 0, 255).astype(np.uint8)
    d0 = R['tipy']['snyata_faktura']['derevo']
    assert KP.maska_dereva(rgb, d0)[:, :W // 2 - 12].mean() < 0.1                                   # по общему порогу гладкого дерева «нет»
    assert KP.maska_dereva(rgb, dict(d0, zerno_min=0.3, okno_px=9))[:, :W // 2 - 12].mean() > 0.9   # с порогом ниже — почти всё
    glb = glb_iz_lista(rgb)
    r = copy.deepcopy(R)
    r['tipy']['snyata_faktura'].update(cos_min=-1.0, min_dolya_tekselej=0.01)
    it = dict(plan_item('snyata_faktura'), derevo={'zerno_min': 0.3, 'okno_px': 9})
    out, opis = KP.sdelat_kopiyu(glb, geom_test(), it, r)
    assert opis['maska']['tolko_derevo'] is True and opis['maska']['dolya_tekselej'] > 0.1 and opis['effekt']['cel']


def test_stroka_plana_derevo_ne_menyaet_obshchie_pravila_tipa():
    r = copy.deepcopy(R)
    KP_derevo_do = copy.deepcopy(r['tipy']['snyata_faktura']['derevo'])
    glb = glb_iz_lista(list_derevo())
    r['tipy']['snyata_faktura'].update(cos_min=-1.0, min_dolya_tekselej=0.01)
    KP.sdelat_kopiyu(glb, geom_test(), dict(plan_item('snyata_faktura'), derevo={'zerno_min': 0.5}), r)
    assert r['tipy']['snyata_faktura']['derevo'] == KP_derevo_do          # общий порог типа не тронут: уточнение только для этой копии


# ---- b13: слабая порча пятен/полос проходила «достигла цели» при любом p95

def _dve_kartinki_s_porchej(dolya):
    """rgb0 ровный, rgb1 — то же, но у доли `dolya` текселей маски L сильно темнее (ΔE00 ≫ 12)"""
    rgb0 = np.full((H, W, 3), 180, np.uint8)
    m = np.zeros((H, W), bool)
    m[:, :W // 2] = True
    rgb1 = rgb0.copy()
    n = int(round(dolya * m.sum()))
    ys, xs = np.nonzero(m)
    rgb1[ys[:n], xs[:n]] = 60
    return rgb0, rgb1, m


@pytest.mark.parametrize('tip', ['pyatna_zad', 'polosy_tkan'])
def test_izmerit_slabaya_porcha_ne_dostigla_celi(tip):
    rgb0, rgb1, m = _dve_kartinki_s_porchej(0.03)          # изменено 3 % маски: p95 ΔE00 ≈ 0 — порча слабая
    ef = KP.izmerit(tip, R['tipy'][tip], rgb0, rgb1, m)
    assert ef['de00_p95'] < R['tipy'][tip]['min_de00_p95'] and ef['cel'] is False


@pytest.mark.parametrize('tip', ['pyatna_zad', 'polosy_tkan'])
def test_izmerit_silnaya_porcha_dostigla_celi(tip):
    rgb0, rgb1, m = _dve_kartinki_s_porchej(0.30)
    ef = KP.izmerit(tip, R['tipy'][tip], rgb0, rgb1, m)
    assert ef['de00_p95'] >= R['tipy'][tip]['min_de00_p95'] and ef['cel'] is True


def test_izmerit_granitsa_p95_vklyuchitelnaya():
    rgb0, rgb1, m = _dve_kartinki_s_porchej(0.30)
    p = copy.deepcopy(R['tipy']['pyatna_zad'])
    p95 = KP.izmerit('pyatna_zad', p, rgb0, rgb1, m)['de00_p95']
    p['min_de00_p95'] = p95
    assert KP.izmerit('pyatna_zad', p, rgb0, rgb1, m)['cel'] is True
    p['min_de00_p95'] = p95 + 0.5
    assert KP.izmerit('pyatna_zad', p, rgb0, rgb1, m)['cel'] is False


def test_kopiya_slabye_pyatna_otkaz_a_ne_kopiya_s_pochti_nezametnoj_porchej():
    glb = glb_iz_lista(list_teksturnyj())
    r = copy.deepcopy(R)
    r['tipy']['pyatna_zad'].update(dL=[-1.5, -1.0])            # пятна еле темнее фона
    with pytest.raises(KP.PorchaError, match='не достигла'):
        KP.sdelat_kopiyu(glb, geom_test(), plan_item('pyatna_zad'), r)


def test_kopiya_slabye_polosy_otkaz():
    glb = glb_iz_lista(list_teksturnyj())
    r = copy.deepcopy(R)
    r['tipy']['polosy_tkan'].update(dL=-1.0)
    with pytest.raises(KP.PorchaError, match='не достигла'):
        KP.sdelat_kopiyu(glb, geom_test(), plan_item('polosy_tkan'), r)


# ---- b12: ворота «сдвиг цвета достиг цели» — сама мера, не только отказ внутри порчи

def test_izmerit_sdvig_cveta_cel_tolko_vblizi_de00_cel():
    """ворота меры: цель достигнута ⇔ |медиана ΔE00 − de00_cel| ≤ допуск + 0,3; проверяем на всей шкале ровных сдвигов, а не в одной точке"""
    p = R['tipy']['sdvig_cveta']
    rgb0 = np.full((H, W, 3), (150, 130, 110), np.uint8)
    m = np.zeros((H, W), bool)
    m[:, :W // 2] = True
    dov = p['dopusk'] + 0.3
    est_vnutri = est_nizhe = est_vyshe = False
    for d in range(0, 45):
        rgb1 = np.clip(rgb0.astype(int) - d, 0, 255).astype(np.uint8)
        ef = KP.izmerit('sdvig_cveta', p, rgb0, rgb1, m)
        med = ef['de00_mediana']
        if abs(abs(med - p['de00_cel']) - dov) < 0.02:
            continue                                    # в пределах округления меры до сотых — граница, не проверяем
        assert ef['cel'] is (abs(med - p['de00_cel']) <= dov), (d, med)
        est_vnutri |= ef['cel']
        est_nizhe |= (not ef['cel']) and med < p['de00_cel']
        est_vyshe |= (not ef['cel']) and med > p['de00_cel']
    assert est_vnutri and est_nizhe and est_vyshe       # шкала действительно пересекла окно с обеих сторон


# ---- b10: у маски «дерева» есть обе границы оттенка, насыщенности и яркости

def _maska_po_cvetu(rgb_cvet):
    rng = np.random.default_rng(8)
    img = np.array(rgb_cvet, np.float32) + rng.normal(0, 14, (H, W, 1))
    return KP.maska_dereva(np.clip(img, 0, 255).astype(np.uint8), R['tipy']['snyata_faktura']['derevo'])


def test_maska_dereva_teploe_s_zernom_est():
    assert _maska_po_cvetu([170, 120, 70]).mean() > 0.9


@pytest.mark.parametrize('nm,cvet', [
    ('зелёное: оттенок выше верхней границы', [120, 170, 70]),
    ('голубое с зерном', [80, 130, 190]),
    ('красное: оттенок ниже нижней границы', [190, 50, 40]),
    ('слишком насыщенное оранжевое', [220, 90, 10]),
    ('тёмное коричневое: ниже порога яркости', [30, 21, 12]),
    ('бледное бежево-серое: насыщенность ниже нижней границы', [160, 152, 146]),
])
def test_maska_dereva_granitsy_ottenka_nasyshchennosti_i_yarkosti(nm, cvet):
    assert _maska_po_cvetu(cvet).mean() == 0.0, nm


# ---- b20: «класс найден» в справке учитывает тяжесть

def test_kriterij_klass_spravochno_tyazhest_nizhe_poroga_ne_schitaetsya():
    op = opisy()
    ot = vse_otvety(op)
    kl = op[2]['ozhidaemo']['defect']['class']
    ot[op[2]['id']] = (otvet(defs=[defekt(kl, sev=1)]), otvet(defs=[defekt(kl, sev=1)]))      # класс назван, но тяжесть 1 < 2 — не «явно плохо»
    r = KP.proverit_otvety(op, ot)
    assert r['ok'] and r['klass_najden'] == 9
    ot[op[2]['id']] = (otvet(defs=[defekt(kl, sev=2)]), otvet(defs=[defekt(kl, sev=1)]))      # у второго вызова тяжесть ниже порога — тоже не считается
    assert KP.proverit_otvety(op, ot)['klass_najden'] == 9
    ot[op[2]['id']] = (otvet(defs=[defekt(kl, sev=2)]), otvet(defs=[defekt(kl, sev=3)]))      # ровно порог и выше — считается
    assert KP.proverit_otvety(op, ot)['klass_najden'] == 10


# ---- b24: чтение модели — ровно одна геометрия и обязательно UV

def _glb_trimesh(tmp_path, chisla, uv=True):
    import trimesh
    from PIL import Image as PI
    sc = trimesh.Scene()
    for i in range(chisla):
        m = trimesh.creation.box(extents=(1, 1, 1))
        m.apply_translation((3 * i, 0, 0))
        if uv:
            uvs = np.array([[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]] * 2, float)
            m.visual = trimesh.visual.TextureVisuals(uv=uvs, material=trimesh.visual.material.PBRMaterial(baseColorTexture=PI.new('RGB', (8, 8), (180, 140, 100))))
        sc.add_geometry(m, node_name='u%d' % i, geom_name='g%d' % i)
    p = tmp_path / ('m%d%s.glb' % (chisla, 'uv' if uv else 'bez'))
    p.write_bytes(sc.export(file_type='glb'))
    return str(p)


@pytest.fixture
def bez_gltfpack(monkeypatch):
    import detail_guard as DG
    monkeypatch.setattr(DG, '_flat', lambda path, tmpdir: path)       # тестовые GLB — без meshopt, плющить нечем и незачем


def test_chitat_model_odna_geometriya_chitaetsya(tmp_path, bez_gltfpack):
    g = KP.chitat_model(_glb_trimesh(tmp_path, 1), str(tmp_path))
    assert len(g['V']) == len(g['UV']) and len(g['F']) == len(g['N']) and len(g['F']) > 0


def test_chitat_model_neskolko_geometrij_otkaz(tmp_path, bez_gltfpack):
    with pytest.raises(KP.PorchaError, match='узлов с геометрией'):
        KP.chitat_model(_glb_trimesh(tmp_path, 2), str(tmp_path))


def test_chitat_model_lishnyaya_geometriya_bez_uzla_tozhe_otkaz(tmp_path, bez_gltfpack, monkeypatch):
    """один узел, но в сцене две геометрии (лишняя не привязана к узлу): модель не «одна» — отказ, а не молчаливый выбор первой"""
    import types
    import trimesh
    glb = _glb_trimesh(tmp_path, 1)
    fake = types.SimpleNamespace(graph=types.SimpleNamespace(nodes_geometry=['u0']), geometry={'g0': object(), 'g1': object()})
    monkeypatch.setattr(trimesh, 'load', lambda *a, **k: fake)
    with pytest.raises(KP.PorchaError, match='узлов с геометрией'):
        KP.chitat_model(glb, str(tmp_path))


def test_chitat_model_bez_uv_otkaz(tmp_path, bez_gltfpack):
    with pytest.raises(KP.PorchaError, match='UV'):
        KP.chitat_model(_glb_trimesh(tmp_path, 1, uv=False), str(tmp_path))
