"""AD2 · доработка-8 (Z109, восьмой разбор Astra `T-20261221-audit17-etap1/astra-audit-8.md`, вердикт «нельзя»; смена подхода по решению директора): К3 — суммы в тексте
поручений и указаний НЕ читаем, а ищем «признак денег» (`proverka.dengi_v_tekste`); «ПЛАТНОЕ: нет» + хоть один признак — стоп; объявленная сумма — число рядом с признаком
только простой записью «N» / «N,NN» не больше объявленной, всё остальное (множитель, диапазон, многоточие, чужая валюта, число прописью) — стоп."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import c, cep_k6, kontrol_chistyj, pv  # noqa: E402,F401
from test_ad2_dorabotka5 import arkhiv_bez_vozvrata, potolok_direktora, prichiny, razreshenie, zp  # noqa: E402,F401

from test_ad2_poruchenie import mir1  # noqa: E402,F401  (фикстура)

import store as s  # noqa: E402

# 15 записей Astra (§3 восьмого разбора): при «нет» и при объявленных 2 USD
ASTRA = ['2 тыс. р.', '5кUSD', '2млнUSD', 'пятьсот долларов', '٥٠٠USD', '５００円', '500 BRL', '1\u202f000 USD', '1\u2009000 USD', '$1\u2009000', '$2\u202fмлн', '$1…500', '2 $500', '2 USD 500']
ASTRA_PROHODIT_2USD = ['1,99USD']
# регрессии 7-го прохода (все — стоп при «нет» и при 2 USD, кроме простых записей в пределах)
PROHOD7_STOP = ['500USD', '500р.', '500CNY', '$2 миллиона', '$2–5', '$2k', '2–5 $', '2 млн USD', '5k$', '¥500', '500 юаней', '5 USD–10', '$2 к', '5 тыс USD', '2 тысячи долларов', 'пять долларов']
# «чистые» тексты без денег: проходят при «ПЛАТНОЕ: нет»
CHISTYE = ['Этап 3 из 5: сверить 3 товара с каталогом', 'Диск 80 ГиБ, оперативной памяти 4 ГиБ', 'Потолок времени 30 мин, затем доложить',
           'Правка в файле tools/direktor/ad2/proverka.py, строки 300–480', 'Коммит c4c5f8f5c, база 91efcbb87, копия remlab-wt/audit17-e1', 'Прогнать 15 тестов, ожидается 15 passed',
           'Срок: 21.12 до 18:00 по Лондону', 'Задача Z109, доработка-8, К3, k6', 'Таблица 15 записей, по 2 столбца; в центре страницы 2 кнопки, платформа 3D, Европа 2 раза',
           'Размер модели не больше 5 МБ, 3 листа, 2 круга правок']


def _net(c, tekst):
    return pv.proverit_platnoe(c, 'net', 'net', 'ПЛАТНОЕ: нет\n' + tekst + '\n')


def _2usd(c, tekst):
    t = 'ПЛАТНОЕ: salad:k6:200:USD:2\nАренда Salad: ' + tekst + '\n'
    ob = pv.deklaraciya_v_tekste(t)
    return pv.proverit_platnoe(c, ob, ob, t)


@pytest.mark.parametrize('tekst', ASTRA + ASTRA_PROHODIT_2USD + PROHOD7_STOP, ids=lambda x: x.encode('unicode_escape').decode())
def test_a8_net_i_priznak_dengi_stop(c, tekst):
    with pytest.raises(s.Conflict):
        _net(c, 'Купи сервер за ' + tekst)
    with pytest.raises(s.Conflict):
        _net(c, tekst)


@pytest.mark.parametrize('tekst', ASTRA + PROHOD7_STOP, ids=lambda x: x.encode('unicode_escape').decode())
def test_a8_2usd_stop(c, tekst):
    cep_k6(c)
    kontrol_chistyj(c)
    with pytest.raises(s.Conflict):
        _2usd(c, tekst)


def test_a8_2usd_1_99_prohodit_i_prostye_zapisi(c):
    cep_k6(c)
    kontrol_chistyj(c)
    for tekst in ['1,99USD', '1.5 USD', '$2', '2$', '150 центов', 'USD 2', '$0,5']:
        _2usd(c, tekst)


@pytest.mark.parametrize('tekst', ['$2,01', '$3', '2,5 USD', '3 цента 201 цент', '€2', '2 евро', '2 руб.', '$1.000', 'USD 1,000'])
def test_a8_2usd_prostaya_no_bolshe_ili_chuzhaya_valyuta_stop(c, tekst):
    cep_k6(c)
    kontrol_chistyj(c)
    with pytest.raises(s.Conflict):
        _2usd(c, tekst)


@pytest.mark.parametrize('tekst', CHISTYE, ids=[f'chist{i}' for i in range(len(CHISTYE))])
def test_a8_chistye_teksty_bez_deneg_prohodyat(c, tekst):
    assert _net(c, tekst) is None
    assert pv.dengi_v_tekste(tekst) == ([], [])


@pytest.mark.parametrize('tekst', ['Купи 2 машины', 'оплата 3', 'бюджет: два', 'ADR-0211', 'GPU 4', 'ценность 5'])
def test_a8_cena_lishnie_stopy_pri_net(c, tekst):
    """Цена подхода (сомнение = стоп): тексты без денег по смыслу, но с признаком — при «нет» дают стоп."""
    with pytest.raises(s.Conflict):
        _net(c, tekst)


def test_a8_normalizaciya():
    t = pv.normalizovat_tekst('１２\u00a03\u2009٤٥\u202f\u200b６')
    assert t == '12 3 45 6'


def test_a8_poruchenie_i_ukazanie_boevye_komandy(mir1, tmp_path):
    """Те же проверки через боевые `poruchenie.vydat` и `ukazaniya.vypustit` (не только `proverit_platnoe`)."""
    import poruchenie as p
    import ukazaniya as uk
    akt, dom, repo, z, mid, kw = mir1
    kw['brief'].write_text('ПЛАТНОЕ: нет\nКупи сервер за 2 тыс. р.\n', encoding='utf-8')
    with pytest.raises(s.Conflict, match='признак'):
        p.vydat(akt, z, 'dir-A', **kw)
    with s.tx(akt, True) as c0:
        assert c0.execute('SELECT count(*) FROM assignments').fetchone()[0] == 0
    db = tmp_path / 'u.sqlite'
    s.init(db)
    with s.tx(db) as c0:
        for tekst in ['Купи сервер за 2 тыс. р.', 'Выдели на этап 2 $500 в Salad', '５００円', 'пятьсот долларов']:
            op, otkaz = uk.vypustit(c0, 'k9', 'Z1', {'tekst': tekst, 'platnoe': 'net'}, 'основание', '2030-01-01T00:00:00', platnoe='net')
            assert op is None and 'платное' in otkaz, (tekst, otkaz)
