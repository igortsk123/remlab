"""Z190: дефицит «город × стиль × тип» — известные числа на маленьком наборе, порядок очереди по дефициту, выключатель ВЫКЛ, только чтение."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

import deficit_style as D  # noqa: E402

# (магазин, статус обогащения, стиль, роль, доступно, с моделью, отклонена, устарела, карантин, не подтверждено, модель без товара)
ROWS = [
    ['divan.ru', 'current', 'современный', 'диван', '10', '7', '1', '0', '0', '2', '1'],
    ['tvoydom.ru', 'current', 'современный', 'диван', '5', '1', '0', '1', '0', '0', '0'],
    ['divan.ru', 'current', 'современный', 'люстра', '20', '2', '0', '0', '0', '0', '0'],
    ['divan.ru', 'current', 'лофт', 'стул', '4', '4', '0', '0', '0', '0', '0'],
    ['hoff.ru', 'current', 'современный', 'диван', '0', '0', '0', '0', '0', '30', '0'],
    ['divan.ru', 'pending', '', 'диван', '8', '5', '0', '0', '0', '0', '0'],
]
REG = {'hoff.ru': 'москва'}


def _agr():
    return D.agregirovat(ROWS, REG)


def _find(agr, g, s, t):
    return next(d for d in agr if (d['gorod'], d['stil'], d['tip']) == (g, s, t))


def test_tri_chisla_izvestnye():
    agr = _agr()
    d = _find(agr, D.GOROD_NEIZV, 'современный', 'диван')        # divan.ru + tvoydom.ru: города нет → «неизвестен», строки сложились
    assert (d['dostupno'], d['s_modelyu'], d['nedostaet']) == (15, 8, 7)
    assert (d['bez_modeli'], d['otklonena'], d['ustarela'], d['karantin']) == (5, 1, 1, 0)
    assert d['dostupno'] == d['s_modelyu'] + d['nedostaet']
    assert d['ne_podtverzhdeno'] == 2 and d['model_bez_tovara'] == 1
    lu = _find(agr, D.GOROD_NEIZV, 'современный', 'люстра')
    assert (lu['dostupno'], lu['s_modelyu'], lu['nedostaet']) == (20, 2, 18)


def test_gorod_neizvesten_otdelno_ne_vezde():
    agr = _agr()
    assert D.gorod_tovara('divan.ru', REG) == D.GOROD_NEIZV
    assert D.gorod_tovara('hoff.ru', REG) == 'москва'
    assert D.gorod_tovara('divan.ru', REG, gorod_karty='казань') == 'казань'      # город карточки (Z189) главнее магазина
    m = _find(agr := _agr(), 'москва', 'современный', 'диван')
    assert (m['dostupno'], m['nedostaet'], m['ne_podtverzhdeno']) == (0, 0, 30)    # неподтверждённое наличие в «доступно» не входит
    # город неизвестен и москва — РАЗНЫЕ строки: дивану Москвы не засчитывается наличие других магазинов
    assert {d['gorod'] for d in agr} == {D.GOROD_NEIZV, 'москва'}


def test_bez_stilya_otdelnoj_strokoj():
    agr = _agr()
    b = _find(agr, D.GOROD_NEIZV, D.BEZ_STILYA, 'диван')
    assert (b['dostupno'], b['s_modelyu'], b['nedostaet']) == (8, 5, 3)
    assert not D.izmerimo(b)
    assert (D.GOROD_NEIZV, D.BEZ_STILYA, 'диван') not in D.tablica_defitsita(agr)  # в измеримый дефицит «без стиля» не входит
    assert 'Без стиля' in D.tekst_otcheta(agr, {})


def test_poryadok_bolshij_deficit_pervym_gotovoe_ne_trogaem():
    deficit = D.tablica_defitsita(_agr())
    k_dv = (D.GOROD_NEIZV, 'современный', 'диван')       # недостаёт 7
    k_lu = (D.GOROD_NEIZV, 'современный', 'люстра')      # недостаёт 18
    k_st = (D.GOROD_NEIZV, 'лофт', 'стул')               # недостаёт 0 — дефицита нет
    tovary = [('a-диван', k_dv), ('b-стул', k_st), ('c-люстра', k_lu), ('d-диван', k_dv), ('e-стул', k_st), ('f-нет-ключа', ('x', 'y', 'z'))]
    assert D.poryadok(tovary, deficit) == ['c-люстра', 'a-диван', 'd-диван', 'b-стул', 'e-стул', 'f-нет-ключа']
    # устойчивость: при равном дефиците порядок прежний (очередь не перемешивается), набор товаров тот же — ничего не потеряно и не добавлено
    assert sorted(D.poryadok(tovary, deficit)) == sorted(s for s, _ in tovary)
    assert D.poryadok(tovary, {}) == [s for s, _ in tovary]


def test_planirovshchik_podklyuchen_tolko_v_hvost_za_vyklyuchatelem():
    src = open(os.path.join(os.path.dirname(D.__file__), 'mesh_scheduler.py'), encoding='utf-8').read()
    assert 'deficit_style' in src and 'uporyadochit_hvost' in src
    assert src.count('uporyadochit_hvost') == 1                                 # одна точка: ярус 4 «хвост»


def test_vyklyuchatel_po_umolchaniyu_vykl(tmp_path):
    assert D.vklyucheno() is False                         # настоящий rules/deficit-style.json
    assert D.vklyucheno(str(tmp_path / 'net.json')) is False
    p = tmp_path / 'r.json'
    p.write_text(json.dumps({'vklyucheno': True}), encoding='utf-8')
    assert D.vklyucheno(str(p)) is True


def test_hvost_vykl_nichego_ne_menyaet(tmp_path, monkeypatch):
    items = [('900001:a', 'диван'), ('900001:b', 'люстра')]
    monkeypatch.setattr(D, 'svodka_iz_bazy', lambda: (_ for _ in ()).throw(AssertionError('при ВЫКЛ базу не читаем')))
    assert D.uporyadochit_hvost(items) == items                                 # настоящий файл: vklyucheno=false
    p = tmp_path / 'r.json'
    p.write_text(json.dumps({'vklyucheno': False}), encoding='utf-8')
    assert D.uporyadochit_hvost(items, str(p)) == items


def test_hvost_vkl_dvigaet_po_deficitu_i_ne_padaet(tmp_path, monkeypatch):
    p = tmp_path / 'r.json'
    p.write_text(json.dumps({'vklyucheno': True}), encoding='utf-8')
    items = [('1:dv', 'диван'), ('1:st', 'стул'), ('1:lu', 'люстра')]
    monkeypatch.setattr(D, 'svodka_iz_bazy', lambda: (ROWS, []))
    monkeypatch.setattr(D, 'regiony_magazinov', lambda path=None: REG)
    k = {'1:dv': (D.GOROD_NEIZV, 'современный', 'диван'), '1:st': (D.GOROD_NEIZV, 'лофт', 'стул'), '1:lu': (D.GOROD_NEIZV, 'современный', 'люстра')}
    monkeypatch.setattr(D, 'klyuchi_tovarov', lambda skus, regiony=None: k)
    assert D.uporyadochit_hvost(items, str(p)) == [('1:lu', 'люстра'), ('1:dv', 'диван'), ('1:st', 'стул')]   # 18 > 7 > 0
    monkeypatch.setattr(D, 'svodka_iz_bazy', lambda: (_ for _ in ()).throw(RuntimeError('psql: нет базы')))
    assert D.uporyadochit_hvost(items, str(p)) == items                           # сбой базы → очередь прежняя, не падение


def test_tolko_chtenie_i_bez_platnogo():
    assert 'default_transaction_read_only=on' in ' '.join(D.PSQL)
    sql = (D.SQL_SVODKA + D.SQL_UCHET).lower()
    for slovo in ('insert ', 'update ', 'delete ', 'drop ', 'alter ', 'truncate ', 'create '):
        assert slovo not in sql
    src = open(D.__file__, encoding='utf-8').read()
    for sled in ('import urllib', 'import requests', 'import openai', 'http.client', 'import socket'):
        assert sled not in src                                  # сети нет вообще: только docker exec psql в локальную дев-базу


def test_regiony_iz_feed_sources():
    assert D.regiony_magazinov().get('hoff.ru') == 'москва'


def test_otchet_tri_chisla_i_uchet():
    u = D.uchet_slovar(['10', '6', '2', '2', '5', '3', '1', '8', '6', '2', '1'])
    t = D.tekst_otcheta(_agr(), u)
    assert 'доступно **47** · с моделью **19** · недостаёт **28**' in t
    assert 'без стиля' in t and 'готовых (принятых) моделей всего' in t
    assert D.tsv(_agr()).splitlines()[0].startswith('gorod\tstil\ttip\tdostupno\ts_modelyu\tnedostaet')


if __name__ == '__main__':
    import pytest
    sys.exit(pytest.main([__file__, '-q', '-p', 'no:cacheprovider']))
