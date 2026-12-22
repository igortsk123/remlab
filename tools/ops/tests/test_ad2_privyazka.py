"""AD2 · привязка старых записей (razbor.privyazat_zakrytiya; директор 18.12 13:46): закрытия журнала → routing.
«план zadachi.tsv · Zn» → task Zn; Zn нет в базе → clarify (открыто); «разобрано …» → reply; двойное закрытие — последний адрес;
повтор — без изменений; новые закрытия привязывает дозапись; «прежде» короткой сводки при старом цикле — прошлая версия реестра."""
import json
import os
import shutil
import sys
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import REESTR, ZHURNAL, srez  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import dozapis as dz  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import razbor as rz  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

MSG = {'t': 'msg', 'bot': 'tg-remlab', 'ts': '2026-12-17T10:10:00Z', 'chat': '1', 'user': 'u', 'tip': 'text', 'nachalo': 'x'}
ZAK = {'t': 'zakryt', 'bot': 'tg-remlab', 'ts': '2026-12-17T10:20:00Z', 'kto': 'директор'}


def baza(tmp_path):
    zh = ZHURNAL + [dict(MSG, id=7001), dict(MSG, id=7002), dict(MSG, id=7003),
                    dict(ZAK, id=7001, adres='разобрано ответ списком задач (5821)'),
                    dict(ZAK, id=7002, adres='план zadachi.tsv · Z99 нет такой'),
                    dict(ZAK, id=7003, adres='план zadachi.tsv · Z4'), dict(ZAK, id=7003, adres='план T-20261216-plan · Z2 окно')]
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'journal.jsonl').write_text(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in zh), encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    return db, vhod


def test_privyazka_staryh(tmp_path):
    db, _ = baza(tmp_path)
    with s.tx(db) as c:
        sch = rz.privyazat_zakrytiya(c)
        r = {m: c.execute('SELECT disposition,task FROM routing r JOIN inbox i ON i.id=r.msg WHERE i.mid=?', (m,)).fetchall()
             for m in ('6256', '7001', '7002', '7003')}
        otkr = {m for _, _, m, _ in rz.nerazobrano(c)}
    assert sch['privyazano'] == 4 and sch['task'] == 2 and sch['reply'] == 1 and sch['clarify'] == 1
    assert r['6256'] == [('task', 'Z1')] and r['7001'] == [('reply', None)] and r['7002'] == [('clarify', None)]
    assert r['7003'] == [('task', 'Z2')]                                          # последнее закрытие перекрывает прежнее
    assert otkr == {6257, 7000, 7002}                                             # без закрытия + clarify — открыты
    with s.tx(db) as c:
        assert rz.privyazat_zakrytiya(c)['uzhe'] == 4                             # повтор — без изменений


def test_dozapis_privyazyvaet_novye(tmp_path):
    db, vhod = baza(tmp_path)
    b = tmp_path / 'b'
    shutil.copytree(vhod, b)
    with open(b / 'journal.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(ZAK, id=6257, adres='план zadachi.tsv · Z1 голос'), ensure_ascii=False) + '\n')
    st, _ = dz.dozapis(db, b)
    assert st['routing_privyazano'] == 1 and st['routing_task'] == 1


def test_prezhde_iz_proshloj_versii_reestra(tmp_path):
    db, vhod = baza(tmp_path)
    b = tmp_path / 'b'
    shutil.copytree(vhod, b)
    (b / 'zadachi.tsv').write_text(REESTR.replace('\t5\tр6', '\t15\tр6'), encoding='utf-8')
    dz.dozapis(db, b)
    with s.tx(db) as c:                                                            # два цикла старого вида — без «reestr»
        for slot in ('2026-12-18T06:49:00+00:00', '2026-12-18T13:32:00+00:00'):
            c.execute("INSERT INTO cycles VALUES(?, 'remlab-p070', ?, 'done', ?)", ('remlab-p070/' + slot, slot,
                      json.dumps({'observed': slot, 'authority': [], 'sources': {}})))
    with s.tx(db, True) as c:
        t = sv.kratkaya_iz_bazy(c, datetime(2026, 12, 18, 13, 38, tzinfo=timezone.utc), md=False)
    assert any(x.startswith('⏳ Z1 · ') and '· 5 → 15 % ·' in x for x in t)
