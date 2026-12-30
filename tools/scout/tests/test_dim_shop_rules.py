#!/usr/bin/env python3
"""Правила размеров по магазинам (Z236): выключены по умолчанию, при включении дают нужные Ш×Г×В, при нехватке полей молчат.

Случаи «до/после» — реальные параметры карточек (Z230 R2/R5, Z233 размерник mnogomebeli, Z215 R1); подставные — граничные.
  python3 tools/scout/tests/test_dim_shop_rules.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import remlab_tmp  # noqa: E402 — временное на диске, не в /tmp, с уборкой
import dim_resolver as DR  # noqa: E402
import dim_shop_rules as DSR  # noqa: E402

MM, TD = 114667, 99272
fails = 0


def check(cond, msg):
    global fails
    print(('ok   ' if cond else 'FAIL ') + msg)
    fails += 0 if cond else 1


def whd(mid, name, params, role, rules=None):
    d, ev, _ = DR.resolve(mid, name, params, role, shop_rules=rules)
    return (d.get('w'), d.get('d'), d.get('h')), ev


# (sku, магазин, роль, название, params карточки, каталог СЕЙЧАС по разбору без правил, станет по правилу)
CASES = [
    # --- Z230 R2: раздвижной стол tvoydom «A+B×C×D»: Ш = A (не B), карточка Длина = A+B
    ('99272:10726393032437993491', TD, 'стол садовый', 'Стол раздвижной Nardi Rio тортора 140+70х85х76 см', {'Длина': '210', 'Высота': '76', 'Ширина': '85'}, (70, 85, 76), (140, 85, 76)),
    ('99272:1493174772916968403', TD, 'стол обеденный', 'Обеденный стол TC Caterina Provence кофейный 100+30х70х75', {'Длина': '130', 'Высота': '75', 'Ширина': '70'}, (30, 70, 75), (100, 70, 75)),
    ('99272:12321007243031002304', TD, 'стол садовый', 'Стол раздвижной Nardi Tevere антрацит 210+65х100х76,5', {'Длина': '275', 'Высота': '76.5', 'Ширина': '100'}, (65, 100, 76), (210, 100, 76.5)),
    ('99272:1677737989859765161', TD, 'стол садовый', 'Стол раздвижной Nardi Alloro тортора 210+70х100х73', {'Длина': '280', 'Высота': '73', 'Ширина': '100'}, (70, 100, 73), (210, 100, 73)),
    ('99272:7078995329433148673', TD, 'стол садовый', 'Стол раздвижной Nardi Alloro тортора 140+70х100х73', {'Длина': '210', 'Высота': '73', 'Ширина': '100'}, (70, 100, 73), (140, 100, 73)),
    # --- Z233 R5: mnogomebeli Ш = Длина, Г = Ширина, В = Высота
    ('114667:1084985583770169673', MM, 'пуф', 'Босс пуф Велюр Алькантара серый', {'Длина': '102', 'Высота': '45', 'Ширина': '77', 'Тип габарита': 'Пуф BOSS XL Soro'}, (77, None, 45), (102, 77, 45)),
    ('114667:11756589368481787098', MM, 'стул', 'Стул АСТИ 2 шт. экокожа Латте, черный', {'Длина': '36', 'Высота': '103', 'Ширина': '47', 'Тип габарита': 'Стул АСТИ'}, (47, None, 103), (36, 47, 103)),
    ('114667:12007089583671417514', MM, 'стул', 'Стул ОРИЕНТ Велутто сталь, черный', {'Длина': '55', 'Высота': '81', 'Ширина': '57'}, (57, None, 81), (55, 57, 81)),
    ('114667:16450943470172135501', MM, 'стул', 'Стул НОРД велюр Велутто Синий, Черный', {'Длина': '50', 'Высота': '85', 'Ширина': '49'}, (49, None, 85), (50, 49, 85)),
    ('114667:2344411413471267770', MM, 'стул', 'Стул Турин Велутто Пепел, черный', {'Длина': '51', 'Высота': '83', 'Ширина': '57', 'Тип габарита': 'Стул АСТИ'}, (57, None, 83), (51, 57, 83)),
    ('114667:15705787755700835660', MM, 'комод', 'Комод Босс Классик Велюр Монолит латте, Орех селект', {'Длина': '100', 'Высота': '83', 'Ширина': '43', 'Тип габарита': 'Комод 80x43x82h'}, (43, None, 83), (100, 43, 83)),
    ('114667:4768507802621752905', MM, 'комод', 'Комод Босс Стандарт Кашемир серый', {'Длина': '84', 'Высота': '100', 'Ширина': '42'}, (42, None, 100), (84, 42, 100)),
    # --- Z215 R1: «разобранный» — тройка названия (100х41х40) это упаковка; размер из полей карточки
    ('99272:4979712168775484061', TD, 'стул', 'Стул TC Sweden Cappuchino, разобранный, МДФ 100x41x40', {'Длина': '41', 'Высота': '100', 'Ширина': '40', 'Длина упаковки 1 (см)': '100.0000', 'Высота упаковки 1 (см)': '13.0000', 'Ширина упаковки 1 (см)': '50.0000'}, (100, 41, 40), (41, 40, 100)),
]


FIXT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', 'z1654_osi_iz_poley.json')


def _stat(cards, force=None):
    """По карточкам: (сработало, Ш = чертёж, Г = чертёж, чертёж Ш есть, чертёж Г есть, [не сработало])."""
    fired = wok = dok = nw = nd = 0
    silent = []
    for c in cards:
        d, ev, _ = DR.resolve(c['mid'], c['name'], c['params'], c['role'], shop_rules=force)
        if ev.get('w', {}).get('shop_rule') and ev.get('d', {}).get('shop_rule') and ev.get('h', {}).get('shop_rule'):
            fired += 1
        else:
            silent.append(c)
        if c['chertezh_w'] is not None:
            nw += 1
            wok += d.get('w') == c['chertezh_w']
        if c['chertezh_g'] is not None:
            nd += 1
            dok += d.get('d') == c['chertezh_g']
    return fired, wok, dok, nw, nd, silent


def osi_iz_poley_188():
    """Z1644/Z1654: 188 реальных карточек кресел, стульев, комодов и пуфов mnogomebeli (114667) и divanboss (114082), у которых в фиде «Длина» и «Ширина»
    (фикстура — поля и чертёж Z1641). «Длина» фида = Ш, «Ширина» = Г, «Высота» = В; паспорт модели не спрашиваем."""
    cards = json.load(open(FIXT, encoding='utf-8'))
    check(len(cards) == 188 and {c['mid'] for c in cards} == {114667, 114082} and {c['role'] for c in cards} == {'кресло', 'стул', 'комод', 'пуф'}, 'фикстура Z1644: 188 карточек, два магазина, четыре роли')
    off = _stat(cards)
    check(off[0] == 0 and off == _stat(cards, {}), 'выключено (как в файле): ни одной оси по правилу, разбор прежний')
    fired, wok, dok, nw, nd, silent = _stat(cards, 'all')
    check(fired == 184, f'правило сработало на 184 из 188 (получилось {fired})')
    check(all(not str(c['params'].get('Высота') or '').strip() for c in silent) and len(silent) == 4, 'молчат 4 «накладки»: у них нет «Высоты» — размеров не выдумываем')
    check(nw == 93 and wok == 93, f'Ш по правилу = чертёж у 93 из 93 (получилось {wok} из {nw})')
    check(nd == 93 and dok == 92, f'Г по правилу = чертёж у 92 из 93 (кроме «Денди Слим», получилось {dok} из {nd})')
    per = {m: sum(1 for c in cards if c['mid'] == m) for m in (114667, 114082)}
    got = {m: sum(1 for c in cards if c['mid'] == m and c not in silent) for m in per}
    check(got == {114667: 92, 114082: 92}, f'оба магазина по 92 карточки (получилось {got})')
    # не затронуто: тот же набор полей у другого магазина и другая роль у этих магазинов
    c0 = next(c for c in cards if c not in silent)
    alien = DR.resolve(99999, c0['name'], c0['params'], c0['role'], shop_rules='all')[0]
    check(alien == DR.resolve(99999, c0['name'], c0['params'], c0['role'])[0], 'другой магазин (99999): правило не действует')
    for mid in (114667, 114082):
        for role in ('диван', 'шкаф'):
            p = {'Длина': '200', 'Ширина': '90', 'Высота': '80'}
            check(DR.resolve(mid, 'X', p, role, shop_rules='all')[0] == DR.resolve(mid, 'X', p, role)[0], f'{mid}: роль «{role}» правилом не затронута')
    # контроль теста: те же правила с ПЕРЕПУТАННЫМИ осями (Ш = Ширина, Г = Длина) тест ловит
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'r.json')
        bad = {k: dict(v, vkl=True, osi={'w': 'Ширина', 'd': 'Длина', 'h': 'Высота'}) for k, v in DSR.load().items() if v['tip'] == 'osi_iz_poley'}
        json.dump({'pravila': bad}, open(p, 'w', encoding='utf-8'), ensure_ascii=False)
        os.environ['SCOUT_DIM_SHOP_RULES'] = p
        try:
            sw = _stat(cards)
        finally:
            del os.environ['SCOUT_DIM_SHOP_RULES']
    check(sw[1] < 93 and sw[2] < 92, f'контроль: правило с перепутанными осями даёт Ш {sw[1]}/93, Г {sw[2]}/93 — тест красный на таком правиле')


def main():
    remlab_tmp.use('test_dim_shop_rules')
    check(DSR.active() == {} and DSR.signature() is None, 'по умолчанию все правила выключены, отпечаток не меняется')
    check(DR.rules_fingerprint() == __import__('load3').RULES_FINGERPRINT, 'отпечаток правил размеров = load3.RULES_FINGERPRINT (платного пересчёта нет)')
    for sku, mid, role, name, params, before, after in CASES:
        off, _ = whd(mid, name, params, role)
        check(off == whd(mid, name, params, role, {})[0], f'{sku}: выключено → разбор прежний ({off})')
        on, ev = whd(mid, name, params, role, 'all')
        # «до» — то, что давал разбор без правила; для 114667 ось d без правила пуста (каталог подставляет 52/45 — это не разбор)
        check(tuple(None if x is None else float(x) for x in off) == tuple(None if x is None else float(x) for x in before), f'{sku}: до {before} = разбор без правила {off}')
        check(on == tuple(float(x) for x in after), f'{sku}: после {after} (получилось {on})')
    # правило включено через vkl в файле (не force) — тот же результат, и отпечаток меняется
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'r.json')
        rules = {k: dict(v, vkl=True) for k, v in DSR.load().items()}
        json.dump({'pravila': rules}, open(p, 'w', encoding='utf-8'), ensure_ascii=False)
        os.environ['SCOUT_DIM_SHOP_RULES'] = p
        try:
            check(len(DSR.active()) == 5 and DSR.signature() is not None, 'vkl=true в файле → 5 правил действуют')
            check(DR.rules_fingerprint() != __import__('load3').RULES_FINGERPRINT, 'включённое правило меняет отпечаток → селфтест потребует HASH_VERSION (решение директора)')
            c = CASES[0]
            check(whd(c[1], c[3], c[4], c[2])[0] == (140, 85, 76), 'раздвижной стол Rio: Ш=140 по файлу vkl=true без force')
        finally:
            del os.environ['SCOUT_DIM_SHOP_RULES']
    # нехватка полей — молчим
    check(whd(MM, 'Стул АСТИ', {'Длина': '36', 'Ширина': '47'}, 'стул', 'all')[0][2] is None, 'mnogomebeli стул без «Высоты»: правило молчит, высоту не выдумывает')
    check(whd(MM, 'Стул АСТИ', {'Ширина': '47', 'Высота': '103'}, 'стул', 'all')[0] == whd(MM, 'Стул АСТИ', {'Ширина': '47', 'Высота': '103'}, 'стул')[0], 'mnogomebeli стул без «Длины»: разбор прежний')
    check(whd(MM, 'Стул', {'Длина': 'нет', 'Ширина': '47', 'Высота': '103'}, 'стул', 'all')[0] == whd(MM, 'Стул', {'Длина': 'нет', 'Ширина': '47', 'Высота': '103'}, 'стул')[0], 'Длина не число: правило молчит')
    check(whd(MM, 'Диван', {'Длина': '200', 'Ширина': '90', 'Высота': '80'}, 'диван', 'all')[0] == whd(MM, 'Диван', {'Длина': '200', 'Ширина': '90', 'Высота': '80'}, 'диван')[0], 'другая роль (диван) правилом mnogomebeli не затронута')
    # пуф: любая модель (Z1644 снял список моделей — чертёж подтвердил порядок осей по всем пуфам); без «Высоты» — молчит
    other = {'Длина': '60', 'Ширина': '40', 'Высота': '40', 'Тип габарита': 'Пуф Другой'}
    check(whd(MM, 'Пуф Другой', other, 'пуф', 'all')[0] == (60.0, 40.0, 40.0), 'пуф любой модели (Z1644): Ш = Длина, Г = Ширина, В = Высота')
    nohigh = {'Длина': '60', 'Ширина': '40', 'Тип габарита': 'Пуф Другой'}
    check(whd(MM, 'Пуф Другой', nohigh, 'пуф', 'all')[0] == whd(MM, 'Пуф Другой', nohigh, 'пуф')[0], 'пуф без «Высоты»: правило молчит, разбор прежний')
    # правило по списку моделей (`modeli`) в коде осталось — проверяем на подставном правиле
    sp = {'modeli': {'param': 'Тип габарита', 'znacheniya': ['Пуф BOSS XL Soro']}}
    check(DSR.model_ok(sp, {'Тип габарита': 'Пуф BOSS XL Soro'}) and not DSR.model_ok(sp, {'Тип габарита': 'Пуф Другой'}) and not DSR.model_ok(sp, {}) and DSR.model_ok({}, {}), 'modeli: только модель из списка; списка нет — не ограничено')
    osi_iz_poley_188()
    # раздвижной стол: карточка не повторяет название — молчим
    nm = 'Стол раздвижной X 140+70х85х76'
    check(whd(TD, nm, {'Длина': '190', 'Высота': '76', 'Ширина': '85'}, 'стол садовый', 'all')[0] == whd(TD, nm, {'Длина': '190', 'Высота': '76', 'Ширина': '85'}, 'стол садовый')[0], 'Длина карточки ≠ A+B (190 ≠ 210): правило молчит')
    check(whd(TD, nm, {'Длина': '210', 'Высота': '76', 'Ширина': '90'}, 'стол садовый', 'all')[0] == whd(TD, nm, {'Длина': '210', 'Высота': '76', 'Ширина': '90'}, 'стол садовый')[0], 'Ширина карточки ≠ C: правило молчит')
    _, ev = whd(TD, CASES[1][3], CASES[1][4], 'стол обеденный', 'all')
    check(all(ev[a].get('needs_eyes') and ev[a].get('shop_rule') == 'tvoydom_razdvizhnoj_stol' for a in 'wdh'), 'раздвижной стол: evidence несёт shop_rule и needs_eyes (глазами)')
    # ложные срабатывания шаблона: плед «140х200+10х2», люстра — роль не «стол»
    pl = 'Плед Dome Йерк бежевый 140х200+10х2 см'
    check(whd(TD, pl, {'Длина': '200+10х2 ', 'Ширина': '140'}, 'плед', 'all')[0] == whd(TD, pl, {'Длина': '200+10х2 ', 'Ширина': '140'}, 'плед')[0], 'плед «140х200+10х2»: правилом не затронут')
    # «разобранный» без правила (выключено) тройка берётся как раньше; не-tvoydom — не затронут
    razn = CASES[-1]
    check(whd(99999, razn[3], razn[4], 'стул', 'all')[0] == whd(99999, razn[3], razn[4], 'стул')[0], 'другой магазин: «разобранный» не затронут')
    check(whd(TD, 'Стул TC Breeze 53х44х87 см', {'Ширина': '53', 'Длина': '44', 'Высота': '87'}, 'стул', 'all')[0] == (53.0, 44.0, 87.0), 'обычный стул tvoydom (без «разобранный»): тройка названия по-прежнему авторитет')
    check(DSR.load('/нет/файла') == {}, 'нет файла правил — правил нет, разбор прежний')
    # Z388: ось, отвергнутая паспортом (Z326, fail-closed), правилом магазина не возвращается
    import copy
    prm = {'Длина': '36', 'Ширина': '47', 'Высота': '103'}        # разбор без правил даёт w=47 из «Ширина»; правило магазина ставит w=36 из «Длина»
    DR._PARSER_RULES = None
    allr = copy.deepcopy(DR.parser_rules(enabled_only=False))
    allr['stul_shirina_gabaritnaya'].update(vklyucheno=True, magaziny=[MM], klyuch='Ширина', est_klyuch=['Длина'], net_klyucha=[])   # правило парсера (копия в памяти) судит w из «Ширина»
    try:
        DR._PARSER_RULES = allr
        d0, e0, _ = DR.resolve(MM, 'Стул АСТИ', prm, 'стул', passport={'w': 40.0})              # правила магазинов выключены: 47 против 40 → отказ паспорта
        check(d0['w'] is None and e0['w']['source'] == 'rule-rejected-passport', 'контроль: паспорт 40 отверг ширину 47 из правила парсера (магазины выкл, w=47 против 40)')
        d1, e1, s1 = DR.resolve(MM, 'Стул АСТИ', prm, 'стул', passport={'w': 40.0}, shop_rules='all')
        check(d1['w'] is None and e1['w']['source'] == 'rule-rejected-passport' and e1['w'].get('shop_rule') is None,
              f'ось отвергнута паспортом — правило магазина её не возвращает (w={d1["w"]}, {e1["w"].get("source")})')
        check(d1['d'] == 47.0 and d1['h'] == 103.0 and e1['d'].get('shop_rule') and e1['h'].get('shop_rule'), 'остальные оси правило магазина по-прежнему ставит (d=47, h=103)')
        check('shop-rule' in (s1 or ''), 'счётчик shop-rule считает применённые оси (две из трёх)')
        d2, e2, _ = DR.resolve(MM, 'Стул АСТИ', prm, 'стул', passport={'w': 47.0}, shop_rules='all')       # паспорт принял — отказа нет, правило магазина работает как раньше
        check(d2['w'] == 36.0 and e2['w'].get('shop_rule'), 'паспорт принял ось — правило магазина работает как прежде (w=36 из «Длины»)')
        allr['stul_shirina_gabaritnaya']['vklyucheno'] = False
        d3, _, _ = DR.resolve(MM, 'Стул АСТИ', prm, 'стул', passport={'w': 40.0}, shop_rules='all')
        check(d3['w'] == 36.0, 'нет отказа паспорта (правило парсера выкл) — правило магазина ставит w=36: тест чувствителен к проверке locked')
    finally:
        DR._PARSER_RULES = None
    print('FAIL: %d' % fails if fails else 'все проверки зелёные')
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
