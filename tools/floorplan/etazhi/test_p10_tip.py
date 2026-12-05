"""Отладка 174, шаг Б — П10 по ТИПУ подписи читателя (Fable otvet-75 шаг Б; разбор otladka/p10-diagnoz; условия до счёта — otladka/OZHIDANIE-shag-B-p10.md, директор router 29.11).
1) тип balcony/loggia → полоса балкона p10.by_label_type.band_balcony 0,75…5,0; 2) тип wardrobe/storage → П10 не звонит, справка «П10п · малое подсобное»; 3) прочие и без типа — как до шага.
Тип идёт к сторожу тем же путём, что цифра: ru_eval.Lab — кортеж (x, y, площадь) с атрибутом .typ. Ключа нет → П10 побайтно прежний, П10п не пишется.
Синтетика, $0, без сети и чужих папок; правила — свой storozh_rules.json. Геометрия настоящая (get_rooms → room_ratios → f7g → f10/f10s), привязка подписей — тождественная T.
Запуск: python tools/floorplan/etazhi/test_p10_tip.py (нужны numpy, pillow, shapely)."""
import copy
import json
import os
import pickle
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for _name in ('nc_eval', 'neutral_names', 'words_on_sheet', 'vetka_a_eval', 'vetka_a_cmp_bd'):      # модули чужих папок: в CI их нет, этим проверкам они не нужны
    sys.modules.setdefault(_name, types.ModuleType(_name))
os.environ['SB_RULES'] = HERE + '/storozh_rules.json'      # правила — свои, из репо
os.environ['LABELS_SRC'] = 'labels5'
import storozh as S  # noqa: E402

assert os.path.abspath(S.__file__) == os.path.join(HERE, 'storozh.py'), 'импортирован не рабочий storozh: %s' % S.__file__
RE = S.RE
Lab = RE.Lab

fails = []
n = 0


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + info) if info else ''))
    if not ok:
        fails.append(name)


T = {'ax': 1.0, 'bx': 0.0, 'ay': 1.0, 'by': 0.0}          # подписи уже в метрах плана
R0 = S.RULES
OFF = copy.deepcopy(R0)
OFF['p10'].pop('by_label_type', None)
UTIL = copy.deepcopy(R0)                                   # шаг Б1: в ветке п.2 выключен (utility_types: []); механизм п.2 проверяем на копии правил со списком шага Б
UTIL['p10']['by_label_type']['utility_types'] = ['wardrobe', 'storage']


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def flat(small=(5, 3, 9, 4), name='Комната 4'):
    """3 комнаты (18 / 12 / 10 м², цифры = площадям → норма 1) + малая комната с номером вместо имени (как после чистки); стен нет → внутренняя площадь = контур"""
    rooms = [{'id': 'A', 'name': 'Комната 1', 'polygon': box(0, 0, 6, 3)},
             {'id': 'B', 'name': 'Комната 2', 'polygon': box(6, 0, 10, 3)},
             {'id': 'C', 'name': 'Кухня', 'polygon': box(0, 3, 5, 5)},
             {'id': 'D', 'name': name, 'polygon': box(*small)}]
    return {'units': 'm', 'levels': [{'rooms': rooms, 'walls': [], 'openings': []}]}


def lab(x0, y0, x1, y1, v, typ=None):
    return Lab((x0 + x1) / 2.0, (y0 + y1) / 2.0, v, typ)


BASE = [lab(0, 0, 6, 3, 18.0, 'living'), lab(6, 0, 10, 3, 12.0, 'bedroom'), lab(0, 3, 5, 5, 10.0, 'kitchen')]


def p10(small, digit, typ, rules=None, name='Комната 4'):
    """→ (П10, текст, П10п, текст, q малой комнаты)"""
    S.RULES = rules or R0
    try:
        pl = flat(small, name)
        rooms = S.get_rooms(pl, 1.0)
        _p7, _r7, det = S.f7g(pl, rooms, 1.0, BASE + [lab(*small, digit, typ)], T)
        a, ta = S.f10(det)
        b, tb = S.f10s(det)
        return a, ta, b, tb, det['qmap'][3]
    finally:
        S.RULES = R0


