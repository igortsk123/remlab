"""AD2 · смена действующего директора (pereklyuchenie.peredat; 20.12 algor → pakardev: dostavka «сессия не действующая»).
Из shadow — нельзя; чужая «старая» сессия — отказ; передача: drain + handover одной транзакцией, epoch+1, событие pereklyuchenie с основанием;
старая сессия больше не выпускает, новая — выпускает; выпуск в пути — передача ждёт квитанцию, ничего не меняется."""
import json
import os
import sys
from datetime import datetime, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dozapis import dva_sreza  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import dostavka as dv  # noqa: E402
import dozapis as dz  # noqa: E402
import pereklyuchenie as pk  # noqa: E402
import proverka  # noqa: E402
import peresmotr as pr  # noqa: E402
import sqlite_vybor  # noqa: E402
import store as s  # noqa: E402

OKNA = {'algor': [], 'pakardev': []}


def dump(db):
    with s.tx(db, True) as c:
        return sqlite_vybor.dump_sha(c)


def test_peredat_dejstvuyushchego(tmp_path):
    db, b = dva_sreza(tmp_path)
    dz.dozapis(db, b)
    t = tmp_path / 'st.tsv'
    t.write_text('Z1\tready\n', encoding='utf-8')
    pr.primenit(db, t)
    proverka.zavershit_srez(b)
    with pytest.raises(s.Conflict, match='только из active'):
        pk.peredat(db, 'unassigned', 'dir-B', 'TG 1', srez=b)
    pk.aktivirovat(db, 'dir-A', 'TG 7580')
    do = dump(db)
    with pytest.raises(s.Conflict, match='действующая сессия dir-A'):
        pk.peredat(db, 'dir-X', 'dir-B', 'TG 1', srez=b)
    with pytest.raises(s.Conflict, match='основание'):
        pk.peredat(db, 'dir-A', 'dir-B', ' ', srez=b)
    assert dump(db) == do
    tok = pk.peredat(db, 'dir-A', 'dir-B', 'директор pakardev 20.12', srez=b)
    st = pk.sostoyanie(db)
    assert tok[2] == 'dir-B' and (st['mode'], st['epoch'], st['sessiya']) == ('active', 3, 'dir-B')
    with s.tx(db, True) as c:
        ev = json.loads(c.execute("SELECT details FROM history WHERE kind='pereklyuchenie' ORDER BY seq DESC LIMIT 1").fetchone()[0])
        kinds = [k for (k,) in c.execute("SELECT kind FROM history WHERE kind IN ('draining','handover','transfer.basis') ORDER BY seq")]
    assert ev['osnovanie'] == 'директор pakardev 20.12' and ev['prezhnyaya'] == 'dir-A' and kinds == ['draining', 'handover', 'transfer.basis']
    dv.poluchatel('tg-test/1')
    now = datetime(2026, 12, 20, 12, 2, tzinfo=timezone.utc)
    with pytest.raises(s.Conflict, match='не действующая'):
        dv.vydat(db, 'dir-A', now, tmp_path / 'vyp', okna=OKNA)               # старый директор больше не выпускает
    assert dv.vydat(db, 'dir-B', now, tmp_path / 'vyp', okna=OKNA)['vypusk']
    do = dump(db)
    with pytest.raises(s.Conflict, match='в пути'):
        pk.peredat(db, 'dir-B', 'dir-C', 'TG 2', srez=b)                               # выпуск без квитанции — сперва квитанция
    assert dump(db) == do
