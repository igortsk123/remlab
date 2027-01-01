"""Z180-ochered-s48 (c7; r13 31.12): задача, освобождённая с причиной «жду …» (слово владельца, вход на стенд, счёт, ветка), НЕ уходит следующему окну: ВЫДАЧА-ПАУЗА — пул/vzyat/vzyat_z её не берут
(и прежнее окно тоже), в журнале отсева «ждёт: причина»; снимает razbudit (ведущий направления или директор) либо срок «до ЧЧ:ММ» из причины. Настоящая очередь (SQLite во временной папке) + настоящий пул."""
import datetime as _dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731


def _t(chas, minuta):
    return _dt.datetime(2026, 12, 31, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    monkeypatch.setattr(Q, 'vedushchie_okna', lambda: {'c1', 'r13'})      # ведущие — из подставного списка, не из живого sessii.tsv
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'napr.txt').write_text('3\n', encoding='utf-8')
    return tmp_path


def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def obh(stroki, teper=None):
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zp = lambda m, k, v='': 0  # noqa: E731
    return VP.vydacha_pula_obhoda(stroki, VED7, {}, HOD_TIHIJ, zp, zv, {}, teper or _t(3, 40), suho=False)


def sost(c, z):
    return c.execute('SELECT sost, ispolnitel FROM zadachi WHERE z=?', (z,)).fetchone()


def osvobozhdennaya(c, prichina, zhdet=False, z='Z400'):
    Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=f'задача {z}')
    assert Q.vzyat(c, 'a1', napr=3)['z'] == z
    Q.osvobodit(c, z, 'c1', prichina, zhdet=zhdet)


# ---- пауза ставится -----------------------------------------------------------------------------------------------------------------------------------------------------

def test_osvobodit_s_zhdu_stavit_pauzu_i_nikto_ne_beryot():
    c = Q.otkryt()
    osvobozhdennaya(c, 'жду: слово владельца ❓548')
    r = c.execute("SELECT * FROM zadachi WHERE z='Z400'").fetchone()
    assert r['sost'] == 'gotova'
    assert Q.pauza_prichina(c, r) == 'слово владельца ❓548'
    assert Q.zhdet_srok(c, r) == 'пауза: слово владельца ❓548'
    assert Q.vzyat(c, 'a2', napr=3) is None      # другое окно — нет
    assert Q.vzyat(c, 'a1', napr=3) is None      # прежнее окно — тоже нет
    assert Q.vzyat_z(c, 'a2', 'Z400') is None      # и по имени
    assert sost(c, 'Z400')['sost'] == 'gotova'
    assert [x for x in Q.zadachi_zhdut_srok(c)] == [('Z400', 3, 'пауза: слово владельца ❓548')]


def test_obychnoe_osvobozhdenie_bez_zhdu_bez_pauzy():
    c = Q.otkryt()
    osvobozhdennaya(c, 'окно упало')
    r = c.execute("SELECT * FROM zadachi WHERE z='Z400'").fetchone()
    assert Q.pauza_prichina(c, r) is None and Q.zhdet_srok(c, r) is None
    assert Q.vzyat(c, 'a2', napr=3)['z'] == 'Z400'      # как раньше: следующее окно берёт


def test_zhdu_ne_v_nachale_prichiny_ne_pauza():
    c = Q.otkryt()
    osvobozhdennaya(c, 'окно упало, жду нового окна')
    assert Q.pauza_prichina(c, c.execute("SELECT * FROM zadachi WHERE z='Z400'").fetchone()) is None


def test_flag_zhdet_dobavlyaet_zhdu_i_trebuet_prichinu():
    c = Q.otkryt()
    osvobozhdennaya(c, 'нет входа админа на стенд', zhdet=True)
    ev = c.execute("SELECT tekst FROM sobytiya WHERE z='Z400' AND dejstvie='osvobozhdena'").fetchone()['tekst']
    assert ev == 'была у a1; жду: нет входа админа на стенд'
    assert Q.zhdet_srok(c, c.execute("SELECT * FROM zadachi WHERE z='Z400'").fetchone()) == 'пауза: нет входа админа на стенд'
    Q.dobavit(c, 'Z401', 3, kto='c2', prioritet=5, tekst='ещё')
    Q.vzyat(c, 'a3', napr=3)
    with pytest.raises(Q.OcheredError, match='причина обязательна'):
        Q.osvobodit(c, 'Z401', 'c1', '', zhdet=True)
    assert sost(c, 'Z401')['sost'] == 'vzyata'      # отказ — задача не тронута


