"""Z180-ochered-s45 (c8): порог простоя пула — ОДИН. okna_pula берёт порог из raspredelenie_okon.porog_prostoya (запас готовых → prostoj_min_pri_zapase, иначе prostoj_min)
и передаёт в obhod_rabochie.vydacha_prichina (параметр porog, по умолчанию прежние VYDACHA_MIN=10). До s45 пул отсеивал «простой 1–9 мин — меньше порога 10» ДО расчёта,
и порог 5 из s42 до окон не доходил. Настоящая очередь (SQLite во временной папке), подставные — окна (строки обхода), ХОД, время."""
import datetime as _dt
import os
import sys
import types
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
KONF = R.proverit_konfig({})
T = int(_dt.datetime(2026, 12, 31, 10, 30, tzinfo=ZoneInfo('Europe/London')).timestamp())
HOD = '[10:00] c2 → директору: готово\n'


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def gotovye(c, k):
    for i in range(k):
        Q.dobavit(c, f'Z90{i}', 3, kto='c2', prioritet=5, tekst=f'задача {i}', teper=T - 7200)


def okna(k, mins):
    return [dict(mashina='algor', okno=f'work:remlab-a{n}', vid='prostoj', minuty=mins, last='', z='Z177', napravlenie='3', vedN='3') for n in range(11, 11 + k)]      # a2 и a5 — ведущие в VED7


def karta(k):
    return {('algor', f'a{n}'): {'napr': '3'} for n in range(11, 11 + k)}


def pul(c, stroki, konf=KONF):
    return VP.okna_pula(stroki, VED7, {}, HOD, {}, T, c, Q, (), konf, karta=karta(len(stroki)))


def prichiny(otsev):
    return [p for _o, p in otsev]


def test_zapas_prostoj_6_okna_kandidaty_porog_5(c):
    gotovye(c, 3)
    gody, otsev = pul(c, okna(2, 6))
    assert [s['okno'] for s in gody] == ['work:remlab-a11', 'work:remlab-a12'] and otsev == []


def test_net_zapasa_prostoj_6_otsev_menshe_porog_10_v_stroke_primenennyj_porog(c):
    gotovye(c, 1)
    gody, otsev = pul(c, okna(2, 6))
    assert gody == [] and all('простой 6 мин — меньше порога 10 мин' in p for p in prichiny(otsev))


def test_zapas_prostoj_3_otsev_s_porogom_5_v_stroke(c):
    gotovye(c, 3)
    gody, otsev = pul(c, okna(2, 3))
    assert gody == [] and all('простой 3 мин — меньше порога 5 мин' in p for p in prichiny(otsev))


def test_s54_prostoj_4_pri_poroge_5_beretsya_v_tekushchij_krug(c):
    """Z180-ochered-s54 (дополнение директора 12:14): окно, которое дойдёт до порога раньше следующего круга (круг раз в 5 мин), берём в ТЕКУЩИЙ круг, а не ждём следующий."""
    gotovye(c, 3)
    gody, otsev = pul(c, okna(2, 4))
    assert [s['okno'] for s in gody] == ['work:remlab-a11', 'work:remlab-a12'] and otsev == []
    g0, o0 = pul(c, okna(2, 4), R.proverit_konfig({'krug_vpered_min': 0}))      # выключено — прежнее поведение: 4 < 5, отсев
    assert g0 == [] and all('простой 4 мин — меньше порога 5 мин' in p for p in prichiny(o0))


def test_s54_edinoe_sravnenie_poroga_u_puly_i_storozha():
    """Одна функция dostig_poroga и одна метка минут: пул даёт vpered из конфига, сторож — 0 (его порог не смягчается)."""
    assert R.dostig_poroga(5, 5) and not R.dostig_poroga(4, 5) and R.dostig_poroga(4, 5, 1) and not R.dostig_poroga(3, 5, 1) and not R.dostig_poroga(None, 5, 9)
    assert O.dostig_poroga(4, 5, 1) is True and O.dostig_poroga(4, 5) is False
    assert R.proverit_konfig({})['krug_vpered_min'] == 1
    for plohoe in (-1, 121, 'один', True):
        with pytest.raises(ValueError):
            R.proverit_konfig({'krug_vpered_min': plohoe})


