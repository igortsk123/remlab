"""Z180-ochered-s11 (c8): стыковка приёмки s5 (vzyat_priemku / priemka_proverka) и s10 (вердикты ведущему, эскалации 10/20 мин) и подключение пула окон.
Настоящая очередь (SQLite во временной папке), настоящие ochered_rabochih / priemka_zadachami / priemka_verdikty / vydacha_pula / raspredelenie_okon; живая очередь, ~/.local и tmux не трогаются
(подставные — запуск в окно и время)."""
import datetime as dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import priemka_verdikty as V  # noqa: E402
import priemka_zadachami as PZ  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 1_800_000_000
MIN = 60
PUNKTY = {str(i): 'ok' for i in range(1, 15)}
SHA = 'abcdef1234567'
VED = {'3': ('router', 'rab:v3'), '5': ('router', 'rab:v5')}


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(PZ, 'PRIEMKA_VKL', str(tmp_path / 'priemka.txt'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def sdana(c, z, kto='a1', napr=3, t=T0, prioritet=3):
    Q.dobavit(c, z, napr, kto='dir', prioritet=prioritet, tekst='бриф', teper=t - 3600)
    Q.vzyat_z(c, kto, z, teper=t - 1800)
    Q.sdat(c, z, kto, 'SHA abc123 · отчёт', teper=t)


def zakryta_s5(c, z='Z900', kto_pr='b1', itog='PASS', t_sdachi=T0, t_verdikta=T0 + 20 * MIN, napr=3, kto='a1'):
    """Z сдана в t_sdachi, окно kto_pr взяло её через vzyat_priemku и закрыло вердиктом в t_verdikta (путь s5)."""
    sdana(c, z, kto=kto, napr=napr, t=t_sdachi)
    assert Q.vzyat_priemku(c, kto_pr, teper=t_sdachi + 16 * MIN)['z'] == z
    Q.priemka_verdikt(c, z, kto_pr, itog, SHA, PUNKTY, 'нет теста' if itog == 'CHANGES' else '', teper=t_verdikta)


def zakryta_s3(c, z, napr=3, kto='a1', t_sdachi=T0, t_verdikta=T0 + 20 * MIN, tekst='✔ PASS · SHA abc'):
    sdana(c, z, kto=kto, napr=napr, t=t_sdachi)
    PZ.priemka_zadachami(c, Q, t_sdachi + 15 * MIN, vkl={'all'})
    imya = [r['z'] for r in c.execute("SELECT z FROM zadachi WHERE z GLOB ? ORDER BY id", (z + '-priemka*',))][-1]
    Q.vzyat_z(c, 'a6', imya, teper=t_sdachi + 16 * MIN)
    Q.sdat(c, imya, 'a6', tekst, teper=t_verdikta)
    return imya


class Zapusk:
    def __init__(self, rc=0):
        self.vyzovy, self.rc = [], rc

    def __call__(self, mashina, komanda, vhod):
        self.vyzovy.append((mashina, komanda))
        return self.rc


def snimok(c):
    return ([tuple(r) for r in c.execute('SELECT * FROM zadachi ORDER BY id')], [tuple(r) for r in c.execute('SELECT * FROM sobytiya ORDER BY id')],
            [tuple(r) for r in c.execute('SELECT * FROM priemka_proverka ORDER BY id')])


# ── второй источник вердиктов: закрытые проверки s5 ──────────────────────────────────────────────────────────────────────────────────────────────
def test_verdikt_s5_pass_popadaet_v_verdikty(c):
    zakryta_s5(c, 'Z900', 'b1', 'PASS')
    vs = V.verdikty(c, Q, T0 + 30 * MIN)
    assert len(vs) == 1
    v = vs[0]
    assert (v['z'], v['napr'], v['itog'], v['kto'], v['istochnik']) == ('Z900', 3, 'PASS', 'b1', 's5')
    assert v['min'] == 10 and v['t'] == T0 + 20 * MIN and v['priemka'] == 's5:Z900'      # возраст от zakryta_t, не от сдачи


def test_verdikt_s5_changes_stanovitsya_changes_required(c):
    zakryta_s5(c, 'Z900', 'b1', 'CHANGES')
    assert [(v['z'], v['itog']) for v in V.verdikty(c, Q, T0 + 30 * MIN)] == [('Z900', 'CHANGES REQUIRED')]


@pytest.mark.parametrize('js,ozhid', [(None, '?'), ('', '?'), ('{not json', '?'), ('{"sha": "x"}', '?'), ('{"itog": "MAYBE"}', '?'), ('{"itog": "pass"}', 'PASS')])
def test_itog_s5_bityj_json_ne_valit(js, ozhid):
    assert V.itog_s5(js) == ozhid


def test_aktivnaya_proverka_ne_verdikt(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 16 * MIN)
    assert V.verdikty(c, Q, T0 + 30 * MIN) == []


def test_perenaznachennaya_ne_verdikt(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 16 * MIN)
    Q.priemka_otpustit(c, 'Z900', 'b1', 'проба', teper=T0 + 20 * MIN)
    assert V.verdikty(c, Q, T0 + 30 * MIN) == []


def test_prinyataya_i_vozvrashchennaya_ne_verdikt_s5(c):
    zakryta_s5(c, 'Z900', 'b1')
    zakryta_s5(c, 'Z901', 'b2')
    Q.prinyat(c, 'Z900', 'r13', teper=T0 + 25 * MIN)
    Q.vernut(c, 'Z901', 'r13', 'правь', teper=T0 + 25 * MIN)
    assert V.verdikty(c, Q, T0 + 30 * MIN) == []


def test_verdikt_o_prezhnej_sdache_posle_vozvrata_ne_schitaetsya(c):
    zakryta_s5(c, 'Z900', 'b1', 'CHANGES')
    Q.vernut(c, 'Z900', 'r13', 'правь', teper=T0 + 25 * MIN)
    Q.vzyat_z(c, 'a1', 'Z900', teper=T0 + 26 * MIN)
    Q.sdat(c, 'Z900', 'a1', 'SHA new · исправила', teper=T0 + 27 * MIN)
    assert V.verdikty(c, Q, T0 + 40 * MIN) == []                 # новая сдача ждёт новой проверки, старый вердикт про прежнюю версию
    assert Q.priemka_ochered(c)[0]['z'] == 'Z900' and Q.priemka_ochered(c)[0]['proveryayushchij'] is None


def test_starshe_48_chasov_ne_shumim_s5(c):
    zakryta_s5(c, 'Z900')
    assert len(V.verdikty(c, Q, T0 + 20 * MIN + 47 * 3600)) == 1
    assert V.verdikty(c, Q, T0 + 20 * MIN + 49 * 3600) == []


def test_zadacha_priemki_sama_ne_poluchaet_verdikt_s5(c):
    zakryta_s3(c, 'Z900')
    # на самой приёмке «Z900-priemka» (na_priemke) строк s5 нет и быть не может; в словарь s5 она не попадает
    assert V.verdikty_s5(c, Q, T0 + 30 * MIN) == []


def test_dva_istochnika_na_odnu_Z_ostayotsya_samyj_svezhij(c):
    imya = zakryta_s3(c, 'Z900', t_verdikta=T0 + 20 * MIN)
    # s5-проверка той же сдачи закрывается позже s3-вердикта (в живой работе так не бывает, но защита должна выбрать новейший)
    c.execute("INSERT INTO priemka_proverka (z, versiya, proveryayushchij, vzyata_t, priznak_t, status, zakryta_t, verdikt) VALUES (?,?,?,?,?, 'zakryta', ?, ?)",
              ('Z900', Q._versiya_sdachi(c, 'Z900')[0], 'b9', T0, T0, T0 + 25 * MIN, '{"itog": "CHANGES", "sha": "x", "punkty": {}, "prichina": "p"}'))
    vs = V.verdikty(c, Q, T0 + 30 * MIN)
    assert len(vs) == 1 and vs[0]['istochnik'] == 's5' and vs[0]['itog'] == 'CHANGES REQUIRED' and imya
    c.execute("UPDATE priemka_proverka SET zakryta_t=? WHERE z='Z900'", (T0 + 18 * MIN,))
    vs = V.verdikty(c, Q, T0 + 30 * MIN)
    assert len(vs) == 1 and vs[0]['istochnik'] == 's3' and vs[0]['itog'] == 'PASS'


def test_raznye_Z_iz_raznyh_istochnikov_obe_v_spiske(c):
    zakryta_s3(c, 'Z900')
    zakryta_s5(c, 'Z901', 'b1')
    assert {(v['z'], v['istochnik']) for v in V.verdikty(c, Q, T0 + 30 * MIN)} == {('Z900', 's3'), ('Z901', 's5')}


# ── вердикт по s5 идёт в пачку и эскалацию так же, как по s3 ──────────────────────────────────────────────────────────────────────────────────
def test_pachka_s5_to_zhe_chto_s3(c):
    zakryta_s3(c, 'Z900', t_verdikta=T0 + 20 * MIN)
    zakryta_s5(c, 'Z901', 'b1', t_verdikta=T0 + 20 * MIN)
    vs = V.verdikty(c, Q, T0 + 23 * MIN)
    rows = V.reshit(vs, {}, T0 + 23 * MIN)
    assert [r['vid'] for r in rows] == ['pachka'] and rows[0]['napr'] == 3
    assert 'Z900 PASS 3 мин' in rows[0]['tekst'] and 'Z901 PASS 3 мин' in rows[0]['tekst'] and '2 вердикта' in rows[0]['tekst']


def test_sluzhebnaya_10_min_i_direktoru_20_min_dlya_s5(c):
    zakryta_s5(c, 'Z901', 'b1', t_verdikta=T0 + 20 * MIN)
    v11 = V.verdikty(c, Q, T0 + 31 * MIN)
    r11 = V.reshit(v11, {'verd pachka 3': T0 + 31 * MIN}, T0 + 31 * MIN)
    assert [r['vid'] for r in r11] == ['sluzhebnaya'] and r11[0]['kl'] == [f'verd sluzh s5:Z901:{T0 + 20 * MIN}']
    v21 = V.verdikty(c, Q, T0 + 41 * MIN)
    r21 = V.reshit(v21, {V._kl_sluzh(v21[0]): T0 + 31 * MIN, 'verd pachka 3': T0 + 41 * MIN}, T0 + 41 * MIN)
    assert [r['vid'] for r in r21] == ['direktoru'] and r21[0]['kl'] == 'verd-dir 3' and 'Z901' in r21[0]['tekst']


def test_otpravka_s5_vedushchemu_cherez_obhod(c, monkeypatch):
    zakryta_s5(c, 'Z901', 'b1', t_verdikta=T0 + 20 * MIN)
    z, sost = Zapusk(), {}
    rows, schet, osh = V.verdikty_obhoda(VED, z, sost, T0 + 23 * MIN)
    assert osh is None and 'ждут: 1' in schet and [r['vid'] for r in rows] == ['pachka']
    assert len(z.vyzovy) == 1 and 'rab:v3' in z.vyzovy[0][1] and sost['verd pachka 3'] == T0 + 23 * MIN


def test_obhoda_s5_ochered_ne_menyaetsya_i_suho_nichego_ne_pishet(c):
    zakryta_s5(c, 'Z901', 'b1', t_verdikta=T0 + 20 * MIN)
    do = snimok(c)
    z, sost = Zapusk(), {}
    V.verdikty_obhoda(VED, z, sost, T0 + 40 * MIN)
    assert snimok(Q.otkryt()) == do
    z2, sost2 = Zapusk(), {}
    rows, schet, osh = V.verdikty_obhoda(VED, z2, sost2, T0 + 40 * MIN, suho=True)
    assert osh is None and z2.vyzovy == [] and sost2 == {} and snimok(Q.otkryt()) == do and 'ждут: 1' in schet


# ── старая база без таблицы priemka_proverka ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_bez_tablicy_tolko_put_s3_bez_padeniya(c):
    imya = zakryta_s3(c, 'Z900')
    c.execute('DROP TABLE priemka_proverka')
    assert Q._tablica_est(c) is False
    assert V.verdikty_s5(c, Q, T0 + 30 * MIN) == []
    assert [(v['z'], v['istochnik']) for v in V.verdikty(c, Q, T0 + 30 * MIN)] == [('Z900', 's3')] and imya
    assert Q.priemka_s5_est(c, 'Z900') is False
    sdana(c, 'Z901', t=T0)
    assert [x['z'] for x in PZ.nuzhnye(c, Q, T0 + 20 * MIN)] == ['Z901']          # приёмка s3 создаётся как раньше
    zad = VP.otkrytye(c, pvkl={'all'})
    assert all(not z.get('s5') for z in zad)


# ── одна версия сдачи — один проверяющий ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_vzyataya_s3_priemka_skryvaet_sdachu_ot_s5(c):
    sdana(c, 'Z900')
    PZ.priemka_zadachami(c, Q, T0 + 15 * MIN, vkl={'all'})
    Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=T0 + 16 * MIN)
    assert Q.priemka_ochered(c) == [] and Q.vzyat_priemku(c, 'b1', teper=T0 + 17 * MIN) is None
    assert c.execute('SELECT COUNT(*) FROM priemka_proverka').fetchone()[0] == 0


def test_s3_verdikt_zhdushchij_resheniya_tozhe_skryvaet_sdachu(c):
    zakryta_s3(c, 'Z900')
    assert Q.priemka_ochered(c) == [] and Q.vzyat_priemku(c, 'b1', teper=T0 + 30 * MIN) is None


def test_posle_vozvrata_i_novoj_sdachi_staraya_s3_priemka_ne_meshaet(c):
    imya = zakryta_s3(c, 'Z900')
    Q.prinyat(c, imya, 'r13', teper=T0 + 21 * MIN)
    Q.vernut(c, 'Z900', 'r13', 'правь', teper=T0 + 22 * MIN)
    Q.vzyat_z(c, 'a1', 'Z900', teper=T0 + 23 * MIN)
    Q.sdat(c, 'Z900', 'a1', 'SHA new', teper=T0 + 24 * MIN)
    assert [x['z'] for x in Q.priemka_ochered(c)] == ['Z900']
    assert Q.vzyat_priemku(c, 'b1', teper=T0 + 40 * MIN)['z'] == 'Z900'


def test_s5_vzyata_pervoj_s3_priemka_ne_sozdayotsya(c):
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0 + 5 * MIN)
    assert Q.priemka_s5_est(c, 'Z900') is True
    assert PZ.nuzhnye(c, Q, T0 + 20 * MIN) == []
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    assert [r['z'] for r in c.execute("SELECT z FROM zadachi WHERE z GLOB 'Z900-priemka*'")] == []


