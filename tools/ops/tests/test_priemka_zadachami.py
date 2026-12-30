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
MIN = 60


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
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
    assert len(PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})) == 3
    assert len(PZ.priemka_zadachami(c, Q, T0 + 21 * MIN, vkl={'all'})) == 3
    assert len(PZ.priemka_zadachami(c, Q, T0 + 22 * MIN, vkl={'all'})) == 1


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
    assert 'не включено' in rows[0]['itog'] and nazv(c) == ['Z900']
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
    (mir / 'napr.txt').write_text('3\n', encoding='utf-8')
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
    assert 'priemka_obhoda(teper)' in src and 'priemka_obhoda(teper, suho=True)' in src
    assert O.modul_priemki() is PZ


def test_modul_ne_pishet_v_zhivye_puti():
    src = open(PZ.__file__, encoding='utf-8').read()
    assert 'ochered-rabochih.sqlite' not in src and '.local/state' not in src
