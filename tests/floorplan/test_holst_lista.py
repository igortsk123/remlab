"""T-20261207-04 (б): выправленный лист не обрезается — холст вмещает весь исходный лист, сдвиг холста учтён у всех, кто читает лист и привязку на нём
(`vypryamlenie.holst_dlya/list_po_fit2`, `sostoyanie.fit_na_holste/fit_lista_poiska`, `list_plana.list_po_progonu`, перенос точек). Синтетика: план и лист из test_poisk_formy."""
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import kadr_proverki as KP  # noqa: E402
import list_plana as LP  # noqa: E402
import mesto_plana as MP  # noqa: E402
import sostoyanie as SO  # noqa: E402
import tolshchina as TL  # noqa: E402
import vypryamlenie as V  # noqa: E402

from test_poisk_formy import FIT, _plan, _sheet  # noqa: E402

RV_VKL = dict(V.load_rules(), vkl_holst_celikom=True)
RV_VYKL = dict(V.load_rules(), vkl_holst_celikom=False)
TOCHKI = np.array([[0.0, 0.0], [800.0, 0.0], [400.0, 300.0], [800.0, 600.0]])          # см плана


def _povorot(g, grad, mas=1.0):
    """гомография «система плана (px по привязке) → px исходного»: поворот на grad вокруг середины листа и масштаб."""
    H, W = g.shape[:2]
    M = np.vstack([cv2.getRotationMatrix2D((W / 2.0, H / 2.0), grad, mas), [0.0, 0.0, 1.0]])
    return [[float(x) for x in row] for row in M]


def _s_uglami(g):
    """лист с метками в четырёх углах (их и режет холст размера листа)."""
    g = g.copy()
    for y in (0, g.shape[0] - 12):
        for x in (0, g.shape[1] - 12):
            g[y:y + 12, x:x + 12] = 0
    return g


def _fit(g):
    return dict(FIT, sheet_px=[int(g.shape[1]), int(g.shape[0])])


def _sobrat(tmp_path, g, Hm, Rv):
    """поиск формы «принят» с гомографией Hm: лист и привязка на нём — как пишет шаг 1."""
    fit = _fit(g)
    fit2 = dict(fit, gomografiya=Hm)
    opus = tmp_path / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    (opus / 'poisk-formy').mkdir()
    gp = V._list_po_poisku(_plan(), g, fit, fit2, Rv, opus / 'poisk-formy')
    (opus / 'overlay' / 'fit.json').write_text(json.dumps(fit), encoding='utf-8')
    (opus / 'overlay' / 'fit-poisk.json').write_text(json.dumps(fit2), encoding='utf-8')
    (opus / 'poisk-formy' / 'fit-g2.json').write_text(json.dumps(gp['fit_g2']), encoding='utf-8')
    return opus, fit, fit2, gp


def _kopiya_bez(opus, kuda, imya):
    """копия прогона, в которой файла imya нет."""
    for f in opus.rglob('*'):
        if f.is_file() and f.name != imya:
            c = kuda / f.relative_to(opus)
            c.parent.mkdir(parents=True, exist_ok=True)
            c.write_bytes(f.read_bytes())
    return kuda


def test_holst_vmeshchaet_ves_list(tmp_path):
    g = _s_uglami(_sheet())
    H, W = g.shape[:2]
    Hm = _povorot(g, 7.0)
    _o, _f, fit2, gp = _sobrat(tmp_path / 'a', g, Hm, RV_VKL)
    g2 = gp['g2']
    assert fit2['holst']['px'] == [g2.shape[1], g2.shape[0]] and g2.shape[1] > W and g2.shape[0] > H
    for q in ((0, 0), (W - 1, 0), (0, H - 1), (W - 1, H - 1)):                         # каждый угол исходного листа лежит внутри холста
        p = MP.na_vypryamlennyj(gp['fun'], q)
        assert p is not None and -1.0 <= p[0] <= g2.shape[1] and -1.0 <= p[1] <= g2.shape[0], (q, p)
        m = MP.na_vypryamlennyj(gp['fun'], (min(max(q[0], 5), W - 6), min(max(q[1], 5), H - 6)))
        assert g2[int(round(m[1])), int(round(m[0]))] < 100, (q, m)                     # метка угла не потерялась
    _o, _f, fit2_0, gp0 = _sobrat(tmp_path / 'b', g, Hm, RV_VYKL)                       # как было: холст листа, углы за краем
    assert 'holst' not in fit2_0 and gp0['g2'].shape == g.shape
    p = MP.na_vypryamlennyj(gp0['fun'], (0, 0))
    assert not (0 <= p[0] <= W and 0 <= p[1] <= H), p


