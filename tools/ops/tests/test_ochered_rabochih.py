"""Z180-n33 фаза 2: очередь задач рабочим (tools/direktor/ochered_rabochih.py) — приёмка кодом по плану Astra 29.12:
двое берут одну задачу; перезапуск после захвата и сдачи; ведущий недоступен; нет повторных записей; меры часовой сводки."""
import json
import os
import subprocess
import sys
import threading

import pytest
import time


sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402

MODUL = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'ochered_rabochih.py')


@pytest.fixture(autouse=True)
def db_vremennaya(tmp_path, monkeypatch):
    """Тесты пишут только во временный файл: не в живую очередь router и не в ~/.local."""
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def test_dobavit_i_pravila_vhoda():
    c = Q.otkryt()
    r = Q.dobavit(c, 'Z300', 3, kto='c2', prioritet=2, tekst='сделать X', teper=1000)
    assert r['sost'] == 'gotova' and r['napr'] == 3 and r['prioritet'] == 2 and r['sozd_t'] == 1000
    for plokho in (lambda: Q.dobavit(c, 'Z300', 3), lambda: Q.dobavit(c, 'Z301', 8), lambda: Q.dobavit(c, 'Z301', 0), lambda: Q.dobavit(c, 'Z301', 1, prioritet=10), lambda: Q.dobavit(c, 'abc', 1)):
        with pytest.raises(Q.OcheredError):
            plokho()
    assert Q.dobavit(c, 'Z180-n33б', 1)['z'] == 'Z180-n33б'


def test_dvoe_odnovremenno_berut_odnu_zadachu_voz_berut_rovno_odin(tmp_path):
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3)
    itog, err = [], []

    def rabochij(i):
        try:
            itog.append(Q.vzyat(Q.otkryt(), f'a{i}', napr=3))
        except Exception as e:      # noqa: BLE001
            err.append(e)

    ts = [threading.Thread(target=rabochij, args=(i,)) for i in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not err and len([x for x in itog if x]) == 1 and len(itog) == 10
    assert Q.spisok(c)[0]['sost'] == 'vzyata'


def test_dvoe_processa_cherez_komandnuyu_stroku_odna_zadacha_odin_rc0(tmp_path):
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3)
    Q.dobavit(c, 'Z301', 3)
    env = dict(os.environ)
    ps = [subprocess.Popen([sys.executable, '-I', MODUL, 'vzyat', '--kto', f'w{i}', '--napr', '3'], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(6)]
    kody = sorted(p.wait() for p in ps)
    assert kody == [0, 0, 3, 3, 3, 3]      # две задачи — два рабочих, остальным «нет задач»
    assert sorted(r['ispolnitel'] for r in Q.spisok(c)) and len({r['ispolnitel'] for r in Q.spisok(c)}) == 2


def test_perezapusk_posle_zahvata_i_posle_sdachi():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3)
    Q.dobavit(c, 'Z301', 3)
    assert Q.vzyat(c, 'a8', napr=3)['z'] == 'Z300'
    c.close()
    c = Q.otkryt()      # «перезапуск»: новое соединение, состояние на месте
    assert [(r['z'], r['sost'], r['ispolnitel']) for r in Q.spisok(c)] == [('Z300', 'vzyata', 'a8'), ('Z301', 'gotova', None)]
    Q.sdat(c, 'Z300', 'a8', 'коммит abc123')
    c.close()
    c = Q.otkryt()
    assert Q.spisok(c, sost='na_priemke')[0]['rezultat'] == 'коммит abc123'
    assert Q.vzyat(c, 'a8', napr=3)['z'] == 'Z301'      # следующую берём сразу, сданная ждёт приёмки и не пропала
    assert {r['z']: r['sost'] for r in Q.spisok(c)} == {'Z300': 'na_priemke', 'Z301': 'vzyata'}
    Q.prinyat(c, 'Z300', 'direktor')
    assert Q.spisok(c, sost='prinyata')[0]['z'] == 'Z300'


