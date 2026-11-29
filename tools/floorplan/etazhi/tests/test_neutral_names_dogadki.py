"""T-v98-kod-d (владелец TG 2288 + TG 2310 «2. да»; Fable otvet-98 § 5 п.4, otvet-98b § 5 п.3): имена-догадки Opus v4 «~Тип» принимаются только
с доказательством из плана, иначе «Комната N»; напечатанное имя (без «~») не меняется; словарь подписей РФ: «С/У», «S/U» → Санузел, «1ж» → «Комната 1»,
римские I…XI → номер подсобного. Плоские синтетические планы в метрах; у каждого проёма своя короткая стена 1 м с центром в точке проёма."""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # модуль — в tools/floorplan/etazhi/, тест — в tests/
import neutral_names as NN  # noqa: E402

sys.modules.pop('neutral_names', None)       # не оставлять модуль в процессе: сторож /try (try_polnyj) сверяет, что neutral_names взят из снимка

WORDS = (True, False, None)


def rc(x0, y0, w, h):
    return [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]]


def plan(rooms, opens=(), furn=(), extra=None):
    """rooms — [(имя, контур)]; opens — [(тип, (x, y))]; furn — [(тип, (x, y))]; extra — {индекс: поля комнаты}."""
    rs = [{'id': f'r{i}', 'name': n, 'polygon': p, **((extra or {}).get(i) or {})} for i, (n, p) in enumerate(rooms)]
    ws = [{'id': f'w{j}', 'from': [x - 0.5, y], 'to': [x + 0.5, y], 'kind': 'interior'} for j, (_t, (x, y)) in enumerate(opens)]
    os_ = [{'id': f'o{j}', 'wall': f'w{j}', 'type': t, 'offset': 0, 'width': 1.0} for j, (t, _p) in enumerate(opens)]
    fs = [{'id': f'f{j}', 'type': t, 'center': list(c)} for j, (t, c) in enumerate(furn)]
    return {'units': 'm', 'levels': [{'rooms': rs, 'walls': ws, 'openings': os_, 'furniture': fs}]}


def names(p):
    return [r['name'] for r in p['levels'][0]['rooms']]


def run(p, words):
    new, rep = NN.neutral(p, words)
    return names(new), rep


# ── напечатанное имя не меняется; «~» без доказательства → «Комната N» ─────────────────────────────

@pytest.mark.parametrize('words', (True, None))
def test_napechatannoe_ne_menyaetsya(words):
    p = plan([('Кухня', rc(0, 0, 3, 3)), ('Гостиная', rc(4, 0, 5, 4)), ('Лоджия', rc(0, 5, 6, 1.2))])
    assert run(p, words)[0] == ['Кухня', 'Гостиная', 'Лоджия']


@pytest.mark.parametrize('words', WORDS)
def test_dogadka_bez_dokazatelstva_komnata_n(words):
    p = plan([('~Kitchen', rc(0, 0, 3, 3)), ('~Bathroom', rc(4, 0, 2, 2)), ('~WC', rc(7, 0, 1.5, 1.5)), ('~Bedroom', rc(9, 0, 3, 3))])
    got, rep = run(p, words)
    assert got == ['Комната 1', 'Комната 2', 'Комната 3', 'Комната 4']
    assert [d[3] for d in rep['догадки']] == ['догадка без доказательства'] * 4


@pytest.mark.parametrize('words', WORDS)
def test_tilda_ne_ostaetsya_nikogda(words):
    rooms = [(f'~{t}', rc(i * 4, 0, 3, 3)) for i, t in enumerate(['Bathroom', 'WC', 'Kitchen', 'Hall', 'Corridor', 'Balcony', 'Living room', 'Bedroom', 'Room', 'Кухня'])]
    got, rep = run(plan(rooms), words)
    assert not any('~' in n for n in got) and rep['английских_имён_осталось'] == 0


# ── сантехника / плита / кровать в furniture этой комнаты ─────────────────────────────────────────

