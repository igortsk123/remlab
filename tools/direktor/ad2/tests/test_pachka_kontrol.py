"""Z180-pachka-p4: контроль задержек пачек (tools/direktor/ad2/pachka_kontrol.py). Только tmp-база; настоящая очередь не трогается.

  bash ~/remlab-logs/na-azure pytest tools/direktor/ad2/tests/test_pachka_kontrol.py -q"""
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
import ochered_rabochih as Q  # noqa: E402
import pachka_kontrol as K  # noqa: E402

BASE = 1798761600      # 2027-01-01 00:00:00 UTC (Лондон зимой = UTC)
MIN = 60
PACHKI_SCHEMA = '''
CREATE TABLE IF NOT EXISTS pachki (
  id INTEGER PRIMARY KEY AUTOINCREMENT, napr INTEGER NOT NULL, sost TEXT NOT NULL DEFAULT 'sobiraetsya', sozd_t INTEGER NOT NULL, izm_t INTEGER NOT NULL,
  prichina TEXT, srochno INTEGER NOT NULL DEFAULT 0, main_sha TEXT);
CREATE TABLE IF NOT EXISTS pachka_z (
  pachka INTEGER NOT NULL, z TEXT NOT NULL, sha TEXT NOT NULL, poryadok INTEGER NOT NULL, aktivna INTEGER NOT NULL DEFAULT 1);
'''


@pytest.fixture
def c(tmp_path):
    con = sqlite3.connect(str(tmp_path / 'o.sqlite'), isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA synchronous=OFF')      # на диске cpu1 fsync дорог; данные одноразовые
    con.execute('PRAGMA journal_mode=MEMORY')
    con.executescript(Q.SCHEMA)
    con.executescript(PACHKI_SCHEMA)
    return con


def zad(c, z, napr=4, sdana=0, pass_t=10, itog='PASS', versiya_sdvig=0):
    """Задача с ОДНОЙ сдачей и закрытой проверкой приёмки; время — минуты от BASE."""
    c.execute('INSERT OR IGNORE INTO zadachi (z, napr, prioritet, sost, tekst, sozd_t) VALUES (?,?,5,?,?,?)', (z, napr, 'na_priemke', 'КОД', BASE))
    sid = c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (BASE + sdana * MIN, z, napr, 'r1', 'sdana', 'сдана')).lastrowid
    c.execute("INSERT INTO priemka_proverka (z, versiya, proveryayushchij, vzyata_t, priznak_t, status, zakryta_t, verdikt) VALUES (?,?,?,?,?,?,?,?)",
              (z, sid + versiya_sdvig, 'p2', BASE + pass_t * MIN - 60, BASE + pass_t * MIN, 'zakryta', BASE + pass_t * MIN, json.dumps({'itog': itog, 'sha': 'abc1234'})))
    return sid


def pachka(c, zs, napr=4, sost='proveryaetsya', sozd=12, izm=15):
    n = c.execute('INSERT INTO pachki (napr, sost, sozd_t, izm_t) VALUES (?,?,?,?)', (napr, sost, BASE + sozd * MIN, BASE + izm * MIN)).lastrowid
    for i, z in enumerate(zs):
        c.execute('INSERT INTO pachka_z (pachka, z, sha, poryadok, aktivna) VALUES (?,?,?,?,?)', (n, z, 'deadbeef', i, 0 if sost in ('v_main', 'zakryta') else 1))
    return n


def kak(c, z, teper_min, **kw):
    return {r['z']: r for r in K.hronologiya(c, BASE + teper_min * MIN, **kw)}[z]


# ---------- где задача сейчас и сколько ждёт ----------

def test_pass_bez_pachki_zhdet_sborki(c):
    zad(c, 'Z1', sdana=0, pass_t=10)
    r = kak(c, 'Z1', 40)
    assert r['etap'] == 'pass' and r['pachka'] is None and r['na_etape_min'] == 30 and r['pass_min'] == 30
    assert 'не собрана' in r['prichina'] and r['dolgo'] is False and r['v_main'] is False
    assert r['t']['sdana'] == BASE and r['t']['pass'] == BASE + 10 * MIN and r['t']['sobrana'] is None


