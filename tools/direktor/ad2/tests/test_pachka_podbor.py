"""Z180-pachka-p1 (r14): подбор пачки для влива — tools/direktor/ad2/pachka_podbor.py. Настоящая очередь (SQLite во временной папке), живая не трогается.
Запуск в CI — строка в ci.yml от Z180-pachka-p3 (p15); ci.yml в этой задаче не правится."""
import json
import os
import sqlite3
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))              # tools/direktor/ad2
sys.path.insert(0, os.path.join(HERE, '..', '..'))        # tools/direktor
import avtopriem as AP  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import pachka_podbor as P  # noqa: E402

T0 = 1_800_000_000
MIN = 60
PUNKTY = {str(i): 'ok' for i in range(1, 15)}


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    return tmp_path


@pytest.fixture
def c():
    cn = Q.otkryt()
    cn.execute('PRAGMA synchronous=OFF')      # тесты ничего не хранят — без fsync (на cpu1 каждая запись ~секунды)
    return cn


_n = [0]


def odobrena(c, z, napr=1, prior=5, avtor=None, tekst='бриф', sha=None, odobr=T0, sdana=None, itog='PASS'):
    """Задача сдана и проверена вердиктом: PASS/CHANGES в момент odobr."""
    _n[0] += 1
    avtor = avtor or f'a{_n[0]}'
    sdana = sdana if sdana is not None else odobr - 600
    Q.dobavit(c, z, napr, kto='dir', prioritet=prior, tekst=tekst, teper=sdana - 3600)
    Q.vzyat_z(c, avtor, z, teper=sdana - 1800)
    Q.sdat(c, z, avtor, 'SHA ' + (sha or f'{_n[0]:07x}abc'), teper=sdana)
    Q.vzyat_priemku(c, 'b1', z=z, teper=odobr - 60)
    Q.priemka_verdikt(c, z, 'b1', itog, sha or f'{_n[0]:07x}abc', PUNKTY, '' if itog == 'PASS' else 'причина', teper=odobr)


def zs(res, i=0):
    return res['pachki'][i]['z']


# --- разбор текста и чтение ----------------------------------------------------------------------------------------------------------------------

def test_zavisit_ot_razbor():
    assert P.zavisit_ot('бриф · после Z2844 · файлы: a.py') == {'Z2844'}
    assert P.zavisit_ot('После Z10, Z11 и Z12-n3') == {'Z10', 'Z11', 'Z12-n3'}
    assert P.zavisit_ot('после 05:20 (срок)') == set() and P.zavisit_ot('') == set() and P.zavisit_ot(None) == set()


def test_odobrennye_tolko_pass_tekushchej_versii(c):
    odobrena(c, 'Z1')
    odobrena(c, 'Z2', itog='CHANGES')
    odobrena(c, 'Z3')
    o = {x['z'] for x in P.odobrennye(c)}
    assert o == {'Z1', 'Z3'}
    assert {x['z'] for x in P.odobrennye(c, vlitye={'Z1'})} == {'Z3'}              # влитая не предлагается


def test_pass_po_staroj_versii_ne_schitaetsya(c):
    odobrena(c, 'Z1', avtor='a77')
    Q.vernut(c, 'Z1', 'dir', 'доработать', teper=T0 + 10)
    assert Q.vzyat_z(c, 'a77', 'Z1', teper=T0 + 20)
    Q.sdat(c, 'Z1', 'a77', 'SHA fffffff новая', teper=T0 + 30)
    assert P.odobrennye(c) == []                                                      # вердикт по прежней версии сдачи


# --- правило 3/15/5 --------------------------------------------------------------------------------------------------------------------------------

def test_tri_odobrennyh_srazu_pachka(c):
    for i in range(3):
        odobrena(c, f'Z{i + 1}', odobr=T0 + i)
    res = P.podbor(c, teper=T0 + 60)
    assert len(res['pachki']) == 1 and zs(res) == ['Z1', 'Z2', 'Z3']
    assert res['pachki'][0]['sha']['Z1'] and not res['pachki'][0]['srochno']


