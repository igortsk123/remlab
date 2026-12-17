"""AD2 · F: исполнение и расходы (tools/direktor/ad2/f_ispolnenie.py, T-20261217-ai-director-2 F; kit/stage11 resources.py).
Подставной срез: назначения по «кто» против окон; держатель Salad без задачи — do-not-touch; репетиция на копии — нет двойной выдачи,
чужой остановки и обхода бюджета, счёт только по квитанции, один редактор файла, старая сессия не выдаёт; теневая база не тронута."""
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_svodka import mir  # noqa: E402  (remlab_tmp.use и путь к ad2 — в test_ad2_import)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import f_ispolnenie as f  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import store as s  # noqa: E402

NOW = datetime(2026, 12, 17, 21, 44, tzinfo=timezone.utc)


def test_naznacheniya_i_resursy(tmp_path):
    db, dom = mir(tmp_path)
    nab.sobrat(db, NOW, koren=dom, okna={'algor': [], 'pakardev': ['рабочий p3']})
    der = tmp_path / 'holders'
    der.mkdir()
    (der / 'g1.json').write_text(json.dumps({'group': 'g1', 'host': 'drugaya', 'pid': 1, 'task': 'чужое', 'heartbeat_at': 0}), encoding='utf-8')
    (der / 'g2.json').write_text(json.dumps({'group': 'g2', 'host': 'x', 'pid': 1, 'task': 'T-20261216-k5-100 к5', 'heartbeat_at': 0}),
                                 encoding='utf-8')
    with s.tx(db, True) as c:
        n = f.naznacheniya(c)
        rs = {x['gruppa']: x for x in f.resursy(c, str(der))}
    assert n['okno_bez_zadachi'] == ['p3'] and n['bez_ispolnitelya'] == ['Z4']
    assert n['zadacha_bez_okna'] == {'p6': ['Z1']}              # «р6» (кириллица) у Z1, окна p6 нет
    assert rs['g1']['reshenie'] == 'do-not-touch' and rs['g1']['zhiv'] is None
    assert rs['g2']['zadacha'] == 'Z1' and rs['g2']['reshenie'] == 'reconcile'   # наш, но состояние у провайдера неизвестно


def test_repeticiya(tmp_path):
    db, dom = mir(tmp_path)
    nab.sobrat(db, NOW, koren=dom, okna={'algor': [], 'pakardev': []})
    it = f.repeticiya(db, tmp_path / 'rep')
    assert it['vtoroj_redaktor'].startswith('отказ') and it['povtor_zakaza'] == 'та же операция'
    assert it['tot_zhe_tovar_drugoe_razreshenie'] == 'отказ: already allocated' and it['byudzhet'] == 'отказ: budget'
    assert it['schet_bez_kvitancii'] == 'отказ: unmatched billing' and it['schet'] == {'oplacheno': 250000, 'derzhim': 0, 'neizvestno': 0}
    assert it['chuzhoj_resurs'] == 'do-not-touch' and it['staraya_sessiya'] == 'отказ: authority rejected'
    with s.tx(db, True) as c:
        assert c.execute('SELECT mode FROM project').fetchone() == ('shadow',)
        assert c.execute('SELECT count(*) FROM operations').fetchone() == (0,)
