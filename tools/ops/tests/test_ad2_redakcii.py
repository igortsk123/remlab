"""AD2 · сообщение = бот + чат + номер + редакция (dozapis, razbor; аудит 16 п. 2).
Повтор того же содержания — не событие; другое содержание под тем же номером — редакция 2, прежнее решение цело, слово снова открыто;
закрытие до правки правку не закрывает, после — закрывает. Вложение — к последней редакции; номер в двух чатах — не угадывается.
Под двумя именами один журнал (20.12 11:07) — отказ без записи. Старые строки журналов не создают операций, назначений и решений."""
import json
import os
import shutil
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dva_zhurnala import MSG, PAK, ZAK, baza, dump, pisat, routing  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import dozapis as dz  # noqa: E402
import razbor as rz  # noqa: E402
import store as s  # noqa: E402

REPLY = dict(ZAK, adres='разобрано ответ (7101)')


def sled(tmp_path, ot, imya):
    d = tmp_path / imya
    shutil.copytree(ot, d)
    return d


def otkryt(c, mid, bot='tg-remlab'):
    return any(b == bot and m == mid for _, b, m, _ in rz.nerazobrano(c))


def test_pravka_soobshcheniya_novaya_redakciya(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal.jsonl', dict(MSG, id=7100, nachalo='сделай так'), dict(REPLY, id=7100))
    dz.dozapis(db, b)
    with s.tx(db, True) as c:
        assert not otkryt(c, 7100)
    d = sled(tmp_path, b, 'd')
    pisat(d / 'journal.jsonl', dict(MSG, id=7100, nachalo='сделай так', ts='2026-12-20T11:30:00Z'))        # то же ещё раз
    st, _ = dz.dozapis(db, d)
    assert st['msg_povtor'] == 1 and 'msg_redakciya' not in st
    e = sled(tmp_path, d, 'e')
    pisat(e / 'journal.jsonl', dict(MSG, id=7100, nachalo='нет, сделай иначе'), {'t': 'tekst', 'bot': 'tg-remlab', 'id': 7100,
                                                                                'ts': '2026-12-20T11:40:00Z', 'nachalo': 'расшифровка'})
    st, _ = dz.dozapis(db, e)
    assert st['msg_redakciya'] == 1 and dz.proverit(db, e) == []
    with s.tx(db, True) as c:
        red = c.execute("SELECT rev,id FROM inbox WHERE mid='7100' AND bot='tg-remlab' ORDER BY rev").fetchall()
        assert [r for r, _ in red] == [1, 2] and otkryt(c, 7100)                                            # правка открыла слово заново
        assert c.execute('SELECT disposition FROM routing WHERE msg=?', (red[0][1],)).fetchall() == [('reply',)]  # прежнее решение цело
        assert c.execute('SELECT count(*) FROM attachments WHERE msg=?', (red[1][1],)).fetchone() == (1,)    # вложение — к правке
        assert [z for _, b_, m, z in rz.nerazobrano(c) if (b_, m) == ('tg-remlab', 7100)] == [False]         # закрытие было до правки
    f = sled(tmp_path, e, 'f')
    pisat(f / 'journal.jsonl', dict(REPLY, id=7100, adres='разобрано новый ответ (7102)'))
    dz.dozapis(db, f)
    with s.tx(db, True) as c:
        assert not otkryt(c, 7100) and routing(c, 'tg-remlab', 7100) == [('reply', None)] * 2


def test_odin_nomer_v_dvuh_chatah(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal.jsonl', dict(MSG, id=7100, chat='1'), dict(MSG, id=7100, chat='2'),
          {'t': 'tekst', 'bot': 'tg-remlab', 'id': 7100, 'ts': '2026-12-20T11:01:00Z', 'nachalo': 'чей?'}, dict(REPLY, id=7100),
          {'t': 'tekst', 'bot': 'tg-remlab', 'chat': '2', 'id': 7100, 'ts': '2026-12-20T11:02:00Z', 'nachalo': 'чат назван'})
    st, _ = dz.dozapis(db, b)
    assert st['events_msg'] == 2 and st['tekst_neodnoznachno'] == 1 and st['routing_neodnoznachno'] == 1
    assert dz.proverit(db, b) == []
    with s.tx(db, True) as c:
        assert c.execute("""SELECT i.chat FROM attachments a JOIN inbox i ON i.id=a.msg WHERE i.mid='7100'""").fetchall() == [('2',)]
        assert routing(c, 'tg-remlab', 7100) == []                                                           # закрытие не угадано


def test_pod_dvumya_imenami_odin_zhurnal(tmp_path):
    db, b = baza(tmp_path)
    shutil.copyfile(b / 'journal.jsonl', b / 'journal-pakardev.jsonl')
    do = dump(db)
    with pytest.raises(s.Conflict, match='один и тот же журнал'):
        dz.dozapis(db, b)
    assert dump(db) == do


def test_istoriya_ne_sozdayot_poruchenij_i_razbivka_clarify(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal-pakardev.jsonl', *[dict(MSG, id=i) for i in (101, 102, 103)], dict(ZAK, id=101, adres='план zadachi.tsv'),
          dict(ZAK, id=102, adres='план · Z999'), dict(ZAK, id=103, adres='разобрано'))
    dz.dozapis(db, b)
    do = dump(db)
    assert dz.dozapis(db, b)[1] == 'already_imported' and dump(db) == do                                     # повторный импорт — 0 событий
    with s.tx(db, True) as c:
        for tab in ('operations', 'assignments', 'attempts', 'decisions'):
            assert c.execute(f'SELECT count(*) FROM {tab}').fetchone() == (0,), tab
        r = rz.clarify(c)
    assert r == dict(soobshchenij=2, punktov=2, prichiny={'D05p': {'задача не названа': 1, 'задачи нет в базе': 1}})
    assert json.dumps(r) and PAK
