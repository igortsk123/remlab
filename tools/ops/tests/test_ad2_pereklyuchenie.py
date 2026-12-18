"""AD2 · переключение и возврат (tools/direktor/ad2/pereklyuchenie.py; MIGRATION «Порядок переключения», «Возврат»).
Сырой импорт — включать нельзя (нет позиции журнала, нет ready); после дозаписи и пересмотра — включение с основанием, epoch+1;
выпуск через dostavka работает у новой сессии; чужая сессия не замораживает; заморозка → draining снимает очередь; возврат → recovery."""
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
import peresmotr as pr  # noqa: E402
import store as s  # noqa: E402


def test_pereklyuchenie_i_vozvrat(tmp_path):
    db, b = dva_sreza(tmp_path)
    bad = pk.proverit(db)
    assert any('позиция' in x for x in bad) and any('ready' in x for x in bad)
    with pytest.raises(s.Conflict, match='запрещено'):
        pk.aktivirovat(db, 'dir-A', 'TG 7580')
    dz.dozapis(db, b)
    t = tmp_path / 'st.tsv'
    t.write_text('Z1\tready\n', encoding='utf-8')
    pr.primenit(db, t)
    assert pk.proverit(db) == []
    tok = pk.aktivirovat(db, 'dir-A', 'TG 7580')
    assert tok[2] == 'dir-A' and pk.sostoyanie(db)['mode'] == 'active'
    dv.poluchatel('tg-test/1')
    r = dv.vydat(db, 'dir-A', datetime(2026, 12, 18, 9, 2, tzinfo=timezone.utc), tmp_path / 'vyp', okna={'algor': [], 'pakardev': []})
    assert r['vypusk']
    with pytest.raises(s.Conflict):
        pk.zamorozit(db, 'dir-OLD')
    pk.zamorozit(db, 'dir-A')
    assert pk.sostoyanie(db)['mode'] == 'draining'
    pk.vozvrat(db)
    st = pk.sostoyanie(db)
    assert st['mode'] == 'recovery' and st['vypuski'] == {'inflight': 1}   # отправленный до заморозки — ждёт сверки по получателю
    with pytest.raises(s.Conflict):
        dv.vydat(db, 'dir-A', datetime(2026, 12, 18, 9, 17, tzinfo=timezone.utc), tmp_path / 'vyp', okna={'algor': [], 'pakardev': []})
