"""Z180-ochered-s5 (r14): приёмка — отдельная очередь кодом (vzyat_priemku, лимит проверяющих, автор не берёт, переназначение, структурированный вердикт). Настоящая очередь (SQLite во временной
папке); живая не трогается."""
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import priemka_zadachami as PZ  # noqa: E402

T0 = 1_800_000_000
MIN = 60
PUNKTY = {str(i): 'ok' for i in range(1, 15)}
SHA = 'abcdef1234567'


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setattr(PZ, 'PRIEMKA_VKL', str(tmp_path / 'priemka.txt'))
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def sdana(c, z, kto='a1', napr=3, t=T0):
    Q.dobavit(c, z, napr, kto='dir', prioritet=3, tekst='бриф', teper=t - 3600)
    Q.vzyat_z(c, kto, z, teper=t - 1800)
    Q.sdat(c, z, kto, 'SHA abc123 · отчёт', teper=t)


def tail(c, n, t=T0):
    for i in range(n):
        sdana(c, f'Z{100 + i}', t=t + i)


# --- лимит проверяющих ----------------------------------------------------------------------------------------------------------------------------

def test_limit_zavisit_ot_hvosta():
    """Z4324: предел = max(10, хвост сдач), потолок 25."""
    assert [Q.priemka_limit(h) for h in (0, 5, 10, 11, 21, 25, 26, 40, 45)] == [10, 10, 10, 11, 21, 25, 25, 25, 25]
    assert (Q.PRIEMKA_ZA_RAZ_MIN, Q.PRIEMKA_ZA_RAZ_MAX) == (10, 25)


def test_hvost_45_do_potolka_25_proveryayushchih_kazhdyj_svoyu(c):
    tail(c, 45)
    vzyato = [Q.vzyat_priemku(c, f'b{i}', teper=T0 + 600) for i in range(1, 29)]
    zs = [x['z'] for x in vzyato if x]
    assert len(zs) == 25 and all(x is None for x in vzyato[25:]) and len(set(zs)) == 25
    assert zs == [f'Z{100 + i}' for i in range(25)]            # самые старые первыми
    assert Q.priemka_sostoyanie(c)['aktivno'] == 25 and Q.priemka_sostoyanie(c)['limit'] == 25


def test_hvost_21_aktivnyh_10_okno_poluchaet_priemku(c):
    """Z4324: при хвосте 21 прежний предел 10 держал все готовые карточки — окна стояли."""
    tail(c, 21)
    for i in range(1, 11):
        assert Q.vzyat_priemku(c, f'b{i}', teper=T0 + 600)
    assert Q.priemka_sostoyanie(c)['aktivno'] == 10 and Q.priemka_sostoyanie(c)['limit'] == 21
    x = Q.vzyat_priemku(c, 'b11', teper=T0 + 600)
    assert x and x['z'] == 'Z110'
    vse = [Q.vzyat_priemku(c, f'b{i}', teper=T0 + 600) for i in range(12, 25)]
    assert sum(1 for y in vse if y) == 10 and Q.priemka_sostoyanie(c)['aktivno'] == 21      # 21 сдача — 21 проверяющий, двадцать второго окна брать нечего


def test_hvost_5_predel_10_a_zadach_ne_bolshe_hvosta(c):
    tail(c, 5)
    r = [Q.vzyat_priemku(c, f'b{i}', teper=T0 + 600) for i in range(1, 8)]
    assert [bool(x) for x in r] == [True] * 5 + [False] * 2      # предел 10, но сдач всего 5: каждую берёт один
    assert Q.priemka_limit(5) == 10


def test_aktivno_limit_odno_vychislenie_dlya_dopuska_i_pula(c):
    tail(c, 21)
    for i in range(1, 6):
        Q.vzyat_priemku(c, f'b{i}', teper=T0 + 600)
    assert Q.priemka_aktivno_limit(c) == (5, 21)
    assert Q.priemka_aktivno_limit(c, spisok=[0] * 40) == (5, 25)


# --- кто не берёт --------------------------------------------------------------------------------------------------------------------------------