def test_s5_perenaznachena_s3_priemka_ne_sozdayotsya(c):
    """Д5 глаза c6: проверка в статусе perenaznachena (окно молчало, обход её отпустил) — версию всё равно ведёт s5 (она вернётся в очередь), задачу «<Z>-priemka» s3 не создаём."""
    sdana(c, 'Z900')
    Q.vzyat_priemku(c, 'b1', teper=T0)
    PZ.priemka_obhoda(T0 + 16 * MIN, hod_tekst='')      # ни одной строки окна в ХОД за 15 мин — переназначена
    assert [r['status'] for r in c.execute('SELECT status FROM priemka_proverka')] == ['perenaznachena']
    assert Q.priemka_s5_est(c, 'Z900') is True
    assert PZ.nuzhnye(c, Q, T0 + 40 * MIN) == []
    PZ.priemka_zadachami(c, Q, T0 + 40 * MIN, vkl={'all'})
    assert [r['z'] for r in c.execute("SELECT z FROM zadachi WHERE z GLOB 'Z900-priemka*'")] == []


def test_s5_zakryta_s3_priemka_tozhe_ne_sozdayotsya(c):
    zakryta_s5(c, 'Z900', 'b1')
    assert PZ.nuzhnye(c, Q, T0 + 40 * MIN) == []


