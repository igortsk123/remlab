"""Z186 (направление №7, Astra 28.12): сломанный реестр свежести блокирует источник; дубли с разными значениями и неизвестные категории — в отчёт с
ответственным; устаревшее обогащение не идёт в НОВУЮ генерацию. Без базы и сети, платных вызовов нет."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import load3 as L  # noqa: E402
import mesh_queue as MQ  # noqa: E402
import pool_gate as PG  # noqa: E402

SCOUT = os.path.join(HERE, '..')


def read(name):
    return open(os.path.join(SCOUT, name), encoding='utf-8').read()


# ---------- реестр свежести ----------
def test_нет_файла_или_битый_файл_реестра_это_None_а_не_пусто(tmp_path):
    assert L.load_fresh(str(tmp_path / 'нет.json')) is None
    bad = tmp_path / 'bad.json'
    bad.write_text('{не json', encoding='utf-8')
    assert L.load_fresh(str(bad)) is None
    lst = tmp_path / 'list.json'
    lst.write_text('[1, 2]', encoding='utf-8')
    assert L.load_fresh(str(lst)) is None                                  # JSON, но не словарь — тоже не реестр
    ok = tmp_path / 'ok.json'
    ok.write_text(json.dumps({'abc': {'state': 'fresh'}}), encoding='utf-8')
    assert L.load_fresh(str(ok)) == {'abc': {'state': 'fresh'}}


def test_источник_без_явного_fresh_блокируется():
    reg = {'a': {'state': 'fresh'}, 'b': {'state': 'stale'}, 'c': {'state': 'empty'}, 'd': {'state': 'broken'}, 'e': {}, 'f': 'мусор', 'g': {'state': 'новое'}}
    assert L.feed_block_reason(reg, 'a') is None
    for fh in ('b', 'c', 'd', 'e', 'f', 'g', 'нет-в-реестре'):
        assert L.feed_block_reason(reg, fh), fh                            # причина названа — источник не грузится
    assert 'не zip' in L.feed_block_reason(reg, 'a', zip_ok=False)


def test_нет_реестра_блокирует_каждый_источник_с_причиной():
    for fh in ('1b9f77d20e11', 'hoff'):
        why = L.feed_block_reason(None, fh)
        assert why and 'реестр' in why


def test_три_загрузчика_решают_одним_правилом_и_старого_условия_нет():
    for name in ('load3.py', 'room_catalog.py', 'hall_extra_roles.py'):
        src = read(name)
        assert 'feed_block_reason(' in src, name
        assert "in ('broken', 'stale', 'empty')" not in src, f'{name}: прежнее условие, где пустой реестр = «грузим всё»'


# ---------- дубли и неизвестные категории ----------
def offer(eid='1', **kw):
    o = {'mid': 7, 'eid': eid, 'shop': 'shop.ru', 'name': 'Диван', 'brand': 'B', 'url': 'u', 'pic': 'p', 'pic_hd': None, 'price': 100,
         'oldprice': None, 'cid': '5', 'article': None, 'params': {'Цвет': 'Серый'}, 'accepted': True, 'known': True, 'cat_path': 'Диваны'}
    o.update(kw)
    return o


def test_одинаковый_дубль_не_конфликт_разный_конфликт_с_полем_и_ответственным():
    same = L.dedupe_conflicts([offer(), offer()])
    assert same == []
    c = L.dedupe_conflicts([offer(), offer(price=90), offer(eid='2'), offer(eid='2', params={'Цвет': 'Белый'})])
    assert sorted((x['eid'], tuple(x['fields'])) for x in c) == [('1', ('price',)), ('2', ('params',))]
    assert all(x['owner'] and x['shop'] == 'shop.ru' for x in c)
    assert c[0]['first']['price'] == 100                                   # победитель — первая строка, и это записано


def test_порядок_параметров_и_регистр_не_делают_конфликт():
    a = offer(params={'Цвет': 'Серый', 'Материал': 'Ткань'})
    b = offer(params={'материал': ' ткань ', 'цвет': 'серый'})
    assert L.dedupe_conflicts([a, b]) == []


def test_неизвестные_категории_считаются_по_магазину_и_категории_и_ответственный_назван():
    rows = [offer(accepted=False, known=False, cid='9', cat_path='Новое')] * 3 + [offer(accepted=False, known=True), offer(accepted=True, known=False, cid='8'),
                                                                            offer(accepted=False, known=False, cid='9x')]
    u = L.unknown_categories(rows, mixed={'7:9x'})
    assert [(x['cid'], x['offers']) for x in u] == [('9', 3)] and u[0]['owner']


def test_отчёт_пишется_целиком_и_читается(tmp_path):
    p = tmp_path / 'r.json'
    conf = L.dedupe_conflicts([offer(), offer(price=1)])
    out = L.write_report(conf, [], {7: 'abcdef0123456789'}, [{'feed': 'x', 'reason': 'нет реестра'}], str(p))
    d = json.load(open(out, encoding='utf-8'))
    assert d['dublikaty_s_raznymi_znacheniyami'][0]['feed'] == 'abcdef012345'
    assert d['istochniki_zablokirovany'][0]['reason'] == 'нет реестра'
    assert not os.path.exists(str(p) + '.tmp')                              # переименование состоялось


def test_run_пишет_отчёт_и_строки_WARN():
    src = read('load3.py')
    assert 'conflicts = dedupe_conflicts(accepted)' in src and src.index('conflicts = dedupe_conflicts(accepted)') < src.index('accepted, dups = dedupe(accepted)')
    assert 'WARN:dedupe_conflict' in src and 'WARN:unknown_category' in src and 'write_report(' in src


# ---------- смена фото/описания/размеров → новая оценка, без смены → без оплаты ----------
def test_хеши_меняются_только_при_смене_смысла():
    base = (L.text_hash('Диван', 'мягкий'), L.geometry_hash(200, 90, 80, None, None), L.image_hash('https://x/a.jpg'), L.attrs_hash({'Цвет': 'Серый'}))
    same = (L.text_hash('Диван', 'мягкий'), L.geometry_hash(200, 90, 80, None, None), L.image_hash('https://x/a.jpg'), L.attrs_hash({'цвет': ' серый '}))
    assert base == same                                                     # ничего не менялось → статус остаётся, повторной оценки нет
    assert L.text_hash('Диван', 'новое описание') != base[0]                # описание
    assert L.geometry_hash(210, 90, 80, None, None) != base[1]              # размеры
    assert L.image_hash('https://x/b.jpg') != base[2]                       # фото


def test_смена_хешей_делает_stale_а_неизменённое_сохраняет_статус():
    sql = read('load3.py')
    i = sql.index('enrichment_status=case')
    block = sql[i:i + 900]
    assert "e.payload is null then 'pending'" in block
    for h in ('text_hash', 'geometry_hash', 'image_hash', 'attrs_hash'):
        assert f'e.{h} is distinct from excluded.{h}' in block
    assert "then 'stale'" in block and "else coalesce(e.enrichment_status,'current')" in block


def test_переобогащение_берёт_только_не_current_а_лимит_суток_не_тронут():
    enr = read('enrich.py')
    assert "coalesce(enrichment_status,'current')='current'" in enr         # todo(): current пропускается — без повторной оплаты
    assert 'ENRICH_DAILY_LIMIT:-200' in read('refresh_daily.sh')           # дневной предел платного обогащения прежний


# ---------- устаревшее обогащение не идёт в новую генерацию ----------
def test_условие_current_и_разбор_спроса():
    assert PG.enrichment_current('x.s') == "coalesce(x.s, 'none') = 'current'"
    keep, held = PG.current_skus({'a': 1, 'b': 2, 'c': 3}, {'a', 'c'})
    assert keep == {'a': 1, 'c': 3} and held == {'b': 2}


def test_гейт_спроса_откладывает_не_current_и_терпит_сбой_базы(monkeypatch, capsys):
    seen = {}

    def fake_db(sql):
        seen['sql'] = sql
        return [['1:a'], ['1:c']]
    monkeypatch.setattr(MQ, 'db', fake_db)
    want = {'1:a': {}, '1:b': {}, '1:c': {}}
    assert sorted(MQ.enrichment_gate(want)) == ['1:a', '1:c']
    assert "= 'current'" in seen['sql'] and "'1:b'" in seen['sql']
    assert '1:b' in capsys.readouterr().out                                 # отложенный назван в логе

    def broken(sql):
        raise RuntimeError('нет базы')
    monkeypatch.setattr(MQ, 'db', broken)
    assert MQ.enrichment_gate(want) == want                                 # сбой запроса — спрос не обнуляем
    assert MQ.enrichment_gate({}) == {}


def test_gate_стоит_до_записи_спроса_а_выдача_и_задания_проверяют_current():
    q = read('mesh_queue.py')
    assert q.index('want = enrichment_gate(want)') < q.index('insert into mesh_demand')
    assert 'PG.enrichment_current' in q[q.index('def export'):]            # выдача на Salad: в батч не идёт не-current
    s = read('mesh_scheduler.py')
    assert 'PG.enrichment_current' in s[s.index('def main'):] and 'insert into mesh_jobs' in s


def test_готовые_меши_гейт_не_трогает():
    """Гейт работает только по словарю нового спроса и не пишет в базу: ни delete, ни update, ни revision в его теле."""
    import inspect
    body = inspect.getsource(MQ.enrichment_gate).lower()
    for bad in ('insert ', 'update ', 'delete ', 'asset_revisions', 'drop '):
        assert bad not in body, bad
    assert 'select e.shop_mid' in body
