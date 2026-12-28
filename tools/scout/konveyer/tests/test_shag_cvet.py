"""`tools/scout/konveyer/shag_cvet.py` — шаг «цвет по частям» (P0-6, р.5, ночь 11→12.12): тесты чистых функций и сквозной проход на синтетической коробке
(нужны numpy, scipy, pillow, trimesh, opencv-python-headless):  python tools/scout/konveyer/tests/test_shag_cvet.py"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_shag_cvet')
import shag_cvet as S  # noqa: E402

LAB_GREY = np.array([60.0, 0.0, 0.0])


def _lab(l, a, b):
    return np.array([l, a, b], float)


# ───────────── группы материалов ─────────────
def test_gruppy_merge_similar_split_different_and_small_zones():
    mean = [_lab(60, 10, 10), _lab(62, 11, 9), _lab(30, 0, 0), _lab(20, 0, 0), _lab(50, 5, 5)]
    names = ['seat', 'back', 'wood frame', 'leg', 'dust']
    share = [0.4, 0.3, 0.2, 0.01, 0.0001]
    g = S.gruppy_materialov(mean, share, names)
    grp = sorted(sorted(x) for x in g['группы'])
    assert [0, 1] in grp                      # сиденье и спинка одного цвета — один материал
    assert [2] in grp                         # другая текстура — отдельный
    assert [3] in grp                         # ножка — своя зона, не склеена и не выкинута
    assert 4 in g['без_сдвига']               # крошечная часть — без сдвига, причина названа
    assert 3 not in g['без_сдвига']


def test_gruppy_small_part_same_colour_not_merged():
    g = S.gruppy_materialov([_lab(60, 10, 10), _lab(60, 10, 10)], [0.5, 0.01], ['sofa body', 'handle'])
    assert sorted(sorted(x) for x in g['группы']) == [[0], [1]]


# ───────────── сдвиг и пределы ─────────────
def test_sdvig_within_limits_untouched():
    sh, fl = S.ogranichit_sdvig(_lab(70, 12, 10), _lab(66, 10, 9))
    assert fl == [] and np.allclose(sh, [4, 2, 1])


def test_sdvig_saturation_capped_at_1_5():
    m = _lab(60, 10, 0)
    sh, fl = S.ogranichit_sdvig(_lab(60, 30, 0), m)        # цель втрое насыщеннее
    assert any('насыщенность' in f for f in fl)
    assert abs(np.hypot(m[1] + sh[1], m[2] + sh[2]) - 15.0) < 0.2   # 10 × 1,5


def test_sdvig_hue_capped_at_15_degrees():
    m = _lab(60, 20, 0)
    t = _lab(60, 0, 20)                                    # поворот на 90°
    sh, fl = S.ogranichit_sdvig(t, m)
    assert any('тон' in f for f in fl)
    ab = m[1:] + sh[1:]
    ang = np.degrees(np.arctan2(ab[1], ab[0]))
    assert abs(ang - 15.0) < 0.5


def test_sdvig_neutral_model_not_hue_limited():
    sh, fl = S.ogranichit_sdvig(_lab(60, 0, 20), _lab(60, 0, 0))   # серая модель: тон не определён
    assert not any('тон' in f or 'насыщенность' in f for f in fl) and abs(sh[2] - 20) < 1e-6


def test_sdvig_lightness_capped():
    sh, fl = S.ogranichit_sdvig(_lab(95, 0, 0), _lab(45, 0, 0))
    assert sh[0] == S.DEFAULTS['dl_max_vverh'] and 'светлота' in fl
    sh, fl = S.ogranichit_sdvig(_lab(50, 0, 0), _lab(90, 0, 0))     # темнить по-прежнему не больше 16
    assert sh[0] == -S.DEFAULTS['dl_max'] and 'светлота' in fl


def test_sdvig_pochti_chernaya_seraya_dohodit_do_foto():
    sh, fl = S.ogranichit_sdvig(_lab(45, 0, 1), _lab(12, 1, 0))     # тумба 072640: генератор покрасил серое почти чёрным (15.12)
    assert abs(sh[0] - 33) < 1e-6 and 'светлота' not in fl


# ───────────── Р1: цель — светлые места самой части, а не самая светлая сторона (16.12, T-20261216-cvet-fix) ─────────────
def test_cel_iz_chastej_srednee_s_vesom_tochek():
    T, M = S.cel_iz_chastej([(_lab(30, 0, 0), _lab(20, 0, 0), 3000), (_lab(60, 10, 0), _lab(50, 10, 0), 1000)])
    assert np.allclose(T, [37.5, 2.5, 0]) and np.allclose(M, [27.5, 2.5, 0])


def test_cel_shkaf_cel_po_storone_60_a_na_chasti_32_ne_krasit():
    ust, razhod = S.cel_ustojchiva(_lab(31.9, 0, 0), _lab(60.9, 0, 0))              # шкаф 576403: цель по стороне 60,9, светлые места части на фото 31,9
    assert not ust and abs(razhod - 29.0) < 1e-6
    ust, razhod = S.cel_ustojchiva(_lab(45.3, 0, 0), _lab(47.0, 0, 0))              # обычное расхождение стороны и части — красим
    assert ust and razhod < S.DEFAULTS['cel_razhod']


# ───────────── Р2: материал делится по цвету фото ─────────────
def test_razdelit_po_foto_polki_svetlee_ramy():
    share = {0: 0.78, 1: 0.05, 2: 0.06, 3: 0.05, 4: 0.06}
    g = S.razdelit_po_foto([0, 1, 2, 3, 4], {0: 59.2, 1: 66.2, 2: 73.1, 3: 75.3}, share)            # стеллаж 376658: рама 59, полки 73–76 (часть 4 не видна)
    assert g == [[0, 1, 4], [2, 3]]
    assert S.razdelit_po_foto([0, 1], {0: 50.0, 1: 57.5}, {0: 0.5, 1: 0.5}) == [[0, 1]]            # разброс в пределах 8 L — один сдвиг, как прежде
    assert S.razdelit_po_foto([0, 1], {0: 40.2}, {0: 0.5, 1: 0.5}) == [[0, 1]]                      # измерена одна часть — делить не по чему


def _foto_iz(glb, d):
    import color_fidelity as CF
    from PIL import Image
    j, binc, ii, tex, V, F, uvc = CF.load_glb(glb)
    img, msk = CF.render_flat(V, F, CF.face_colors(tex, uvc), 30.0, 8.0, 384)
    out = os.path.join(d, 'foto.rgba.png')
    Image.fromarray(np.dstack([img, (msk * 255).astype(np.uint8)]), 'RGBA').save(out)
    return out


def test_e2e_chasti_raznogo_cveta_na_foto_dayut_svoi_sdvigi():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        istina = os.path.join(d, 'true.glb')
        _dve_chasti(istina, (170, 170, 170), (95, 95, 95), d)                      # на фото сиденье светлое, основание тёмное
        foto = _foto_iz(istina, d)
        glb = os.path.join(d, 'forma.glb')
        ch = _dve_chasti(glb, (125, 125, 125), (125, 125, 125), d)                 # генератор покрасил обе части одинаково — одна текстура, один материал
        rep = S.vypolnit(glb, foto, os.path.join(d, 'cvet.glb'), chasti=ch, pcc=False, tur=_tur())
        sd = {m['части'][0]: m['сдвиг'][0] for m in rep['материалы'] if m.get('сдвиг')}
        assert sd['Seat'] > 10 and sd['Base'] < -8, rep['материалы']              # один общий сдвиг красил бы основание светлее фото
        assert all(p['статус'] == 'ok' for p in rep['части']), rep['части']
        assert rep['статус'] == S.PROSHLA, rep['причина']


# ───────────── защита мерки: тонкая часть при плохом совмещении силуэтов (Элиза-1, Z32 18.12) ─────────────
def _kadr(iou, vsego, uceleli):
    """Часть 3 занимает `vsego` пикселей силуэта; общий силуэт фото∩модели (после срезки края) закрывает из них `uceleli`."""
    n = 40000
    ids = np.full((200, 200), -1)
    ids.ravel()[:vsego] = 3
    pm = np.zeros((200, 200), bool)
    pm.ravel()[vsego - uceleli:] = True                  # фото не покрывает первые пиксели части (сдвиг силуэта)
    return {'iou': iou, 'ids': ids, 'msk': np.ones((200, 200), bool), 'pm': pm}, n


def test_tonkaya_ne_sovmeshchena_tolko_tonkaya_i_tolko_pri_plohom_iou():
    if not _have_geo():
        return
    R, P = {'iou_min': 0.85, 'edge_px': 0}, S.DEFAULTS
    tonkaya, _ = _kadr(0.818, 7000, 1000)                # основание Элизы-1: 7398 пикселей, уцелело 1061 (0,14)
    krupnaya, _ = _kadr(0.818, 7000, 6000)               # обивка: уцелело 0,86
    assert S.tonkaya_ne_sovmeshchena(tonkaya, 3, R, P)
    assert not S.tonkaya_ne_sovmeshchena(dict(tonkaya, iou=0.90), 3, R, P)    # совмещение хорошее — меряем как раньше
    assert not S.tonkaya_ne_sovmeshchena(krupnaya, 3, R, P)                   # крупная часть — меряем и при IoU 0,82
    assert not S.tonkaya_ne_sovmeshchena({'ids': np.zeros(4, int), 'msk': np.ones(4, bool)}, 0, R, P)   # кадр без iou — как раньше


def test_e2e_plohoj_iou_tonkaya_chast_ne_provereno_a_ne_ne_ok():
    if not _have_geo():
        return
    import color_fidelity as CF
    with remlab_tmp.tmpdir('cvet-') as d:
        istina = os.path.join(d, 'true.glb')
        _dve_chasti(istina, (170, 170, 170), (95, 95, 95), d)
        foto = _foto_iz(istina, d)
        glb = os.path.join(d, 'forma.glb')
        ch = _dve_chasti(glb, (125, 125, 125), (125, 125, 125), d)
        kontrol = S.vypolnit(glb, foto, os.path.join(d, 'k.glb'), chasti=ch, pcc=False, tur=_tur())
        assert all(p['статус'] == 'ok' for p in kontrol['части']), kontrol['части']          # контроль: IoU хороший → меряется, как раньше
        iou0 = CF.iou
        CF.iou = lambda *_a, **_k: 0.70
        try:
            rep = S.vypolnit(glb, foto, os.path.join(d, 'c.glb'), chasti=ch, pcc=False, tur=_tur(), P={'tonkaya_vyzhivanie': 1.1})   # обе части «тонкие» по порогу
        finally:
            CF.iou = iou0
        assert all(p['статус'] == 'ne_provereno' and 'силуэт' in p['почему'] for p in rep['части']), rep['части']
        assert rep['статус'] != S.PROSHLA


# ───────────── Р3: второй проход по свету тура ─────────────
def _tur_rep(*dl, tochek=1000):
    return {i: {'статус': 'ok' if d >= -5 else 'ne_ok', 'ΔL': d, 'точек': tochek} for i, d in enumerate(dl)}


def test_popravka_tura_dobavlyaet_nedostachu_ne_svetlee_foto():
    assert S.popravka_tura([([0, 1], 0.0)], _tur_rep(-11.0, -9.0), {}) == {0: 10.0}                      # недостача по весу точек
    assert S.popravka_tura([([0, 1], 0.0)], _tur_rep(-11.0, -1.0), {}) == {0: 4.0}                       # вес −6, но вторая часть и так почти фото: она не станет светлее фото больше чем на 3 L (3 − (−1) = 4)
    assert S.popravka_tura([([0], 0.0)], _tur_rep(-1.5), {}) == {}                                       # в допуске — не трогаем
    assert S.popravka_tura([([0], 0.0)], _tur_rep(+4.0), {}) == {}                                       # светлее фото — не темним и не светлим


def test_popravka_tura_ne_vyhodit_za_predel_sdviga_vverh():
    assert S.popravka_tura([([0], 35.0)], _tur_rep(-11.0), {}) == {0: 5.0}                              # 40 − 35
    assert S.popravka_tura([([0], 40.0)], _tur_rep(-11.0), {}) == {}                                     # предел исчерпан
    assert S.popravka_tura([([0], 20.0)], _tur_rep(-11.0), {0: 9.0}) == {0: 11.0}                       # второй проход: уже добавлено 9, предел 40 − 29 = 11


def test_e2e_svet_tura_otnimaet_7_L_vtoroj_prohod_vozvrashchaet_v_vorota():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((170, 115, 90), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))
        z = []
        rep = S.vypolnit(glb, foto, os.path.join(d, 'cvet.glb'), pcc=False, tur=_tur(0.85, z))      # свет тура темнит на ≈7 L: после первого сдвига ворота не проходятся
        p = rep['части'][0]
        assert rep['материалы'][0].get('поправка_тура_L', 0) > 3 and len(z) >= 2, (rep['материалы'], len(z))
        assert -5.0 <= p['ΔL'] <= S.DEFAULTS['tur_sverhu'] and p['ΔE'] <= 5.0 and rep['статус'] == S.PROSHLA, (p, rep['причина'])
        assert rep['числа']['schetchik_cvet']['popravka_tura_materialov'] == 1


# ───────────── Р4: часть без видимых точек берёт сдвиг соседа по текстуре ─────────────
def test_sosed_po_teksture_noga_beret_sdvig_materiala_s_toj_zhe_tekstury():
    i, de = S.sosed_po_teksture(_lab(30, 2, 2), [_lab(70, 0, 0), _lab(33, 1, 3)])               # Leg шкафа 576403: текстура ближе ко второму материалу
    assert i == 1 and de < 5
    i, de = S.sosed_po_teksture(_lab(30, 2, 2), [_lab(70, 0, 0), _lab(90, 0, 0)])               # похожей текстуры нет — цвет генератора как был
    assert i is None and de > S.DEFAULTS['sosed_de']
    assert S.sosed_po_teksture(_lab(30, 0, 0), []) == (None, float('inf'))


# ───────────── A3: блики и фон не попадают в «светлые места» тёмной и тонкой части ─────────────
def _rgb_tyomnoj_s_fonom(dolya_fona, temnyj=(40, 30, 25), fon=(235, 235, 235), n=400):
    shum = np.random.RandomState(0).randint(-6, 7, (n, 1))        # тёмная часть не однотонна: иначе перцентильное окно вырождается
    rgb = np.clip(np.array(temnyj, int) + shum, 0, 254).astype(np.uint8)
    rgb[: int(n * dolya_fona)] = fon                       # блик или фон за тонким краем
    return rgb


def test_svetlye_blik_na_tyomnoj_chasti_ne_beryotsya_859672_559221_416345():
    R = {'clip_max': 255}
    for dolya in (0.12, 0.3, 0.35):                        # блик 12 % площади (старое тоже тёмное), тонкая ножка 30 % фона, подлокотник 35 % — старое берёт фон
        rgb = _rgb_tyomnoj_s_fonom(dolya)
        staroe, _ = S._svetlye(rgb, R, S.DEFAULTS['win'])
        novoe, _ = S._svetlye(rgb, R, S.DEFAULTS['win'], S.DEFAULTS['blik_dl'])
        assert novoe[0] < 25 and (staroe[0] > 25 if dolya >= 0.3 else True), (dolya, staroe, novoe)   # светлые места тёмной части — тёмные, не фон


def test_svetlye_svetlaya_chast_i_polovina_svetlogo_ne_menyayutsya():
    R = {'clip_max': 255}
    svetlaya = np.tile(np.array([200, 190, 180], np.uint8), (400, 1))
    assert np.allclose(S._svetlye(svetlaya, R, S.DEFAULTS['win'])[0], S._svetlye(svetlaya, R, S.DEFAULTS['win'], S.DEFAULTS['blik_dl'])[0])
    polovina = _rgb_tyomnoj_s_fonom(0.5)                   # половина светлого — не блик, а цвет части: не выбрасываем
    assert np.allclose(S._svetlye(polovina, R, S.DEFAULTS['win'])[0], S._svetlye(polovina, R, S.DEFAULTS['win'], S.DEFAULTS['blik_dl'])[0])


# ───────────── A2: после покраски часть не дальше от фото, чем была ─────────────
def _r(foto, model):
    return {'статус': 'ok', 'фото_Lab': list(foto), 'модель_Lab': list(model), 'ΔL': model[0] - foto[0], 'ΔE': 0.0, 'точек': 500}


def test_zashchita_belaya_podushka_187309_ne_temneet_ot_obshchego_sdviga():
    pre, posle = {0: _r((92, 0, 2), (90, 0, 2))}, {0: _r((92, 0, 2), (82, 0, 2))}      # белая подушка потемнела с 2 до 10 L от фото
    assert list(S.zashchita_posle(pre, posle)) == [0] and S.zashchita_posle(pre, posle)[0].startswith('белое')
    assert S.zashchita_posle(pre, {0: _r((92, 0, 2), (91, 0, 2))}) == {}               # приблизилась — не трогаем


def test_zashchita_chyornoe_kreslo_064794_ne_svetleet_a_cvet_ne_ushyol_ot_foto():
    pre, posle = {0: _r((12, 0, 0), (14, 0, 0))}, {0: _r((12, 0, 0), (21, 0, 0))}      # чёрное кресло посветлело с 2 до 9 L от фото
    assert S.zashchita_posle(pre, posle)[0].startswith('чёрное')
    # цветность у чёрного шум: ΔE растёт, светлота та же — не защита
    assert S.zashchita_posle(pre, {0: _r((12, 0, 0), (14, 6, 5))}) == {}


def test_zashchita_stol_416345_obychnaya_chast_po_delta_e_i_vtoraya_chast_ne_meshaet():
    pre = {0: _r((55, 2, 8), (40, 2, 8)), 1: _r((55, 2, 8), (50, 2, 8))}
    posle = {0: _r((55, 2, 8), (53, 2, 8)), 1: _r((55, 2, 8), (44, 6, 14))}            # одна часть вернулась к фото, другая ушла: 5 → 12.5 ΔE
    r = S.zashchita_posle(pre, posle)
    assert list(r) == [1] and r[1].startswith('цвет'), r
    assert S.zashchita_posle(pre, {0: _r((55, 2, 8), (40.5, 2, 8)), 1: pre[1]}) == {}  # +0.5 в допуске 2


# ───────────── светлая ткань: решает глаз, не брак ─────────────
def _tk(imya='Backrest', foto=87.0, dl=-9.4, de=9.4, st='ne_ok', dolya=0.3):
    return {'имя': imya, 'статус': st, 'ΔL': dl, 'ΔE': de, 'фото_Lab': [foto, 1.0, 4.0], 'доля': dolya}


def test_svetlaya_tkan_temnee_glazom():
    assert S.reshaet_glaz([_tk(), _tk('Base', 84.0, -6.9, 6.9, dolya=0.6)], 'диван', {}).startswith('глазом: светлая ткань')


def test_svetlaya_tkan_ostaetsya_brakom():
    assert S.reshaet_glaz([_tk()], 'стол детский', {}) == ''                     # не мягкая мебель
    assert S.reshaet_glaz([_tk(foto=45.0)], 'диван', {}) == ''                   # тёмная обивка
    assert S.reshaet_glaz([_tk(dl=-28.0, de=28.1)], 'диван', {}) == ''           # почернела
    assert S.reshaet_glaz([_tk(dl=10.9, de=11.2)], 'диван', {}) == ''            # светлее фото
    assert S.reshaet_glaz([_tk(dl=-6.0, de=14.0)], 'диван', {}) == ''            # другой тон
    assert S.reshaet_glaz([_tk(), _tk('Leg', 60.0, -9.0, 9.0)], 'диван', {}) == ''
    assert S.reshaet_glaz([_tk()], 'диван', {'paint_color_check': 'брак'}) == ''
    assert S.reshaet_glaz([_tk()], 'диван', {'paint_color_check': {'итог': 'брак'}}) == ''


def test_svetlaya_tkan_tolko_nalezla_kraska():
    ok = _tk(dl=-1.0, de=2.0, st='ok')
    assert 'ворсе' in S.reshaet_glaz([ok], 'диван', {'nalezanie': 0.163})
    assert S.reshaet_glaz([ok], 'диван', {'nalezanie': 0.0}) == ''
    assert S.reshaet_glaz([_tk(foto=40.0, dl=-1.0, de=2.0, st='ok')], 'диван', {'nalezanie': 0.163}) == ''
    assert S.NZ_POROG == S.NZ.POROG


def test_posle_vorot_stavit_polosu_glazom(monkeypatch):
    from tools.scout.konveyer import kontrakt as K, pyatna as PY
    monkeypatch.setattr(PY, 'vorota', lambda r: r)
    r = S._posle_vorot(K.Rezultat(status='ne_proshla', prichina='брак: цвет', chisla={}), [_tk()], 'диван')
    assert r.chisla['polosa'] == 'glazom' and K.na_proverke({'status': r.status, 'chisla': r.chisla}) and r.prichina.startswith('глазом:')

    def krap(r):
        r.prichina += '; брак: пятна'
        return r

    monkeypatch.setattr(PY, 'vorota', krap)
    r = S._posle_vorot(K.Rezultat(status='ne_proshla', prichina='брак: цвет', chisla={}), [_tk()], 'диван')
    assert 'polosa' not in r.chisla


# ───────────── мерка по части ─────────────
def test_merka_thresholds():
    assert S.merka_chasti(_lab(60, 0, 0), _lab(56, 0, 0))['ok']           # ΔL −4, ΔE 4 — в мерке
    assert not S.merka_chasti(_lab(60, 0, 0), _lab(54, 0, 0))['ok']       # ΔL −6 — темнее порога
    assert S.merka_chasti(_lab(60, 0, 0), _lab(63, 0, 0))['ok']           # светлее на 3 — можно
    assert not S.merka_chasti(_lab(60, 0, 0), _lab(60, 4, 4))['ok']       # ΔE 5,66 > 5
    assert S.merka_chasti(_lab(60, 0, 0), _lab(60, 3, 4))['ok']           # ровно 5


# ───────────── статус шага ─────────────
def _part(st, nm='p', dl=0.0, de=0.0):
    return {'статус': st, 'имя': nm, 'ΔL': dl, 'ΔE': de}


def test_itog_all_ok_is_proshla():
    st, why, n = S.itog_shaga({0: _part('ok'), 1: _part('ok')}, {0: 0.6, 1: 0.4}, {'итог': 'проходит'})
    assert st == S.PROSHLA and why == '' and n['покрытие'] == 1.0


def test_itog_one_bad_part_is_ne_proshla_with_name():
    st, why, _ = S.itog_shaga({0: _part('ok'), 1: _part('ne_ok', 'shelf', -9.0, 12.0)}, {0: 0.6, 1: 0.4})
    assert st == S.NE_PROSHLA and 'shelf' in why and '12.0' in why


def test_itog_pcc_brak_is_ne_proshla_even_if_parts_ok():
    pcc = {'итог': 'брак', 'причины': [{'проверка': 'color_excess', 'причина': 'серое непокрашенное место'}]}
    st, why, _ = S.itog_shaga({0: _part('ok')}, {0: 1.0}, pcc)
    assert st == S.NE_PROSHLA and 'серое непокрашенное' in why


def test_itog_unmeasured_is_never_proshla():
    st, _w, n = S.itog_shaga({0: _part('ne_provereno'), 1: _part('ne_provereno')}, {0: 0.5, 1: 0.5})
    assert st == S.NE_PROVERENO and n['измерено_частей'] == 0
    st2, _w2, n2 = S.itog_shaga({0: _part('ok'), 1: _part('ne_provereno')}, {0: 0.3, 1: 0.7})      # измерено 30 % < 50 %
    assert st2 == S.NE_PROVERENO and n2['покрытие'] == 0.3


def test_itog_cover_min_085_unmeasured_over_15_percent_is_not_proshla():
    ne_izm = {0: _part('ok'), 1: _part('ne_provereno')}
    st, _w, n = S.itog_shaga(ne_izm, {0: 0.7, 1: 0.3})          # Блест/Висмар-3: 16–34 % не измерено — раньше «прошла»
    assert st == S.NE_PROVERENO and n['покрытие'] == 0.7
    st, _w, n = S.itog_shaga(ne_izm, {0: 0.84, 1: 0.16})
    assert st == S.NE_PROVERENO
    st, _w, n = S.itog_shaga(ne_izm, {0: 0.9, 1: 0.1})
    assert st == S.PROSHLA and n['покрытие'] == 0.9


def test_itog_tiny_unmeasured_part_does_not_block():
    st, _w, _n = S.itog_shaga({0: _part('ok'), 1: _part('ne_provereno')}, {0: 0.995, 1: 0.005})
    assert st == S.PROSHLA


def test_itog_pcc_not_measured_does_not_fail():
    st, _w, n = S.itog_shaga({0: _part('ok')}, {0: 1.0}, {'итог': 'не измерено', 'ошибка': 'нет фото'})
    assert st == S.PROSHLA and n['paint_color_check'] == 'не измерено'




# ───────────── сквозной проход на синтетической коробке ─────────────
def _have_geo():
    try:
        import cv2  # noqa: F401
        import trimesh  # noqa: F401
        from scipy import ndimage  # noqa: F401
        return True
    except ImportError:
        return False


def _box_glb(path, rgb):
    import trimesh
    from PIL import Image
    b = trimesh.creation.box(extents=(1.0, 0.6, 0.5))
    verts = b.vertices[b.faces].reshape(-1, 3)
    faces = np.arange(len(verts)).reshape(-1, 3)
    uv = (verts[:, :2] - verts[:, :2].min(0)) / np.ptp(verts[:, :2], axis=0)
    m = trimesh.Trimesh(verts, faces, visual=trimesh.visual.TextureVisuals(uv=uv, image=Image.new('RGB', (64, 64), tuple(rgb))), process=False)
    m.export(path)


def _dve_chasti(path, rgb_a, rgb_b, d=None):
    """Скамья из двух брусков (части «Seat» слева и «Base» справа) с разной краской по частям и одной общей текстурой-раскладкой. → chasti для vypolnit (метки граней, имена)."""
    import json
    import trimesh
    from PIL import Image
    verts, faces, uv, lab = [], [], [], []
    for k, (cx, u0) in enumerate(((-0.25, 0.02), (0.25, 0.52))):
        b = trimesh.creation.box(extents=(0.5, 0.6, 0.5))
        v = b.vertices[b.faces].reshape(-1, 3) + np.array([cx, 0, 0])
        rel = (v[:, :2] - v[:, :2].min(0)) / np.maximum(np.ptp(v[:, :2], axis=0), 1e-9)
        uv.append(np.stack([u0 + 0.46 * rel[:, 0], rel[:, 1]], 1))
        verts.append(v)
        lab += [k] * len(b.faces)
    verts = np.concatenate(verts)
    faces = np.arange(len(verts)).reshape(-1, 3)
    img = np.zeros((64, 64, 3), np.uint8)
    img[:, :32], img[:, 32:] = rgb_a, rgb_b
    m = trimesh.Trimesh(verts, faces, visual=trimesh.visual.TextureVisuals(uv=np.concatenate(uv), image=Image.fromarray(img)), process=False)
    m.export(path)
    d = d or os.path.dirname(path)
    np.save(os.path.join(d, 'faces.npy'), np.array(lab))
    json.dump({'0': 'Seat', '1': 'Base'}, open(os.path.join(d, 'names.json'), 'w'))
    return {'mesh': path, 'faces': os.path.join(d, 'faces.npy'), 'names': os.path.join(d, 'names.json')}


def _photo_of(true_rgb, d):
    import color_fidelity as CF
    from PIL import Image
    p = os.path.join(d, 'true.glb')
    _box_glb(p, true_rgb)
    j, binc, ii, tex, V, F, uvc = CF.load_glb(p)
    img, msk = CF.render_flat(V, F, CF.face_colors(tex, uvc), 30.0, 8.0, 384)
    rgba = np.dstack([img, (msk * 255).astype(np.uint8)])
    out = os.path.join(d, 'foto.rgba.png')
    Image.fromarray(rgba, 'RGBA').save(out)
    return out


def _tur(k=1.0, zhurnal=None):
    """Подмена кадров тура: кадр без света, умноженный на k (k < 1 — «свет тура темнит»). Chromium в тестах не нужен."""
    def f(glb, views, rx, px):
        import color_fidelity as CF
        _j, _b, _ii, tex, V, F, uvc = CF.load_glb(glb)
        col = CF.face_colors(tex, uvc)
        if zhurnal is not None:
            zhurnal.append((glb, len(views), px))
        return [(CF.render_flat(V, F, col, yaw, el, px)[0] * k).astype(np.uint8) for _f, yaw, el in views]
    return f


# ───────────── ворота: мерка при свете тура ─────────────
def test_itog_tura_brak_nazyvaet_cvet_i_daet_hudshie_chisla():
    st, why, n = S.itog_shaga_tura({0: _part('ok', 'seat', -1.0, 2.0), 1: _part('ne_ok', 'shelf', -17.8, 18.5)}, '', {0: 0.6, 1: 0.4})
    assert st == S.NE_PROSHLA and why.startswith('брак: цвет') and 'shelf' in why
    assert n['ΔL_тур_худшая'] == -17.8 and n['ΔE_тур_худшая'] == 18.5 and n['свет_тура'] == 'измерен'


def test_itog_tura_bez_kadra_status_po_merke_bez_sveta():
    ok, plohaya = {0: _part('ok', 'seat', -1.0, 2.0)}, {0: _part('ne_ok', 'seat', -9.0, 9.5)}
    st, why, n = S.itog_shaga_tura(None, 'RuntimeError: нет chromium', {0: 1.0}, bez_sveta=ok)
    assert st == S.PROSHLA and why == 'цвет при свете тура не измерен: RuntimeError: нет chromium'
    assert n['свет_тура'] == 'не измерен' and n['пометка'] == why and 'ΔE_тур_худшая' not in n
    st2, why2, _ = S.itog_shaga_tura(None, 'x', {0: 1.0}, bez_sveta=plohaya)
    assert st2 == S.NE_PROSHLA and why2.startswith('брак: цвет') and why2.endswith('не измерен: x')
    st3, why3, _ = S.itog_shaga_tura(None, 'x', {0: 1.0}, {'итог': 'брак', 'причины': ['серое место']}, bez_sveta=ok)
    assert st3 == S.NE_PROSHLA and why3.startswith('брак: цвет')            # чужой цвет виден и без кадра тура
    st4, why4, _ = S.itog_shaga_tura(None, 'x', {0: 1.0})                   # не измерено вообще ничего
    assert st4 == S.NE_PROVERENO and 'не измерен: x' in why4


def test_e2e_tour_light_darker_is_brak_but_file_goes_on():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((170, 115, 90), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))
        out = os.path.join(d, 'cvet.glb')
        z = []
        rep = S.vypolnit(glb, foto, out, pcc=False, tur=_tur(0.3, z))
        assert z and all(x == (out, 2, 384) for x in z)                      # кадры тура (ракурс фото и перёд) сняты с ВЫХОДНОГО файла (по одному разу на проход Р3)
        ris = rep['числа']['risunok']                                        # наблюдение «рисунок»: посчитано и на однотонном товаре мало
        assert ris['iou'] >= 0.85 and ris['rasklad'] < 10, ris
        assert rep['статус'] == S.NE_PROSHLA and rep['причина'].startswith('брак: цвет'), (rep['статус'], rep['причина'])
        assert rep["части"][0]["ΔL"] < -5 and rep["части"][0]["статус"] == "ne_ok"   # свет тура темнит так, что двух проходов Р3 мало (поправка не больше 20 L за проход)
        assert os.path.getsize(out) > 0


def test_tour_frame_failed_file_goes_on_with_note():
    import kontrakt as K
    if not _have_geo():
        return

    def slom(*_a):
        raise RuntimeError('нет playwright')
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((170, 115, 90), d)
        t = K.Tovar('99272:10883900372479286161', d, {})
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))
        t.fayly = {'glb_forma': glb, 'rgba': foto}
        pcc, S._pcc_na_foto = S._pcc_na_foto, lambda *_a, **_k: None                 # «чужой цвет» — отдельные ворота, здесь проверяем только сбой кадра
        try:
            r = S.run(t, K.Kontekst(papka_progona=d, dop={'kadry_tura': slom}))
        finally:
            S._pcc_na_foto = pcc
        assert r.status == 'proshla' and 'не измерен' in r.prichina and 'playwright' in r.prichina, (r.status, r.prichina)
        assert os.path.getsize(r.vyhod['glb_cvet']) > 0 and r.chisla['svet_tura'] == 'ne_provereno' and r.chisla['свет_тура'] == 'не измерен'


def test_kadry_tura_svet_sayta_i_kamera_kak_u_mercki():
    if not _have_geo():
        return
    from PIL import Image
    sys.path.append(os.path.join(HERE, '..', '..', '..', 'assets'))
    import color_fidelity as CF
    import sides_sheet as SS
    vidano = {}

    def batch(items, out, rules=None, light=None, keep_work=False, **_k):
        vidano.update(rules=rules, light=light, items=items)
        os.makedirs(os.path.join(out, '_work', 'm'))
        for i in range(len(rules['views'])):
            Image.new('RGB', (rules['size'], rules['size']), 'white').save(os.path.join(out, '_work', 'm', f'{i}.png'))
        return {'m': {'ok': True}}
    with remlab_tmp.tmpdir('cvet-') as d:
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))
        staryj, SS.batch = SS.batch, batch
        try:
            kadry = S.kadry_tura(glb, [('f.png', 30, 8), ('g.png', 180, 0)], 0.0, 384)
            try:
                S.kadry_tura(glb, [('f.png', 30, 8)], 7.0, 384)
                raise AssertionError('наклон rx должен давать отказ')
            except ValueError as e:
                assert 'rx' in str(e)
        finally:
            SS.batch = staryj
    r = vidano['rules']
    assert len(kadry) == 2 and kadry[0].shape == (384, 384, 3) and vidano['light'] == 'site'
    assert r['site']['fov'] == CF.FOV_DEG and r['site']['distance_k'] == 1.0 and r['radius'] == '98%'
    assert r['site']['light'] == SS.load_rules()['site']['light']                       # свет не меняем: 0,9 как у тура
    assert [(v['dtheta'], v['elev']) for v in r['views']] == [(30, 8), (180, 0)] and vidano['items'][0]['az'] == 0.0


def test_e2e_box_colour_fixed_is_proshla():
    if not _have_geo():
        print('  (нет cv2/trimesh — пропуск)')
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((170, 115, 90), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))                      # модель чуть темнее и тусклее фото
        out = os.path.join(d, 'cvet.glb')
        rep = S.vypolnit(glb, foto, out, pcc=False, tur=_tur())
        assert os.path.exists(out) and os.path.getsize(out) > 0
        assert rep['статус'] == S.PROSHLA, rep['причина']
        p = rep['части'][0]
        assert p['статус'] == 'ok' and p['ΔE'] <= 5.0 and p['ΔL'] >= -5.0
        assert rep['материалы'][0]['сдвиг'] is not None
        assert rep['svet_tura'] == 'izmereno' and rep['числа']['ΔE_тур_худшая'] <= 5.0
        assert os.path.getsize(glb) > 0                    # исходный файл формы на месте


def test_e2e_box_colour_out_of_reach_is_ne_proshla():
    if not _have_geo():
        print('  (нет cv2/trimesh — пропуск)')
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((200, 40, 40), d)                 # красная по фото
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (128, 128, 128))                     # серая модель: за предел сдвига a*b*
        rep = S.vypolnit(glb, foto, os.path.join(d, 'cvet.glb'), pcc=False, tur=_tur())
        assert rep['статус'] == S.NE_PROSHLA, (rep['статус'], rep['причина'])
        assert rep['части'][0]['статус'] == 'ne_ok' and rep['части'][0]['ΔE'] > 5.0


def test_e2e_already_in_merka_is_not_shifted():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((150, 100, 80), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))                      # модель совпадает с фото: сдвига быть не должно
        rep = S.vypolnit(glb, foto, os.path.join(d, 'cvet.glb'), pcc=False, tur=_tur())
        assert rep['материалы'][0]['сдвиг'] == [0.0, 0.0, 0.0] and 'уже в мерке' in rep['материалы'][0]['почему']
        assert rep['статус'] == S.PROSHLA, (rep['статус'], rep['причина'])


def test_e2e_original_glb_bytes_untouched():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((170, 115, 90), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))
        before = open(glb, 'rb').read()
        S.vypolnit(glb, foto, os.path.join(d, 'cvet.glb'), pcc=False, tur=_tur())
        assert open(glb, 'rb').read() == before


# ───────────── шаг по договору kontrakt.py ─────────────
def _tovar(d, **fayly):
    import kontrakt as K
    return K.Tovar(nomer='112923:123456', papka=d, fayly=fayly)


def _kont(d):
    import kontrakt as K
    return K.Kontekst(papka_progona=d, dop={'kadry_tura': _tur()})


def test_run_without_input_is_ne_provereno_no_files():
    with remlab_tmp.tmpdir('cvet-') as d:
        r = S.run(_tovar(d), _kont(d))
    assert r.status == 'ne_provereno' and 'нет файла' in r.prichina and r.vyhod == {}
    r.proverit()


def test_run_bad_input_is_ne_provereno_not_crash():
    with remlab_tmp.tmpdir('cvet-') as d:
        bad = os.path.join(d, 'x.glb')
        open(bad, 'wb').write(b'not a glb')
        r = S.run(_tovar(d, glb_forma=bad, rgba=bad), _kont(d))
    assert r.status == 'ne_provereno' and 'сбой шага цвета' in r.prichina and r.vyhod == {}


def test_run_packed_input_is_ne_provereno_with_reason_not_indexerror():
    import json
    import struct
    with remlab_tmp.tmpdir('cvet-') as d:
        js = json.dumps({'asset': {'version': '2.0'}, 'extensionsUsed': ['EXT_meshopt_compression', 'KHR_mesh_quantization']}).encode()
        js += b' ' * ((4 - len(js) % 4) % 4)
        packed = os.path.join(d, 'packed.glb')
        open(packed, 'wb').write(b'glTF' + struct.pack('<III', 2, 20 + len(js), len(js)) + b'JSON' + js)
        r = S.run(_tovar(d, glb_forma=packed, rgba=packed), _kont(d))
    assert r.status == 'ne_provereno' and 'вход сжат' in r.prichina and 'meshopt' in r.prichina and r.vyhod == {}
    r.proverit()


def test_run_contract_proshla_and_ne_proshla():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((170, 115, 90), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))
        pap = os.path.join(d, 'tovar')
        os.makedirs(pap)
        r = S.run(_tovar(pap, glb_forma=glb, rgba=foto), _kont(d))
        assert r.status in ('proshla', 'ne_proshla', 'ne_provereno'), r.status
        r.proverit()                                       # договор: причина у не-proshla, файлы только у не-ne_provereno
        if r.status != 'ne_provereno':
            assert os.path.isfile(r.vyhod['glb_cvet'])
        assert os.path.isfile(os.path.join(pap, 'cvet-otchet.json'))
        assert 'части' in r.chisla and r.chisla['svet_tura'] == 'izmereno' and 'ΔE_тур_худшая' in r.chisla


def test_run_tolko_po_chastyam_bez_metok_ne_pravit_cvet():
    with remlab_tmp.tmpdir('cvet-') as d:
        bad = os.path.join(d, 'x.glb')
        open(bad, 'wb').write(b'not a glb')                # до чтения модели дело не доходит
        kont = _kont(d)
        kont.dop = {'cvet_tolko_po_chastyam': True}
        r = S.run(_tovar(d, glb_forma=bad, rgba=bad), kont)
    assert r.status == 'ne_provereno' and 'только по частям' in r.prichina and r.vyhod == {}
    r.proverit()


def test_run_ne_proshla_returns_file_and_reason():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((200, 40, 40), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (128, 128, 128))
        pap = os.path.join(d, 'tovar')
        os.makedirs(pap)
        r = S.run(_tovar(pap, glb_forma=glb, rgba=foto), _kont(d))
        assert r.status == 'ne_proshla' and r.prichina.startswith('брак: цвет') and os.path.isfile(r.vyhod['glb_cvet'])
        r.proverit()


# ───────────── ракурс фото от переда постановки и свет с камеры (совет 324) ─────────────
def _komod_i_foto(d, yaw_foto, vystup=False):
    """Коробка (с выступом — несимметричная) с ровной краской и фото с ракурса `yaw_foto`. → (glb, фото)."""
    import color_fidelity as CF
    import trimesh
    from PIL import Image
    from trimesh.visual import TextureVisuals
    m = trimesh.creation.box(extents=(1.0, 0.5, 0.4))
    if vystup:
        b = trimesh.creation.box(extents=(0.3, 0.6, 0.3))
        b.apply_translation((0.55, 0.45, 0.05))
        m = trimesh.util.concatenate([m, b])
    verts = m.vertices[m.faces].reshape(-1, 3)
    faces = np.arange(len(verts)).reshape(-1, 3)
    uv = (verts[:, :2] - verts[:, :2].min(0)) / np.ptp(verts[:, :2], axis=0)
    glb = os.path.join(d, 'm.glb')
    trimesh.Trimesh(verts, faces, visual=TextureVisuals(uv=uv, image=Image.new('RGB', (64, 64), (170, 115, 90))), process=False).export(glb)
    _j, _b, _ii, tex, V, F, uvc = CF.load_glb(glb)
    img, msk = CF.render_flat(V, F, CF.face_colors(tex, uvc), float(yaw_foto), 8.0, 384)
    foto = os.path.join(d, 'foto.rgba.png')
    Image.fromarray(np.dstack([img, (msk * 255).astype(np.uint8)]), 'RGBA').save(foto)
    return glb, foto


def _rakurs(glb, foto, yaw):
    import color_fidelity as CF
    _j, _b, _ii, tex, V, F, uvc = CF.load_glb(glb)
    prgb, pmask = CF.load_photo(foto)
    return S.rakurs_ot_pereda(V, F, CF.face_colors(tex, uvc), prgb, pmask, yaw, 8.0)


def test_rakurs_so_spiny_pri_tom_zhe_siluete_schitaetsya_ot_pereda():
    """Комод к3 ночи 13.12: камеру по силуэту −10 разворот по цвету увёл на 170 (в тень) — ΔE 19 вместо 6. Теперь 170 → −10, цвет не спрашиваем."""
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        glb, foto = _komod_i_foto(d, -10)
        for bylo in (170, -10, 350):
            y, otkaz, zap = _rakurs(glb, foto, bylo)
            assert round(y) == -10 and otkaz == '', (bylo, y, otkaz, zap)


def test_rakurs_sboku_ne_meryaetsya():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        glb, foto = _komod_i_foto(d, 75)
        _y, otkaz, _z = _rakurs(glb, foto, 75)
        assert otkaz.startswith('ракурс фото не с перёда'), otkaz
        rep = S.vypolnit(glb, foto, os.path.join(d, 'cvet.glb'), pcc=False, views=None, tur=_tur())
        assert rep['статус'] == S.NE_PROVERENO or abs(rep['камера'][0]['yaw']) <= S.DEFAULTS['yaw_predel'], rep['камера']


def test_rakurs_siluet_podhodit_tolko_so_spiny():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        glb, foto = _komod_i_foto(d, 180, vystup=True)
        _y, otkaz, zap = _rakurs(glb, foto, 180)
        assert 'только со спины' in otkaz, (otkaz, zap)


def test_merka_tura_po_peredu_postanovki():
    """Свет тура на ракурсе фото другой, чем спереди: ворота меряют перёд — так покупатель открывает тур (совет 324)."""
    if not _have_geo():
        return

    def tur(k_rakurs, k_pered):
        def f(glb, views, rx, px):
            return [(img * (k_pered if abs(yaw) < 1e-6 else k_rakurs)).astype(np.uint8) for img, (_f, yaw, _el) in zip(_tur()(glb, views, rx, px), views)]
        return f
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((170, 115, 90), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (170, 115, 90))
        temnyj_rakurs = S.vypolnit(glb, foto, os.path.join(d, 'a.glb'), pcc=False, tur=tur(0.6, 1.0))
        temnyj_pered = S.vypolnit(glb, foto, os.path.join(d, 'b.glb'), pcc=False, tur=tur(1.0, 0.6))
        assert temnyj_rakurs['статус'] == S.PROSHLA and temnyj_rakurs['части'][0]['кадр_тура'] == 'перёд', temnyj_rakurs['причина']
        assert temnyj_pered['статус'] == S.NE_PROSHLA and temnyj_pered['части'][0]['ΔL'] < -5, temnyj_pered['причина']


# ───────────── камера не под столешницей (14.12, стол 122989: ΔL −42 — освещённый верх на фото сравнивали с изнанкой) ─────────────
def _stol_glb(path, verh, iznanka):
    """Круглый стол на ножке: всё цвета `verh`, грани, смотрящие вниз, — цвета `iznanka`."""
    import trimesh
    from PIL import Image
    det = []
    for radius, h, y in ((0.5, 0.04, 0.2), (0.12, 0.4, 0.0)):
        c = trimesh.creation.cylinder(radius=radius, height=h, sections=64)
        c.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, (1, 0, 0)))
        c.apply_translation((0.0, y, 0.0))
        det.append(c)
    m = trimesh.util.concatenate(det)
    verts = m.vertices[m.faces].reshape(-1, 3)
    faces = np.arange(len(verts)).reshape(-1, 3)
    uv = np.repeat(np.where(m.face_normals[:, 1:2] < -0.7, 0.75, 0.25), 3, axis=0)
    uv = np.column_stack([uv[:, 0], np.full(len(verts), 0.5)])
    img = Image.new('RGB', (64, 64), tuple(verh))
    img.paste(Image.new('RGB', (32, 64), tuple(iznanka)), (32, 0))
    trimesh.Trimesh(verts, faces, visual=trimesh.visual.TextureVisuals(uv=uv, image=img), process=False).export(path)


def _stol_i_foto(d):
    """→ (модель с тёмной изнанкой, фото). На фото светлый верх, а контур тот же, что у модели при камере 0° — так он и совпал у 122989: силуэт верх и низ не различает."""
    import color_fidelity as CF
    from PIL import Image
    svetlyj, glb = os.path.join(d, 'svetlyj.glb'), os.path.join(d, 'stol.glb')
    _stol_glb(svetlyj, (220, 180, 130), (220, 180, 130))
    _stol_glb(glb, (220, 180, 130), (90, 62, 40))
    _j, _b, _ii, tex, V, F, uvc = CF.load_glb(svetlyj)
    img, msk = CF.render_flat(V, F, CF.face_colors(tex, uvc), 0.0, 0.0, 384)
    foto = os.path.join(d, 'foto.rgba.png')
    Image.fromarray(np.dstack([img, (msk * 255).astype(np.uint8)]), 'RGBA').save(foto)
    return glb, foto


def test_kamera_ne_smotrit_na_iznanku_stoleshnicy():
    if not _have_geo():
        return
    import color_fidelity as CF
    with remlab_tmp.tmpdir('cvet-') as d:
        glb, foto = _stol_i_foto(d)
        _j, _b, _ii, _tex, V, F, _uvc = CF.load_glb(glb)
        _rgb, pmask = CF.load_photo(foto)
        R = CF.rules()
        assert S.dolya_iznanki(V, F, 0, 0) > S.DEFAULTS['iznanka_max'] >= S.dolya_iznanki(V, F, 0, 8)
        key, iou = CF.camera(V, F, pmask, R)
        assert key[1] == 0, key                                                       # прежний подбор по одному силуэту — из-под столешницы
        (yaw, el), zap = S.kamera_sverhu(V, F, pmask, key, iou, R)
        assert el > 0 and zap['kamera_el_bylo'] == 0, (yaw, el, zap)
        assert S.kamera_sverhu(V, F, pmask, (0, 8), 1.0, R) == ((0, 8), {})            # уже сверху — не трогаем
        korobka = os.path.join(d, 'k.glb')
        _box_glb(korobka, (150, 100, 80))
        _j, _b, _ii, _tex, V, F, _uvc = CF.load_glb(korobka)
        assert S.kamera_sverhu(V, F, pmask, (0, 0), 1.0, R) == ((0, 0), {})            # комод спереди: изнанки нет


def test_e2e_stol_cvet_meryaetsya_po_verhu_a_ne_po_iznanke():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        glb, foto = _stol_i_foto(d)
        rep = S.vypolnit(glb, foto, os.path.join(d, 'cvet.glb'), pcc=False, tur=_tur())
        assert rep['камера'][0]['el'] > 0, (rep['камера'], rep['yaw_журнал'])
        assert rep['части'][0]['ΔL'] >= -5.0 and rep['статус'] == S.PROSHLA, (rep['статус'], rep['причина'], rep['части'])


if __name__ == '__main__':
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('ok  ', name)
            except Exception as e:  # noqa: BLE001
                fails += 1
                print('FAIL', name, type(e).__name__, e)
    print(f'shag_cvet: {"FAIL" if fails else "OK"} ({fails} упало)')
    sys.exit(1 if fails else 0)


def test_run_ne_provereno_dalshe_kraska_generatora_s_pometkoj():
    """Z167-n2: ключ cvet_ne_provereno_dalshe — цвет не проверен, но модель идёт дальше копией входа: ne_proshla + polosa ne_provereno (na_proverke), без ключа — как было."""
    import kontrakt as K
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))
        bad = os.path.join(d, 'x.png')
        open(bad, 'wb').write(b'not a png')
        pap = os.path.join(d, 'tovar')
        os.makedirs(pap)
        kont = _kont(d)
        kont.dop = {'cvet_tolko_po_chastyam': True}
        r0 = S.run(_tovar(pap, glb_forma=glb, rgba=bad), kont)
        assert r0.status == 'ne_provereno' and r0.vyhod == {}
        kont.dop = {'cvet_tolko_po_chastyam': True, S.KLYUCH_DALSHE: True}
        r = S.run(_tovar(pap, glb_forma=glb, rgba=bad), kont)
        assert r.status == 'ne_proshla' and r.chisla['polosa'] == 'ne_provereno' and r.chisla['bez_korrekcii']
        assert K.na_proverke({'status': r.status, 'chisla': r.chisla}) and 'брак' not in r.prichina
        assert r.prichina.startswith(S.POMETKA_DALSHE) and 'только по частям' in r.prichina
        assert open(r.vyhod['glb_cvet'], 'rb').read() == open(glb, 'rb').read() and r.vyhod['glb_cvet'] != glb
        r.proverit()
        r2 = S.run(_tovar(pap, rgba=bad), kont)                       # входа нет — отдавать нечего, как без ключа
        assert r2.status == 'ne_provereno' and r2.vyhod == {}