# ---- пул ----------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_pul_ne_vydayot_pauzu_ni_prezhnemu_ni_drugomu_i_pishet_zhdyot(mir):
    c = Q.otkryt()
    osvobozhdennaya(c, 'жду: нет входа админа')
    rows, osh = obh([okno_s(A(1)), okno_s(A(3))])
    assert osh is None and sost(c, 'Z400')['sost'] == 'gotova'
    tekst = '\n'.join(str(r['itog']) for r in rows)
    assert 'ждёт: нет входа админа: Z400' in tekst and 'ждёт срок' not in tekst


def test_posle_razbudit_pul_vydayot(mir):
    c = Q.otkryt()
    osvobozhdennaya(c, 'жду: слово владельца')
    obh([okno_s(A(3))])
    assert sost(c, 'Z400')['sost'] == 'gotova'
    Q.razbudit(c, 'Z400', 'c1', 'слово получено')
    obh([okno_s(A(3))])
    s = sost(c, 'Z400')
    assert s['sost'] == 'vzyata' and s['ispolnitel'] == 'a3'


# ---- срок и снятие -------------------------------------------------------------------------------------------------------------------------------------------------------

def test_srok_iz_prichiny_konchaet_pauzu_sam():
    c = Q.otkryt()
    Q.dobavit(c, 'Z400', 3, kto='c2', prioritet=5, tekst='т')
    Q.vzyat(c, 'a1', napr=3, teper=_t(3, 30))
    Q.osvobodit(c, 'Z400', 'c1', 'жду стенд до 04:10', teper=_t(3, 31))
    r = c.execute("SELECT * FROM zadachi WHERE z='Z400'").fetchone()
    assert Q.pauza_prichina(c, r, _t(3, 50)) == 'стенд до 04:10'
    assert Q.pauza_prichina(c, r, _t(4, 20)) is None      # срок прошёл — как обычно


def test_razbudit_tolko_vedushchij_ili_direktor_i_tolko_pri_pauze():
    c = Q.otkryt()
    osvobozhdennaya(c, 'жду: счёт')
    with pytest.raises(Q.OcheredError, match='ведущий направления или директор'):
        Q.razbudit(c, 'Z400', 'a5')      # окно-работник
    assert Q.pauza_prichina(c, c.execute("SELECT * FROM zadachi WHERE z='Z400'").fetchone()) == 'счёт'
    Q.razbudit(c, 'Z400', 'direktor')      # директор
    assert c.execute("SELECT dejstvie, kto FROM sobytiya WHERE z='Z400' ORDER BY id DESC LIMIT 1").fetchone()['dejstvie'] == 'razbudil'
    with pytest.raises(Q.OcheredError, match='выдача-паузы нет'):
        Q.razbudit(c, 'Z400', 'c1')      # уже снята
    Q.dobavit(c, 'Z402', 3, kto='c2', prioritet=5, tekst='т')
    with pytest.raises(Q.OcheredError, match='выдача-паузы нет'):
        Q.razbudit(c, 'Z402', 'c1')      # паузы не было


def test_razbudit_vedushchim_c1_i_prezhnij_ispolnitel_sohranyaetsya():
    c = Q.otkryt()
    osvobozhdennaya(c, 'жду: ветка')
    Q.razbudit(c, 'Z400', 'c1')
    assert Q._byvshij(c, 'Z400') == 'a1'      # снятие паузы «кто был» не стирает (поздняя сдача прежнего окна)
    assert Q.zhdet_srok(c, c.execute("SELECT * FROM zadachi WHERE z='Z400'").fetchone()) is None


def test_pauza_ne_pereezzhaet_na_vzyatuyu():
    c = Q.otkryt()
    osvobozhdennaya(c, 'жду: слово')
    Q.razbudit(c, 'Z400', 'r13')
    Q.vzyat(c, 'a2', napr=3)
    assert Q.pauza_prichina(c, c.execute("SELECT * FROM zadachi WHERE z='Z400'").fetchone()) is None


# ---- подписи и CLI -------------------------------------------------------------------------------------------------------------------------------------------------------

def test_ozhidanie_tekst():
    assert Q.ozhidanie_tekst('05:15') == 'ждёт срок 05:15'
    assert Q.ozhidanie_tekst('пауза: нет входа') == 'ждёт: нет входа'


