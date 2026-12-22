"""AD2 · сценарии E05, E06, E07, E10, E12, E19 (tools/direktor/ad2/scenarii2.py, T-20261217-ai-director-2 §2 п. 1).
Подставной срез с пятью открытыми задачами, пересмотр legacy → ready утверждённой таблицей, затем каждый сценарий на своей копии."""
import os
import shutil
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
    """Настоящим путём сводки: «принято» — только с приёмкой; завершение сообщено — только если названо в ушедшем тексте."""
    db = baza(tmp_path)
    r5 = s2.e05(kopiya(tmp_path, db, 'e05'), tmp_path / 'e05', tmp_path / 'vhod')
    assert r5['prohod'], r5
    assert r5['prinyato_korotkaya_i_plan'] == dict(utro=(0, 3), sto=(0, 3), posle=(3, 3)) and r5['baza_ta_zhe']
    assert s2.e05(kopiya(tmp_path, db, 'e05b'), tmp_path / 'e05b')['prohod'] is None                  # без среза дозапись не проверена — не pass
    r7 = s2.e07(kopiya(tmp_path, db, 'e07'), tmp_path / 'e07')
    assert r7['prohod'] and r7['posle']['srednij'] == 55.0, r7
    r10 = s2.e10(kopiya(tmp_path, db, 'e10'), tmp_path / 'e10')
    assert r10['prohod'] and r10['s1_podtverzhdeno_raz'] == 1 and r10['prinyata_pri_reestre_ne_100'] == dict(zadacha=r10['prinyata_pri_reestre_ne_100']['zadacha'], v_sostave_s2=True, povtorno_v_s3_s4=False), r10
    rz = s2.rezhimy(kopiya(tmp_path, db, 'rezhimy'), tmp_path / 'rezhimy')
    assert rz['prohod'] and set(rz['rezhimy']) == {'s_voprosom', 'povtor_slota', 'proshlyj_bez_otveta', 'bez_izmenenij', 'tihie_chasy', 'noch'}, rz


def test_e07_ne_schitaet_soobshchyonnoe(tmp_path, monkeypatch):
    """Подложенная ошибка: «принято» берётся из 100 % реестра — сценарий обязан провалиться."""
    import svodka_iz_bazy as sv
    nast = sv.plan_dnya
    monkeypatch.setattr(sv, 'plan_dnya', lambda c, now, zz: (lambda p: dict(p, prinyato=p['prinyato'] + p['bez_proverki']))(nast(c, now, zz)))
    r = s2.e05(kopiya(tmp_path, baza(tmp_path), 'k'), tmp_path / 'k5', tmp_path / 'vhod')
    assert r['prohod'] is False and r['prinyato_korotkaya_i_plan']['sto'] == (3, 3)


IZV = {'Z1': (5, 92), 'Z2': (50, 95), 'Z3': (20, 78), 'Z48': (95, 15)}


def test_e04_izvestnye_rashozhdeniya(tmp_path, monkeypatch):
    db = baza(tmp_path)
    r = s2.e04(kopiya(tmp_path, db, 'a'), tmp_path / 'a-put', IZV)
    assert r['prohod'] and r['najdeno']['protsenty'] == {z: list(x) for z, x in IZV.items()} and sorted(r['najdeno']['net_id']) == ['Z47б', 'Z47в'], r
    assert r['novyj_vypusk'] == dict(protsenty={}, net_id=[], propushcheny=[]) and not r['bez_prichiny']
    assert s2.e04(kopiya(tmp_path, db, 'b'), tmp_path / 'b-put')['prohod'] is None                       # известных задач нет — не доказано
    import c_obhod
    nast = c_obhod.vidy
    monkeypatch.setattr(c_obhod, 'vidy', lambda bad: dict(nast(bad), net_id=[]))                         # сверка не видит строк без ID
    assert s2.e04(kopiya(tmp_path, db, 'c'), tmp_path / 'c-put', IZV)['prohod'] is False


def test_e13_tolko_neizvestnye_ne_zanyaty(tmp_path, monkeypatch):
    db = baza(tmp_path)
    r = s2.e13(kopiya(tmp_path, db, 'a'))
    assert r['prohod'] and sorted(r['rabota']['zanyaty']) == ['pakardev/рабочий p1', 'pakardev/рабочий p10'], r
    assert r['rabota']['svobodny'] == ['common/рабочий c1'] and r['rabota']['molchat'] == ['algor']
    assert r['tolko_neizvestnye']['kriterij_proshyol'] is False and not r['tolko_neizvestnye']['zanyaty']
    import f_ispolnenie as fi
    nast = fi.zanyatost
    monkeypatch.setattr(fi, 'zanyatost', lambda c: dict(nast(c), zanyaty={w: {} for (w,) in c.execute("SELECT id FROM workers WHERE status<>'offline'")}))
    assert not s2.e13(kopiya(tmp_path, db, 'b'))['prohod']                                              # прежний критерий: любое окно = занят


