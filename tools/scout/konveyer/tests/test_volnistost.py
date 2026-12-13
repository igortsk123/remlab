"""Волнистость плоского фасада корпусной мебели (T-20261212-08, TG 5215): мерка числом + выпрямление кодом. Синтетика: ровный фасад → ~0; фасад с косыми волнами → число > порога;
выпрямление снимает волну, но НЕ трогает щели ящиков (прорези остаются); не корпусная роль — ne_primenyaetsya.
    pytest tools/scout/konveyer/tests/test_volnistost.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_volnistost')

import numpy as np  # noqa: E402
from tools.scout.konveyer import proreza as PR  # noqa: E402
from tools.scout.konveyer import volnistost as VO  # noqa: E402


def _volna(v, amp_mm=2.5, period_m=0.22):
    """Косые волны на переднем фасаде (вершины у переднего края): сдвиг по z синусом вдоль диагонали. Фасад в `_korob` частый (сетка), иначе волне не из чего родиться."""
    v = v.copy()
    front = v[:, 2] > v[:, 2].max() - 0.01
    ph = (v[front, 0] + 0.6 * v[front, 1]) / period_m * 2 * np.pi
    v[front, 2] += amp_mm / 1000.0 * np.sin(ph)
    return v


def _plita(x0, x1, y0, y1, z, nx, ny, flip=False):
    xs, ys = np.linspace(x0, x1, nx), np.linspace(y0, y1, ny)
    gx, gy = np.meshgrid(xs, ys)
    v = np.c_[gx.ravel(), gy.ravel(), np.full(gx.size, z)]
    idx = np.arange(nx * ny).reshape(ny, nx)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel()
    f = np.r_[np.c_[a, b, c], np.c_[a, c, d]]
    return v, (f[:, ::-1] if flip else f)


def _korob(W=1.4, H=0.6, D=0.4, shag=0.004, shchely=()):
    """Короб с ЧАСТЫМ плоским фасадом (сетка `shag`) и редким остальным: плоскость на z = D, сзади z = 0; `shchely` — высоты y (м) горизонтальных щелей ящиков (ширина 6 мм, глубина 3 мм)."""
    vf, ff = _plita(0, W, 0, H, D, int(W / shag), int(H / shag))
    for y in shchely:
        vf[np.abs(vf[:, 1] - y) < 0.003, 2] -= 0.003
    vb, fb = _plita(0, W, 0, H, 0.0, 8, 4, flip=True)
    v = np.r_[vf, vb]
    f = np.r_[ff, fb + len(vf)]
    return v, f


def _komod(n=3, **kw):
    return _korob(shchely=(0.2, 0.4) if n == 3 else ())


def test_rovnyj_fasad_nol():
    v, f = _komod(1)
    r = VO.izmerit_vershiny(v, f, 'комод')
    assert r['status'] == VO.PROSHLA, r
    assert r['chisla']['vol_p95_mm'] < 0.3


def test_volna_dayot_chislo_i_brak():
    v, f = _komod(1)
    r0 = VO.izmerit_vershiny(v, f, 'комод')
    r = VO.izmerit_vershiny(_volna(v, 4.0), f, 'комод')
    assert r['chisla']['vol_p95_mm'] > 5 * max(r0['chisla']['vol_p95_mm'], 0.1)
    assert r['status'] == VO.NE_PROSHLA and 'волнистость' in r['prichina']


def test_vypryamlenie_snimaet_volnu_no_ne_shvy():
    v, f = _komod(3)
    w = _volna(v, 3.0)
    do = VO.izmerit_vershiny(w, f, 'комод')
    vn, rep = VO.vypryamit(w, f, 'комод')
    posle = VO.izmerit_vershiny(vn, f, 'комод')
    assert rep['primeneno'] and posle['chisla']['vol_p95_mm'] < 0.5 * do['chisla']['vol_p95_mm']
    s = PR.izmerit_vershiny(vn, f, 'комод')
    assert s['status'] == PR.PROSHLA and s['chisla']['gor_shvov'] == 2           # 3 ящика — 2 шва остались
    assert len(vn) == len(w)                                                       # топология не тронута


def test_ne_korpusnaya_rol():
    v, f = _komod(1)
    assert VO.izmerit_vershiny(_volna(v), f, 'диван')['status'] == VO.NE_PRIMENYAETSYA
    vn, rep = VO.vypryamit(_volna(v), f, 'диван')
    assert not rep['primeneno']


def test_pravila_iz_rules_a_ne_kod():
    import json
    d = json.load(open(os.path.join(ROOT, 'tools', 'scout', 'rules', 'forma-check.json'), encoding='utf-8'))
    assert {k: v for k, v in d['volnistost'].items() if k != '_'} == VO.VR


def _komod_izlom_pered_volna_zad():
    """Как комод 15473120 к2: перёд (+z) со ступенями 10 и 5 мм на ширине (p95 ≈ 5,5 мм), зад (-z) ровнее — мелкая волна 2,5 мм; ровных ячеек больше у зада."""
    vp, fp = _plita(0, 1.4, 0, 0.6, 0.0, 350, 150, flip=True)
    vf, ff = _plita(0, 1.4, 0, 0.6, 0.4, 350, 150)
    vf[(vf[:, 0] > 0.3) & (vf[:, 0] < 0.7), 2] += 0.010
    vf[(vf[:, 0] >= 0.7) & (vf[:, 0] < 1.1), 2] += 0.005
    vp[:, 2] += 0.0025 * np.sin((vp[:, 0] + 0.6 * vp[:, 1]) / 0.22 * 2 * np.pi)
    return np.r_[vf, vp], np.r_[ff, fp + len(vf)]


def test_storona_fasada_iz_postanovki_a_ne_po_chislu_rovnyh_yacheek():
    """З21 13.12: без стороны мерка берёт зад (больше ровных ячеек, 2,4 мм) и не видит излом перёда (5,5 мм); с перёдом +z из постановки — видит."""
    V, F = _komod_izlom_pered_volna_zad()
    avto = VO.izmerit_vershiny(V, F, 'комод')
    assert avto['chisla']['fasad'] == '-z', avto                         # прежнее поведение: зад
    r = VO.izmerit_vershiny(V, F, 'комод', storona='+z')
    assert r['chisla']['fasad'] == '+z' and r['status'] == VO.NE_PROSHLA and r['chisla']['vol_p95_mm'] > avto['chisla']['vol_p95_mm'] + 2.0, (r['chisla'], avto['chisla'])
    from tools.scout.konveyer import postanovka as PO                    # постановка зовёт мерку с перёдом +z
    sh, txt = PO.volny_fasada(V, F, {'role': 'комод'}, PO.DEFAULTS)
    assert sh['chisla']['fasad'] == '+z' and txt and 'смотрит глаз' in txt, (sh, txt)
    sh, txt = PO.volny_fasada(V, F, {'role': 'комод'}, dict(PO.DEFAULTS, volny_storona='-z'))
    assert sh['chisla']['fasad'] == '-z'


def _kupe(volna_mm=0.0):
    """Шкаф-купе: две дверцы на передней дорожке (ровные), третья — на задней (на 40 мм глубже), на ней волна `volna_mm`."""
    va, fa = _plita(0.0, 1.2, 0, 2.0, 0.6, 300, 500)
    vb, fb = _plita(1.2, 1.8, 0, 2.0, 0.56, 150, 500)
    vz, fz = _plita(0.0, 1.8, 0, 2.0, 0.0, 8, 8, flip=True)
    vb[:, 2] += volna_mm / 1000.0 * np.sin((vb[:, 0] + 0.6 * vb[:, 1]) / 0.22 * 2 * np.pi)
    return np.r_[va, vb, vz], np.r_[fa, fb + len(va), fz + len(va) + len(vb)]


def test_volny_na_vstavke_ne_v_glavnoj_ploskosti():
    """Директор 13.12 (шкаф 93965:3620374419694125847): волна только на дверце другой дорожки — главная плоскость ровная, а пометка обязана быть."""
    v, f = _kupe(5.0)
    r = VO.izmerit_vershiny(v, f, 'шкаф', storona='+z')
    assert r['chisla']['vol_p95_mm'] < 0.3, r['chisla']                            # главная плоскость ровная — прежняя мерка пропускала
    assert r['status'] == VO.NE_PROSHLA and 'вставке' in r['prichina'] and r['chisla']['vstavki_p95_mm'] > 2.0, r


def test_rovnaya_vstavka_bez_pometki():
    v, f = _kupe(0.0)
    r = VO.izmerit_vershiny(v, f, 'шкаф', storona='+z')
    assert r['status'] == VO.PROSHLA and r['chisla']['vstavki'] and r['chisla']['vstavki_p95_mm'] < 0.3, r
