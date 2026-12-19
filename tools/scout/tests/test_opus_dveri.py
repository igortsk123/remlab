"""Мебель не загораживает двери (T-20261209-a2-noch Н5): `opus_dveri.py` — зона двери, уменьшить → сдвинуть → убрать; в сборке тура — под выключателем
`dveri_ne_zagorazhivat` правил `opus-mebel-tur.json`. Комната 500×400, дверь на правой стене (x = 500), проём y 155…245."""
import math
import os
import sys

from shapely.geometry import Point, Polygon

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import opus_dveri as OD  # noqa: E402
import opus_mebel_tur as O  # noqa: E402
import trial_bundle as TB  # noqa: E402
from test_trial_bundle import CTX, DOOR, JOB, WINDOW, panel, result, room  # noqa: E402

CFG = O.rules()
DC = CFG['dveri_ne_zagorazhivat']
RING = [(0, 0), (500, 0), (500, 400), (0, 400)]
ROOM = Polygon(RING)
D = {'kind': 'door', 'edge': 1, 'offset_cm': 155.0, 'width_cm': 90.0, 'swing_cm': 90, 'hinge': 'left'}      # ребро 1: (500,0) → (500,400)


def mk(tip, c, w, d, rot=0.0, **kw):
    return {'type': tip, 'c': [c[0], c[1]], 'w': float(w), 'd': float(d), 'rot': rot, 'rot_est': False, 'h': 90.0, **kw}


def zon(door=D, cfg=DC):
    return OD.zony([door], (0, 0), RING, ROOM, cfg)


def go(here, door=D, cfg=DC):
    return OD.prover(here, zon(door, cfg), ROOM, cfg, O._unit, CFG['ploskie'])


def free(it, door=D):
    return OD._rect(it['c'], it['w'], it['d'], it['rot']).intersection(zon(door)[0]).area <= DC['dopusk_cm2']


def test_zona_polosa_i_dugi_stvorki():
    z = zon()[0]
    assert z.contains(Point(460, 200)) and z.contains(Point(425, 160))                 # полоса: ширина проёма × 80 внутрь комнаты
    assert not z.contains(Point(400, 200)) and not z.contains(Point(460, 120)) and not z.contains(Point(460, 270))
    assert z.contains(Point(415, 160)) and not z.contains(Point(415, 238))              # створка: четверть круга от петли у y = 155, 90 см


def test_zona_petlya_vybiraet_storonu_stvorki():
    pt = Point(414, 238)                                                                # у дальнего косяка: дуга от правой петли здесь, от левой — нет
    assert not zon({**D, 'hinge': 'left'})[0].contains(pt)
    assert zon({**D, 'hinge': 'right'})[0].contains(pt)
    assert zon({**D, 'bez_storony': True})[0].contains(pt)                              # сторона неизвестна — обе петли
    assert not zon()[0].contains(Point(385, 160)) and zon({**D, 'swing_cm': 120})[0].contains(Point(385, 160))     # дуга — радиуса полотна
    assert not zon({**D, 'into': False, 'hinge': 'right'})[0].contains(pt)             # створка уходит наружу — только полоса


def test_zagorodilo_nemnogo_sdvigaem_rovno_stolko_skolko_nado():
    it = mk('комод', (440, 130), 120, 60)                                               # x 380…500, y 100…160: заходит в полосу на 5 см
    out, sc = go([it])
    assert sc['zagorozheno_bylo'] == 1 and sc['zagorozheno_stalo'] == 0 and (sc['sdvinuto'], sc['ne_sdvinuto']) == (1, 0)
    got = out[0]
    assert (got['w'], got['d']) == (120, 60) and got['dveri'] == 'sdvinuto' and free(got)       # размер ответа не тронут
    assert got['c'][0] == 440                                                            # вдоль своей стены (правой): по x не ушёл
    assert 0 < it['c'][1] - got['c'][1] <= 5 + DC['shag_cm']                              # сдвинут на недостающие 5 см, не дальше


def test_bolshoj_shkaf_sdvigaem_vdol_steny_razmer_tot_zhe():
    it = mk('шкаф', (460, 200), 80, 80)                                                 # весь в полосе
    out, sc = go([it])
    got = out[0]
    assert (sc['sdvinuto'], sc['ne_sdvinuto']) == (1, 0) and got['dveri'] == 'sdvinuto'
    assert (got['w'], got['d']) == (80, 80) and free(got) and sc['zagorozheno_stalo'] == 0
    assert got['c'][0] == 460                                                            # вдоль стены x = 500: сдвиг только по y
    assert ROOM.buffer(1).contains(OD._rect(got['c'], got['w'], got['d'], got['rot']))   # остался в комнате
    assert math.dist(got['c'], it['c']) <= DC['sdvig_max_cm']


