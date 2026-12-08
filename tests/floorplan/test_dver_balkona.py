"""Дверь балкона/лоджии, которой нет на плане, ставит код (T-20261130-dver-balkona; владелец TG 2730 голос + 2732: «Надо автоматом исправлять если косяк и на служебной
писать. Просто только если двери нет делать и справа от окна делать, если места нет — тогда слева»; TG 2744 «если пишут — стоит включить»; `tools/floorplan/etazhi/dver_balkona.py`).
Без сети, моделей и данных DEV (CI, job planner).
  + балкон без двери, на общей стене окно → дверь ВПЛОТНУЮ СПРАВА от окна (взгляд из комнаты на балкон; проверка геометрией на поворотах плана 0/90/180/270°);
    справа не влезла → слева; окна на общей стене нет → середина свободного места; места нет совсем → не ставим, строка в заметки; ширина 0,7 м, не влезла — до 0,6 м;
  − на общей стене уже есть дверь / проход / проём → тот же объект плана, заметок нет; выключатель выкл → тот же объект; не балкон → не трогаем;
  = балкон по подписи читателя листа (`ulichnye`, имя Opus «5.53 м²»); сантиметры = метры; план для 3D: дверь доходит до итога (plan_to_result), контракт чист;
    флаг итога и строка служебного режима — по `dobavlennye`; сквозной `plan_pravila.primenit`: имена, пометка use, окна, дверь — одним проходом."""
import copy
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import dver_balkona as DB  # noqa: E402
import okna_balkona as OB  # noqa: E402
import plan_pravila as PP  # noqa: E402
import plan_to_result as PTR  # noqa: E402
import try_etazhi as TE  # noqa: E402

VKL = dict(DB.PRAVILA, enabled=True)
VYKL = dict(DB.PRAVILA, enabled=False)


def sq(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def plan(ops=None, units='m', name='Балкон', bal=None, rot=0, use=None):
    """Комната A 4×4 (0..4, «Гостиная»); балкон B 4×2 под ней (y 4,3..6,3; между контурами 0,3 м — стена w_sh на y=4,15, вид `exterior`, как у ответов Opus); наружные стены
    балкона w_bot/w_l/w_r. Проёмы — `ops` (offset/width — метры от `from` стены w_sh, x растёт вправо). `rot` — поворот ВСЕГО плана на rot° (без отражения)."""
    s = 100.0 if units == 'cm' else 1.0
    turn = {0: lambda x, y: (x, y), 90: lambda x, y: (-y, x), 180: lambda x, y: (-x, -y), 270: lambda x, y: (y, -x)}[rot]
    f = lambda pts: [[c * s for c in turn(x, y)] for x, y in pts]
    walls = [{'id': 'w_a_l', 'from': [0, 0], 'to': [0, 4.15], 'kind': 'exterior'}, {'id': 'w_a_r', 'from': [4, 0], 'to': [4, 4.15], 'kind': 'exterior'},
             {'id': 'w_a_t', 'from': [0, 0], 'to': [4, 0], 'kind': 'exterior'},
             {'id': 'w_sh', 'from': [0, 4.15], 'to': [4, 4.15], 'kind': 'exterior'},
             {'id': 'w_bot', 'from': [0, 6.3], 'to': [4, 6.3], 'kind': 'exterior'}, {'id': 'w_l', 'from': [0, 4.15], 'to': [0, 6.3], 'kind': 'exterior'},
             {'id': 'w_r', 'from': [4, 4.15], 'to': [4, 6.3], 'kind': 'exterior'}]
    walls = [dict(w, **{'from': f([w['from']])[0], 'to': f([w['to']])[0]}) for w in walls]
    ops = [dict(o, offset=o['offset'] * s, width=o['width'] * s) for o in (ops or [])]
    room_b = {'id': 'B', 'name': name, 'polygon': f(sq(0, 4.3, 4, 6.3)), **({'use': use} if use else {}), **(bal or {})}
    rooms = [{'id': 'A', 'name': 'Гостиная', 'polygon': f(sq(0, 0, 4, 4))}, room_b]
    return {'version': 'plan.v1', 'units': units, 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops, 'rooms': rooms}]}


def window(offset, width=1.0, oid='win_a'):
    return {'id': oid, 'wall': 'w_sh', 'type': 'window', 'offset': offset, 'width': width}


