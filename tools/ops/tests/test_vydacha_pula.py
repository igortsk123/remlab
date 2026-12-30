"""Z180-f3-naznachenie (f3c, r14): выдача по общему пулу окон — закрепление «задача ↔ окно» одной транзакцией, замок заливки, флаги, отказы.
Настоящая очередь (SQLite во временной папке) + расчёт raspredelenie_okon + vydacha_pula. Подставные: tmux/ssh (zapusk), время, ресурсы машин. Живое ~/.local и живая очередь не трогаются."""
import os
import sqlite3
import sys
import threading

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


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    return tmp_path


def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


A = lambda i: f'work:remlab-a{i}'  # noqa: E731


def krug(c, stroki, vkl=('3',), sost=None, teper=None, suho=False, rc=0, calls=None, resursy=RES, konf=KONF, zamok=None, hod_tekst=HOD_TIHIJ, karta=None):
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        if isinstance(rc, BaseException):
            raise rc
        return rc

    return VP.vydacha_pula(stroki, VED7, {}, hod_tekst, zapusk, {} if sost is None else sost, teper or _t(7, 30), suho=suho, vkl=set(vkl), Q=Q, c=c, konf=konf, resursy=resursy, zamok=zamok, karta=karta)


def zadachi(c, napr, *zs, prioritet=5):
    for z in zs:
        Q.dobavit(c, z, napr, kto='c2', prioritet=prioritet, tekst=f'задача {z}')


def sost_z(c):
    return {r['z']: r['sost'] for r in Q.spisok(c)}


def vydano(rows):
    return [r for r in rows if r['itog'] == 'выдана']


