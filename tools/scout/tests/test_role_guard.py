"""Z1730: роль каталога против ответа модели (role_guard.py, rules/role-feed-guard.json). БД и платное не трогаются.
Фикстура fixtures/role_guard_z1730.tsv — РЕАЛЬНЫЕ строки devdb на 31.12.2026 (SELECT: sku, канал, role_feed, роль модели, название): все 15 азуровских
«гардеробная система → шкаф» (hoff.ru, ТИТАН-GS), 29 прежних того же вида (из них 2 настоящих шкафа «Оскар» — Z1760), остальные «гардеробная система»
с другим ответом, вешалки и контрольный шкаф.
Z1760 (по Z1748, глазом 44 товара): правило для «гардеробной системы» — только если в названии есть «систем»; два «Оскара» остаются шкафами, 42 остальных → «другое»."""
import sys
from pathlib import Path

SCOUT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCOUT))
import role_guard as RG  # noqa: E402

FIX = SCOUT / 'tests' / 'fixtures' / 'role_guard_z1730.tsv'
ROWS = [ln.split('\t') for ln in FIX.read_text(encoding='utf-8').splitlines() if ln.strip()]
ON = {'vklyucheno': True, 'pravila': [
    {'role_feed': ['гардеробная система'], 'nazvanie_soderzhit': ['систем'], 'zapret': ['шкаф'], 'podstavit': 'другое'},
    {'role_feed': ['вешалка'], 'zapret': ['шкаф'], 'podstavit': 'другое'}]}
OSKAR = ('900001:18871417', '900001:18871703')   # «Шкаф открытый Оскар» (спорный, человеку) и «Угловой шкаф 1-дверный Оскар Мун» (закрытый, настоящий шкаф)


def rows(kanal, feed, model):
    return [r for r in ROWS if r[1] == kanal and r[2] == feed and r[3] == model]


def sistemy_shkaf():
    """Все «гардеробная система → шкаф» из фикстуры (15 азура + 29 прежних = 44)."""
    return rows('azure', 'гардеробная система', 'шкаф') + rows('база', 'гардеробная система', 'шкаф')


def test_фикстура_настоящая_15_азура_и_29_прежних():
    assert len(rows('azure', 'гардеробная система', 'шкаф')) == 15      # 15 из 1000 (Z1698)
    assert len(rows('база', 'гардеробная система', 'шкаф')) == 29
    assert all(r[0].startswith('900001:') for r in rows('azure', 'гардеробная система', 'шкаф'))   # все из одного магазина


def test_42_реальных_товара_шкаф_становится_другое():
    nuzhnye = [r for r in sistemy_shkaf() if r[0] not in OSKAR]
    assert len(nuzhnye) == 42
    for r in nuzhnye:
        assert 'систем' in r[4].lower(), r[4]                       # в названии есть «систем» — условие правила выполнено
        assert RG.fix_role(r[2], r[3], ON, r[4]) == 'другое', r[4]


def test_оба_оскара_остаются_шкафами():
    """Z1760: настоящий закрытый шкаф категории и спорный открытый пенал правило не трогает (спорный — решает человек, Z1748 ❓1)."""
    oskary = [r for r in sistemy_shkaf() if r[0] in OSKAR]
    assert len(oskary) == 2 and {r[4] for r in oskary} == {'Шкаф открытый Оскар', 'Угловой шкаф 1-дверный Оскар Мун'}
    for r in oskary:
        assert 'систем' not in r[4].lower()
        assert RG.fix_role(r[2], r[3], ON, r[4]) == 'шкаф', r[4]


def test_остальные_ответы_не_трогаем():
    for r in ROWS:
        if (r[2], r[3]) != ('гардеробная система', 'шкаф') and not (r[2] == 'вешалка' and r[3] == 'шкаф'):
            assert RG.fix_role(r[2], r[3], ON, r[4]) == r[3], r      # «другое», «стеллаж» (спорно, человеку), контрольный шкаф с role_feed «шкаф»


def test_настоящий_шкаф_каталога_остаётся_шкафом():
    ctrl = [r for r in ROWS if r[2] == 'шкаф' and r[3] == 'шкаф']
    assert ctrl and all(RG.fix_role(r[2], r[3], ON, r[4]) == 'шкаф' for r in ctrl)   # модульная гардеробная divan.ru с role_feed «шкаф» — правило по названию не нужно


def test_условие_по_названию_регистр_и_отсутствие_названия():
    assert RG.fix_role('гардеробная система', 'шкаф', ON, 'ГАРДЕРОБНАЯ СИСТЕМА ТИТАН') == 'другое'      # регистр не важен
    assert RG.fix_role('гардеробная система', 'шкаф', ON, 'Система хранения «Собери сам»') == 'другое'
    assert RG.fix_role('гардеробная система', 'шкаф', ON, 'Шкаф Оскар') == 'шкаф'
    assert RG.fix_role('гардеробная система', 'шкаф', ON, None) == 'шкаф'        # названия нет — условие не выполнено, роль не трогаем
    assert RG.fix_role('гардеробная система', 'шкаф', ON) == 'шкаф'
    assert RG.fix_role('гардеробная система', 'шкаф', ON, '') == 'шкаф'


