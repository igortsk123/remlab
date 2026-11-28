"""Отладка 174, шаг 1 (план PLAN-otladka-174.md; Fable утвердил, владелец TG 4158 «выключай дверь»): П3 «нет входной двери / без входа» — справка, не звонок, у всех моделей.
Синтетика, $0, без сети и чужих папок; правила — свой storozh_rules.json. Код сторожа не менялся: выключатель — hard_by_model.
Проверки: лист с одним П3 → исход не «звонок», П3 в «справка»; П3 + другой жёсткий → звонок по другому, П3 в справке; −контроль: П3 вернули в жёсткие → снова звонок П3.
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
check('F2 прочие жёсткие не тронуты: opus П7/П10/П7с; gpt и other П1/П2/П7/П10/П7с',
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

print('ИТОГ: %d проверок, красных %d' % (n, len(fails)))


def test_p3_spravka():
    """для pytest: все проверки выше выполнены при импорте; красные — список"""
    assert not fails, fails


if __name__ == '__main__':
    sys.exit(1 if fails else 0)
