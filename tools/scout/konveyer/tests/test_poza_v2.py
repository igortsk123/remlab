"""К5.2 P1: поза v2 — IoU в камере графа БЕЗ совмещения рамок (`poza_v2.py`, план k5-2-dorabotka-01). Синтетика: тело на известный угол → поза в пределах 2°; симметричный предмет →
`align_review`; сохранённая поза (`camera_fit`) в камере графа совпадает с фото; ориентация по товару; боевой `poza.py` не тронут."""
import json

import numpy as np
import pytest

pytest.importorskip('cv2')
pytest.importorskip('scipy')
pytest.importorskip('trimesh')

from tools.scout.konveyer import poza as Z  # noqa: E402
from tools.scout.konveyer import poza_v2 as V2  # noqa: E402
from tools.scout.konveyer.tests.test_poza import _foto, _telo  # noqa: E402


def _foto_grafa(path, V, F, az, el, n=400):
    """Вырезка «фото», снятого камерой графа (fov 0,1, длиннейшая ось по кадру) в позе (az, el): так поза восстанавливается точно, без поправки на ортографику нашего _foto."""
    from PIL import Image
    m = V2.silhuet(V2.graf_uv(V @ Z.povorot(az, el).T, 1 / 1.1, n), F, n).astype(np.uint8) * 255
    Image.fromarray(np.dstack([m, m, m, m])).save(path)


def _koroba():
    P, _ = Z._libs()
    v, f = P._box(np.array([1.2, 0.5, 0.5]))
    return v - (v.min(0) + v.max(0)) / 2 + np.array([0, 0.25, 0]), f


def test_poza_v2_nahodit_ugol_nesimmetrichnogo_tela(tmp_path):
    P, _ = Z._libs()
    V, F = _telo()
    forma, rgba = str(tmp_path / 'rovno.glb'), str(tmp_path / 'foto.png')
    P._glb(forma, V, F)
    _foto_grafa(rgba, V, F, -16, 8)
    poza = V2.pod_kameru_v2(forma, rgba, str(tmp_path / 'kamera.glb'))
    assert abs(poza['az'] + 16) <= 2 and abs(poza['el'] - 8) <= 2, poza
    assert poza['vorota'] == 'align_ok' and poza['iou_graf'] >= 0.98 > poza['iou_rovno'], poza
    assert poza['godna'] and poza['v2'] == V2.VERSIYA
    pj = json.load(open(str(tmp_path / 'kamera.glb') + '.poza.json', encoding='utf-8'))      # прежние поля для _porog и v_komnatu — на месте
    assert {'az', 'el', 'iou', 'iou_rovno', 'porog', 'godna', 'fov_kadra'} <= set(pj), pj


def test_poza_v2_po_ortograficheskomu_foto_v_predelah_chetyreh_gradusov(tmp_path):
    """Фото снято иной камерой, чем у графа (ортографика): IoU-поверхность плоская, угол — в ±4°, ворота пропускают."""
    P, _ = Z._libs()
    V, F = _telo()
    forma, rgba = str(tmp_path / 'rovno.glb'), str(tmp_path / 'foto.png')
    P._glb(forma, V, F)
    _foto(rgba, V, F, -16, 8)
    poza = V2.pod_kameru_v2(forma, rgba, str(tmp_path / 'kamera.glb'))
    assert abs(poza['az'] + 16) <= 4 and abs(poza['el'] - 8) <= 4 and poza['iou_graf'] >= 0.95, poza


def test_iou_graf_bez_sovmescheniya_ramok_vidit_sdvig_i_razmer(tmp_path):
    """Тот же силуэт, но вырезка сдвинута: старая мерка (по рамкам) этого не видит, мерка графа — видит, сдвиг считается отдельно."""
    P, _ = Z._libs()
    V, F = _telo()
    n = 256
    W = V @ Z.povorot(-16, 8).T
    s = V2.silhuet(V2.graf_uv(W, 1 / 1.1, n), F, n)
    assert V2.iou(s, s) == 1.0
    sdvinut = np.roll(s, (10, 6), (0, 1))
    assert V2.iou(s, sdvinut) < 0.85                                    # граф видит сдвиг: ворота не пропустят
    i, dx, dy = V2.luchshij_sdvig(s, sdvinut, 20)
    assert i > 0.99 and (dx, dy) == (6, 10), (i, dx, dy)                # сдвиг найден отдельно (вырезку двигаем на −(dx, dy))


def test_simmetrichnyj_predmet_ne_align_ok_naugad(tmp_path):
    P, _ = Z._libs()
    V, F = _koroba()
    forma, rgba = str(tmp_path / 'rovno.glb'), str(tmp_path / 'foto.png')
    P._glb(forma, V, F)
    _foto_grafa(rgba, V, F, 22, 6)
    poza = V2.pod_kameru_v2(forma, rgba, str(tmp_path / 'kamera.glb'))
    assert poza['vorota'] == 'align_review', poza                       # +22° и −22° по контуру не различить
    assert 'не однозначна' in poza['vorota_prichina'], poza['vorota_prichina']
    assert abs(abs(poza["az"]) - 22) <= 8 and not poza["godna"]      # угол ±8°: вырезка перенормирована по 2D-рамке, у графа — по 3D-оси (перспектива ~2 %)