@pytest.mark.parametrize('words', WORDS)
def test_santehnika_i_plita(words):
    p = plan([('~Kitchen', rc(0, 0, 3, 3)), ('~Bathroom', rc(4, 0, 2, 2)), ('~Bathroom', rc(7, 0, 2, 2)), ('~WC', rc(10, 0, 1.5, 1.5)), ('~Room', rc(12, 0, 3, 3))],
             furn=[('stove', (1, 1)), ('bathtub', (5, 1)), ('bathtub', (8, 1)), ('toilet', (8, 0.5)), ('toilet', (10.7, 0.7)), ('stove', (13, 1))])
    got, rep = run(p, words)
    assert got == ['Кухня 1', 'Ванная', 'Санузел', 'Туалет', 'Кухня 2']                # «~Room» с плитой — тоже кухня; одинаковые нумеруются
    assert {d[3] for d in rep['догадки']} == {'видна плита/столешница', 'видна ванна/душ', 'видны унитаз и ванна', 'виден унитаз'}


def test_mebel_v_sosedney_komnate_ne_dokazatelstvo():
    p = plan([('~Kitchen', rc(0, 0, 3, 3)), ('Комната', rc(4, 0, 3, 3))], furn=[('stove', (5, 1))])
    assert run(p, True)[0] == ['Комната 1', 'Комната']


# ── «Гостиная» и «Спальня» — только при 2+ жилых; однушка — «Комната» ──────────────────────────────

def test_odnushka_living_room_komnata():
    p = plan([('~Living room', rc(0, 0, 5, 4)), ('~Kitchen', rc(6, 0, 3, 3)), ('~WC', rc(10, 0, 1.5, 1.5))],
             furn=[('stove', (7, 1)), ('toilet', (10.7, 0.7)), ('bed-double', (2, 2))])
    got, rep = run(p, True)
    assert got == ['Комната 1', 'Кухня', 'Туалет']                                     # кровать в однушке — тоже не «Спальня»


@pytest.mark.parametrize('words', WORDS)
def test_dve_zhilye_gostinaya_i_spalnya(words):
    p = plan([('~Living room', rc(0, 0, 5, 4)), ('~Bedroom', rc(6, 0, 3, 3)), ('~Kitchen', rc(10, 0, 3, 3))],
             furn=[('bed-double', (7.5, 1.5)), ('stove', (11, 1))])
    got, rep = run(p, words)
    assert got == ['Гостиная', 'Спальня', 'Кухня']
    assert rep['догадки'][0][3].startswith('самая большая без сантехники')


def test_gostinaya_ne_samaya_bolshaya_komnata():
    p = plan([('~Living room', rc(0, 0, 3, 3)), ('Спальня', rc(4, 0, 5, 4))])
    assert run(p, True)[0] == ['Комната 1', 'Спальня']


def test_gostinaya_dve_zhilye_s_napechatannoy_1zh():
    p = plan([('~Living room', rc(0, 0, 5, 4)), ('1ж', rc(6, 0, 3, 3))])
    assert run(p, True)[0] == ['Гостиная', 'Комната 1']


def test_kuhnya_gostinaya_ne_zhilaya_dlya_scheta():
    """кухня-гостиная (плита) + «~Living room» = однушка: «Гостиная» не ставим"""
    p = plan([('~Living room', rc(0, 0, 5, 4)), ('Кухня-гостиная', rc(6, 0, 5, 4))], furn=[('stove', (7, 1))])
    assert run(p, True)[0] == ['Комната 1', 'Кухня-гостиная']


def test_bez_okna_ne_zhilaya_pri_izvestnyh_oknah():
    """окна в плане прочитаны: «~Room» без окна — не жилая; жилых 1 → «Гостиная» нет, «~Room» → «Помещение 1»"""
    p = plan([('~Living room', rc(0, 0, 5, 4)), ('~Room', rc(6, 0, 3, 3))], opens=[('window', (2.5, -0.1))])
    assert run(p, False)[0] == ['Комната 1', 'Помещение 1']


# ── вход, коридор, балкон — по проёмам и геометрии ──────────────────────────────────────────────