def test_s5_vzyata_posle_s3_gotovoj_snimaet_gotovuyu_s3(c):
    sdana(c, 'Z900')
    PZ.priemka_zadachami(c, Q, T0 + 15 * MIN, vkl={'all'})
    assert {r['z']: r['sost'] for r in Q.spisok(c)}['Z900-priemka'] == 'gotova'
    x = Q.vzyat_priemku(c, 'b1', teper=T0 + 16 * MIN)
    assert x['z'] == 'Z900'
    assert {r['z']: r['sost'] for r in Q.spisok(c, sost='snyata')}.get('Z900-priemka') == 'snyata'
    assert Q.vzyat(c, 'a6', 3, teper=T0 + 17 * MIN) is None      # ни одно окно не получит вторую проверку той же версии
    PZ.priemka_zadachami(c, Q, T0 + 30 * MIN, vkl={'all'})
    assert [r['z'] for r in c.execute("SELECT z FROM zadachi WHERE z GLOB 'Z900-priemka*' AND sost!='snyata'")] == []


def test_vzyat_priemku_s_z_beryot_tolko_nazvannuyu(c):
    sdana(c, 'Z900', t=T0)
    sdana(c, 'Z901', t=T0 + MIN)
    assert Q.vzyat_priemku(c, 'b1', z='Z901', teper=T0 + 20 * MIN)['z'] == 'Z901'
    assert Q.vzyat_priemku(c, 'b2', z='Z901', teper=T0 + 21 * MIN) is None               # уже взята
    assert Q.vzyat_priemku(c, 'b2', z='Z900', teper=T0 + 21 * MIN)['z'] == 'Z900'