def test_porog_60_minut_imenno_bolshe_shestidesyati(c):
    zad(c, 'Z1', pass_t=10)
    assert kak(c, 'Z1', 70)['dolgo'] is False      # ровно 60 мин — ещё норма
    assert kak(c, 'Z1', 71)['dolgo'] is True       # 61 — задержка
    assert K.POROG_MIN == 60


def test_pachka_v_proverke_etap_sobrana_vremya_perehoda(c):
    zad(c, 'Z1', pass_t=10)
    n = pachka(c, ['Z1'], sost='proveryaetsya', sozd=12, izm=15)
    r = kak(c, 'Z1', 30)
    assert r['etap'] == 'sobrana' and r['pachka'] == n and r['sost_pachki'] == 'proveryaetsya'
    assert r['t']['sobrana'] == BASE + 15 * MIN and r['na_etape_min'] == 15 and 'проверка' in r['prichina']


@pytest.mark.parametrize('sost,etap,slovo', [('odobrena', 'proverena', 'передачи c1'), ('u_c1', 'u_c1', 'влива')])
def test_drugie_sostoyaniya_pachki(c, sost, etap, slovo):
    zad(c, 'Z1', pass_t=10)
    pachka(c, ['Z1'], sost=sost, sozd=12, izm=40)
    r = kak(c, 'Z1', 50)
    assert r['etap'] == etap and r['na_etape_min'] == 10 and slovo in r['prichina']


def test_pachka_sobiraetsya_etapa_eshche_net(c):
    zad(c, 'Z1', pass_t=10)
    pachka(c, ['Z1'], sost='sobiraetsya', sozd=12, izm=12)
    r = kak(c, 'Z1', 30)
    assert r['etap'] == 'pass' and 'собирается' in r['prichina']


def test_v_main_vremya_ostanavlivaetsya(c):
    zad(c, 'Z1', pass_t=10)
    pachka(c, ['Z1'], sost='v_main', sozd=12, izm=50)      # PASS → main 40 мин
    r1, r2 = kak(c, 'Z1', 60), kak(c, 'Z1', 600)
    assert r1['v_main'] and r1['etap'] == 'v_main' and r1['pass_min'] == 40 and r2['pass_min'] == 40 and r2['dolgo'] is False and r2['prichina'] == ''


def test_zakryta_tozhe_v_main(c):
    zad(c, 'Z1', pass_t=10)
    pachka(c, ['Z1'], sost='zakryta', sozd=12, izm=100)      # PASS → main 90 мин: дольше порога, но влита — задержкой уже не считается
    r = kak(c, 'Z1', 600)
    assert r['v_main'] and r['pass_min'] == 90 and r['dolgo'] is False
    assert K.preduprezhdeniya([r]) == []


def test_poslednyaya_pachka_zadachi(c):
    zad(c, 'Z1', pass_t=10)
    pachka(c, ['Z1'], sost='zakryta', sozd=12, izm=20)
    n2 = pachka(c, ['Z1'], sost='odobrena', sozd=30, izm=35)      # состав менялся, новая пачка
    assert kak(c, 'Z1', 40)['pachka'] == n2


# ---------- какие задачи в контроле ----------

def test_tolko_PASS_po_tekushchej_versii(c):
    zad(c, 'Z1', pass_t=10)
    zad(c, 'Z2', pass_t=10, itog='CHANGES')
    zad(c, 'Z3', pass_t=10, versiya_sdvig=-1)      # вердикт про старую сдачу
    assert [r['z'] for r in K.hronologiya(c, BASE + 20 * MIN)] == ['Z1']


def test_bez_tablic_ne_padaet(tmp_path):
    con = sqlite3.connect(str(tmp_path / 'pusto.sqlite'), isolation_level=None)
    con.row_factory = sqlite3.Row
    assert K.hronologiya(con, BASE) == []
    s = K.svodka(con, BASE)
    assert s['pachek'] == 0 and s['odobrennyh'] == 0 and s['delenij'] == 0
    assert K.sinhronizirovat(con) == 0


