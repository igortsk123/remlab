"""Отладка 174, шаг А (Fable otvet-75; условия otladka/OZHIDANIE-shag-A-V.md): П4 «сумма площадей против объявления» — звонок только на листе БЕЗ своих подписей площадей
(та же граница, что вызов f7g: ≥ 3 подписей в метрах = «с подписями»); на листе с подписями П4 → справка с пометкой. Ключ p4.only_without_labels.
Синтетика, $0, без сети и чужих папок; правила — свой storozh_rules.json.
Проверки: (звонит) лист без подписей + П4 «нет» → звонок П4; (не звонит) лист с подписями + П4 «нет» → «проверено», П4 в справке с пометкой;
П4 + другой жёсткий на листе с подписями → звонок по другому, П4 в справке; −контроль: ключ выключен → на листе с подписями снова звонок П4.
Запуск: python tools/floorplan/etazhi/test_shag_a_p4.py (нужны numpy, pillow, shapely)."""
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


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + info) if info else ''))
    if not ok:
        fails.append(name)


P4 = ('П4', 'по внутренним граням: без балконов 80.0 из 60.0 = 1.33; с балконами 84.0 = 1.40 (полоса 0.80…1.12, проходит любая)', False)
P7 = ('П7', 'геометрия ≠ цифре листа: «Кухня»: на листе 9,0, в ответе 14,0', False)


def sheet(feats, has_lab, rules=None, model='opus', overlay='легло'):
    """путь guard после признаков: p4_info_set(has_lab) → split_features → finish → verdict"""
    rl = rules or S.RULES
    bad, info = S.split_features(feats, model, overlay, rl, extra_info=S.p4_info_set(has_lab, rl))
    g = S.finish({'класс': 'с подписями' if has_lab else 'Д'}, bad, info, overlay, rl)
    return g, S.verdict(g)


c = S.RULES['p4'].get('only_without_labels') or {}
check('A0 файл правил: p4.only_without_labels вкл, _why с «шаг А», «otvet-75», датой; p4.mode hard (П4 жёсткий там, где звонит)',
      c.get('enabled') is True and 'шаг А' in c.get('_why', '') and 'otvet-75' in c['_why'] and '28.11' in c['_why'] and S.RULES['p4']['mode'] == 'hard')
check('A1 p4_info_set: с подписями → {П4}, без подписей → пусто', S.p4_info_set(True) == {'П4'} and S.p4_info_set(False) == set())

# (звонит) лист без своих подписей
for m in ('opus', 'gpt', 'other'):
    g, v = sheet([P4], False, model=m)
    check('A2 %s: лист без подписей + П4 «нет» → ЗВОНОК П4' % m, g['звонки'] == ['П4'] and v.startswith('звонок'), v)
# (не звонит) лист с подписями
for m in ('opus', 'gpt', 'other'):
    g, v = sheet([P4], True, model=m)
    check('A3 %s: лист с подписями + П4 «нет» → НЕ звонок, П4 в справке' % m, g['звонки'] == [] and g['справка'] == ['П4'] and v.startswith('проверено'), v)
bad, info = S.split_features([P4], 'opus', 'легло', S.RULES, extra_info=S.p4_info_set(True))
check('A4 причина справки П4 — с пометкой «свои подписи площадей», текст П4 сохранён', bad == [] and len(info) == 1 and info[0][0] == 'П4'
      and info[0][1].startswith('на листе свои подписи площадей') and 'по внутренним граням' in info[0][1], str(info)[:200])
g, v = sheet([P4, P7], True)
check('A5 лист с подписями: П4 + П7 → звонок по П7, П4 в справке', g['звонки'] == ['П7'] and 'П4' in g['справка'] and v.startswith('звонок'), v)
g, v = sheet([P7], False)
check('A6 лист без подписей без П4: прочее не тронуто (П7 звонит)', g['звонки'] == ['П7'], v)

# −контроль: ключ выключен → прежний разбор (П4 звонит и на листе с подписями)
r2 = copy.deepcopy(S.RULES)
r2['p4']['only_without_labels']['enabled'] = False
g, v = sheet([P4], True, rules=r2)
check('A7 −КОНТРОЛЬ: ключ выкл → на листе с подписями снова ЗВОНОК П4', g['звонки'] == ['П4'] and v.startswith('звонок'), v)
check('A8 −КОНТРОЛЬ: без extra_info разбор прежний (П4 жёсткий)', S.split_features([P4], 'opus', 'легло', S.RULES)[0] == [P4[:2]])

print('ИТОГ: %d проверок, красных %d' % (n, len(fails)))
sys.exit(1 if fails else 0)