# --- правила ---
tb = R0['p10'].get('by_label_type') or {}
check('R1 storozh_rules.json p10.by_label_type: балкон [balcony, loggia], подсобные [] (Б1: п.2 выключен, _why_utility_types с OZHIDANIE-shag-B1), полоса балкона 0,75…5,0, _why с OZHIDANIE-shag-B-p10; прочее в p10/p7g прежнее',
      tb.get('balcony_types') == ['balcony', 'loggia'] and tb.get('utility_types') == [] and 'OZHIDANIE-shag-B1' in tb.get('_why_utility_types', '')
      and tb.get('band_balcony') == {'lo': 0.75, 'hi': 5.0}
      and 'OZHIDANIE-shag-B-p10' in tb.get('_why', '') and R0['p10']['max_label_m2'] == 6.0 and R0['p7g']['band'] == {'lo': 0.75, 'hi': 1.5}, json.dumps(tb, ensure_ascii=False)[:100])
H = R0['hard_by_model']
check('R2 П10п нет в жёстких ни у одной модели (справка), П10 жёсткий как был', all('П10п' not in v for k, v in H.items() if not k.startswith('_'))
      and all('П10' in H[m] for m in ('opus', 'gpt', 'other')), str({k: v for k, v in H.items() if not k.startswith('_')}))

# --- тип доходит тем же путём, что цифра ---
L = Lab(1.0, 2.0, 3.4, 'balcony')
x, y, a = L
check('W1 Lab — кортеж из 3: распаковка, индексы, равенство с (x, y, a), тип .typ', (x, y, a) == (1.0, 2.0, 3.4) and len(L) == 3 and L == (1.0, 2.0, 3.4) and L[2] == 3.4 and L.typ == 'balcony')
L2, L3 = copy.deepcopy(L), pickle.loads(pickle.dumps(L))
check('W2 копия и pickle сохраняют тип', L2 == L and L2.typ == 'balcony' and L3 == L and L3.typ == 'balcony', '%r %r' % (getattr(L2, 'typ', '?'), getattr(L3, 'typ', '?')))
d = {'rooms': [{'pt': [500, 250], 'area_m2': 2.4, 'type': 'balcony'}, {'pt': [100, 100], 'area_m2': 18.0, 'type': 'living'}, {'pt': [900, 900], 'area_m2': 5.0}]}
g = RE._labels_of(d, 'grid1000', (2000, 1000), 't-grid')
check('W3 _labels_of grid1000: пересчёт в пиксели прежний, тип у каждой подписи (нет типа → None)', g == [(1000.0, 250.0, 2.4), (200.0, 100.0, 18.0), (1800.0, 900.0, 5.0)]
      and [v.typ for v in g] == ['balcony', 'living', None], str([(tuple(v), v.typ) for v in g]))
g0 = RE._labels_of(d)
check('W4 _labels_of без рамки: как раньше + тип', g0 == [(500.0, 250.0, 2.4), (100.0, 100.0, 18.0), (900.0, 900.0, 5.0)] and g0[0].typ == 'balcony')
rooms = S.get_rooms(flat(), 1.0)
rr = S.room_ratios(flat(), rooms, 1.0, BASE + [lab(5, 3, 9, 4, 2.0, 'balcony')], T)
check('W5 room_ratios: у комнаты тип её подписи', [r.get('тип') for r in rr] == ['living', 'bedroom', 'kitchen', 'balcony'], str([r.get('тип') for r in rr]))
own, _f, _e = S.own_labels(rooms, BASE + [lab(5, 3, 9, 4, 2.0, 'balcony')], T, None)
dl, _dr = S.drop_total_labels(own, 42.0)
check('W6 own_labels / drop_total_labels отдают те же подписи с типом', [v.typ for v in own] == ['living', 'bedroom', 'kitchen', 'balcony'] and [v.typ for v in dl] == ['living', 'bedroom', 'kitchen', 'balcony'])