def test_filtr_po_napravleniyu(c):
    zad(c, 'Z1', napr=3, pass_t=5)
    zad(c, 'Z2', napr=4, pass_t=5)
    assert [r['z'] for r in K.hronologiya(c, BASE + 10 * MIN, napr=3)] == ['Z1']
    assert [r['z'] for r in K.hronologiya(c, BASE + 10 * MIN, napr='4')] == ['Z2']


def test_poryadok_dolgie_pervymi_potom_starshie(c):
    zad(c, 'Z1', pass_t=50)      # на 80-й минуте: 30 мин
    zad(c, 'Z2', pass_t=10)      # 70 мин — долго
    zad(c, 'Z3', pass_t=0)       # 80 мин — долго и старше
    zad(c, 'Z4', pass_t=5)
    pachka(c, ['Z4'], sost='v_main', sozd=6, izm=30)
    assert [r['z'] for r in K.hronologiya(c, BASE + 80 * MIN)] == ['Z3', 'Z2', 'Z1', 'Z4']


# ---------- журнал этапов ----------

def test_sinhronizirovat_pishet_i_povtor_nichego_ne_menyaet(c):
    zad(c, 'Z1')
    n = pachka(c, ['Z1'], sost='proveryaetsya', sozd=12, izm=15)
    assert K.sinhronizirovat(c) == 2      # sobiraetsya (sozd_t) + proveryaetsya (izm_t)
    assert K.sinhronizirovat(c) == 0
    zapisi = [(r['vid'], r['t']) for r in c.execute('SELECT vid, t FROM pachka_etapy WHERE pachka=? ORDER BY id', (n,))]
    assert zapisi == [('sobiraetsya', BASE + 12 * MIN), ('proveryaetsya', BASE + 15 * MIN)]


def test_zhurnal_sohranyaet_vremya_kazhdogo_etapa(c):
    zad(c, 'Z1', pass_t=10)
    n = pachka(c, ['Z1'], sost='proveryaetsya', sozd=12, izm=15)
    K.sinhronizirovat(c)
    c.execute("UPDATE pachki SET sost='odobrena', izm_t=? WHERE id=?", (BASE + 35 * MIN, n))      # p1 перезаписывает izm_t — прежнее время только в журнале
    K.sinhronizirovat(c)
    c.execute("UPDATE pachki SET sost='u_c1', izm_t=? WHERE id=?", (BASE + 42 * MIN, n))
    K.sinhronizirovat(c)
    r = kak(c, 'Z1', 50)
    assert [r['t'][e] for e in ('sobrana', 'proverena', 'u_c1')] == [BASE + 15 * MIN, BASE + 35 * MIN, BASE + 42 * MIN]
    assert r['etap'] == 'u_c1' and r['na_etape_min'] == 8


def test_povtornaya_proverka_pachki_schitaetsya_a_vremya_poslednee(c):
    zad(c, 'Z1', pass_t=10)
    n = pachka(c, ['Z1'], sost='proveryaetsya', sozd=12, izm=15)
    K.sinhronizirovat(c)
    c.execute("UPDATE pachki SET sost='odobrena', izm_t=? WHERE id=?", (BASE + 25 * MIN, n))
    K.sinhronizirovat(c)
    c.execute("UPDATE pachki SET sost='proveryaetsya', izm_t=? WHERE id=?", (BASE + 30 * MIN, n))      # состав сменился — одобрение снято
    K.sinhronizirovat(c)
    assert K.svodka(c, BASE + 40 * MIN)['povtornyh_proverok_pachek'] == 1
    r = kak(c, 'Z1', 40)
    assert r['t']['sobrana'] == BASE + 30 * MIN and r['t']['proverena'] is None and r['etap'] == 'sobrana'      # прежняя «проверена» после новой проверки не считается


def test_zapisat_sobytie_proverki_vhoda(c):
    n = pachka(c, ['Z1'])
    with pytest.raises(K.KontrolError, match='нет'):
        K.zapisat_sobytie(c, 99, 'delenie')
    with pytest.raises(K.KontrolError, match='вид'):
        K.zapisat_sobytie(c, n, 'prochee')
    K.zapisat_sobytie(c, n, 'delenie', 'упала при проверке', teper=BASE)
    assert tuple(c.execute("SELECT vid, prichina, t FROM pachka_etapy WHERE pachka=?", (n,)).fetchone()) == ('delenie', 'упала при проверке', BASE)


