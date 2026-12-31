"""Z180-ochered-s38 (r13, директор 06:39): автор ручной приёмки — не только по имени.
Было: Z1807-priemka (завёл r12 вручную, текст «приёмка Z1803 для a16 (не автор): SHA …») выдавалась r12 в 05:35 и 06:36: zadacha_priemki не признавала её
(нет «[приёмка]» в начале, создана не obhod), автор по имени Z1807 — c7, а r12 сдал Z1803; ADRES_RE не видел «приёмка Z1803 для a16».
Теперь: PRIEMKA_TEKST_RE / ADRES_RE принимают «приёмка <Z> для aN» и «приёмка Z… (не автор)»; avtory_priemki — сдавший <Z> по имени И сдавший названную Z.
Базы — только временные."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 100000
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
TEKST_Z1807 = 'приёмка Z1803 для a16 (не автор): SHA 1a2b3c4d5 · проверить по review-checklist'
Z = 'Z1807-priemka'


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')


def ochered_z1807(c, tekst=TEKST_Z1807):
    """Как в очереди 31.12: Z1803 сдал r12, Z1807 сдал c7; потом r12 вручную завёл Z1807-priemka с текстом «приёмка Z1803 для a16 (не автор)»."""
    for z, avtor in (('Z1803', 'r12'), ('Z1807', 'c7')):
        Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=f'задача {z}', teper=T0)
        assert Q.vzyat_z(c, avtor, z, teper=T0 + 1)
        Q.sdat(c, z, avtor, 'сделано', teper=T0 + 2)
    Q.dobavit(c, Z, 3, kto='r12', prioritet=1, tekst=tekst, teper=T0 + 3)
    return c


# ───── (a) формат ручной приёмки ─────
@pytest.mark.parametrize('tekst,adres', [(TEKST_Z1807, 'a16'), ('приёмка Z180-ochered-s31 для remlab-a8w1: x', 'a8w1'), ('Приёмка Z177-q113 (не автор)', None),
                                         ('[приёмка] для a10 · принять Z177-q113', 'a10'), ('принять для a10', None), ('приёмка для a10', None)])
def test_adres_i_priznak_ruchnoj_priemki(tekst, adres):
    assert Q.adresat_zadachi(tekst) == adres
    c = Q.otkryt()
    Q.dobavit(c, Z, 3, kto='r12', prioritet=1, tekst=tekst, teper=T0)
    assert Q.zadacha_priemki(c, Z) is (tekst != 'принять для a10' and tekst != 'приёмка для a10')


def test_ne_priemka_po_imeni_tekst_ne_dejstvuet():
    c = Q.otkryt()
    Q.dobavit(c, 'Z1808', 3, kto='r12', prioritet=1, tekst=TEKST_Z1807, teper=T0)      # имя без «-priemka» — не приёмка
    assert not Q.zadacha_priemki(c, 'Z1808') and Q.avtory_priemki(c, 'Z1808') == set()


# ───── (b) авторы: по имени и названная Z ─────
def test_avtory_z1807_c7_po_imeni_i_r12_nazvannaya_z1803():
    c = ochered_z1807(Q.otkryt())
    assert Q.avtor_priemki(c, Z) == 'c7'
    assert Q.avtory_priemki(c, Z) == {'c7', 'r12'}


# ───── (c) очередь: r12 и c7 не берут, a16 берёт ─────
def test_vzyat_i_vzyat_z_avtory_ne_berut_adresat_a16_beryot():
    c = ochered_z1807(Q.otkryt())
    for kto in ('r12', 'c7', 'a4'):
        assert Q.vzyat(c, kto, napr=3, teper=T0 + 10) is None
        assert Q.vzyat_z(c, kto, Z, teper=T0 + 11) is None
    assert {r['z']: r['sost'] for r in Q.spisok(c)}[Z] == 'gotova'
    r = Q.vzyat(c, 'a16', napr=3, teper=T0 + 12)
    assert r and r['z'] == Z and r['ispolnitel'] == 'a16'


def test_vzyat_a16_zanyat_berjot_ne_avtor_vmesto_a16_a_ne_r12_c7():
    c = ochered_z1807(Q.otkryt())
    Q.dobavit(c, 'Z399', 3, kto='c2', prioritet=9, tekst='своя работа a16', teper=T0 + 4)
    assert Q.vzyat_z(c, 'a16', 'Z399', teper=T0 + 5)      # a16 занят — приёмку берёт любой НЕ автор
    assert Q.vzyat(c, 'r12', napr=3, teper=T0 + 10) is None
    assert Q.vzyat(c, 'c7', napr=3, teper=T0 + 11) is None
    r = Q.vzyat(c, 'a4', napr=3, teper=T0 + 12)
    assert r and r['z'] == Z and r['ispolnitel'] == 'a4'


def test_vzyat_z_a16_zanyat_avtory_po_nomeru_ne_berut_ne_avtor_beryot():
    c = ochered_z1807(Q.otkryt())
    Q.dobavit(c, 'Z399', 3, kto='c2', prioritet=9, tekst='своя работа a16', teper=T0 + 4)
    assert Q.vzyat_z(c, 'a16', 'Z399', teper=T0 + 5)      # a16 занят — по номеру берёт любой НЕ автор
    assert Q.vzyat_z(c, 'r12', Z, teper=T0 + 10) is None
    assert Q.vzyat_z(c, 'c7', Z, teper=T0 + 11) is None
    r = Q.vzyat_z(c, 'a4', Z, teper=T0 + 12)
    assert r and r['ispolnitel'] == 'a4'


# ───── (c) пул ─────
def okno_s(okno_, mashina='algor', n='3'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=12, last='', z='Z177', napravlenie=n, vedN=n)


def krug(c, stroki):
    return VP.vydacha_pula(stroki, VED7, {}, '[07:05] c2 → директору: готово\n', lambda m, k, v='': 0, {}, T0 + 3600, suho=False, vkl={'3'}, Q=Q, c=c,
                           konf=R.proverit_konfig({}), resursy=R.razobrat_limity(LIMITY))


def vydano(rows):
    return {r['okno']: r['z'] for r in rows if r['itog'] == 'выдана'}


def test_pul_ne_okno_mnozhestvo_avtorov():
    c = ochered_z1807(Q.otkryt())
    row = [r for r in VP.otkrytye(c) if r['z'] == Z][0]
    assert row['ne_okno'] == {'c7', 'r12'} and row['tolko_okno'] == 'a16'


def test_pul_a16_zhiv_poluchaet_tolko_on():
    c = ochered_z1807(Q.otkryt())
    rows = krug(c, [okno_s('work:remlab-r12'), okno_s('common:remlab-c7', 'common'), okno_s('work:remlab-a16')])
    assert vydano(rows) == {'algor work:remlab-a16': Z}


def test_pul_a16_ne_zhiv_avtory_r12_c7_ne_poluchayut():
    c = ochered_z1807(Q.otkryt())
    rows = krug(c, [okno_s('work:remlab-r12'), okno_s('common:remlab-c7', 'common')])      # a16 в круге нет; остались только авторы
    assert vydano(rows) == {} and {r['z']: r['sost'] for r in Q.spisok(c)}[Z] == 'gotova'


def test_pul_a16_ne_zhiv_beryot_ne_avtor_vmesto_a16():
    c = ochered_z1807(Q.otkryt())
    rows = krug(c, [okno_s('work:remlab-r12'), okno_s('common:remlab-c7', 'common'), okno_s('work:remlab-a4')])
    assert vydano(rows) == {'algor work:remlab-a4': Z}
    assert 'вместо a16' in [r for r in rows if r['itog'] == 'выдана'][0]['hod']


# ───── CR a1 (1): raspredelit с множеством ne_okno — ни один из авторов не получает ─────
def _okno_r(kto):
    return dict(mashina='algor', okno=f'work:remlab-{kto}', vid='prostoj', minuty=30, last='', z='', napravlenie='3', vedN='3')


def test_raspredelit_mnozhestvo_ne_okno_avtory_ne_poluchayut_chuzhoj_poluchaet():
    c = ochered_z1807(Q.otkryt(), tekst='приёмка Z1803 (не автор): SHA 1a2b3c4d5')      # без адреса: решает только ne_okno
    zad = VP.otkrytye(c)
    pr = [z for z in zad if z['z'] == Z][0]
    assert pr['ne_okno'] == {'c7', 'r12'} and pr['tolko_okno'] is None
    ved = {'1': ('router', 'рабочие:r13')}
    res = {'algor': dict(ozu_gb=4.0, nedelya_pct=10, okno5ch_pct=10)}
    konf = R.proverit_konfig({})
    plan = R.raspredelit(zad, [_okno_r('c7'), _okno_r('r12')], ved, res, konf)
    assert [a['z'] for a in plan['naznacheniya']] == []
    plan2 = R.raspredelit(zad, [_okno_r('c7'), _okno_r('r12'), _okno_r('a6')], ved, res, konf)
    assert [(a['okno'], a['z']) for a in plan2['naznacheniya']] == [('algor work:remlab-a6', Z)]


# ───── CR a1 (2): названная Z с хвостом имени (Z180-ochered-s31) ─────
def test_nazvannaya_z_s_hvostom_imeni_avtor_ne_beryot():
    c = Q.otkryt()
    for z, avtor in (('Z180-ochered-s31', 'a9'), ('Z1807', 'c7')):
        Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=f'задача {z}', teper=T0)
        assert Q.vzyat_z(c, avtor, z, teper=T0 + 1)
        Q.sdat(c, z, avtor, 'сделано', teper=T0 + 2)
    Q.dobavit(c, Z, 3, kto='r12', prioritet=1, tekst='приёмка Z180-ochered-s31 для a16 (не автор): SHA 1a2b3c4d5', teper=T0 + 3)
    assert Q.adresat_zadachi('приёмка Z180-ochered-s31 для a16 (не автор)') == 'a16'
    assert Q.avtory_priemki(c, Z) == {'c7', 'a9'}
    Q.dobavit(c, 'Z399', 3, kto='c2', prioritet=9, tekst='своя работа a16', teper=T0 + 4)
    assert Q.vzyat_z(c, 'a16', 'Z399', teper=T0 + 5)      # a16 занят — берёт любой НЕ автор
    assert Q.vzyat(c, 'a9', napr=3, teper=T0 + 10) is None
    assert Q.vzyat_z(c, 'a9', Z, teper=T0 + 11) is None
    r = Q.vzyat(c, 'a4', napr=3, teper=T0 + 12)
    assert r and r['z'] == Z and r['ispolnitel'] == 'a4'