def test_пустая_подстрока_не_заменяет_название():
    """Подстрока '' есть в любой строке, в том числе в пустой: без названия правило всё равно не должно применяться."""
    weak = {'vklyucheno': True, 'pravila': [dict(ON['pravila'][0], nazvanie_soderzhit=[''])]}
    assert RG.fix_role('гардеробная система', 'шкаф', weak, None) == 'шкаф'
    assert RG.fix_role('гардеробная система', 'шкаф', weak, '') == 'шкаф'


def test_вешалка_прежнее_поведение_без_условия_по_названию():
    for nm in (None, '', 'Вешалка напольная Пико 4', 'Шкаф-вешалка'):
        assert RG.fix_role('вешалка', 'шкаф', ON, nm) == 'другое', nm
    assert RG.fix_role('вешалка', 'другое', ON, 'Вешалка') == 'другое'


def test_рубильник_выкл_ничего_не_меняет():
    off = dict(ON, vklyucheno=False)
    assert RG.fix_role('гардеробная система', 'шкаф', off, 'Гардеробная система') == 'шкаф'
    assert RG.fix_role('гардеробная система', 'шкаф') == 'шкаф'   # боевой файл в ветке — ВЫКЛ
    assert RG.load_rules()['vklyucheno'] is False


def test_правило_в_файле_то_же_что_проверено_здесь():
    assert RG.load_rules()['pravila'] == ON['pravila']      # «стеллаж» в запрет не попадает без решения человека


def test_пустые_значения_без_падения():
    assert RG.fix_role(None, 'шкаф', ON) == 'шкаф'
    assert RG.fix_role('вешалка', None, ON) is None
    assert RG.fix_role('', '', ON) == ''
    assert RG.fix_role('гардеробная система', None, ON, 'Система') is None


def test_guard_не_меняет_исходный_ответ_и_помнит_прежнюю_роль():
    m = {'role': 'шкаф', 'materials': ['металл']}
    out = RG.guard({'role_feed': 'гардеробная система'}, m, ON, 'Гардеробная система ТИТАН')
    assert out['role'] == 'другое' and out['role_do_pravila'] == 'шкаф' and out['materials'] == ['металл']
    assert m == {'role': 'шкаф', 'materials': ['металл']}
    same = RG.guard({'role_feed': 'шкаф'}, m, ON, 'Шкаф')
    assert same is m and 'role_do_pravila' not in same
    oskar = RG.guard({'role_feed': 'гардеробная система'}, m, ON, 'Угловой шкаф 1-дверный Оскар Мун')
    assert oskar is m                                                           # Z1760: настоящий шкаф — ответ тот же объект, роль «шкаф»


def test_правило_без_номеров_товаров():
    txt = (SCOUT / 'rules' / 'role-feed-guard.json').read_text(encoding='utf-8') + (SCOUT / 'role_guard.py').read_text(encoding='utf-8')
    assert not any(r[0].split(':')[1] in txt for r in ROWS if len(r[0].split(':')[1]) > 5)


def test_enrich_save_применяет_правило(monkeypatch):
    """Единый путь записи: все три ветки enrich.save проходят через guard и передают название (запись в БД подменена)."""
    import enrich as E
    seen = []
    monkeypatch.setattr(E, 'sql', lambda q, inp=None: seen.append(q) or '')
    monkeypatch.setattr(RG, 'load_rules', lambda path=None: ON)
    monkeypatch.setattr(E, 'flags', lambda r0: [])
    monkeypatch.setattr(E, 'quality', lambda r0, m: 0.5)
    it = {'mid': 900001, 'eid': 'X1', 'name': 'Гардеробная система ТИТАН-GS'}
    r0 = {'role_feed': 'гардеробная система'}
    E.save([(it, r0, {'role': 'шкаф'})])                                             # без картинки
    E.save([(it, r0, {'role': 'шкаф'}, {'styles': {}})])                             # пара текст+картинка
    E.save([(it, r0, {'role': 'шкаф', 'styles': {}})], vision=True)                  # ответ с картинкой поверх текста
    seen = [q for q in seen if 'insert' not in q.lower() and 'update product_enrichment' in q]
    assert len(seen) == 3
    for q in seen:
        assert '"role": "другое"' in q and '"role_do_pravila": "шкаф"' in q, q[:300]


def test_enrich_save_оскар_остаётся_шкафом_во_всех_трёх_ветках(monkeypatch):
    """Z1760: настоящий шкаф категории проходит все три ветки записи без смены роли."""
    import enrich as E
    seen = []
    monkeypatch.setattr(E, 'sql', lambda q, inp=None: seen.append(q) or '')
    monkeypatch.setattr(RG, 'load_rules', lambda path=None: ON)
    monkeypatch.setattr(E, 'flags', lambda r0: [])
    monkeypatch.setattr(E, 'quality', lambda r0, m: 0.5)
    it = {'mid': 900001, 'eid': 'X2', 'name': 'Угловой шкаф 1-дверный Оскар Мун'}
    r0 = {'role_feed': 'гардеробная система'}
    E.save([(it, r0, {'role': 'шкаф'})])
    E.save([(it, r0, {'role': 'шкаф'}, {'styles': {}})])
    E.save([(it, r0, {'role': 'шкаф', 'styles': {}})], vision=True)
    seen = [q for q in seen if 'insert' not in q.lower() and 'update product_enrichment' in q]
    assert len(seen) == 3
    for q in seen:
        assert '"role": "шкаф"' in q and 'role_do_pravila' not in q, q[:300]