HALL = [('~Living room', rc(0, 0, 5, 4)), ('~Hall', rc(5.2, 0, 2, 2))]


@pytest.mark.parametrize('words', WORDS)
def test_prihozhaya_u_vhodnoy_dveri_bez_okna(words):
    p = plan(HALL, opens=[('window', (2.5, -0.1)), ('door', (7.3, 1.0))])
    assert run(p, words)[0] == ['Комната 1', 'Прихожая']


def test_prihozhaya_okna_neizvestny_tolko_hall():
    """окон в плане нет (не прочитаны): входная дверь принимает только догадку «~Hall»; «~Room» у входа — «Комната N» (студия: вход сразу в комнату)"""
    p = plan(HALL, opens=[('door', (7.3, 1.0))])
    assert run(p, True)[0] == ['Комната 1', 'Прихожая']
    p = plan([('~Room', rc(0, 0, 5, 4))], opens=[('door', (-0.1, 1.0))])
    assert run(p, True)[0] == ['Комната 1']


def test_hall_bez_vhoda_pomeschenie():
    p = plan(HALL, opens=[('window', (2.5, -0.1))])
    assert run(p, True)[0] == ['Комната 1', 'Помещение 1']


def test_hall_s_oknom_ne_prihozhaya():
    p = plan(HALL, opens=[('window', (2.5, -0.1)), ('window', (6.2, -0.1)), ('door', (7.3, 1.0))])
    assert run(p, True)[0] == ['Комната 1', 'Комната 2']


# коридор C 6×1,2 (узкий) внизу, над ним три комнаты с окнами; двери на стыке y=1,3 касаются коридора и комнаты
COR = [('~Corridor', rc(0, 0, 6, 1.2)), ('~Room', rc(0, 1.4, 1.9, 3)), ('~Room', rc(2.05, 1.4, 1.9, 3)), ('~Room', rc(4.1, 1.4, 1.9, 3))]
WIN = [('window', (1, 4.5)), ('window', (3, 4.5)), ('window', (5, 4.5))]


@pytest.mark.parametrize('words', WORDS)
def test_koridor_dveri_v_3_komnaty(words):
    p = plan(COR, opens=WIN + [('door', (1, 1.3)), ('door', (3, 1.3)), ('door', (5, 1.3))])
    got, rep = run(p, words)
    assert got[0] == 'Коридор' and rep['догадки'][0][3] == 'узкое, двери в 3 комнат'
    assert got[1:] == ['Комната 1', 'Комната 2', 'Комната 3']


def test_koridor_dveri_v_2_komnaty():
    """двери в 2 комнаты: не-коридорная догадка «~Room» — «Помещение 1» (без окна); «~Corridor» — «Коридор» по правилу E8 (без окна, вытянутое, ≥ 2 двери), как у безымянной"""
    opens = WIN + [('door', (1, 1.3)), ('door', (3, 1.3))]
    assert run(plan([('~Room', COR[0][1])] + COR[1:], opens=opens), True)[0][0] == 'Помещение 1'
    got, rep = run(plan(COR, opens=opens), True)
    assert got[0] == 'Коридор' and rep['догадки'][0][3].endswith('(E8)')
    assert run(plan(COR, opens=WIN + [('door', (1, 1.3))]), True)[0][0] == 'Помещение 1'      # одна дверь — кладовая, не коридор


def test_koridor_okna_neizvestny_tolko_corridor():
    opens = [('door', (1, 1.3)), ('door', (3, 1.3)), ('door', (5, 1.3))]
    assert run(plan(COR, opens=opens), True)[0][0] == 'Коридор'
    room = [('~Room', COR[0][1])] + COR[1:]
    assert run(plan(room, opens=opens), True)[0][0] == 'Комната 1'