def test_sdat_ne_znachit_prinyat_chuzhuyu_ne_sdat_i_sostoyaniya_po_poryadku():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3)
    with pytest.raises(Q.OcheredError):
        Q.sdat(c, 'Z300', 'a8', 'рано')      # не взята
    Q.vzyat(c, 'a8', napr=3)
    with pytest.raises(Q.OcheredError):
        Q.sdat(c, 'Z300', 'a9', 'чужая')      # её ведёт a8
    with pytest.raises(Q.OcheredError):
        Q.prinyat(c, 'Z300', 'c1')      # ещё не сдана
    Q.sdat(c, 'Z300', 'a8', 'готово')
    assert Q.spisok(c)[0]['sost'] == 'na_priemke'
    with pytest.raises(Q.OcheredError):
        Q.sdat(c, 'Z300', 'a8', 'второй раз')      # повторная сдача — отказ, записи не двоятся
    with pytest.raises(Q.OcheredError):
        Q.vzyat(c, '', napr=3)      # без имени окна — отказ


def test_vernut_zadacha_snova_gotova_dlya_lyubogo_s_prichinoj():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3)
    Q.vzyat(c, 'a8', napr=3)
    Q.sdat(c, 'Z300', 'a8', 'сделал')
    Q.vernut(c, 'Z300', 'c1', 'нет теста на границу')
    r = Q.spisok(c)[0]
    assert r['sost'] == 'vozvrashchena' and r['ispolnitel'] is None and r['vozvrat'] == 'нет теста на границу'
    r2 = Q.vzyat(c, 'a9', napr=3, teper=int(time.time()) + (Q.VOZVRAT_AVTORU_MIN + 1) * 60)
    assert r2['z'] == 'Z300' and r2['ispolnitel'] == 'a9' and r2['zhdet_prichina'] is None and r2['vozvrat'] == 'нет теста на границу'      # причина возврата дошла до взявшего


def test_poryadok_vzyatiya_prioritet_potom_nomer_napravlenie_i_vedushchij_ne_nuzhen():
    c = Q.otkryt()
    Q.dobavit(c, 'Z301', 3, prioritet=5)
    Q.dobavit(c, 'Z302', 3, prioritet=1)
    Q.dobavit(c, 'Z303', 4, prioritet=1)
    Q.dobavit(c, 'Z304', 3, prioritet=5)
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z302'      # по приоритету; ведущего в цепочке нет — берёт сам рабочий
    Q.sdat(c, 'Z302', 'a1', 'ок')
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z301'      # при равенстве — раньше добавленная
    assert Q.vzyat(c, 'a2', napr=4)['z'] == 'Z303' and Q.vzyat(c, 'a3', napr=5) is None


def test_odna_vzyataya_snachala_sdat_ili_pometit_ozhidanie():
    c = Q.otkryt()
    for z in ('Z300', 'Z301'):
        Q.dobavit(c, z, 3)
    Q.vzyat(c, 'a8', napr=3)
    with pytest.raises(Q.OcheredError):
        Q.vzyat(c, 'a8', napr=3)
    Q.zhdet(c, 'Z300', 'a8', 'жду прогон до 22:40')      # с пометкой ожидания можно взять другую
    assert Q.vzyat(c, 'a8', napr=3)['z'] == 'Z301'
    Q.shag(c, 'Z301', 'a8', 'пишу тесты', teper=5000)
    assert [r['shag'] for r in Q.spisok(c) if r['z'] == 'Z301'] == ['пишу тесты']
    with pytest.raises(Q.OcheredError):
        Q.shag(c, 'Z301', 'a9', 'не моя')


def test_zapas_po_napravleniyam_i_net_zadach_ne_vydumyvaem():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3)
    Q.dobavit(c, 'Z301', 3)
    Q.dobavit(c, 'Z302', 4)
    z = Q.zapas(c)
    assert z[3]['zapas'] == 2 and z[3]['nizhe_celi'] is False and z[4]['zapas'] == 1 and z[4]['nizhe_celi'] is True and z[1]['zapas'] == 0
    assert Q.vzyat(c, 'a1', napr=1) is None      # пусто — None, ничего не создаётся
    assert len(Q.spisok(c)) == 3