def test_cli_osvobodit_zhdet_i_razbudit(capsys):
    c = Q.otkryt()
    Q.dobavit(c, 'Z400', 3, kto='c2', prioritet=5, tekst='т')
    Q.vzyat(c, 'a1', napr=3)
    assert Q.main(['osvobodit', 'Z400', '--kto', 'c1', '--zhdet', 'нет входа админа']) == 0
    out = capsys.readouterr().out
    assert 'НЕ выдаётся' in out and 'нет входа админа' in out and 'razbudit Z400' in out
    assert Q.main(['razbudit', 'Z400', '--kto', 'c1']) == 0
    assert 'пауза выдачи снята' in capsys.readouterr().out
    assert Q.vzyat(c, 'a2', napr=3)['z'] == 'Z400'


# ---- Z4333: пауза снимается кодом, когда названные Z приняты и других условий нет -----------------------------------------------------------------------------------------

def _prinyataya(c, z, okno):
    Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=f'зависимость {z}')
    assert Q.vzyat(c, okno, napr=3)['z'] == z
    Q.sdat(c, z, okno, 'готово')
    Q.prinyat(c, z, 'c1')


def _pauza(c, prichina, z='Z500', okno='a1'):
    Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=f'задача {z}')
    assert Q.vzyat(c, okno, napr=3)['z'] == z
    Q.osvobodit(c, z, 'c1', prichina)


def _pauza_s_zav(c, prichina, prinyaty=('Z501',), ne_prinyaty=(), snyaty=()):
    _pauza(c, prichina)
    for i, z in enumerate(prinyaty):
        _prinyataya(c, z, f'a{i + 2}')
    for z in ne_prinyaty:
        Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=f'зависимость {z}')
    for z in snyaty:
        Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=f'зависимость {z}')
        Q.snyat(c, z, 'c1', 'устарела')
    return c.execute("SELECT * FROM zadachi WHERE z='Z500'").fetchone()


def test_zavisimost_prinyata_budit_kodom_i_vydayotsya():
    c = Q.otkryt()
    r = _pauza_s_zav(c, 'жду: принятия Z501 (№1011), код не начат')
    assert Q.pauza_zavisimosti(c, r)['vid'] == 'budit'
    bud = Q.avto_razbudit(c)
    assert [b['z'] for b in bud] == ['Z500'] and bud[0]['zavisimosti'] == ['Z501']
    assert bud[0]['hod'].startswith('РАЗБУДИЛ Z500 (зависимости Z501 приняты)')
    ev = c.execute("SELECT kto, dejstvie, tekst FROM sobytiya WHERE z='Z500' ORDER BY id DESC LIMIT 1").fetchone()
    assert (ev['kto'], ev['dejstvie']) == (Q.KTO_AVTOBUD, Q.DEJSTVIE_RAZBUDIL) and 'Z501' in ev['tekst']
    assert Q.pauza_prichina(c, r) is None and Q.avto_razbudit(c) == []      # второй раз — нечего
    assert Q.vzyat(c, 'a9', napr=3)['z'] == 'Z500'


def test_odna_ne_prinyata_pauza_ostayotsya():
    c = Q.otkryt()
    r = _pauza_s_zav(c, 'жду: Z501 и Z502', ne_prinyaty=('Z502',))      # Z502 «gotova»
    d = Q.pauza_zavisimosti(c, r)
    assert d['vid'] == 'zhdet' and d['sost'] == {'Z501': 'prinyata', 'Z502': 'gotova'}
    assert Q.avto_razbudit(c) == [] and Q.pauza_prichina(c, r) == 'Z501 и Z502'
    assert Q.vzyat(c, 'a9', napr=3)['z'] == 'Z502'      # выдаётся зависимость, не сама Z500
    assert Q.pauza_mera(c) == (1, 0)


def test_zavisimost_snyata_pauza_i_stroka_vedushchemu():
    c = Q.otkryt()
    r = _pauza_s_zav(c, 'жду: PASS Z503', prinyaty=(), snyaty=('Z503',))
    d = Q.pauza_zavisimosti(c, r)
    assert d['vid'] == 'snyata' and d['snyatye'] == ['Z503']
    assert Q.avto_razbudit(c) == [] and Q.pauza_prichina(c, r) == 'PASS Z503'
    st = Q.pauza_stroki_vedushchemu(c)
    assert [(k, n) for k, n, _ in st] == [('pauza-snyata Z500', 3)]
    assert st[0][2].startswith('❗ Z500 ждёт снятую Z503: перезавести зависимость или снять Z500')
    assert Q.pauza_mera_stroka(c) == 'в паузе 1 (зря 1)'