def test_dve_svezhie_ne_sobirayutsya_a_cherez_15_minut_da(c):
    odobrena(c, 'Z1', odobr=T0)
    odobrena(c, 'Z2', odobr=T0 + 5 * MIN)
    assert P.podbor(c, teper=T0 + 14 * MIN + 59)['pachki'] == []
    r = P.podbor(c, teper=T0 + 15 * MIN)
    assert len(r['pachki']) == 1 and zs(r) == ['Z1', 'Z2']                             # первая ждёт ровно 15 мин


def test_odna_zhdet_15_min_pachka_iz_odnoj(c):
    odobrena(c, 'Z1', odobr=T0)
    assert P.podbor(c, teper=T0 + 10 * MIN)['pachki'] == []
    assert zs(P.podbor(c, teper=T0 + 16 * MIN)) == ['Z1']


def test_maksimum_5_ostalnye_sleduyushchej_pachkoj(c):
    for i in range(7):
        odobrena(c, f'Z{i + 1}', odobr=T0 + i)
    r = P.podbor(c, teper=T0 + 20 * MIN)
    assert [len(p['z']) for p in r['pachki']] == [5, 2]
    assert zs(r, 0) == ['Z1', 'Z2', 'Z3', 'Z4', 'Z5'] and zs(r, 1) == ['Z6', 'Z7']
    r2 = P.podbor(c, teper=T0 + 60)                                                    # свежие: 7 ≥ 3 → пачка 5, остаток 2 свежих — ждёт
    assert [len(p['z']) for p in r2['pachki']] == [5]


def test_prioritet_1_srazu_iz_togo_chto_est(c):
    odobrena(c, 'Z1', prior=1, odobr=T0)
    r = P.podbor(c, teper=T0 + 30)
    assert zs(r) == ['Z1'] and r['pachki'][0]['srochno'] is True


def test_prioritet_1_pervym_i_tyanet_ostalnye(c):
    odobrena(c, 'Z1', prior=5, odobr=T0, sdana=T0 - 900)
    odobrena(c, 'Z2', prior=1, odobr=T0 + 1, sdana=T0 - 100)
    odobrena(c, 'Z3', prior=5, odobr=T0 + 2, sdana=T0 - 800)
    r = P.podbor(c, teper=T0 + 30)
    assert zs(r) == ['Z2', 'Z1', 'Z3'] and r['pachki'][0]['srochno']                   # приоритет, затем срок сдачи


def test_poryadok_po_sroku_sdachi(c):
    odobrena(c, 'Z1', odobr=T0, sdana=T0 - 100)
    odobrena(c, 'Z2', odobr=T0 + 1, sdana=T0 - 900)
    odobrena(c, 'Z3', odobr=T0 + 2, sdana=T0 - 500)
    assert zs(P.podbor(c, teper=T0 + 30)) == ['Z2', 'Z3', 'Z1']


# --- направления ---------------------------------------------------------------------------------------------------------------------------------

def test_lk_pervym_i_napravleniya_ne_smeshivayutsya(c):
    for i in range(3):
        odobrena(c, f'Z{i + 1}', napr=1, odobr=T0 + i)
    for i in range(3):
        odobrena(c, f'Z{i + 10}', napr=3, odobr=T0 + 5 + i)
    r = P.podbor(c, teper=T0 + 60)
    assert [p['napr'] for p in r['pachki']] == [3, 1]                                   # ЛК первым, хотя направление 1 меньше
    assert set(r['pachki'][0]['z']) == {'Z10', 'Z11', 'Z12'} and set(r['pachki'][1]['z']) == {'Z1', 'Z2', 'Z3'}


def test_napr_filtr(c):
    for i in range(3):
        odobrena(c, f'Z{i + 1}', napr=1, odobr=T0 + i)
        odobrena(c, f'Z{i + 10}', napr=2, odobr=T0 + i)
    assert [p['napr'] for p in P.podbor(c, teper=T0 + 60, napr=2)['pachki']] == [2]


