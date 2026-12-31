"""Z180-ochered-s35 (a7): ложный «ДУБЛЬ НОМЕРА» по <Z>-priemka (Z151-s1-priemka, 31.12 04:26–04:31). Пул выдал окну a8 проверку сдачи через s5 (priemka_proverka) под именем «Z151-s1-priemka», а в очереди
лежала СТАРАЯ s3-строка с тем же именем (vozvrashchena: c3 вернула по CR) → z_dvazhdy видел «готовую у другого направления» и звал ведущих каждый круг.
Проверяется: (1) сторож дублей считает проверку s5 окна «взята окном»; (2) пул при выдаче s5 закрывает устаревшие s3 «<Z>-priemka[N]» (готовая/возвращённая, не взятая) с причиной и событием;
(3) «выдана» в ХОД не пишется, если vzyat_z/vzyat_priemku ничего не дали. Настоящая очередь во временной папке; ochered_rabochih не правится; живая очередь, ssh, tmux не трогаются."""
import datetime as dt
import os
import re
import sqlite3
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import priemka_zadachami as PZ  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
VED_INT = {int(k): v for k, v in VED7.items()}      # z_dvazhdy берёт ключи-числа, пул — строки
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731


def _t(chas, minuta):
    return dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(PZ, 'PRIEMKA_VKL', str(tmp_path / 'priemka.txt'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'priemka.txt').write_text('all\n', encoding='utf-8')
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def krug(c, stroki, rc=0, calls=None, suho=False, teper=None):
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return rc

    return VP.vydacha_pula(stroki, VED7, {}, HOD_TIHIJ, zapusk, {}, teper or _t(7, 30), suho=suho, vkl={'3'}, Q=Q, c=c, konf=KONF, resursy=RES)


def sdana(c, z, kto, t, napr=3):
    Q.dobavit(c, z, napr, kto='dir', prioritet=3, tekst='бриф', teper=t - 3600)
    Q.vzyat_z(c, kto, z, teper=t - 1800)
    Q.sdat(c, z, kto, 'SHA abc123 · отчёт', teper=t)


def s3_vozvrashchena(c, z='Z900', avtor='a8'):
    """Как Z151-s1: сдача → обход создал «<Z>-priemka» → окно проверило CHANGES → ведущая вернула приёмку → Z вернули, правили, сдали заново (новая версия)."""
    sdana(c, z, avtor, _t(7, 0))
    PZ.priemka_zadachami(c, Q, _t(7, 20), vkl={'all'})
    Q.vzyat_z(c, 'a6', z + '-priemka', teper=_t(7, 22))
    Q.sdat(c, z + '-priemka', 'a6', 'CHANGES REQUIRED', teper=_t(7, 25))
    Q.vernut(c, z + '-priemka', 'c3', 'CR', teper=_t(7, 26))
    Q.vernut(c, z, 'r13', 'правь', teper=_t(7, 27))
    Q.vzyat_z(c, avtor, z, teper=_t(7, 28))
    Q.sdat(c, z, avtor, 'SHA new', teper=_t(7, 29))
    assert {r['z']: r['sost'] for r in c.execute('SELECT z, sost FROM zadachi')}[z + '-priemka'] == 'vozvrashchena'


def sost(c, z):
    return c.execute('SELECT sost FROM zadachi WHERE z=?', (z,)).fetchone()['sost']


HOD_VYDACHA = '[07:31] ИИ-директор ВЫДАЧА a7: Z900-priemka (из пула окон, направление 3, обход) —\n'
HOD_OKNA = {'a7': '7', 'a8': '3'}      # окно a7 — направления 7: у s3-строки направление 3, прежний сторож звал бы ведущих


def dubl(c, hod_tekst=HOD_VYDACHA, hod=None):
    return O.z_dvazhdy(hod_tekst, VED_INT, HOD_OKNA if hod is None else hod, _t(7, 40), Q, c)


# ── (1) сторож ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_staryj_s3_vozvrashchena_bez_proverki_s5_ostayotsya_dublem_kontrol(c):
    """Контроль: без проверки s5 у этого окна сторож по-прежнему зовёт ведущих (иначе тест ниже ничего не доказывает)."""
    s3_vozvrashchena(c)
    r = dubl(c)
    assert len(r) == 1 and 'ДУБЛЬ НОМЕРА Z900-priemka' in r[0][1] and 'готовой у направления 3' in r[0][1]


def test_aktivnaya_proverka_s5_okna_ne_dubl_dazhe_pri_staroj_s3(c):
    s3_vozvrashchena(c)
    x = Q.vzyat_priemku(c, 'a7', z='Z900', teper=_t(7, 30))
    assert x and x['z'] == 'Z900' and sost(c, 'Z900-priemka') == 'vozvrashchena'      # vzyat_priemku сам vozvrashchena не снимает — нужен шаг (2)
    assert dubl(c) == []


def test_proverka_drugogo_okna_ne_pokryvaet_chuzhoe_i_ne_pokryvaet_chuzhuyu_sdachu(c):
    s3_vozvrashchena(c)
    Q.vzyat_priemku(c, 'a9', z='Z900', teper=_t(7, 30))
    assert len(dubl(c)) == 1      # строка про a7, а проверяет a9
    sdana(c, 'Z901', 'a8', _t(7, 1))
    Q.dobavit(c, 'Z901-priemka', 3, kto='x', teper=_t(7, 2))
    Q.vzyat_priemku(c, 'a7', z='Z901', teper=_t(7, 31))
    assert len(O.z_dvazhdy('[07:32] ИИ-директор ВЫДАЧА a7: Z900-priemka (…)\n', VED_INT, HOD_OKNA, _t(7, 40), Q, c)) == 1      # проверка a7 — по ДРУГОЙ сдаче


def test_zakrytaya_proverka_okna_tozhe_ne_dubl(c):
    s3_vozvrashchena(c)
    Q.vzyat_priemku(c, 'a7', z='Z900', teper=_t(7, 30))
    c.execute("UPDATE priemka_proverka SET status='zakryta', zakryta_t=? WHERE z='Z900'", (_t(7, 36),))
    c.commit()
    assert dubl(c) == []


def test_vzyal_okno_s_imenem_priemki_tozhe_bez_dubla(c):
    s3_vozvrashchena(c)
    Q.vzyat_priemku(c, 'a7', z='Z900', teper=_t(7, 30))
    assert dubl(c, '[07:31] a7 ВЗЯЛ Z900-priemka (напр 3) · срок 08:15\n') == []


def test_ne_priemka_s_chuzhim_okno_dubl_kak_ranshe(c):
    """Обычная Z (не «-priemka»): проверка s5 окна ничего не прощает."""
    sdana(c, 'Z777', 'a8', _t(7, 2))
    assert Q.vzyat_priemku(c, 'a7', z='Z777', teper=_t(7, 30))['z'] == 'Z777'
    assert len(O.z_dvazhdy('[07:31] ИИ-директор ВЫДАЧА a7: Z777 (…)\n', VED_INT, HOD_OKNA, _t(7, 40), Q, c)) == 1


def test_staraya_baza_bez_tablicy_proverok_ne_padaet():
    k = sqlite3.connect(':memory:')
    assert O.s5_vedet_okno(k, 'Z900-priemka', 'a7') is False
    assert O.s5_vedet_okno(k, 'Z900', 'a7') is False and O.s5_vedet_okno(k, '', 'a7') is False and O.s5_vedet_okno(k, 'Z900-priemka', '') is False


# ── (2) закрытие устаревшей s3 при выдаче s5 ─────────────────────────────────────────────────────────────────────────────────────────────
def test_pul_vydal_s5_i_zakryl_staruyu_s3_s_prichinoj_i_sobytiem(c):
    s3_vozvrashchena(c)
    calls = []
    rows = krug(c, [okno_s(A(7))], calls=calls)
    vyd = [r for r in rows if r['itog'] == 'выдана']
    assert [r['z'] for r in vyd] == ['Z900-priemka'] and len(calls) == 1 and vyd[0]['s3_snyato'] == ['Z900-priemka']
    assert Q.priemka_sostoyanie(c)['proveryayut'] == {'Z900': 'a7'}
    assert sost(c, 'Z900-priemka') == 'snyata'
    ev = c.execute("SELECT kto, dejstvie, tekst FROM sobytiya WHERE z='Z900-priemka' ORDER BY id DESC LIMIT 1").fetchone()
    assert (ev['kto'], ev['dejstvie']) == ('a7', 'snyata') and 'ведёт a7 через s5' in ev['tekst']
    # то, что пул пишет в ХОД, дубля больше не даёт — ни по s5, ни по снятой s3 (данные Z151-s1 в миниатюре)
    assert dubl(c, '[07:31] ИИ-директор ' + vyd[0]['hod'] + '\n') == []


def test_posle_zakrytiya_dubl_net_dazhe_bez_proverki_okna(c):
    """Закрытая s3 (snyata) — «else: continue» у сторожа: даже если проверка s5 уйдёт к другому окну, ложной тревоги по снятой строке нет."""
    s3_vozvrashchena(c)
    krug(c, [okno_s(A(7))])
    assert dubl(c, '[07:31] ИИ-директор ВЫДАЧА a9: Z900-priemka (…)\n', hod={'a9': '7'}) == []


def test_zakryt_ne_trogaet_vzyatuyu_prinyatuyu_chuzhuyu_i_ne_priemku_obhoda(c):
    s3_vozvrashchena(c)
    sdana(c, 'Z902', 'a8', _t(7, 1))
    PZ.priemka_zadachami(c, Q, _t(7, 21), vkl={'all'})
    Q.vzyat_z(c, 'a6', 'Z902-priemka', teper=_t(7, 23))                          # взята окном
    Q.dobavit(c, 'Z900-priemkaX', 3, kto=Q.KTO_PRIEMKI, teper=_t(7, 24))      # от обхода, но имя не по шаблону
    Q.dobavit(c, 'Z900-priemka5', 3, kto='x', teper=_t(7, 24))                  # по шаблону, но не от обхода
    Q.dobavit(c, 'Z9001-priemka', 3, kto=Q.KTO_PRIEMKI, teper=_t(7, 24))      # приёмка чужой сдачи с общим началом номера
    zakryto = PZ.zakryt_s3_pri_s5(c, Q, 'Z900', 'a7', _t(7, 30))
    assert zakryto == ['Z900-priemka']
    assert sost(c, 'Z902-priemka') == 'vzyata' and sost(c, 'Z900-priemkaX') == 'gotova' and sost(c, 'Z900-priemka5') == 'gotova' and sost(c, 'Z9001-priemka') == 'gotova'
    assert PZ.zakryt_s3_pri_s5(c, Q, 'Z900', 'a7', _t(7, 31)) == []              # повтор — ничего


def test_priemka_priemki_ne_zakryvaetsya(c):
    """Приёмка ПРИЁМКИ «<Z>-priemka-priemka» (обход создал, это проверка другой сдачи) под GLOB и eto_priemka подходит — строгая маска её не трогает (проба r14)."""
    s3_vozvrashchena(c)
    Q.dobavit(c, 'Z900-priemka-priemka', 3, kto=Q.KTO_PRIEMKI, teper=_t(7, 24))
    assert Q.eto_priemka(c, 'Z900-priemka-priemka')      # без строгой маски она бы закрылась
    assert PZ.zakryt_s3_pri_s5(c, Q, 'Z900', 'a7', _t(7, 30)) == ['Z900-priemka'] and sost(c, 'Z900-priemka-priemka') == 'gotova'


def test_rc20_otvet_ne_poluchen_tozhe_zakryvaet_s3(c):
    """rc=20 (таймаут/ssh): строка «выдана» всё равно пишется, проверка закреплена в priemka_proverka → s3 закрывается (принято r13)."""
    s3_vozvrashchena(c)
    rows = krug(c, [okno_s(A(7))], rc=20)
    assert [r.get('s3_snyato') for r in rows if r.get('hod')] == [['Z900-priemka']] and sost(c, 'Z900-priemka') == 'snyata'
    assert Q.priemka_sostoyanie(c)['proveryayut'] == {'Z900': 'a7'}


def test_zakryt_ne_trogaet_vzyatuyu_oknom_s3_toj_zhe_sdachi(c):
    s3_vozvrashchena(c)
    PZ.priemka_zadachami(c, Q, _t(7, 50), vkl={'all'})
    Q.vzyat_z(c, 'a6', 'Z900-priemka2', teper=_t(7, 52))      # окно уже работает над s3 этой сдачи — доведёт само
    assert PZ.zakryt_s3_pri_s5(c, Q, 'Z900', 'a7', _t(7, 53)) == ['Z900-priemka'] and sost(c, 'Z900-priemka2') == 'vzyata'


def test_zakryt_gotovaya_s3_priemka2_tozhe(c):
    s3_vozvrashchena(c)
    PZ.priemka_zadachami(c, Q, _t(7, 50), vkl={'all'})
    assert sost(c, 'Z900-priemka2') == 'gotova'
    assert sorted(PZ.zakryt_s3_pri_s5(c, Q, 'Z900', 'a7', _t(7, 51))) == ['Z900-priemka', 'Z900-priemka2']


def test_zakryt_prinyatuyu_s3_ne_trogaet(c):
    s3_vozvrashchena(c)
    c.execute("UPDATE zadachi SET sost='prinyata' WHERE z='Z900-priemka'")
    c.commit()
    assert PZ.zakryt_s3_pri_s5(c, Q, 'Z900', 'a7', _t(7, 34)) == [] and sost(c, 'Z900-priemka') == 'prinyata'


def test_ne_dostavleno_s3_ne_zakryvaetsya_i_suho_nichego_ne_pishet(c):
    s3_vozvrashchena(c)
    rows = krug(c, [okno_s(A(7))], suho=True)
    assert all('s3_snyato' not in r and not r.get('hod') for r in rows) and sost(c, 'Z900-priemka') == 'vozvrashchena'
    assert c.execute("SELECT COUNT(*) FROM priemka_proverka").fetchone()[0] == 0
    rows = krug(c, [okno_s(A(7))], rc=1)                                           # ssh не дошёл: проверка отпущена, s3 нетронута
    assert [r for r in rows if r['itog'] == 'выдана'] == [] and all('s3_snyato' not in r for r in rows)
    assert sost(c, 'Z900-priemka') == 'vozvrashchena' and Q.priemka_sostoyanie(c)['aktivno'] == 0


def test_sboj_zakrytiya_ne_valit_vydachu(c, monkeypatch):
    s3_vozvrashchena(c)

    def lomaetsya(*a, **k):
        raise RuntimeError('база заблокирована')

    monkeypatch.setattr(PZ, 'zakryt_s3_pri_s5', lomaetsya)
    rows = krug(c, [okno_s(A(7))])
    vyd = [r for r in rows if r['itog'] == 'выдана']
    assert len(vyd) == 1 and vyd[0]['hod'] and 'RuntimeError' in vyd[0]['s3_oshibka'] and sost(c, 'Z900-priemka') == 'vozvrashchena'


# ── (3) vzyat_z вернул None → «выдана» в ХОД не пишется ────────────────────────────────────────────────────────────────────────────────────
def test_vzyat_z_none_hod_vydana_ne_pishetsya(c, monkeypatch):
    Q.dobavit(c, 'Z950', 3, kto='dir', prioritet=3, teper=_t(7, 1))
    monkeypatch.setattr(Q, 'vzyat_z', lambda *a, **k: None)                       # кто-то успел раньше — задача уже не готова
    calls = []
    rows = krug(c, [okno_s(A(7))], calls=calls)
    nazn = [r for r in rows if r.get('nazn')]
    assert len(nazn) == 1 and nazn[0]['z'] is None and 'уже не готова' in nazn[0]['itog']
    assert calls == [] and all(not r.get('hod') for r in rows)                   # окну ничего не отправлено, строки «выдана» нет


def test_vzyat_priemku_none_hod_vydana_ne_pishetsya(c, monkeypatch):
    s3_vozvrashchena(c)
    monkeypatch.setattr(Q, 'vzyat_priemku', lambda *a, **k: None)
    calls = []
    rows = krug(c, [okno_s(A(7))], calls=calls)
    assert calls == [] and all(not r.get('hod') for r in rows) and any('уже не доступна' in r['itog'] for r in rows)
    assert sost(c, 'Z900-priemka') == 'vozvrashchena'                             # не выдали — и не закрывали


def test_net_ID_v_novom_kode():
    """Общее правило, не заплатка: в новых функциях нет номеров задач и имён окон."""
    for fn, imya in (('obhod_rabochie.py', 's5_vedet_okno'), ('priemka_zadachami.py', 'zakryt_s3_pri_s5')):
        t = open(os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', fn), encoding='utf-8').read()
        i = t.index('def ' + imya)
        telo = t[i:t.index('\ndef ', i + 5)]
        telo = re.sub(r'"""[\s\S]*?"""', '', telo)
        assert not re.search(r"\bZ\d{2,4}\b|'[ac]\d{1,2}'", telo), telo
