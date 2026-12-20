"""AD2 · два журнала владельца (T-20261217-ai-director-2, директор 20.12 «да» ❓3; переезд директора algor → pakardev).
journal.jsonl — бот algor (D05), journal-pakardev.jsonl — бот pakardev (D05p); оба пишут бот «tg-remlab», номера сообщений пересекаются.
Проверяем: пересекающиеся номера — разные сообщения (у D05p бот с суффиксом), закрытие закрывает только своё; у каждого журнала своя
позиция (D05p без позиции — с начала файла), дописка в оба; тот же срез повторно — already_imported без изменений базы;
переписанный второй журнал — отказ без записи; старые события позиции без поля istochnik — это D05; srez.sh берёт журнал algor с algor."""
import json
import os
import shutil
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor'))
import dozapis as dz  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import kto  # noqa: E402
import razbor as rz  # noqa: E402
import sqlite_vybor  # noqa: E402
import store as s  # noqa: E402

MSG = {'t': 'msg', 'bot': 'tg-remlab', 'ts': '2026-12-20T11:00:00Z', 'chat': '1', 'user': 'u', 'tip': 'text', 'nachalo': 'p'}
ZAK = {'t': 'zakryt', 'bot': 'tg-remlab', 'ts': '2026-12-20T11:05:00Z', 'kto': 'директор'}
PAK = 'tg-remlab@pakardev'


def pisat(f, *ev):
    with open(f, 'a', encoding='utf-8') as x:
        for e in ev:
            x.write(json.dumps(e, ensure_ascii=False) + '\n')


def dump(db):
    with s.tx(db, True) as c:
        return sqlite_vybor.dump_sha(c)


def baza(tmp_path):
    """Первичный импорт (журнал algor: 6256 закрыт Z1, 6257 и 7000 открыты) → срез b: + журнал pakardev с теми же номерами."""
    a = srez(tmp_path / 'a')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, a)
    with s.tx(db) as c:
        rz.privyazat_zakrytiya(c)                                                # как на живой базе: старые закрытия привязаны
    b = tmp_path / 'b'
    shutil.copytree(a, b)
    pisat(b / 'journal-pakardev.jsonl', dict(MSG, id=6256), dict(MSG, id=7000),
          {'t': 'tekst', 'bot': 'tg-remlab', 'id': 6256, 'ts': '2026-12-20T11:01:00Z', 'nachalo': 'расшифровка pakardev'},
          dict(ZAK, id=7000, adres='план zadachi.tsv · Z2'))
    return db, b


def routing(c, bot, mid):
    return c.execute('SELECT disposition,task FROM routing r JOIN inbox i ON i.id=r.msg WHERE i.bot=? AND i.mid=?', (bot, str(mid))).fetchall()


def test_peresekayushchiesya_nomera(tmp_path):
    db, b = baza(tmp_path)
    st, res = dz.dozapis(db, b)
    assert res == 'imported'
    assert st['events_msg_D05p'] == 2 and 'msg_povtor_D05p' not in st and 'events_msg' not in st   # algor без новых строк
    assert st['routing_privyazano'] == 1 and st['routing_task'] == 1
    assert dz.proverit(db, b) == []
    with s.tx(db, True) as c:
        boty = dict(c.execute('SELECT bot, count(*) FROM inbox GROUP BY bot').fetchall())
        assert boty == {'tg-remlab': 3, PAK: 2}                                  # 6256 и 7000 — по два разных сообщения
        assert routing(c, PAK, 7000) == [('task', 'Z2')] and routing(c, 'tg-remlab', 7000) == []   # закрыто только своё
        assert c.execute("""SELECT count(*) FROM attachments a JOIN inbox i ON i.id=a.msg WHERE i.bot=? AND i.mid='6256'""",
                         (PAK,)).fetchone() == (1,)
        otkr = {(bot, m): z for _, bot, m, z in rz.nerazobrano(c)}
        assert otkr[('tg-remlab', 7000)] is False and (PAK, 7000) not in otkr and otkr[(PAK, 6256)] is False
        assert dz.poziciya(c, 'D05p')[2] == 4 and dz.poziciya(c, 'D05')[2] == 5