# --- зависимые, файлы, дубли ----------------------------------------------------------------------------------------------------------------------

def test_zavisimye_tolko_vmeste_posle_svoej(c):
    odobrena(c, 'Z1', prior=5, odobr=T0, sdana=T0 - 900, tekst='бриф · после Z2')
    odobrena(c, 'Z2', prior=5, odobr=T0 + 1, sdana=T0 - 100)
    odobrena(c, 'Z3', odobr=T0 + 2)
    r = P.podbor(c, teper=T0 + 30)
    p = zs(r)
    assert p.index('Z2') < p.index('Z1') and 'Z1' in p and 'Z2' in p                    # зависимая — в той же пачке и после своей


def test_zavisimaya_bez_odobrennoj_osnovy_otdelno(c):
    odobrena(c, 'Z1', odobr=T0, tekst='бриф · после Z99')
    odobrena(c, 'Z2', odobr=T0 + 1)
    odobrena(c, 'Z3', odobr=T0 + 2)
    odobrena(c, 'Z4', odobr=T0 + 3)
    r = P.podbor(c, teper=T0 + 30)
    assert 'Z1' not in zs(r) and any(z == 'Z1' and 'Z99' in pr for z, pr in r['otdelno'])


def test_zavisimaya_ot_vlitoj_idyot(c):
    odobrena(c, 'Z1', odobr=T0, tekst='бриф · после Z99')
    odobrena(c, 'Z2', odobr=T0 + 1)
    odobrena(c, 'Z3', odobr=T0 + 2)
    r = P.podbor(c, teper=T0 + 30, vlitye={'Z99'})
    assert set(zs(r)) == {'Z1', 'Z2', 'Z3'}


def test_obshchie_fajly_pozdnyaya_otdelno(c):
    odobrena(c, 'Z1', odobr=T0, sdana=T0 - 900, tekst='бриф · файлы: tools/a.py, tools/b.py')
    odobrena(c, 'Z2', odobr=T0 + 1, sdana=T0 - 500, tekst='бриф · файлы: tools/b.py')
    odobrena(c, 'Z3', odobr=T0 + 2, sdana=T0 - 400, tekst='бриф · файлы: tools/c.py')
    odobrena(c, 'Z4', odobr=T0 + 3, sdana=T0 - 300, tekst='бриф · файлы: tools/')
    r = P.podbor(c, teper=T0 + 20 * MIN)
    assert zs(r) == ['Z1', 'Z3']                               # Z2 — общий файл с Z1; Z4 — каталог накрывает всё
    assert {z for z, _ in r['otdelno']} == {'Z2', 'Z4'}


def test_obshchie_fajly_zavisimyh_vmeste_norma(c):
    odobrena(c, 'Z1', odobr=T0, sdana=T0 - 900, tekst='бриф · файлы: tools/a.py')
    odobrena(c, 'Z2', odobr=T0 + 1, sdana=T0 - 500, tekst='бриф · после Z1 · файлы: tools/a.py')
    odobrena(c, 'Z3', odobr=T0 + 2, tekst='бриф · файлы: tools/c.py')
    assert zs(P.podbor(c, teper=T0 + 30)) == ['Z1', 'Z2', 'Z3']


def test_dubl_togo_zhe_sha_isklyuchyon(c):
    odobrena(c, 'Z1', odobr=T0, sha='aaaaaaa1', sdana=T0 - 900)
    odobrena(c, 'Z2', odobr=T0 + 1, sha='aaaaaaa1', sdana=T0 - 500)
    odobrena(c, 'Z3', odobr=T0 + 2)
    odobrena(c, 'Z4', odobr=T0 + 3)
    r = P.podbor(c, teper=T0 + 30)
    assert zs(r) == ['Z1', 'Z3', 'Z4'] and any(z == 'Z2' and 'дубль' in pr for z, pr in r['otdelno'])


