"""Отладка 174, шаг В′ — П7с прощает ребро контура без стены только парам комнат по группам (Fable otvet-79; разбор otladka/p7s-pary; условия до счёта — otladka/OZHIDANIE-shag-V2.md, директор router 29.11).
open_pair_ok(тип А, тип Б, narrow): обе проходные, или одна подсобная, а вторая не санузел/ванная/туалет и не балкон; жилая, закрытые (кроме пары с подсобной), балкон, неизвестен — не прощаются.
narrow — ещё без пар прихожая/коридор/холл ↔ кухня/кухня-гостиная/гостиная/столовая. Тип: цифра читателя (ru_eval.Lab.typ → room_ratios) → имя после чистки → неизвестен.
Проверки: группы (2+ случая на каждую), узкий/широкий на прихожая↔кухня, неизвестен — не прощать, геометрия f7s, тип через f7g (настоящий путь цифры),
−контроль: ключ выкл = шаг В побайтно (П7с и текст на 4 листах = сохранённый guard.json шага В), 4 листа разбора § 4 (perm-10709521, kazan-14739051, krasnodar-12288419, novosibirsk-14366779) — как в таблице.
Синтетика + фикстура fixtures/p7s_v2/chetyre_lista.json (план после чистки, тип читателя, П7с шага В), $0, без сети и чужих папок; правила — свой storozh_rules.json.
Запуск: python tools/floorplan/etazhi/test_shag_v2_p7s.py (нужны numpy, pillow, shapely)."""
import copy
import json
import os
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
Lab = S.RE.Lab
R0 = S.RULES
FIX = HERE + '/fixtures/p7s_v2/chetyre_lista.json'

fails = []
n = 0


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + info) if info else ''))
    if not ok:
        fails.append(name)


def rules(enabled=True, narrow=False, drop=False):
    r = copy.deepcopy(R0)
    if drop:
        r['p7s'].pop('open_pairs', None)
    else:
        r['p7s']['open_pairs']['enabled'] = enabled
        r['p7s']['open_pairs']['narrow'] = narrow
    return r


# ---------------------------------------------------------------- 0. ключи — как в OZHIDANIE-shag-V2 (одно место)
op = R0['p7s']['open_pairs']
check('ключ p7s.open_pairs: enabled, narrow (широкий false / узкий true), _why', op.get('enabled') is True and isinstance(op.get('narrow'), bool) and 'otvet-79' in op.get('_why', ''),
      'narrow %s' % op.get('narrow'))
check('группы — как в OZHIDANIE', {g: set(v) for g, v in op['groups'].items()} == {
    'проходные': {'кухня', 'кухня-гостиная', 'гостиная', 'столовая', 'прихожая', 'коридор', 'холл'}, 'подсобные': {'гардероб', 'кладовая', 'ниша'},
    'закрытые': {'санузел', 'ванная', 'туалет', 'спальня'}, 'жилая': {'жилая'}, 'балкон': {'балкон'}})
check('open_shared шага В не тронут', R0['p7s']['open_shared'].get('enabled') is True and R0['p7s']['open_shared'].get('min_rest_m') == 1.0 and R0['p7s']['min_share'] == 0.7)