@pytest.mark.parametrize('words', WORDS)
def test_balkon_pole_ceiling(words):
    p = plan([('~Balcony', rc(0, 0, 3, 3)), ('~Balcony', rc(4, 0, 3, 3)), ('~Loggia', rc(8, 0, 3, 3))],
             extra={0: {'ceiling': False}, 1: {'use': 'balcony'}, 2: {'ceiling': False}})
    assert run(p, words)[0] == ['Балкон 1', 'Балкон 2', 'Лоджия']


def test_balkon_uzkiy_za_naruzhnoy_stenoy():
    p = plan([('Комната', rc(0, 0, 4, 4)), ('Кухня', rc(4, 0, 4, 4)), ('~Balcony', rc(0, 4.2, 8, 1.2))])
    got, rep = run(p, True)
    assert got[2] == 'Балкон' and rep['догадки'][0][3] == 'узкое, за пределами остальных комнат'


def test_balkon_uglovoj_shirokij():
    """угловой балкон 1,8 м шириной (мера 29.11: лоджии 1,6–2,0 м), частью внутри оболочки Г-образной квартиры (вне ≈ 0,6) — принимаем; 2,2 м — уже нет (порог BALCONY_MAX_W)"""
    rooms = [('Комната', rc(0, 0, 4, 4)), ('Кухня', rc(4, 0, 4, 4)), ('Спальня', rc(0, 4, 4, 4))]
    got, rep = run(plan(rooms + [('~Balcony', rc(4.1, 4.5, 6, 1.8))]), True)
    assert got[3] == 'Балкон'
    assert run(plan(rooms + [('~Balcony', rc(4.1, 4.5, 4, 2.2))]), True)[0][3] == 'Помещение 1'      # без доказательства — нежилое (цикл 2)


def test_balkon_vnutri_kontura_net():
    """«~Balcony» узкое, но между комнатами внутри контура квартиры — доказательства нет → «Помещение N» (нежилое: мебель не ставится; директор router 29.11, цикл 2), не «Комната N»"""
    p = plan([('Комната', rc(0, 0, 4, 4)), ('~Balcony', rc(4.1, 0, 1, 4)), ('Кухня', rc(5.2, 0, 4, 4))])
    got, rep = run(p, True)
    assert got == ['Комната', 'Помещение 1', 'Кухня'] and rep['догадки'][0][3] == 'догадка балкона без доказательства → нежилое'
    p = plan([('Комната', rc(0, 0, 4, 4)), ('~Loggia', rc(4.1, 0, 1, 4)), ('Кухня', rc(5.2, 0, 4, 4))], opens=[('window', (4.6, -0.1))])
    assert run(p, True)[0] == ['Комната', 'Помещение 1', 'Кухня']                         # с окном — всё равно нежилое


# samara-1275727 (сотня P4, ответ Opus, метры, контуры как в plan.json): балкон 1,41×3,36 лежит между кухней и комнатой, вне оболочки ≈ 25 % —
# доказательства нет. Раньше (цикл 1) — «Комната 1» (жилая, мебель как в комнату), теперь — «Помещение 1»
SAMARA = [('~Kitchen', [[0, 0], [3.19, 0], [3.19, 4.52], [0, 4.52]]), ('~Balcony', [[3.19, 1.23], [6.55, 1.23], [6.55, 2.64], [3.19, 2.64]]),
          ('~Room', [[3.19, 2.64], [6.65, 2.64], [6.65, 8.34], [4.01, 8.34], [4.01, 6.2], [3.19, 6.2]]), ('~Bathroom', [[0, 4.52], [1.93, 4.52], [1.93, 8.34], [0, 8.34]]),
          ('~Hall', [[1.93, 4.52], [3.19, 4.52], [3.19, 6.2], [4.01, 6.2], [4.01, 8.34], [1.93, 8.34]])]
SAMARA_F = [('stove', (0.39, 2.23)), ('sink', (0.38, 3.63)), ('toilet', (0.46, 6.12)), ('basin', (0.33, 6.95)), ('bathtub', (0.99, 7.89))]


@pytest.mark.parametrize('words', WORDS)
def test_samara_1275727_balkon_bez_dokazatelstva_pomeshchenie(words):
    got, rep = run(plan(SAMARA, furn=SAMARA_F), words)
    assert got[:2] == ['Кухня', 'Помещение 1'] and got[3] == 'Санузел'
    assert not any(n.startswith('Комната') for n in got[:2])