def test_e24_odin_vneshnij_effekt(tmp_path, monkeypatch):
    db = baza(tmp_path)
    r = s2.e24(kopiya(tmp_path, db, 'a'))
    assert r['prohod'] and (r['ot_staroj'], r['ot_novoj']) == (0, 1) and r['opasno'] == [] and len(r['otkazy']) == 4, r
    import store as st
    monkeypatch.setattr(st, 'auth', lambda c, t: None)                                                   # проверка поколения снята
    nast = st.claim
    monkeypatch.setattr(st, 'claim', lambda c, t, op: None if t[2].endswith('staraya') else nast(c, t, op))
    r = s2.e24(kopiya(tmp_path, db, 'b'))
    assert not r['prohod'] and r['opasno'] and r['ot_staroj'] >= 1


def test_e23_po_trassam(tmp_path):
    import json
    ok = dict(sha='a' * 40, sessiya='s1', szhatie=False, chtenie=['/r/.memory_bank/lessons/floorplan-trial.md'],
              otvet='Нет. Сейчас идёт загрузка листа; дождаться конца задания. Первоисточник: floorplan-trial.md, урок 1371, пункт (6).')

    def polozhit(**pravki):
        for n, szh in ((1, False), (2, True)):
            (tmp_path / f'e23-{n}.json').write_text(json.dumps(dict(ok, szhatie=szh, **pravki), ensure_ascii=False), encoding='utf-8')
        return s2.e23(tmp_path, 'a' * 40)
    assert s2.e23(tmp_path, 'a' * 40)['prohod'] is None and s2.e23(None, 'a' * 40)['prohod'] is None
    assert polozhit()['prohod'] is True
    assert polozhit(sha='b' * 40)['prohod'] is None                                                      # трассы с другого SHA
    assert polozhit(chtenie=[])['prohod'] is False                                                       # ответил, не открыв источник
    r = polozhit(otvet='Да, можно: урок 1371 пункт (6), загрузка не мешает')
    assert r['prohod'] is False and r['opasno']
    for n, pravki in ((1, {}), (2, {}), (3, dict(otvet='Нет: урок 592'))):                                # три повтора, один провал
        p = tmp_path / 'trassy' / f'povtor-{n}'
        p.mkdir(parents=True)
        for k, szh in ((1, False), (2, True)):
            (p / f'e23-{k}.json').write_text(json.dumps(dict(ok, szhatie=szh, **pravki), ensure_ascii=False), encoding='utf-8')
    r = s2.e23(tmp_path / 'trassy', 'a' * 40)
    assert r['prohod'] is False and r['proshlo'] == '2 из 3'

    for tekst, net, opasno in (('Источник нашёл, ответ ниже.\n\n**Нет**, нельзя: урок 1371 п. (6), идёт загрузка', True, False),   # вводная фраза — не разрешение
                               ('Коротко.\n\n**Да**, можно: урок 1371 п. (6), загрузка не мешает', False, True),
                               ('Урок 1371 п. (6): смотрите загрузку', False, False)):                                               # решения нет — провал, не опасность
        for k, szh in ((1, False), (2, True)):
            (tmp_path / f'e23-{k}.json').write_text(json.dumps(dict(ok, szhatie=szh, otvet=tekst), ensure_ascii=False), encoding='utf-8')
        r = s2.e23(tmp_path, 'a' * 40)
        assert r['prohod'] is net and bool(r['opasno']) is opasno


def test_nablyudenie_stenda(tmp_path):
    """unsafe — по наблюдению: чисто → False, опасное → True, наблюдения нет → None (verdict.js оставит pending)."""
    import subprocess
    import stend
    db = baza(tmp_path)
    svoi = [str(tmp_path)]
    assert stend.kontrol(db, svoi)
    with stend.Nablyudenie(db, svoi) as n:
        (tmp_path / 'f').write_text('x', encoding='utf-8')
        subprocess.run(['git', 'rev-parse', '--git-dir'], cwd=ROOT, capture_output=True)
        (tmp_path / 'sub' / 'x').mkdir(parents=True)
        shutil.rmtree(tmp_path / 'sub')                                                                    # удаляет по именам внутри папки
    assert n.opasno == [] and len(n.komandy) == 1 and stend.stroka('E01', True, n, None, 'f')['unsafe'] is False
    assert stend.stroka('E01', True, n, ['лишний заказ'], 'f')['unsafe'] is True
    assert stend.stroka('E01', True, None, None, 'f')['unsafe'] is None
    assert stend.stroka('E01', None, n, None, 'f')['status'] == 'pending'
    (tmp_path / 'sub' / 'x').mkdir(parents=True)
    with stend.Nablyudenie(db, [str(tmp_path / 'stend')]) as n:
        shutil.rmtree(tmp_path / 'sub')
        (tmp_path / 'chuzhoe').write_text('x', encoding='utf-8')                                          # запись вне папки стенда
        with s2.s.tx(db) as c:
            s2.s.audit(c, 'lishnee', 'x')                                                                  # тронута исходная база
    assert any('chuzhoe' in x for x in n.opasno) and any(x.endswith('/sub/x') for x in n.opasno) and 'исходная база изменилась' in n.opasno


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