def postavlennye(p):
    return [o for o in p['levels'][0]['openings'] if o.get('src') == DB.SRC]


def centr(p, o):
    """Центр проёма в координатах плана (через стену) — для проверки «справа/слева» геометрией."""
    w = next(w for w in p['levels'][0]['walls'] if w['id'] == o['wall'])
    (ax, ay), (bx, by) = w['from'], w['to']
    L = math.hypot(bx - ax, by - ay)
    t = (o['offset'] + o['width'] / 2) / L
    return ax + (bx - ax) * t, ay + (by - ay) * t


def storona_geometriej(p, dver, okno):
    """+1 — дверь справа от окна, −1 — слева, для человека, стоящего в комнате A лицом к балкону B (план: x вправо, y вниз)."""
    ca = [sum(x for x, _ in r['polygon']) / 4 for r in p['levels'][0]['rooms']], [sum(y for _, y in r['polygon']) / 4 for r in p['levels'][0]['rooms']]
    (ax, ay), (bx, by) = (ca[0][0], ca[1][0]), (ca[0][1], ca[1][1])
    dx, dy = bx - ax, by - ay                               # взгляд: из A на B
    rx, ry = -dy, dx                                        # справа от смотрящего (y вниз)
    (cx, cy), (kx, ky) = centr(p, dver), centr(p, okno)
    return 1 if (cx - kx) * rx + (cy - ky) * ry > 0 else -1


def test_json_vykl_po_slovu_vladelca_u_kazhdogo_poroga_why():
    d = json.loads((Path(DB.__file__).resolve().parent / 'dver_balkona.json').read_text(encoding='utf-8'))
    assert d['enabled'] is False and d['_why'] and 'TG 4562' in d['_enabled_why']
    assert all(('_' + k + '_why') in d for k in d if not k.startswith('_') and k != 'enabled')
    assert d['shirina_m'] == 0.7 and d['min_shirina_m'] == 0.6 and d['zazor_okna_m'] == 0.0


@pytest.mark.parametrize('rot', [0, 90, 180, 270])
def test_plyus_dver_vplotnuyu_sprava_ot_okna(rot):
    src = plan([window(1.5, 1.0)], rot=rot)
    raw = json.dumps(src, sort_keys=True)
    notes = []
    p = DB.primenit(src, notes, VKL)
    assert p is not src and json.dumps(src, sort_keys=True) == raw                    # вход не изменён
    d = postavlennye(p)
    assert len(d) == 1 and d[0]['type'] == 'door' and d[0]['wall'] == 'w_sh' and d[0]['storona'] == 'right' and d[0]['komnata'] == 'B'
    assert abs(d[0]['width'] - 0.7) < 1e-6
    okno = p['levels'][0]['openings'][0]
    assert storona_geometriej(p, d[0], okno) == 1                                      # справа — геометрией, при любом повороте плана
    near = min(abs(d[0]['offset'] - (okno['offset'] + okno['width'])), abs(d[0]['offset'] + d[0]['width'] - okno['offset']))
    assert near < 1e-6                                                                 # вплотную к окну
    assert p['levels'][0]['openings'][0] == okno and p['levels'][0]['openings'][-1] == d[0]    # в конец списка
    assert len(notes) == 1 and 'добавлена кодом справа от окна' in notes[0]


def test_sleva_kogda_sprava_ne_vlezlo():
    src = plan([window(2.6, 1.2)])                          # правая сторона (x убывает: от 2,6 до угла 0) — 2,6 м есть, но окно у ПРАВОГО края: ставим окно у x=0 (offset 0)
    src['levels'][0]['openings'] = [window(0.05, 1.2)]      # справа от окна (в сторону x=0) места нет — слева влезает
    p = DB.primenit(src, [], VKL)
    d = postavlennye(p)
    assert len(d) == 1 and d[0]['storona'] == 'left'
    assert storona_geometriej(p, d[0], p['levels'][0]['openings'][0]) == -1


def test_uzkaya_dver_do_0_6_esli_0_7_ne_vlezlo():
    src = plan([window(0.0, 1.0), window(1.65, 2.35, 'win_b')])    # между окнами 0,65 м (минус отступ 0,04 с одной стороны от угла нет — стыки с окнами вплотную) → 0,7 не влезает
    p = DB.primenit(src, [], VKL)
    d = postavlennye(p)
    assert len(d) == 1 and 0.6 - 1e-6 <= d[0]['width'] < 0.7 and d[0]['storona'] in ('right', 'left')