def test_avtor_svoyu_ne_beryot(c):
    sdana(c, 'Z900', kto='a5')
    assert Q.vzyat_priemku(c, 'a5', teper=T0 + 600) is None
    assert Q.vzyat_priemku(c, 'work:remlab-a5', teper=T0 + 600) is None          # другое написание того же окна
    assert Q.vzyat_priemku(c, 'b1', teper=T0 + 600)['z'] == 'Z900'


def test_soispolnitel_tozhe_ne_beryot(c):
    sdana(c, 'Z900', kto='a5')
    Q.vernut(c, 'Z900', 'r13', 'доработать', teper=T0 + 60)
    sdvig = Q.VOZVRAT_AVTORU_MIN * 60      # s32: чужому окну возвращённую — после срока автора
    Q.vzyat_z(c, 'a6', 'Z900', teper=T0 + 120 + sdvig)
    Q.sdat(c, 'Z900', 'a6', 'доработано', teper=T0 + 180 + sdvig)
    assert Q.vzyat_priemku(c, 'a5', teper=T0 + 600 + sdvig) is None and Q.vzyat_priemku(c, 'a6', teper=T0 + 600 + sdvig) is None
    assert Q.vzyat_priemku(c, 'b1', teper=T0 + 600 + sdvig)['z'] == 'Z900'


def test_odin_proveryayushchij_na_sdachu(c):
    sdana(c, 'Z900')
    assert Q.vzyat_priemku(c, 'b1', teper=T0 + 600)['z'] == 'Z900'
    assert Q.vzyat_priemku(c, 'b2', teper=T0 + 600) is None
    with pytest.raises(sqlite3.IntegrityError):                               # и на уровне схемы
        c.execute("INSERT INTO priemka_proverka (z, versiya, proveryayushchij, vzyata_t, priznak_t) VALUES ('Z900', ?, 'b2', 1, 1)", (Q.priemka_ochered(c)[0]['versiya'],))


def test_odno_okno_odna_proverka(c):
    tail(c, 3)
    Q.vzyat_priemku(c, 'b1', teper=T0 + 600)
    with pytest.raises(Q.UzheVzyataError):
        Q.vzyat_priemku(c, 'b1', teper=T0 + 600)


def test_pustoj_kto_i_nechego_proveryat(c):
    with pytest.raises(Q.OcheredError):
        Q.vzyat_priemku(c, '')
    assert Q.vzyat_priemku(c, 'b1') is None


def test_prinyatye_gotovye_i_priemki_s3_ne_predmet(c):
    sdana(c, 'Z900')
    Q.prinyat(c, 'Z900', 'r13', teper=T0 + 10)
    Q.dobavit(c, 'Z901', 3, kto='dir', teper=T0)                                   # готова, не сдана
    Q.dobavit(c, 'Z902-priemka', 3, kto=PZ.KTO, teper=T0 - 3600)                  # задача-приёмка s3 (создана обходом) сама не проверяется
    Q.vzyat_z(c, 'a2', 'Z902-priemka', teper=T0 - 1800)
    Q.sdat(c, 'Z902-priemka', 'a2', 'вердикт', teper=T0)
    sdana(c, 'Z903-priemka', kto='a2')                                             # Z180-ochered-s36: и человеческая «-priemka» — не предмет (вердикт принимает ведущий)
    assert Q.priemka_ochered(c) == [] and Q.vzyat_priemku(c, 'b1', teper=T0 + 600) is None


# --- порядок --------------------------------------------------------------------------------------------------------------------------------------

def test_snachala_te_na_kogo_zhdut_potom_starye(c):
    sdana(c, 'Z910', t=T0)
    sdana(c, 'Z911', t=T0 + 100)
    Q.dobavit(c, 'Z920', 3, kto='dir', teper=T0)
    Q.vzyat_z(c, 'a7', 'Z920', teper=T0 + 5)
    Q.zhdet(c, 'Z920', 'a7', 'ждёт: Z911 принять', teper=T0 + 6)
    assert [x['z'] for x in Q.priemka_ochered(c)] == ['Z911', 'Z910']
    assert Q.vzyat_priemku(c, 'b1', teper=T0 + 600)['z'] == 'Z911'