def _snimki(c, t0, shag, vidy, napr='1', rol_vedushchie=()):
    for i, vid in enumerate(vidy):
        Q.zapisat_snimki(c, [dict(mashina='algor', okno='work:remlab-a8', vid=vid, minuty=(10 + 5 * i) if vid == 'prostoj' else None, napravlenie=napr),
                             dict(mashina='algor', okno='work:remlab-a2', vid='zanyat', minuty=None, napravlenie=napr)], teper=t0 + i * shag, veduschie=rol_vedushchie)


def test_metriki_dolya_raboty_prostoj_samyj_dlinnyj_sdano_prinyato():
    c = Q.otkryt()
    t0 = 1_000_000
    _snimki(c, t0, 300, ['zanyat', 'zanyat', 'prostoj', 'prostoj', 'zanyat', 'zanyat'], rol_vedushchie={'algor work:remlab-a2'})
    Q.dobavit(c, 'Z300', 1, teper=t0)
    Q.vzyat(c, 'a8', napr=1, teper=t0 + 10)
    Q.sdat(c, 'Z300', 'a8', 'ок', teper=t0 + 600)
    Q.prinyat(c, 'Z300', 'c1', teper=t0 + 900)
    m = Q.metriki(c, 1, chas=1, teper=t0 + 1500)
    assert m['rol'] == 'rabochij' and m['snimkov'] == 6 and m['dolya_raboty'] == 67      # рабочий a8: 4 из 6 снимков в работе
    assert m['prostoj_min'] == 10 and m['samyj_dlinnyj_prostoj'] == 25 and m['sdano'] == 1 and m['prinyato'] == 1      # 2 снимка простоя × шаг 5 мин
    v = Q.metriki(c, 1, chas=1, teper=t0 + 1500, rol='vedushchij')
    assert v['snimkov'] == 6 and v['dolya_raboty'] == 100 and v['prostoj_min'] == 0      # ведущий посчитан отдельно


def test_metriki_pustye_i_zakrytye_okna_i_tolko_svoe_napravlenie():
    c = Q.otkryt()
    assert Q.metriki(c, 2, teper=1_000_000)['dolya_raboty'] is None
    Q.zapisat_snimki(c, [dict(mashina='router', okno='рабочие:r3', vid='zakryt', minuty=None, napravlenie='2'), dict(mashina='router', okno='рабочие:r4', vid='zanyat', minuty=None, napravlenie='5')], teper=1_000_000)
    assert Q.metriki(c, 2, teper=1_000_100)['snimkov'] == 0 and Q.metriki(c, 5, teper=1_000_100)['snimkov'] == 1


def test_snimki_starshe_48_chasov_ubirayutsya():
    c = Q.otkryt()
    Q.zapisat_snimki(c, [dict(mashina='algor', okno='w:a', vid='zanyat', minuty=None, napravlenie='1')], teper=1_000_000)
    Q.zapisat_snimki(c, [dict(mashina='algor', okno='w:a', vid='zanyat', minuty=None, napravlenie='1')], teper=1_000_000 + 49 * 3600)
    assert c.execute('SELECT COUNT(*) FROM snimki').fetchone()[0] == 1