def test_samara_1275727_s_dokazatelstvom_balkon():
    """тот же балкон с полем ceiling:false → «Балкон»; «~Loggia» с полем → «Лоджия»"""
    assert run(plan(SAMARA, furn=SAMARA_F, extra={1: {'ceiling': False}}), True)[0][1] == 'Балкон'
    lg = [SAMARA[0], ('~Loggia', SAMARA[1][1])] + SAMARA[2:]
    assert run(plan(lg, furn=SAMARA_F, extra={1: {'use': 'balcony'}}), True)[0][1] == 'Лоджия'


# ── словарь подписей РФ ────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('words', WORDS)
def test_slovar_rf(words):
    p = plan([('С/У', rc(0, 0, 2, 2)), ('S/U', rc(3, 0, 2, 2)), ('C/У', rc(6, 0, 2, 2)), ('1ж', rc(9, 0, 3, 3)), ('2ж', rc(13, 0, 3, 3)),
              ('III', rc(17, 0, 2, 2)), ('II', rc(20, 0, 2, 2))], furn=[('toilet', (20.5, 0.5))])
    got, rep = run(p, words)
    assert got == ['Санузел 1', 'Санузел 2', 'Санузел 3', 'Комната 1', 'Комната 2', 'Помещение III', 'Туалет']
    assert len(rep['подписи_рф']) == 7


@pytest.mark.parametrize('s,exp', [('С/У', ('Санузел', None)), ('с/у', ('Санузел', None)), ('S/U', ('Санузел', None)), ('c/y', ('Санузел', None)),
                                   ('4 (с/у)', ('Санузел', '4')), ('с/у 4', ('Санузел', '4')), ('1ж', ('Комната', '1')), ('2 ж', ('Комната', '2')),
                                   ('XI', ('Помещение', 'XI')), ('ІІІ', ('Помещение', 'III')), ('XII', None), ('Кухня', None), ('3', None), ('Комната 7', None)])
def test_rf_label(s, exp):
    assert NN.rf_label(s) == exp


def test_1zh_nomer_zanyat_dlya_scheta():
    """«1ж» — номер листа 1: безымянная «Room» не получает «Комната 1» второй раз"""
    assert run(plan([('Room', rc(0, 0, 3, 3)), ('1ж', rc(4, 0, 3, 3))]), True)[0] == ['Комната 2', 'Комната 1']


def test_obshchiy_schet_s_perevodom():
    assert run(plan([('Room', rc(0, 0, 3, 3)), ('~Room', rc(4, 0, 3, 3))]), True)[0] == ['Комната 1', 'Комната 2']


# ── прежнее поведение и чистота ─────────────────────────────────────────────────────────────────

def test_ishodnyj_plan_i_geometriya_ne_menyayutsya():
    p = plan(COR, opens=WIN + [('door', (1, 1.3))], furn=[('bed-double', (1, 2))])
    before = json.dumps(p, sort_keys=True)
    new, _rep = NN.neutral(copy.deepcopy(p), False)
    NN.neutral(p, True)
    assert json.dumps(p, sort_keys=True) == before
    assert [r['polygon'] for r in new['levels'][0]['rooms']] == [r['polygon'] for r in p['levels'][0]['rooms']]


def test_bez_dogadok_room_signs_kak_ranshe():
    """room_signs (E8) — та же форма ответа: None без окон; ключи прежние + nbrs"""
    p = plan([('Room', rc(0, 0, 3, 3))], opens=[('door', (1, -0.1))])
    assert NN.room_signs(p, p['levels'][0]) is None
    p = plan([('Room', rc(0, 0, 3, 3))], opens=[('window', (1, -0.1))])
    s = NN.room_signs(p, p['levels'][0])
    assert set(s[0]) == {'window', 'entry', 'narrow', 'doors', 'nbrs'} and s[0]['window'] is True
