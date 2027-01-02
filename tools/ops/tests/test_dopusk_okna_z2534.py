"""Z2534: единая функция допуска ochered_rabochih.dopusk_okna — ОДНО решение «можно ли окну выдать задачу» для пула (raspredelit(dopusk=…)) и для vzyat / vzyat_z / vzyat_priemku (priemka_vybrat);
следующая совместимая Z в том же круге, когда назначенная не взялась. Причина: 17 из 26 отказов пула за час — «проверка уже не доступна для проверки (взята другим, лимит проверяющих или своя сдача)»:
планировщик исключал для приёмки s5 только ПОСЛЕДНЕГО сдавшего, а vzyat_priemku — всех исполнителей, лимит проверяющих и Фигму.
Настоящая очередь (SQLite во временной папке), настоящие ochered_rabochih / vydacha_pula / raspredelenie_okon; живая очередь, ~/.local и tmux не трогаются (подставные — запуск в окно и время)."""
import datetime as dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import priemka_zadachami as PZ  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

PUNKTY = {str(i): 'ok' for i in range(1, 15)}
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731


def _t(chas, minuta):
    return dt.datetime(2026, 12, 31, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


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


def krug(c, stroki, vkl=('3',), sost=None, teper=None, rc=0, calls=None):
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return rc

    return VP.vydacha_pula(stroki, VED7, {}, HOD_TIHIJ, zapusk, {} if sost is None else sost, teper or _t(7, 30), vkl=set(vkl), Q=Q, c=c, konf=KONF, resursy=RES)


def vydano(rows):
    return {r['okno'].split('remlab-')[-1]: r['z'] for r in rows if r['itog'] == 'выдана'}


def sdana(c, z, kto='a1', napr=3, t=None, tekst='бриф', prioritet=3):
    t = t or _t(7, 0)
    Q.dobavit(c, z, napr, kto='dir', prioritet=prioritet, tekst=tekst, teper=t - 3600)
    Q.vzyat_z(c, kto, z, teper=t - 1800)
    Q.sdat(c, z, kto, 'SHA abc123 · отчёт', teper=t)


def sdacha_s5(c, z):
    """Строка s5 (как её даёт пул) для сдачи z — из живого состояния очереди."""
    return next(r for r in VP.otkrytye(c, pvkl={'all'}) if r['z'] == z + '-priemka')


def otvety(c, z, okna):
    """{окно: (пул разрешает, vzyat_priemku отдал бы)} для сдачи z. Это и есть «одна пара — один ответ»."""
    out = {}
    row = sdacha_s5(c, z)
    for k in okna:
        pul = Q.dopusk_okna(c, row, k, dict(rezhim='pul', predel=False))
        try:
            vz = Q.priemka_vybrat(c, k, z=z) is not None
        except Q.UzheVzyataError:
            vz = False
        out[k] = (pul[0], vz, pul[1])
    return out


# ───────────── (1) одна пара (окно, приёмка) — один ответ в пуле и в vzyat_priemku ─────────────
def test_soispolnitel_ne_poslednij_sdavshij_odin_otvet(c):
    Q.dobavit(c, 'Z900', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(6, 0))
    Q.vzyat_z(c, 'a3', 'Z900', teper=_t(6, 10))
    Q.osvobodit(c, 'Z900', 'a3', 'передаю', teper=_t(6, 20))
    Q.vzyat_z(c, 'a8', 'Z900', teper=_t(6, 30))
    Q.sdat(c, 'Z900', 'a8', 'SHA abc123 · отчёт', teper=_t(7, 0))
    o = otvety(c, 'Z900', ['a3', 'a8', 'a6'])
    assert o['a3'][:2] == (False, False) and o['a3'][2] == 'avtor'      # брал задачу раньше — не последний сдавший: раньше планировщик его допускал, vzyat_priemku нет
    assert o['a8'][:2] == (False, False) and o['a8'][2] == 'avtor'
    assert o['a6'][:2] == (True, True)
    assert sdacha_s5(c, 'Z900')['ne_okno'] == {'a3', 'a8'}      # планировщик теперь видит ВСЕХ исполнителей, как vzyat_priemku


def test_limit_proveryayushchih_odin_otvet(c, monkeypatch):
    monkeypatch.setattr(Q, 'PRIEMKA_ZA_RAZ_MIN', 3)      # Z4324: по умолчанию предел max(10, хвост); сценарий про исчерпанный предел — прежние 3
    monkeypatch.setattr(Q, 'PRIEMKA_ZA_RAZ_MAX', 3)
    for i, z in enumerate(['Z900', 'Z901', 'Z902', 'Z903']):
        sdana(c, z, kto=f'a{i + 1}', t=_t(7, i))
    for k in ('b1', 'b2', 'b3'):
        assert Q.vzyat_priemku(c, k, teper=_t(7, 20)) is not None      # хвост 4 ≤ 10 → до 3 проверяющих
    o = otvety(c, 'Z903', ['b4', 'a6'])
    assert o['b4'][:2] == (False, False) and o['b4'][2] == 'limit'
    assert o['a6'][:2] == (False, False) and o['a6'][2] == 'limit'
    Q.priemka_verdikt(c, 'Z900', 'b1', 'PASS', 'abcdef1234567', PUNKTY, '', teper=_t(7, 30))
    o = otvety(c, 'Z903', ['b4'])
    assert o['b4'][:2] == (True, True)      # слот освободился — оба ответа поменялись одновременно


def test_zanyata_drugim_odin_otvet(c):
    sdana(c, 'Z900', kto='a1')
    assert Q.vzyat_priemku(c, 'b1', teper=_t(7, 20))['z'] == 'Z900'
    o = otvety(c, 'Z900', ['b2', 'a6', 'b1'])
    assert o['b2'][:3] == (False, False, 'zanyata') and o['a6'][:3] == (False, False, 'zanyata')
    assert o['b1'][:2] == (False, False)      # сама проверяет: приёмщик с активной проверкой вторую не берёт (UzheVzyataError → нет)
    sdana(c, 'Z901', kto='a2', t=_t(7, 5))
    assert otvety(c, 'Z901', ['b1'])['b1'] == (False, False, 'aktivnaya')      # у b1 уже идёт проверка Z900 — вторую не берёт: vzyat_priemku отказывает, пул окно в расчёт не берёт


def test_figma_priemka_odin_otvet(c):
    sdana(c, 'Z900', kto='p3', tekst='НУЖНА ФИГМА · залить M7')
    o = otvety(c, 'Z900', ['r4', 'c1', 'p5', 'c5', 'p3'])
    assert o['r4'][:3] == (False, False, 'figma') and o['c1'][:3] == (False, False, 'figma')
    assert o['p5'][:2] == (True, True) and o['c5'][:2] == (True, True)
    assert o['p3'][:3] == (False, False, 'avtor')


def test_napr_i_z_otbor_priemka_vybrat(c):
    sdana(c, 'Z900', kto='a1', napr=3)
    row = sdacha_s5(c, 'Z900')
    assert Q.dopusk_okna(c, row, 'a6', dict(rezhim='priemka', napr=4))[1] == 'napr'
    assert Q.dopusk_okna(c, row, 'a6', dict(rezhim='priemka', z='Z777'))[1] == 'ne_ta_z'
    assert Q.dopusk_okna(c, row, 'a6', dict(rezhim='priemka', napr=3, z='Z900')) == (True, '')


# ───────────── пул: приёмка не уходит окну, которому её не отдать; лимит и «одна сдача — одно окно» ─────────────
def test_pul_ne_daet_soispolnitelyu_i_ne_teryaet_krug(c):
    Q.dobavit(c, 'Z900', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(6, 0))
    Q.vzyat_z(c, 'a3', 'Z900', teper=_t(6, 10))
    Q.osvobodit(c, 'Z900', 'a3', 'передаю', teper=_t(6, 20))
    Q.vzyat_z(c, 'a8', 'Z900', teper=_t(6, 30))
    Q.sdat(c, 'Z900', 'a8', 'SHA abc123 · отчёт', teper=_t(7, 0))
    PZ.priemka_zadachami(c, Q, _t(7, 20), vkl={'all'})
    rows = krug(c, [okno_s(A(3)), okno_s(A(6))])
    assert vydano(rows) == {'a6': 'Z900-priemka'}      # a3 стоит раньше по порядку окон, но он исполнитель — приёмка у a6, а не «a3 → уже не доступна»
    assert not any('не доступна для проверки' in r['itog'] for r in rows)
    rows = krug(c, [okno_s(A(3))], teper=_t(7, 40))
    assert not vydano(rows) and not any('не доступна для проверки' in r['itog'] for r in rows)


def test_pul_limit_ischerpan_sleduyushchaya_obychnaya(c, monkeypatch):
    monkeypatch.setattr(Q, 'PRIEMKA_ZA_RAZ_MIN', 3)      # Z4324: по умолчанию предел max(10, хвост); сценарий про исчерпанный предел — ставим малый
    monkeypatch.setattr(Q, 'PRIEMKA_ZA_RAZ_MAX', 3)
    for i, z in enumerate(['Z900', 'Z901', 'Z902', 'Z903']):
        sdana(c, z, kto=f'a{i + 1}', t=_t(7, i), prioritet=1)
    for k in ('b1', 'b2', 'b3'):
        assert Q.vzyat_priemku(c, k, teper=_t(7, 20)) is not None
    Q.dobavit(c, 'Z951', 3, kto='dir', prioritet=5, teper=_t(7, 21))
    rows = krug(c, [okno_s(A(6))])
    assert vydano(rows) == {'a6': 'Z951'}      # лимит исчерпан — сдача Z903 окну не назначается, окно получает обычную задачу, а не теряет круг
    assert not any('не доступна для проверки' in r['itog'] for r in rows)


def test_pul_naznachennye_v_kruge_sdachi_zanimayut_limit(c, monkeypatch):
    monkeypatch.setattr(Q, 'PRIEMKA_ZA_RAZ_MIN', 3)      # Z4324: см. выше
    monkeypatch.setattr(Q, 'PRIEMKA_ZA_RAZ_MAX', 3)
    for i, z in enumerate(['Z900', 'Z901', 'Z902', 'Z903', 'Z904']):
        sdana(c, z, kto=f'a{i + 1}', t=_t(7, i), prioritet=1)
    for k in ('b1', 'b2'):
        assert Q.vzyat_priemku(c, k, teper=_t(7, 20)) is not None      # 2 из 3 проверяющих заняты — остался один слот
    Q.dobavit(c, 'Z951', 3, kto='dir', prioritet=5, teper=_t(7, 21))
    Q.dobavit(c, 'Z952', 3, kto='dir', prioritet=5, teper=_t(7, 22))
    rows = krug(c, [okno_s(A(6)), okno_s(A(7)), okno_s(A(8))])
    v = vydano(rows)
    assert len(v) == 3 and sum(1 for z in v.values() if z.endswith('-priemka')) == 1 and {z for z in v.values() if not z.endswith('-priemka')} == {'Z951', 'Z952'}
    assert not any('не доступна для проверки' in r['itog'] for r in rows)
    assert Q.priemka_sostoyanie(c)['aktivno'] == 3


# ───────────── (2) следующая Z в том же круге ─────────────
def _gonka(monkeypatch, z_perehvat, kto_drugoj='a9'):
    """Окно a1 идёт за z_perehvat, но между расчётом и взятием её берёт другое окно (честная гонка за первую Z)."""
    orig = Q.vzyat_z
    seen = []

    def vzyat_z(c_, kto_, z_, **kw):
        if z_ == z_perehvat and not seen:
            seen.append(1)
            orig(c_, kto_drugoj, z_, teper=kw.get('teper'))
        return orig(c_, kto_, z_, **kw)
    monkeypatch.setattr(Q, 'vzyat_z', vzyat_z)


def test_gonka_za_pervuyu_z_okno_poluchaet_vtoruyu_v_tom_zhe_kruge(c, monkeypatch):
    Q.dobavit(c, 'Z500', 3, kto='dir', prioritet=3, teper=_t(7, 0))
    Q.dobavit(c, 'Z501', 3, kto='dir', prioritet=5, teper=_t(7, 1))
    _gonka(monkeypatch, 'Z500')
    calls = []
    rows = krug(c, [okno_s(A(1))], calls=calls)
    assert vydano(rows) == {'a1': 'Z501'} and len(calls) == 1
    assert {r['z']: r['sost'] for r in Q.spisok(c)} == {'Z500': 'vzyata', 'Z501': 'vzyata'}
    pervaya = [r for r in rows if r.get('z_nazn') == 'Z500']
    assert pervaya and 'уже не готова' in pervaya[0]['itog']      # первая попытка видна в журнале причиной, вторая — выдачей


def test_gonka_za_pervuyu_priemku_okno_poluchaet_sleduyushchuyu(c, monkeypatch):
    sdana(c, 'Z900', kto='a8', t=_t(7, 0), prioritet=1)
    sdana(c, 'Z901', kto='a7', t=_t(7, 1), prioritet=1)
    orig = Q.vzyat_priemku
    seen = []

    def vp(c_, kto_, *a, **kw):
        if not seen:
            seen.append(1)
            orig(c_, 'b1', z='Z900', teper=kw.get('teper'))      # чужое окно успело взять Z900
        return orig(c_, kto_, *a, **kw)
    monkeypatch.setattr(Q, 'vzyat_priemku', vp)
    rows = krug(c, [okno_s(A(6))])
    assert vydano(rows) == {'a6': 'Z901-priemka'}
    assert Q.priemka_sostoyanie(c)['proveryayut'] == {'Z900': 'b1', 'Z901': 'a6'}


def test_nedostavka_v_okno_bez_povtora_v_kruge(c):
    Q.dobavit(c, 'Z500', 3, kto='dir', prioritet=3, teper=_t(7, 0))
    Q.dobavit(c, 'Z501', 3, kto='dir', prioritet=5, teper=_t(7, 1))
    calls = []
    rows = krug(c, [okno_s(A(1))], rc=1, calls=calls)
    assert not vydano(rows) and len(calls) == 1      # слать в то же окно вторую строку подряд нельзя — оно занято/сжимает контекст
    assert {r['z']: r['sost'] for r in Q.spisok(c)} == {'Z500': 'gotova', 'Z501': 'gotova'}


def test_zapret_pary_okno_poluchaet_sleduyushchuyu_z(c):
    Q.dobavit(c, 'Z500', 3, kto='dir', prioritet=3, teper=_t(7, 0))
    Q.dobavit(c, 'Z501', 3, kto='dir', prioritet=5, teper=_t(7, 1))
    sost = {}
    krug(c, [okno_s(A(1))], rc=1, sost=sost, teper=_t(7, 30))
    assert sost == {'par algor work:remlab-a1 Z500': _t(7, 30)}
    rows = krug(c, [okno_s(A(1))], sost=sost, teper=_t(7, 40))
    assert vydano(rows) == {'a1': 'Z501'}      # пара a1+Z500 в запрете 15 мин — раньше круг пропадал, теперь окно берёт Z501
    assert any('в запрете' in r['itog'] for r in rows)


def test_uzhe_vzyata_okno_zanyato_bez_povtora(c, monkeypatch):
    Q.dobavit(c, 'Z500', 3, kto='dir', prioritet=3, teper=_t(7, 0))
    Q.dobavit(c, 'Z501', 3, kto='dir', prioritet=5, teper=_t(7, 1))

    def vzyat_z(c_, kto_, z_, **kw):
        raise Q.UzheVzyataError('a1: уже взята Z9')
    monkeypatch.setattr(Q, 'vzyat_z', vzyat_z)
    rows = krug(c, [okno_s(A(1))])
    assert not vydano(rows) and sum(1 for r in rows if r.get('nazn')) == 1      # окно занято — повторять нечего


# ───────────── (3) условия допуска: каждое — свой код и один ответ во ВСЕХ путях ─────────────
def test_figma_okno_bez_figmy_propuskaet_dve_figma_zadachi(c):
    Q.dobavit(c, 'Z1', 3, kto='dir', prioritet=1, tekst='НУЖНА ФИГМА · залить M7', teper=_t(7, 0))
    Q.dobavit(c, 'Z2', 3, kto='dir', prioritet=1, tekst='НУЖНА ФИГМА · значки', teper=_t(7, 1))
    Q.dobavit(c, 'Z3', 3, kto='dir', prioritet=5, tekst='обычная', teper=_t(7, 2))
    Q.dobavit(c, 'Z4', 3, kto='dir', prioritet=5, tekst='обычная вторая', teper=_t(7, 3))
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z1'), 'r4') == (False, 'figma')
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z3'), 'r4') == (True, '')
    assert Q.vzyat(c, 'r4', napr=3, teper=_t(7, 40))['z'] == 'Z3'      # vzyat: пропустила две Фигма-задачи, взяла обычную
    rows = krug(c, [okno_s(A(11))], teper=_t(7, 41))      # пул: a11 — окно algor, без Фигмы
    assert vydano(rows) == {'a11': 'Z4'}      # пропустила две Фигма-задачи, взяла обычную
    assert {r['z']: r['sost'] for r in Q.spisok(c)}['Z1'] == 'gotova'
    with pytest.raises(Q.FigmaError):
        Q.vzyat_z(c, 'a12', 'Z1', teper=_t(7, 42))


def test_ne_pN_lyubym_sposobom_vzyatiya(c):
    tekst = '[приёмщик не автор: не p9, не p2, не p17] приёмка Z1930 v2 (иконка): состав для вливания — p9/z1930-ikonka'
    Q.dobavit(c, 'Z1931', 3, kto='dir', prioritet=1, tekst=tekst, teper=_t(7, 0))
    z = Q._zadacha(c, 'Z1931')
    for k in ('p9', 'p2', 'p17'):
        assert Q.dopusk_okna(c, z, k) == (False, 'ne_okno'), k
    assert Q.dopusk_okna(c, z, 'p3') == (True, '')
    assert Q.vzyat(c, 'p17', napr=3, teper=_t(7, 40)) is None      # vzyat
    assert Q.vzyat_z(c, 'p17', 'Z1931', teper=_t(7, 40)) is None      # vzyat_z (по имени)
    rows = krug(c, [okno_s('work:remlab-p17')], teper=_t(7, 41))      # пул
    assert not vydano(rows)
    assert vydano(krug(c, [okno_s('work:remlab-p3')], teper=_t(7, 42))) == {'p3': 'Z1931'}


def test_chuzhaya_adresnaya_ne_vydayotsya_nikakim_sposobom(c):
    Q.dobavit(c, 'Z700', 3, kto='dir', prioritet=1, tekst='для a14 · разобрать лог', teper=_t(7, 0))
    z = Q._zadacha(c, 'Z700')
    assert Q.dopusk_okna(c, z, 'a1') == (False, 'adres') and Q.dopusk_okna(c, z, 'a14') == (True, '')
    assert Q.vzyat(c, 'a1', napr=3, teper=_t(7, 40)) is None
    assert Q.vzyat_z(c, 'a1', 'Z700', teper=_t(7, 40)) is None
    assert not vydano(krug(c, [okno_s(A(1))], teper=_t(7, 41)))
    assert Q.dopusk_okna(c, z, 'a1', dict(vmesto='a14')) == (True, '')      # пул разрешил «вместо aN» (адресат занят/не жив) — допуск есть


def test_aktivnaya_zadacha_i_vedushchij_kody(c, monkeypatch):
    Q.dobavit(c, 'Z500', 3, kto='dir', prioritet=3, teper=_t(7, 0))
    Q.dobavit(c, 'Z501', 3, kto='dir', prioritet=3, teper=_t(7, 1))
    Q.vzyat_z(c, 'a1', 'Z500', teper=_t(7, 5))
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z501'), 'a1') == (False, 'aktivnaya')
    with pytest.raises(Q.UzheVzyataError):
        Q.vzyat_z(c, 'a1', 'Z501', teper=_t(7, 6))
    monkeypatch.setattr(Q, 'vedushchie_okna', lambda: {'c2'})
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z501'), 'c2', dict(rezhim='pul')) == (False, 'vedushchij')
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z501'), 'c2', dict(rezhim='vzyat_z')) == (True, '')      # ведущий по имени — вправе (s39)


def test_kody_avtor_vozvrat_sama_srok_ne_gotova_predel(c):
    sdana(c, 'Z600', kto='a1')
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z600'), 'a6')[1] == 'ne_gotova'
    Q.dobavit(c, 'Z601', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(7, 0))
    Q.vzyat_z(c, 'a2', 'Z601', teper=_t(7, 5))
    Q.osvobodit(c, 'Z601', 'a2', 'не моя', teper=_t(7, 10))
    z = Q._zadacha(c, 'Z601')
    assert Q.dopusk_okna(c, z, 'a2', dict(rezhim='vzyat', sama={'Z601'}, teper=_t(7, 20))) == (False, 'sama')
    assert Q.dopusk_okna(c, z, 'a2', dict(rezhim='vzyat_z', teper=_t(7, 20))) == (True, '')      # по имени — вправе (правило 60 мин — только для «первой готовой»)
    assert Q.dopusk_okna(c, z, 'a3', dict(isklyucheno={('a3', 'Z601')})) == (False, 'ne_udalos')
    for i in range(Q.VZYATO_PREDEL_OKNA):      # предел взятых s17: окно с VZYATO_PREDEL_OKNA ждущими новую не берёт
        Q.dobavit(c, f'Z61{i}', 3, kto='dir', prioritet=3, teper=_t(7, 0))
        Q.vzyat_z(c, 'a4', f'Z61{i}', teper=_t(7, 5))
        Q.zhdet(c, f'Z61{i}', 'a4', 'нужен ответ коллеги', teper=_t(7, 6))
    assert Q.dopusk_okna(c, z, 'a4') == (False, 'predel')
    assert Q.dopusk_okna(c, z, 'a4', dict(predel=False)) == (True, '')


def test_vozvrat_avtoru_i_vneshnij_srok_vo_vsekh_putyah(c):
    sdana(c, 'Z700', kto='a2', t=_t(7, 0))
    Q.vernut(c, 'Z700', 'a6', 'нет теста', teper=_t(7, 10))      # возвращена: сперва автору a2 (VOZVRAT_AVTORU_MIN мин)
    z = Q._zadacha(c, 'Z700')
    assert Q.dopusk_okna(c, z, 'a3', dict(teper=_t(7, 12))) == (False, 'vozvrat') and Q.dopusk_okna(c, z, 'a2', dict(teper=_t(7, 12))) == (True, '')
    assert Q.vzyat(c, 'a3', napr=3, teper=_t(7, 12)) is None and Q.vzyat_z(c, 'a3', 'Z700', teper=_t(7, 12)) is None
    assert not vydano(krug(c, [okno_s(A(3))], teper=_t(7, 13)))
    Q.dobavit(c, 'Z701', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(7, 0))
    Q.vzyat_z(c, 'a4', 'Z701', teper=_t(7, 5))
    Q.osvobodit(c, 'Z701', 'a4', 'ждёт слово директора до 23:30', teper=_t(7, 10))      # внешний срок в будущем — не выдаём до срока
    z = Q._zadacha(c, 'Z701')
    assert Q.dopusk_okna(c, z, 'a3', dict(teper=_t(7, 20))) == (False, 'srok') and Q.dopusk_okna(c, z, 'a3', dict(teper=_t(23, 45))) == (True, '')
    assert Q.vzyat_z(c, 'a3', 'Z701', teper=_t(7, 20)) is None
    assert not vydano(krug(c, [okno_s(A(5 + 6))], teper=_t(7, 21)))      # пул: Z701 ждёт срок, Z700 — автору


# ───────────── файлы и чужое направление — круг расчёта, с тем же допуском ─────────────
def test_fajly_peresechenie_chuzhomu_oknu_sleduyushchaya_z_v_tom_zhe_kruge():
    OTM = 'внешнее исполнение: да'

    def Zd(z, n, tekst='', sost='gotova', kto=None, id_=1):
        return dict(z=z, napr=n, prioritet=5, sost=sost, ispolnitel=kto, id=id_, sozd_t=id_, tekst=tekst)
    zs = [Zd('Z2-v', 2, 'файлы: tools/x.py', sost='vzyata', kto='a9', id_=1),
          Zd('Z2-a', 2, f'файлы: tools/x.py · {OTM}', id_=2),
          Zd('Z2-b', 2, f'файлы: tools/y.py · {OTM}', id_=3)]
    okna = [dict(mashina='algor', okno='work:remlab-a1', vid='prostoj', minuty=30, napravlenie='7')]
    res = R.raspredelit(zs, okna, {}, RES, KONF, dopusk=lambda zz, kto, naz=(): (True, ''))
    assert [a['z'] for a in res['naznacheniya']] == ['Z2-b']      # Z2-a пересекается с работой Z2-v — чужому окну не отдаём, Z2-b — отдаём в том же круге
    assert ('Z2-a', 'пересечение файлов с задачей в работе — чужому окну не отдаю') in res['otkazy']


def test_dopusk_v_raschete_okno_ne_poluchaet_to_chto_ochered_ne_otdast():
    zs = [dict(z='Z1', napr=3, prioritet=1, sost='gotova', ispolnitel=None, id=1, sozd_t=0, tekst=''),
          dict(z='Z2', napr=3, prioritet=5, sost='gotova', ispolnitel=None, id=2, sozd_t=0, tekst='')]
    okna = [dict(mashina='algor', okno='work:remlab-a1', vid='prostoj', minuty=30, napravlenie='3')]
    res = R.raspredelit(zs, okna, {}, RES, KONF, dopusk=lambda zz, kto, naz=(): (zz['z'] != 'Z1', 'x'))
    assert [a['z'] for a in res['naznacheniya']] == ['Z2']      # Z1 допуск отклонил — расчёт отдаёт следующую Z этому же окну
    res = R.raspredelit(zs, okna, {}, RES, KONF)
    assert [a['z'] for a in res['naznacheniya']] == ['Z1']      # без dopusk поведение прежнее


def test_vzyat_priemku_posle_vybora_tot_zhe_otvet(c):
    """Живой путь: если пул разрешил пару, vzyat_priemku её берёт; если запретил — не берёт (никаких «назначено, но не доступно»)."""
    sdana(c, 'Z900', kto='a8', t=_t(7, 0))
    sdana(c, 'Z901', kto='a7', t=_t(7, 1))
    for k in ('a6', 'a7', 'a8', 'b1', 'r4', 'p8'):
        for z in ('Z900', 'Z901'):
            o = otvety(c, z, [k])[k]
            assert o[0] == o[1], (k, z, o)