def test_zhdut_na_Z91_ne_srabatyvaet_na_Z911(c):
    sdana(c, 'Z91', t=T0 + 100)
    sdana(c, 'Z911', t=T0)
    Q.dobavit(c, 'Z920', 3, kto='dir', teper=T0)
    Q.vzyat_z(c, 'a7', 'Z920', teper=T0 + 5)
    Q.zhdet(c, 'Z920', 'a7', 'ждёт: Z911', teper=T0 + 6)
    x = {r['z']: r['ozhidayut'] for r in Q.priemka_ochered(c)}
    assert x == {'Z91': False, 'Z911': True}


# --- переназначение -------------------------------------------------------------------------------------------------------------------------------

def test_15_minut_bez_priznakov_pereznachaetsya(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 600)
    assert Q.priemka_perenaznachit(c, T0 + 600 + 14 * MIN) == []
    assert Q.vzyat_priemku(c, 'b2', teper=T0 + 600 + 14 * MIN) is None
    r = Q.priemka_perenaznachit(c, T0 + 600 + 15 * MIN)
    assert [(x['z'], x['kto']) for x in r] == [('Z900', 'b1')]
    assert Q.vzyat_priemku(c, 'b2', teper=T0 + 600 + 15 * MIN)['z'] == 'Z900'
    assert c.execute("SELECT COUNT(*) FROM sobytiya WHERE dejstvie='priemka-perenaznachena'").fetchone()[0] == 1


def test_priznak_raboty_sdvigaet_otschyot(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    assert Q.priemka_priznak(c, 'b1', teper=T0 + 10 * MIN) is True
    assert Q.priemka_perenaznachit(c, T0 + 20 * MIN) == []
    assert [x['z'] for x in Q.priemka_perenaznachit(c, T0 + 25 * MIN)] == ['Z900']
    assert Q.priemka_priznak(c, 'b9') is False


def test_suho_perenaznachenie_nichego_ne_pishet(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    do = [tuple(r) for r in c.execute('SELECT * FROM priemka_proverka')], c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]
    assert [x['z'] for x in Q.priemka_perenaznachit(c, T0 + 30 * MIN, suho=True)] == ['Z900']
    assert ([tuple(r) for r in c.execute('SELECT * FROM priemka_proverka')], c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]) == do


def test_vernuli_i_sdali_zanovo_proverka_ustarela(c):
    sdana(c, 'Z900', kto='a5')
    x = Q.vzyat_priemku(c, 'b1', teper=T0 + 60)
    Q.vernut(c, 'Z900', 'r13', 'доработать', teper=T0 + 120)
    Q.vzyat_z(c, 'a5', 'Z900', teper=T0 + 180)
    Q.sdat(c, 'Z900', 'a5', 'снова', teper=T0 + 240)
    new = Q.priemka_ochered(c)[0]
    assert new['versiya'] != x['versiya'] and new['proveryayushchij'] is None
    with pytest.raises(Q.OcheredError):
        Q.priemka_verdikt(c, 'Z900', 'b1', 'PASS', SHA, PUNKTY, teper=T0 + 300)
    assert Q.vzyat_priemku(c, 'b1', teper=T0 + 300)['versiya'] == new['versiya']      # уборка внутри vzyat_priemku освободила окно


# --- вердикт ----------------------------------------------------------------------------------------------------------------------------------------

def test_verdikt_zapisyvaetsya_i_zadachu_ne_prinimaet(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 60)
    p = dict(PUNKTY, **{'8': 'N/A: SKIPPED нет'})
    v = Q.priemka_verdikt(c, 'Z900', 'b1', 'pass', SHA.upper(), p, teper=T0 + 600)
    assert v['itog'] == 'PASS' and v['sha'] == SHA and v['punkty']['8'] == 'N/A: SKIPPED нет'
    assert Q._zadacha(c, 'Z900')['sost'] == 'na_priemke'                      # принимает только ведущий
    st = c.execute("SELECT status, verdikt FROM priemka_proverka").fetchone()
    assert st['status'] == 'zakryta' and json.loads(st['verdikt'])['sha'] == SHA
    assert c.execute("SELECT tekst FROM sobytiya WHERE dejstvie='priemka-verdikt'").fetchone()[0] == f'PASS {SHA}'
    assert Q.vzyat_priemku(c, 'b1', teper=T0 + 700) is None and Q.priemka_perenaznachit(c, T0 + 99 * MIN) == []      # версия с вердиктом ждёт ведущего: повторно не отдаётся, не переназначается