# ── пул окон ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _t(chas, minuta):
    return dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731


def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def krug(c, stroki, vkl=('3',), sost=None, teper=None, suho=False, rc=0, calls=None):
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return rc

    return VP.vydacha_pula(stroki, VED7, {}, HOD_TIHIJ, zapusk, {} if sost is None else sost, teper or _t(7, 30), suho=suho, vkl=set(vkl), Q=Q, c=c, konf=KONF, resursy=RES)


def sdana_pul(c, z='Z900', kto='a8', napr=3, prioritet=3):
    sdana(c, z, kto=kto, napr=napr, t=_t(7, 0), prioritet=prioritet)
    PZ.priemka_zadachami(c, Q, _t(7, 20), vkl={'all'})


def vkl_priemku(mir, tekst='all\n'):
    (mir / 'priemka.txt').write_text(tekst, encoding='utf-8')


def test_pul_s_vklyuchyonnoj_priemkoj_daet_okny_sdachu_cherez_vzyat_priemku(c, mir):
    vkl_priemku(mir)
    sdana_pul(c, 'Z900', kto='a8')
    calls = []
    rows = krug(c, [okno_s(A(6))], calls=calls)
    vyd = [r for r in rows if r['itog'] == 'выдана']
    assert [r['z'] for r in vyd] == ['Z900-priemka'] and len(calls) == 1
    assert Q.priemka_sostoyanie(c)['proveryayut'] == {'Z900': 'a6'}                       # проверка закреплена по s5
    sost = {r['z']: r['sost'] for r in Q.spisok(c, sost='snyata')}
    assert sost.get('Z900-priemka') == 'snyata'                                         # задача s3 не выдана и не висит готовой
    assert 'priemka-verdikt Z900' in calls[0][1] and '[рабочий a6 algor] Z900-priemka' in calls[0][1]