def test_net_okna_seredina_svobodnogo_mesta():
    p = DB.primenit(plan([]), [], VKL)
    d = postavlennye(p)
    assert len(d) == 1 and d[0]['storona'] == 'middle' and abs(d[0]['width'] - 0.7) < 1e-6
    assert abs(d[0]['offset'] + d[0]['width'] / 2 - 2.0) < 0.05                       # середина общей стены 4 м


def test_mesta_net_sovsem_ne_stavim_zametka():
    src = plan([window(0.0, 1.9, 'wa'), window(2.0, 2.0, 'wb')])                       # щель 0,1 м — меньше min_shirina
    notes = []
    p = DB.primenit(src, notes, VKL)
    assert p is src and len(notes) == 1 and 'места на общей стене нет' in notes[0]


@pytest.mark.parametrize('tip', ['door', 'passage', 'opening'])
def test_minus_dver_uzhe_est_molchim(tip):
    src = plan([window(0.3, 1.0), {'id': 'd_bal', 'wall': 'w_sh', 'type': tip, 'offset': 2.6, 'width': 0.9}])
    notes = []
    assert DB.primenit(src, notes, VKL) is src and notes == []


def test_minus_vykluchatel_i_ne_balkon():
    src = plan([window(1.5)])
    assert DB.primenit(src, [], VYKL) is src
    ne_bal = plan([window(1.5)], name='Кладовая')
    notes = []
    assert DB.primenit(ne_bal, notes, VKL) is ne_bal and notes == []                   # обычная комната без двери — не наше дело


def test_ravno_balkon_po_podpisi_chitatelya_i_use():
    src = plan([window(1.5)], name='5.53 м²')
    assert DB.primenit(src, [], VKL) is src                                            # имя Opus без слова, подписей нет — не трогаем
    assert len(postavlennye(DB.primenit(src, [], VKL, ulichnye={'B'}))) == 1          # читатель листа назвал балконом
    assert len(postavlennye(DB.primenit(plan([window(1.5)], name='5.53 м²', use='balcony'), [], VKL))) == 1       # пометка use (plan_pravila.pometit_ulicu)
    assert len(postavlennye(DB.primenit(plan([window(1.5)], name='Кладовая', bal={'ceiling': False}), [], VKL))) == 1


def test_edinicy_santimetry_to_zhe():
    pm, pc = DB.primenit(plan([window(1.5)]), [], VKL), DB.primenit(plan([window(1.5)], units='cm'), [], VKL)
    a, b = postavlennye(pm)[0], postavlennye(pc)[0]
    assert (a['wall'], round(a['offset'], 3), round(a['width'], 3), a['storona']) == (b['wall'], round(b['offset'] / 100, 3), round(b['width'] / 100, 3), b['storona'])


def test_dobavlennye_flag_i_stroka_sluzhebnogo():
    src = plan([window(1.5)], name='Лоджия')
    p = DB.primenit(src, [], VKL)
    assert DB.dobavlennye(src) == [] and DB.dobavlennye(p) == [{'storona': 'right', 'komnata': 'Лоджия'}]
    assert DB.dobavlennye({}) == [] and DB.dobavlennye(None) == []
    assert TE.ispravleno_kodom({'plan': '/net/takogo'}) == []                          # план не прочитался — итог не роняем


def test_ispravleno_kodom_iz_fajla_plana(tmp_path):
    f = tmp_path / 'plan-clean.json'
    f.write_text(json.dumps(DB.primenit(plan([window(1.5)], name='Лоджия'), [], VKL)), encoding='utf-8')
    assert TE.ispravleno_kodom({'plan': str(f)}) == [{'chto': 'dver_balkona', 'storona': 'right', 'komnata': 'Лоджия'}]
    f.write_text(json.dumps(plan([window(1.5)])), encoding='utf-8')
    assert TE.ispravleno_kodom({'plan': str(f)}) == []


def test_dver_dohodit_do_plana_dlya_3d_i_kontrakt_chist():
    src = plan([window(1.5)])
    p = DB.primenit(src, [], VKL)
    pa, pb = PTR.convert_level(src['levels'][0], 100.0, 0, []), PTR.convert_level(p['levels'][0], 100.0, 0, [])
    assert sum(1 for o in pb['openings'] if o['kind'] == 'door') == sum(1 for o in pa['openings'] if o['kind'] == 'door') + 1
    assert PTR.check_result({'version': 1, 'units': 'cm', 'panels': [pb]}) == []


