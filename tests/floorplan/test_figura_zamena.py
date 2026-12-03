"""Сверка не заменяет имеющуюся привязку тем же местом и без заметного выигрыша (T-20261203-14h; tools/floorplan/etazhi/figura_chamfer.py sravnit_s_privyazkoj и po_mestam, rules/figura_graf.json ch_zamena_*).

Синтетика (листов в репозитории нет): прямоугольник 8×6 м с двумя стенами крестом из test_poisk_formy.
  • разные места → подписи решают: привязка потеряла план — положение сверки её заменяет; порядок разных кандидатов по подписям не меняется;
  • одно место → решают линии: привязка сайта остаётся, даже если положение сверки лежит на линиях лучше; между почти одинаковыми кандидатами берётся лежащий на линиях;
  • выключатель по умолчанию ВЫКЛ; без привязки — как было.
"""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
pytest.importorskip('cv2')
pytest.importorskip('scipy')
import figura_chamfer as CH  # noqa: E402

from test_poisk_formy import FIT, _plan, _sheet  # noqa: E402

PX_M = FIT['scale_px_per_unit_cm'] * 100.0          # px листа на метр


def _kand(dx=0.0, dy=0.0, masht=1.0):
    """положение сверки: верное, сдвинутое на (dx, dy) px и растянутое в masht раз."""
    return {'s': PX_M * masht, 'R': np.eye(2), 't': np.array(FIT['shift_px'], float) + [dx, dy], 'mu': 1, 'theta': 0.0}


def _poteryana():
    return dict(FIT, scale_px_per_unit_cm=FIT['scale_px_per_unit_cm'] * 1.35, shift_px=[FIT['shift_px'][0] + 60.0, FIT['shift_px'][1] - 40.0])


def test_cena_vernogo_polozheniya_menshe_sdvinutogo():
    c0, c1 = CH.cena_polozheniya(_sheet(), _plan(), [(np.eye(2) * PX_M, np.array(FIT['shift_px'])), (np.eye(2) * PX_M, np.array(FIT['shift_px']) + [7.0, 4.0])])
    assert c0 < 0.8 * c1, (c0, c1)


def test_poteryannaya_privyazka_zamenyaetsya():
    r = CH.sravnit_s_privyazkoj(_sheet(), _plan(), _kand(), _poteryana())
    assert r['zamenit'] is True and r['cena_sverki'] < r['cena_privyazki'] and r['odno_mesto'] is False, r


def test_vernaya_privyazka_ostaetsya_pri_grubom_polozhenii():
    r = CH.sravnit_s_privyazkoj(_sheet(), _plan(), _kand(7.0, 4.0, 0.99), FIT)
    assert r['zamenit'] is False, r


def _poisk(monkeypatch, kand, privyazka, **pravila):
    """poisk с подменённым перебором: итог всегда «уверенно» с данным кандидатом."""
    monkeypatch.setattr(CH, '_poisk', lambda g, plan, R, podpisi=None: {'kand': [kand], 'ext_m': 10.0, 'sek': 0.0})
    monkeypatch.setattr(CH, 'itog', lambda top, R, ext_m, soglasie=None, melkij=False: {'status': 'uverenno', 'prichina': 'подписи', 'kand': top[0]})
    R = dict(CH.load_rules(), ch_melkij_px=0, **dict({'ch_zamena_tolko_luchshe': True}, **pravila))
    return CH.poisk(_sheet(), _plan(), R, privyazka=privyazka)


def test_to_zhe_mesto_ostaetsya_privyazka_dazhe_esli_sverka_tochnee():
    """привязка в 12 px от верной, сверка предлагает верную: по линиям она лучше, но это то же место — остаётся привязка (на сайте она ещё подтянута по стенам)."""
    r = CH.sravnit_s_privyazkoj(_sheet(), _plan(), _kand(), dict(FIT, shift_px=[FIT['shift_px'][0] + 12.0, FIT['shift_px'][1]]))
    assert r['odno_mesto'] is True and r['zamenit'] is False and r['cena_sverki'] < 0.9 * r['cena_privyazki'], r


def test_poisk_ostavlyaet_privyazku(monkeypatch):
    r = _poisk(monkeypatch, _kand(7.0, 4.0), FIT)
    assert r['itog']['status'] == 'ostavit_privyazku' and r['zamena']['zamenit'] is False and r['zamena']['odno_mesto'] is True


def test_poisk_zamenyaet_poteryannuyu(monkeypatch):
    assert _poisk(monkeypatch, _kand(), _poteryana())['itog']['status'] == 'uverenno'


def test_vyklyuchen_po_umolchaniyu_i_bez_privyazki_kak_bylo(monkeypatch):
    assert CH.load_rules()['ch_zamena_tolko_luchshe'] is False
    r = _poisk(monkeypatch, _kand(7.0, 4.0), FIT, ch_zamena_tolko_luchshe=False)
    assert r['itog']['status'] == 'uverenno' and 'zamena' not in r
    assert _poisk(monkeypatch, _kand(7.0, 4.0), None)['itog']['status'] == 'uverenno'


def _mesto(dolya, status='podtverzhdeno', dx=0.0, theta=0.0, mu=1, oc=0.5):
    a = np.radians(theta)
    Rm = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    cen = np.array([4.0, 3.0])                                            # середина плана, м
    t = np.array(FIT['shift_px'], float) + [dx, 0.0] + PX_M * (cen - Rm @ cen)
    return {'s': PX_M, 'R': Rm, 't': t, 'theta': theta, 'mu': mu, 'dolya': dolya, 'ocenka_chamfer': oc, 'podpisi': {'status': status}}


def test_odno_mesto_reshayut_linii_a_ne_podpisi():
    """два почти одинаковых положения: подписи поставили первым то, что хуже лежит на линиях, — берётся лежащее лучше; отклонённое подписями не берётся, пока есть другое."""
    perv, luchshe = _mesto(0.5), _mesto(0.9, 'chastichno', dx=7.0)
    assert CH.po_mestam([perv, luchshe], _plan(), CH.load_rules()) == [luchshe]
    otkl = _mesto(0.99, 'otkloneno', dx=3.0)
    assert CH.po_mestam([perv, luchshe, otkl], _plan(), CH.load_rules()) == [luchshe]


def test_raznye_polozheniya_vybirayut_podpisi():
    """далеко стоящее, развёрнутое на 180° (силуэт прямоугольника тот же) и зеркальное — разные положения: порядок по подписям не меняется, даже если по линиям они лучше."""
    perv = _mesto(0.5)
    drugie = [_mesto(0.9, dx=300.0), _mesto(0.9, theta=180.0), _mesto(0.9, mu=-1)]
    assert CH.po_mestam([perv] + drugie, _plan(), CH.load_rules()) == [perv] + drugie