def test_prichina_ozhidaniya_iz_zhurnala_pobezhdaet_poslednyaya(c):
    zad(c, 'Z1', pass_t=10)
    n = pachka(c, ['Z1'], sost='odobrena', sozd=12, izm=20)
    K.zapisat_sobytie(c, n, 'zhdet', 'c1 занят срочной пачкой', teper=BASE + 21 * MIN)
    K.zapisat_sobytie(c, n, 'zhdet', 'c1 ждёт CI', teper=BASE + 25 * MIN)
    assert kak(c, 'Z1', 30)['prichina'] == 'c1 ждёт CI'


# ---------- отмена пачки: «закрыта» без влива — в main не попала (CHANGES p9, r13 №1 01:25) ----------

def otmenit(c, n, prichina='не прошла проверку', izm=40):
    """Как pachka_uchet.otmenit: состояние zakryta + причина, Z свободны (aktivna=0), влива нет."""
    c.execute("UPDATE pachki SET sost='zakryta', prichina=?, izm_t=? WHERE id=?", (prichina, BASE + izm * MIN, n))
    c.execute('UPDATE pachka_z SET aktivna=0 WHERE pachka=?', (n,))


def test_otmenennaya_pachka_ne_schitaetsya_vlitoj_i_zaderzhka_govorit(c):
    zad(c, 'Z1', pass_t=10)
    n = pachka(c, ['Z1'], sost='proveryaetsya', sozd=12, izm=15)
    K.sinhronizirovat(c)
    otmenit(c, n)
    K.sinhronizirovat(c)      # журнал получил «zakryta» — этапом «в main» это быть не должно
    r = kak(c, 'Z1', 100)
    assert r['v_main'] is False and r['pachka'] is None and r['etap'] == 'pass' and r['t']['v_main'] is None and r['t']['sobrana'] is None
    assert r['dolgo'] is True and r['pass_min'] == 90 and r['otmenena_pachka'] == n
    assert 'отменена' in r['prichina'] and 'не прошла проверку' in r['prichina'] and 'новой пачки' in r['prichina'] and f'№{n}' in r['prichina']
    pred = K.preduprezhdeniya(K.hronologiya(c, BASE + 100 * MIN))
    assert len(pred) == 1 and pred[0].startswith('⚠ Z1 ') and 'отменена' in pred[0]


def test_otmena_v_svodke_otdelno_i_ne_v_main(c):
    zad(c, 'Z1', pass_t=10)
    zad(c, 'Z2', pass_t=10)
    n = pachka(c, ['Z1'], sost='proveryaetsya')
    otmenit(c, n)
    pachka(c, ['Z2'], sost='v_main', izm=30)
    s = K.svodka(c, BASE + 100 * MIN)
    assert s['otmeneno'] == 1 and s['v_main'] == 1 and s['dolgo'] == ['Z1'] and s['pachek'] == 2
    assert ', отменено пачек 1;' in K.stroka_direktoru(s)
    s0 = K.svodka(c, BASE + 100 * MIN, napr=9)
    assert s0['otmeneno'] == 0 and 'отменено' not in K.stroka_direktoru(s0)


def test_posle_otmeny_zadacha_v_novoj_pachke(c):
    zad(c, 'Z1', pass_t=10)
    n1 = pachka(c, ['Z1'], sost='proveryaetsya', sozd=12, izm=15)
    otmenit(c, n1, izm=30)
    n2 = pachka(c, ['Z1'], sost='odobrena', sozd=35, izm=50)
    r = kak(c, 'Z1', 60)
    assert r['pachka'] == n2 and r['otmenena_pachka'] is None and r['etap'] == 'proverena' and 'отменена' not in r['prichina']


