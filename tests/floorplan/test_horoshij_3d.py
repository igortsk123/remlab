"""T-20261204-64: «хороший план» и правило «3D сверху» (`etazhi/horoshij.py`): силуэт «не-фон» ≥ 0,90 И стен на линии ≥ 80 %, под выключателем MESTO_3D (по умолчанию ВЫКЛ).
Картинки синтетические; таблица — числа замеров 17 листов 3D (метки короткие, без имён и картинок листов)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

np = pytest.importorskip('numpy')
cv2 = pytest.importorskip('cv2')
pytest.importorskip('scipy')

FP = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
for p in (str(FP), str(FP / 'etazhi')):
    if p not in sys.path:
        sys.path.insert(0, p)

import horoshij as G  # noqa: E402

FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [100.0, 100.0], 'flipy': False}


def _plan(sdvig=0.0, shirina=400.0, peregorodka_x=250.0):
    ugly = [(0, 0), (shirina, 0), (shirina, 300), (0, 300)]
    walls = [{'id': 'n%d' % i, 'from': [a[0] + sdvig, a[1]], 'to': [b[0] + sdvig, b[1]], 'kind': 'exterior', 'thickness': 30}
             for i, (a, b) in enumerate(zip(ugly, ugly[1:] + ugly[:1]))]
    walls.append({'id': 'pereg', 'from': [peregorodka_x + sdvig, 0], 'to': [peregorodka_x + sdvig, 300], 'kind': 'partition', 'thickness': 12})
    return {'units': 'cm', 'levels': [{'id': 'l1', 'walls': walls, 'openings': [], 'rooms': []}]}


def _kartinka():
    """3D сверху: светлый ровный фон, квартира — тёмные стены и пол другого цвета (наружные грани стен — на 15 px дальше осей)."""
    bgr = np.full((500, 600, 3), (235, 235, 235), np.uint8)
    cv2.rectangle(bgr, (85, 85), (515, 415), (60, 60, 60), -1)
    cv2.rectangle(bgr, (115, 115), (485, 385), (120, 160, 200), -1)
    cv2.rectangle(bgr, (344, 115), (356, 385), (60, 60, 60), -1)
    return bgr


def test_siluet_vernoe_mesto_i_vneshnie_oshibki():
    bgr = _kartinka()
    assert G.siluet_iou(_plan(), bgr, FIT) >= 0.97
    for porcha in (_plan(sdvig=60), _plan(shirina=300), _plan(shirina=520)):      # сдвиг, потеряна часть квартиры, лишняя часть
        assert G.siluet_iou(porcha, bgr, FIT) < G.SILUET_IOU_MIN


def test_siluet_ne_vidit_vnutrennyuyu_stenu():
    """известный предел (T-54): неверную внутреннюю стену силуэт не ловит — её держит только порог по стенам."""
    bgr = _kartinka()
    assert G.siluet_iou(_plan(peregorodka_x=150), bgr, FIT) == pytest.approx(G.siluet_iou(_plan(), bgr, FIT), abs=0.002)


def test_postoronnee_pyatno_na_fone_ne_vhodit():
    bgr = _kartinka()
    do = G.siluet_iou(_plan(), bgr, FIT)
    cv2.rectangle(bgr, (20, 450), (80, 490), (0, 0, 200), -1)                     # плашка вдали от квартиры
    assert G.siluet_iou(_plan(), bgr, FIT) == pytest.approx(do, abs=0.002)


# метка: (статус по линиям, силуэт, стен на линии нынешней меркой, всего, сколько добавил бы режим Д)
LISTY_3D = {
    '003': ('легло', 0.911, 11, 16, 3), '005': ('не легло', 0.596, 1, 28, 0), '007': ('легло', 0.964, 8, 11, 2), '011': ('не легло', 0.482, 0, 12, 0),
    '016': ('легло', 0.960, 19, 24, 3), '030': ('не легло', 0.611, 21, 36, 0), '059': ('легло', 0.486, 16, 16, 0), '065': ('легло', 0.528, 19, 22, 0),
    '079': ('частично', 0.795, 23, 24, 0), '085': ('легло', 0.930, 17, 18, 0), '087': ('легло', 0.699, 23, 27, 0), '089': ('не легло', 0.139, 12, 28, 0),
    '090': ('легло', 0.814, 18, 18, 0), '100': ('не легло', 0.458, 2, 17, 0), 'E09': ('легло', 0.834, 24, 26, 0), 'N09': ('частично', 0.939, 29, 30, 0),
    'N10': ('легло', 0.948, 30, 32, 2),
}


def _steny(na_linii, vsego, dobavit):
    nyn = {'w%d' % i: 'на линии' if i < na_linii else 'мимо' for i in range(vsego)}
    return nyn, [{'id': 'w%d' % i, 'klass': 'на линии'} for i in range(na_linii, na_linii + dobavit)]


def _po_stenam(nyn, novye_d, mimo=()):
    """план и новая мерка к стенам: все внутренние, 300 см; mimo — стены, где новая «мимо»."""
    d = {r["id"] for r in novye_d}
    plan = {"levels": [{"walls": [{"id": i, "kind": "partition"} for i in nyn]}]}
    novye = [{"id": i, "dlina_cm": 300.0, "klass": "мимо" if i in mimo else "на линии" if (k == "на линии" or i in d) else "на краю"} for i, k in nyn.items()]
    return plan, novye


def _horoshie(**vykl):
    out = []
    for metka, (status, siluet, n, vsego, d) in LISTY_3D.items():
        nyn, novye = _steny(n, vsego, d)
        mimo = {'w%d' % (vsego - 1)} if metka == 'N09' else set()      # у N09 одна длинная внутренняя, не засчитанная обеими мерками (T-56)
        plan, novye = _po_stenam(nyn, novye, mimo)
        if G.ocenka(G.VID_3D, status, nyn, novye, siluet, plan=plan, **vykl)['horoshij']:
            out.append(metka)
    return sorted(out)


def test_17_listov_3d():
    assert len(LISTY_3D) == 17
    for vkl_d in (False, True):                                             # режим Д на 3D не действует (003, 007, 016 с ним прошли бы)
        assert _horoshie(vkl_3d=True, vkl_d=vkl_d, opredelenie='В0') == ['085', 'N09', 'N10']
        assert _horoshie(vkl_3d=True, vkl_d=vkl_d, opredelenie='В3') == ['085', 'N10']
    for opredelenie in G.OPREDELENIYA:
        assert _horoshie(vkl_3d=False, vkl_d=True, opredelenie=opredelenie) == []


def _v3(dlina=250.0, vid='partition', nynche='мимо', novaya='мимо', opredelenie='В3'):
    nyn = dict({'w%d' % i: 'на линии' for i in range(9)}, x=nynche)
    plan = {'levels': [{'walls': [{'id': i, 'kind': vid if i == 'x' else 'partition'} for i in nyn]}]}
    novye = [{'id': i, 'dlina_cm': dlina if i == 'x' else 300.0, 'klass': novaya if i == 'x' else 'на линии'} for i in nyn]
    return G.horoshij(True, 9, 10, nyn, novye, plan, opredelenie=opredelenie)


def test_v3_snimaet_tolko_po_soglasiyu_obeih_merok():
    assert _v3() is False
    assert _v3(nynche='несколько линий') is False
    assert _v3(opredelenie='В0') is True
    assert _v3(dlina=200.0) is True                      # не длиннее 2 м
    assert _v3(vid='exterior') is True                  # наружная
    assert _v3(nynche='на линии') is True               # нынешняя видит стену на месте
    assert _v3(novaya='на краю') is True                # новая не говорит «мимо»


def test_v3_bez_dannyh_i_neizvestnoe_opredelenie_oshibka():
    nyn = {'w': 'на линии'}
    for kw in ({'opredelenie': 'В3'}, {'opredelenie': 'В2'}):
        with pytest.raises(ValueError):
            G.horoshij(True, 1, 1, nyn, None, None, **kw)
    with pytest.raises(ValueError):                      # новая мерка не про те стены
        G.horoshij(True, 1, 1, nyn, [{'id': 'drugaya', 'dlina_cm': 1.0, 'klass': 'мимо'}], {'levels': []}, opredelenie='В3')


def test_porogi():
    nyn, _ = _steny(8, 10, 0)
    ok = G.ocenka(G.VID_3D, 'не легло', nyn, siluet=0.90, vkl_3d=True)
    assert (ok['mesto_verno'], ok['horoshij'], ok['sten_na_linii'], ok['sten']) == (True, True, 8, 10)
    assert not G.ocenka(G.VID_3D, 'легло', nyn, siluet=0.899, vkl_3d=True)['horoshij']
    assert not G.ocenka(G.VID_3D, 'легло', nyn, siluet=None, vkl_3d=True)['horoshij']
    assert not G.ocenka(G.VID_3D, 'легло', _steny(7, 10, 0)[0], siluet=0.99, vkl_3d=True)['horoshij']
    assert not G.ocenka(G.VID_3D, 'легло', {}, siluet=0.99, vkl_3d=True)['horoshij']


@pytest.mark.parametrize('kind', ['plan_2d', None])
def test_2d_ne_zavisit_ot_vyklyuchatelya_3d(kind):
    nyn, novye = _steny(7, 10, 1)
    for status in ('легло', 'частично', 'не легло'):
        for siluet in (None, 0.1, 0.99):
            for vkl_d in (False, True):
                a = G.ocenka(kind, status, nyn, novye, siluet, vkl_3d=False, vkl_d=vkl_d, opredelenie='В0')
                assert a == G.ocenka(kind, status, nyn, novye, siluet, vkl_3d=True, vkl_d=vkl_d, opredelenie='В0')
                assert a['horoshij'] == (status == 'легло' and vkl_d)      # 7 из 10 без Д, 8 из 10 с Д


def _v_chistom_processe(peremennaya, znachenie, kod):
    env = {k: v for k, v in os.environ.items() if k not in ('MESTO_3D', 'MESTO_STENY_D', 'MESTO_OPREDELENIE')}
    if znachenie is not None:
        env[peremennaya] = znachenie
    kod = 'import sys; sys.path.insert(0, %r); import horoshij as G; ' % str(FP / 'etazhi') + kod
    return subprocess.run([sys.executable, '-B', '-c', kod], env=env, capture_output=True, text=True, check=True).stdout.split()


@pytest.mark.parametrize('znachenie,ozhid', [(None, 'False False'), ('0', 'False False'), ('1', 'True True')])
def test_vyklyuchatel_3d_po_umolchaniyu_vykl(znachenie, ozhid):
    kod = "print(G.MESTO_3D_VKL, G.ocenka('render_3d', 'легло', {'w': 'на линии'}, siluet=0.99)['horoshij'])"
    assert _v_chistom_processe('MESTO_3D', znachenie, kod) == ozhid.split()


@pytest.mark.parametrize('znachenie,ozhid', [(None, 'В0'), ('В3', 'В3'), ('B3', 'В3')])
def test_vyklyuchatel_opredeleniya_po_umolchaniyu_v0(znachenie, ozhid):
    assert _v_chistom_processe('MESTO_OPREDELENIE', znachenie, 'print(G.OPREDELENIE)') == [ozhid]
