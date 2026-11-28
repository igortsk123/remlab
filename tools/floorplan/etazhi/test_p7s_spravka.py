"""Отладка 174, шаг 3 (план PLAN-otladka-174.md; владелец TG 4186 «1 да», Fable — порядок как у П3): П7с «контур комнаты не на стенах ответа» — справка, не звонок, у всех моделей.
Синтетика, $0, без сети и чужих папок; правила — свой storozh_rules.json. Код сторожа не менялся: выключатель — hard_by_model.
Проверки: лист только с П7с → не звонок, П7с в справке (opus/gpt/other, с наложением и без); П7с + другой жёсткий → звонок по другому, П7с в справке;
−контроль: П7с вернули в жёсткие → снова звонок П7с.
Запуск: python tools/floorplan/etazhi/test_p7s_spravka.py (нужны numpy, pillow, shapely)."""
import json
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


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + info) if info else ''))
    if not ok:
        fails.append(name)


P7S = ('П7с', 'контур комнаты на стенах ответа: «Кухня» 0,55 < 0,70', False)
P7 = ('П7', 'комната «Кухня»: площадь по стенам 14,0 при цифре листа 9,0', False)
P10 = ('П10', 'комната «9»: цифра 2,3 м², площадь вне нормы', False)
P3N = ('П3н', 'ни одного проёма (ни двери/прохода, ни открытой границы): Кладовая 3.0 м²', False)
P1 = ('П1', 'комнат 5 при подписях 7', False)
CLEAN = {'на_линии': 0.80, 'стены': [{'стена': 'w1', 'длина_px': 1000.0, 'класс': 'на линии'}]}
DIRTY = {'на_линии': 0.65, 'стены': [{'стена': 'w1', 'длина_px': 700.0, 'класс': 'на линии'}, {'стена': 'w2', 'длина_px': 300.0, 'класс': 'выдуманная'}]}


def sheet(feats, model='opus', overlay='легло', rules=None, ov=None):
    """полный путь листа: split_features → finish → verdict (как guard в конце)"""
    rl = rules or S.RULES
    bad, info = S.split_features(feats, model, overlay, rl, ov=ov)
    g = S.finish({'класс': 'с подписями'}, bad, info, overlay, rl)
    return g, S.verdict(g)


# --- файл правил
H = S.RULES['hard_by_model']
check('F1 П7с нет в hard_by_model ни у opus, ни у gpt, ни у other', all('П7с' not in H[m] for m in ('opus', 'gpt', 'other')), json.dumps({m: H[m] for m in ('opus', 'gpt', 'other')}, ensure_ascii=False))
check('F2 прочие жёсткие не тронуты: opus П7/П10; gpt и other П1/П2/П7/П10 (П3н — справка с шага 1в)',
      H['opus'] == ['П7', 'П10'] and H['gpt'] == ['П1', 'П2', 'П7', 'П10'] and H['other'] == ['П1', 'П2', 'П7', 'П10'])
check('F3 в _why выключателя — «28.11» и «TG 4186»', 'ШАГ 3 (28.11' in H['_why'] and 'TG 4186' in H['_why'])
check('F4 demote_to_info не тронут (выкл, П7с, clean_only)', S.RULES['demote_to_info']['enabled'] is False and S.RULES['demote_to_info']['features'] == ['П7с'] and S.RULES['demote_to_info']['clean_only'] is True)

# --- лист только с П7с: не звонок, П7с в справке — при любом наложении (чистом, грязном, без чисел, без наложения)
for m in ('opus', 'gpt', 'other', 'неизвестная'):
    for name, ovd in (('чистое', CLEAN), ('грязное', DIRTY), ('без чисел', None)):
        g, v = sheet([P7S], m, 'легло', ov=ovd)
        check('P1 %s, наложение «легло» %s: один П7с → «проверено (справка: П7с)»' % (m, name), g['звонки'] == [] and g['справка'] == ['П7с'] and v == 'проверено (справка: П7с)', v)
g, v = sheet([P7S], 'gpt', None)
check('P2 gpt без наложения (overlay=None): один П7с → «проверено (справка: П7с)»', g['звонки'] == [] and v == 'проверено (справка: П7с)', v)

# --- П7с + другой жёсткий: звонок по другому, П7с в справке
g, v = sheet([P7, P7S], 'opus')
check('P3 opus П7 + П7с → звонок П7, П7с в справке', g['звонки'] == ['П7'] and g['справка'] == ['П7с'] and v == 'звонок П7 (справка: П7с)', v)
g, v = sheet([P10, P7S], 'gpt')
check('P4 gpt П10 + П7с → звонок П10, П7с в справке', g['звонки'] == ['П10'] and g['справка'] == ['П7с'], v)
g, v = sheet([P3N, P7S], 'opus')
check('P5 opus П3н + П7с → не звонок (П3н — справка с шага 1в), справка П3н,П7с', g['звонки'] == [] and g['справка'] == ['П3н', 'П7с'] and v == 'проверено (справка: П3н,П7с)', v)
g, v = sheet([P1, P7S], 'opus')
check('P6 opus П1 + П7с → не звонок (П1 у opus справка, как раньше), справка П1,П7с', g['звонки'] == [] and g['справка'] == ['П1', 'П7с'], v)

# --- −контроль: П7с снова жёсткий → снова звонок
R_OLD = json.loads(json.dumps(S.RULES))
for m in ('opus', 'gpt', 'other'):
    R_OLD['hard_by_model'][m].append('П7с')
g, v = sheet([P7S], 'opus', rules=R_OLD, ov=DIRTY)
check('K1 −КОНТРОЛЬ: П7с снова жёсткий → один П7с = «звонок П7с» (P1 краснеет)', g['звонки'] == ['П7с'] and v == 'звонок П7с', v)
g, v = sheet([P7, P7S], 'opus', rules=R_OLD)
check('K2 −КОНТРОЛЬ: П7с жёсткий + П7 → звонок П7,П7с (P3 краснеет)', g['звонки'] == ['П7', 'П7с'], v)

print('ИТОГ: %d проверок, красных %d' % (n, len(fails)))


def test_p7s_spravka():
    """для pytest: все проверки выше выполнены при импорте; красные — список"""
    assert not fails, fails


if __name__ == '__main__':
    sys.exit(1 if fails else 0)
