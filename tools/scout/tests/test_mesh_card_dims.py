"""Z188 шаг 2 (№7): размеры задания = размеры карточки. Без базы и сети (база — подставная функция), платного нет."""
import json
import os
import sys

import pytest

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


# ---------- Z187 ч.2: «ждёт проверки человеком» — тот же список ожидания ----------
def test_ждёт_проверки_человеком_после_фото_и_размера_размеры_не_меняются(tmp_path, monkeypatch, capsys):
    """Порядок ворот: фото-задержка → размер → проверка человеком. Годный проходит; в списке проверки с размером — ждёт проверки, без размера — «ждёт размер»."""
    H = 'a' * 8
    skus = ('9:ok', '9:prov', '9:prov-bez-razmera', '9:prov-foto')
    rows = [[f'{s}|{H}|v1', s, 'диван', 'u', 'null', 'имя', 'ok', 'v1'] for s in skus]
    cards = {'9:ok': (200, 90, 80, None), '9:prov': (210, 95, 85, None), '9:prov-foto': (200, 90, 80, None), '9:prov-bez-razmera': (None, None, None, None)}
    inner = fake_db(cards)

    def db(sql):
        return rows if 'from mesh_jobs j' in sql else inner(sql)
    review = {s: {'reshenie': 'проверить человеком', 'kod': 'P4', 'osnovanie': 'тест'} for s in ('9:prov', '9:prov-bez-razmera', '9:prov-foto')}
    monkeypatch.setattr(MQ, 'db', db)
    monkeypatch.setattr(MQ, 'size_guard', lambda: 0)
    monkeypatch.setattr(MQ, 'photo_hold', lambda items: {'9:prov-foto': 'hesh_ne_tot'})
    monkeypatch.setattr(MD, 'load_review', lambda path=None: review)
    monkeypatch.setattr(MQ, 'passport_observe', lambda *a, **k: None)
    monkeypatch.setattr(MQ, 'passport_report', lambda *a, **k: None)
    path = str(tmp_path / 'batch.json')
    MQ.export(path)
    assert [j['sku'] for j in json.load(open(path, encoding='utf-8'))['jobs']] == ['9:ok']
    wait = json.load(open(path + '.waiting-size.json', encoding='utf-8'))
    assert {w['sku']: w['reason'] for w in wait['items']} == {'9:prov': MD.REVIEW, '9:prov-bez-razmera': MD.CARD_EMPTY}       # фото-задержанный сюда не попадает
    assert wait['by_reason'] == {MD.REVIEW: 1, MD.CARD_EMPTY: 1} and wait['waiting_size'] == 2
    w = [x for x in wait['items'] if x['sku'] == '9:prov'][0]
    assert w['dims'] == {'w': 210.0, 'd': 95.0, 'h': 85.0, 'dia': None} and w['review']['kod'] == 'P4'                          # размеры карточки как есть, не угаданы
    assert 'ждёт проверки человеком: 9:prov (диван)' in capsys.readouterr().out


def test_список_проверки_читается_а_сбой_чтения_не_пускает_выдачу(tmp_path):
    ok = tmp_path / 'r.json'
    ok.write_text(json.dumps({'items': {'1:a': {'reshenie': 'править тип', 'kod': 'T1'}}}), encoding='utf-8')
    assert MD.load_review(str(ok)) == {'1:a': {'reshenie': 'править тип', 'kod': 'T1'}}
    assert MD.review_reason('1:a', MD.load_review(str(ok))) == MD.REVIEW and MD.review_reason('1:z', {}) == ''
    bad = tmp_path / 'bad.json'
    bad.write_text('{не json', encoding='utf-8')
    noitems = tmp_path / 'ni.json'
    noitems.write_text(json.dumps({'items': ['1:a']}), encoding='utf-8')
    for p in (str(bad), str(noitems), str(tmp_path / 'нет.json')):
        with pytest.raises(Exception):                        # «сбой → пускаем» нельзя: деньги важнее простоя
            MD.load_review(p)


def test_список_проверки_в_репозитории_только_решения_человеку_и_правка_типа():
    d = json.load(open(MD.REVIEW_PATH, encoding='utf-8'))
    items = d['items']
    assert d['n'] == len(items) and len(items) > 0
    assert {v['reshenie'] for v in items.values()} <= {'проверить человеком', 'править тип'}
    assert all(':' in s and v['kod'] and v['osnovanie'] for s, v in items.items())
    assert sum(1 for v in items.values() if v['kod'] == 'K1') == 19 and all(s.startswith('900001:') for s, v in items.items() if v['kod'] == 'K1')   # кровати hoff: спальное место меньше матраса (a5 ❓15 б)
    assert 'hoff' in d['_edinica_hoff'] and 'верим с оговоркой' in d['_edinica_hoff']                                                              # единица hoff — пометка, не задержка (❓15 в)
    assert not any(k in v for v in items.values() for k in ('w', 'd', 'h', 'dims', 'razmery'))        # размеров в списке нет: не подставляем и не угадываем
