"""Z180-ochered-s3 (r14): приёмка задачами. Настоящая очередь (SQLite во временной папке), настоящие priemka_zadachami / vzyat / raspredelit. Живая очередь не трогается."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import priemka_zadachami as PZ  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 1_800_000_000
OKNA50 = {str(n): 50 for n in range(1, 8)}
MIN = 60


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    monkeypatch.setattr(PZ, 'PRIEMKA_VKL', str(tmp_path / 'priemka.txt'))
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def sdana(c, z, kto='a5', napr=3, t=T0, prioritet=3, rez='SHA abc123 · отчёт в logs'):
    """Задача добавлена, взята kto, сдана в момент t."""
    Q.dobavit(c, z, napr, kto='dir', prioritet=prioritet, tekst='бриф', teper=t - 3600)
    Q.vzyat_z(c, kto, z, teper=t - 1800)
    Q.sdat(c, z, kto, rez, teper=t)


def nazv(c):
    return [r['z'] for r in c.execute('SELECT z FROM zadachi ORDER BY id')]


def test_ne_ran_15_minut_priemki_net(c):
    sdana(c, 'Z900')
    assert PZ.priemka_zadachami(c, Q, T0 + 14 * MIN, vkl={'all'}) == []
    assert nazv(c) == ['Z900']


def test_cherez_15_minut_sozdayotsya_v_napravlenii_sdavshego(c):
    sdana(c, 'Z900', kto='a5', napr=3, prioritet=2)
    rows = PZ.priemka_zadachami(c, Q, T0 + 15 * MIN, vkl={'3'})
    assert [r['imya'] for r in rows] == ['Z900-priemka'] and rows[0]['itog'] == 'создана Z900-priemka'
    z = dict(Q._zadacha(c, 'Z900-priemka'))
    assert (z['napr'], z['prioritet'], z['sost']) == (3, 2, 'gotova')
    pervaya = z['tekst'].split('\n')[0]
    assert pervaya.startswith('[приёмка] Z900 · ') and 'a5' in pervaya
    assert 'SHA abc123' in z['tekst']
    assert c.execute("SELECT kto FROM sobytiya WHERE z='Z900-priemka' AND dejstvie='dobavlena'").fetchone()['kto'] == PZ.KTO


def test_bez_dublej_povtornye_kruga(c):
    sdana(c, 'Z900')
    for i in range(5):
        PZ.priemka_zadachami(c, Q, T0 + (15 + i) * MIN, vkl={'all'})
    assert nazv(c) == ['Z900', 'Z900-priemka']


def test_bez_dublya_dazhe_esli_priemku_uzhe_sdali_i_prinyali(c):
    sdana(c, 'Z900')
    PZ.priemka_zadachami(c, Q, T0 + 15 * MIN, vkl={'all'})
    Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=T0 + 16 * MIN)
    Q.sdat(c, 'Z900-priemka', 'a6', 'PASS', teper=T0 + 20 * MIN)
    Q.prinyat(c, 'Z900-priemka', 'r13', teper=T0 + 21 * MIN)
    assert PZ.priemka_zadachami(c, Q, T0 + 40 * MIN, vkl={'all'}) == []
    assert nazv(c) == ['Z900', 'Z900-priemka']


def test_priemku_priemki_ne_sozdayot(c):
    sdana(c, 'Z900')
    PZ.priemka_zadachami(c, Q, T0 + 15 * MIN, vkl={'all'})
    Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=T0 + 16 * MIN)
    Q.sdat(c, 'Z900-priemka', 'a6', 'PASS', teper=T0 + 17 * MIN)
    assert PZ.priemka_zadachami(c, Q, T0 + 60 * MIN, vkl={'all'}) == []
    assert 'Z900-priemka-priemka' not in nazv(c)


@pytest.mark.parametrize('kak', ['prinyata', 'vozvrashchena'])
def test_prinyatuyu_i_vozvrashchyonnuyu_ne_sozdayot(c, kak):
    sdana(c, 'Z900')
    if kak == 'prinyata':
        Q.prinyat(c, 'Z900', 'r13', teper=T0 + 5 * MIN)
    else:
        Q.vernut(c, 'Z900', 'r13', 'правь', teper=T0 + 5 * MIN)
    assert PZ.priemka_zadachami(c, Q, T0 + 60 * MIN, vkl={'all'}) == []
    assert nazv(c) == ['Z900']


def test_vzyatuyu_i_gotovuyu_ne_trogaet(c):
    Q.dobavit(c, 'Z901', 3, teper=T0)
    Q.dobavit(c, 'Z902', 3, teper=T0)
    Q.vzyat_z(c, 'a5', 'Z902', teper=T0)
    assert PZ.priemka_zadachami(c, Q, T0 + 600 * MIN, vkl={'all'}) == []


def test_posle_vozvrata_i_novoj_sdachi_novaya_priemka2(c):
    sdana(c, 'Z900', kto='a5')
    PZ.priemka_zadachami(c, Q, T0 + 15 * MIN, vkl={'all'})
    Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=T0 + 16 * MIN)
    Q.sdat(c, 'Z900-priemka', 'a6', 'CHANGES: ...', teper=T0 + 20 * MIN)
    Q.prinyat(c, 'Z900-priemka', 'r13', teper=T0 + 21 * MIN)
    Q.vernut(c, 'Z900', 'r13', 'правь', teper=T0 + 22 * MIN)      # приёмщик вернул
    Q.vzyat_z(c, 'a5', 'Z900', teper=T0 + 23 * MIN)
    Q.sdat(c, 'Z900', 'a5', 'SHA new', teper=T0 + 60 * MIN)
    assert PZ.priemka_zadachami(c, Q, T0 + 70 * MIN, vkl={'all'}) == []      # рано
    rows = PZ.priemka_zadachami(c, Q, T0 + 75 * MIN, vkl={'all'})
    assert [r['imya'] for r in rows] == ['Z900-priemka2']
    assert 'SHA new' in Q._zadacha(c, 'Z900-priemka2')['tekst']
    assert PZ.priemka_zadachami(c, Q, T0 + 80 * MIN, vkl={'all'}) == []


def test_desyat_sdannyh_desyat_priemok_bez_dublej(c):
    for i in range(10):
        sdana(c, f'Z{910 + i}', kto=f'a{i + 1}', napr=1 + i % 7)
    rows = PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    assert len(rows) == 10
    PZ.priemka_zadachami(c, Q, T0 + 25 * MIN, vkl={'all'})
    nm = nazv(c)
    assert len(nm) == 20 and len(set(nm)) == 20
    assert sum(1 for z in nm if z.endswith('-priemka')) == 10


def test_ne_bolshe_PRIEMKA_ZA_KRUG(c, monkeypatch):
    monkeypatch.setattr(PZ, 'PRIEMKA_ZA_KRUG', 3)
    for i in range(7):
        sdana(c, f'Z{920 + i}', kto=f'a{i + 1}')
    assert len(PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'}, okna=OKNA50)) == 3
    assert len(PZ.priemka_zadachami(c, Q, T0 + 21 * MIN, vkl={'all'}, okna=OKNA50)) == 3
    assert len(PZ.priemka_zadachami(c, Q, T0 + 22 * MIN, vkl={'all'}, okna=OKNA50)) == 1


def test_staruyu_sdachu_starshe_48_chasov_ne_trogaet(c):
    sdana(c, 'Z900')
    assert PZ.priemka_zadachami(c, Q, T0 + 49 * 3600, vkl={'all'}) == []


def test_suho_nichego_ne_pishet(c):
    sdana(c, 'Z900')
    rows = PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'}, suho=True)
    assert len(rows) == 1 and rows[0]['itog'].startswith('сухо: создал бы Z900-priemka')
    assert nazv(c) == ['Z900']


def test_napravlenie_ne_vklyucheno_sukho(c):
    sdana(c, 'Z900', napr=3)
    rows = PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'4'})
    assert len(rows) == 1 and rows[0]['itog'].startswith('сухо: направления не включены') and 'новых приёмок 1' in rows[0]['itog'] and nazv(c) == ['Z900']
    assert PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl=set())[0]['itog'].startswith('сухо')
    assert nazv(c) == ['Z900']


def test_obertka_na_chtenii_ne_pishet(c, mir):
    sdana(c, 'Z900')
    c.close()
    rows, osh = PZ.priemka_obhoda(T0 + 30 * MIN, suho=True)
    assert osh is None and len(rows) == 1
    c2 = Q.otkryt_chtenie()
    assert nazv(c2) == ['Z900']


def test_obertka_proglatyvaet_sboj(monkeypatch):
    monkeypatch.setattr(Q, 'otkryt', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('диск')))
    rows, osh = PZ.priemka_obhoda(T0)
    assert rows == [] and 'RuntimeError' in osh


def test_vklyuchyonnaya_obertka_sozdayot(c, mir):
    (mir / 'priemka.txt').write_text('3\n', encoding='utf-8')
    sdana(c, 'Z900', napr=3)
    c.close()
    rows, osh = PZ.priemka_obhoda(T0 + 20 * MIN)
    assert osh is None and rows[0]['itog'] == 'создана Z900-priemka'
    assert 'Z900-priemka' in nazv(Q.otkryt_chtenie())


# --- исполнитель не получает приёмку своей задачи -------------------------------------------------------------------------------------------

def test_vzyat_ne_daet_ispolnitelyu_ego_priemku(c):
    sdana(c, 'Z900', kto='a5', napr=3)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    assert Q.vzyat(c, 'a5', 3, teper=T0 + 21 * MIN) is None
    z = Q.vzyat(c, 'a6', 3, teper=T0 + 21 * MIN)
    assert z['z'] == 'Z900-priemka'


def test_vzyat_propuskaet_svoyu_priemku_i_beryot_sleduyushchuyu(c):
    sdana(c, 'Z900', kto='a5', napr=3, prioritet=1)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    Q.dobavit(c, 'Z950', 3, prioritet=5, teper=T0 + 21 * MIN)
    assert Q.vzyat(c, 'a5', 3, teper=T0 + 22 * MIN)['z'] == 'Z950'      # приоритет у приёмки выше, но она чужая для a5 в части исполнителя


def test_vzyat_z_otkazyvaet_ispolnitelyu(c):
    sdana(c, 'Z900', kto='a5')
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    assert Q.vzyat_z(c, 'a5', 'Z900-priemka', teper=T0 + 21 * MIN) is None
    assert Q._zadacha(c, 'Z900-priemka')['sost'] == 'gotova'
    assert Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=T0 + 21 * MIN)['ispolnitel'] == 'a6'


def test_ispolnitel_v_raznom_napisanii(c):
    sdana(c, 'Z900', kto='work:remlab-a5')
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    assert Q.vzyat(c, 'A5', 3, teper=T0 + 21 * MIN) is None


def test_obychnye_zadachi_nazvanie_s_priemka_v_seredine_ne_putaet(c):
    Q.dobavit(c, 'Z960-priemka-slovar', 3, teper=T0)
    assert Q.avtor_priemki(c, 'Z960-priemka-slovar') is None
    assert Q.vzyat(c, 'a5', 3, teper=T0 + 1)['z'] == 'Z960-priemka-slovar'


def test_avtor_priemki_netu_osnovnoj_zadachi(c):
    Q.dobavit(c, 'Z970-priemka', 3, teper=T0)      # основной Z970 нет — ограничения нет
    assert Q.avtor_priemki(c, 'Z970-priemka') is None
    assert Q.vzyat(c, 'a5', 3, teper=T0 + 1)['z'] == 'Z970-priemka'


# --- пул окон: тот же запрет ----------------------------------------------------------------------------------------------------------------

KONF = R.proverit_konfig({})
VED = {'1': ('router', 'рабочие:r13')}
RES = {'algor': dict(ozu_gb=4.0, nedelya_pct=10, okno5ch_pct=10)}


def _okno(kto, napr='3'):
    return dict(mashina='algor', okno=f'work:remlab-{kto}', vid='prostoj', minuty=30, last='', z='', napravlenie=napr, vedN=napr)


def test_pul_ne_daet_priemku_svoemu_oknu(c):
    sdana(c, 'Z900', kto='a5', napr=3)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    zad = VP.otkrytye(c)
    pr = [z for z in zad if z['z'] == 'Z900-priemka'][0]
    assert pr['ne_okno'] == 'a5'
    plan = R.raspredelit(zad, [_okno('a5')], VED, RES, KONF)
    assert [a['z'] for a in plan['naznacheniya']] == []
    plan2 = R.raspredelit(zad, [_okno('a5'), _okno('a6')], VED, RES, KONF)
    assert [(a['okno'], a['z']) for a in plan2['naznacheniya']] == [('algor work:remlab-a6', 'Z900-priemka')]


def test_pul_dayot_svoemu_oknu_druguyu_zadachu_pri_svoej_priemke_pervoj(c):
    sdana(c, 'Z900', kto='a5', napr=3, prioritet=1)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    Q.dobavit(c, 'Z951', 3, prioritet=5, teper=T0 + 21 * MIN)
    plan = R.raspredelit(VP.otkrytye(c), [_okno('a5')], VED, RES, KONF)
    assert [a['z'] for a in plan['naznacheniya']] == ['Z951']


def test_pul_rezerv_okno_bez_napravleniya_tozhe_ne_poluchaet_svoyu_priemku(c):
    sdana(c, 'Z900', kto='a5', napr=3)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    zad = VP.otkrytye(c)
    assert R.raspredelit(zad, [_okno('a5', napr=None)], VED, RES, KONF)['naznacheniya'] == []
    plan = R.raspredelit(zad, [_okno('a5', napr=None), _okno('a6', napr=None)], VED, RES, KONF)
    assert [a['okno'] for a in plan['naznacheniya']] == ['algor work:remlab-a6']


def test_pul_okno_drugogo_napravleniya_ne_beryot_svoyu_priemku_iz_minimuma(c):
    sdana(c, 'Z900', kto='a5', napr=3)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    zad = VP.otkrytye(c)
    assert R.raspredelit(zad, [_okno('a5', napr='4')], VED, RES, KONF)['naznacheniya'] == []
    plan = R.raspredelit(zad, [_okno('a5', napr='4'), _okno('a6', napr='4')], VED, RES, KONF)
    assert [(a['okno'], a['z']) for a in plan['naznacheniya']] == [('algor work:remlab-a6', 'Z900-priemka')]


def test_vtoraya_priemka2_tozhe_zakryta_dlya_ispolnitelya(c):
    sdana(c, 'Z900', kto='a5')
    PZ.priemka_zadachami(c, Q, T0 + 15 * MIN, vkl={'all'})
    Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=T0 + 16 * MIN)
    Q.sdat(c, 'Z900-priemka', 'a6', 'CHANGES', teper=T0 + 17 * MIN)
    Q.prinyat(c, 'Z900-priemka', 'r13', teper=T0 + 18 * MIN)
    Q.vernut(c, 'Z900', 'r13', 'правь', teper=T0 + 19 * MIN)
    Q.vzyat_z(c, 'a5', 'Z900', teper=T0 + 20 * MIN)
    Q.sdat(c, 'Z900', 'a5', 'SHA 2', teper=T0 + 30 * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 50 * MIN, vkl={'all'})
    assert Q.avtor_priemki(c, 'Z900-priemka2') == 'a5'
    assert Q.vzyat_z(c, 'a5', 'Z900-priemka2', teper=T0 + 51 * MIN) is None
    assert Q.vzyat(c, 'a5', 3, teper=T0 + 51 * MIN) is None


def test_suho_obertka_otkryvaet_ochered_tolko_na_chtenie(c, monkeypatch):
    sdana(c, 'Z900')
    c.close()

    def zapret(*a, **k):
        raise AssertionError('в сухом режиме очередь на запись не открывается')
    monkeypatch.setattr(Q, 'otkryt', zapret)
    rows, osh = PZ.priemka_obhoda(T0 + 30 * MIN, suho=True)
    assert osh is None and len(rows) == 1


# --- обход: вызов подключён -----------------------------------------------------------------------------------------------------------------

def test_obhod_vyzyvaet_modul_priemki():
    import inspect
    src = inspect.getsource(O)
    assert 'priemka_obhoda(teper, okna=okna_priemki(stroki, ved), stroki=stroki, hod_tekst=hod_tekst, prostoyat=prostoyat_priemki(stroki, ved))' in src and 'priemka_obhoda(teper, suho=True, okna=okna_priemki(stroki, ved), stroki=stroki, hod_tekst=hod_tekst, prostoyat=prostoyat_priemki(stroki, ved))' in src
    assert O.modul_priemki() is PZ


def test_modul_ne_pishet_v_zhivye_puti():
    src = open(PZ.__file__, encoding='utf-8').read()
    assert 'ochered-rabochih.sqlite' not in src
    assert all('priemka-napr.txt' in ln for ln in src.splitlines() if '.local/state' in ln)      # единственный путь вне репозитория — свой флаг


# --- s3b: предел готовых приёмок на направление ---------------------------------------------------------------------------------------------

def gotovye_priemki(c, napr=None):
    return sorted(r['z'] for r in c.execute("SELECT z, napr FROM zadachi WHERE sost IN ('gotova','vozvrashchena')") if r['z'].endswith('-priemka') and (napr is None or r['napr'] == napr))


@pytest.mark.parametrize('okna,ozhid', [({'3': 4}, 8), ({'3': 1}, 2), ({'3': 0}, 2), ({}, 2), (None, 2), ({'4': 9}, 2), ({'3': 20}, 40)])
def test_predel_okna_na_dva_no_ne_menshe_dvuh(okna, ozhid):
    assert PZ.predel(3, okna) == ozhid


def test_okna_po_napravleniyam_ne_schitaet_vedushchih_i_bez_napravleniya():
    stroki = [dict(mashina='algor', okno='work:remlab-a1', napravlenie='3'), dict(mashina='algor', okno='work:remlab-a2', napravlenie='3'),
              dict(mashina='router', okno='рабочие:r13', napravlenie='1'), dict(mashina='router', okno='рабочие:r14', napravlenie='1'),
              dict(mashina='algor', okno='work:remlab-a9', napravlenie=None), dict(mashina='algor', okno='work:remlab-a8', napravlenie='')]
    assert PZ.okna_po_napravleniyam(stroki, {'1': ('router', 'рабочие:r13')}) == {'3': 2, '1': 1}
    assert PZ.okna_po_napravleniyam(None, None) == {}


def test_predel_ne_bolshe_gotovyh_na_napravlenii(c):
    for i in range(6):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    rows = PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'}, okna={'3': 1})      # 1 окно × 2 = 2
    assert gotovye_priemki(c, 3) == ['Z980-priemka', 'Z981-priemka']      # старейшие сдачи — первыми
    assert sum(1 for r in rows if r['itog'].startswith('ждёт: у направления 3 уже 2 готовых приёмок (предел 2')) == 4
    PZ.priemka_zadachami(c, Q, T0 + 31 * MIN, vkl={'all'}, okna={'3': 1})
    assert len(gotovye_priemki(c, 3)) == 2      # повторный круг лишнего не создаёт
    Q.vzyat_z(c, 'a9', 'Z980-priemka', teper=T0 + 32 * MIN)      # окно взяло — готовых стало меньше
    PZ.priemka_zadachami(c, Q, T0 + 33 * MIN, vkl={'all'}, okna={'3': 1})
    assert gotovye_priemki(c, 3) == ['Z981-priemka', 'Z982-priemka']


def test_predel_bolshe_okon_bolshe_priemok(c):
    for i in range(6):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'}, okna={'3': 2})      # 4
    assert len(gotovye_priemki(c, 3)) == 4


def test_predel_bez_dannyh_ob_oknah_dva(c):
    for i in range(5):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'})
    assert len(gotovye_priemki(c, 3)) == 2


def test_predel_u_kazhdogo_napravleniya_svoj(c):
    for i in range(4):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    for i in range(4):
        sdana(c, f'Z99{i}', kto=f'b{i + 1}', napr=4, t=T0 + i * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'}, okna={'3': 1, '4': 2})
    assert (len(gotovye_priemki(c, 3)), len(gotovye_priemki(c, 4))) == (2, 4)


def test_predel_vzyatye_ne_schitayutsya(c):
    for i in range(4):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'}, okna={'3': 1})
    Q.vzyat_z(c, 'a9', 'Z980-priemka', teper=T0 + 31 * MIN)
    Q.vzyat_z(c, 'a8', 'Z981-priemka', teper=T0 + 31 * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 32 * MIN, vkl={'all'}, okna={'3': 1})
    assert gotovye_priemki(c, 3) == ['Z982-priemka', 'Z983-priemka']


def test_predel_v_suho_pokazyvaet_to_zhe_i_ne_pishet(c):
    for i in range(4):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    rows = PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'}, suho=True, okna={'3': 1})
    assert sum(1 for r in rows if r['itog'].startswith('сухо: создал бы')) == 2 and sum(1 for r in rows if r['itog'].startswith('ждёт')) == 2
    assert gotovye_priemki(c) == []


def test_predel_ne_vklyuchennoe_napravlenie_ne_pishet(c):
    for i in range(3):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'4'}, okna={'3': 1})
    assert gotovye_priemki(c) == []


# --- s3b: автоснятие ненужных готовых приёмок -----------------------------------------------------------------------------------------------

def _s_priemkoj(c, z='Z900', kto='a5', napr=3):
    sdana(c, z, kto=kto, napr=napr)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'}, okna=OKNA50)
    assert Q._zadacha(c, z + '-priemka')['sost'] == 'gotova'


def test_snyatie_esli_ishodnaya_prinyata(c):
    _s_priemkoj(c)
    Q.prinyat(c, 'Z900', 'r13', teper=T0 + 21 * MIN)
    rows = PZ.priemka_zadachami(c, Q, T0 + 22 * MIN, vkl={'all'}, okna=OKNA50)
    assert [r['itog'] for r in rows] == ['снята Z900-priemka (исходная Z900 уже «prinyata»)']
    assert Q._zadacha(c, 'Z900-priemka')['sost'] == 'snyata'
    ev = c.execute("SELECT kto, tekst FROM sobytiya WHERE z='Z900-priemka' AND dejstvie='snyata'").fetchone()
    assert ev['kto'] == PZ.KTO and 'не нужна' in ev['tekst']
    assert PZ.priemka_zadachami(c, Q, T0 + 23 * MIN, vkl={'all'}, okna=OKNA50) == []      # второй раз — нечего


def test_snyatie_esli_ishodnaya_vozvrashchena(c):
    _s_priemkoj(c)
    Q.vernut(c, 'Z900', 'r13', 'правь', teper=T0 + 21 * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 22 * MIN, vkl={'all'}, okna=OKNA50)
    assert Q._zadacha(c, 'Z900-priemka')['sost'] == 'snyata'


def test_snyatie_esli_ishodnaya_snyata(c):
    Q.dobavit(c, 'Z901', 3, teper=T0)
    Q.dobavit(c, 'Z901-priemka', 3, kto='obhod', teper=T0)      # приёмка есть, исходную потом сняли (она ещё gotova → snyat)
    Q.snyat(c, 'Z901', 'dir', 'ложная', teper=T0 + MIN)
    PZ.priemka_zadachami(c, Q, T0 + 5 * MIN, vkl={'all'}, okna=OKNA50)
    assert Q._zadacha(c, 'Z901-priemka')['sost'] == 'snyata'


def test_ne_snimaet_priemku_zhdushchey_sdachi(c):
    _s_priemkoj(c)
    assert PZ.ustarevshie(c, Q) == []
    PZ.priemka_zadachami(c, Q, T0 + 25 * MIN, vkl={'all'}, okna=OKNA50)
    assert Q._zadacha(c, 'Z900-priemka')['sost'] == 'gotova'


def test_ne_snimaet_vzyatuyu_priemku(c):
    _s_priemkoj(c)
    Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=T0 + 21 * MIN)
    Q.prinyat(c, 'Z900', 'r13', teper=T0 + 22 * MIN)
    assert PZ.priemka_zadachami(c, Q, T0 + 23 * MIN, vkl={'all'}, okna=OKNA50) == []
    assert Q._zadacha(c, 'Z900-priemka')['sost'] == 'vzyata'


def test_snimaet_staruyu_priemku_esli_est_novaya_s_bolshim_nomerom(c):
    _s_priemkoj(c)      # Z900-priemka осталась готовой, а исходную вернули и сдали заново → создана -priemka2
    Q.vernut(c, 'Z900', 'r13', 'правь', teper=T0 + 21 * MIN)
    Q.vzyat_z(c, 'a5', 'Z900', teper=T0 + 22 * MIN)
    Q.sdat(c, 'Z900', 'a5', 'SHA 2', teper=T0 + 30 * MIN)
    assert [x[0] for x in PZ.ustarevshie(c, Q)] == []      # исходная снова «на приёмке», новой с большим номером ещё нет
    PZ.priemka_zadachami(c, Q, T0 + 50 * MIN, vkl={'all'}, okna=OKNA50)      # круг 1: создана -priemka2
    assert Q._zadacha(c, 'Z900-priemka2')['sost'] == 'gotova' and Q._zadacha(c, 'Z900-priemka')['sost'] == 'gotova'
    PZ.priemka_zadachami(c, Q, T0 + 55 * MIN, vkl={'all'}, okna=OKNA50)      # круг 2: старая лишняя снята
    assert Q._zadacha(c, 'Z900-priemka2')['sost'] == 'gotova' and Q._zadacha(c, 'Z900-priemka')['sost'] == 'snyata'


def test_snyatie_suho_ne_pishet(c):
    _s_priemkoj(c)
    Q.prinyat(c, 'Z900', 'r13', teper=T0 + 21 * MIN)
    rows = PZ.priemka_zadachami(c, Q, T0 + 22 * MIN, vkl={'all'}, suho=True, okna=OKNA50)
    assert rows[0]['itog'].startswith('сухо: снял бы Z900-priemka')
    assert Q._zadacha(c, 'Z900-priemka')['sost'] == 'gotova'


def test_snyatie_ne_vklyuchennoe_napravlenie_ne_pishet(c):
    _s_priemkoj(c, napr=3)
    Q.prinyat(c, 'Z900', 'r13', teper=T0 + 21 * MIN)
    rows = PZ.priemka_zadachami(c, Q, T0 + 22 * MIN, vkl={'4'}, okna=OKNA50)
    assert len(rows) == 1 and 'снятий 1' in rows[0]['itog'] and Q._zadacha(c, 'Z900-priemka')['sost'] == 'gotova'


def test_snyatie_osvobozhdaet_mesto_pod_predel(c):
    for i in range(4):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'}, okna={'3': 1})
    assert gotovye_priemki(c) == ['Z980-priemka', 'Z981-priemka']
    Q.prinyat(c, 'Z980', 'r13', teper=T0 + 31 * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 32 * MIN, vkl={'all'}, okna={'3': 1})
    assert gotovye_priemki(c) == ['Z981-priemka', 'Z982-priemka']      # Z980-priemka снята, на её место — следующая


def test_snyatie_v_suho_osvobozhdaet_mesto_v_predele_tolko_na_pokaz(c):
    for i in range(4):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'}, okna={'3': 1})
    Q.prinyat(c, 'Z980', 'r13', teper=T0 + 31 * MIN)
    rows = PZ.priemka_zadachami(c, Q, T0 + 32 * MIN, vkl={'all'}, suho=True, okna={'3': 1})
    itogi = [r['itog'] for r in rows if r['itog'].startswith('сухо')]
    assert len(itogi) == 2 and itogi[0].startswith('сухо: снял бы Z980-priemka') and itogi[1].startswith('сухо: создал бы Z982-priemka')
    assert gotovye_priemki(c) == ['Z980-priemka', 'Z981-priemka']


def test_okna_priemki_v_obhode_ne_roniaet_obhod(monkeypatch):
    assert O.okna_priemki([dict(mashina='m', okno='o', napravlenie='3')], {}) == {'3': 1}
    monkeypatch.setattr(PZ, 'okna_po_napravleniyam', lambda *a: (_ for _ in ()).throw(KeyError('x')))
    assert O.okna_priemki([], {}) is None


# --- s3b: дефекты чужого глаза c6 (Д1 квота после фильтра, Д2 автор из журнала, метка приёмки) --------------------------------------------

def test_D1_nevklyuchyonnye_ne_edyat_kvotu_kruga(c, monkeypatch):
    monkeypatch.setattr(PZ, 'PRIEMKA_ZA_KRUG', 3)
    for i in range(5):
        sdana(c, f'Z8{i}0', kto=f'b{i}', napr=4, t=T0 + i)
    sdana(c, 'Z900', kto='a5', napr=3, t=T0 + 100)
    rows = PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'3'}, okna=OKNA50)
    assert 'Z900-priemka' in nazv(c)
    assert not any(z.endswith('-priemka') and z != 'Z900-priemka' for z in nazv(c))
    ne_vkl = [r for r in rows if 'не включены' in r['itog']]
    assert len(ne_vkl) == 1 and 'новых приёмок 5' in ne_vkl[0]['itog'] and ne_vkl[0]['napr'] == '4'
    assert sum(1 for r in rows) == 2      # одна строка включённого + одна сводная, не по строке на задачу


def test_D1_kvota_rezhet_tolko_vklyuchyonnye(c, monkeypatch):
    monkeypatch.setattr(PZ, 'PRIEMKA_ZA_KRUG', 2)
    for i in range(4):
        sdana(c, f'Z7{i}0', kto=f'a{i}', napr=3, t=T0 + i)
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'3'}, okna=OKNA50)
    assert len(gotovye_priemki(c, 3)) == 2


def test_D1_net_nevklyuchyonnyh_net_svodnoj_stroki(c):
    sdana(c, 'Z900', napr=3)
    rows = PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'3'}, okna=OKNA50)
    assert [r['itog'] for r in rows] == ['создана Z900-priemka']


def test_D1_nevklyuchyonnye_snyatiya_tozhe_odnoj_strokoj(c):
    for i in range(3):
        sdana(c, f'Z9{i}0', kto=f'a{i}', napr=4)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'}, okna=OKNA50)
    for i in range(3):
        Q.prinyat(c, f'Z9{i}0', 'r13', teper=T0 + 21 * MIN)
    rows = PZ.priemka_zadachami(c, Q, T0 + 22 * MIN, vkl={'3'}, okna=OKNA50)
    assert len(rows) == 1 and 'снятий 3' in rows[0]['itog']
    assert all(Q._zadacha(c, f'Z9{i}0-priemka')['sost'] == 'gotova' for i in range(3))


def test_D2_okno_sdavshee_ne_beryot_priemku_posle_vozvrata(c):
    sdana(c, 'Z900', kto='a5', napr=3)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'}, okna=OKNA50)
    Q.vernut(c, 'Z900', 'r13', 'правь', teper=T0 + 21 * MIN)
    assert Q._zadacha(c, 'Z900')['ispolnitel'] is None      # поле стёрто — автор берётся из журнала
    assert Q.avtor_priemki(c, 'Z900-priemka') == 'a5'
    assert Q.vzyat_z(c, 'a5', 'Z900-priemka', teper=T0 + 22 * MIN) is None
    assert Q.vzyat(c, 'a5', 3, teper=T0 + 22 * MIN)['z'] == 'Z900'      # свою возвращённую работу доделывать можно
    assert Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=T0 + 23 * MIN)['ispolnitel'] == 'a6'


def test_D2_avtor_posle_osvobozhdeniya_i_novoj_sdachi_drugim_oknom(c):
    sdana(c, 'Z900', kto='a5', napr=3)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'}, okna=OKNA50)
    Q.vernut(c, 'Z900', 'r13', 'правь', teper=T0 + 21 * MIN)
    Q.vzyat_z(c, 'a6', 'Z900', teper=T0 + 22 * MIN + Q.VOZVRAT_AVTORU_MIN * 60)      # s32: чужому окну — после срока автора
    Q.sdat(c, 'Z900', 'a6', 'SHA 2', teper=T0 + 40 * MIN + Q.VOZVRAT_AVTORU_MIN * 60)
    PZ.priemka_zadachami(c, Q, T0 + 60 * MIN + Q.VOZVRAT_AVTORU_MIN * 60, vkl={'all'}, okna=OKNA50)
    assert Q.avtor_priemki(c, 'Z900-priemka') == 'a5'      # старая приёмка — сдача a5
    assert Q.avtor_priemki(c, 'Z900-priemka2') == 'a6'     # новая — сдача a6
    assert Q.vzyat_z(c, 'a6', 'Z900-priemka2', teper=T0 + 61 * MIN) is None
    assert Q.vzyat_z(c, 'a5', 'Z900-priemka2', teper=T0 + 61 * MIN)['ispolnitel'] == 'a5'


def test_metka_obychnaya_zadacha_s_pohozhim_imenem_ne_priemka(c):
    Q.dobavit(c, 'Z700', 3, teper=T0)
    Q.dobavit(c, 'Z700-priemka', 3, kto='dir', teper=T0)      # человеческая задача, не от обхода
    assert Q.eto_priemka(c, 'Z700-priemka') is False and Q.avtor_priemki(c, 'Z700-priemka') is None
    sdana(c, 'Z701', kto='a5', napr=3)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'}, okna=OKNA50)
    assert Q.eto_priemka(c, 'Z701-priemka') is True


def test_metka_cheloveskaya_priemka_ne_snimaetsya_i_ne_schitaetsya(c):
    sdana(c, 'Z700', kto='a5', napr=3)
    Q.dobavit(c, 'Z700-priemka', 3, kto='dir', teper=T0 + MIN)
    Q.prinyat(c, 'Z700', 'r13', teper=T0 + 2 * MIN)
    assert PZ.ustarevshie(c, Q) == []
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'}, okna={'3': 1})
    assert Q._zadacha(c, 'Z700-priemka')['sost'] == 'gotova'


def test_metka_zadacha_s_imenem_priemka_sdannaya_ne_poluchaet_svoyu_priemku(c):
    Q.dobavit(c, 'Z700-priemka', 3, kto='dir', teper=T0 - 3600)      # Z180-ochered-s36: человеческая «-priemka» сдана → приёмки приёмки нет (вердикт принимает ведущий)
    Q.vzyat_z(c, 'a5', 'Z700-priemka', teper=T0 - 1800)
    Q.sdat(c, 'Z700-priemka', 'a5', 'SHA', teper=T0)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'}, okna=OKNA50)
    assert 'Z700-priemka-priemka' not in nazv(c)


def test_snyat_ne_udalsya_stroka_oshibki(c, monkeypatch):
    _s_priemkoj(c)
    Q.prinyat(c, 'Z900', 'r13', teper=T0 + 21 * MIN)

    def plokho(*a, **k):
        raise Q.OcheredError('занята')
    monkeypatch.setattr(Q, 'snyat', plokho)
    rows = PZ.priemka_zadachami(c, Q, T0 + 22 * MIN, vkl={'all'}, okna=OKNA50)
    assert rows[0]['itog'] == 'не снята: занята' and Q._zadacha(c, 'Z900-priemka')['sost'] == 'gotova'


def test_obertka_peredayot_okna_v_predel(c, mir):
    (mir / 'priemka.txt').write_text('3\n', encoding='utf-8')
    for i in range(4):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i)
    c.close()
    rows, osh = PZ.priemka_obhoda(T0 + 30 * MIN, okna={'3': 1})
    assert osh is None and sum(1 for r in rows if r['itog'].startswith('создана')) == 2
    rows, osh = PZ.priemka_obhoda(T0 + 31 * MIN, okna={'3': 2})
    assert osh is None and sum(1 for r in rows if r['itog'].startswith('создана')) == 2


def test_predel_ne_schitaet_chelovecheskuyu_zadachu_s_imenem_priemka(c):
    Q.dobavit(c, 'Z700-priemka', 3, kto='dir', teper=T0)      # готова, но не от обхода
    for i in range(2):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i)
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'}, okna={'3': 1})
    assert [z for z in gotovye_priemki(c, 3) if z != 'Z700-priemka'] == ['Z980-priemka', 'Z981-priemka']


# --- s3c: свой флаг включения (priemka-napr.txt), vydacha-napr.txt приёмку не включает ------------------------------------------------------

def _flag(mir, tekst):
    (mir / 'priemka.txt').write_text(tekst, encoding='utf-8')
    return PZ.vkl_priemki()


@pytest.mark.parametrize('tekst,ozhid', [('1', {'1'}), ('1\n', {'1'}), ('1 3', {'1', '3'}), ('1 1', {'1'}), ('1\n3\n', {'1', '3'}), ('all all', {'all'}), ('1,3', set()), ('1, 3', set()), ('all,3', set()), ('all 3', set()), ('3 all', set()), ('1 all 3', set()), ('all\n1', set()), ('all', {'all'}), ('ALL\n', {'all'}), (' 7 \n', {'7'}),
                                         ('', set()), ('   \n', set()), ('on', set()), ('1 on', set()), ('13', set()), ('8', set()), ('0', set()), ('1x', set()), ('all 9', set()),
                                         ('# 1', set())])
def test_flag_priemki_tolko_chistye_nomera(mir, tekst, ozhid):
    assert _flag(mir, tekst) == ozhid


def test_flag_priemki_net_faila_ili_nechitaemyj_vyklyuchen(mir):
    assert PZ.vkl_priemki() is None
    (mir / 'priemka.txt').write_bytes(b'\xff\xfe\x00')
    assert PZ.vkl_priemki() in (None, set())


def test_vydacha_napr_all_priemku_ne_vklyuchaet(c, mir):
    (mir / 'napr.txt').write_text('all\n', encoding='utf-8')      # так сейчас на router: выдача кодом включена везде
    sdana(c, 'Z900', napr=1)
    c.close()
    rows, osh = PZ.priemka_obhoda(T0 + 30 * MIN)
    assert osh is None and len(rows) == 1 and rows[0]['itog'].startswith('сухо: направления не включены в priemka-napr')
    assert nazv(Q.otkryt_chtenie()) == ['Z900']


def test_flag_priemki_1_vklyuchaet_tolko_pervoe(c, mir):
    (mir / 'priemka.txt').write_text('1\n', encoding='utf-8')
    sdana(c, 'Z900', napr=1)
    sdana(c, 'Z901', kto='a6', napr=3)
    c.close()
    rows, osh = PZ.priemka_obhoda(T0 + 30 * MIN)
    assert osh is None
    assert 'Z900-priemka' in nazv(Q.otkryt_chtenie()) and 'Z901-priemka' not in nazv(Q.otkryt_chtenie())
    assert any('новых приёмок 1' in r['itog'] for r in rows)


def test_flag_priemki_posle_otkata_pustoj_fajl_nichego_ne_pishet(c, mir):
    (mir / 'priemka.txt').write_text('1\n', encoding='utf-8')
    sdana(c, 'Z900', napr=1)
    c.close()
    PZ.priemka_obhoda(T0 + 20 * MIN)
    (mir / 'priemka.txt').write_text('', encoding='utf-8')
    c2 = Q.otkryt()
    sdana(c2, 'Z901', kto='a6', napr=1, t=T0 + 25 * MIN)
    c2.close()
    PZ.priemka_obhoda(T0 + 60 * MIN)
    assert nazv(Q.otkryt_chtenie()) == ['Z900', 'Z900-priemka', 'Z901']


# --- Z180-ochered-s30: предел = максимум(окон × 2, простаивающих ≥10 мин + 2); за круг ≤10; старшие первыми; итоговая строка ----------------------------------

@pytest.mark.parametrize('okna,prost,ozhid', [({'3': 5}, {'3': 6}, 10), ({'3': 2}, {'3': 6}, 8), ({'3': 5}, {'3': 2}, 10), (None, {'3': 4}, 6), ({'3': 1}, {'4': 9}, 2), ({'3': 3}, {}, 6), ({'3': 3}, None, 6), ({'3': 3}, {'3': 0}, 6)])
def test_s30_predel_maksimum_okon_i_prostoyaschih(okna, prost, ozhid):
    assert PZ.predel(3, okna, prost) == ozhid


def test_s30_prostoyat_schitaet_tolko_prostoj_ot_10_min_ne_vedushchih():
    def s(okno, vid='prostoj', minuty=10, napr='3', mashina='algor'):
        return dict(mashina=mashina, okno=okno, vid=vid, minuty=minuty, napravlenie=napr)
    stroki = [s('work:remlab-a1', minuty=10), s('work:remlab-a2', minuty=9), s('work:remlab-a3', minuty=40), s('work:remlab-a4', vid='zanyat', minuty=None),
              s('work:remlab-a5', minuty=None), s('work:remlab-a6', napr=None), s('work:remlab-a7', napr=''), s('рабочие:r13', mashina='router', minuty=99), s('work:remlab-b1', napr='4', minuty=11)]
    assert PZ.prostoyat_po_napravleniyam(stroki, {'1': ('router', 'рабочие:r13')}) == {'3': 2, '4': 1}
    assert PZ.prostoyat_po_napravleniyam(None, None) == {}


def test_s30_dvadcat_sdannyh_shest_prostoyaschih_polozheno_10_starshie_pervymi_ne_avtoru(c):
    for i in range(20):
        sdana(c, f'Z8{i:02d}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    svodka = []
    rows = PZ.priemka_zadachami(c, Q, T0 + 60 * MIN, vkl={'all'}, okna={'3': 5}, prostoyat={'3': 6}, svodka=svodka)
    assert gotovye_priemki(c, 3) == [f'Z8{i:02d}-priemka' for i in range(10)]      # положено 10, самые старые сдачи
    assert [r['itog'] for r in svodka] == ['сдано 20 / положено 10 / ждёт предела 10 · готовых приёмок 10, простаивает окон 6']
    for i in range(10):      # автор своей приёмки не получает; чужое окно — получает
        assert Q.vzyat_z(c, f'a{i + 1}', f'Z8{i:02d}-priemka', teper=T0 + 61 * MIN) is None
        assert Q.vzyat_z(c, 'b1', f'Z8{i:02d}-priemka', teper=T0 + 61 * MIN)['ispolnitel'] == 'b1'
        Q.osvobodit(c, f'Z8{i:02d}-priemka', 'b1', teper=T0 + 62 * MIN + i * 600)


def test_s30_prostoyat_podnimaet_predel_vyshe_okon(c):
    for i in range(12):
        sdana(c, f'Z8{i:02d}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 60 * MIN, vkl={'all'}, okna={'3': 2})      # окон 2 → предел 4
    assert len(gotovye_priemki(c, 3)) == 4
    PZ.priemka_zadachami(c, Q, T0 + 61 * MIN, vkl={'all'}, okna={'3': 2}, prostoyat={'3': 6})      # 6 стоят → 8
    assert len(gotovye_priemki(c, 3)) == 8
    PZ.priemka_zadachami(c, Q, T0 + 62 * MIN, vkl={'all'}, okna={'3': 2}, prostoyat={'3': 6})
    assert len(gotovye_priemki(c, 3)) == 8      # дальше предела нет


def test_s30_za_krug_ne_bolshe_10_novyh(c):
    assert PZ.PRIEMKA_ZA_KRUG == 10
    for i in range(25):
        sdana(c, f'Z8{i:02d}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    svodka = []
    PZ.priemka_zadachami(c, Q, T0 + 90 * MIN, vkl={'all'}, okna={'3': 50}, svodka=svodka)
    assert len(gotovye_priemki(c, 3)) == 10      # предел 100, но круг режет до 10
    assert svodka[0]['itog'].startswith('сдано 25 / положено 100 / ждёт предела 0 / ждёт круга 15')
    PZ.priemka_zadachami(c, Q, T0 + 91 * MIN, vkl={'all'}, okna={'3': 50})
    assert len(gotovye_priemki(c, 3)) == 20      # следующий круг — ещё 10, старшие первыми
    assert gotovye_priemki(c, 3)[:3] == ['Z800-priemka', 'Z801-priemka', 'Z802-priemka']


def test_s30_suho_svodka_est_nichego_ne_pishet(c):
    for i in range(5):
        sdana(c, f'Z8{i:02d}', kto=f'a{i + 1}', napr=3, t=T0 + i * MIN)
    svodka = []
    PZ.priemka_zadachami(c, Q, T0 + 60 * MIN, vkl={'all'}, suho=True, okna={'3': 1}, prostoyat={'3': 4}, svodka=svodka)
    assert gotovye_priemki(c, 3) == []
    assert svodka[0]['itog'].startswith('сдано 5 / положено 6 / ждёт предела 0')


def test_s30_svodka_tolko_vklyuchennye_napravleniya_i_bez_spiska_rows_ne_menyaetsya(c):
    sdana(c, 'Z800', kto='a1', napr=3, t=T0)
    sdana(c, 'Z810', kto='b1', napr=4, t=T0)
    svodka = []
    PZ.priemka_zadachami(c, Q, T0 + 60 * MIN, vkl={'3'}, svodka=svodka)
    assert [r['napr'] for r in svodka] == ['3']
    assert PZ.priemka_zadachami(c, Q, T0 + 61 * MIN, vkl={'3'}) is not None      # svodka не передан — работает как раньше


def test_s30_obertka_peredayot_prostoyat_i_dobavlyaet_svodku(c, mir):
    (mir / 'priemka.txt').write_text('3\n', encoding='utf-8')
    for i in range(8):
        sdana(c, f'Z98{i}', kto=f'a{i + 1}', napr=3, t=T0 + i)
    c.close()
    rows, osh = PZ.priemka_obhoda(T0 + 30 * MIN, okna={'3': 1}, prostoyat={'3': 5})      # max(2, 5+2) = 7
    assert osh is None and sum(1 for r in rows if r['itog'].startswith('создана')) == 7
    assert rows[-1]['itog'].startswith('сдано 8 / положено 7 / ждёт предела 1') and rows[-1]['z'] == '—'


def test_s30_pul_ne_daet_priemku_vedushchemu_oknu(c):
    sdana(c, 'Z900', kto='a5', napr=1)
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    zad = VP.otkrytye(c)
    ved_okno = dict(mashina='router', okno='рабочие:r13', vid='prostoj', minuty=30, last='', z='', napravlenie='1', vedN='1')      # окно ведущего №1 (VED)
    assert R.raspredelit(zad, [ved_okno], VED, RES, KONF)['naznacheniya'] == []
    plan = R.raspredelit(zad, [ved_okno, _okno('a6', napr='1')], VED, RES, KONF)
    assert [(a['okno'], a['z']) for a in plan['naznacheniya']] == [('algor work:remlab-a6', 'Z900-priemka')]