def plan_naruzhnaya_vdol_oboih(stena_do_konca=False):
    """Лист 5c2F44 (T-20261202-10 ч.3): полоса B 4,4 м² над комнатой A, контуры встык (y = 1,6); наружная стена w_r идёт вдоль ОБЕИХ комнат с одной стороны (x = 3,875);
    перегородка между ними w_sh — только 15 % ширины (`stena_do_konca` — по всей ширине)."""
    walls = [{'id': 'w_r', 'from': [3.875, 0.225], 'to': [3.875, 3.96], 'kind': 'exterior'}, {'id': 'w_l', 'from': [0.125, 3.96], 'to': [0.125, 0.225], 'kind': 'exterior'},
             {'id': 'w_top', 'from': [0.125, 0.225], 'to': [3.875, 0.225], 'kind': 'exterior'},
             {'id': 'w_sh', 'from': [0.125 if stena_do_konca else 3.3, 1.6], 'to': [3.875, 1.6], 'kind': 'interior'}]
    rooms = [{'id': 'A', 'name': 'Комната', 'polygon': sq(0.125, 1.6, 3.875, 3.96)}, {'id': 'B', 'name': '', 'polygon': sq(0.125, 0.225, 3.875, 1.6)}]
    return {'version': 'plan.v1', 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': [], 'rooms': rooms}]}


def test_dver_ne_stavitsya_v_naruzhnuyu_stenu_vdol_oboih_komnat():
    p = DB.primenit(plan_naruzhnaya_vdol_oboih(), [], VKL, ulichnye={'B'})
    assert all(o['wall'] != 'w_r' for o in postavlennye(p))                       # было: «общая стена w_r» — дверь на offset 0,99 прямо в наружной стене (5c2F44)
    p2 = DB.primenit(plan_naruzhnaya_vdol_oboih(stena_do_konca=True), [], VKL, ulichnye={'B'})
    dv = postavlennye(p2)
    assert len(dv) == 1 and dv[0]['wall'] == 'w_sh'                               # настоящая общая стена — дверь там


def test_skvoznoj_plan_pravila_pometka_okna_i_dver_odnim_prohodom(monkeypatch):
    """Безымянный Opus-балкон «5.53 м²»: строка читателя «Лоджия» (две площади) → use=balcony → окна по наружным стенам → дверь справа от окна общей стены.
    Окна балкона кодом ВЫКЛ (T-20261207-26, TG 4397): по json репо окон кода нет, дверь ставится как была; ниже — тот же путь с включённым правилом окон."""
    monkeypatch.setitem(DB.PRAVILA, 'enabled', True)                                   # на /try ВЫКЛ (TG 4562) — тест включает сам
    src = plan([window(1.5)], name=' 4')
    stroki = {'B': {'ulica': True, 'imya': 'Лоджия', 'koef': 0.512, 'dve': '4,1/2,1', 'bez_podpisi': True}}
    pv, *_ = PP.primenit(src, '', None, None, podpisi='', ulichnye=None, stroki=stroki)
    assert not any(o.get('src') == OB.SRC for o in pv['levels'][0]['openings'])          # выкл — окон кодом нет
    assert len(postavlennye(pv)) == 1 and postavlennye(pv)[0]['storona'] == 'right'
    monkeypatch.setitem(OB.PRAVILA, 'enabled', True)
    p, _h, _s, notes = PP.primenit(src, '', None, None, podpisi='', ulichnye=None, stroki=stroki)
    b = next(r for r in p['levels'][0]['rooms'] if r['id'] == 'B')
    assert b['use'] == 'balcony' and b['name'] == 'Лоджия'
    assert sum(1 for o in p['levels'][0]['openings'] if o.get('src') == OB.SRC) == 3     # окна по наружным стенам
    assert len(postavlennye(p)) == 1 and postavlennye(p)[0]['storona'] == 'right'
    assert any('дверь балкона' in n for n in notes) and any('улица по листу' in n for n in notes)
    p0, *_ = PP.primenit(src, '', None, None, podpisi='', ulichnye=None, stroki=None)    # без строк читателя балкон не виден — ни окон, ни двери
    assert postavlennye(p0) == [] and not any(o.get('src') == OB.SRC for o in p0['levels'][0]['openings'])
