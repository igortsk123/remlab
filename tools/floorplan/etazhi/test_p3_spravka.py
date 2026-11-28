"""Отладка 174, шаг 1 (план PLAN-otladka-174.md; Fable утвердил, владелец TG 4158 «выключай дверь»): П3 «нет входной двери / без входа» — справка, не звонок, у всех моделей.
Синтетика, $0, без сети и чужих папок; правила — свой storozh_rules.json. Код сторожа не менялся: выключатель — hard_by_model.
Проверки: лист с одним П3 → исход не «звонок», П3 в «справка»; П3 + другой жёсткий → звонок по другому, П3 в справке; −контроль: П3 вернули в жёсткие → снова звонок П3.
Шаг 1б (Fable 28.11 19:16, узкое П3): «П3н» — звонок, если у комнаты ≥ 2 м² ни одного проёма (ни двери/прохода, ни открытой границы); вход/путь — справка П3; −контроли (выкл, не жёсткий, порог).
Шаг 1в (Fable 28.11 ~19:37, слово владельца TG 4158): П3н считается, но уровень — СПРАВКА (нет в hard_by_model): сработал → в справке, исход/вердикт не меняет; −контроль: П3н жёсткий → снова звонок.
Запуск: python tools/floorplan/etazhi/test_p3_spravka.py (нужны numpy, pillow, shapely)."""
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

fails = []
n = 0


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + info) if info else ''))
    if not ok:
        fails.append(name)


P3N = ('П3', 'нет входной двери квартиры (дверь, касающаяся ровно одной комнаты)', False)
P3Z = ('П3', 'без входа (нет двери/прохода к нему от входной): Санузел', False)
P7 = ('П7', 'комната «Кухня»: площадь по стенам 14,0 при цифре листа 9,0', False)
P1 = ('П1', 'комнат 5 при подписях 7', False)


def sheet(feats, model='opus', overlay='легло', rules=None):
    """полный путь листа: разбор «звонок/справка» (split_features) → сборка исхода (finish) → ярлык воронки (verdict)"""
    rl = rules or S.RULES
    bad, info = S.split_features(feats, model, overlay, rl)
    g = S.finish({'класс': 'с подписями'}, bad, info, overlay, rl)
    return g, S.verdict(g)


# --- файл правил: П3 ни у одной модели не жёсткий, остальное как было ---
H = S.RULES['hard_by_model']
check('F1 П3 нет в hard_by_model ни у opus, ни у gpt, ни у other', all('П3' not in H[m] for m in ('opus', 'gpt', 'other')))
check('F2 прочие жёсткие не тронуты: opus П7/П10/П7с; gpt и other П1/П2/П7/П10/П7с (П3н — справка с шага 1в; шаг 3 «П7с в справку» отклонён и откачен)',
      H['opus'] == ['П7', 'П10', 'П7с'] and H['gpt'] == ['П1', 'П2', 'П7', 'П10', 'П7с'] and H['other'] == ['П1', 'П2', 'П7', 'П10', 'П7с'], json.dumps(H, ensure_ascii=False)[:200])
check('F3 в _why выключателя — дата и TG 4158', '28.11.2026' in H['_why'] and 'TG 4158' in H['_why'])

# --- лист с одним П3: не звонок, П3 в справке ---
for m in ('opus', 'gpt', 'other', 'неизвестная'):
    for f in (P3N, P3Z):
        g, v = sheet([f], m)
        check('P1 %s, один П3 («%s…») → исход «готово», не звонок; П3 в справке' % (m, f[1][:22]),
              g['звонки'] == [] and g['справка'] == ['П3'] and g['исход'].startswith('готово') and not v.startswith('звонок') and v == 'проверено (справка: П3)', v)