def test_nekuda_sdvinut_ostayotsya_na_meste_s_zapisyu():
    it = mk('шкаф', (460, 200), 80, 80)
    out, sc = go([it], cfg={**DC, 'sdvig_max_cm': 20})
    assert out == [it] and sc['ne_sdvinuto'] == 1 and sc['ne_sdvinuto_spisok'] == ['шкаф'] and sc['zagorozheno_stalo'] == 1     # не убран и не уменьшен


def test_razmer_i_nalichie_ne_menyayutsya_nikogda():
    for it in (mk('комод', (440, 130), 120, 60), mk('шкаф', (460, 200), 80, 80), mk('диван', (450, 200), 200, 90, rot=90.0)):
        out, _ = go([it])
        assert len(out) == 1 and (out[0]['w'], out[0]['d'], out[0]['rot']) == (it['w'], it['d'], it['rot'])


def test_sdvig_ne_na_drugoj_predmet_i_ne_za_stenu():
    other = mk('стеллаж', (350, 200), 80, 80)                                           # занял место левее
    wall = mk('диван', (460, 200), 80, 80)
    out, sc = go([wall, other], cfg={**DC, 'sdvig_max_cm': 100})
    got = {i['type']: i for i in out}
    assert sc['sdvinuto'] == 1 and free(got['диван'])
    a, b = (OD._rect(i['c'], i['w'], i['d'], i['rot']) for i in out)
    assert a.intersection(b).area <= 1.0                                                # на соседа не наехал
    assert ROOM.buffer(1).contains(OD._rect(got['диван']['c'], 80, 80, 0))


def test_kovyor_i_nastennoe_ne_proveryayutsya():
    rug = mk('ковёр', (460, 200), 200, 140)
    mirror = mk('зеркало', (470, 200), 60, 5)
    flat = mk('столик', (460, 200), 40, 40, flat=True)
    out, sc = go([rug, mirror, flat])
    assert out == [rug, mirror, flat] and sc['predmetov'] == 0 and sc['zagorozheno_bylo'] == 0


def test_santehnika_u_dveri_ostayotsya_na_meste_s_pometkoj():
    """Решение директора 09.12: ванну, унитаз, биде, раковину, тумбу под раковину, душ не убираем и не двигаем; в зоне двери — считаем («у двери»)."""
    san = ['ванна', 'унитаз', 'биде', 'раковина', 'тумба под раковину', 'душевая кабина',
           'стиральная машина', 'посудомоечная машина', 'бойлер', 'полотенцесушитель']        # всё на воде/канализации (директор 09.12, ❓1)
    assert set(san) <= set(DC['ne_proveryat']) and set(san) == set(DC['pometka_u_dveri'])
    here = [mk(t, (460, 200), 80, 80) for t in san]                                      # все — прямо в проёме, их никак не уместить рядом
    out, sc = go(here)
    assert out == here and (sc['sdvinuto'], sc['ne_sdvinuto']) == (0, 0)
    assert sc['u_dveri'] == len(san) and sc['u_dveri_spisok'] == san
    assert sc['predmetov'] == 0 and sc['zagorozheno_bylo'] == 0                          # «мебель» — отдельный счёт: сантехника в него не входит
    free_sink = mk('раковина', (150, 200), 60, 50)                                       # не у двери — без пометки
    assert go([free_sink])[1]['u_dveri'] == 0
    mixed, sc = go([mk('ванна', (460, 200), 170, 70), mk('шкаф', (460, 200), 80, 80)])  # рядом с ванной шкаф в той же зоне — шкаф чиним, ванну нет
    assert [i['type'] for i in mixed] == ['ванна', 'шкаф'] and mixed[0]['c'] == [460, 200] and mixed[1].get('dveri') == 'sdvinuto' and sc['u_dveri'] == 1


def test_ne_v_zone_ne_trogaem_i_bez_dverej_tozhe():
    it = mk('диван', (150, 200), 200, 90)
    out, sc = go([it])
    assert out == [it] and sc['zagorozheno_bylo'] == 0 and sc['sdvinuto'] == sc['ne_sdvinuto'] == 0
    out, sc = OD.prover([mk('шкаф', (460, 200), 80, 80)], [], ROOM, DC, O._unit)
    assert len(out) == 1 and sc['dverej'] == 0


