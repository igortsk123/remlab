"""Z188 шаг 2 (№7): размеры задания = размеры карточки. Без базы и сети (база — подставная функция), платного нет."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import mesh_card_dims as MD  # noqa: E402
import mesh_queue as MQ  # noqa: E402

CARD = {'w': 100.0, 'd': 50.0, 'h': 80.0, 'dia': None}


def fake_db(cards):
    """cards: {sku: (w,d,h,dia)} → функция sql → строки; запросы карточек записывает."""
    seen = []

    def db(sql):
        seen.append(sql)
        if 'from products p' in sql:
            return [[sku, *['' if v is None else str(v) for v in c]] for sku, c in cards.items() if "'" + sku + "'" in sql]
        raise AssertionError('лишний запрос: ' + sql[:80])
    db.seen = seen
    return db


def test_карточка_главнее_источника_а_чего_нет_в_карточке_остаётся():
    assert MD.merge({'w': 1, 'd': 2, 'h': 3}, {'w': 10, 'd': None, 'h': 30, 'dia': None}) == {'w': 10.0, 'd': 2.0, 'h': 30.0, 'dia': None}
    assert MD.merge(None, {'w': 5, 'd': 6, 'h': 7}) == {'w': 5.0, 'd': 6.0, 'h': 7.0, 'dia': None}
    assert MD.merge({'w': 5}, None) == {'w': 5.0, 'd': None, 'h': None, 'dia': None}


def test_спрос_без_размеров_получает_размеры_карточки_у_всех_источников():
    want = {'1:a': {'role': 'диван', 'priority': 2, 'dims': None}, '1:b': {'role': 'стул', 'priority': 3, 'dims': None},
            '1:c': {'role': 'шкаф', 'priority': 1, 'dims': {'w': 1, 'd': 1, 'h': 1, 'dia': None}}}
    db = fake_db({'1:a': (200, 90, 80, None), '1:b': (40, 40, 90, None), '1:c': (60, None, 177, None)})
    out = MD.apply_card_dims(want, db)
    assert out['1:a']['dims'] == {'w': 200.0, 'd': 90.0, 'h': 80.0, 'dia': None}
    assert out['1:b']['dims']['h'] == 90.0
    assert out['1:c']['dims'] == {'w': 60.0, 'd': 1.0, 'h': 177.0, 'dia': None}       # устаревшее из сета заменено карточкой; оси нет в карточке — осталась
    assert want['1:a']['dims'] is None                                                # вход не портится


def test_карточки_читаются_пачками_и_чужое_значение_не_подставляется():
    skus = [f'1:{i}' for i in range(MD.CHUNK + 5)]
    db = fake_db({})
    MD.load_card(skus, db)
    assert len(db.seen) == 2
    q = MD.card_sql(["1:o'x"])
    assert "'1:o''x'" in q                                                            # кавычка в ключе экранируется


def test_условие_генерации_и_причины():
    assert MD.block_reason({'w': 5, 'd': 6, 'h': 7}, 'диван') == ''
    assert MD.block_reason({'dia': 40, 'h': 70}, 'лампа') == ''
    assert MD.block_reason(None, 'диван') == MD.CARD_EMPTY
    assert MD.block_reason({'w': 200, 'd': 90}, 'диван') == MD.AXIS_EMPTY
    assert MD.missing_axes({'w': 200, 'd': 90}) == ['h']
    assert MD.missing_axes({'dia': 40}) == ['h']


def test_исключения_только_по_канону_dimless():
    assert MD.block_reason(None, 'ваза') == ''                                        # декор без размеров (слово владельца TG 5663/5665)
    assert MD.block_reason({'w': 40, 'd': 40}, 'плед') == ''
    assert MD.block_reason(None, 'люстра') == MD.CARD_EMPTY                           # свет и мебель без размеров не идут
    assert MD.block_reason(None, None) == MD.CARD_EMPTY


def test_повторная_запись_обновляет_размеры_осями_и_не_затирает():
    sql = MD.UPSERT_DIMS_SQL
    assert 'jsonb_strip_nulls(excluded.dims)' in sql and "jsonb_typeof(mesh_demand.dims)='object'" in sql
    src = open(os.path.join(HERE, '..', 'mesh_queue.py'), encoding='utf-8').read()
    assert '{MD.UPSERT_DIMS_SQL}' in src and 'MD.apply_card_dims(want, db)' in src      # единственная точка: после сборки спроса, до записи


def test_экспорт_берёт_размеры_карточки_и_держит_задания_без_обязательной_оси(tmp_path, monkeypatch):
    rows = [['k1|sha', '1:a', 'диван', 'u1', json.dumps({'w': None, 'd': None, 'h': None, 'dia': None}), 'n1', 'ok', 'v1'],     # None в спросе, карточка полная
            ['k2|sha', '1:b', 'люстра', 'u2', 'null', 'n2', 'ok', 'v1'],                                                         # карточка пуста → ждёт размер
            ['k3|sha', '1:c', 'шкаф', 'u3', json.dumps({'w': 60, 'd': 60, 'h': 177}), 'n3', 'ok', 'v1'],                          # в спросе старое (60×60×177), в карточке 60×55×177
            ['k4|sha', '1:d', 'диван', 'u4', json.dumps({'w': 200, 'd': 90}), 'n4', 'ok', 'v1']]                                # нет высоты → ждёт размер
    cards = {'1:a': (200, 90, 80, None), '1:c': (60, 55, 177, None), '1:d': (200, 90, None, None)}
    inner = fake_db(cards)

    def db(sql):
        return rows if 'from mesh_jobs j' in sql else inner(sql)
    monkeypatch.setattr(MQ, 'db', db)
    monkeypatch.setattr(MQ, 'size_guard', lambda: 0)
    monkeypatch.setattr(MQ, 'photo_hold', lambda items: {})      # ворота фото — свой тест (test_z191_vorota, test_оба_ворота…)
    monkeypatch.setattr(MQ, 'passport_observe', lambda *a, **k: None)
    monkeypatch.setattr(MQ, 'passport_report', lambda *a, **k: None)
    path = str(tmp_path / 'batch.json')
    MQ.export(path)
    out = json.load(open(path, encoding='utf-8'))
    by = {j['sku']: j['dims_cm'] for j in out['jobs']}
    assert sorted(by) == ['1:a', '1:c']
    assert by['1:a'] == {'w': 200.0, 'd': 90.0, 'h': 80.0, 'dia': None}
    assert by['1:c']['d'] == 55.0                                                     # карточка главнее записанного в спросе
    wait = json.load(open(path + '.waiting-size.json', encoding='utf-8'))
    assert wait['waiting_size'] == 2
    assert {w['sku']: w['reason'] for w in wait['items']} == {'1:b': MD.CARD_EMPTY, '1:d': MD.AXIS_EMPTY}
    assert [w['missing'] for w in wait['items'] if w['sku'] == '1:d'] == [['h']]


def test_сухой_прогон_до_после_и_только_чтение():
    rows = MD.dry_rows([['1:a', 'wanted', '2', 'диван', '', '200', '90', '80', '', 'divan.ru'],
                        ['1:b', 'wanted', '1', 'люстра', 'null', '', '', '', '', 'divan.ru'],
                        ['1:c', 'wanted', '2', 'шкаф', '{"w": 60, "d": 60, "h": 177}', '60', '55', '177', '', 'tvoydom.ru'],
                        ['bad']])
    assert [r['cls_before'] for r in rows] == ['lost', 'card_empty', 'differs']
    assert [r['cls_after'] for r in rows] == ['ok', 'card_empty', 'ok']
    s = MD.dry_summary(rows)
    assert s['исправлено (lost/differs → ok)'] == 2 and s['без условия генерации после (ждёт размер)'] == 1
    assert s['ждёт размер по причинам'] == {MD.CARD_EMPTY: 1}
    assert len(MD.dry_tsv(rows).splitlines()) == 4
    for sql in (MD.SQL_DRY_QUEUED, MD.SQL_DRY_ALL):
        assert sql.lstrip().lower().startswith('select') and not any(w in sql.lower() for w in ('insert ', 'update ', 'delete ', 'alter ', 'drop '))
    assert 'begin read only' in open(MD.__file__, encoding='utf-8').read()


def test_оба_ворота_в_одном_экспорте_задержанное_по_фото_не_идёт_ни_в_выдачу_ни_в_ждёт_размер(tmp_path, monkeypatch, capsys):
    """Порядок ворот: фото-задержка → размер (Z191 п.2 + Z188). Задержанный по фото без размера — только «задержан по фото»."""
    H = 'a' * 8
    rows = [[f'{s}|{H}|v1', s, 'диван', 'u', 'null', 'имя', 'ok', 'v1'] for s in ('9:ok', '9:foto', '9:razmer', '9:oba')]
    cards = {'9:ok': (200, 90, 80, None), '9:foto': (200, 90, 80, None), '9:oba': (None, None, None, None)}      # 9:razmer — карточки нет совсем
    inner = fake_db(cards)

    def db(sql):
        return rows if 'from mesh_jobs j' in sql else inner(sql)
    monkeypatch.setattr(MQ, 'db', db)
    monkeypatch.setattr(MQ, 'size_guard', lambda: 0)
    monkeypatch.setattr(MQ, 'photo_hold', lambda items: {s: 'hesh_ne_tot' for s in ('9:foto', '9:oba')})
    monkeypatch.setattr(MQ, 'passport_observe', lambda *a, **k: None)
    monkeypatch.setattr(MQ, 'passport_report', lambda *a, **k: None)
    path = str(tmp_path / 'batch.json')
    MQ.export(path)
    got = [j['sku'] for j in json.load(open(path, encoding='utf-8'))['jobs']]
    assert got == ['9:ok']                                                                  # годные: фото и размер
    wait = json.load(open(path + '.waiting-size.json', encoding='utf-8'))
    assert [w['sku'] for w in wait['items']] == ['9:razmer']                                # «ждёт размер» — только прошедшие фото-ворота
    out = capsys.readouterr().out
    assert '9:oba не идёт в генерацию — hesh_ne_tot' in out and 'ждёт размер: 9:oba' not in out
    # карточки задержанных по фото даже не читаются: лишнего запроса нет
    assert not any("'9:foto'" in q or "'9:oba'" in q for q in inner.seen)
