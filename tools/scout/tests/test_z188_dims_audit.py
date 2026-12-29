"""Z188 шаг 1 (№7): прогон «размеры карточки ↔ размеры задания». Без базы и сети (строки подставные), только чтение, платного нет."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import z188_dims_audit as Z  # noqa: E402

N = {a: None for a in Z.AXES}
CARD = {'w': 100.0, 'd': 50.0, 'h': 80.0, 'dia': None}


def row(key, dims, prio='2', card=('100', '50', '80', ''), shop='divan.ru'):
    return [key, '1:' + key, 'queued', prio, dims, *card, 'param:3', shop]


def test_класс_ok_допуск_полсантиметра():
    assert Z.classify({'w': 100.0, 'd': 50.4, 'h': 80.0, 'dia': None}, CARD) == ('ok', [])
    assert Z.classify({'w': 100.0, 'd': 50.6, 'h': 80.0, 'dia': None}, CARD) == ('differs', ['d'])


def test_потеряна_ось_которая_есть_в_карточке():
    assert Z.classify(N, CARD) == ('lost', ['w', 'd', 'h'])
    assert Z.classify({'w': 100.0, 'd': None, 'h': 80.0, 'dia': None}, CARD) == ('lost', ['d'])


def test_пустая_карточка_не_ошибка_передачи():
    assert Z.classify(N, N) == ('card_empty', [])


def test_формы_размеров_задания():
    assert Z.parse_dims('')[0] == 'none' and Z.parse_dims('null')[0] == 'none'
    assert Z.parse_dims('{"d": null, "h": null, "w": null, "dia": null}')[0] == 'allnull'
    assert Z.parse_dims('{"d": 5, "w": 6}')[0] == 'dict'


def test_условие_генерации():
    assert Z.required_ok({'w': 1.0, 'd': 1.0, 'h': 1.0, 'dia': None})
    assert Z.required_ok({'w': None, 'd': None, 'h': 70.0, 'dia': 40.0})
    assert not Z.required_ok({'w': 1.0, 'd': None, 'h': 1.0, 'dia': None})


def test_откуда_потеряно_по_форме_строки_спроса():
    assert 'demand_reserve' in Z.origin('3', 'none', 'lost')
    assert 'не обновляет dims' in Z.origin('1', 'none', 'lost')
    assert 'по построению' in Z.origin('2', 'none', 'lost')
    assert 'у позиции размеры пустые' in Z.origin('2', 'allnull', 'lost')
    assert 'не обновляет dims' in Z.origin('2', 'dict', 'differs')
    assert Z.origin('2', 'none', 'ok') == '' and Z.origin('2', 'none', 'card_empty') == ''


def test_прогон_по_подставным_строкам_и_сводка():
    rows = Z.audit('queued', [
        row('a', ''),                                         # None, карточка полная → lost
        row('b', '{"w": 100, "d": 50, "h": 80, "dia": null}'),  # ok
        row('c', '{"w": 100, "d": 70, "h": 80}'),             # differs d
        row('d', '', card=('', '', '', '')),                  # карточка пустая
        ['bad'],                                              # битая строка пропускается
    ])
    assert [r['cls'] for r in rows] == ['lost', 'ok', 'differs', 'card_empty']
    s = Z.summary(rows)
    assert s['всего'] == 4 and s['lost_или_differs'] == 2 and s['без_условия_генерации_у_задания'] == 2
    assert s['из_них_карточка_полная'] == 1 and s['по_осям_lost']['d'] == 1 and s['по_осям_differs']['d'] == 1
    t = Z.tsv(rows).splitlines()
    assert len(t) == 5 and all(len(x.split('\t')) == len(t[0].split('\t')) for x in t)


def test_запросы_только_на_чтение():
    assert 'begin read only' in open(Z.__file__, encoding='utf-8').read()
    for sql in (Z.SQL_QUEUED, Z.SQL_READY):
        assert sql.lstrip().lower().startswith('select') and not any(w in sql.lower() for w in ('insert ', 'update ', 'delete ', 'alter ', 'drop '))