# --- п.1 тип balcony/loggia → полоса балкона ---
a, ta, b, tb_, q = p10((5, 3, 9, 4), 2.0, 'balcony')
check('B1 балкон по типу, 4,0 при цифре 2,0 (q 2,0, приведённая ×0,5) → П10 НЕ звонит (внутри 0,75…5,0); П10п не пишется', a is True and abs(q - 2.0) < 1e-6 and b is None, ta)
a, ta, b, tb_, q = p10((5, 3, 7.2, 4), 3.4, 'loggia')
check('B2 лоджия по типу, 2,2 при цифре 3,4 (q ≈ 0,65) → П10 звонит, в тексте тип и полоса балкона', a is False and q < 0.75 and 'тип подписи «loggia», полоса балкона 0.75…5.00' in ta, ta)
a, ta, b, tb_, q = p10((5, 3, 9.2, 4), 0.8, 'balcony')
check('B3 балкон по типу, q 5,25 > 5,0 → П10 звонит', a is False and q > 5.0, ta)
a, ta, *_ = p10((5, 3, 9, 4), 2.0, 'Balcony ')
check('B4 тип без учёта регистра и пробелов', a is True, ta)

# --- Б1: п.2 в ветке выключен ключом (utility_types: []) → гардероб/кладовая как до шага Б, в справку не уходит ---
for typ, sm, dg in (('storage', (5, 3, 9, 4), 1.5), ('wardrobe', (5, 3, 6.4, 4), 2.31)):
    a, ta, b, tb_, q = p10(sm, dg, typ)
    a0, ta0, _b0, _tb0, _q0 = p10(sm, dg, typ, OFF)
    check('U0 Б1: %s по типу вне полосы (q %.2f) → П10 звонит, текст побайтно как без ключа; П10п не пишется (не уходит в справку)' % (typ, q),
          a is False and a0 is False and ta == ta0 and b is None and tb_ == 'малых подсобных по типу подписи нет', '%s | %s' % (ta, tb_))

# --- п.2 механизм (копия правил UTIL со списком шага Б): тип wardrobe/storage → не звонит, справка П10п ---
a, ta, b, tb_, q = p10((5, 3, 9, 4), 1.5, 'storage', UTIL)
check('U1 [UTIL] кладовая по типу, q ≈ 2,67 → П10 НЕ звонит; П10п = «нет» со строкой «малое подсобное: 1»', a is True and b is False and tb_.startswith('малое подсобное: 1 — «Комната 4» (тип подписи «storage»)'), '%s | %s' % (ta, tb_))
a, ta, b, tb_, q = p10((5, 3, 6.4, 4), 2.31, 'wardrobe', UTIL)
check('U2 [UTIL] гардероб по типу, q ≈ 0,61 → П10 НЕ звонит; П10п «малое подсобное: 1»', a is True and b is False and 'wardrobe' in tb_, tb_)
a, ta, b, tb_, q = p10((5, 3, 7, 4), 2.0, 'wardrobe', UTIL)
check('U3 [UTIL] гардероб в полосе (q 1,0) → П10 да, П10п да («в норме»)', a is True and b is True and 'в норме: 1' in tb_, tb_)
bad, info = S.split_features([('П10п', 'малое подсобное: 1 — x', False)], 'opus', 'легло', R0)
bad2, info2 = S.split_features([('П10п', 'x', False)], 'other', 'легло', R0)
check('U4 П10п у opus и other — справка, не звонок', bad == [] and [v[0] for v in info] == ['П10п'] and bad2 == [] and [v[0] for v in info2] == ['П10п'])
g = S.finish({'класс': 'с подписями'}, bad, info, 'легло', R0)
check('U5 лист только с П10п — без звонка', g['звонки'] == [] and not S.verdict(g).startswith('звонок'), S.verdict(g))