# лист без наложения (ответ GPT, overlay=None) и с нелёгшим наложением: П3 тоже не звонок (на «не легло» звонит Нал — своё правило, не П3)
g, v = sheet([P3N], 'gpt', None)
check('P2 gpt без наложения: один П3 → «проверено (справка: П3)»', g['звонки'] == [] and v == 'проверено (справка: П3)', v)
g, v = sheet([P3N], 'opus', 'не легло')
check('P3 «не легло»: П3 не в звонках (звонит только Нал по своему правилу), П3 в справке', 'П3' not in g['звонки'] and 'П3' in g['справка'], v)

# --- П3 + другой жёсткий: звонок по другому, П3 в справке ---
g, v = sheet([P3N, P7], 'opus')
check('P4 opus П3 + П7 → звонок П7, П3 в справке', g['звонки'] == ['П7'] and g['справка'] == ['П3'] and v == 'звонок П7 (справка: П3)', v)
g, v = sheet([P1, P3Z], 'gpt')
check('P5 gpt П1 + П3 → звонок П1, П3 в справке', g['звонки'] == ['П1'] and g['справка'] == ['П3'] and v == 'звонок П1 (справка: П3)', v)
g, v = sheet([P3N, P1, P7], 'opus')
check('P6 opus П3 + П1 + П7 → звонок только П7 (П1 у opus справка как раньше), справка П1 и П3', g['звонки'] == ['П7'] and sorted(g['справка']) == ['П1', 'П3'], v)

# --- −контроль: вернуть П3 в жёсткие → лист с одним П3 снова звонок (тест P1 краснеет) ---
R_OLD = json.loads(json.dumps(S.RULES))
for m in ('opus', 'gpt', 'other'):
    R_OLD['hard_by_model'][m].insert(0, 'П3')
g, v = sheet([P3N], 'opus', rules=R_OLD)
check('K1 −КОНТРОЛЬ: П3 снова жёсткий → один П3 = «звонок П3» (P1 краснеет)', g['звонки'] == ['П3'] and v == 'звонок П3', v)
g, v = sheet([P3N, P7], 'opus', rules=R_OLD)
check('K2 −КОНТРОЛЬ: П3 жёсткий + П7 → звонок П3,П7 (P4 краснеет)', g['звонки'] == ['П3', 'П7'], v)

# ===== Шаг 1б (Fable 28.11 19:16, узкое П3): «П3н» — тревога только если у комнаты ≥ 2 м² НИ ОДНОГО проёма =====
# Синтетическая квартира (метры): A 4×3 (вход с улицы), B 3×3 (дверь A↔B), C у стены x=7 справа от B. Варианты C: без проёмов / с открытой границей / с дверью / маленькая.
def flat(c_w=2.0, c_h=1.5, wall_bc=True, door_bc=False, entrance=True, window_c=False):
    rooms = [{'id': 'A', 'name': 'Гостиная', 'polygon': [[0, 0], [4, 0], [4, 3], [0, 3]]},
             {'id': 'B', 'name': 'Кухня', 'polygon': [[4, 0], [7, 0], [7, 3], [4, 3]]},
             {'id': 'C', 'name': 'Кладовая', 'polygon': [[7, 0], [7 + c_w, 0], [7 + c_w, c_h], [7, c_h]]}]
    walls = [{'id': 'w0', 'from': [0, 0], 'to': [4, 0], 'thickness': 0.4, 'kind': 'exterior'},
             {'id': 'w1', 'from': [4, 0], 'to': [4, 3], 'thickness': 0.3, 'kind': 'interior'},
             {'id': 'w3', 'from': [7 + c_w, 0], 'to': [7 + c_w, c_h], 'thickness': 0.4, 'kind': 'exterior'}]
    if wall_bc:
        walls.append({'id': 'w2', 'from': [7, 0], 'to': [7, 3], 'thickness': 0.3, 'kind': 'interior'})
    ops = [{'id': 'd1', 'type': 'door', 'wall': 'w1', 'offset': 1.0, 'width': 0.8}]
    if entrance:
        ops.append({'id': 'd0', 'type': 'door', 'wall': 'w0', 'offset': 1.5, 'width': 0.9})
    if door_bc:
        ops.append({'id': 'd2', 'type': 'door', 'wall': 'w2', 'offset': 0.3, 'width': 0.8})
    if window_c:
        ops.append({'id': 'o1', 'type': 'window', 'wall': 'w3', 'offset': 0.3, 'width': 0.8})
    return {'units': 'm', 'levels': [{'rooms': rooms, 'walls': walls, 'openings': ops}]}