def test_otmena_posle_novoj_pachki_tozhe_ne_v_main(c):
    zad(c, 'Z1', pass_t=10)
    n1 = pachka(c, ['Z1'], sost='v_main', sozd=12, izm=20)      # была влита, потом Z ушла ещё в одну пачку, и ту отменили
    n2 = pachka(c, ['Z1'], sost='proveryaetsya', sozd=30, izm=31)
    otmenit(c, n2, izm=40)
    r = kak(c, 'Z1', 100)
    assert r['pachka'] == n1 and r['v_main'] is True and r['otmenena_pachka'] is None


def test_zakryta_posle_vliva_s_vliv_t_i_prichinoj_vsyo_ravno_v_main(c):
    c.execute('ALTER TABLE pachki ADD COLUMN vliv_t INTEGER')      # столбец добавляет pachka_uchet (p3)
    zad(c, 'Z1', pass_t=10)
    n = pachka(c, ['Z1'], sost='zakryta', sozd=12, izm=100)
    c.execute("UPDATE pachki SET prichina='служебная пометка', vliv_t=? WHERE id=?", (BASE + 50 * MIN, n))
    r = kak(c, 'Z1', 300)
    assert r['v_main'] is True and r['t']['v_main'] == BASE + 50 * MIN and r['pass_min'] == 40 and r['otmenena_pachka'] is None


def test_zakryta_s_zapisyu_v_main_v_zhurnale_tozhe_v_main(c):
    zad(c, 'Z1', pass_t=10)
    n = pachka(c, ['Z1'], sost='zakryta', sozd=12, izm=100)
    c.execute("UPDATE pachki SET prichina='закрыта вручную' WHERE id=?", (n,))
    K.migraciya(c)
    c.execute("INSERT INTO pachka_etapy (pachka, vid, t) VALUES (?,?,?)", (n, 'v_main', BASE + 45 * MIN))
    r = kak(c, 'Z1', 300)
    assert r['v_main'] is True and r['t']['v_main'] == BASE + 45 * MIN and r['pass_min'] == 35


def test_zakryta_posle_vliva_vremya_vliva_iz_zhurnala_a_ne_zakrytiya(c):
    zad(c, 'Z1', pass_t=10)
    n = pachka(c, ['Z1'], sost='u_c1', sozd=12, izm=40)
    K.sinhronizirovat(c)
    c.execute("UPDATE pachki SET sost='v_main', izm_t=? WHERE id=?", (BASE + 50 * MIN, n))
    K.sinhronizirovat(c)
    c.execute("UPDATE pachki SET sost='zakryta', izm_t=? WHERE id=?", (BASE + 120 * MIN, n))      # закрыта позже, prichina пуста
    K.sinhronizirovat(c)
    r = kak(c, 'Z1', 300)
    assert r['v_main'] is True and r['t']['v_main'] == BASE + 50 * MIN and r['pass_min'] == 40 and K.svodka(c, BASE + 300 * MIN)['otmeneno'] == 0


# ---------- предупреждения ----------

def test_preduprezhdenie_tolko_dlya_dolgih_ne_v_main(c):
    zad(c, 'Z1', pass_t=0)
    zad(c, 'Z2', pass_t=50)
    zad(c, 'Z3', pass_t=0)
    pachka(c, ['Z3'], sost='v_main', sozd=5, izm=100)
    pred = K.preduprezhdeniya(K.hronologiya(c, BASE + 75 * MIN))
    assert len(pred) == 1 and pred[0].startswith('⚠ Z1 ') and '75 мин' in pred[0] and 'до 60 мин' in pred[0] and '«PASS»' in pred[0] and 'не собрана' in pred[0]
    assert K.preduprezhdeniya(K.hronologiya(c, BASE + 60 * MIN)) == []


# ---------- свод и строка директору ----------

