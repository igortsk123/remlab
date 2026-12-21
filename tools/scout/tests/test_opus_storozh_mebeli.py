"""Сторож места мебели (Z107): `opus_storozh_mebeli.py` — «вышел за стену» и «наезд предмета на предмет». Две комнаты 300×300 через стену в 20 см:
гостиная x 0…300, спальня x 320…620 (см листа); примеры — со снимка владельца TG 3991 (диван через стену на кровати, тумбочка на диване)."""
import os
import sys

from shapely.geometry import Polygon

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import opus_storozh_mebeli as S  # noqa: E402

CFG = S.pravila()
LIVING = Polygon([(0, 0), (300, 0), (300, 300), (0, 300)])
BED = Polygon([(320, 0), (620, 0), (620, 300), (320, 300)])
KOM = [('living', LIVING), ('bed', BED)]


def mk(tip, c, w, d, rot=0.0, **kw):
    return {'type': tip, 'c': [c[0], c[1]], 'w': float(w), 'd': float(d), 'rot': rot, **kw}


def chto(bad):
    return sorted((z['chto'], z['a'], z['b']) for z in bad)


def test_pravila_est_i_vklyucheny():
    assert CFG.get('enabled') == 1
    for k in ('vyhod_cm2', 'vyhod_dolya', 'nalozhenie_cm2'):
        assert CFG[k] > 0


def test_chistaya_rasstanovka_bez_narushenij():
    pred = [mk('диван', (150, 50), 200, 90), mk('кровать', (470, 150), 160, 200, 90), mk('тумба прикроватная', (360, 40), 40, 40)]
    assert S.proverit(pred, KOM, CFG) == []


def test_divan_cherez_stenu_vyshel_i_naehal_na_krovat():
    # диван (ширина 90 вдоль x, глубина 200) центром в стене: полоса x 255…345 — 45 см в гостиной и 25 в спальне и 20 — стена; кровать у той же стены
    pred = [mk('диван', (300, 150), 90, 200), mk('кровать', (400, 150), 160, 200, 0)]
    bad = S.proverit(pred, KOM, CFG)
    assert ('vyhod', 'диван', None) in chto(bad) or ('vyhod', 'кровать', None) in chto(bad)
    assert ('nalozhenie', 'диван', 'кровать') in chto(bad)


def test_tumbochka_na_divane_nalozhenie_iz_raznyh_komnat():
    pred = [mk('диван', (150, 150), 90, 200), mk('тумба прикроватная', (150, 150), 40, 40)]     # лежит на диване целиком
    assert ('nalozhenie', 'диван', 'тумба прикроватная') in chto(S.proverit(pred, KOM, CFG))


def test_kasanie_kromok_ne_narushenie():
    pred = [mk('диван', (100, 100), 100, 100), mk('кресло', (200, 100), 100, 100)]            # общая грань, пересечения нет
    assert S.proverit(pred, KOM, CFG) == []


def test_kover_podlozhka_ne_schitaetsya():
    pred = [mk('ковёр', (150, 150), 200, 200, flat=True), mk('диван', (150, 150), 200, 90)]
    assert S.proverit(pred, KOM, CFG) == []
    pred2 = [mk('ковёр', (300, 150), 200, 200), mk('диван', (150, 150), 200, 90)]              # ковёр без признака flat — по виду
    assert [z for z in S.proverit(pred2, KOM, CFG) if z['a'] == 'ковёр'] == []


def test_stul_pod_stolom_dopustim_a_stul_na_divane_net():
    pred = [mk('стол обеденный', (150, 150), 160, 90), mk('стул', (150, 215), 45, 45)]          # стул у стола, чуть под ним: 45×… пересечение
    pred_pod = [mk('стол обеденный', (150, 150), 160, 90), mk('стул', (150, 185), 45, 45)]      # заходит под столешницу
    assert S.proverit(pred_pod, KOM, CFG) == []
    na_divane = [mk('диван', (150, 150), 200, 90), mk('стул', (150, 150), 45, 45)]
    assert ('nalozhenie', 'диван', 'стул') in chto(S.proverit(na_divane, KOM, CFG))
    assert S.proverit(pred, KOM, CFG) == []