def feats_of(plan):
    """признаки П3 и П3н как в guard (те же функции, k = 1 для метров) → all_f провалившихся"""
    rooms = S.get_rooms(plan, 1.0)
    p3, r3 = S.f3(plan, rooms, 1.0)
    p3n, r3n = S.f3n(plan, rooms, 1.0)
    return p3, r3, p3n, r3n, [(nm, r, p) for nm, p, r in (('П3', p3, r3), ('П3н', p3n, r3n)) if p is False]


check('N0 файл правил: p3n вкл, порог 2 м², П3н в воротах наложения, _why с датой и «Fable 19:16»; шаг 1в: П3н нет в жёстких, в _why «TG 4158» и «П3н в справке»',
      S.RULES['p3n']['enabled'] is True and S.RULES['p3n']['min_room_m2'] == 2.0 and 'П3н' in S.RULES['overlay_gate']['features']
      and '28.11.2026' in S.RULES['p3n']['_why'] and '28.11.2026' in H['_why'] and 'Fable 19:16' in H['_why']
      and all('П3н' not in H[m] for m in ('opus', 'gpt', 'other')) and 'ШАГ 1в' in H['_why'] and 'П3 и П3н в справке' in H['_why'])

# Шаг 1в (Fable 28.11 ~19:37): П3н считается, но уровень — СПРАВКА. Признак срабатывает как в 1б; исход/вердикт он не меняет.
# (+) комната ≥ 2 м² без проёмов и без открытой границы → П3н «нет» (сработал); окно проёмом не считается
for win in (False, True):
    p3, r3, p3n, r3n, af = feats_of(flat(window_c=win))
    check('N1%s C 3,0 м² без дверей и открытой границы%s → П3н «нет» (сработал), причина с именем и площадью' % ('б' if win else 'а', ', с окном' if win else ''),
          p3n is False and 'Кладовая 3.0 м²' in r3n and 'Гостиная' not in r3n and 'Кухня' not in r3n and p3 is False, r3n)
for m in ('opus', 'gpt', 'other', 'неизвестная'):
    g, v = sheet(af, m)
    check('N2 %s: сработал П3н (и П3) → НЕ звонок, «проверено (справка: П3,П3н)»' % m, g['звонки'] == [] and g['справка'] == ['П3', 'П3н'] and v == 'проверено (справка: П3,П3н)', v)
g, v = sheet(af, 'gpt', None)
check('N3 без наложения (GPT, overlay=None): П3н → справка, «проверено»', g['звонки'] == [] and 'П3н' in g['справка'] and v.startswith('проверено'), v)
g, v = sheet(af, 'opus', 'частично')
check('N4 «частично»: П3н в справке, звонит только Нал (своё правило), не П3н', 'П3н' not in g['звонки'] and 'П3н' in g['справка'], v)
g, v = sheet(af + [P7], 'opus')
check('N4б П3н + П7 → звонок П7, П3 и П3н в справке', g['звонки'] == ['П7'] and g['справка'] == ['П3', 'П3н'] and v == 'звонок П7 (справка: П3,П3н)', v)

# (−) та же комната с открытой границей к соседней → не звонок
p3, r3, p3n, r3n, af = feats_of(flat(wall_bc=False))
g, v = sheet(af, 'opus')
check('N5 C с открытой границей к B (нет стены) → П3н «да», не звонок', p3n is True and g['звонки'] == [] and not v.startswith('звонок'), '%s | %s' % (r3n, v))

