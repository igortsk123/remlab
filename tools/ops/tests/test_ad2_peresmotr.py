"""AD2 · пересмотр legacy-задач (tools/direktor/ad2/peresmotr.py, §2 п. 2). Правила предложения (100 % → legacy, «очередь» → inbox,
пауза → inbox, «снята» в начале → cancelled, «потолок снят» — не снятая), применение утверждённой таблицы переходами комплекта:
плохая строка — отказ всего, повтор — без изменений."""
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (remlab_tmp.use и путь к ad2 — там)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import import_tekushchee as imp  # noqa: E402
import peresmotr as pr  # noqa: E402
import store as s  # noqa: E402

REESTR = ('Z1\tНочь\tготовая\t100\tв main\t1\t-\n'
          'Z2\tНочь\tв очереди\t0\tочередь\t2\t-\n'
          'Z3\tНочь\tпауза\t0\tпауза — владелец думает (TG 7181)\t3\t-\n'
          'Z4\tНочь\tснятая\t10\tснята владельцем (TG 7000)\t4\t-\n'
          'Z5\tНочь\tждёт выкладки\t95\tв main; потолок снят (TG 6986)\t5\t-\n')


def baza(tmp_path):
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'zadachi.tsv').write_text(REESTR, encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    return db


def test_predlozhenie(tmp_path):
    with s.tx(baza(tmp_path), True) as c:
        st = {r['z']: r['status'] for r in pr.predlozhit(c)}
    assert st == {'Z1': 'legacy', 'Z2': 'inbox', 'Z3': 'inbox', 'Z4': 'cancelled', 'Z5': 'ready'}


def test_primenit(tmp_path):
    db = baza(tmp_path)
    t = tmp_path / 't.tsv'
    t.write_text('# утверждено\nZ1\tlegacy\nZ2\tinbox\nZ4\tcancelled\nZ5\tready\n', encoding='utf-8')
    assert pr.primenit(db, t) == {'Z1': 'legacy', 'Z2': 'inbox', 'Z4': 'cancelled', 'Z5': 'ready'}
    assert pr.primenit(db, t) == {'Z1': 'legacy', 'Z2': 'inbox', 'Z4': 'cancelled', 'Z5': 'ready'}   # повтор — без изменений
    with s.tx(db, True) as c:
        assert c.execute("SELECT state FROM tasks WHERE id='Z3'").fetchone() == ('legacy',)


def test_otkaz_vsego(tmp_path):
    db = baza(tmp_path)
    t = tmp_path / 't.tsv'
    t.write_text('Z2\tinbox\nZ99\tready\n', encoding='utf-8')
    with pytest.raises(s.Conflict, match='Z99'):
        pr.primenit(db, t)
    with s.tx(db, True) as c:
        assert c.execute("SELECT state FROM tasks WHERE id='Z2'").fetchone() == ('legacy',)   # ничего не записано
    t.write_text('Z2\taccepted\n', encoding='utf-8')
    with pytest.raises(s.Conflict):
        pr.primenit(db, t)