def test_obhod_stroka_vedushchemu_raz_v_2_chasa_i_adresat(mir):
    c = Q.otkryt()
    _pauza_s_zav(c, 'жду: PASS Z503', prinyaty=(), snyaty=('Z503',))
    bud, stroki, mera, osh = O.pauza_s48_obhoda(VED7, _t(12, 0))
    assert osh is None and bud == [] and mera == 'в паузе 1 (зря 1)'
    assert stroki[0][0] == 'pauza-snyata Z500' and stroki[0][1].startswith('→ c2 · ❗ Z500 ждёт снятую Z503')
    poslano = []
    zapusk = lambda m, k, v='': poslano.append(k) or 0  # noqa: E731
    sost_ = {}
    for chas, minuta in ((12, 0), (13, 30), (14, 1)):
        O.pisat_direktoru(stroki, zapusk, sost_, _t(chas, minuta), raz_min=O.PAUZA_VED_RAZ_MIN)
    assert O.PAUZA_VED_RAZ_MIN == 120 and len(poslano) == 2      # 12:00 и 14:01; 13:30 — «недавно писали»


def test_obhod_budit_i_suho_ne_pishet(mir):
    c = Q.otkryt()
    r = _pauza_s_zav(c, 'жду Z501')
    bud, _s, mera, osh = O.pauza_s48_obhoda(VED7, _t(12, 0), suho=True)
    assert osh is None and [b['hod'] for b in bud] == ['разбудил бы Z500 (зависимости Z501 приняты)'] and mera == 'в паузе 1 (зря 1)'
    assert Q.pauza_prichina(c, r) == 'Z501'      # проба не будит
    bud, _s, mera, osh = O.pauza_s48_obhoda(VED7, _t(12, 0))
    assert osh is None and [b['z'] for b in bud] == ['Z500'] and mera == 'в паузе 0 (зря 0)'


@pytest.mark.parametrize('prichina', [
    'жду: не раньше 02.01 10:40 и влива Z501 (ВКЛ хеша 500) — проверка первой ночи',      # как Z3891
    'жду: окно без прогонов на cpu1 по слову директора; Z501 принята',      # как Z2552
    'жду Z501 до 18:00', 'жду Z501 к 18:00', 'жду Z501 и свободный cpu1', 'жду Z501 и 02.01', 'жду Z501 и слово владельца', 'жду Z501, стенд собран директором', 'жду Z501 и вход админа',
    'жду Z501 и sudo-лист', 'жду Z501 и остаток Salad', 'жду Z501 и Azure', 'жду влив Z501 у c1', 'жду Z501 по слову ведущего', 'жду Z501, решение директора'])
def test_uslovie_krome_z_ne_budit_a_stroka_vedushchemu(prichina):
    c = Q.otkryt()
    r = _pauza_s_zav(c, prichina)
    d = Q.pauza_zavisimosti(c, r)
    assert d['vid'] == 'somnenie' and d['usloviya'], d
    assert Q.avto_razbudit(c) == [] and Q.pauza_prichina(c, r)
    st = Q.pauza_stroki_vedushchemu(c)
    assert [k for k, _n, _t in st] == ['pauza-somnenie Z500'] and 'код не будит' in st[0][2]
    assert Q.pauza_mera(c) == (1, 0)      # законное ожидание — не «зря»


@pytest.mark.parametrize('prichina', ['жду: ждёт Z501', 'жду: зависимость №034 (Z501)/№037; освобождаю окно r34, вернуть после принятия Z501',
                                      'жду приёмки Z501 (№1002), код не начат', 'жду Z501.'])
def test_bez_usloviy_budit(prichina):
    c = Q.otkryt()
    _pauza(c, prichina)
    _prinyataya(c, 'Z501', 'a2')
    assert [b['z'] for b in Q.avto_razbudit(c)] == ['Z500']


def test_bez_z_svoya_z_i_neizvestnaya_ne_budit():
    c = Q.otkryt()
    _pauza(c, 'жду: план №1002 не выдан', 'Z500', 'a1')
    _pauza(c, 'жду: Z510 сама себя', 'Z510', 'a4')
    _pauza(c, 'жду: Z999 (в очереди нет)', 'Z520', 'a5')
    vidy = {d['z']: d['vid'] for d in Q.pauzy_s48(c)}
    assert vidy == {'Z500': 'bez_z', 'Z510': 'bez_z', 'Z520': 'zhdet'}
    assert Q.avto_razbudit(c) == [] and Q.pauza_stroki_vedushchemu(c) == [] and Q.pauza_mera(c) == (3, 0)