def test_camera_fit_sila_v_kamere_grafa_sovpadaet_s_foto(tmp_path):
    P, _ = Z._libs()
    V, F = _telo()
    forma, rgba = str(tmp_path / 'rovno.glb'), str(tmp_path / 'foto.png')
    P._glb(forma, V, F)
    _foto_grafa(rgba, V, F, 12, 5)
    vyhod = str(tmp_path / 'kamera.glb')
    poza = V2.pod_kameru_v2(forma, rgba, vyhod)
    cf = json.load(open(vyhod + '.camera_fit.json', encoding='utf-8'))
    assert cf['mesh_orientation'] in ('auto', '90 degrees', 'none') and cf['fov'] == pytest.approx(0.1)
    # форма из файла, камера из camera_fit: силуэт совпадает с расчётом и с фото
    _flat, W, Fk = Z.chitat(vyhod, str(tmp_path))
    foto, fill = V2.foto_kadr(rgba, cf['n'])
    s = V2.silhuet(V2.graf_uv(W, cf['fill'], cf['n'], cf['fov']), Fk, cf['n'])
    assert fill == pytest.approx(cf['fill'], abs=1e-3)
    assert V2.iou(s, foto) >= 0.99 * poza['iou_graf'] and abs(V2.iou(s, foto) - cf['iou_graf']) < 0.01, (V2.iou(s, foto), cf)


def test_orientaciya_verna_spereti_a_ploskaya_sverhu():
    V, F = _telo()
    n = 192
    foto = V2.silhuet(V2.graf_uv(V @ Z.povorot(0, 0).T, 1 / 1.1, n), F, n)
    o = V2.orientaciya(V, F, foto, 1 / 1.1, n, 0, 0)
    assert o['verna'] == '90 degrees' and o['iou']['90 degrees'] > 0.95 and o['iou']['none'] < 0.8, o
    P, _ = Z._libs()                                                    # плоская «подушка», фото — вид сверху: верна 'none'
    v, f = P._box(np.array([1.0, 0.12, 0.8]))
    fotos = V2.silhuet(V2.graf_uv_orient(v, V2.MO['none'], 1 / 1.1, n), f, n)
    o2 = V2.orientaciya(v, f, fotos, 1 / 1.1, n, 0, 0)
    assert o2['verna'] == 'none' and o2['vybor_grafa'] == 'none' and o2['yavno'] is None, o2


def test_graf_uv_orient_90_sovpadaet_s_graf_uv():
    V, _ = _telo()
    a = V2.graf_uv(V, 0.9, 256)
    b = V2.graf_uv_orient(V, V2.MO['90 degrees'], 0.9, 256)
    assert np.allclose(a, b, atol=1e-6)


def test_vyklyuchateli_k5_2_vyklyucheny_i_poza_py_ne_tronut():
    pr = V2.pravila()                                                  # проекция фото выключена словом владельца 21.12 (TG 3780–3788)
    assert pr['poza_v2'] is False and pr['kamera_v_graf'] is False and pr['orientaciya_yavno'] is False and pr['proekciya_foto'] is False and pr['tekstura_4096'] is False
    assert pr['iou_ok'] == 0.90 and pr['iou_review'] == 0.85


def test_k5_poza_v2_vyklyuchena_hesh_prezhnij_vklyuchaetsya_slovom_direktora(tmp_path):
    from tools.scout.konveyer.tests.test_k5 import _sreda
    from tools.scout.konveyer import shag_gen_k5 as G5
    t, k = _sreda(tmp_path, lambda *a: 0)
    assert "poza_v2" not in G5.vneshnij_vhod(t, k) and not k.dop.get("k5_poza_v2")      # выключено: вход и хеш готовых прежние (gen не поднимаем)
    k.dop["k5_poza_v2"] = True
    assert G5.vneshnij_vhod(t, k)["poza_v2"] == 1


def test_porog_vorota_v2(tmp_path):
    from tools.scout.konveyer import shag_gen_k3 as K3
    def poza(vorota, iou_):
        f = str(tmp_path / f"{vorota}.glb")
        json.dump({"v2": 1, "az": 1, "el": 2, "iou": iou_, "iou_graf": iou_, "iou_rovno": 0.5, "vorota": vorota, "vorota_prichina": "причина", "razmer_k_foto": [1, 1], "sdvig_vyrezki_px": [0, 0]}, open(f + ".poza.json", "w"))
        return K3._porog(f)
    assert poza("align_ok", 0.95)[1] is None
    ch, otkaz = poza("align_review", 0.87)
    assert otkaz is None and ch["align_review"] == "причина"                # review идёт в покраску, глазом
    ch, otkaz = poza("align_failed", 0.6)
    assert otkaz.status == "ne_proshla" and "align_failed: причина" in otkaz.prichina