def test_gruppa_zavisimyh_bolshe_pachki_otdelno(c):
    odobrena(c, 'Z1', odobr=T0, sdana=T0 - 900)
    for i in range(2, 8):
        odobrena(c, f'Z{i}', odobr=T0 + i, tekst=f'бриф · после Z{i - 1}')
    r = P.podbor(c, teper=T0 + 30)
    assert r['pachki'] == [] and {z for z, _ in r['otdelno']} == {f'Z{i}' for i in range(1, 8)}


# --- хранилище и состояния -----------------------------------------------------------------------------------------------------------------------

def _tri(c):
    for i in range(3):
        odobrena(c, f'Z{i + 1}', odobr=T0 + i)
    return P.podbor(c, teper=T0 + 60)['pachki'][0]


def test_sozdat_unikalnye_nomera_i_zanyatye_ne_predlagayutsya(c):
    p = _tri(c)
    n = P.sozdat(c, p, teper=T0 + 61)
    assert n == 1 and [x['z'] for x in P.sostav(c, n)] == ['Z1', 'Z2', 'Z3']
    assert P.podbor(c, teper=T0 + 90)['pachki'] == []                                  # Z в пачке №1 — второй раз не предлагаются
    for i in range(3):
        odobrena(c, f'Z{i + 10}', odobr=T0 + 100 + i)
    p2 = P.podbor(c, teper=T0 + 200)['pachki'][0]
    assert P.sozdat(c, p2, teper=T0 + 201) == 2


def test_odna_z_tolko_v_odnoj_aktivnoj_pachke(c):
    p = _tri(c)
    P.sozdat(c, p, teper=T0 + 61)
    with pytest.raises(P.PachkaError):
        P.sozdat(c, dict(p, z=['Z3', 'Z9'], sha={'Z3': 'x', 'Z9': 'y'}), teper=T0 + 62)
    assert c.execute('SELECT COUNT(*) FROM pachki').fetchone()[0] == 1                 # вторая не записана вовсе
    assert c.execute("SELECT COUNT(*) FROM pachka_z WHERE z='Z9'").fetchone()[0] == 0


def test_sostoyaniya_tolko_vpered(c):
    n = P.sozdat(c, _tri(c), teper=T0 + 61)
    with pytest.raises(P.PachkaError):
        P.perevesti(c, n, 'odobrena')                                                 # прыжок
    for s in ('proveryaetsya', 'odobrena', 'u_c1'):
        assert P.perevesti(c, n, s, teper=T0 + 70) == s
    with pytest.raises(P.PachkaError):
        P.perevesti(c, n, 'proveryaetsya')                                            # назад
    with pytest.raises(P.PachkaError):
        P.perevesti(c, n, 'мусор')
    P.perevesti(c, n, 'v_main')
    assert c.execute('SELECT COUNT(*) FROM pachka_z WHERE aktivna=1').fetchone()[0] == 0   # влита — задачи свободны
    P.perevesti(c, n, 'zakryta')
    with pytest.raises(P.PachkaError):
        P.perevesti(c, n, 'zakryta')


def test_smena_sostava_snimaet_odobrenie(c):
    n = P.sozdat(c, _tri(c), teper=T0 + 61)
    P.perevesti(c, n, 'proveryaetsya')
    P.perevesti(c, n, 'odobrena')
    star = [(x['z'], x['sha']) for x in P.sostav(c, n)]
    assert P.smenit_sostav(c, n, star) == (False, 'odobrena')                          # то же самое — одобрение остаётся
    nov = [star[0], (star[1][0], 'novyjsha1'), star[2]]
    assert P.smenit_sostav(c, n, nov) == (True, 'proveryaetsya')                       # другой SHA — одобрение снято
    assert P.sostav(c, n)[1]['sha'] == 'novyjsha1'
    assert P.smenit_sostav(c, n, star[:2]) == (True, 'proveryaetsya')                  # другой состав