# ---------------------------------------------------------------- 1. open_pair_ok по группам (широкий, узкий)
CASES = [  # (А, Б, широкий, узкий, что)
    ('кухня', 'гостиная', True, True, 'проходные ↔ проходные'),
    ('кухня', 'кухня-гостиная', True, True, 'проходные ↔ проходные'),
    ('прихожая', 'коридор', True, True, 'проходные ↔ проходные (обе — сторона прихожей)'),
    ('прихожая', 'кухня', True, False, 'прихожая ↔ кухня — узкий не прощает'),
    ('коридор', 'столовая', True, False, 'коридор ↔ столовая — узкий не прощает'),
    ('холл', 'гостиная', True, False, 'холл ↔ гостиная — узкий не прощает'),
    ('гардероб', 'спальня', True, True, 'подсобная ↔ спальня'),
    ('кладовая', 'жилая', True, True, 'подсобная ↔ жилая («вторая не санузел»)'),
    ('ниша', 'прихожая', True, True, 'подсобная ↔ проходная'),
    ('гардероб', 'кладовая', True, True, 'подсобная ↔ подсобная'),
    ('гардероб', 'санузел', False, False, 'подсобная ↔ санузел'),
    ('кладовая', 'ванная', False, False, 'подсобная ↔ ванная'),
    ('ниша', 'туалет', False, False, 'подсобная ↔ туалет'),
    ('гардероб', 'балкон', False, False, 'подсобная ↔ балкон'),
    ('спальня', 'гостиная', False, False, 'закрытая ↔ проходная'),
    ('санузел', 'коридор', False, False, 'закрытая ↔ проходная'),
    ('ванная', 'туалет', False, False, 'закрытая ↔ закрытая'),
    ('жилая', 'жилая', False, False, 'жилая ↔ жилая'),
    ('жилая', 'кухня', False, False, 'жилая ↔ проходная'),
    ('жилая', 'спальня', False, False, 'жилая ↔ закрытая'),
    ('балкон', 'кухня', False, False, 'балкон ↔ проходная'),
    ('балкон', 'балкон', False, False, 'балкон ↔ балкон'),
    (None, 'кухня', False, False, 'неизвестен ↔ проходная'),
    (None, 'гардероб', False, False, 'неизвестен ↔ подсобная'),
    ('кабинет', 'кухня', False, False, 'тип вне групп (кабинет) = неизвестен'),
    (None, None, False, False, 'неизвестен ↔ неизвестен'),
]
for a, b, w, u, what in CASES:
    got = (S.open_pair_ok(a, b, False), S.open_pair_ok(a, b, True), S.open_pair_ok(b, a, False), S.open_pair_ok(b, a, True))
    check('open_pair_ok %s ↔ %s (%s)' % (a, b, what), got == (w, u, w, u), 'широкий/узкий %s, ждали %s' % (got[:2], (w, u)))
check('узкий и широкий различают прихожая ↔ кухня', S.open_pair_ok('прихожая', 'кухня', False) is True and S.open_pair_ok('прихожая', 'кухня', True) is False)

# ---------------------------------------------------------------- 2. тип комнаты: читатель → имя после чистки → неизвестен
for nm, rt, exp in (('Ванная', 'kitchen', 'кухня'), ('Комната 3', 'bedroom', 'спальня'), ('Комната 2', 'living', 'гостиная'), ('Комната 4', 'hall', 'прихожая'),
                    ('Кухня-гостиная', None, 'кухня-гостиная'), ('Кухня', None, 'кухня'), ('Комната', None, 'жилая'), ('Комната 1', 'room', 'жилая'),
                    ('Санузел', 'xyz', 'санузел'), ('Гардеробная', None, 'гардероб'), ('Лоджия', None, 'балкон'), ('Кабинет', None, 'кабинет'), ('', None, None), ('7', None, None)):
    got = S.room_type(nm, rt)
    check('room_type(«%s», %s) = %s' % (nm, rt, exp), got == exp, 'вышло %s' % got)


# ---------------------------------------------------------------- 3. геометрия f7s: две комнаты, общее ребро 5 м без стены
def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def W(i, a, b):
    return {'id': 'w%d' % i, 'from': list(a), 'to': list(b), 'kind': 'interior'}


def plan2(na, nb):
    """А 2×5 и Б 4×5 рядом, между ними стены нет; сверху — санузел 6×3 за стеной. Доля А на стенах 9/14 = 0,64 (< 0,70), с прощённым ребром — 1,0; Б 13/18 = 0,72."""
    rooms = [{'id': 'A', 'name': na, 'polygon': box(0, 0, 2, 5)}, {'id': 'B', 'name': nb, 'polygon': box(2, 0, 6, 5)}, {'id': 'C', 'name': 'Санузел', 'polygon': box(0, 5, 6, 8)}]
    walls = [W(1, (0, 0), (6, 0)), W(2, (6, 0), (6, 5)), W(3, (6, 5), (0, 5)), W(4, (0, 5), (0, 0)), W(5, (6, 5), (6, 8)), W(6, (6, 8), (0, 8)), W(7, (0, 8), (0, 5))]
    return {'units': 'm', 'levels': [{'rooms': rooms, 'walls': walls, 'openings': []}]}


def f7s(plan, r, det=None):
    S.RULES = r
    try:
        return S.f7s(plan, S.get_rooms(plan, 1.0), 1.0, det)
    finally:
        S.RULES = R0