def test_dopiska_v_oba_i_povtor(tmp_path):
    db, b = baza(tmp_path)
    dz.dozapis(db, b)
    c2 = tmp_path / 'c'
    shutil.copytree(b, c2)
    pisat(c2 / 'journal.jsonl', dict(MSG, id=7100))
    pisat(c2 / 'journal-pakardev.jsonl', dict(MSG, id=5600), dict(ZAK, id=6256, adres='разобрано ответ (5601)'))
    st, res = dz.dozapis(db, c2)
    assert res == 'imported' and st['events_msg'] == 1 and st['events_msg_D05p'] == 1 and st['routing_reply'] == 1
    assert dz.proverit(db, c2) == []
    with s.tx(db, True) as c:
        assert c.execute('SELECT count(*) FROM inbox').fetchone() == (7,)
        assert routing(c, PAK, 6256) == [('reply', None)] and routing(c, 'tg-remlab', 6256) == [('task', 'Z1')]
    do = dump(db)
    assert dz.dozapis(db, c2)[1] == 'already_imported' and dump(db) == do       # тот же срез — база не меняется
    d = tmp_path / 'd'                                                           # дописан только журнал pakardev — новый срез
    shutil.copytree(c2, d)
    pisat(d / 'journal-pakardev.jsonl', dict(MSG, id=5602))
    st, res = dz.dozapis(db, d)
    assert res == 'imported' and st['events_msg_D05p'] == 1 and 'events_msg' not in st and dz.proverit(db, d) == []


def test_perepisannyj_vtoroj_zhurnal_otkaz(tmp_path):
    db, b = baza(tmp_path)
    dz.dozapis(db, b)
    c2 = tmp_path / 'c'
    shutil.copytree(b, c2)
    zh = (c2 / 'journal-pakardev.jsonl').read_text(encoding='utf-8')
    (c2 / 'journal-pakardev.jsonl').write_text(zh.replace('"nachalo": "p"', '"nachalo": "P"', 1), encoding='utf-8')
    pisat(c2 / 'journal.jsonl', dict(MSG, id=7100))
    do = dump(db)
    with pytest.raises(s.Conflict, match='D05p'):
        dz.dozapis(db, c2)
    assert dump(db) == do                                                        # ничего не записано, и из журнала algor тоже


def test_bez_vtorogo_zhurnala_kak_ran_she(tmp_path):
    a = srez(tmp_path / 'a')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, a)
    b = tmp_path / 'b'
    shutil.copytree(a, b)
    pisat(b / 'journal.jsonl', dict(MSG, id=7100))
    st, res = dz.dozapis(db, b)
    assert res == 'imported' and st['events_msg'] == 1 and not any(k.endswith('_D05p') for k in st)
    assert dz.proverit(db, b) == []


def test_staraya_poziciya_bez_istochnika(tmp_path):
    """Позиции, записанные до 20.12 (живая база), — без поля istochnik: это журнал algor; у D05p их нет — с начала файла."""
    a = srez(tmp_path / 'a')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, a)
    with s.tx(db) as c:
        s.audit(c, 'ad2.poziciya', 'staryj', bajty=10, sha='x', strok=1)
        assert dz.poziciya(c, 'D05') == (10, 'x', 1) and dz.poziciya(c, 'D05p') == (0, s.sha(b''), 0)


def test_srez_zhurnal_algor_s_algor(capsys):
    assert kto.main(['--ssh-mashiny', 'algor']) == 0 and capsys.readouterr().out.strip() == kto.MASHINY['algor'].ssh
    with open(os.path.join(ROOT, 'tools', 'direktor', 'ad2', 'srez.sh'), encoding='utf-8') as f:
        t = f.read()
    assert '--ssh-mashiny algor' in t and 'vzyat "$ZHURNAL" "$ALGOR"' in t and 'journal-pakardev.jsonl' in t