def test_posle_u_c1_sostav_ne_menyaetsya(c):
    n = P.sozdat(c, _tri(c), teper=T0 + 61)
    for s in ('proveryaetsya', 'odobrena', 'u_c1'):
        P.perevesti(c, n, s)
    with pytest.raises(P.PachkaError):
        P.smenit_sostav(c, n, [('Z1', 'q')])


# --- подсказка, CLI, чтение ----------------------------------------------------------------------------------------------------------------------

def test_podskazka_stroka_vedushchemu(c):
    p = _tri(c)
    s = P.podskazka(7, p)
    assert s.startswith('собери пачку №7') and 'Z1, Z2, Z3' in s and p['sha']['Z1'] in s and '\n' not in s and 'направление 1' in s


def test_podbor_nichego_ne_pishet(c):
    _tri(c)
    ch = lambda: [c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ('zadachi', 'sobytiya', 'priemka_proverka')]  # noqa: E731
    do = ch()
    P.podbor(c, teper=T0 + 60)
    assert ch() == do and not P._tablica(c, 'pachki')                                  # таблицы пачек создаёт только sozdat/CLI


def test_cli_suho_i_sozdat(c, mir, monkeypatch):
    _tri(c)
    out = []
    monkeypatch.setattr(P.time, 'time', lambda: T0 + 60)
    if True:
        P.main(['podbor', '--db', str(mir / 'q.sqlite')], pech=out.append)
        assert out[0].startswith('сухо: собери пачку №?') and not P._tablica(c, 'pachki')                  # сухой режим таблиц не создаёт
        out.clear()
        P.main(['podbor', '--db', str(mir / 'q.sqlite'), '--sozdat'], pech=out.append)
        assert out[0].startswith('собери пачку №1') and c.execute('SELECT COUNT(*) FROM pachki').fetchone()[0] == 1
        out.clear()
        assert P.main(['sostoyanie', '1', 'proveryaetsya', '--db', str(mir / 'q.sqlite')], pech=out.append) == 0 and 'proveryaetsya' in out[0]
        assert P.main(['sostoyanie', '1', 'u_c1', '--db', str(mir / 'q.sqlite')], pech=out.append) == 4          # прыжок — отказ


def test_pustaya_ochered(c):
    assert P.podbor(c, teper=T0) == dict(pachki=[], otdelno=[])


# --- Z180-pachka-p1, круг 2 (CHANGES p18): карточки приёмки, вердикт текстом, сухой режим только для чтения ----------------------------------------------------

def karta(c, osnova, suffiks, tekst_sdachi, t, avtor='a77'):
    """Сданная карточка приёмки «<Z>-priemka[N]» (как заводят ведущие: текст с «[приёмка]»); её сдача — вердикт текстом (канал s3)."""
    zk = osnova + '-priemka' + suffiks
    Q.dobavit(c, zk, 1, kto='dir', tekst='[приёмка] принять ' + osnova, teper=t - 100)
    vzyat(c, avtor, zk, t - 50)
    Q.sdat(c, zk, avtor, tekst_sdachi, teper=t)
    return zk


def vzyat(c, okno, zk, t):
    """Выдать карточку приёмки окну. С Z3560 карточку версии, у которой уже есть проверка старым путём (s5), не выдают — а в живой очереди такие пары
    (s5 + карточка s3) остались с прежних дней, и подбор пачки обязан их читать. Тогда пишем выдачу напрямую, как было до Z3560 — и только по этой причине."""
    if Q.vzyat_z(c, okno, zk, teper=t):
        return
    assert Q.proverka_starym_putem_dlya_karty(c, zk), zk      # иная причина отказа — настоящая ошибка теста
    r = Q._zadacha(c, zk)
    assert Q._vzyat_stroku(c, okno, r['id'], t) == 1