def test_pul_ne_daet_avtoru_svoyu_sdachu_i_ne_dubliruet(c, mir):
    vkl_priemku(mir)
    sdana_pul(c, 'Z900', kto='a8')
    assert [r for r in krug(c, [okno_s(A(8))]) if r['itog'] == 'выдана'] == []
    rows = krug(c, [okno_s(A(6)), okno_s(A(7))])
    assert len([r for r in rows if r['itog'] == 'выдана']) == 1                             # одна версия — один проверяющий
    assert Q.priemka_sostoyanie(c)['aktivno'] == 1


def test_pul_avtoru_vmesto_svoej_sdachi_dayot_druguyu_zadachu(c, mir):
    vkl_priemku(mir)
    sdana_pul(c, 'Z900', kto='a8', prioritet=1)
    Q.dobavit(c, 'Z951', 3, prioritet=5, teper=_t(7, 21))
    zad = VP.otkrytye(c)
    assert [z['ne_okno'] for z in zad if z['z'] == 'Z900-priemka'] == ['a8']
    rows = krug(c, [okno_s(A(8))])
    assert [r['z'] for r in rows if r['itog'] == 'выдана'] == ['Z951']
    assert Q.priemka_sostoyanie(c)['aktivno'] == 0


def test_pul_bez_vklyuchennoj_priemki_vydayot_s3_zadachu_po_staromu(c, mir):
    sdana_pul(c, 'Z900', kto='a8')                                                          # файла priemka-napr нет
    zad = VP.otkrytye(c)
    assert any(z['z'] == 'Z900-priemka' and not z.get('s5') for z in zad)
    rows = krug(c, [okno_s(A(6))])
    assert [r['z'] for r in rows if r['itog'] == 'выдана'] == ['Z900-priemka']
    assert {r['z']: r['sost'] for r in Q.spisok(c)}['Z900-priemka'] == 'vzyata'
    assert c.execute('SELECT COUNT(*) FROM priemka_proverka').fetchone()[0] == 0


def test_pul_priemka_vklyuchena_dlya_drugogo_napravleniya_s3_kak_ranshe(c, mir):
    vkl_priemku(mir, '4\n')
    sdana_pul(c, 'Z900', kto='a8', napr=3)
    rows = krug(c, [okno_s(A(6))])
    assert [r['z'] for r in rows if r['itog'] == 'выдана'] == ['Z900-priemka']
    assert c.execute('SELECT COUNT(*) FROM priemka_proverka').fetchone()[0] == 0