# (−) входной двери нет, но у каждой комнаты есть проём → не звонок, П3 в справке
p3, r3, p3n, r3n, af = feats_of(flat(door_bc=True, entrance=False))
g, v = sheet(af, 'opus')
check('N6 нет входной двери, у всех проём → П3 «нет» (входная), П3н «да»; «проверено (справка: П3)»',
      p3 is False and r3.startswith('нет входной двери') and p3n is True and g['звонки'] == [] and v == 'проверено (справка: П3)', '%s | %s | %s' % (r3, r3n, v))

# (−) нет пути от входной у комнаты с проёмом — тоже не звонок: C с дверью только в B, а A↔B без двери
pl = flat(door_bc=True)
pl['levels'][0]['openings'] = [o for o in pl['levels'][0]['openings'] if o['id'] != 'd1']
p3, r3, p3n, r3n, af = feats_of(pl)
g, v = sheet(af, 'opus')
check('N7 нет пути от входной (B и C связаны дверью, но не с A) → П3 «без входа», П3н «да», не звонок',
      p3 is False and r3.startswith('без входа') and p3n is True and g['звонки'] == [], '%s | %s | %s' % (r3, r3n, v))

# (−) комната < 2 м² без проёмов → не звонок; граница порога — ровно 2,0 м² звонит
p3, r3, p3n, r3n, af = feats_of(flat(c_w=1.0))
g, v = sheet(af, 'opus')
check('N8 C 1,5 м² без проёмов → П3н «да» (меньше порога), не звонок; П3 «без входа» в справке', p3n is True and p3 is False and g['звонки'] == [] and v == 'проверено (справка: П3)', '%s | %s' % (r3n, v))
p3, r3, p3n, r3n, af = feats_of(flat(c_w=2.0, c_h=1.0))
check('N9 граница: C ровно 2,0 м² без проёмов → П3н «нет» (порог «не меньше»)', p3n is False and 'Кладовая 2.0 м²' in r3n, r3n)

# −контроли
p3, r3, p3n, r3n, af = feats_of(flat())
check('K3 −КОНТРОЛЬ: p3n выкл → признак не считается (None), звонка нет', S.f3n(flat(), S.get_rooms(flat(), 1.0), 1.0, {'enabled': False})[0] is None)
R_HARD = json.loads(json.dumps(S.RULES))
for m in ('opus', 'gpt', 'other'):
    R_HARD['hard_by_model'][m].append('П3н')
g, v = sheet(af, 'opus', rules=R_HARD)
check('K4 −КОНТРОЛЬ: П3н вернули в жёсткие (как в 1б) → тот же лист «звонок П3н» (N2 краснеет)', g['звонки'] == ['П3н'] and v == 'звонок П3н (справка: П3)', v)
g, v = sheet(af, 'opus', 'частично', rules=R_HARD)
check('K4б −КОНТРОЛЬ: П3н жёсткий, «частично» → ворота наложения уводят П3н в справку (механизм 1б цел)', 'П3н' not in g['звонки'] and 'П3н' in g['справка'], v)
R_BIG = json.loads(json.dumps(S.RULES))
R_BIG['p3n']['min_room_m2'] = 3.5
check('K5 −КОНТРОЛЬ: порог 3,5 м² → C 3,0 м² не срабатывает (порог берётся из правил)', S.f3n(flat(), S.get_rooms(flat(), 1.0), 1.0, R_BIG['p3n'])[0] is True)
p3x, r3x, p3nx, r3nx, _ = feats_of(flat(wall_bc=False, entrance=False))
check('K6 −КОНТРОЛЬ: open_pairs учтён — без стены B|C и без входа П3н «да», а со стеной (N1) «нет»', p3nx is True, r3nx)

print('ИТОГ: %d проверок, красных %d' % (n, len(fails)))


def test_p3_spravka():
    """для pytest: все проверки выше выполнены при импорте; красные — список"""
    assert not fails, fails


if __name__ == '__main__':
    sys.exit(1 if fails else 0)