def s5_vruchnuyu(c, z, itog, sha, t, proveryayushchij='b7'):
    """Строка проверки s5 для z (в том числе для карточки приёмки): вердикт по последней сдаче z."""
    ver = c.execute("SELECT id FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (z,)).fetchone()['id']
    c.execute('INSERT INTO priemka_proverka (z, versiya, proveryayushchij, vzyata_t, priznak_t, status, zakryta_t, verdikt) VALUES (?,?,?,?,?,?,?,?)',
              (z, ver, proveryayushchij, t - 60, t - 60, 'zakryta', t, json.dumps({'itog': itog, 'sha': sha, 'punkty': PUNKTY})))


def sdana_bez_verdikta(c, z, napr=1, prior=5, sdana=T0, avtor='a50', sha='1234567abc'):
    Q.dobavit(c, z, napr, kto='dir', prioritet=prior, tekst='бриф', teper=sdana - 3600)
    Q.vzyat_z(c, avtor, z, teper=sdana - 1800)
    Q.sdat(c, z, avtor, 'SHA ' + sha, teper=sdana)


# (1) карточки приёмки в пачку не идут

def test_kartochki_priemki_v_pachku_ne_idut(c):
    for i in range(3):
        odobrena(c, f'Z{i + 1}', odobr=T0 + i)
    for n, (osn, suf) in enumerate([('Z177-q145', ''), ('Z177-q52', '2'), ('Z180-ochered-s28', '')]):
        zk = karta(c, osn, suf, 'SHA cafe123 карточка', T0 + 100 + n)
        s5_vruchnuyu(c, zk, 'PASS', 'a25ab17e4', T0 + 200 + n)          # у карточки есть закрытая проверка s5 с PASS — как в живой очереди
    assert {x['z'] for x in P.odobrennye(c)} == {'Z1', 'Z2', 'Z3'}
    r = P.podbor(c, teper=T0 + 60)
    assert len(r['pachki']) == 1 and zs(r) == ['Z1', 'Z2', 'Z3'] and not any('priemka' in z for p in r['pachki'] for z in p['z'])


def test_imya_priemki_ne_zavisit_ot_naprav_i_suffiksa(c):
    odobrena(c, 'Z1')
    for zk in ('Z1-priemka', 'Z1-priemka2'):
        Q.dobavit(c, zk, 1, kto='dir', tekst='[приёмка] принять Z1', teper=T0 - 500)
        vzyat(c, 'a77', zk, T0 - 400)
        Q.sdat(c, zk, 'a77', 'SHA cafe123', teper=T0 - 300)
        s5_vruchnuyu(c, zk, 'PASS', 'cafe123', T0 - 200)
    assert [x['z'] for x in P.odobrennye(c)] == ['Z1']
    assert Q.imya_priemki('Z1-priemka-priemka') and not Q.imya_priemki('Z1') and not Q.imya_priemki('Z1-priemkax')      # имя-признак, на котором держится фильтр


# (2) вердикт текстом в «<Z>-priemka» (s3) — тоже одобрение

def test_verdikt_tekstom_v_karte_schitaetsya(c):
    sdana_bez_verdikta(c, 'Z1', sdana=T0)
    zk = karta(c, 'Z1', '', 'PASS · SHA 1234567abc · проверено на cpu1', T0 + 300)
    o = P.odobrennye(c)
    assert [x['z'] for x in o] == ['Z1'] and o[0]['odobrena_t'] == T0 + 300 and o[0]['sha'] == '1234567abc', (o, zk)


def test_verdikt_tekstom_changes_ili_staryj_ne_schitaetsya(c):
    sdana_bez_verdikta(c, 'Z1', sdana=T0)
    karta(c, 'Z1', '', 'CHANGES · SHA 1234567abc · нужно поправить', T0 + 300)
    assert P.odobrennye(c) == []
    sdana_bez_verdikta(c, 'Z2', sdana=T0 + 1000, avtor='a51', sha='2234567abc')
    karta(c, 'Z2', '', 'PASS · SHA 2234567abc', T0 + 1100)                        # PASS дали на прежнюю версию…
    Q.vernut(c, 'Z2', 'dir', 'доработать', teper=T0 + 1200)
    assert Q.vzyat_z(c, 'a51', 'Z2', teper=T0 + 1210)
    Q.sdat(c, 'Z2', 'a51', 'SHA 3234567abc новая', teper=T0 + 1220)              # …а потом сдали заново: прежний PASS не считается
    assert [x['z'] for x in P.odobrennye(c)] == []


def test_dva_istochnika_pass_i_changes_ne_odobreno_a_dva_pass_odno_odobrenie(c):
    sdana_bez_verdikta(c, 'Z1', sdana=T0)
    s5_vruchnuyu(c, 'Z1', 'PASS', '1234567abc', T0 + 100)
    karta(c, 'Z1', '', 'CHANGES · SHA 1234567abc', T0 + 200)                       # s5 PASS, а карточка s3 — CHANGES: как у автоприёмки, решает ведущий
    assert P.odobrennye(c) == []
    sdana_bez_verdikta(c, 'Z2', sdana=T0, avtor='a52', sha='2234567abc')
    s5_vruchnuyu(c, 'Z2', 'PASS', '2234567abc', T0 + 100)
    karta(c, 'Z2', '', 'PASS · SHA 2234567abc', T0 + 200)
    o = P.odobrennye(c)
    assert [x['z'] for x in o] == ['Z2'] and o[0]['odobrena_t'] == T0 + 100


def test_tri_odobrennyh_tekstom_dayut_pachku(c):
    for i in range(3):
        sdana_bez_verdikta(c, f'Z{i + 1}', sdana=T0 + i, avtor=f'a6{i}', sha=f'{i + 1}234567abc')
        karta(c, f'Z{i + 1}', '', f'PASS · SHA {i + 1}234567abc', T0 + 100 + i)
    r = P.podbor(c, teper=T0 + 200)
    assert len(r['pachki']) == 1 and zs(r) == ['Z1', 'Z2', 'Z3']


def test_sovpadaet_s_avtopriemom(c):
    """Контракт: вердикты текущей версии те же, что у avtopriem.verdikty_aktualnoj_versii (itog и SHA) — на смеси s5 и s3, старых и свежих."""
    sdana_bez_verdikta(c, 'Z1', sdana=T0)
    s5_vruchnuyu(c, 'Z1', 'PASS', '1234567abc', T0 + 100)
    karta(c, 'Z1', '', 'CHANGES · SHA 1234567abc', T0 + 200)
    sdana_bez_verdikta(c, 'Z2', sdana=T0 + 5, avtor='a52', sha='2234567abc')
    karta(c, 'Z2', '', 'PASS · SHA 2234567abc', T0 + 210)
    sdana_bez_verdikta(c, 'Z3', sdana=T0 + 6, avtor='a53', sha='3234567abc')
    s5_vruchnuyu(c, 'Z3', 'CHANGES', '3234567abc', T0 + 120)
    for z in ('Z1', 'Z2', 'Z3'):
        sd = c.execute("SELECT id FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (z,)).fetchone()['id']
        moi = sorted((x['itog'], x['sha']) for x in P.verdikty_tekushchej_versii(c, z, sd))
        ap, _ = AP.verdikty_aktualnoj_versii(c, z, sd)
        assert moi == sorted((x['itog'], x['sha_list'][0] if x['sha_list'] else '') for x in ap), z


# (3) сухой режим — только чтение; пустая база не создаётся

def test_suhoj_rezhim_ne_pishet_i_ne_sozdaet_tablic(c, mir):
    _tri(c)
    db = str(mir / 'q.sqlite')
    c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    before = open(db, 'rb').read()
    out = []
    assert P.main(['podbor', '--db', db], pech=out.append) == 0
    assert open(db, 'rb').read() == before                                           # ни байта: файл базы не менялся
    ro = P.otkryt(db, tolko_chtenie=True)
    with pytest.raises(sqlite3.OperationalError):
        ro.execute('CREATE TABLE zzz (a)')
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("UPDATE zadachi SET sost='snyata'")


def test_net_bazy_suho_i_sozdat_otkaz_i_fajl_ne_poyavlyaetsya(mir, monkeypatch):
    out = []
    mesto = mir / 'net' / 'papka' / 'q.sqlite'
    for args in (['podbor', '--db', str(mesto)], ['podbor', '--db', str(mesto), '--sozdat'], ['sostoyanie', '1', 'proveryaetsya', '--db', str(mesto)]):
        assert P.main(args, pech=out.append) == 4 and out[-1].startswith('❗') and 'нет' in out[-1], args
    assert not mesto.exists() and not mesto.parent.exists()                        # ни файла, ни папки
    monkeypatch.delenv('OCHERED_DB')                                                   # по умолчанию — ~/.local/share/remlab/… (HOME подменён): пустую базу у не-common не заводим
    assert P.main(['podbor'], pech=out.append) == 4
    assert not os.path.exists(os.path.expanduser(P.DB_PO_UMOLCHANIYU)) and not os.path.exists(os.path.dirname(os.path.expanduser(P.DB_PO_UMOLCHANIYU)))


def test_prinyataya_no_ne_vlitaya_ostayotsya_v_podbore(c):
    """Ведущий принял (prinyata), влива ещё не было — Z остаётся кандидатом пачки."""
    for i in range(3):
        odobrena(c, f'Z{i + 1}', odobr=T0 + i)
    Q.prinyat(c, 'Z1', 'dir', teper=T0 + 50)
    assert c.execute("SELECT sost FROM zadachi WHERE z='Z1'").fetchone()['sost'] == 'prinyata'
    assert {x['z'] for x in P.odobrennye(c)} == {'Z1', 'Z2', 'Z3'}


@pytest.mark.parametrize('sost', ['vozvrashchena', 'vzyata', 'snyata', 'gotova'])
def test_pass_no_zadacha_ne_v_priemke_ne_schitaetsya_odobrennoj(c, sost):
    """У задачи есть PASS текущей версии, но она уже НЕ в приёмке (ведущий вернул, взяли снова, сняли, освободили): ни odobrennye, ни podbor её не берут."""
    for i in range(3):
        odobrena(c, f'Z{i + 1}', odobr=T0 + i)
    assert {x['z'] for x in P.odobrennye(c)} == {'Z1', 'Z2', 'Z3'}      # до смены состояния — все три одобрены
    c.execute("UPDATE zadachi SET sost=? WHERE z='Z1'", (sost,))
    assert c.execute("SELECT sost FROM zadachi WHERE z='Z1'").fetchone()['sost'] == sost
    assert {x['z'] for x in P.odobrennye(c)} == {'Z2', 'Z3'}
    res = P.podbor(c, teper=T0 + 60 * MIN)
    vse = [z for p in res['pachki'] for z in p['z']]
    assert sorted(vse) == ['Z2', 'Z3'] and 'Z1' not in vse


def test_vernut_posle_pass_zadacha_vypadaet_iz_podbora(c):
    """Настоящий путь: ведущий вернул задачу после PASS (vernut → vozvrashchena) — в подбор она не попадает; вердикт остался в журнале, но одобрением уже не считается."""
    for i in range(3):
        odobrena(c, f'Z{i + 1}', odobr=T0 + i)
    Q.vernut(c, 'Z2', 'dir', 'ведущий вернул после проверки', teper=T0 + 100)
    assert c.execute("SELECT sost FROM zadachi WHERE z='Z2'").fetchone()['sost'] == 'vozvrashchena'
    assert {x['z'] for x in P.odobrennye(c)} == {'Z1', 'Z3'}
    res = P.podbor(c, teper=T0 + 60 * MIN)
    assert 'Z2' not in [z for p in res['pachki'] for z in p['z']]