# --- п.3 прочие типы и без типа — как до шага ---
for typ in ('hall', None):
    a, ta, b, tb_, q = p10((5, 3, 9, 4), 2.0, typ)
    a0, ta0, b0, tb0, _q = p10((5, 3, 9, 4), 2.0, typ, OFF)
    check('P3 тип %s, q 2,0 → П10 звонит, текст побайтно как без ключа; П10п не пишется' % typ, a is False and a0 is False and ta == ta0 and b is None,
          ta)
a, ta, *_ = p10((5, 3, 9, 4), 2.0, 'balcony', name='Спальня')
check('P4 комната с именем (не «Комната N») — П10 её не смотрит, как раньше', a is True, ta)
a, ta, *_ = p10((5, 3, 9, 6), 7.0, 'hall')
check('P5 цифра 7,0 > 6 м² — П10 не смотрит, как раньше', a is True, ta)

# --- −КОНТРОЛЬ: ключа нет → П10 прежний для любых типов, П10п выключен ---
a, ta, b, tb_, q = p10((5, 3, 9, 4), 2.0, 'balcony', OFF)
check('K1 −КОНТРОЛЬ: без ключа балкон по типу q 2,0 → П10 звонит, текст прежний', a is False and ta == 'комната вне контура? «Комната 4»: малая безымянная, на листе 2.0 м², в ответе 4.0 (балкон/лоджия?)', ta)
a, ta, b, tb_, q = p10((5, 3, 9, 4), 1.5, 'storage', OFF)
check('K2 −КОНТРОЛЬ: без ключа кладовая q 2,67 → П10 звонит, П10п = None (не пишется)', a is False and b is None and 'выключен' in tb_, tb_)
a, ta, b, tb_, q = p10((5, 3, 7, 4), 2.0, 'balcony', OFF)
check('K3 −КОНТРОЛЬ: без ключа в полосе — «нет малых безымянных комнат вне нормы»', a is True and ta == 'нет малых безымянных комнат вне нормы', ta)
check('K4 −КОНТРОЛЬ: f10 без деталей → None, как раньше', S.f10({}) == (None, 'нет комнат с цифрой листа') and S.f10s({})[0] is None)

# --- «Помещение N»: безымянная лишняя только без своей подписи внутри контура (T-20261204-68) ---
def p10_tochka(name, tochka):
    """малая комната 5..9 × 3..4 (4 м²), её цифра 2,0 стоит в точке tochka → (П10, текст, подпись внутри)"""
    pl = flat((5, 3, 9, 4), name)
    rooms = S.get_rooms(pl, 1.0)
    _p7, _r7, det = S.f7g(pl, rooms, 1.0, BASE + [Lab(tochka[0], tochka[1], 2.0, None)], T)
    a, ta = S.f10(det)
    return a, ta, [r['внутри'] for r in det['rr'] if r['j'] == 3]


VNUTRI, SNARUZHI = (7.0, 3.5), (7.0, 4.1)                  # вторая — в 0,1 м за краем: в допуске привязки 0,15, но не внутри
for nm in ('Помещение 4', 'Помещение', 'помещение 12'):
    a, ta, v = p10_tochka(nm, VNUTRI)
    check('P1 «%s» со своей подписью внутри контура → П10 не звонит' % nm, v == [True] and a is True, ta)
    a, ta, v = p10_tochka(nm, SNARUZHI)
    check('P2 −КОНТРОЛЬ: «%s», подпись отнесена по допуску (снаружи контура) → П10 звонит' % nm, v == [False] and a is False and nm in ta, '%s %s' % (v, ta))
for nm in ('Комната 4', '4'):
    a, ta, v = p10_tochka(nm, VNUTRI)
    check('P3 −КОНТРОЛЬ: «%s» с подписью внутри → П10 звонит, как был' % nm, v == [True] and a is False, ta)

print('ИТОГ: %d проверок, красных %d' % (n, len(fails)))


def test_p10_tip():
    """для pytest: все проверки выше выполнены при импорте; красные — список"""
    assert not fails, fails


if __name__ == '__main__':
    sys.exit(1 if fails else 0)