def test_svodka_chisla(c):
    for i, (z, n) in enumerate([('Z1', 3), ('Z2', 3), ('Z3', 3), ('Z4', 4), ('Z5', 4), ('Z6', 4), ('Z7', 4)]):
        zad(c, z, napr=n, pass_t=1 + i)
    a = pachka(c, ['Z1', 'Z2'], napr=3, sost='v_main', sozd=10, izm=30)
    b = pachka(c, ['Z3'], napr=3, sost='u_c1', sozd=11, izm=31)
    d = pachka(c, ['Z4', 'Z5', 'Z6', 'Z7'], napr=4, sost='proveryaetsya', sozd=12, izm=32)
    K.zapisat_sobytie(c, d, 'delenie', '', teper=BASE + 33 * MIN)
    K.zapisat_sobytie(c, d, 'delenie', '', teper=BASE + 34 * MIN)
    K.zapisat_sobytie(c, b, 'konflikt', 'Z3 против Z9', teper=BASE + 35 * MIN)
    K.zapisat_sobytie(c, a, 'zhdet', 'не считается ни делением, ни конфликтом', teper=BASE + 36 * MIN)
    c.execute("INSERT INTO priemka_proverka (z, versiya, proveryayushchij, vzyata_t, priznak_t, status, zakryta_t, verdikt) VALUES ('Z1', -5, 'p9', 1, 1, 'zakryta', 2, '{}')")
    s = K.svodka(c, BASE + 40 * MIN)
    assert s['pachek'] == 3 and s['po_napr'] == {3: 2, 4: 1} and s['po_sost'] == {'v_main': 1, 'u_c1': 1, 'proveryaetsya': 1}
    assert s['zadach_na_pachku'] == dict(min=1, mediana=2, max=4)
    assert s['delenij'] == 2 and s['konfliktov'] == 1 and s['povtornyh_proverok_zadach'] == 1
    assert s['odobrennyh'] == 7 and s['v_main'] == 2
    s3 = K.svodka(c, BASE + 40 * MIN, napr=3)
    assert s3['pachek'] == 2 and s3['odobrennyh'] == 3 and s3['delenij'] == 0 and s3['konfliktov'] == 1


def test_intervaly_po_vlitym(c):
    for z, p, sb, pr, u, vm in [('Z1', 10, 20, 30, 40, 60), ('Z2', 10, 25, 35, 55, 100), ('Z3', 10, 22, 40, 60, 200)]:
        zad(c, z, sdana=0, pass_t=p)
        n = pachka(c, [z], sost='v_main', sozd=sb - 1, izm=vm)
        K.migraciya(c)
        for vid, t in [('sobiraetsya', sb - 1), ('proveryaetsya', sb), ('odobrena', pr), ('u_c1', u), ('v_main', vm)]:
            c.execute('INSERT INTO pachka_etapy (pachka, vid, t) VALUES (?,?,?)', (n, vid, BASE + t * MIN))
    iv = K.intervaly(K.hronologiya(c, BASE + 300 * MIN))
    assert iv['PASS → в main'] == dict(n=3, mediana=90.0, max=190.0)      # 50, 90, 190 (среднее было бы 110)
    assert iv['PASS → пачка собрана'] == dict(n=3, mediana=12.0, max=15.0)      # 10, 12, 15
    assert iv['у c1 → в main'] == dict(n=3, mediana=45.0, max=140.0)      # 20, 45, 140
    assert iv['сдана → PASS'] == dict(n=3, mediana=10.0, max=10.0)


@pytest.mark.parametrize('epoch,hm', [(BASE + 50 * MIN, '00:50'), (1814443200, '13:00')])      # 2027-01-01 00:50 UTC = 00:50; 2027-07-01 12:00 UTC = 13:00 (BST)
def test_stroka_vremya_po_londonu(c, epoch, hm):
    assert K.stroka_direktoru(K.svodka(c, epoch)).startswith(f'пачек к {hm}: 0 (нет)')


def test_stroka_direktoru_polnaya_i_zaderzhki(c):
    zad(c, 'Z1', napr=3, pass_t=0)
    zad(c, 'Z2', napr=3, pass_t=30)
    pachka(c, ['Z2'], napr=3, sost='v_main', sozd=31, izm=40)
    zad(c, 'Z3', napr=4, pass_t=75)
    pachka(c, ['Z3'], napr=4, sost='odobrena', sozd=76, izm=78)
    s = K.svodka(c, BASE + 90 * MIN)
    st = K.stroka_direktoru(s)
    assert st.startswith('пачек к 01:30: 2 (напр.3: 1, напр.4: 1);') and 'одобрено задач 3, в main 1' in st and 'задач на пачку 1 (от 1 до 1)' in st
    assert 'делений 0, конфликтов 0, повторных проверок пачек 0' in st and st.endswith('ждут влива > 60 мин: 1 (Z1)')
    s2 = K.svodka(c, BASE + 40 * MIN)
    assert K.stroka_direktoru(s2).endswith('дольше 60 мин без влива никого')


