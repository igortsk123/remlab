"""Отладка 174, шаг Г (Fable otvet-75 шаг Г; условия otladka/OZHIDANIE-shag-G-p7.md; разбор otladka/p7-diagnoz/OTCHET.md): П7 (f7g) звонит, только если не объясняют
п.1 нормировка (а — площадь / своя цифра — в полосе), п.2 вычет стен («мала», но по контуру нет), п.3 открытая зона (сосед через ребро без стены, пара сходится 0,85…1,15).
Синтетика, $0, без сети и чужих папок; правила — свой storozh_rules.json. По 2 случая на пункт (звонит / не звонит), кат. 6 («нарисована не того размера») звонит, −контроль ключи выкл.
Запуск: python tools/floorplan/etazhi/test_shag_g_p7.py (нужны numpy, pillow, shapely)."""
import copy
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for _name in ('nc_eval', 'neutral_names', 'words_on_sheet', 'vetka_a_eval', 'vetka_a_cmp_bd'):      # модули чужих папок: в CI их нет, этим проверкам они не нужны
    sys.modules.setdefault(_name, types.ModuleType(_name))
os.environ['SB_RULES'] = HERE + '/storozh_rules.json'
os.environ['LABELS_SRC'] = 'labels5'
import storozh as S  # noqa: E402

assert os.path.abspath(S.__file__) == os.path.join(HERE, 'storozh.py'), 'импортирован не рабочий storozh: %s' % S.__file__

fails = []
n = 0
T1 = {'ax': 1.0, 'bx': 0.0, 'ay': 1.0, 'by': 0.0}


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + info) if info else ''))
    if not ok:
        fails.append(name)


def W(i, a, b, kind='interior'):
    return {'id': i, 'from': list(a), 'to': list(b), 'kind': kind}


def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def plan(rooms, walls):
    return {'units': 'm', 'levels': [{'rooms': [{'id': 'r%d' % i, 'name': nm, 'polygon': p} for i, (nm, p) in enumerate(rooms)], 'walls': walls, 'openings': []}]}


def labels_for(p, a_target):
    """цифра листа = площадь по внутренним граням / желаемое а (None — у комнаты цифры нет); подпись — в центре комнаты."""
    rooms = S.get_rooms(p, 1.0)
    ia = S.inner_areas(p, rooms, 1.0)
    out = []
    for j, r in enumerate(rooms):
        if a_target[j] is not None:
            c = r['geom'].centroid
            out.append((c.x, c.y, ia[j] / a_target[j]))
    return out


def f7g(p, a_target, rules=None):
    if rules is not None:
        old = S.RULES
        S.RULES = rules
    try:
        rooms = S.get_rooms(p, 1.0)
        return S.f7g(p, rooms, 1.0, labels_for(p, a_target), T1)
    finally:
        if rules is not None:
            S.RULES = old


def off(*keys):
    r = copy.deepcopy(S.RULES)
    for k in keys:
        r['p7g'][k]['enabled'] = False
    return r


ALL = ('g_own_ratio', 'g_contour_small', 'g_open_pair')
c = S.RULES['p7g']
check('G0 файл правил: три ключа шага Г вкл, _why с «шаг Г», «otvet-75», «29.11»; полоса 0,75…1,50, sanity, min_label_m2, толщины стен не тронуты; pair 0,85…1,15',
      all(c.get(k, {}).get('enabled') is True and 'шаг Г' in c[k].get('_why', '') and 'otvet-75' in c[k]['_why'] and '29.11' in c[k]['_why'] for k in ALL)
      and c['band'] == {'lo': 0.75, 'hi': 1.5} and c['sanity'] == [0.33, 3.0] and c['min_label_m2'] == 3.0 and c['min_rooms_for_median'] == 3
      and S.RULES['p4']['wall_thickness_m']['exterior'] == 0.4 and S.RULES['p4']['wall_thickness_m']['interior'] == 0.15
      and c['g_open_pair']['pair'] == [0.85, 1.15] and c['g_open_pair']['min_open_m'] == 0.5)

