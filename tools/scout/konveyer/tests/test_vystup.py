"""Местный нарост на боку / задней стенке корпуса — пометка «глазом» (шкаф-купе 93965:14065369684880576403: коробочка внизу бока и «ручка» сзади срослись с телом)."""
import numpy as np
import trimesh

from tools.scout.konveyer import postanovka as PO

KAR = {'role': 'шкаф-купе', 'name': 'Шкаф-купе', 'card_cm': [160.0, 220.0, 60.0]}


def _shkaf(*dobavki, klin=0.0):
    """Корпус 160 × 220 × 60 см (метры), добавки — (размеры, центр); klin — зад уже переда (бока наклонены в плане)."""
    korpus = trimesh.creation.box(extents=(1.6, 2.2, 0.6)).subdivide().subdivide().subdivide()
    V = np.array(korpus.vertices)
    V[:, 0] *= 1 - klin * (0.3 - V[:, 2]) / 0.6
    korpus = trimesh.Trimesh(V, korpus.faces, process=False)
    chasti = [korpus] + [trimesh.creation.box(extents=e, transform=trimesh.transformations.translation_matrix(c)) for e, c in dobavki]
    m = trimesh.util.concatenate(chasti)
    return np.asarray(m.vertices, float), np.asarray(m.faces)


def _narosty(*dobavki, kar=KAR, **kw):
    shag, tekst = PO.vystupy(*_shkaf(*dobavki, **kw), kar, PO.DEFAULTS)
    return [x['gran'] for x in (shag.get('chisla') or {}).get('narosty', [])], shag, tekst


def test_korobochka_na_boku_i_vystup_szadi_vidny():
    korobochka = ((0.10, 0.18, 0.20), (-0.82, -0.9, 0.0))                          # выступает на 7 см из левого бока внизу
    ruchka = ((0.06, 0.06, 0.24), (0.3, 0.0, -0.40))                               # торчит на 22 см из задней стенки
    grani, shag, tekst = _narosty(korobochka, ruchka)
    assert grani == ['левый бок', 'задняя стенка'] and shag['status'] == 'ne_proshla', shag
    assert 'нарост на корпусе' in tekst and 'не брак' in tekst
    assert 5 <= shag['chisla']['narosty'][0]['na_sm'] <= 9


def test_rovnyj_korpus_klin_karniz_i_ruchki_speredi_ne_narost():
    karniz = ((1.72, 0.06, 0.66), (0.0, 1.10, 0.0))                                # карниз на всю ширину граней
    ruchka_speredi = ((0.03, 0.4, 0.06), (0.1, 0.0, 0.32))
    nozhki = [((0.05, 0.16, 0.05), (sx * 0.83, -1.18, sz * 0.25)) for sx in (-1, 1) for sz in (-1, 1)]   # ножки под корпусом шире боков (комод 2633452556214284439)
    for dobavki, kw in (((), {}), ((), {'klin': 0.2}), ((karniz,), {}), ((ruchka_speredi,), {}), (nozhki, {})):
        grani, shag, tekst = _narosty(*dobavki, **kw)
        assert grani == [] and tekst is None and shag['status'] == 'proshla', (dobavki, kw, shag)


def test_ne_korpusnoe_ne_sudim():
    shag, tekst = PO.vystupy(*_shkaf(), {'role': 'стол', 'name': 'Стол', 'card_cm': [160.0, 75.0, 80.0]}, PO.DEFAULTS)
    assert shag['status'] == 'ne_primenimo' and tekst is None