def test_komandnaya_stroka_ves_krug_i_kody(capsys):
    assert Q.main(['dobavit', 'Z300', '3', '--kto', 'c2', '--prior', '2', '--tekst', 'сделать X']) == 0
    assert Q.main(['dobavit', 'Z300', '3']) == 4      # дубль
    assert Q.main(['vzyat', '--kto', 'a8', '--napr', '3']) == 0
    assert 'Z300' in capsys.readouterr().out
    assert Q.main(['vzyat', '--kto', 'a9', '--napr', '3']) == 3      # брать нечего
    assert Q.main(['shag', 'Z300', '--kto', 'a8', 'пишу']) == 0 and Q.main(['sdat', 'Z300', '--kto', 'a8', 'коммит']) == 0
    assert Q.main(['prinyat', 'Z300', '--kto', 'c1']) == 0 and Q.main(['prinyat', 'Z300', '--kto', 'c1']) == 4      # вторая приёмка — отказ, не дубль записи
    capsys.readouterr()
    assert Q.main(['spisok', '--json']) == 0 and json.loads(capsys.readouterr().out)[0]['sost'] == 'prinyata'
    assert Q.main(['zapas']) == 0 and 'направление 3' in capsys.readouterr().out
    assert Q.main(['metriki', '3']) == 0 and json.loads(capsys.readouterr().out)['napr'] == 3
    assert Q.main(['dobavit', 'Z400']) == 2 and Q.main(['nechto']) == 2
    c = Q.otkryt()
    assert c.execute("SELECT COUNT(*) FROM sobytiya WHERE dejstvie='prinyata'").fetchone()[0] == 1


def test_ne_na_router_ne_pishem(monkeypatch, capsys):
    monkeypatch.delenv('OCHERED_DB')
    monkeypatch.setattr(Q.socket, 'gethostname', lambda: 'algor')
    assert Q.dostupna() is False and Q.main(['spisok']) == 5 and 'common@192.168.0.195 /home/common/.local/bin/ochered-rabochih' in capsys.readouterr().out
    monkeypatch.setattr(Q.socket, 'gethostname', lambda: 'router')
    assert Q.dostupna() is True


def test_fajl_ocheredi_vne_repozitoriya():
    assert Q.DB.startswith('/home/common/.local/share/remlab/') and 'remlab/ochered-rabochih.sqlite' in Q.DB and Q.HOST == 'router'


def test_metriki_vse_stroka_na_napravlenie_rabochie_i_vedushchij_otdelno(capsys):
    c = Q.otkryt()
    t0 = 1_000_000
    _snimki(c, t0, 300, ['zanyat', 'prostoj', 'zanyat'], rol_vedushchie={'algor work:remlab-a2'})
    Q.dobavit(c, 'Z300', 1, teper=t0)
    Q.vzyat(c, 'a8', napr=1, teper=t0 + 10)
    Q.sdat(c, 'Z300', 'a8', 'ок', teper=t0 + 600)
    sp = Q.metriki_stroki(c, chas=1, teper=t0 + 1000)
    assert len(sp) == 7 and sp[0].startswith('№1: рабочие в работе 67 %') and 'сдано 1' in sp[0] and 'принято 0' in sp[0] and 'ведущий 100 %' in sp[0]
    assert sp[1].startswith('№2: рабочие в работе нет окон') and 'ведущий —' in sp[1]
    assert Q.main(['metriki-vse']) == 0 and capsys.readouterr().out.count('№') == 7


def test_metriki_porog_prostoya_6_min_i_fon_i_szhatie_eto_rabota():
    c = Q.otkryt()
    t0 = 1_000_000
    Q.zapisat_snimki(c, [dict(mashina='algor', okno='w:a8', vid='prostoj', minuty=5, napravlenie='1'), dict(mashina='algor', okno='w:a9', vid='fon', minuty=None, napravlenie='1'),
                         dict(mashina='algor', okno='w:a10', vid='szhatie', minuty=None, napravlenie='1'), dict(mashina='algor', okno='w:a11', vid='prostoj', minuty=6, napravlenie='1')], teper=t0)
    Q.zapisat_snimki(c, [dict(mashina='algor', okno='w:a8', vid='prostoj', minuty=5, napravlenie='1')], teper=t0 + 600)
    m = Q.metriki(c, 1, chas=1, teper=t0 + 700)
    assert m['dolya_raboty'] == 40 and m['samyj_dlinnyj_prostoj'] == 6      # 2 из 5 снимков — фон и сжатие; простой 5 мин ещё не простой, 6 — уже
    assert m['prostoj_min'] == 10      # один снимок с простоем ≥ 6 мин × шаг 600 с