def test_nastennoe_ne_schitaetsya():
    pred = [mk('картина', (150, 0), 100, 4), mk('диван', (150, 50), 200, 90)]
    assert S.proverit(pred, KOM, CFG) == []


def test_povorot_na_90_ta_zhe_korobka():
    a = S.proverit([mk('шкаф', (150, 150), 40, 120, 0)], KOM, CFG)
    b = S.proverit([mk('шкаф', (150, 150), 120, 40, 90)], KOM, CFG)
    assert a == b == []
    vyshel = S.proverit([mk('шкаф', (300, 150), 120, 40, 90)], KOM, CFG)                       # 40 вдоль x после поворота: вылез на 20 см
    assert vyshel and vyshel[0]['chto'] == 'vyhod' and vyshel[0]['komnata'] == 'living'


def test_vykl_i_kriwye_dannye():
    pred = [mk('диван', (300, 150), 90, 200), {'type': 'стул'}, {'type': 'х', 'c': ['a', 1], 'w': 1, 'd': 1}]
    assert S.proverit(pred, KOM, {**CFG, 'enabled': 0}) == []
    assert S.proverit(pred, [], CFG) == []
    S.proverit(pred, KOM, CFG)          # битые записи не роняют проверку


def test_svodka_i_iz_plana():
    pred, kom = S.iz_plana([mk('диван', (300, 150), 90, 200)], [{'id': 'a', 'contour': [[0, 0], [300, 0], [300, 300], [0, 300]]}, {'id': 'b'}])
    assert len(kom) == 1
    s = S.svodka(S.proverit(pred, kom, CFG))
    assert s['vyhod'] == 1 and s['vsego'] == 1


# ---- сдвиг (TG 4081): минимальный, внутрь комнаты и прочь от соседа; не вышло — остаётся ----

def posle(here, P=LIVING, etazh=None, zona=None):
    etazh = [] if etazh is None else etazh
    out, sc = S.sdvinut(here, P, etazh, zona, CFG)
    kom = [('r', P)]
    return out, sc, S.proverit(out, kom, CFG)


def test_sdvig_divan_cherez_stenu_vozvrashchen_v_komnatu_minimalno():
    here = [mk('диван', (280, 150), 90, 200)]                   # полоса x 235…325: 25 см за стеной
    out, sc, bad = posle(here)
    assert bad == [] and sc['sdvinuto'] == 1 and sc['ne_sdvinuto'] == 0
    assert out[0]['c'][1] == 150 and 0 < 280 - out[0]['c'][0] <= 30        # только вдоль x и ровно столько, сколько нужно (с допуском порога)
    assert here[0]['c'] == [280, 150] or here[0]['c'] == (280, 150)         # исходный список не испорчен


def test_sdvig_tumbochka_s_divana_i_znachok_ne_menyaetsya():
    here = [mk('диван', (150, 150), 200, 90), mk('тумба прикроватная', (150, 150), 40, 40)]
    out, sc, bad = posle(here)
    assert bad == [] and sc['sdvinuto'] == 1
    assert out[0]['c'] == [150, 150] or out[0]['c'] == (150, 150)           # диван — первый, на месте; двигается второй
    assert (out[1]['w'], out[1]['d'], out[1]['rot']) == (40, 40, 0.0)        # размер и поворот не тронуты


def test_sdvig_ot_predmeta_drugoj_komnaty_etazha():
    etazh = []
    sp, sc1, _ = posle([mk('кровать', (150, 150), 160, 200, 0)], LIVING, etazh)      # «первая комната»: итоговые пятна — в список этажа
    here2 = [mk('шкаф', (390, 150), 120, 40, 90)]                                    # в спальне: ничего не мешает
    out2, sc2, bad2 = posle(here2, BED, etazh)
    assert sc2['sdvinuto'] == 0 and bad2 == []
    here3 = [mk('диван', (210, 150), 200, 90, 90)]                                   # наезд на кровать соседней записи: диван в той же комнате
    out3, sc3, bad3 = posle(here3, LIVING, etazh)
    assert sc3['sdvinuto'] + sc3['ne_sdvinuto'] == 1