for na, nb, w, u in (('Кухня', 'Гостиная', True, True), ('Прихожая', 'Кухня', True, False), ('Комната', 'Кухня', False, False), ('Кабинет', 'Кухня', False, False),
                     ('Спальня', 'Гардероб', True, True), ('Санузел', 'Гардероб', False, False), ('Комната', 'Комната', False, False), ('7', 'Кухня', False, False)):
    pl = plan2(na, nb)
    gw, gu = f7s(pl, rules(narrow=False)), f7s(pl, rules(narrow=True))
    check('f7s «%s» | «%s»: широкий %s, узкий %s' % (na, nb, 'молчит' if w else 'звонит', 'молчит' if u else 'звонит'), (gw[0], gu[0]) == (w, u), '%s / %s' % (gw[1], gu[1]))
pl = plan2('Прихожая', 'Комната')
off, gone, v_like = f7s(pl, rules(enabled=False)), f7s(pl, rules(drop=True)), f7s(pl, rules())
check('ключ выкл: прощается любой сосед (как шаг В), ключа нет — то же', off[0] is True and off == gone, '%s | %s' % (off, gone))
check('ключ вкл: прихожая ↔ «Комната» (жилая) не прощается — звонит', v_like[0] is False and '«Прихожая»' in v_like[1], v_like[1])
pl = plan2('Кухня', 'Гостиная')
check('текст при ключе = формат шага В (одна строка, хвост «границы с соседом без стены не в счёте: 5.0 м»)', f7s(pl, rules()) == f7s(pl, rules(enabled=False)), f7s(pl, rules())[1])

# ---------------------------------------------------------------- 4. тип — настоящим путём цифры: Lab.typ → room_ratios (f7g) → f7s
T = {'ax': 1.0, 'bx': 0.0, 'ay': 1.0, 'by': 0.0}
for typs, exp, what in ((('living', 'kitchen'), True, 'читатель: гостиная ↔ кухня — прощается'), ((None, None), False, '«Комната N» без типа читателя — жилая, звонит'),
                        (('bedroom', 'kitchen'), False, 'читатель: спальня ↔ кухня — звонит')):
    pl = plan2('Комната 1', 'Комната 2')
    rooms = S.get_rooms(pl, 1.0)
    labs = [Lab(1.0, 2.5, 10.0, typs[0]), Lab(4.0, 2.5, 20.0, typs[1]), Lab(3.0, 6.5, 18.0, 'bathroom')]
    _p7, _r7, det = S.f7g(pl, rooms, 1.0, labs, T)
    got = f7s(pl, rules(), det)
    check('f7g → f7s: %s' % what, got[0] is exp and {x['j']: x.get('тип') for x in det['rr']}.get(0) == typs[0], '%s; rr %s' % (got[1], [(x['j'], x.get('тип')) for x in det['rr']]))

# ---------------------------------------------------------------- 5. 4 листа разбора p7s-pary § 4 (−контроль: ключ выкл = guard.json шага В побайтно)
fx = json.load(open(FIX, encoding='utf-8'))['листы']
check('фикстура: 4 листа разбора', sorted(fx) == ['kazan-14739051', 'krasnodar-12288419', 'novosibirsk-14366779', 'perm-10709521'], str(sorted(fx)))
for sid in sorted(fx):
    x = fx[sid]
    pl = x['plan']
    rooms = S.get_rooms(pl, 1.0)
    det = {'rr': [{'j': j, 'тип': x['тип_читателя'][r['name']]} for j, r in enumerate(rooms) if r['name'] in x['тип_читателя']]}
    off = f7s(pl, rules(enabled=False), det)
    check('%s: ключ выкл — П7с и текст = шаг В побайтно' % sid, [off[0], off[1]] == x['В'], '%r ≠ %r' % (off, x['В']))
    gw, gu = f7s(pl, rules(narrow=False), det), f7s(pl, rules(narrow=True), det)
    ew, eu = x['ожидание']['широкий'], x['ожидание']['узкий']
    check('%s: при ключе широкий %s, узкий %s (§ 4)' % (sid, 'молчит' if ew else 'звонит', 'молчит' if eu else 'звонит'), (gw[0], gu[0]) == (ew, eu), '%s | %s' % (gw[1], gu[1]))
k = fx['kazan-14739051']
pl = k['plan']
rooms = S.get_rooms(pl, 1.0)
det = {'rr': [{'j': j, 'тип': k['тип_читателя'][r['name']]} for j, r in enumerate(rooms) if r['name'] in k['тип_читателя']]}
g = f7s(pl, rules(narrow=True), det)
check('kazan-14739051: звонит спальня «Комната 3» (52 %), как в разборе', '«Комната 3» — 52 %' in g[1], g[1])

print('ИТОГ: %d проверок, красных %d' % (n, len(fails)))
sys.exit(1 if fails else 0)