# ---------- командная строка ----------

def baza(tmp_path, zadachi_min):
    p = tmp_path / 'cli.sqlite'
    con = sqlite3.connect(str(p), isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA synchronous=OFF')
    con.execute('PRAGMA journal_mode=MEMORY')
    con.executescript(Q.SCHEMA)
    con.executescript(PACHKI_SCHEMA)
    for z, m in zadachi_min:
        zad(con, z, pass_t=m)
    con.close()
    return str(p)


def test_cli_kontrol_bez_zaderzhek_kod_0_s_zaderzhkoj_1(tmp_path):
    vyvod = []
    p = baza(tmp_path, [('Z1', 0)])
    now = BASE + 30 * MIN
    assert K.main(['kontrol', '--db', p, '--now', str(now)], pech=vyvod.append) == 0
    assert vyvod[0].startswith('пачек к 00:30:') and not any('⚠' in s for s in vyvod)
    vyvod.clear()
    assert K.main(['kontrol', '--db', p, '--now', str(BASE + 90 * MIN)], pech=vyvod.append) == 1
    assert any(s.startswith('⚠ Z1 ') for s in vyvod)


def test_cli_json_razbiraetsya(tmp_path):
    vyvod = []
    p = baza(tmp_path, [('Z1', 0)])
    K.main(['kontrol', '--db', p, '--now', str(BASE + 90 * MIN), '--json'], pech=vyvod.append)
    d = json.loads(vyvod[0])
    assert d['svodka']['dolgo'] == ['Z1'] and d['zadachi'][0]['z'] == 'Z1' and len(d['preduprezhdeniya']) == 1


def test_cli_bez_sinhr_tolko_chtenie_a_s_sinhr_pishet_tolko_zhurnal(tmp_path):
    p = baza(tmp_path, [('Z1', 0)])
    con = sqlite3.connect(p, isolation_level=None)
    pachka(con, ['Z1'], sost='proveryaetsya')
    do = {t: con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ('zadachi', 'sobytiya', 'priemka_proverka', 'pachki', 'pachka_z')}
    con.close()
    K.main(['kontrol', '--db', p, '--now', str(BASE + 30 * MIN), '--bez-sinhr'], pech=lambda s: None)
    con = sqlite3.connect(p, isolation_level=None)
    assert con.execute("SELECT 1 FROM sqlite_master WHERE name='pachka_etapy'").fetchone() is None      # журнал не создан
    con.close()
    K.main(['kontrol', '--db', p, '--now', str(BASE + 30 * MIN)], pech=lambda s: None)
    con = sqlite3.connect(p, isolation_level=None)
    assert con.execute('SELECT COUNT(*) FROM pachka_etapy').fetchone()[0] == 2
    posle = {t: con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in do}
    assert posle == do      # очередь и таблицы пачек не менялись


def test_cli_sobytie(tmp_path):
    vyvod = []
    p = baza(tmp_path, [('Z1', 0)])
    con = sqlite3.connect(p, isolation_level=None)
    n = pachka(con, ['Z1'])
    con.close()
    assert K.main(['sobytie', str(n), 'konflikt', '--prichina', 'общие файлы', '--db', p], pech=vyvod.append) == 0
    assert 'записано «konflikt»' in vyvod[0]
    assert K.main(['sobytie', '77', 'delenie', '--db', p], pech=vyvod.append) == 4 and vyvod[-1].startswith('❗')
    con = sqlite3.connect(p, isolation_level=None)
    assert con.execute("SELECT COUNT(*) FROM pachka_etapy WHERE vid='konflikt'").fetchone()[0] == 1
