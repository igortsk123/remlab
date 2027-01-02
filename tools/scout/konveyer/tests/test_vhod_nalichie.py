"""Z4587 (доделка Z4569, ❓50): сборка пачки кладёт наличие `products.in_stock` в `dop['nalichie'][номер] = {v_nalichii, na_datu}` — запись, которую читает шаг `put`.
Без базы и сети: базу подменяет функция `db` (как у `dopisat_istochnik`); читаем только select.
    python3 tools/scout/konveyer/tests/test_vhod_nalichie.py          (или pytest)"""
import json
import os
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_vhod_nalichie')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_put as S  # noqa: E402
from tools.scout.konveyer import vhod_mcp as VM  # noqa: E402

DEN = '2027-01-02'
ZAPROSY = []


def baza(rows):
    """Подставная база: запоминает SQL, отдаёт строки [номер, 't'/'f'] (psql так и отвечает)."""
    def db(sql):
        ZAPROSY.append(sql)
        return [list(r) for r in rows]
    return db


def test_v_nalichii_net_i_net_zapisi():
    dop = {}
    n = VM.dopisat_nalichie(dop, ['112923:1', '112923:2', '112923:3'], db=baza([['112923:1', 't'], ['112923:2', 'f']]), segodnya=DEN)
    assert n == 2
    assert dop['nalichie'] == {'112923:1': {'v_nalichii': True, 'na_datu': DEN}, '112923:2': {'v_nalichii': False, 'na_datu': DEN}}
    assert '112923:3' not in dop['nalichie'], 'нет строки товара в базе — записи нет (put: «нет данных», не отказ)'


def test_in_stock_pusto_ili_chuzhoe_znachenie_zapisi_net():
    dop = {}
    assert VM.dopisat_nalichie(dop, ['112923:1', '112923:2'], db=baza([['112923:1', ''], ['112923:2', 'maybe']]), segodnya=DEN) == 0
    assert dop['nalichie'] == {}


def test_vpisannoe_ruchkoj_ne_zatiraem():
    ruchnaya = {'v_nalichii': False, 'na_datu': '2027-01-01'}
    dop = {'nalichie': {'112923:1': ruchnaya}}
    assert VM.dopisat_nalichie(dop, ['112923:1', '112923:2'], db=baza([['112923:1', 't'], ['112923:2', 't']]), segodnya=DEN) == 1
    assert dop['nalichie']['112923:1'] is ruchnaya and dop['nalichie']['112923:2']['v_nalichii'] is True


def test_data_po_umolchaniyu_den_zaprosa():
    import datetime
    dop = {}
    VM.dopisat_nalichie(dop, ['112923:1'], db=baza([['112923:1', 't']]))
    assert dop['nalichie']['112923:1']['na_datu'] == datetime.date.today().isoformat()


def test_zapros_tolko_select_po_spisku_i_chuzhie_nomera_ne_idut():
    ZAPROSY.clear()
    VM.dopisat_nalichie({}, ['112923:1', "1'; drop table products;--", 'abc', '99272:7'], db=baza([]), segodnya=DEN)
    assert len(ZAPROSY) == 1, 'один запрос на всю пачку'
    sql = ZAPROSY[0].lower()
    assert sql.lstrip().startswith('select') and 'in_stock' in sql and 'products' in sql
    assert "'112923:1'" in ZAPROSY[0] and "'99272:7'" in ZAPROSY[0] and 'drop' not in sql and 'abc' not in sql
    assert not any(x in sql for x in ('insert ', 'update ', 'delete ', 'alter '))


def test_pustoj_spisok_bazu_ne_zovet():
    assert VM.dopisat_nalichie({}, [], db=lambda s: pytest.fail('списка нет — базу не читаем'), segodnya=DEN) == 0
    assert VM.dopisat_nalichie({}, ['не-номер'], db=lambda s: pytest.fail('номеров нет — базу не читаем'), segodnya=DEN) == 0


