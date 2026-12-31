"""Z1730: роль каталога против ответа модели (role_guard.py, rules/role-feed-guard.json). БД и платное не трогаются.
Фикстура fixtures/role_guard_z1730.tsv — РЕАЛЬНЫЕ строки devdb на 31.12.2026 (SELECT: sku, канал, role_feed, роль модели, название): все 15 азуровских
«гардеробная система → шкаф» (hoff.ru, ТИТАН-GS), 29 прежних того же вида, остальные «гардеробная система» с другим ответом, вешалки и контрольный шкаф."""
import sys
from pathlib import Path

SCOUT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCOUT))
import role_guard as RG  # noqa: E402

FIX = SCOUT / 'tests' / 'fixtures' / 'role_guard_z1730.tsv'
ROWS = [ln.split('\t') for ln in FIX.read_text(encoding='utf-8').splitlines() if ln.strip()]
ON = {'vklyucheno': True, 'pravila': [{'role_feed': ['гардеробная система', 'вешалка'], 'zapret': ['шкаф'], 'podstavit': 'другое'}]}


def rows(kanal, feed, model):
    return [r for r in ROWS if r[1] == kanal and r[2] == feed and r[3] == model]


def test_фикстура_настоящая_15_азура_и_29_прежних():
    assert len(rows('azure', 'гардеробная система', 'шкаф')) == 15      # 15 из 1000 (Z1698)
    assert len(rows('база', 'гардеробная система', 'шкаф')) == 29
    assert all(r[0].startswith('900001:') for r in rows('azure', 'гардеробная система', 'шкаф'))   # все из одного магазина


def test_15_реальных_товаров_шкаф_становится_другое():
    for r in rows('azure', 'гардеробная система', 'шкаф') + rows('база', 'гардеробная система', 'шкаф'):
        assert RG.fix_role(r[2], r[3], ON) == 'другое', r[4]


def test_остальные_ответы_не_трогаем():
    for r in ROWS:
        if (r[2], r[3]) != ('гардеробная система', 'шкаф') and not (r[2] == 'вешалка' and r[3] == 'шкаф'):
            assert RG.fix_role(r[2], r[3], ON) == r[3], r      # «другое», «стеллаж» (спорно, человеку), контрольный шкаф с role_feed «шкаф»


def test_настоящий_шкаф_каталога_остаётся_шкафом():
    ctrl = [r for r in ROWS if r[2] == 'шкаф' and r[3] == 'шкаф']
    assert ctrl and all(RG.fix_role(r[2], r[3], ON) == 'шкаф' for r in ctrl)   # модульная гардеробная divan.ru с role_feed «шкаф» — правило по названию не нужно


def test_рубильник_выкл_ничего_не_меняет():
    off = dict(ON, vklyucheno=False)
    assert RG.fix_role('гардеробная система', 'шкаф', off) == 'шкаф'
    assert RG.fix_role('гардеробная система', 'шкаф') == 'шкаф'   # боевой файл в ветке — ВЫКЛ


def test_правило_в_файле_то_же_что_проверено_здесь():
    assert RG.load_rules()['pravila'] == ON['pravila']      # «стеллаж» в запрет не попадает без решения человека


def test_пустые_значения_без_падения():
    assert RG.fix_role(None, 'шкаф', ON) == 'шкаф'
    assert RG.fix_role('вешалка', None, ON) is None
    assert RG.fix_role('', '', ON) == ''


def test_guard_не_меняет_исходный_ответ_и_помнит_прежнюю_роль():
    m = {'role': 'шкаф', 'materials': ['металл']}
    out = RG.guard({'role_feed': 'гардеробная система'}, m, ON)
    assert out['role'] == 'другое' and out['role_do_pravila'] == 'шкаф' and out['materials'] == ['металл']
    assert m == {'role': 'шкаф', 'materials': ['металл']}
    same = RG.guard({'role_feed': 'шкаф'}, m, ON)
    assert same is m and 'role_do_pravila' not in same


def test_правило_без_номеров_товаров():
    txt = (SCOUT / 'rules' / 'role-feed-guard.json').read_text(encoding='utf-8') + (SCOUT / 'role_guard.py').read_text(encoding='utf-8')
    assert not any(r[0].split(':')[1] in txt for r in ROWS if len(r[0].split(':')[1]) > 5)


def test_enrich_save_применяет_правило(monkeypatch):
    """Единый путь записи: все три ветки enrich.save проходят через guard (запись в БД подменена)."""
    import enrich as E
    seen = []
    monkeypatch.setattr(E, 'sql', lambda q, inp=None: seen.append(q) or '')
    monkeypatch.setattr(RG, 'load_rules', lambda path=None: ON)
    monkeypatch.setattr(E, 'flags', lambda r0: [])
    monkeypatch.setattr(E, 'quality', lambda r0, m: 0.5)
    it = {'mid': 900001, 'eid': 'X1'}
    r0 = {'role_feed': 'гардеробная система'}
    E.save([(it, r0, {'role': 'шкаф'})])                                             # без картинки
    E.save([(it, r0, {'role': 'шкаф'}, {'styles': {}})])                             # пара текст+картинка
    E.save([(it, r0, {'role': 'шкаф', 'styles': {}})], vision=True)                  # ответ с картинкой поверх текста
    seen = [q for q in seen if 'insert' not in q.lower() and 'update product_enrichment' in q]
    assert len(seen) == 3
    for q in seen:
        assert '"role": "другое"' in q and '"role_do_pravila": "шкаф"' in q, q[:300]