# ───────────── флаги и fail-closed ─────────────
def test_pul_vyklyuchen_net_konfiga_net_resursov_vydacha_po_staromu(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    st = [okno_s(A(1)), okno_s(A(8))]
    assert krug(c, st) is not None
    (mir / 'pul.txt').write_text('off\n', encoding='utf-8')
    assert krug(c, st) is None
    (mir / 'pul.txt').write_text('on extra\n', encoding='utf-8')
    assert krug(c, st) is None      # «on» с чем-то ещё — не «on»: выключено (fail-closed, решение r13 30.12)
    (mir / 'pul.txt').write_text('ON\n', encoding='utf-8')
    assert krug(c, st) is not None
    os.remove(mir / 'pul.txt')
    assert krug(c, st) is None      # нет файла — прежняя выдача
    (mir / 'pul.txt').write_text('on\n', encoding='utf-8')
    assert krug(c, st, konf=None) is None and krug(c, st, resursy={}) is None      # fail-closed: нет конфига / нет данных о ресурсах


def test_pul_ne_trogaet_ocheredi_kogda_vyklyuchen(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    (mir / 'pul.txt').write_text('off\n', encoding='utf-8')
    krug(c, [okno_s(A(1))])
    assert sost_z(c) == {'Z500': 'gotova', 'Z501': 'gotova'}


# ───────────── выдача по расчёту ─────────────
def test_dve_zadachi_dvum_oknam_po_raschetu_a_tretya_ostayotsya(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501', 'Z502')
    calls = []
    rows = krug(c, [okno_s(A(1)), okno_s(A(8))], calls=calls)
    assert sorted(r['z'] for r in vydano(rows)) == ['Z500', 'Z501'] and len(calls) == 2
    assert sost_z(c) == {'Z500': 'vzyata', 'Z501': 'vzyata', 'Z502': 'gotova'}
    assert {r['ispolnitel'] for r in Q.spisok(c) if r['sost'] == 'vzyata'} == {'a1', 'a8'}
    assert all(r['hod'].startswith('ВЫДАЧА a') and 'из пула окон' in r['hod'] for r in vydano(rows))
    tx = {r['z']: r['tekst'] for r in c.execute("SELECT z, tekst FROM sobytiya WHERE dejstvie='vzyata'")}
    assert tx == {'Z500': Q.METKA_VYDACHA, 'Z501': Q.METKA_VYDACHA}      # метка выдачи — откат vydacha-vkl off увидит


def test_srochnaya_zadacha_idyot_pervoj_i_dobavka_dayot_pyat_okon(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z901', 'Z902', 'Z903', 'Z904', 'Z905')
    zadachi(c, 3, 'Z900', prioritet=1)
    rows = krug(c, [okno_s(A(i)) for i in range(1, 8)])
    assert len(vydano(rows)) == 5 and sost_z(c)['Z900'] == 'vzyata'      # минимум 2 + добавка 3 приоритета 1
    assert sorted(z for z, s in sost_z(c).items() if s == 'gotova') == ['Z905']


def test_suhoj_krug_pokazyvaet_kto_kakoe_okno_i_nichego_ne_beryot(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    calls = []
    rows = krug(c, [okno_s(A(1)), okno_s(A(8))], suho=True, calls=calls)
    assert [r['itog'].startswith('сухо: выдал бы Z50') for r in rows if r['z']] == [True, True] and not calls
    assert sost_z(c) == {'Z500': 'gotova', 'Z501': 'gotova'}


def test_napravlenie_ne_vklyucheno_v_vydacha_napr_sukho_i_nichego_ne_beryotsya(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    for vkl in ((), ('7',)):
        rows = krug(c, [okno_s(A(1)), okno_s(A(8))], vkl=vkl)
        assert not vydano(rows) and all(r['itog'].startswith('сухо:') for r in rows if r['z'])
    assert sost_z(c) == {'Z500': 'gotova', 'Z501': 'gotova'}
    assert len(vydano(krug(c, [okno_s(A(1))], vkl=('all',)))) == 1


def test_nehvatka_okon_prosba_o_novyh_i_nichego_lishnego(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    zadachi(c, 7, 'Z700', 'Z701')
    rows = krug(c, [okno_s(A(1))], vkl=('all',))
    assert len(vydano(rows)) == 1
    prosby = [r['itog'] for r in rows if r['itog'].startswith('нужно новое окно')]
    assert prosby and all('код окон не запускает' in p for p in prosby)
    assert sum(1 for s in sost_z(c).values() if s == 'vzyata') == 1


def test_nedostupnaya_mashina_okno_vne_pula_zadacha_ne_uhodit(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    res = {'algor': RES['algor']}      # common молчит — окна нет в данных
    rows = krug(c, [okno_s(A(1)), okno_s('common:remlab-c9', mashina='common')], resursy=res)
    assert [r['okno'] for r in vydano(rows)] == ['algor work:remlab-a1']
    assert any(r['okno'] == 'common common:remlab-c9' and r['itog'].startswith('вне пула') for r in rows)
    assert sost_z(c) == {'Z500': 'vzyata', 'Z501': 'gotova'}


def test_slabyj_adres_okno_ne_v_pule(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    s = dict(okno_s(A(1)))
    s.pop('vedN')
    rows = krug(c, [s])
    assert not vydano(rows) and sost_z(c) == {'Z500': 'gotova'}


def test_okno_na_otdyhe_i_okno_s_vzyatoj_ne_poluchayut_vtoroj_i_perezapusk_ne_dvoit(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501', 'Z502')
    sost, calls = {}, []
    st = [okno_s(A(1)), okno_s(A(8))]
    krug(c, st, sost=sost, calls=calls, teper=_t(7, 30))
    assert len(calls) == 2
    c.close()
    c2 = Q.otkryt()      # «перезапуск»: новый процесс, состояние обхода пустое
    rows = krug(c2, st, sost={}, calls=calls, teper=_t(7, 31))
    assert not vydano(rows) and len(calls) == 2
    assert sost_z(c2) == {'Z500': 'vzyata', 'Z501': 'vzyata', 'Z502': 'gotova'}
    rows = krug(c2, st, sost=sost, calls=calls, teper=_t(7, 40))      # то же состояние, 10 мин — окна на отдыхе, строк нет
    assert not vydano(rows) and len(calls) == 2 and sost_z(c2)['Z502'] == 'gotova'


# ───────────── гонки и уникальность ─────────────
def test_gonka_vosem_okon_za_odnu_zadachu_rovno_odno_poluchilo(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    itog, bar = [], threading.Barrier(8)

    def potok(i):
        cc = Q.otkryt()
        bar.wait()
        try:
            itog.append(Q.vzyat_z(cc, f'a{i}', 'Z500', teper=1000 + i))
        except Q.OcheredError as e:
            itog.append(e)

    ts = [threading.Thread(target=potok, args=(i,)) for i in range(1, 9)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    udachnye = [x for x in itog if isinstance(x, dict)]
    assert len(udachnye) == 1 and sum(1 for x in itog if x is None) == 7 and len(itog) == 8
    assert sost_z(c) == {'Z500': 'vzyata'} and len(Q.spisok(c, napr=3)) == 1
    assert c.execute("SELECT COUNT(*) FROM sobytiya WHERE dejstvie='vzyata'").fetchone()[0] == 1


def test_gonka_odno_okno_shest_zadach_poluchilo_odnu(mir):
    c = Q.otkryt()
    zadachi(c, 3, *[f'Z50{i}' for i in range(6)])
    itog, bar = [], threading.Barrier(6)

    def potok(i):
        cc = Q.otkryt()
        bar.wait()
        try:
            itog.append(Q.vzyat_z(cc, 'a1', f'Z50{i}', teper=1000 + i))
        except Q.UzheVzyataError as e:
            itog.append(e)

    ts = [threading.Thread(target=potok, args=(i,)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sum(1 for x in itog if isinstance(x, dict)) == 1 and sum(1 for x in itog if isinstance(x, Q.UzheVzyataError)) == 5
    assert sum(1 for s in sost_z(c).values() if s == 'vzyata') == 1


def test_vzyat_z_chuzhaya_vzyataya_i_bezymyannaya_zadachi(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    assert Q.vzyat_z(c, 'a1', 'Z500')['ispolnitel'] == 'a1'
    assert Q.vzyat_z(c, 'a8', 'Z500') is None      # уже взята
    with pytest.raises(Q.OcheredError):
        Q.vzyat_z(c, 'a8', 'Z999')      # такой нет
    with pytest.raises(Q.OcheredError):
        Q.vzyat_z(c, '', 'Z500')


def test_uzhe_vzyata_u_okna_pauza_okna_i_zadacha_ne_trogaetsya(mir, monkeypatch):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    monkeypatch.setattr(Q, 'vzyat_z', lambda *a, **k: (_ for _ in ()).throw(Q.UzheVzyataError('a1: уже взята Z1')))
    sost = {}
    rows = krug(c, [okno_s(A(1))], sost=sost)
    assert rows[0]['itog'].startswith('не выдана:') and sost['vzy algor work:remlab-a1'] == _t(7, 30)
    assert sost_z(c) == {'Z500': 'gotova', 'Z501': 'gotova'}


# ───────────── замок заливки ─────────────
def test_zamok_zalivki_zanyat_krug_propuskaetsya_potom_vydayot(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    calls = []
    with VP.Zamok() as chuzhoj:
        assert chuzhoj.vzyat
        rows = krug(c, [okno_s(A(1)), okno_s(A(8))], calls=calls)
        assert len(rows) == 3 and 'замок заливки занят' in rows[0]['itog'] and not calls and all('замок заливки занят' in r['itog'] for r in rows[1:])      # + строка на каждое окно (Z180-ochered-s21)
        assert sost_z(c) == {'Z500': 'gotova', 'Z501': 'gotova'}
    assert len(vydano(krug(c, [okno_s(A(1)), okno_s(A(8))], calls=calls))) == 2


def test_zamok_otpuskaetsya_i_pri_oshibke_vnutri(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    with pytest.raises(RuntimeError):
        krug(c, [okno_s(A(1))], rc=RuntimeError('упали'))
    with VP.Zamok() as z:
        assert z.vzyat      # замок свободен — «упали» его не оставили


# ───────────── отправка: не дошло, таймаут, исключение ─────────────
def test_ne_doshlo_zadacha_snova_gotova_taimaut_ostayotsya_isklyuchenie_osvobozhdaet(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    rows = krug(c, [okno_s(A(1))], rc=1, sost={})
    assert rows[0]['itog'].startswith('не дошла') and sost_z(c) == {'Z500': 'gotova'}
    c2 = Q.otkryt()
    rows = krug(c2, [okno_s(A(1))], rc=20, sost={}, teper=_t(8, 0))
    assert 'ответ не получен' in rows[0]['itog'] and sost_z(c2) == {'Z500': 'vzyata'} and rows[0]['hod'].startswith('ВЫДАЧА a1: Z500')
    Q.osvobodit(c2, 'Z500', 'direktor', 'x', teper=int(_t(8, 1)))
    with pytest.raises(RuntimeError):
        krug(c2, [okno_s(A(1))], rc=RuntimeError('SIGTERM'), sost={}, teper=_t(9, 0))
    assert sost_z(c2) == {'Z500': 'gotova'}      # не повисла у окна


# ───────────── красный CI и устаревший файл c1 пул не читает ─────────────
def test_krasnyj_ci_i_ustarevshij_fajl_c1_vydacha_ta_zhe_pachki_ne_trogayutsya(mir):
    c1 = mir / 'ochered-zhdut-c1.tsv'
    c1.write_text('# sha\tkto\tzadacha\tprinyato\tstatus\nabc1234\ta2\tZ400\t06:00\tci-krasnyj\nabc1235\ta3\tZ401\t06:05\tzhdet\n', encoding='utf-8')
    os.utime(c1, (1000, 1000))      # файл «старый»
    before = c1.read_text(encoding='utf-8')
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501', 'Z502')
    rows = krug(c, [okno_s(A(1)), okno_s(A(8))])
    assert sorted(r['z'] for r in vydano(rows)) == ['Z500', 'Z501'] and sost_z(c)['Z502'] == 'gotova'
    assert c1.read_text(encoding='utf-8') == before and os.path.getmtime(c1) == 1000      # пачки/файл заливки пул не пересобирает и не пишет
    src = open(VP.__file__, encoding='utf-8').read()
    assert 'ochered-zhdut' not in src.split('"""', 2)[2]      # код пула файл c1 не читает


# ───────────── схема: уникальный индекс окна ─────────────
def test_indeks_okna_est_i_ne_pozvolyaet_vtoruyu_aktivnuyu(mir):
    c = Q.otkryt()
    assert Q.indeks_est(c)
    zadachi(c, 3, 'Z500', 'Z501')
    Q.vzyat(c, 'a1', napr=3)
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("UPDATE zadachi SET sost='vzyata', ispolnitel='a1', zhdet_prichina=NULL WHERE z='Z501'")
    with pytest.raises(Q.UzheVzyataError):
        Q.vzyat(c, 'a1', napr=3)


def test_zhdet_pozvolyaet_vzyat_druguyu_a_snyatie_zhdu_pri_vtoroj_aktivnoj_otkaz(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    Q.vzyat(c, 'a1', napr=3)
    Q.zhdet(c, 'Z500', 'a1', 'жду CI')
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z501'      # пока «жду» — вторая разрешена, как и раньше
    with pytest.raises(Q.OcheredError):
        Q.zhdet(c, 'Z500', 'a1', '')      # снять «жду», когда у окна уже активная другая — отказ, а не двойная активность
    assert [r['zhdet_prichina'] for r in Q.spisok(c) if r['z'] == 'Z500'] == ['жду CI']
    Q.sdat(c, 'Z501', 'a1', 'ok')
    Q.zhdet(c, 'Z500', 'a1', '')      # вторая сдана — снять можно


def test_sdacha_osvobozhdennoj_zadachi_ne_lomaetsya_indeksom(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    Q.vzyat(c, 'a1', napr=3)
    Q.osvobodit(c, 'Z500', 'direktor', 'x')
    Q.vzyat(c, 'a1', napr=3)      # у a1 теперь Z500 снова (первая готовая) — освободим и займём другой
    Q.osvobodit(c, 'Z500', 'direktor', 'y')
    Q.vzyat_z(c, 'a1', 'Z501')
    Q.sdat(c, 'Z500', 'a1', 'доделал')      # старая освобождённая: принимается, хотя у a1 активна Z501
    assert sost_z(c) == {'Z500': 'na_priemke', 'Z501': 'vzyata'}


def test_staraya_baza_s_dvumya_aktivnymi_indeks_ne_stavitsya_a_raboty_ne_lomaet(mir):
    p = str(mir / 'staraya.sqlite')
    d = sqlite3.connect(p)
    d.executescript(Q.SCHEMA)
    d.execute("INSERT INTO zadachi (z, napr, sost, ispolnitel, sozd_t) VALUES ('Z1', 3, 'vzyata', 'a1', 1), ('Z2', 3, 'vzyata', 'a1', 2)")
    d.commit()
    d.close()
    c = Q.otkryt(p)
    assert not Q.indeks_est(c)
    with pytest.raises(Q.UzheVzyataError):
        Q.vzyat(c, 'a1', napr=3)      # прежняя проверка работает


# ───────────── стык с обходом ─────────────
def test_vydacha_obhoda_cherez_pul_i_po_staromu(mir, monkeypatch):
    (mir / 'napr.txt').write_text('3\n', encoding='utf-8')
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    calls = []
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zp = lambda m, k, v='': calls.append((m, k)) or 0  # noqa: E731
    st = [okno_s(A(1)), okno_s(A(8))]
    rows, osh = O.vydacha_obhoda(st, VED7, {}, HOD_TIHIJ, zp, {}, _t(7, 30), zapusk_vyvod=zv)
    assert osh is None and len(vydano(rows)) == 2 and all('из пула окон' in r['hod'] for r in vydano(rows))
    (mir / 'pul.txt').write_text('off\n', encoding='utf-8')
    c.execute("UPDATE zadachi SET sost='gotova', ispolnitel=NULL")
    rows, osh = O.vydacha_obhoda(st, VED7, {}, HOD_TIHIJ, zp, {}, _t(8, 30), zapusk_vyvod=zv)
    assert osh is None and vydano(rows) and all('из очереди направления' in r['hod'] for r in vydano(rows))      # флаг выключен — прежний путь


def test_vydacha_obhoda_net_dannyh_o_resursah_vydacha_po_staromu(mir, monkeypatch):
    (mir / 'napr.txt').write_text('3\n', encoding='utf-8')
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    rows, osh = O.vydacha_obhoda([okno_s(A(1))], VED7, {}, HOD_TIHIJ, lambda m, k, v='': 0, {}, _t(7, 30), zapusk_vyvod=lambda m, k, v='': (1, ''))
    assert vydano(rows) and 'из очереди направления' in vydano(rows)[0]['hod']


# ───────────── добавки по выжившим мутантам ─────────────
def test_hod_ne_prochitan_vydachi_net(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    calls = []
    rows = krug(c, [okno_s(A(1))], hod_tekst='', calls=calls)
    assert [r['itog'] for r in rows] == ['не выдаю: ХОД не прочитан (пусто) — выдачу не веду'] and not calls and sost_z(c) == {'Z500': 'gotova'}


def test_zadacha_ushla_iz_pod_ruk_mezhdu_raschyotom_i_vzyatiem_propusk_bez_otpravki(mir, monkeypatch):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    calls = []
    monkeypatch.setattr(Q, 'vzyat_z', lambda *a, **k: None)
    rows = krug(c, [okno_s(A(1))], calls=calls)
    assert 'уже не готова' in rows[0]['itog'] and rows[0]['z'] is None and not calls


def test_ne_doshlo_okno_otdyhaet_5_minut_a_uspeh_15(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    sost = {}
    krug(c, [okno_s(A(1))], rc=1, sost=sost, teper=_t(7, 30))
    assert sost == {'par algor work:remlab-a1 Z500': _t(7, 30)}      # Z180-ochered-s21: пара окно+Z в запрете 15 мин, а не всё окно на 5 мин
    sost2 = {}
    krug(c, [okno_s(A(1))], rc=0, sost=sost2, teper=_t(7, 40))
    assert sost2['vyd algor work:remlab-a1'] == _t(7, 40)


def test_napravlenie_okna_beryotsya_iz_nadyozhnogo_adresa_a_ne_iz_stroki(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z300', 'Z301')
    zadachi(c, 7, 'Z700', 'Z701')
    a1, a8 = dict(okno_s(A(1), n='3'), napravlenie='7'), dict(okno_s(A(8), n='7'), napravlenie='3')      # поле строки врёт, шапка в панели (vedN) права
    rows = krug(c, [a1, a8], vkl=('all',))
    kto = {r['okno']: r['z'] for r in vydano(rows)}
    assert kto['algor work:remlab-a1'].startswith('Z3') and kto['algor work:remlab-a8'].startswith('Z7')


def test_okno_so_strokoj_vydacha_v_hod_poluchaet_zadachu_esli_sqlite_chistyj(mir):
    """Z180-ochered-s21: ХОД — журнал; занятость решает SQLite. Старая строка «ВЫДАЧА a1» окну не мешает, если активной задачи у a1 в очереди нет."""
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    hod = '[07:25] r13 → ВЫДАЧА a1: Z777 (вручную)\n'
    rows = krug(c, [okno_s(A(1)), okno_s(A(8))], hod_tekst=hod)
    assert {r['okno'] for r in vydano(rows)} == {'algor work:remlab-a1', 'algor work:remlab-a8'}


def test_kazhdomu_oknu_stroka_v_pule_dazhe_zanyatomu_i_bez_naznacheniya(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    Q.vzyat(c, 'a3', napr=3, teper=int(_t(7, 0)))
    st = [okno_s(A(1)), okno_s(A(8)), okno_s(A(3)), dict(okno_s(A(4)), vid='zanyat', minuty=None), okno_s(A(6), mins=4), okno_s('work:remlab-a2')]
    rows = krug(c, st)
    assert sorted(r['okno'] for r in rows) == sorted(f'algor {s["okno"]}' for s in st)      # ровно по строке на окно, включая ведущего a2
    por = {r['okno']: r['itog'] for r in rows}
    assert por['algor work:remlab-a3'].endswith('блокирует Z500') and 'ведущий' in por['algor work:remlab-a2'] and 'vid=zanyat' in por['algor work:remlab-a4'] and 'меньше порога' in por["algor work:remlab-a6"]
    assert len(vydano(rows)) == 1 and ('пул не назначил' in por['algor work:remlab-a1'] or 'пул не назначил' in por['algor work:remlab-a8'] or 'вне пула' in por['algor work:remlab-a8'] or 'вне пула' in por['algor work:remlab-a1'])


def test_pul_karta_okon_glavnee_paneli(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z300')
    zadachi(c, 7, 'Z700')
    s = dict(okno_s(A(1), n='7'), vedN='7')
    rows = krug(c, [s], vkl=('all',), karta={('algor', 'a1'): dict(rol='rabochij', napr='3')})
    assert vydano(rows)[0]['z'] == 'Z300'


def test_vzyat_z_v_starroj_baze_bez_indeksa_proveryaet_aktivnuyu_okna(mir):
    p = str(mir / 'staraya2.sqlite')
    d = sqlite3.connect(p)
    d.executescript(Q.SCHEMA)
    d.execute("INSERT INTO zadachi (z, napr, sost, ispolnitel, sozd_t) VALUES ('Z1', 3, 'vzyata', 'a1', 1), ('Z2', 3, 'vzyata', 'a1', 2), ('Z3', 3, 'gotova', NULL, 3)")
    d.commit()
    d.close()
    c = Q.otkryt(p)
    assert not Q.indeks_est(c)
    with pytest.raises(Q.UzheVzyataError):
        Q.vzyat_z(c, 'a1', 'Z3')
    assert Q.vzyat_z(c, 'a8', 'Z3')['ispolnitel'] == 'a8'


# ───────────── Z180-f3-pravki-naznacheniya: сухая проба ничего не пишет в боевую очередь (замечание c7 1) ─────────────
def staraya_baza(put):
    d = sqlite3.connect(put)
    d.executescript(Q.SCHEMA)
    d.execute("INSERT INTO zadachi (z, napr, sost, ispolnitel, sozd_t) VALUES ('Z1', 5, 'vzyata', 'a9', 1), ('Z2', 5, 'vzyata', 'a9', 2), ('Z3', 3, 'gotova', NULL, 3)")
    if 'vozvrat' not in {r[1] for r in d.execute('PRAGMA table_info(zadachi)')}:
        d.execute('ALTER TABLE zadachi ADD COLUMN vozvrat TEXT')
    d.commit()
    d.close()


def snimok_bazy(put):
    return {f: open(f, 'rb').read() for f in (put, put + '-wal', put + '-shm') if os.path.exists(f)}


def test_otkryt_chtenie_ne_sozdayot_bazu_i_ne_pozvolyaet_pisat(mir):
    p = str(mir / 'net' / 'q.sqlite')
    os.makedirs(os.path.dirname(p))
    with pytest.raises(sqlite3.OperationalError):
        Q.otkryt_chtenie(p)
    assert not os.path.exists(p)      # пустую базу не создаёт
    q2 = str(mir / 'a#b c?' / 'q.sqlite')      # «#», «?» и пробел в пути — адрес-«uri» не ломается (иначе путь обрезается)
    os.makedirs(os.path.dirname(q2))
    staraya_baza(q2)
    c = Q.otkryt_chtenie(q2)
    assert c.execute('SELECT COUNT(*) FROM zadachi').fetchone()[0] == 3
    with pytest.raises(sqlite3.OperationalError):
        c.execute("UPDATE zadachi SET prioritet=1")
    with pytest.raises(sqlite3.OperationalError):
        c.execute(Q.INDEKS_OKNO)


def test_suhoj_krug_pula_na_boevoj_baze_ne_pishet_ne_stavit_indeks_i_ne_beryot_zamok(mir, monkeypatch):
    p = os.environ['OCHERED_DB']
    staraya_baza(p)
    do = snimok_bazy(p)
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    with VP.Zamok() as chuzhoj:      # замок занят кем-то другим — сухая проба всё равно считает и не «съедает» круг
        assert chuzhoj.vzyat
        rows, osh = VP.vydacha_pula_obhoda([okno_s(A(1))], VED7, {}, HOD_TIHIJ, lambda *a: 0, zv, {}, _t(7, 30), suho=True)
    assert osh is None and rows and rows[0]['itog'].startswith('сухо: выдал бы Z3')
    assert snimok_bazy(p) == do      # байт в байт: ни индекса, ни событий, ни миграций
    c = Q.otkryt_chtenie(p)
    assert not Q.indeks_est(c)
    assert sost_z(c) == {'Z1': 'vzyata', 'Z2': 'vzyata', 'Z3': 'gotova'}


def test_suhoj_krug_ne_sozdayot_fajl_zamka(mir, monkeypatch):
    zamok_fajl = os.environ['ZALIVKA_ZAMOK']
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    assert not os.path.exists(zamok_fajl)
    krug(c, [okno_s(A(1))], suho=True)
    assert not os.path.exists(zamok_fajl)
    krug(c, [okno_s(A(1))], suho=False)
    assert os.path.exists(zamok_fajl)      # настоящий круг замок берёт


def test_suhie_obertki_obhoda_ne_zovut_otkryt_a_nastoyashchie_zovut(mir, monkeypatch):
    import svodka_prostoev as SP
    Q.otkryt().close()      # база уже есть (как на боевом router)
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(mir / 'napr.txt'))
    (mir / 'napr.txt').write_text('3\n', encoding='utf-8')
    zagolovki = []
    nastoyashchij = Q.otkryt
    monkeypatch.setattr(Q, 'otkryt', lambda *a, **k: zagolovki.append(1) or nastoyashchij(*a, **k))
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zv_sverka = lambda m, k, v='': (0, '')  # noqa: E731
    st = [okno_s(A(1))]
    for pul in ('on', 'off'):      # пул включён — тот же запрет; выключен — прежняя выдача
        (mir / 'pul.txt').write_text(pul + '\n', encoding='utf-8')
        O.vydacha_obhoda(st, VED7, {}, HOD_TIHIJ, None, {}, _t(7, 30), suho=True, zapusk_vyvod=zv)
    O.avtosdat_obhoda(HOD_TIHIJ, _t(7, 30), suho=True)
    O.pustaya_ochered_obhoda(lambda *a: 0, zv_sverka, VED7, {}, _t(7, 30), suho=True)
    SP.svodka_prostoev_obhoda(st, VED7, {}, HOD_TIHIJ, zv, {}, _t(7, 30), suho=True)
    assert zagolovki == []      # сухие режимы открывают очередь только на чтение
    O.avtosdat_obhoda(HOD_TIHIJ, _t(7, 30))
    SP.svodka_prostoev_obhoda(st, VED7, {}, HOD_TIHIJ, zv, {}, _t(7, 30))
    assert len(zagolovki) == 2


def test_pul_nedostavka_para_okno_z_v_zaprete_15_min(mir):
    c = Q.otkryt()
    zadachi(c, 3, "Z500")
    sost = {}
    krug(c, [okno_s(A(1))], rc=1, sost=sost, teper=_t(7, 30))
    assert sost == {"par algor work:remlab-a1 Z500": _t(7, 30)}      # Z180-ochered-s21: пара окно+Z, а не всё окно
    rows = krug(c, [okno_s(A(1))], sost=sost, teper=_t(7, 40))
    assert not vydano(rows) and "запрете" in rows[0]["itog"] and sost_z(c) == {"Z500": "gotova"}
    rows = krug(c, [okno_s(A(1))], sost=sost, teper=_t(7, 45))
    assert vydano(rows) and "par algor work:remlab-a1 Z500" not in sost



# ───────────── замок заливки на другой машине (Z180-f3-zamok-c1, ❓50: замок на pakardev, пул на router берёт его по ssh) ─────────────
def _fake_ssh(tmp_path, tekst='#!/bin/sh\nfor a; do c="$a"; done\nexec sh -c "$c"\n'):
    import stat
    p = tmp_path / 'ssh'
    p.write_text(tekst, encoding='utf-8')
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def _udal(mir, monkeypatch, ssh_tekst=None):
    """Круг идёт через ZamokSsh: адрес задан, `ssh` подменён скриптом, «удалённый» замок = файл zalivka.lock (его же держит c1 через VP.Zamok / zalivka-zamok)."""
    f = _fake_ssh(mir, ssh_tekst) if ssh_tekst is not None else _fake_ssh(mir)
    monkeypatch.setenv('ZALIVKA_ZAMOK_SSH', 'pakar@pakardev')
    monkeypatch.setenv('ZALIVKA_ZAMOK_UDAL', os.environ['ZALIVKA_ZAMOK'])
    monkeypatch.setattr(VP, 'ZamokSsh', lambda host, _c=VP.ZamokSsh: _c(host, ssh=[f], tmo=2))


def test_udalyonnyj_zamok_c1_derzhit_krug_propuskaetsya_potom_vydayot(mir, monkeypatch):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    _udal(mir, monkeypatch)
    calls = []
    with VP.Zamok() as c1:      # c1 на pakardev держит замок (zalivka-zamok)
        assert c1.vzyat
        rows = krug(c, [okno_s(A(1)), okno_s(A(8))], calls=calls)
        assert 'замок заливки занят' in rows[0]['itog'] and not calls and all('замок заливки занят' in r['itog'] for r in rows[1:])
        assert sost_z(c) == {'Z500': 'gotova', 'Z501': 'gotova'}
    assert len(vydano(krug(c, [okno_s(A(1)), okno_s(A(8))], calls=calls))) == 2      # c1 отпустил — круг идёт
    with VP.Zamok() as z:
        assert z.vzyat      # и круг свой замок отпустил


def test_udalyonnyj_zamok_ssh_ne_otvechaet_krug_propuskaetsya_s_prichinoj_bez_vydachi(mir, monkeypatch):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    _udal(mir, monkeypatch, '#!/bin/sh\necho "ssh: connect to host pakardev port 22: No route to host" >&2\nexit 255\n')
    calls = []
    rows = krug(c, [okno_s(A(1))], calls=calls)
    assert 'замок заливки недоступен' in rows[0]['itog'] and 'код 255' in rows[0]['itog'] and 'No route' in rows[0]['itog'] and not calls
    assert all('недоступен' in r['itog'] for r in rows[1:]) and sost_z(c) == {'Z500': 'gotova'}      # fail-closed: второй замок не заводим, никому не выдаём


def test_suhoj_krug_s_udalyonnym_zamkom_ssh_ne_zovyot(mir, monkeypatch):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    metka = mir / 'ssh-zvali'
    _udal(mir, monkeypatch, f'#!/bin/sh\necho x > {metka}\nexit 255\n')
    rows = krug(c, [okno_s(A(1))], suho=True)
    assert rows and rows[0]['itog'].startswith('сухо: выдал бы Z500') and not metka.exists() and not os.path.exists(os.environ['ZALIVKA_ZAMOK'])


def test_bez_adresa_zamok_lokalnyj_kak_ranshe(mir, monkeypatch):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    monkeypatch.delenv('ZALIVKA_ZAMOK_SSH', raising=False)
    monkeypatch.setenv('ZALIVKA_ZAMOK_HOST', str(mir / 'net-fajla'))
    assert len(vydano(krug(c, [okno_s(A(1))]))) == 1