def test_sboj_bazy_padaet_a_ne_teryaet_molcha():
    def plohaya(sql):
        raise RuntimeError('база не ответила')
    with pytest.raises(RuntimeError):
        VM.dopisat_nalichie({}, ['112923:1'], db=plohaya, segodnya=DEN)


def test_main_kladyot_nalichie_v_dop_pachki(monkeypatch):
    """Сквозь `main` входа: dop.json пачки получает `nalichie` ДО сборки; остальное (razmery и т. д.) не тронуто."""
    import dimless
    monkeypatch.setattr(dimless, 'db', baza([['112923:1', 't'], ['112923:2', 'f']]))
    papka = tempfile.mkdtemp(prefix='nal-main-')
    p = lambda imya: os.path.join(papka, imya)  # noqa: E731
    open(p('spisok.txt'), 'w').write('112923:1\n112923:2\n112923:3\n')
    json.dump({'razmery_vtoraya': {}, 'vyrezki': papka, 'razmery': {'112923:1': {'sh': 1}}}, open(p('dop.json'), 'w'))
    json.dump({}, open(p('mcp.json'), 'w'))
    uvideno = {}

    def sobrat(nomera, dop, *a, **kw):
        uvideno['dop'] = json.loads(json.dumps(dop))
        return {'ostalis': [], 'otsev': {}, 'dop': dop, 'itog': {'pometki': {}}}
    monkeypatch.setattr(VM, 'sobrat', sobrat)
    import datetime
    den = datetime.date.today().isoformat()
    assert VM.main(['--spisok', p('spisok.txt'), '--dop', p('dop.json'), '--mcp-razmery', p('mcp.json'), '--foto75', papka, '--papka-vhoda', p('vhod'), '--bez-stranic']) == 0
    assert uvideno['dop']['nalichie'] == {'112923:1': {'v_nalichii': True, 'na_datu': den}, '112923:2': {'v_nalichii': False, 'na_datu': den}}
    assert uvideno['dop']['razmery'] == {'112923:1': {'sh': 1}}
    itog = json.load(open(p('vhod/dop.json')))
    assert itog['nalichie']['112923:2']['v_nalichii'] is False, 'запись доходит до dop.json, который берёт конвейер'


def test_zapis_dohodit_do_put_nalichie_kak_zhdyot_z4569(tmp_path):
    """Формат записи — тот, что читает put: при включённом рубильнике «нет в наличии» свежего дня даёт ne_provereno, «в наличии» и «нет записи» — как было (рубильник в репо выкл)."""
    assert S.nalichie_pravila()['on'] is False, 'рубильник в репо по умолчанию выкл'
    pr = tmp_path / 'on.json'
    pr.write_text(json.dumps({'on': True, 'srok_dnej': 3}))
    dop = {'segodnya': DEN, 'nalichie_pravila': str(pr)}
    VM.dopisat_nalichie(dop, ['112923:1', '112923:2', '112923:3'], db=baza([['112923:1', 't'], ['112923:2', 'f']]), segodnya=DEN)
    pr_on = S.nalichie_pravila(str(pr))
    assert S.nalichie_zapis(dop, '112923:2', pr_on) == (False, True, DEN)
    assert S.nalichie_zapis(dop, '112923:1', pr_on) == (True, True, DEN)
    assert S.nalichie_zapis(dop, '112923:3', pr_on) == (None, False, None), 'нет записи — не отказ'
    kt = K.Kontekst(papka_progona=str(tmp_path / 'run'), versiya_koda='t', dop={**dop, 'vyrezki': str(tmp_path), 'roli': {'112923:2': 'диван'}}, potolok=0.0)
    r = S.run(K.Tovar('112923:2', K.papka_tovara(kt.papka_progona, '112923:2')), kt)
    assert r.status == 'ne_provereno' and 'нет в наличии' in r.prichina and r.chisla == {'v_nalichii': 0}, r


if __name__ == '__main__':
    sys.exit(pytest.main([os.path.abspath(__file__), '-q', '-p', 'no:cacheprovider']))
