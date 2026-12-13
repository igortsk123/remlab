"""Пятна и крап (З16): остров чужого цвета внутри ровной поверхности — брак-пометка; щель, край, узор — нет."""
import numpy as np

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import pyatna as PY

N = 60
FON = np.array([50.0, 10.0, 10.0])
CHUZHOY = np.array([90.0, 0.0, 0.0])


def ploskost():
    """Ровный квадрат N×N клеток, по две грани в клетке."""
    xs, ys = np.meshgrid(np.arange(N + 1), np.arange(N + 1))
    V = np.stack([xs.ravel(), ys.ravel(), np.zeros(xs.size)], 1) / N
    F = []
    for y in range(N):
        for x in range(N):
            a = y * (N + 1) + x
            F += [[a, a + 1, a + N + 2], [a, a + N + 2, a + N + 1]]
    return V, np.array(F), np.tile(FON, (2 * N * N, 1))


def kletka(x, y):
    return [2 * (y * N + x), 2 * (y * N + x) + 1]


def test_krap_vnutri_poverhnosti_naiden():
    V, F, lab = ploskost()
    rng = np.random.default_rng(1)
    mesta = [(x, y) for x in range(6, N - 6, 9) for y in range(6, N - 6, 9)]
    for i in rng.choice(len(mesta), 16, replace=False):
        x, y = mesta[i][0] + int(rng.integers(-2, 3)), mesta[i][1] + int(rng.integers(-2, 3))
        lab[kletka(x, y)] = CHUZHOY
    spots = PY.krap(V, F, lab)
    brak, prichina, chisla = PY.itog(spots)
    assert len(spots) >= 14 and brak and prichina.startswith('брак: пятна') and chisla['пятен'] == len(spots)


def test_chistaya_poverhnost_i_uzor_ne_brak():
    V, F, lab = ploskost()
    assert PY.krap(V, F, lab) == [] and not PY.itog([])[0]
    uzor = lab + np.random.default_rng(2).normal(0, 12, lab.shape)          # ткань/дерево: соседи неровные
    assert not PY.itog(PY.krap(V, F, uzor))[0]


def test_shchel_liniey_ne_krap():
    V, F, lab = ploskost()
    for x in range(5, N - 5, 2):
        lab[kletka(x, 30)] = CHUZHOY
    assert len(PY.naiti(V, F, lab)) >= 20 and PY.krap(V, F, lab) == []


def test_krai_predmeta_ne_pyatno():
    V, F, lab = ploskost()
    for y in (0, 11, 23, 37, N - 1):
        lab[kletka(0, y)] = CHUZHOY                                          # наконечник/кромка: поверхность только по один бок
    assert PY.naiti(V, F, lab) == []


def test_bolshoe_pole_drugogo_cveta_ne_krap():
    V, F, lab = ploskost()
    for y in range(20, 40):
        for x in range(20, 40):
            lab[kletka(x, y)] = CHUZHOY                                      # вставка из другого материала — деталь, не крап
    assert PY.krap(V, F, lab) == []


def test_vorota_po_umolchaniyu_tolko_chisla(monkeypatch):
    assert PY.pravila()['brak'] is False
    monkeypatch.setattr(PY, 'proverit_glb', lambda p, P=None: (True, 'брак: пятна — 20 шт.', {'пятен': 20}))
    r = PY.vorota(K.Rezultat(status='proshla', chisla={'x': 1}, vyhod={'glb_cvet': '/a.glb'}))
    assert r.status == 'proshla' and not r.prichina and r.chisla == {'x': 1, 'пятен': 20, 'пятна_сработали_бы': 'брак: пятна — 20 шт.'}


def test_vorota_stavyat_pometku_i_ne_teryayut_fayl(monkeypatch):
    monkeypatch.setattr(PY, 'pravila', lambda: {'brak': True})
    monkeypatch.setattr(PY, 'proverit_glb', lambda p, P=None: (True, 'брак: пятна — 20 шт., 0.05 % площади', {'пятен': 20}))
    r = PY.vorota(K.Rezultat(status='proshla', chisla={'x': 1}, vyhod={'glb_cvet': '/a.glb'}))
    assert r.status == 'ne_proshla' and r.vyhod == {'glb_cvet': '/a.glb'} and r.chisla == {'x': 1, 'пятен': 20}
    r = PY.vorota(K.Rezultat(status='ne_proshla', prichina='брак: цвет', vyhod={'glb_cvet': '/a.glb'}))
    assert r.prichina.startswith('брак: цвет; брак: пятна')
    monkeypatch.setattr(PY, 'proverit_glb', lambda p, P=None: (_ for _ in ()).throw(ValueError('нет картинки')))
    r = PY.vorota(K.Rezultat(status='proshla', vyhod={'glb_cvet': '/a.glb'}))
    assert r.status == 'proshla' and r.chisla['пятна'].startswith('не измерено')
    assert PY.vorota(K.ne_provereno('нет фото')).status == 'ne_provereno'
