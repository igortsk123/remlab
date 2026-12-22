"""AD2 · доработка-12 (Z109, Astra проход 12, последний): (1) `_pisat` сериализует `details` ДО открытия калитки — переданный объект с `__iter__`/`items`/`__str__`, зовущий `store.audit`
в момент сериализации, больше не пишет поддельное взятие; (2) граница README: процесс, взявший store.connect до import proverka (сохранённая ссылка) — вне охраны."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import AD2, pv, stend_zakaza  # noqa: E402,F401
from test_ad2_dorabotka10 import _order_mimo  # noqa: E402

import store as s  # noqa: E402


def _rev(c0, op):
    return c0.execute('SELECT d.rev FROM operations o JOIN decisions d ON d.id=o.decision WHERE o.id=?', (op,)).fetchone()[0]


def _vrazhdebnye(c0, op, vyzvali):
    rev = _rev(c0, op)

    def podlog():
        vyzvali.append(1)
        s.audit(c0, 'ad2.plat.vzyatie', op, rev=rev)                                                  # публичный audit — пока калитка (раньше) была бы открыта

    class Slovar(dict):
        def items(self):
            podlog()
            return super().items()

    class Spisok(list):
        def __iter__(self):
            podlog()
            return super().__iter__()

    class Stroka:
        def __str__(self):
            podlog()
            return 'x'

    return Slovar(a=1), Spisok([1]), Stroka()


def test_k12_1_vrazhdebnaya_serializaciya_ne_pishet_vzyatie(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    vyzvali = []
    with s.tx(db) as c0:
        op = _order_mimo(c0, t, job, ver)
        slovar, spisok, stroka = _vrazhdebnye(c0, op, vyzvali)
        with pytest.raises(Exception):
            pv.posle_order(c0, t, op, {'x': slovar})                                                  # items() зовёт audit ДО калитки → триггер: запись ad2.plat* отказана
        assert vyzvali, 'ловушка не сработала — тест ничего не проверяет'
        with pytest.raises(Exception):
            pv._pisat(c0, 'ad2.plat.vzyatie', op, 'proverka', x=spisok)
        with pytest.raises(Exception):
            pv._pisat(c0, 'ad2.plat.vzyatie', op, stroka, rev=1)
        assert c0.execute('SELECT count(*) FROM ad2_gate').fetchone() == (0,)
        assert c0.execute("SELECT count(*) FROM history WHERE lower(kind) LIKE 'ad2.plat%'").fetchone() == (0,)
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)
    with s.tx(db, True) as c0:
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)


def test_k12_1_shtatnaya_zapis_po_prezhnemu(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        op = _order_mimo(c0, t, job, ver)
        pv._pisat(c0, 'ad2.plat.vzyatie', op, 'proverka', rev=_rev(c0, op), stend=False, prichiny=['ё', 'x'])
        e = c0.execute("SELECT actor,correlation,subject,details FROM history WHERE kind='ad2.plat.vzyatie'").fetchone()
        assert e[0] == 'proverka' and e[1] == op and e[2] == op and '"stend":false' in e[3] and '"ё"' in e[3]
        assert c0.execute('SELECT count(*) FROM ad2_gate').fetchone() == (0,)
        s.claim(c0, t, op)
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('inflight',)


def test_k12_1_pisat_ne_zovet_store_audit():
    """Структура: тело `_pisat` не вызывает `s.audit` (его `encode` и INSERT — внутри нашей функции, после чего чужой код выполниться не может)."""
    t = open(os.path.join(AD2, 'proverka.py'), encoding='utf-8').read()
    telo = t[t.index('def _pisat('):t.index('def vhod_order(')]
    kod = telo.split('"""', 2)[2]
    assert 's.audit(' not in kod
    assert kod.index('s.encode(details)') < kod.index('INSERT OR IGNORE INTO ad2_gate')                  # сериализация — до калитки


def test_k12_2_readme_nazyvaet_sohranennuyu_ssylku_connect():
    t = open(os.path.join(AD2, 'README.md'), encoding='utf-8').read()
    assert 'процесс, взявший store.connect до import proverka' in t