def test_povernutyj_predmet_pyatno_po_rotation():
    it = mk('шкаф', (385, 200), 200, 40, rot=90.0)                                      # ширина вдоль y: пятно x 365…405, y 100…300 — левее полосы и дуги створки (x ≥ 410)
    out, sc = go([it])
    assert sc['zagorozheno_bylo'] == 0 and out == [it]
    it = mk('шкаф', (410, 200), 200, 40, rot=90.0)                                      # x 390…430: заходит в полосу на 10 см; вдоль стены длина 200 — в комнате не уместить
    out, sc = go([it])
    assert sc['zagorozheno_bylo'] == 1 and sc['ne_sdvinuto'] == 1 and out == [it]
    it = mk('шкаф', (410, 100), 120, 40, rot=90.0)                                      # y 40…160: заходит в полосу (155) на 5 см — сдвиг вдоль стены (по y)
    out, sc = go([it])
    assert sc['sdvinuto'] == 1 and free(out[0]) and out[0]['c'][0] == 410


# ───────────────────────── в сборке тура ─────────────────────────

def _plan(center, size, tip='шкаф'):
    return {'units': 'm', 'levels': [{'furniture': [{'id': 'f1', 'type': tip, 'room': 'r1', 'center': center, 'size': size, 'rotation': 0}]}]}


def _tour(monkeypatch, plan, rules=None):
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    if rules:
        monkeypatch.setattr(O, 'rules', lambda: rules)
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    shkaf = {'sid': 'w_1', 'msid': 'mw', 'w': 100.0, 'd': 60.0, 'h': 200.0, 'role': 'шкаф', 'name': 'Шкаф', 'origin': 'products', 'foto': None}
    return O.build(JOB, res, plan, catalog={'шкаф': [shkaf]}, ctx=CTX)          # без модели шкаф не ставится вовсе


def test_v_ture_shkaf_v_dveri_sdvinut_i_schyot(monkeypatch):
    bez_tipa = {**CFG, 'storona_po_tipu': {**CFG['storona_po_tipu'], 'enabled': 0}}       # сторону лица по типу (TG 8103) здесь не смешиваем
    data, st = _tour(monkeypatch, _plan([4.7, 2.0], [0.6, 1.0]), rules=bez_tipa)        # x 440…500, y 150…250 — ровно на двери (500, 200, 90 см)
    assert st['dveri']['zagorozheno_bylo'] == 1 and st['dveri']['zagorozheno_stalo'] == 0 and st['dveri']['sdvinuto'] == 1
    assert st['items'] == 1 and st['vne_komnat'] == 0 and st['dveri_ne_sdvinuto'] == []
    f = data['trial']['panels'][0]['furniture'][0]
    assert math.dist(f['c'], [470.0, 200.0]) >= 80                                       # ушёл из полосы
    off, _ = _tour(monkeypatch, _plan([4.7, 2.0], [0.6, 1.0]), rules={**bez_tipa, 'dveri_ne_zagorazhivat': {**DC, 'enabled': 0}})
    g = off['trial']['panels'][0]['furniture'][0]
    assert (f['w'], f['d'], f['rot']) == (g['w'], g['d'], g['rot']) and f['c'][0] == g['c'][0]   # размер и поворот те же, что без правила; сдвиг только вдоль стены


def test_v_ture_vanna_v_dveri_na_meste_s_pometkoj(monkeypatch):
    data, st = _tour(monkeypatch, _plan([4.7, 2.0], [0.7, 1.7], tip='ванна'))
    assert st['items'] == 1 and st['dveri']['ne_sdvinuto'] == 0 and st['dveri']['u_dveri'] == 1 and st['vne_komnat'] == 0
    assert st['dveri_u_dveri'] == [{'room': 'living', 'type': 'ванна'}] and st['dveri_ne_sdvinuto'] == []
    f = data['trial']['panels'][0]['furniture'][0]
    assert f['c'] == [470.0, 200.0]                                                      # там, где поставила нейросеть


def test_v_ture_vyklyuchatel_kak_bylo(monkeypatch):
    data, st = _tour(monkeypatch, _plan([4.7, 2.0], [0.6, 1.0]), rules={**CFG, 'dveri_ne_zagorazhivat': {**DC, 'enabled': 0}})
    f = data['trial']['panels'][0]['furniture'][0]
    assert f['c'] == [470.0, 200.0] and st['dveri']['dverej'] == 0 and st['items'] == 1


def test_v_ture_nekuda_sdvinut_ostayotsya_ne_molcha(monkeypatch):
    rules = {**CFG, 'dveri_ne_zagorazhivat': {**DC, 'sdvig_max_cm': 10}}
    data, st = _tour(monkeypatch, _plan([4.7, 2.0], [0.6, 1.0]), rules=rules)
    assert st['dveri']['ne_sdvinuto'] == 1 and st['items'] == 1 and st['vne_komnat'] == 0           # не убран
    assert st['dveri_ne_sdvinuto'] == [{'room': 'living', 'type': 'шкаф'}]
    assert data['trial']['panels'][0]['furniture'][0]['c'] == [470.0, 200.0]