@pytest.mark.parametrize('kw', [
    dict(itog='MAYBE'), dict(sha=''), dict(sha='xyz1234'), dict(sha='abc'),
    dict(punkty={str(i): 'ok' for i in range(1, 14)}), dict(punkty=dict(PUNKTY, **{'15': 'ok'})), dict(punkty=dict(PUNKTY, **{'3': 'да'})), dict(punkty=dict(PUNKTY, **{'3': 'N/A'})),
    dict(punkty=dict(PUNKTY, **{'3': 'N/A: '})), dict(punkty=dict(PUNKTY, **{'3': 'netu'})),          # PASS с «netu»
    dict(itog='CHANGES', prichina=''), dict(itog='CHANGES', prichina='   '),
])
def test_verdikt_nevalidnyj_otkaz(c, kw):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 60)
    args = dict(itog='PASS', sha=SHA, punkty=PUNKTY, prichina='')
    args.update(kw)
    with pytest.raises(Q.OcheredError):
        Q.priemka_verdikt(c, 'Z900', 'b1', args['itog'], args['sha'], args['punkty'], args['prichina'])
    assert c.execute("SELECT status FROM priemka_proverka").fetchone()['status'] == 'aktivna'


def test_changes_s_prichinoj_prinimaetsya(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 60)
    v = Q.priemka_verdikt(c, 'Z900', 'b1', 'CHANGES', SHA, dict(PUNKTY, **{'7': 'netu'}), 'нет теста на пункт 7')
    assert v['itog'] == 'CHANGES' and v['prichina'] == 'нет теста на пункт 7'


def test_verdikt_ne_ot_proveryayushchego(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 60)
    with pytest.raises(Q.OcheredError):
        Q.priemka_verdikt(c, 'Z900', 'b2', 'PASS', SHA, PUNKTY)


# --- сухо и обход -------------------------------------------------------------------------------------------------------------------------------------

def test_vybrat_ne_pishet_a_cli_suho_tozhe(c, capsys):
    sdana(c, 'Z900')
    do = c.execute('SELECT COUNT(*) FROM priemka_proverka').fetchone()[0], c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]
    assert Q.priemka_vybrat(c, 'b1')['z'] == 'Z900'
    assert Q.main(['vzyat-priemku', '--kto', 'b1', '--suho']) == 0
    assert 'сухо: получил бы Z900' in capsys.readouterr().out
    assert (c.execute('SELECT COUNT(*) FROM priemka_proverka').fetchone()[0], c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]) == do


def test_cli_polnyj_krug(c, capsys):
    sdana(c, 'Z900')
    assert Q.main(['vzyat-priemku', '--kto', 'b1']) == 0 and 'Z900' in capsys.readouterr().out
    assert Q.main(['priemka-priznak', '--kto', 'b1']) == 0 and 'отмечено' in capsys.readouterr().out
    ps = ';'.join(f'{i}=ok' for i in range(1, 14)) + ';14=N/A: нет ci'
    assert Q.main(['priemka-verdikt', 'Z900', '--kto', 'b1', '--itog', 'PASS', '--sha', SHA, '--punkty', ps]) == 0
    assert json.loads(capsys.readouterr().out)['punkty']['14'] == 'N/A: нет ci'
    assert Q.main(['priemka-spisok']) == 0 and json.loads(capsys.readouterr().out)['aktivno'] == 0