# ───────────── Z180-n33 фаза 2б: чужой глаз r14 (63a4ad302) ─────────────
def test_vzyat_vozvrashchennuyu_otdaet_prichinu_vozvrata_v_otvete_i_cli(capsys):
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3)
    Q.vzyat(c, 'a8', napr=3)
    Q.sdat(c, 'Z300', 'a8', 'сделал')
    Q.vernut(c, 'Z300', 'c1', 'нет теста на границу')
    assert Q.vzyat(c, 'a9', napr=3, teper=int(time.time()) + (Q.VOZVRAT_AVTORU_MIN + 1) * 60)['vozvrat'] == 'нет теста на границу'
    c2 = Q.otkryt()
    Q.sdat(c2, 'Z300', 'a9', 'второй заход')
    Q.vernut(c2, 'Z300', 'c1', 'опять без теста')
    capsys.readouterr()
    assert Q.main(['vzyat', '--kto', 'a9', '--napr', '3']) == 0 and 'возвращена: опять без теста' in capsys.readouterr().out


def test_shag_sdat_zhdet_bez_kto_otkaz_chuzhaya_zadacha_otkaz_i_ispolnitel_ne_prinimaet_svoyu():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3)
    Q.vzyat(c, 'a8', napr=3)
    for plokho in (lambda: Q.shag(c, 'Z300', '', 'пишу'), lambda: Q.sdat(c, 'Z300', '', 'готово'), lambda: Q.zhdet(c, 'Z300', '', 'жду'), lambda: Q.shag(c, 'Z300', 'a9', 'чужая')):
        with pytest.raises(Q.OcheredError):
            plokho()
    Q.sdat(c, 'Z300', 'a8', 'готово')
    for plokho in (lambda: Q.prinyat(c, 'Z300', 'a8'), lambda: Q.prinyat(c, 'Z300', ''), lambda: Q.vernut(c, 'Z300', 'a8', 'сам себе')):
        with pytest.raises(Q.OcheredError):
            plokho()
    assert Q.spisok(c)[0]['sost'] == 'na_priemke'
    Q.prinyat(c, 'Z300', 'c1')
    assert Q.spisok(c)[0]['sost'] == 'prinyata'


def test_vzyat_bez_napr_otkaz_i_chuzhoe_napravlenie_ne_berem():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 4)
    for napr in (None, '', 0, 8, 'x'):
        with pytest.raises(Q.OcheredError):
            Q.vzyat(c, 'a8', napr=napr)
    assert Q.vzyat(c, 'a8', napr=3) is None and Q.spisok(c)[0]['sost'] == 'gotova'
    assert Q.main(['vzyat', '--kto', 'a8']) == 4


def test_osvobodit_vzyatuyu_zadachu_upavshego_okna_i_spisok_zastryavshih():
    c = Q.otkryt()
    t0 = 1_000_000
    Q.dobavit(c, 'Z300', 3, teper=t0)
    Q.dobavit(c, 'Z301', 3, teper=t0)
    Q.vzyat(c, 'a8', napr=3, teper=t0 + 10)
    assert Q.zastoyalis(c, minut=60, teper=t0 + 59 * 60) == []
    z = Q.zastoyalis(c, minut=60, teper=t0 + 3 * 3600)
    assert z[0]['z'] == 'Z300' and z[0]['ispolnitel'] == 'a8' and z[0]['minut'] == 179
    for plokho in (lambda: Q.osvobodit(c, 'Z300', ''), lambda: Q.osvobodit(c, 'Z301', 'c2')):      # без --kto; не взята
        with pytest.raises(Q.OcheredError):
            plokho()
    Q.osvobodit(c, 'Z300', 'c2', 'окно закрыто', teper=t0 + 4 * 3600)
    r = [x for x in Q.spisok(c) if x['z'] == 'Z300'][0]
    assert r['sost'] == 'gotova' and r['ispolnitel'] is None
    assert 'была у a8' in c.execute("SELECT tekst FROM sobytiya WHERE dejstvie='osvobozhdena'").fetchone()[0]
    assert Q.vzyat(c, 'a9', napr=3, teper=t0 + 5 * 3600)['z'] == 'Z300'
    assert [x['z'] for x in Q.zastoyalis(c, minut=1, teper=t0 + 9 * 3600)] == ['Z300']
    Q.zhdet(c, 'Z300', 'a9', 'жду прогон', teper=t0 + 5 * 3600)
    assert [x['zhdet'] for x in Q.zastoyalis(c, minut=1, teper=t0 + 9 * 3600)] == ['жду прогон']      # с пометкой «жду» тоже видно (упавшее окно на «жду»)


