"""AD2 · D: репетиция выпуска на имитаторе (tools/direktor/ad2/d_repeticiya.py, T-20261217-ai-director-2 D).
Подставной срез → теневая база с наблюдениями → копия штатным backup → активна только копия. Все шесть сценариев проходят, теневая
база остаётся shadow без выпусков, повторный запуск в ту же папку отвергается."""
import json
import os
import sys
from datetime import datetime, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_svodka import mir  # noqa: E402  (remlab_tmp.use и путь к ad2 — в test_ad2_import)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import d_repeticiya as rep  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import store as s  # noqa: E402


def test_repeticiya(tmp_path):
    db, dom = mir(tmp_path)
    nab.sobrat(db, datetime(2026, 12, 17, 21, 44, tzinfo=timezone.utc), koren=dom, okna={'algor': [], 'pakardev': ['рабочий p1']})
    z = {r['scenariy']: r for r in rep.repeticiya(db, tmp_path / 'rep')}
    assert z['dva_signala']['cikl_novyj'] == [True, False]
    assert z['shtatno']['plan_ravno'] and z['shtatno']['otpravleno_sha'] == z['shtatno']['plan_sha']
    assert z['plan_chtenie']['dump_ne_izmenen'] and z['plan_chtenie']['predprosmotr_odinakov']
    assert z['poteryan'] == {'scenariy': 'poteryan', 'novyj_vypusk_pri_unknown': None, 'sostoyanie': 'confirmed', 'podtverzhdeno_raz': 1}
    assert z['tishina']['vypusk'] is None
    assert z['smena_roli']['staraya_sessiya_otkaz'] == 'authority rejected' and z['smena_roli']['novaya_vypusk']
    assert z['itog']['operations'] == 0
    with s.tx(db, True) as c:
        assert c.execute('SELECT mode FROM project').fetchone() == ('shadow',)
        assert c.execute('SELECT count(*) FROM reports').fetchone() == (0,)
    assert len((tmp_path / 'rep' / 'zhurnal-imitatora.jsonl').read_text(encoding='utf-8').splitlines()) == len(z)
    json.loads((tmp_path / 'rep' / 'zhurnal-imitatora.jsonl').read_text(encoding='utf-8').splitlines()[0])
    with pytest.raises(s.Conflict, match='уже использована'):
        rep.repeticiya(db, tmp_path / 'rep')


def test_kopiya_pod_zapisyu(tmp_path):
    """Обход пишет в базу, пока снимается копия: копия целая и счёт сходится (20.12 17:53 — ложный отказ «счёт строк копии»)."""
    import threading
    db, _ = mir(tmp_path)
    stop, zapisej = threading.Event(), []

    def obhod():
        while not stop.is_set():
            with s.tx(db) as c:
                s.audit(c, 'ad2.proba', f'n{len(zapisej)}')
            zapisej.append(1)
    p = threading.Thread(target=obhod)
    p.start()
    try:
        for i in range(25):
            rep.bekap(db, tmp_path / f'kopiya-{i}.sqlite')
    finally:
        stop.set()
        p.join()
    assert len(zapisej) > 25