def test_obhod_perenaznachaet_i_suho_tolko_pokazyvaet(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    rows, osh = PZ.priemka_obhoda(T0 + 20 * MIN, suho=True)
    assert osh is None and [r['itog'] for r in rows if 'переназнач' in r['itog']] == ['сухо: переназначил бы проверку Z900 (было у b1: 20 мин без признаков работы)']
    assert c.execute("SELECT status FROM priemka_proverka").fetchone()['status'] == 'aktivna'
    rows, osh = PZ.priemka_obhoda(T0 + 20 * MIN)
    assert osh is None and any(r['itog'].startswith('проверка переназначена Z900') for r in rows)
    assert c.execute("SELECT status FROM priemka_proverka").fetchone()['status'] == 'perenaznachena'


def test_suho_na_baze_bez_tablicy_ne_padaet(mir):
    p = mir / 'staraya.sqlite'
    k = sqlite3.connect(p)
    k.executescript(Q.SCHEMA.split('CREATE TABLE IF NOT EXISTS priemka_proverka')[0])
    k.close()
    ro = Q.otkryt_chtenie(str(p))
    assert Q.priemka_perenaznachit(ro, T0, suho=True) == []


# --- Д1 глаза c6: признак работы ставит сам обход (след окна в ХОД и на панели) ---------------------------------------------------------------------

def hod(kto, t, tekst='работаю над проверкой'):
    """Строка ХОД «[ЧЧ:ММ] kto: …» по Лондону на момент t."""
    import datetime
    from zoneinfo import ZoneInfo
    return datetime.datetime.fromtimestamp(t, ZoneInfo('Europe/London')).strftime('[%H:%M] ') + f'{kto}: {tekst}'


def status(c):
    return [r['status'] for r in c.execute('SELECT status FROM priemka_proverka ORDER BY id')]


def test_pisal_v_hod_cherez_10_min_ne_perenaznachaetsya_a_molchit_16_perenaznachaetsya(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    ht = hod('b1', T0 + 10 * MIN)
    rows, osh = PZ.priemka_obhoda(T0 + 16 * MIN, hod_tekst=ht)
    assert osh is None and not [r for r in rows if 'переназнач' in r['itog']] and status(c) == ['aktivna']
    assert c.execute('SELECT priznak_t FROM priemka_proverka').fetchone()[0] == T0 + 10 * MIN      # время ЕГО строки, не «сейчас»
    PZ.priemka_obhoda(T0 + 24 * MIN, hod_tekst=ht)      # с его строки прошло 14 мин — ещё держим
    assert status(c) == ['aktivna']
    rows, osh = PZ.priemka_obhoda(T0 + 26 * MIN, hod_tekst=ht)      # 16 мин молчания
    assert any(r['itog'].startswith('проверка переназначена Z900') for r in rows) and status(c) == ['perenaznachena']


def test_molchit_16_min_perenaznachaetsya_bez_hod(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    rows, _ = PZ.priemka_obhoda(T0 + 16 * MIN, hod_tekst='')
    assert any('переназначена' in r['itog'] for r in rows) and status(c) == ['perenaznachena']


def test_chuzhaya_stroka_hod_ili_upominanie_okna_ne_priznak(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    ht = '\n'.join([hod('b2', T0 + 10 * MIN, 'работаю'), hod('b3', T0 + 10 * MIN, 'b1 проверяет Z900'), hod('b1x', T0 + 10 * MIN, 'нет')])
    PZ.priemka_obhoda(T0 + 16 * MIN, hod_tekst=ht)
    assert status(c) == ['perenaznachena']


def test_staraya_stroka_hod_starshe_15_min_ne_priznak(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 40 * MIN)
    PZ.priemka_obhoda(T0 + 56 * MIN, hod_tekst=hod('b1', T0 + 20 * MIN))      # строка за 36 мин до обхода
    assert status(c) == ['perenaznachena']


def test_zhivaya_panel_okna_priznak_a_prostoj_net(c):
    sdana(c, 'Z900')
    sdana(c, 'Z901')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    Q.vzyat_priemku(c, 'b2', teper=T0)
    stroki = [dict(okno='work:remlab-b1', vid='zanyat', minuty=None), dict(okno='work:remlab-b2', vid='prostoj', minuty=40)]
    PZ.priemka_obhoda(T0 + 20 * MIN, stroki=stroki)
    assert dict(c.execute('SELECT proveryayushchij, status FROM priemka_proverka').fetchall()) == {'b1': 'aktivna', 'b2': 'perenaznachena'}
    assert c.execute("SELECT priznak_t FROM priemka_proverka WHERE proveryayushchij='b1'").fetchone()[0] == T0 + 20 * MIN


def test_okno_tolko_chto_zakonchilo_prostoj_menshe_5_min_priznak(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    PZ.priemka_obhoda(T0 + 20 * MIN, stroki=[dict(okno='work:remlab-b1', vid='prostoj', minuty=3)])
    assert status(c) == ['aktivna']


def test_suho_priznak_nichego_ne_pishet_i_ne_vryot_pro_perenaznachenie(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    do = [tuple(r) for r in c.execute('SELECT * FROM priemka_proverka')], c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]
    rows, osh = PZ.priemka_obhoda(T0 + 20 * MIN, suho=True, hod_tekst=hod('b1', T0 + 12 * MIN))
    assert osh is None and not [r for r in rows if 'переназнач' in r['itog']]      # признак есть — «переназначил бы» не врёт
    assert ([tuple(r) for r in c.execute('SELECT * FROM priemka_proverka')], c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]) == do      # и ничего не записано
    rows, _ = PZ.priemka_obhoda(T0 + 20 * MIN, suho=True, hod_tekst='')
    assert [r for r in rows if 'переназнач' in r['itog']]


def test_priznak_nazad_ne_dvigaetsya(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    Q.priemka_priznak(c, 'b1', teper=T0 + 12 * MIN)
    Q.priemka_priznak(c, 'b1', teper=T0 + 5 * MIN)
    assert c.execute('SELECT priznak_t FROM priemka_proverka').fetchone()[0] == T0 + 12 * MIN


# --- Д2 глаза c6: одна сдача — один канал (s3 «Z-priemka» ИЛИ очередь проверок) --------------------------------------------------------------------

def test_sdacha_ushla_v_zadachu_priemku_s3_v_ocheredi_proverok_ne_ostayotsya(c):
    sdana(c, 'Z900', t=T0)
    sdana(c, 'Z901', t=T0 + 5)
    assert [x['z'] for x in Q.priemka_ochered(c)] == ['Z900', 'Z901']
    Q.dobavit(c, 'Z900-priemka', 3, kto=PZ.KTO, prioritet=3, tekst='[приёмка] Z900', teper=T0 + 900)      # s3 создала задачу-приёмку на эту сдачу
    assert [x['z'] for x in Q.priemka_ochered(c)] == ['Z901']      # по умолчанию — один канал: сдача ушла в s3-приёмку
    x = Q.vzyat_priemku(c, 'b1', teper=T0 + 1000)
    assert x['z'] == 'Z900'      # (s11) ГОТОВАЯ s3-приёмка сдачу не скрывает: проверку берёт s5, а s3-приёмка снимается — один путь на версию
    assert {r['z']: r['sost'] for r in Q.spisok(c, sost='snyata')}.get('Z900-priemka') == 'snyata'
    assert Q.vzyat_priemku(c, 'b2', teper=T0 + 1000)['z'] == 'Z901' and Q.vzyat_priemku(c, 'b3', teper=T0 + 1000) is None
    assert Q.priemka_sostoyanie(c)['hvost'] == 2


def test_staraya_gotovaya_s3_priemka_proshloj_sdachi_ne_snimaetsya_novoj_proverkoj(c):
    sdana(c, 'Z900', kto='a5', t=T0)
    Q.dobavit(c, 'Z900-priemka', 3, kto=PZ.KTO, prioritet=3, tekst='[приёмка] Z900', teper=T0 + 900)
    Q.vernut(c, 'Z900', 'r13', 'доработать', teper=T0 + 1000)
    Q.vzyat_z(c, 'a5', 'Z900', teper=T0 + 1100)
    Q.sdat(c, 'Z900', 'a5', 'снова', teper=T0 + 1200)
    assert Q.vzyat_priemku(c, 'b1', teper=T0 + 1300)['z'] == 'Z900'      # новая версия сдачи — проверка s5
    assert {r['z']: r['sost'] for r in Q.spisok(c)}.get('Z900-priemka') == 'gotova'      # приёмка про ПРЕЖНЮЮ сдачу — не наша: её снимет автоснятие s3, не s5


def test_id_sdachi_s5_v_pule_ne_pereseyaetsya_s_id_zadach_ocheredi(c):
    import vydacha_pula as VP
    sdana(c, 'Z900', t=T0)
    rows = VP.otkrytye(c, pvkl={'all'})
    s5 = [r for r in rows if r.get('s5')]
    assert len(s5) == 1 and s5[0]['z'] == 'Z900-priemka' and s5[0]['id'] >= 10 ** 9 and all(r['id'] < 10 ** 9 for r in rows if not r.get('s5'))


def test_vzyataya_oknom_s3_priemka_skryvaet_sdachu_ot_vzyat_priemku(c):
    sdana(c, 'Z900', t=T0)
    sdana(c, 'Z901', t=T0 + 5)
    Q.dobavit(c, 'Z900-priemka', 3, kto=PZ.KTO, prioritet=3, tekst='[приёмка] Z900', teper=T0 + 900)
    Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=T0 + 950)      # окно уже проверяет по s3 — вторая проверка той же версии не нужна
    assert Q.vzyat_priemku(c, 'b1', teper=T0 + 1000)['z'] == 'Z901' and Q.vzyat_priemku(c, 'b2', teper=T0 + 1000) is None


def test_posle_vozvrata_i_novoj_sdachi_zadacha_priemka_s3_prezhnyaya_i_sdacha_snova_v_ocheredi(c):
    sdana(c, 'Z900', kto='a5')
    Q.dobavit(c, 'Z900-priemka', 3, kto=PZ.KTO, prioritet=3, tekst='[приёмка] Z900', teper=T0 + 900)
    assert Q.priemka_ochered(c) == []
    Q.vernut(c, 'Z900', 'r13', 'доработать', teper=T0 + 1000)
    Q.vzyat_z(c, 'a5', 'Z900', teper=T0 + 1100)
    Q.sdat(c, 'Z900', 'a5', 'снова', teper=T0 + 1200)
    assert [x['z'] for x in Q.priemka_ochered(c)] == ['Z900']      # приёмка s3 — про прежнюю сдачу; новая сдача ждёт проверки


def test_priemka_ot_cheloveka_ili_chuzhogo_imeni_sdachu_ne_skryvaet(c):
    sdana(c, 'Z90', t=T0)
    Q.dobavit(c, 'Z90-priemka', 3, kto='dir', prioritet=3, tekst='ручная', teper=T0 + 900)      # без метки обхода — не канал s3
    Q.dobavit(c, 'Z900-priemka', 3, kto=PZ.KTO, prioritet=3, tekst='другая Z', teper=T0 + 901)      # Z900 ≠ Z90
    assert [x['z'] for x in Q.priemka_ochered(c)] == ['Z90']


# --- Д3 глаза c6: база только для чтения со старой схемой ---------------------------------------------------------------------------------------

def test_baza_tolko_dlya_chteniya_so_staroj_shemoj_ochered_vybor_sostoyanie_ne_padayut(c, mir):
    sdana(c, 'Z900')
    c.execute('DROP TABLE priemka_proverka')      # живая база до первой записи схемы s5
    ro = Q.otkryt_chtenie()
    assert [x['z'] for x in Q.priemka_ochered(ro)] == ['Z900']
    assert Q.priemka_vybrat(ro, 'b1')['z'] == 'Z900'
    assert Q.priemka_sostoyanie(ro) == dict(hvost=1, limit=10, aktivno=0, zhdut=['Z900'], proveryayut={})
    assert Q.priemka_aktivnye(ro) == [] and Q.priemka_perenaznachit(ro, T0, suho=True) == []
    rows, osh = PZ.priemka_obhoda(T0 + 20 * MIN, suho=True, hod_tekst=hod('b1', T0))
    assert osh is None


# --- Д4/Д5 глаза c6 -------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('vid', ['zakryt', 'mesto', 'sudo', 'dialog', 'vstavka', 'zhdet', 'hook', 'neizvestnyj'])
def test_d4_nerabochij_vid_okna_ne_priznak_proverka_perenaznachaetsya(c, vid):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    PZ.priemka_obhoda(T0 + 16 * MIN, stroki=[dict(okno='work:remlab-b1', vid=vid, minuty=None)])
    assert status(c) == ['perenaznachena']


@pytest.mark.parametrize('vid', ['zanyat', 'fon', 'vvod'])
def test_d4_rabochij_vid_okna_priznak(c, vid):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    PZ.priemka_obhoda(T0 + 16 * MIN, stroki=[dict(okno='work:remlab-b1', vid=vid, minuty=None)])
    assert status(c) == ['aktivna']


@pytest.mark.parametrize('vid', ['zakryt', 'mesto', 'sudo', 'dialog', 'vstavka', 'zhdet', 'hook'])
def test_d4_nerabochij_vid_s_malymi_minutami_tozhe_ne_priznak(c, vid):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    PZ.priemka_obhoda(T0 + 16 * MIN, stroki=[dict(okno='work:remlab-b1', vid=vid, minuty=2)])      # «минуты» относятся к простою, не к закрытому/диску/диалогу
    assert status(c) == ['perenaznachena']


def test_d4_prostoj_bez_minut_ne_priznak(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    PZ.priemka_obhoda(T0 + 16 * MIN, stroki=[dict(okno='work:remlab-b1', vid='prostoj', minuty=None)])
    assert status(c) == ['perenaznachena']


def test_d4_predel_90_min_bez_verdikta_perenaznachaet_dazhe_pri_zanyato(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    zanyat = [dict(okno='work:remlab-b1', vid='zanyat', minuty=None)]
    for k in range(5, 90, 5):
        PZ.priemka_obhoda(T0 + k * MIN, stroki=zanyat)
    assert status(c) == ['aktivna']      # 85 мин, признаки идут — ещё не предел
    rows, osh = PZ.priemka_obhoda(T0 + 89 * MIN, suho=True, stroki=zanyat)
    assert osh is None and not [r for r in rows if 'переназнач' in r['itog']] and status(c) == ['aktivna']
    rows, _ = PZ.priemka_obhoda(T0 + 91 * MIN, suho=True, stroki=zanyat)
    assert [r for r in rows if 'переназнач' in r['itog'] and 'без вердикта' in r['itog']] and status(c) == ['aktivna']      # сухо — только «переназначил бы», ничего не пишет
    rows, _ = PZ.priemka_obhoda(T0 + 91 * MIN, stroki=zanyat)
    assert [r for r in rows if 'без вердикта' in r['itog']] and status(c) == ['perenaznachena']
    assert Q.vzyat_priemku(c, 'b2', teper=T0 + 92 * MIN)['z'] == 'Z900'      # версия снова свободна


def test_d5_s5_vzyala_ranshe_s3_ne_sozdayot_priemku_ni_do_ni_posle_verdikta(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 1 * MIN)
    t = T0 + (PZ.PRIEMKA_MIN + 1) * MIN
    assert PZ.nuzhnye(c, Q, t) == []      # s5 уже проверяет — вторая проверка от s3 не нужна
    for st in ('zakryta', 'perenaznachena'):      # и после вердикта, и после переназначения: версию отдаёт s5
        c.execute('UPDATE priemka_proverka SET status=?', (st,))
        assert PZ.nuzhnye(c, Q, t) == []
    assert PZ.priemka_zadachami(c, Q, t, vkl={'all'}) == [] and not c.execute("SELECT 1 FROM zadachi WHERE z LIKE 'Z900-priemka%'").fetchone()


def test_d5_novaya_versiya_sdachi_snova_nuzhna_s3(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 1 * MIN)
    c.execute("UPDATE priemka_proverka SET status='zakryta'")
    Q.vernut(c, 'Z900', 'dir', 'доработать', teper=T0 + 30 * MIN)
    Q.vzyat_z(c, 'a1', 'Z900', teper=T0 + 31 * MIN)
    Q.sdat(c, 'Z900', 'a1', 'SHA abc123 · снова', teper=T0 + 40 * MIN)
    assert [x['z'] for x in PZ.nuzhnye(c, Q, T0 + 60 * MIN)] == ['Z900']      # проверка про прежнюю версию — не про эту


def test_d5_bez_tablicy_proverok_s3_ne_skipaetsya(c):
    sdana(c, 'Z900')
    c.execute('DROP TABLE priemka_proverka')
    assert Q.priemka_s5_est(c, 'Z900') is False
    assert [x['z'] for x in PZ.nuzhnye(c, Q, T0 + (PZ.PRIEMKA_MIN + 1) * MIN)] == ['Z900']


def test_d5_s3_prishla_ranshe_s5_ne_beryot_sdachu_obratnyj_poryadok(c):
    sdana(c, 'Z900')
    assert [x['imya'] for x in PZ.nuzhnye(c, Q, T0 + (PZ.PRIEMKA_MIN + 1) * MIN)] == ['Z900-priemka']
    PZ.priemka_zadachami(c, Q, T0 + (PZ.PRIEMKA_MIN + 1) * MIN, vkl={'all'})
    assert Q.priemka_ochered(c) == []      # s3-приёмка создана раньше — сдача ушла в неё, второго канала s5 нет (Д2)