def test_cli_osvobodit_i_zastoyalis(capsys):
    assert Q.main(['dobavit', 'Z300', '3']) == 0 and Q.main(['vzyat', '--kto', 'a8', '--napr', '3']) == 0
    capsys.readouterr()
    assert Q.main(['zastoyalis', '--min', '0']) == 0 and 'Z300' in capsys.readouterr().out
    assert Q.main(['osvobodit', 'Z300', '--kto', 'c2', 'окно упало']) == 0 and Q.main(['osvobodit', 'Z300', '--kto', 'c2']) == 4
    assert Q.main(['vzyat', '--kto', 'a9', '--napr', '3']) == 0


def test_oshibka_bazy_ne_traceback_a_ponyatnaya_stroka_kod_6(monkeypatch, capsys):
    import sqlite3

    def boom(put=None):
        raise sqlite3.OperationalError('database is locked')

    monkeypatch.setattr(Q, 'otkryt', boom)
    assert Q.main(['spisok']) == 6
    out = capsys.readouterr().out
    assert 'база очереди недоступна' in out and 'database is locked' in out and 'Traceback' not in out


def test_okno_bez_vedushchego_ne_vypadaet_iz_mer_i_staraya_baza_poluchaet_pole_vozvrata(tmp_path):
    c = Q.otkryt()
    Q.zapisat_snimki(c, [dict(mashina='algor', okno='w:a4', vid='prostoj', minuty=20, napravlenie=None), dict(mashina='algor', okno='w:a5', vid='zanyat', minuty=None, napravlenie='5')], teper=1_000_000)
    assert Q.metriki(c, 0, teper=1_000_100)['snimkov'] == 1
    sp = Q.metriki_stroki(c, chas=1, teper=1_000_100)
    assert len(sp) == 8 and sp[-1].startswith('без ведущего: рабочие в работе 0 %') and 'самый долгий 20' in sp[-1]
    import sqlite3
    p = str(tmp_path / 'staraya.sqlite')
    s = sqlite3.connect(p)
    s.executescript(Q.SCHEMA.replace(', vozvrat TEXT', ''))
    s.close()
    c2 = Q.otkryt(p)
    assert 'vozvrat' in {r[1] for r in c2.execute('PRAGMA table_info(zadachi)')}


# ───────────── 3-й проход r14: очередь ─────────────
def test_zastoyalis_pokazyvaet_i_zadachu_s_pometkoj_zhdu_upavshee_okno_na_zhdu_fon(capsys):
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3, teper=1000)
    Q.vzyat(c, 'a8', napr=3, teper=1010)
    Q.zhdet(c, 'Z300', 'a8', 'фон до 23:00', teper=1020)
    z = Q.zastoyalis(c, minut=60, teper=1020 + 600 * 60)
    assert z[0]['z'] == 'Z300' and z[0]['zhdet'] == 'фон до 23:00' and z[0]['minut'] == 600
    assert Q.zastoyalis(c, minut=60, teper=1020 + 30 * 60) == []
    assert Q.main(['zastoyalis', '--min', '0']) == 0 and 'жду: фон до 23:00' in capsys.readouterr().out


