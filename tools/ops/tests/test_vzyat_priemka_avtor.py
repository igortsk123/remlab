"""Z180-ochered-s31 (r13, директор 03:13, дефект выдачи): приёмку не выдавать автору; «для aN» — адресату, а если aN занят/не жив — любому НЕ автору (в ХОД «вместо aN»).
Было: Z177-q113-priemka («[приёмка] для a10 · принять Z177-q113 …») выдали не адресату: адрес после метки «[приёмка]» не читался, а у приёмки, заведённой вручную (не обходом),
автора не проверяли. Теперь: `zadacha_priemki` (обход ИЛИ «[приёмка]» в начале текста) → `avtor_priemki`; `ADRES_RE` читает адрес после метки; `adres_vmesto` / `otkrytye(zhivye)` — «вместо aN».
Базы — только временные."""
import os
import sys
from zoneinfo import ZoneInfo
import datetime as _dt

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 100000
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731

TEKST_Q113 = '[приёмка] для a10 · принять Z177-q113 (a11: M9d без «ключ») через proverka-maketa.mjs'
TEKST_R19 = '[приёмка] для a9 · принять Z177-r19 по review-checklist'


def _t(chas, minuta):
    return _dt.datetime(2026, 12, 31, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')


def sdana_i_priemka(c, osn, avtor, tekst, kto_priemki='obhod'):
    """Задача osn (напр. 3) сдана окном avtor; потом заведена «<osn>-priemka» с текстом tekst (kto_priemki: obhod — как обход, c2 — вручную)."""
    Q.dobavit(c, osn, 3, kto='c2', prioritet=5, tekst=f'задача {osn}', teper=T0)
    assert Q.vzyat_z(c, avtor, osn, teper=T0 + 1)
    Q.sdat(c, osn, avtor, 'сделано', teper=T0 + 2)
    Q.dobavit(c, osn + '-priemka', 3, kto=kto_priemki, prioritet=1, tekst=tekst, teper=T0 + 3)
    return osn + '-priemka'


def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def krug(c, stroki, calls=None):
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return 0

    return VP.vydacha_pula(stroki, VED7, {}, HOD_TIHIJ, zapusk, {}, _t(7, 30), suho=False, vkl={'3'}, Q=Q, c=c, konf=KONF, resursy=RES)


def vydano(rows):
    return {r['okno']: r['z'] for r in rows if r['itog'] == 'выдана'}


# ───── адрес после метки «[приёмка]» ─────
@pytest.mark.parametrize('tekst,ozhid', [(TEKST_Q113, 'a10'), ('[приёмка] Бриф для a9 · проверить', 'a9'), ('[Приёмка]  для remlab-a8w1: x', 'a8w1'), ('для a14: пачка', 'a14'),
                                         ('[приёмка] Z177-q9 · для a10 — позже в тексте', None), ('принять для a10', None)])
def test_adresat_posle_metki_priemka(tekst, ozhid):
    assert Q.adresat_zadachi(tekst) == ozhid


# ───── п.1: автор исходной Z не получает её приёмку — ни обходная, ни заведённая вручную ─────
@pytest.mark.parametrize('kto_priemki', ['obhod', 'c2'])
def test_q113_priemka_avtoru_a11_ne_vydayotsya_vzyat_i_vzyat_z(kto_priemki):
    c = Q.otkryt()
    z = sdana_i_priemka(c, 'Z177-q113', 'a11', TEKST_Q113, kto_priemki)
    assert Q.avtor_priemki(c, z) == 'a11'
    assert Q.vzyat(c, 'a11', napr=3, teper=T0 + 10) is None
    assert Q.vzyat_z(c, 'a11', z, teper=T0 + 11) is None
    assert {r['z']: r['sost'] for r in Q.spisok(c)}[z] == 'gotova'


@pytest.mark.parametrize('kto_priemki', ['obhod', 'c2'])
def test_q113_priemka_chuzhomu_neadresatu_ne_otdayotsya_adresat_svoboden(kto_priemki):
    c = Q.otkryt()
    z = sdana_i_priemka(c, 'Z177-q113', 'a11', TEKST_Q113, kto_priemki)
    assert Q.vzyat(c, 'a14', napr=3, teper=T0 + 10) is None      # адрес a10 (после «[приёмка]») читается, a10 не занят — a14 не берёт
    assert Q.vzyat_z(c, 'a14', z, teper=T0 + 11) is None
    r = Q.vzyat(c, 'a10', napr=3, teper=T0 + 12)
    assert r and r['z'] == z and r['ispolnitel'] == 'a10'


def test_pul_q113_priemka_ne_avtoru_a11_adresat_a10_poluchaet():
    c = Q.otkryt()
    z = sdana_i_priemka(c, 'Z177-q113', 'a11', TEKST_Q113)
    rows = krug(c, [okno_s(A(11)), okno_s(A(10))])
    assert vydano(rows) == {'algor work:remlab-a10': z}
    assert not any(r['okno'].endswith('a11') and r['itog'] == 'выдана' for r in rows)


def test_pul_q113_priemka_edinstvennoe_okno_avtor_ne_poluchaet():
    c = Q.otkryt()
    z = sdana_i_priemka(c, 'Z177-q113', 'a11', TEKST_Q113)
    rows = krug(c, [okno_s(A(11))])
    assert vydano(rows) == {} and {r['z']: r['sost'] for r in Q.spisok(c)}[z] == 'gotova'


# ───── п.2: «для aN» — aN, пока жив и свободен; иначе любой НЕ автор, «вместо aN» ─────
def test_pul_r19_priemka_adresat_a9_zanyat_beryot_ne_avtor_a4_a_ne_avtor_a1_vmesto_a9():
    c = Q.otkryt()
    z = sdana_i_priemka(c, 'Z177-r19', 'a1', TEKST_R19)
    Q.dobavit(c, 'Z399', 3, kto='c2', prioritet=9, tekst='своя работа a9', teper=T0 + 5)
    assert Q.vzyat_z(c, 'a9', 'Z399', teper=T0 + 6)      # a9 занят
    rows = krug(c, [okno_s(A(1)), okno_s(A(4))])
    assert vydano(rows) == {'algor work:remlab-a4': z}
    r4 = [r for r in rows if r['okno'].endswith('a4') and r['itog'] == 'выдана'][0]
    assert 'вместо a9' in r4['hod']
    assert c.execute("SELECT kto, tekst FROM sobytiya WHERE z=? AND dejstvie='vmesto'", (z,)).fetchone()['tekst'] == 'вместо a9'


def test_pul_r19_priemka_adresat_a9_ne_zhiv_ne_v_spiske_beryot_ne_avtor():
    c = Q.otkryt()
    z = sdana_i_priemka(c, 'Z177-r19', 'a1', TEKST_R19)      # a9 в очереди свободен, но окна a9 в круге нет (не жив)
    rows = krug(c, [okno_s(A(1)), okno_s(A(4))])
    assert vydano(rows) == {'algor work:remlab-a4': z}
    assert 'вместо a9' in [r for r in rows if r['itog'] == 'выдана'][0]['hod']


def test_pul_r19_priemka_adresat_a9_zhiv_i_svoboden_beryot_tolko_on_bez_vmesto():
    c = Q.otkryt()
    z = sdana_i_priemka(c, 'Z177-r19', 'a1', TEKST_R19)
    rows = krug(c, [okno_s(A(1)), okno_s(A(4)), okno_s(A(9))])
    assert vydano(rows) == {'algor work:remlab-a9': z}
    assert 'вместо' not in [r for r in rows if r['itog'] == 'выдана'][0]['hod']


def test_pul_r19_priemka_avtor_a1_edinstvennyj_svobodnyj_ne_beryot_dazhe_pri_zanyatom_adresate():
    c = Q.otkryt()
    z = sdana_i_priemka(c, 'Z177-r19', 'a1', TEKST_R19)
    rows = krug(c, [okno_s(A(1))])
    assert vydano(rows) == {} and {r['z']: r['sost'] for r in Q.spisok(c)}[z] == 'gotova'


def test_vzyat_priemka_adresat_zanyat_ne_avtor_beryot_s_sobytiem_vmesto_avtor_net():
    c = Q.otkryt()
    z = sdana_i_priemka(c, 'Z177-r19', 'a1', TEKST_R19)
    Q.dobavit(c, 'Z399', 3, kto='c2', prioritet=9, tekst='своя a9', teper=T0 + 5)
    assert Q.vzyat_z(c, 'a9', 'Z399', teper=T0 + 6)
    assert Q.vzyat(c, 'a1', napr=3, teper=T0 + 10) is None      # автор — нет, даже когда адресат занят
    r = Q.vzyat(c, 'a14', napr=3, teper=T0 + 11)
    assert r and r['z'] == z and r['ispolnitel'] == 'a14'
    assert c.execute("SELECT tekst FROM sobytiya WHERE z=? AND dejstvie='vmesto' AND kto='a14'", (z,)).fetchone()['tekst'] == 'вместо a9'


def test_vzyat_priemka_adresat_na_predele_s17_zanyat():
    c = Q.otkryt()
    z = sdana_i_priemka(c, 'Z177-r19', 'a1', TEKST_R19)
    for i in range(Q.VZYATO_PREDEL_OKNA):      # у a9 три взятых, все «жду» — новую он не возьмёт (s17)
        Q.dobavit(c, f'Z39{i}', 3, kto='c2', prioritet=9, tekst=f'w{i}', teper=T0 + 5 + i)
        assert Q.vzyat_z(c, 'a9', f'Z39{i}', teper=T0 + 20 + i)
        Q.zhdet(c, f'Z39{i}', 'a9', 'жду стенд', teper=T0 + 30 + i)
    assert Q.adresat_zanyat(c, 'a9')
    r = Q.vzyat(c, 'a14', napr=3, teper=T0 + 50)
    assert r and r['z'] == z


def test_obychnaya_zadacha_dlya_aN_vmesto_ne_rabotaet_tolko_priemki():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, kto='c2', prioritet=1, tekst='для a9: пачка', teper=T0)
    Q.dobavit(c, 'Z399', 3, kto='c2', prioritet=9, tekst='своя a9', teper=T0 + 1)
    assert Q.vzyat_z(c, 'a9', 'Z399', teper=T0 + 2)
    assert Q.vzyat_z(c, 'a14', 'Z500', teper=T0 + 3) is None      # s25 остаётся: обычная «для a9» занятому адресату не уходит чужому
