"""Тесты Z3190 (p21): zerno_ostrova.py + pyatna_detalej.py на синтетике, без сети и без реальных моделей. Запуск (cpu1): python -I -B -m pytest test_pyatna_detalej.py -q -p no:cacheprovider
test_tmp_hygiene: rc=N — файлы только в tmp_path, ничего не остаётся. Номера товаров допустимы только здесь."""
import json
import os
import re
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pyatna_detalej as P  # noqa: E402
import zerno_ostrova as Z  # noqa: E402

N = 640


def tkan(seed=1, ostrov=None, ton=None):
    """серая ткань с зерном (шум σ≈0,8 px) + плавная тень; ostrov=(y,x,s): квадрат БЕЗ зерна; ton=(y,x,s,dL): квадрат с другим тоном"""
    rng = np.random.RandomState(seed)
    zerno = cv2.GaussianBlur(rng.normal(0, 1, (N, N)).astype(np.float32), (0, 0), 0.8) * 22.0
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float32)
    fon = 150 + 10 * np.sin(xx / 200.0)
    img = fon + zerno
    if ostrov:
        y, x, s = ostrov
        img[y:y + s, x:x + s] = cv2.GaussianBlur(fon, (0, 0), 3)[y:y + s, x:x + s]
    if ton:
        y, x, s, dl = ton
        img[y:y + s, x:x + s] += dl
    rgb = np.clip(np.stack([img, img, img], -1), 0, 255).astype(np.uint8)
    return rgb


def vsya():
    return np.ones((N, N), bool)


def hf_std(rgb, m):
    return float(Z.hf_karta(rgb)[m].mean())


# ── зерно островами ──
def test_zerno_rovnoe_ok():
    r, _ = Z.ocenit_detal(tkan(), vsya())
    assert r['status'] == 'ok' and r['dolya'] < 0.05


def test_zerno_ostrov_fail_i_pravka():
    a = tkan(ostrov=(220, 220, 200))
    r, (zn, pol, keep) = Z.ocenit_detal(a, vsya())
    assert r['status'] == 'FAIL' and r['ostrovov'] >= 1
    b, px, pr = Z.vyrovnyat_detal(a, vsya(), zn, pol, keep, r['g'])
    assert px > 0
    r2, _ = Z.ocenit_detal(b, vsya())
    assert r2['status'] == 'ok'


def test_bez_zerna_ne_fail():
    a = np.full((N, N, 3), 150, np.uint8)
    r, _ = Z.ocenit_detal(a, vsya())
    assert r['status'] == 'bez_zerna'


def test_melkaya_gladkaya_tochka_ne_ostrov():
    a = tkan(ostrov=(300, 300, 16))       # 2×2 клетки < MIN_KLETOK
    r, _ = Z.ocenit_detal(a, vsya())
    assert r['status'] == 'ok'


def test_pravka_ne_vyhodit_za_masku():
    a = tkan(ostrov=(220, 220, 200))
    m = np.zeros((N, N), bool)
    m[:, :320] = True                      # правая половина (с островом) вне детали
    r, (zn, pol, keep) = Z.ocenit_detal(a, vsya())
    b, _, _ = Z.vyrovnyat_detal(a, m, zn, pol, keep, r['g'])
    assert np.array_equal(a[:, 440:], b[:, 440:])


# ── тон островами ──
def test_ton_rovnyj_ok():
    r, _ = P.ton_ostrova(tkan(), vsya())
    assert r['status'] == 'ok'


def test_ton_ostrov_fail_i_pravka_sohranyaet_zerno():
    a = tkan(ton=(240, 240, 160, -22))
    r, (pole, pol, ref, keep) = P.ton_ostrova(a, vsya())
    assert r['status'] == 'FAIL' and r['maks'] >= P.MIN_TON_KLETOK
    b, px = P.vyrovnyat_ton(a, vsya(), pole, ref, keep)
    assert px > 0
    r2, _ = P.ton_ostrova(b, vsya())
    assert r2['status'] == 'ok'
    ost = np.zeros((N, N), bool)
    ost[280:360, 280:360] = True
    assert hf_std(b, ost) > 0.7 * hf_std(a, ost)      # мелкий рисунок остался


def test_ton_plavnaya_ten_ne_ostrov():
    a = tkan()
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float32)
    a = np.clip(a.astype(np.float32) - (xx / N * 30)[..., None], 0, 255).astype(np.uint8)
    r, _ = P.ton_ostrova(a, vsya())
    assert r['status'] == 'ok'


def test_ton_odinochnoe_pyatnyshko_ne_ostrov():
    a = tkan(ton=(300, 300, 16, -40))     # 2×2 клетки
    r, _ = P.ton_ostrova(a, vsya())
    assert r['status'] == 'ok'


# ── материалы и паспорт ──
@pytest.mark.parametrize('mat,k', [('velour', 'pravit'), ('boucle', 'pravit'), ('ecoleather', 'pravit'), ('chrome', 'ne_trogat'), ('mirror', 'ne_trogat'), ('black_metal', 'ne_trogat'), ('glass', 'ne_trogat'), ('wood_oak', 'izmerit'), ('', 'izmerit'), (None, 'izmerit')])
def test_klass_materiala(mat, k):
    assert P.klass(mat) == k