def test_sdvig_net_mesta_predmet_ostaetsya():
    malo = Polygon([(0, 0), (100, 0), (100, 100), (0, 100)])
    here = [mk('шкаф', (50, 50), 200, 60)]                                               # крупнее комнаты: места нет
    out, sc = S.sdvinut(here, malo, [], None, CFG)
    assert sc['sdvinuto'] == 0 and sc['ne_sdvinuto'] == 1 and sc['ne_sdvinuto_spisok'][0]['type'] == 'шкаф'
    assert list(out[0]['c']) == [50, 50] and len(out) == 1                               # не сдвинут и не убран
    assert sc['zhurnal'] and 'остался где был' in sc['zhurnal'][0]


def test_sdvig_ne_dalshe_sdvig_max():
    here = [mk('диван', (150, 150), 90, 200), mk('кресло', (150, 150), 90, 200)]
    out, sc = S.sdvinut(here, LIVING, [], None, {**CFG, 'sdvig_max_cm': 5})
    assert sc['ne_sdvinuto'] == 2 and sc['sdvinuto'] == 0      # оба наезжающих остались: дальше 5 см не уходим


def test_sdvig_kover_i_chistye_ne_trogayutsya_i_idempotentno():
    here = [mk('ковёр', (150, 150), 200, 200, flat=True), mk('диван', (150, 150), 200, 90), mk('стул', (150, 150), 40, 40, flat=False)]
    out, sc = S.sdvinut([h for h in here[:2]], LIVING, [], None, CFG)
    assert sc['sdvinuto'] == 0 and [list(o['c']) for o in out] == [[150, 150], [150, 150]]
    out1, sc1 = S.sdvinut([mk('диван', (280, 150), 90, 200)], LIVING, [], None, CFG)
    out2, sc2 = S.sdvinut(out1, LIVING, [], None, CFG)
    assert sc2['sdvinuto'] == 0 and out2[0]['c'] == out1[0]['c']                          # второй проход — уже ничего


def test_sdvig_ne_zahodit_v_zonu_dveri():
    zona = Polygon([(180, 100), (300, 100), (300, 200), (180, 200)])                       # свободное место справа занято дверью
    here = [mk('диван', (300, 150), 90, 200)]                                              # вышел за стену на 45 см; единственный выход — влево, в зону двери? зона: x≥180
    out, sc = S.sdvinut(here, LIVING, [], zona, CFG)
    r = S.OD._rect(tuple(out[0]['c']), 90, 200, 0.0)
    assert r.intersection(zona).area <= S.OD._rect((300, 150), 90, 200, 0.0).intersection(zona).area + 1.0


def test_sdvig_vykl():
    here = [mk('диван', (300, 150), 90, 200)]
    out, sc = S.sdvinut(here, LIVING, [], None, {**CFG, 'enabled': 0})
    assert sc['sdvinuto'] == 0 and out is here
    out2, sc2 = S.sdvinut(here, LIVING, [], None, {**CFG, 'sdvig': 0})
    assert sc2['sdvinuto'] == 0 and sc2['ne_sdvinuto'] == 1                                # только проверка: остался, но посчитан


def test_v_ture_shkaf_cherez_stenu_sdvinut_i_schyot(monkeypatch):
    import test_opus_dveri as TD
    bez_tipa = {**TD.CFG, "storona_po_tipu": {**TD.CFG["storona_po_tipu"], "enabled": 0}}
    plan = TD._plan([4.9, 1.0], [0.6, 1.0])                                    # x 460…520 при стене на 500: 20 см за стеной
    data, st = TD._tour(monkeypatch, plan, rules=bez_tipa)
    f = data["trial"]["panels"][0]["furniture"][0]
    assert st["mesto"]["sdvinuto"] == 1 and st["mesto"]["ne_sdvinuto"] == 0 and f["c"][0] + f["w"] / 2 <= 506 and f["c"][1] == 100.0
    off, st0 = TD._tour(monkeypatch, plan, rules={**bez_tipa, "storozh_mesta": {**S.pravila(), "enabled": 0}})
    g = off["trial"]["panels"][0]["furniture"][0]
    assert st0["mesto"]["sdvinuto"] == 0 and g["c"][0] == 490.0 and (f["w"], f["d"], f["rot"]) == (g["w"], g["d"], g["rot"])
