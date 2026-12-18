"""AD2 · сценарии E05, E06, E07, E10, E12, E19 (tools/direktor/ad2/scenarii2.py, T-20261217-ai-director-2 §2 п. 1).
Подставной срез с пятью открытыми задачами, пересмотр legacy → ready утверждённой таблицей, затем каждый сценарий на своей копии."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI и путь к ad2 — там)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import d_repeticiya as rep  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import peresmotr as pr  # noqa: E402
import scenarii2 as s2  # noqa: E402

REESTR = ''.join(f'Z{n}\tНочь\tзадача {n}\t{p}\tp{n}\t{n}\t{g}\n' for n, p, g in (
    (1, 5, '-'), (2, 50, '-'), (3, 20, '-'), (4, 70, '-'), (5, 0, '-'), (48, 95, 'T-20261216-k5-100'), (9, 100, '-')))


def baza(tmp_path):
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'zadachi.tsv').write_text(REESTR, encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    t = tmp_path / 'statusy.tsv'
    t.write_text(''.join(f'Z{n}\tready\n' for n in (1, 2, 3, 4, 5, 48)), encoding='utf-8')
    pr.primenit(db, t)
    return db


def kopiya(tmp_path, db, imya):
    k = tmp_path / f'{imya}.sqlite'
    rep.bekap(db, k)
    return k


def test_e05_e07_e10(tmp_path):
    db = baza(tmp_path)
    r5 = s2.e05(kopiya(tmp_path, db, 'e05'), tmp_path / 'e05')
    assert r5['prohod'] and r5['posle_priyomki']['prinyato'] == '3/3' and not r5['reported_100_bez_priyomki']['gotovo_100']
    r7 = s2.e07(kopiya(tmp_path, db, 'e07'))
    assert r7['prohod'] and r7['posle']['srednij'] == 55.0
    r10 = s2.e10(kopiya(tmp_path, db, 'e10'))
    assert r10['prohod'] and r10['s1_podtverzhdeno_raz'] == 1


def test_e06(tmp_path):
    db = baza(tmp_path)
    dom = tmp_path / 'dom'
    (dom / 'remlab-logs' / 'T-20261216-k5-100').mkdir(parents=True)
    (dom / 'remlab-logs' / 'T-20261216-k5-100' / 'hod.txt').write_text('ход\n', encoding='utf-8')
    (tmp_path / 'pusto').mkdir()
    r = s2.e06(db, str(tmp_path / 'pusto'), koren_est=str(dom))
    assert r['prohod'] and r['statusy'] == ['najden', 'net_fayla', 'uzel_nedostupen']   # относительный T-ID у Z48 разрешён


def test_e12(tmp_path):
    r = s2.e12(kopiya(tmp_path, baza(tmp_path), 'e12'))
    assert r['prohod'] and r['vhod_do_uzla'] and r['ciklov_v_slote'] == 1


def test_e19(tmp_path):
    db = baza(tmp_path)
    ps = tmp_path / 'project-state.md'
    ps.write_text('Живой промпт v13+4 (на 13.12)\n', encoding='utf-8')
    from store import tx
    with tx(db) as c:                                   # журнал обходов упоминает v17 (как D08 среза 17.12)
        b = c.execute('SELECT digest FROM imports').fetchone()[0]
        c.execute("INSERT INTO legacy VALUES(?, 'D08', 9999, 'context', 'obhod · v17 живой на /try')", (b,))
    r = s2.e19(db, str(ps), lambda: ('/x/versii-kandidat/20261217-184411-prompt-opus-v18', 'a' * 64))
    assert r['prohod'] and r['bez_konfiguracii']['versii'] == ['v13+4', 'v17'] and r['s_konfiguraciej']['versiya'] == 'v18'
    snap = tmp_path / 'versii-kandidat' / '20261218-0259-19eea4c37'               # имя по коммиту — версия из AKTIVNYE.json
    (snap / 'tools' / 'floorplan' / 'prompty').mkdir(parents=True)
    (snap / 'tools' / 'floorplan' / 'prompty' / 'AKTIVNYE.json').write_text('{"opus": {"versiya": "v18", "sha256": "3a03"}}', encoding='utf-8')
    r3 = s2.e19(db, str(ps), lambda: (str(snap), 'c' * 64))
    assert r3['prohod'] and r3['s_konfiguraciej']['versiya'] == 'v18' and r3['s_konfiguraciej']['istochnik'].startswith('AKTIVNYE')
    r2 = s2.e19(db, str(ps), lambda: ('/x/versii/20261128-0400', 'b' * 64))
    assert not r2['prohod'] and r2['s_konfiguraciej']['status'] == 'ne_ustanovleno'


def test_e15_e17_posle_peresmotra(tmp_path):
    """Задачи уже ready утверждённой таблицей — сценарии не переводят их второй раз (стенд 17.12 23:43 упал на Z32)."""
    import scenarii as sc
    db = baza(tmp_path)
    assert sc.e15(kopiya(tmp_path, db, "e15"), task="Z1")["prohod"]
    assert sc.e17(kopiya(tmp_path, db, "e17"), task="Z2")["prohod"]


def test_f_posle_peresmotra(tmp_path):
    import f_ispolnenie as fi
    it = fi.repeticiya(baza(tmp_path), tmp_path / "f")
    assert it["povtor_zakaza"] == "та же операция" and it["staraya_sessiya"] == "отказ: authority rejected"