def test_maska_uv_mask_i_net_maski(tmp_path):
    m = np.zeros((N, N), np.uint8)
    m[100:300, 100:300] = 255
    p = str(tmp_path / 'm.png')
    cv2.imwrite(p, m)
    r = P.maska_detali({'uv_mask': p}, None, None, (N, N))
    assert r.sum() == 200 * 200
    assert P.maska_detali({'part_id': 'x'}, None, None, (N, N)) is None
    assert P.maska_detali({'uv_mask': str(tmp_path / 'net.png')}, None, None, (N, N)) is None


def test_maska_faces():
    UV = np.array([[0.1, 0.1], [0.5, 0.1], [0.1, 0.5], [0.6, 0.6], [0.9, 0.6], [0.6, 0.9]], np.float32)
    F = np.array([[0, 1, 2], [3, 4, 5]])
    m = P.maska_detali({'faces': [1]}, (UV, F), None, (N, N))
    assert m[int(0.7 * N), int(0.7 * N)] and not m[int(0.2 * N), int(0.2 * N)]


def test_pasport_bez_parts_oshibka(tmp_path):
    p = tmp_path / 'x.parts.json'
    p.write_text(json.dumps({'product_id': 'n99'}))
    with pytest.raises(ValueError):
        P.chitat_pasport(str(p))


def test_v_kode_net_nomerov_tovarov():
    for f in ('zerno_ostrova.py', 'pyatna_detalej.py'):
        s = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), f), encoding='utf-8').read()
        assert not re.findall(r'(?<![\w/])n\d{2}(?![\w])', s), f


def tochki(dL=0.0, gladkie=False):
    """сетка квадратов 16×16 px (2×2 клетки), выровнена по клеткам 8 px; gladkie — квадраты без зерна, иначе сдвиг тона dL"""
    a = tkan().astype(np.float32)
    fon = cv2.GaussianBlur(a, (0, 0), 3)
    for y in range(64, N - 64, 48):
        for x in range(64, N - 64, 48):
            if gladkie:
                a[y:y + 16, x:x + 16] = fon[y:y + 16, x:x + 16]
            else:
                a[y:y + 16, x:x + 16] += dL
    return np.clip(a, 0, 255).astype(np.uint8)


def test_mnogo_melkih_gladkih_tochek_ne_ostrov():      # в сумме >5 %, но каждая меньше MIN_KLETOK
    r, _ = Z.ocenit_detal(tochki(gladkie=True), vsya())
    assert r["status"] == "ok"


def test_mnogo_melkih_pyaten_tona_ne_ostrov():
    r, _ = P.ton_ostrova(tochki(dL=-40.0), vsya())
    assert r["status"] == "ok"


def test_pravka_tona_ne_vyhodit_za_masku():
    a = tkan(ton=(240, 300, 160, -22))
    m = np.zeros((N, N), bool)
    m[:, :400] = True
    r, (pole, pol, ref, keep) = P.ton_ostrova(a, m)
    assert keep is not None and keep.any()
    b, px = P.vyrovnyat_ton(a, m, pole, ref, keep)
    assert px > 0 and np.array_equal(a[:, 400:], b[:, 400:])


def test_dostatochno():
    assert not P.dostatochno(None)
    assert not P.dostatochno(np.zeros((N, N), bool))
    m = np.zeros((N, N), bool)
    m[:100, :100] = True
    assert not P.dostatochno(m)         # 10000 < MIN_DETAL_PX
    m[:200, :200] = True
    assert P.dostatochno(m)


def test_maska_pravki_vne_detali_nol():
    keep = np.zeros((80, 80), bool)
    keep[20:60, 30:50] = True
    own = np.zeros((N, N), bool)
    own[:, :400] = True
    m = P.maska_pravki(keep, own)
    assert m.max() > 0.9 and m[:, 400:].max() == 0.0 and m[300, 300] > 0


def test_maska_pack_ids_i_ostatok():
    a = np.zeros((N, N), bool); a[:100, :] = True
    b = np.zeros((N, N), bool); b[100:200, :] = True
    ost = np.zeros((N, N), bool); ost[200:, :] = True
    cover = np.ones((N, N), np.uint8)
    mp = {"d1": a, "s2": b, "": ost}
    m = P.maska_detali({"part_id": "d1", "pack_ids": ["d1", "s2"]}, None, None, (N, N), mp, cover)
    assert m[:200].all() and not m[200:].any()
    o = P.maska_detali({"part_id": "ostatok", "role": "obivka_ostatok", "pack_ids": []}, None, None, (N, N), mp, cover)
    assert o[200:].all() and not o[:200].any()
    assert P.maska_detali({"part_id": "d9", "pack_ids": ["d9"]}, None, None, (N, N), mp, cover) is None


def test_materialy_pasporta_p7():
    for mat in ("velvet", "faux_fur", "fabric_unknown"):
        assert P.klass(mat) == "pravit"
    for mat in ("unknown", "wood_unknown", "panel_ldsp", "panel_unknown"):
        assert P.klass(mat) == "izmerit"