def test_sdvig_holsta_vo_vseh_potrebitelyah(tmp_path):
    """одна и та же точка плана: на холсте и без него — одно место исходного листа и тот же пиксель картинки; сверки привязки не отказывают."""
    g = _s_uglami(_sheet())
    Hm = _povorot(g, 7.0)
    opus, fit, fit2, gp = _sobrat(tmp_path / 'a', g, Hm, RV_VKL)
    opus0, _f0, _p0, gp0 = _sobrat(tmp_path / 'b', g, Hm, RV_VYKL)
    r, r0 = LP.list_po_progonu(opus, g), LP.list_po_progonu(opus0, g)
    assert np.allclose(r['na_ishodnyj'](TOCHKI), r0['na_ishodnyj'](TOCHKI), atol=1e-6)
    d = np.array(fit2['holst']['sdvig'], float)
    assert d.min() > 0
    assert np.allclose(r['v_px'](TOCHKI), r0['v_px'](TOCHKI) + d, atol=1e-6)
    assert np.allclose(r['px_na_ishodnyj'](r['v_px'](TOCHKI)), r['na_ishodnyj'](TOCHKI), atol=1e-6)
    assert r['fit']['sheet_px'] == [r['g'].shape[1], r['g'].shape[0]]
    P, P0 = np.rint(r['v_px'](TOCHKI[2:3])).astype(int)[0], np.rint(r0['v_px'](TOCHKI[2:3])).astype(int)[0]
    assert abs(int(r['g'][P[1], P[0]]) - int(r0['g'][P0[1], P0[0]])) <= 40           # под точкой плана — те же чернила
    assert SO.bez_holsta(r['fit'])['shift_px'] == fit['shift_px'] and SO.bez_holsta(r['fit'])['sheet_px'] == fit['sheet_px']
    # пересборка листа без файла list-poisk.png — тот же холст
    r2 = LP.list_po_progonu(_kopiya_bez(opus, tmp_path / 'bez-lista', 'list-poisk.png'), g)
    assert r2['g'].shape == r['g'].shape and np.array_equal(r2['g'], r['g'])
    # доля стен на чернилах считается по привязке холста
    assert abs(gp['dolya_g2'] - gp0['dolya_g2']) <= 0.05
    # страница: привязка итога и fit-poisk с холстом — гомография та же
    assert np.allclose(KP.gomografiya_poiska(fit, fit2), np.array(Hm))


def test_fit_lista_bez_fajla_i_chuzhoj(tmp_path):
    g = _s_uglami(_sheet())
    opus, fit, fit2, gp = _sobrat(tmp_path, g, _povorot(g, 7.0), RV_VKL)
    f = opus / 'poisk-formy' / 'fit-g2.json'
    ozhid = SO.fit_na_holste(dict(fit), fit2['holst'])
    f.write_text(json.dumps(fit), encoding='utf-8')                                      # устаревший файл без холста
    assert SO.fit_lista_poiska(opus, fit)['shift_px'] == ozhid['shift_px']
    bez = _kopiya_bez(opus, tmp_path / 'bez-privyazki', 'fit-g2.json')
    assert not (bez / 'poisk-formy' / 'fit-g2.json').exists()
    assert SO.fit_lista_poiska(bez, fit)['sheet_px'] == fit2['holst']['px']
    porcha = dict(ozhid, shift_px=[ozhid['shift_px'][0] + 5, ozhid['shift_px'][1]])      # сдвиг не сходится с записанным холстом — не принимается за свою
    assert SO.bez_holsta(porcha) is porcha


