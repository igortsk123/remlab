"""AD2 · дозапись среза по смещению (tools/direktor/ad2/dozapis.py, T-20261217-ai-director-2 §2 п. 4; MIGRATION п. 4).
Первичный импорт подставного среза → второй срез: дописанный журнал (новое сообщение, повтор старого номера, недописанная строка),
реестр с новой задачей, изменённым %, пропавшей задачей → сверка без потерь; тот же срез — already_imported; переписанный журнал —
отказ без записи; сводка из базы берёт последнюю версию реестра."""
import json
import os
import shutil
import sys
from datetime import datetime, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import REESTR, ZHURNAL, srez  # noqa: E402  (remlab_tmp.use и путь к ad2 — там)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import dozapis as dz  # noqa: E402
import sqlite_vybor  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

MSG = {'t': 'msg', 'bot': 'tg-remlab', 'ts': '2026-12-17T22:00:00Z', 'chat': '1', 'user': 'u', 'tip': 'text', 'nachalo': 'x'}


def dva_sreza(tmp_path):
    a = srez(tmp_path / 'a')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, a)
    b = tmp_path / 'b'
    shutil.copytree(a, b)
    with open(b / 'journal.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(MSG, id=7100)) + '\n')
        f.write(json.dumps(dict(MSG, id=6256, tip=ZHURNAL[0]['tip'], nachalo=ZHURNAL[0]['nachalo'])) + '\n')   # повтор уже принятого
        f.write('{"t": "msg", "bot": "tg-remlab", "id": 72')            # недописанная строка — в следующий раз
    (b / 'zadachi.tsv').write_text(REESTR.replace('\t5\tр6', '\t15\tр6').replace(
        'Z4\tПотом\tдиапазон без журнала\t0\tочередь\t100\t-\n', 'Z5\tПотом\tновая\t0\tp2\t7100\t-\n'), encoding='utf-8')
    return db, b


def test_dozapis_bez_poter(tmp_path):
    db, b = dva_sreza(tmp_path)
    st, res = dz.dozapis(db, b)
    assert res == 'imported' and st['events_msg'] == 2 and st['msg_povtor'] == 1
    assert st['zadach_novyh'] == 1 and st['pct_izmenen'] == 1 and st['ischezli'] == 1
    assert dz.proverit(db, b) == []                                   # недописанная строка не считается ни там, ни там
    assert dz.dozapis(db, b)[1] == 'already_imported'
    with s.tx(db, True) as c:
        t = sv.sobrat(c, datetime(2026, 12, 17, 22, 0, tzinfo=timezone.utc), md=False)
        assert c.execute("SELECT count(*) FROM inbox").fetchone() == (4,)
    assert any(x.startswith('⏳ 1. покрасить сотню — 15 %') for x in t) and any('5. новая — 0 %' in x for x in t)
    assert not any('диапазон без журнала' in x for x in t)


def test_nedopisannaya_stroka_v_sleduyushchij_raz(tmp_path):
    db, b = dva_sreza(tmp_path)
    dz.dozapis(db, b)
    c2 = tmp_path / 'c'
    shutil.copytree(b, c2)
    with open(c2 / 'journal.jsonl', 'a', encoding='utf-8') as f:
        f.write('00, "ts": "2026-12-17T22:05:00Z", "chat": "1", "user": "u", "tip": "text", "nachalo": "y"}\n')
    st, _ = dz.dozapis(db, c2)
    assert st['events_msg'] == 1 and dz.proverit(db, c2) == []


def test_perepisannyj_zhurnal_otkaz(tmp_path):
    db, b = dva_sreza(tmp_path)
    zh = (b / 'journal.jsonl').read_text(encoding='utf-8')
    (b / 'journal.jsonl').write_text(zh.replace('"nachalo": "a"', '"nachalo": "A"', 1), encoding='utf-8')
    with s.tx(db, True) as c:
        do = sqlite_vybor.dump_sha(c)
    with pytest.raises(s.Conflict, match='переписан'):
        dz.dozapis(db, b)
    with s.tx(db, True) as c:
        assert sqlite_vybor.dump_sha(c) == do


def test_napom_bez_id(tmp_path):
    """18.12 14:08 обход упал: в журнале t=napom (поле ids, без id). Строка — в legacy, событие пропущено со счётом; импорт тоже не падает."""
    db, b = dva_sreza(tmp_path)
    with open(b / "journal.jsonl", "a", encoding="utf-8") as f:
        f.write('00, "ts": "2026-12-17T22:05:00Z", "chat": "1", "user": "u", "tip": "text", "nachalo": "y"}\n')   # дописать недописанную
        f.write(json.dumps({"t": "napom", "bot": "tg-remlab", "chat": "1", "ts": "2026-12-18T14:06:00Z", "ids": [7100, 7200]}) + "\n")
    st, res = dz.dozapis(db, b)
    assert res == "imported" and st["propushcheno_napom"] == 1 and st["events_napom"] == 1
    assert dz.proverit(db, b) == []
    with s.tx(db, True) as c:
        assert c.execute("SELECT count(*) FROM legacy WHERE source=\"D05\" AND raw LIKE \"%napom%\"").fetchone() == (1,)
    c2 = srez(tmp_path / 'c')                                                   # отдельный срез без повтора 6256 (импорт комплекта на повторе стоп)
    with open(c2 / 'journal.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps({"t": "napom", "bot": "tg-remlab", "chat": "1", "ts": "2026-12-18T14:06:00Z", "ids": [6257]}) + "\n")
    st2, res2 = imp.import_folder(tmp_path / "svezhaya.sqlite", c2)
    assert res2 == "imported" and st2["events"]["napom"] == 1