def test_granicy_zapas_5_i_bez_zapasa_10(c):
    gotovye(c, 3)
    assert len(pul(c, okna(2, 5))[0]) == 2      # запас: ровно 5 мин — кандидат
    c2 = Q.otkryt(os.environ['OCHERED_DB'] + '.2')
    gotovye(c2, 1)
    assert pul(c2, okna(2, 8))[0] == []      # без запаса: 8 мин — отсев (9 уже берётся в текущий круг: s54, вперёд на 1 мин)
    assert len(pul(c2, okna(2, 10))[0]) == 2      # без запаса: ровно 10 — кандидат


def test_ravno_gotovyh_i_prostaivayushchih_eto_zapas(c):
    gotovye(c, 2)
    assert len(pul(c, okna(2, 6))[0]) == 2      # 2 готовых на 2 простаивающих — запас (≥)


def test_prostoj_min_iz_konfiga_a_ne_zashitye_10(c):
    gotovye(c, 1)
    konf = R.proverit_konfig({'prostoj_min': 7})
    assert len(pul(c, okna(2, 7), konf)[0]) == 2      # порог пула 7 (config), а не 10
    gody, otsev = pul(c, okna(2, 5), konf)
    assert gody == [] and all('меньше порога 7 мин' in p for p in prichiny(otsev))


def test_ochered_ne_prochitalas_poroga_10_kak_ranshe(c, monkeypatch):
    gotovye(c, 3)
    monkeypatch.setattr(VP, 'otkrytye', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('очередь недоступна')))
    gody, otsev = pul(c, okna(2, 6))
    assert gody == [] and all('меньше порога 10 мин' in p for p in prichiny(otsev))


def test_vydacha_prichina_bez_porog_ostaetsya_10_starye_vyzovy_ne_lomayutsya(c):
    s = okna(1, 9)[0]
    pr, blok = O.vydacha_prichina(s, set(), HOD, {}, T, (), Q, c, None, karta(1))
    assert pr == 'простой 9 мин — меньше порога 10 мин' and blok == []
    pr, _b = O.vydacha_prichina(s, set(), HOD, {}, T, (), Q, c, None, karta(1), porog=5)
    assert pr is None      # явный порог 5 — кандидат
    assert O.VYDACHA_MIN == 10


def test_ne_izmeren_prostoj_otsev_pri_lyubom_poroge(c):
    gotovye(c, 3)
    s = okna(1, None)
    gody, otsev = pul(c, s)
    assert gody == [] and 'не измерен — меньше порога 5 мин' in prichiny(otsev)[0]


def test_okna_mashiny_v_propuske_ne_schitayutsya_prostaivayushchimi(c):
    """2 готовых; простаивающих окон: 2 на common и 2 на algor (algor в propusk). Без propusk в счёте 4 > 2 — запаса нет, порог 10; с propusk 2 ≤ 2 — запас, порог 5."""
    gotovye(c, 2)
    com = [dict(mashina='common', okno=f'common:remlab-c{n}', vid='prostoj', minuty=6, last='', z='Z177', napravlenie='3', vedN='3') for n in (11, 12)]
    stroki = com + okna(2, 6)
    kt = {**karta(2), **{('common', f'c{n}'): {'napr': '3'} for n in (11, 12)}}
    gody, otsev = VP.okna_pula(stroki, VED7, {}, HOD, {}, T, c, Q, ('algor',), KONF, karta=kt)
    assert [s['okno'] for s in gody] == ['common:remlab-c11', 'common:remlab-c12']
    assert sum('машина в списке пропуска' in p for p in prichiny(otsev)) == 2


def test_mutant_vernut_konstantu_10_ubit(c):
    """мутант: пул не передаёт порог в vydacha_prichina (прежние 10) — граница запаса 6 мин должна различать оригинал и мутанта."""
    src = open(VP.__file__, encoding='utf-8').read()
    assert src.count(', karta_d, porog=porog, vpered=') == 1
    mut = types.ModuleType('vydacha_pula_mut')
    mut.__file__ = VP.__file__
    exec(compile(src.replace(', karta_d, porog=porog, vpered=', ', karta_d, vpered='), VP.__file__, 'exec'), mut.__dict__)
    gotovye(c, 3)
    gody, _otsev = mut.okna_pula(okna(2, 6), VED7, {}, HOD, {}, T, c, Q, (), KONF, karta=karta(2))
    assert gody == []      # мутант отсеивает 6-минутные окна как раньше
    assert len(pul(c, okna(2, 6))[0]) == 2      # оригинал пропускает