# ---- ряд из 4 комнат 4×4, стены везде (наружный контур — exterior, перегородки — interior)
ROW = plan([('Гостиная', rect(0, 0, 4, 4)), ('Спальня', rect(4, 0, 8, 4)), ('Комната', rect(8, 0, 12, 4)), ('Кухня', rect(12, 0, 16, 4))],
           [W('n', (0, 0), (16, 0), 'exterior'), W('s', (0, 4), (16, 4), 'exterior'), W('w', (0, 0), (0, 4), 'exterior'), W('e', (16, 0), (16, 4), 'exterior'),
            W('p1', (4, 0), (4, 4)), W('p2', (8, 0), (8, 4)), W('p3', (12, 0), (12, 4))])

# п.1 (не звонит): своя цифра сходится (а 0,85), но медиана других 1,45 → q 0,59 вне полосы — была бы ложная тревога нормировки
A1 = [0.85, 1.45, 1.45, 1.45]
p, r, d = f7g(ROW, A1)
check('G1 п.1 (не звонит): а 0,85 в полосе, q 0,59 вне → П7 «да», в тексте «не звонит (шаг Г)» и «п.1»', p is True and 'п.1' in r and 'шаг Г' in r and d.get('снято_г'), r)
p, r, _d = f7g(ROW, A1, off('g_own_ratio'))
check('G2 п.1 −КОНТРОЛЬ: ключ п.1 выкл → та же комната ЗВОНИТ (нормировка одна)', p is False and 'Гостиная' in r, r)
# п.1 (звонит) — кат. 6: комната и к своей цифре мала (а 0,60), по контуру тоже, стены везде
p, r, _d = f7g(ROW, [0.6, 1.0, 1.0, 1.0])
check('G3 п.1 (звонит), кат. 6: а 0,60 и q 0,60 вне, по контуру мала, открытых рёбер нет → П7 «нет» при всех ключах', p is False and 'Гостиная' in r and 'шаг Г' not in r, r)

# ---- малый санузел у наружной стены: 3 комнаты 4×4 + санузел 2×2,5 с наружными стенами с трёх сторон (вычет полутолщины 0,20 м)
BATH = plan([('Гостиная', rect(0, 0, 4, 4)), ('Спальня', rect(4, 0, 8, 4)), ('Комната', rect(8, 0, 12, 4)), ('Санузел', rect(12, 0, 14, 2.5))],
            [W('n', (0, 0), (14, 0), 'exterior'), W('s', (0, 4), (12, 4), 'exterior'), W('w', (0, 0), (0, 4), 'exterior'), W('e1', (12, 2.5), (12, 4), 'exterior'),
             W('e2', (14, 0), (14, 2.5), 'exterior'), W('t', (12, 2.5), (14, 2.5), 'exterior'),
             W('p1', (4, 0), (4, 4)), W('p2', (8, 0), (8, 4)), W('p3', (12, 0), (12, 2.5))])
p, r, d = f7g(BATH, [1.0, 1.0, 1.0, 0.70])
check('G4 п.2 (не звонит): санузел а 0,70 (вычет стен ~28 %), по контуру q ≥ 0,75 → П7 «да», «п.2»', p is True and 'п.2' in r, r)
p, r, _d = f7g(BATH, [1.0, 1.0, 1.0, 0.70], off('g_contour_small'))
check('G5 п.2 −КОНТРОЛЬ: ключ п.2 выкл → тот же санузел ЗВОНИТ', p is False and 'Санузел' in r, r)
p, r, _d = f7g(BATH, [1.0, 1.0, 1.0, 0.50])
check('G6 п.2 (звонит), кат. 6: санузел а 0,50 — мал и по контуру → П7 «нет» при всех ключах', p is False and 'Санузел' in r and 'шаг Г' not in r, r)