def test_pul_gotovaya_s3_priemka2_posle_vozvrata_ne_ostayotsya_v_pule(c, mir):
    """Вернули, сдали заново, обход создал «Z900-priemka2»: при включённой приёмке в пуле она не нужна — вместо неё сдача s5 (иначе двум окнам ушла бы одна версия)."""
    sdana_pul(c, 'Z900', kto='a8')
    Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=_t(7, 22))
    Q.sdat(c, 'Z900-priemka', 'a6', 'CHANGES REQUIRED', teper=_t(7, 25))
    Q.prinyat(c, 'Z900-priemka', 'r13', teper=_t(7, 26))
    Q.vernut(c, 'Z900', 'r13', 'правь', teper=_t(7, 27))
    Q.vzyat_z(c, 'a8', 'Z900', teper=_t(7, 28))
    Q.sdat(c, 'Z900', 'a8', 'SHA new', teper=_t(7, 29))
    PZ.priemka_zadachami(c, Q, _t(7, 50), vkl={'all'})
    assert {r['z']: r['sost'] for r in Q.spisok(c)}.get('Z900-priemka2') == 'gotova'
    vkl_priemku(mir)
    zad = VP.otkrytye(c)
    gotovye = [z['z'] for z in zad if z['sost'] == 'gotova' and z['z'].startswith('Z900-priemka')]
    assert gotovye == ['Z900-priemka'] and [bool(z.get('s5')) for z in zad if z['z'] == 'Z900-priemka'] == [True]


def test_pul_vzyataya_s3_priemka_ostayotsya_u_okna(c, mir):
    sdana_pul(c, 'Z900', kto='a8')
    Q.vzyat_z(c, 'a6', 'Z900-priemka', teper=_t(7, 25))
    vkl_priemku(mir)
    zad = VP.otkrytye(c)
    assert [(z['z'], z['sost']) for z in zad if z['z'] == 'Z900-priemka'] == [('Z900-priemka', 'vzyata')]
    assert Q.priemka_ochered(c) == [] and not any(z.get('s5') for z in zad)


def test_pul_bez_tablicy_s5_priemka_idyot_po_s3(c, mir):
    vkl_priemku(mir)
    sdana_pul(c, 'Z900', kto='a8')
    c.execute('DROP TABLE priemka_proverka')
    zad = VP.otkrytye(c)
    assert any(z['z'] == 'Z900-priemka' and z['sost'] == 'gotova' and not z.get('s5') for z in zad)


def test_pul_suho_nichego_ne_beryot_i_ne_pishet(c, mir):
    vkl_priemku(mir)
    sdana_pul(c, 'Z900', kto='a8')
    do = snimok(c)
    calls = []
    rows = krug(c, [okno_s(A(6))], suho=True, calls=calls)
    assert calls == [] and snimok(Q.otkryt()) == do and any('сухо' in r['itog'] for r in rows)


def test_pul_ne_doshlo_proverka_otpuskaetsya_i_sdacha_snova_v_ocheredi(c, mir):
    vkl_priemku(mir)
    sdana_pul(c, 'Z900', kto='a8')
    rows = krug(c, [okno_s(A(6))], rc=1)
    assert [r for r in rows if r['itog'] == 'выдана'] == [] and any('не дошла' in r['itog'] for r in rows)
    assert Q.priemka_sostoyanie(c)['aktivno'] == 0 and [x['z'] for x in Q.priemka_ochered(c)] == ['Z900']
    st = [r['status'] for r in c.execute('SELECT status FROM priemka_proverka')]
    assert st == ['perenaznachena']
    assert V.verdikty(c, Q, _t(8, 0)) == []                                              # отпущенная проверка вердиктом не считается
    rows2 = krug(c, [okno_s(A(7))], teper=_t(7, 40))                                     # вторая попытка другим окном
    assert [r['z'] for r in rows2 if r['itog'] == 'выдана'] == ['Z900-priemka']


def test_pul_vyrabotka_vydachi_do_verdikta_v_pachku_vedushchemu(c, mir):
    """Сквозной путь: сдача → пул даёт окну проверку → окно сдаёт вердикт priemka_verdikt → вердикт уходит ведущему пачкой."""
    vkl_priemku(mir)
    sdana_pul(c, 'Z900', kto='a8')
    krug(c, [okno_s(A(6))])
    Q.priemka_verdikt(c, 'Z900', 'a6', 'PASS', SHA, PUNKTY, teper=_t(7, 50))
    z, sost = Zapusk(), {}
    rows, schet, osh = V.verdikty_obhoda(VED, z, sost, _t(7, 53))
    assert osh is None and [r['vid'] for r in rows] == ['pachka'] and 'Z900 PASS 3 мин' in z.vyzovy[0][1]