def test_vykl_i_bez_vyleta_kak_ranshe(tmp_path):
    g = _sheet()
    assert V.holst_dlya(V._fun_H(_povorot(g, 7.0)), g.shape, RV_VYKL) is None
    assert V.holst_dlya(V._fun_H(np.eye(3).tolist()), g.shape, RV_VKL) is None          # лист не выезжает — холст не меняется
    assert V.holst_dlya(V._fun_H(_povorot(g, 0.0, 1.05)), g.shape, RV_VKL) is None      # лист сжимается внутрь холста
    h = V.holst_dlya(V._fun_H(_povorot(g, 0.0, 0.2)), g.shape, RV_VKL)                  # дикое растяжение — рост ограничен долей
    assert h['px'][0] <= int(g.shape[1] * 1.5) + 1 and h['px'][1] <= int(g.shape[0] * 1.5) + 1
    assert V.load_rules()['vkl_holst_celikom'] is False
    fit = _fit(g)
    assert SO.fit_na_holste(fit, None) is fit and SO.bez_holsta(fit) is fit


def test_tochka_podpisi_na_holste(tmp_path):
    """перенос точек подписей на выправленный лист идёт по размерам холста."""
    g = _s_uglami(_sheet())
    H, W = g.shape[:2]
    _o, _f, _p, gp = _sobrat(tmp_path, g, _povorot(g, 7.0), RV_VKL)
    W2, H2 = gp['g2'].shape[1], gp['g2'].shape[0]
    s = MP.podpisi_na_vypryamlennyj([{'pt': [500.0, 500.0]}], gp['fun'], (W, H), (W2, H2))[0]['pt']
    nazad = gp['fun']([[s[0] * W2 / 1000.0, s[1] * H2 / 1000.0]])[0]
    assert np.allclose(nazad, [W / 2.0, H / 2.0], atol=0.2)
    assert TL.to_px_fn(gp['fit_g2'])[1] == FIT['scale_px_per_unit_cm']                  # масштаб холстом не меняется


def test_list_celikom_ne_pomeshchaetsya_preobrazovanie_ne_beretsya():
    """Astra 27: вылет за предел холста или непереносимые края — отказ, а не обрезка; выключено — молчит; помещается — молчит."""
    g = np.zeros((600, 800), np.uint8)
    assert V.holst_otkaz(V._fun_H(_povorot(g, 7.0)), g.shape, RV_VKL) is None
    assert 'не помещается' in V.holst_otkaz(V._fun_H(_povorot(g, 0.0, 0.2)), g.shape, RV_VKL)
    assert V.holst_otkaz(V._fun_H(_povorot(g, 0.0, 0.2)), g.shape, RV_VYKL) is None

    def rvanyj(P):
        P = np.asarray(P, float)
        return np.where(P[:, :1] > 400, np.nan, P)
    assert 'не переносится' in V.holst_otkaz(rvanyj, g.shape, RV_VKL)


def test_za_kraem_lista_bumaga_a_ne_belaya_zalivka():
    """серое фото листа на расширенном холсте: за краем — та же бумага (нет ступеньки, нечего принять за чернила), линия у края наружу не тянется."""
    g = np.full((600, 800), 200, np.uint8)
    cv2.line(g, (0, 300), (400, 300), 20, 5)                                       # линия упирается в левый край
    fit2 = {'gomografiya': _povorot(g, 7.0)}
    fit2['holst'] = V.holst_dlya(V.fun_fit2(fit2), g.shape, RV_VKL)
    g2, kt, _fun = V.list_po_fit2(g, fit2, RV_VKL)
    H_, W_ = g.shape
    vne = ~((kt['mapx'] >= 0) & (kt['mapx'] <= W_ - 1) & (kt['mapy'] >= 0) & (kt['mapy'] <= H_ - 1))
    assert vne.any() and int(g2[vne].min()) >= 190 and int(g2[vne].max()) <= 210