# ---- открытая зона: гостиная 4×4 и кухня 2×4 без стены между ними (x = 4); граница проведена не там: гостиная велика (а 1,6), кухня мала, вместе сходятся (1,00)
OPEN_W = [W('n', (0, 0), (14, 0), 'exterior'), W('s', (0, 4), (14, 4), 'exterior'), W('w', (0, 0), (0, 4), 'exterior'), W('e', (14, 0), (14, 4), 'exterior'),
          W('p2', (6, 0), (6, 4)), W('p3', (10, 0), (10, 4))]
OPEN_R = [('Гостиная', rect(0, 0, 4, 4)), ('Кухня', rect(4, 0, 6, 4)), ('Спальня', rect(6, 0, 10, 4)), ('Комната', rect(10, 0, 14, 4))]
OPEN = plan(OPEN_R, OPEN_W)
_rooms = S.get_rooms(OPEN, 1.0)
_ia = S.inner_areas(OPEN, _rooms, 1.0)
fg = _ia[0] / 1.6
aK = _ia[1] / (_ia[0] + _ia[1] - fg)                      # кухня: цифра = (площадь зоны) − цифра гостиной → пара ровно 1,00
p, r, d = f7g(OPEN, [1.6, aK, 1.0, 1.0])
check('G7 п.3 (не звонит): гостиная (а 1,6) и кухня (а %.2f) через ребро без стены, вместе 1,00 → П7 «да», обе «п.3»' % aK,
      p is True and r.count('п.3') == 2, r)
WALLED = plan(OPEN_R, OPEN_W + [W('p1', (4, 0), (4, 4))])
p, r, _d = f7g(WALLED, [1.6, aK, 1.0, 1.0])
check('G8 п.3 (звонит), кат. 6 «перегородка не там»: те же цифры, но между гостиной и кухней СТЕНА → П7 «нет» (пара через стену не прощается)',
      p is False and 'Гостиная' in r and 'п.3' not in r, r)
p, r, _d = f7g(OPEN, [1.6, aK, 1.0, 1.0], off('g_open_pair'))
check('G9 п.3 −КОНТРОЛЬ: ключ п.3 выкл → открытая зона ЗВОНИТ', p is False and 'Гостиная' in r, r)
# одна цифра на две зоны: у кухни своей цифры нет, цифра гостиной — на всю зону (а гостиной ≈ 0,66)
aG = _ia[0] / (_ia[0] + _ia[1])
p, r, _d = f7g(OPEN, [aG, None, 1.0, 1.0])
check('G10 п.3 (не звонит): одна цифра на две зоны — у кухни цифры нет, гостиная + кухня = цифре (а гостиной %.2f) → П7 «да»' % aG, p is True and 'п.3' in r, r)

# −КОНТРОЛЬ всех ключей: как было до шага Г (звонит всякая комната вне полосы q, текст без хвоста)
p, r, d = f7g(OPEN, [1.6, aK, 1.0, 1.0], off(*ALL))
check('G11 −КОНТРОЛЬ: все три ключа выкл → обе комнаты открытой зоны звонят, текст без «шаг Г», в деталях нет «снято_г»',
      p is False and 'Гостиная' in r and 'Кухня' in r and 'шаг Г' not in r and 'снято_г' not in d, r)
L = S.open_edge_len(_rooms[0]['geom'].exterior, [_rooms[1]['geom'].exterior], S.unary_union([S.LineString([tuple(w['from']), tuple(w['to'])]) for w in OPEN_W]).buffer(0.15), 0.15)
check('G12 open_edge_len: ребро гостиная/кухня без стены 3,7 м (4 м минус полосы наружных стен по 0,15)', abs(L - 3.7) < 0.02, '%.3f' % L)

print('ИТОГ: %d проверок, красных %d' % (n, len(fails)))
sys.exit(1 if fails else 0)