def test_imya_okna_odnim_vidom_A3_work_remlab_a3(capsys):
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3)
    Q.dobavit(c, 'Z301', 3)
    assert Q.vzyat(c, 'A3', napr=3)['ispolnitel'] == 'a3'
    with pytest.raises(Q.OcheredError):      # «сначала сдай первую» не обходится другим написанием
        Q.vzyat(c, 'work:remlab-a3', napr=3)
    Q.sdat(c, 'Z300', 'remlab-a3', 'готово')
    with pytest.raises(Q.OcheredError):      # самоприёмка другим написанием
        Q.prinyat(c, 'Z300', 'WORK:remlab-a3')
    Q.prinyat(c, 'Z300', 'c1')
    assert Q.kto_norm(' Work:Remlab-C2 ') == 'c2' and Q.kto_norm('a10') == 'a10' and Q.kto_norm(None) == ''


def test_sdacha_byvshego_ispolnitelya_posle_osvobodit_ne_propadaet():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 3)
    Q.vzyat(c, 'a5', napr=3)
    Q.osvobodit(c, 'Z300', 'c2', 'окно молчит')
    Q.sdat(c, 'Z300', 'a5', 'ветка r5/z300 SHA abc')      # окно вернулось и доделало, задачу никто не взял
    r = Q.spisok(c)[0]
    assert r['sost'] == 'na_priemke' and r['ispolnitel'] == 'a5' and r['rezultat'] == 'ветка r5/z300 SHA abc'
    Q.vernut(c, 'Z300', 'c1', 'доделай')
    Q.vzyat(c, 'a6', napr=3, teper=int(time.time()) + (Q.VOZVRAT_AVTORU_MIN + 1) * 60)
    Q.osvobodit(c, 'Z300', 'c2')
    Q.vzyat(c, 'a7', napr=3)      # теперь взял другой — старый a6 сдать не может
    with pytest.raises(Q.OcheredError):
        Q.sdat(c, 'Z300', 'a6', 'поздно')
    c2 = Q.otkryt()
    Q.dobavit(c2, 'Z400', 3)
    with pytest.raises(Q.OcheredError):      # чужой на свежей готовой задаче — нельзя
        Q.sdat(c2, 'Z400', 'a9', 'не моя')


def test_migraciya_dvumya_processami_duplicate_column_ne_oshibka(tmp_path, monkeypatch):
    import sqlite3
    p = str(tmp_path / 'b.sqlite')
    Q.otkryt(p).close()      # столбец vozvrat уже есть: «другой процесс» успел добавить
    real_connect = sqlite3.connect

    class Gonka(sqlite3.Connection):
        def execute(self, sql, *a):
            if sql.startswith('PRAGMA table_info'):
                return super().execute('SELECT 1 WHERE 0')      # наш процесс этого ещё не видит
            return super().execute(sql, *a)

    monkeypatch.setattr(Q.sqlite3, 'connect', lambda *a, **k: real_connect(*a, factory=Gonka, **k))
    c = Q.otkryt(p)      # ALTER даст duplicate column — это не сбой
    assert c is not None


def test_oshibka_puti_bazy_oserror_tozhe_stroka_kod_6(monkeypatch, capsys):
    monkeypatch.setattr(Q, 'otkryt', lambda put=None: (_ for _ in ()).throw(FileNotFoundError('нет каталога')))
    assert Q.main(['spisok']) == 6 and 'база очереди недоступна' in capsys.readouterr().out


def test_zavisshij_hook_schitaetsya_ustranimym_prostoem_v_merah():
    c = Q.otkryt()
    Q.zapisat_snimki(c, [dict(mashina='algor', okno='w:a10', vid='hook', minuty=34, napravlenie='4')], teper=1_000_000)
    r = Q.metriki(c, 4, teper=1_000_100)
    assert r['samyj_dlinnyj_prostoj'] == 34 and r['dolya_raboty'] == 0
