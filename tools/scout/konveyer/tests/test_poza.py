"""Общий модуль позы камеры к фото (`poza.py`, a2 плана konveyer-75-vse-01): доворот под камеру фото и обратно (дорога одного фото, код r3) и обёртка позы по нескольким фото. Без сети и денег."""
import numpy as np
import pytest

pytest.importorskip('cv2')
pytest.importorskip('scipy')
pytest.importorskip('trimesh')

from tools.scout.konveyer import poza as Z  # noqa: E402


def _telo():
    """Несимметричная «тумба»: корпус, полка сверху слева и ножка спереди справа."""
    P, _ = Z._libs()
    chasti = [((1.4, 0.45, 0.4), (0.0, 0.3, 0.0)), ((0.4, 0.15, 0.4), (-0.5, 0.6, 0.0)), ((0.08, 0.1, 0.08), (0.6, 0.03, 0.16)), ((0.08, 0.1, 0.08), (-0.6, 0.03, -0.16))]
    V, F, n = [], [], 0
    for razmer, centr in chasti:
        v, f = P._box(np.array(razmer))
        v = v - (v.min(0) + v.max(0)) / 2 + np.array(centr)
        V.append(v)
        F.append(f + n)
        n += len(v)
    return np.vstack(V), np.vstack(F)


def _foto(path, V, F, az, el):
    """Вырезка «фото»: силуэт тела, снятого камерой (азимут, высота)."""
    import cv2
    from PIL import Image
    W = V @ Z.povorot(az, el).T
    xy = np.stack([W[:, 0], -W[:, 1]], 1)
    xy -= xy.min(0)
    pts = np.round((xy * 380 / xy.max() + 10) * 16).astype(np.int32)[F]
    m = np.zeros((400, 400), np.uint8)
    for t in pts:
        cv2.fillConvexPoly(m, t, 255, lineType=cv2.LINE_8, shift=4)
    Image.fromarray(np.dstack([m, m, m, m])).save(path)


def test_povorot_stavit_kameru_speredi():
    az, el = np.radians(-18), np.radians(7)
    kamera = np.array([np.cos(el) * np.sin(az), np.sin(el), np.cos(el) * np.cos(az)])
    assert np.allclose(kamera @ Z.povorot(-18, 7).T, [0, 0, 1], atol=1e-9)


def test_pod_kameru_i_obratno(tmp_path):
    P, _ = Z._libs()
    V, F = _telo()
    forma, rgba = str(tmp_path / 'rovno.glb'), str(tmp_path / 'foto.png')
    P._glb(forma, V, F)
    _foto(rgba, V, F, -16, 8)
    poza = Z.pod_kameru(forma, rgba, str(tmp_path / 'kamera.glb'))
    assert abs(poza['az'] + 16) <= 3 and abs(poza['el'] - 8) <= 3, poza
    assert poza['godna'] and poza['iou'] > 0.95 > poza['iou_rovno'], poza
    # «покраска» вернула сетку в других осях и масштабе — в комнате она всё равно ровная
    pokr = str(tmp_path / 'pokr.glb')
    P.bake(str(tmp_path / 'kamera.glb'), pokr, np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float) * 1.3, [0.2, 0.1, -0.3])
    r = Z.v_komnatu(pokr, str(tmp_path / 'kamera.glb'), str(tmp_path / 'komnata.glb'))
    assert r['ok'], r
    _, A, _ = Z.chitat(str(tmp_path / 'komnata.glb'), str(tmp_path))
    ga, gv = A.max(0) - A.min(0), V.max(0) - V.min(0)
    assert np.allclose(ga / ga.max(), gv / gv.max(), atol=0.01), (ga, gv)
    assert abs(A[:, 1].min()) < 1e-5


def test_poza_foto_bez_zapisi_faylov(tmp_path):
    P, _ = Z._libs()
    V, F = _telo()
    forma, rgba = str(tmp_path / 'rovno.glb'), str(tmp_path / 'foto.png')
    P._glb(forma, V, F)
    _foto(rgba, V, F, 12, 5)
    poza = Z.poza_foto(forma, rgba)
    assert abs(poza['az'] - 12) <= 3 and abs(poza['el'] - 5) <= 3 and poza['godna'] and poza['istochnik'] == 'silhuet', poza
    assert sorted(p.name for p in tmp_path.iterdir()) == ['foto.png', 'rovno.glb']      # ничего не дописано


def test_pozy_vidov_peredaet_v_pozy_i_ne_brosaet(tmp_path, monkeypatch):
    from tools.scout.konveyer import pozy as PZ
    vyzov = {}

    def posty(nomer, views, cut, row, mv, r, forma, zapusk):
        vyzov.update(nomer=nomer, n=len(views), forma=forma, mv=mv)
        return {'status': 'ne_poschitano', 'istochnik': '', 'prichina': 'проба', 'vidy': [], 'vhod': ''}

    monkeypatch.setattr(PZ, 'posty', posty)
    r = Z.pozy_vidov('1:2', [{'view': 'a', 'path': 'x'}, {'view': 'b', 'path': 'y'}], 'cut.png', {}, str(tmp_path), forma_glb='f.glb')
    assert r['status'] == 'ne_poschitano' and vyzov == {'nomer': '1:2', 'n': 2, 'forma': 'f.glb', 'mv': str(tmp_path)}


def test_poroghi_poza_iz_pravil_a_ne_iz_koda():
    assert (Z.IOU_MIN, Z.HOLST, Z.GRANEJ, Z.NEVYAZKA_MAX) == tuple(Z._pr()[k] for k in ("poza_iou_min", "poza_holst", "poza_granej", "poza_nevyazka_max"))
    import re
    kod = open(Z.__file__, encoding="utf-8").read()
    assert not re.search(r"^(IOU_MIN|HOLST|GRANEJ|NEVYAZKA_MAX)\s*=", kod, re.M), "пороги вернулись в код"
