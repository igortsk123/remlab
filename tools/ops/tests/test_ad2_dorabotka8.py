"""AD2 · доработка-8 (Z109, восьмой разбор Astra `T-20261221-audit17-etap1/astra-audit-8.md`, вердикт «нельзя»; смена подхода по решению директора): К3 — суммы в тексте
поручений и указаний НЕ читаем, а ищем «признак денег» (`proverka.dengi_v_tekste`); «ПЛАТНОЕ: нет» + хоть один признак — стоп; объявленная сумма — число рядом с признаком
только простой записью «N» / «N,NN» не больше объявленной, всё остальное (множитель, диапазон, многоточие, чужая валюта, число прописью) — стоп."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import podskazka, c, cep_k6, kontrol_chistyj, pv  # noqa: E402,F401
from test_ad2_dorabotka5 import arkhiv_bez_vozvrata, potolok_direktora, prichiny, razreshenie, zp  # noqa: E402,F401

from test_ad2_poruchenie import mir1, shapka  # noqa: E402,F401  (фикстура)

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
    podskazka(c, lambda: _net(c, 'Купи сервер за ' + tekst))
    podskazka(c, lambda: _net(c, tekst))


@pytest.mark.parametrize('tekst', ASTRA + PROHOD7_STOP, ids=lambda x: x.encode('unicode_escape').decode())
def test_a8_2usd_stop(c, tekst):
    cep_k6(c)
    kontrol_chistyj(c)
    podskazka(c, lambda: _2usd(c, tekst))


def test_a8_2usd_1_99_prohodit_i_prostye_zapisi(c):
    cep_k6(c)
    kontrol_chistyj(c)
    for tekst in ['1,99USD', '1.5 USD', '$2', '2$', '150 центов', 'USD 2', '$0,5']:
        _2usd(c, tekst)


@pytest.mark.parametrize('tekst', ['$2,01', '$3', '2,5 USD', '3 цента 201 цент', '€2', '2 евро', '2 руб.', '$1.000', 'USD 1,000'])
def test_a8_2usd_prostaya_no_bolshe_ili_chuzhaya_valyuta_stop(c, tekst):
    cep_k6(c)
    kontrol_chistyj(c)
    podskazka(c, lambda: _2usd(c, tekst))


@pytest.mark.parametrize('tekst', CHISTYE, ids=[f'chist{i}' for i in range(len(CHISTYE))])
def test_a8_chistye_teksty_bez_deneg_prohodyat(c, tekst):
    assert _net(c, tekst) is None
    assert pv.dengi_v_tekste(tekst) == ([], [])


@pytest.mark.parametrize('tekst', ['Купи 2 машины', 'оплата 3', 'бюджет: два', 'Аренда на 24 часа', 'pay-per-use', 'ценность 5', 'раздел P 3', 'p. 5'])
def test_a8_cena_lishnie_stopy_pri_net(c, tekst):
    """Цена подхода (сомнение = стоп): тексты без денег по смыслу, но с признаком — при «нет» дают стоп."""
    podskazka(c, lambda: _net(c, tekst))


# ---------- добавка директора: белый список НЕ-валют, двойники, Rs/kr ----------

ISO_4217 = set('''AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BOV BRL BSD BTN BWP BYN BYR BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUC CUP CVE CZK DJF DKK
DOP DZD EEK EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HRK HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LTL LVL
LYD MAD MDL MGA MKD MMK MNT MOP MRO MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SLL SOS SRD SSP
STD STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI UYU UZS VED VEF VES VND VUV WST XAF XAG XAU XBA XBB XBC XBD XCD XDR XOF XPD XPF XPT XSU XTS XUA XXX YER ZAR ZMW
ZWL'''.split())


def test_a8_dob_belyj_spisok_ne_peresekaetsya_s_iso_4217():
    assert len(ISO_4217) > 150
    assert not (set(pv._NE_VALYUTY) & ISO_4217), set(pv._NE_VALYUTY) & ISO_4217
    assert {'ADR', 'SHA', 'CPU', 'RAM', 'GPU', 'API', 'PDF', 'URL', 'UTF', 'UTC', 'HTTP', 'SSD', 'HDD', 'VPN', 'DNS', 'SSH', 'TCP', 'UDP', 'JPG', 'PNG', 'GLB', 'CSV', 'JSON'} == set(pv._NE_VALYUTY)


@pytest.mark.parametrize('slovo3', sorted(['ADR', 'SHA', 'CPU', 'RAM', 'GPU', 'API', 'PDF', 'URL', 'UTF', 'UTC', 'SSD', 'HDD', 'VPN', 'DNS', 'SSH', 'TCP', 'UDP', 'JPG', 'PNG', 'GLB', 'CSV']))
def test_a8_dob_ne_valyuta_prohodit_pri_net(c, slovo3):
    for tekst in (f'{slovo3} 5', f'{slovo3}-0211', f'{slovo3}256', f'в {slovo3} 16 ГиБ, 3 штуки'):
        assert pv.dengi_v_tekste(tekst) == ([], []), tekst
    if slovo3 != 'GPU':                                                          # «gpu» — слово прежнего списка платного (аренда машин), его белый список 3 букв не снимает
        assert _net(c, f'ADR-0211, {slovo3} 4, SHA 256') is None


@pytest.mark.parametrize('kod', sorted(ISO_4217))
def test_a8_dob_kazhdyj_kod_iso_ostaetsya_priznakom(kod):
    assert pv.dengi_v_tekste(f'{kod} 5')[0], kod
    assert pv.dengi_v_tekste(f'5 {kod}')[0], kod


def test_a8_dob_tochnoe_sovpadenie_belogo_spiska():
    for tekst in ('ABC 5', 'ADX 5', 'SHB 5', 'XCP 5', 'CPY 5'):                 # не из списка: любые другие 3 заглавные рядом с числом — признак
        assert pv.dengi_v_tekste(tekst)[0], tekst


# двойники: P — латинская (U+0070 и т. п.), остальные буквы по-разному
DVOJNIKI = ['500 p.', '500p.', 'p. 500', '500 pуб.', '500 рyб', '500 pyб', 'Купи за 5 дoллapов', '5 дoлл', 'eвpo 5', '5 eвpo', '5 цeнт', 'СNY 500', '500 СNY',
            '5 пoкyпкa', 'oплaтa 5', 'aрeндa 3', 'тapиф 5', 'кoшeлёк 5', 'бюджeт 5']


@pytest.mark.parametrize('tekst', DVOJNIKI, ids=lambda x: x.encode('unicode_escape').decode())
def test_a8_dob_dvojniki_priznak_pri_net(c, tekst):
    assert pv.dengi_v_tekste(tekst)[0], tekst
    podskazka(c, lambda: _net(c, tekst))


@pytest.mark.parametrize('tekst', ['500 p.', '500p.', '500 pуб.', '500 рyб', 'Купи за 5 дoллapов', 'eвpo 5', 'СNY 500', '2 тыс. p.'])
def test_a8_dob_dvojniki_stop_pri_2usd(c, tekst):
    cep_k6(c)
    kontrol_chistyj(c)
    podskazka(c, lambda: _2usd(c, tekst))


def test_a8_dob_odinokoe_r_tolko_vplotnuyu_k_chislu():
    for tekst in ('P-072 и P-069', 'стр. п. 5', 'p-5', 'приоритет P-1, этап 2'):
        assert pv.dengi_v_tekste(tekst)[0] == [], tekst
    for tekst in ('р500', 'p500', 'P500', 'p50', 'Р12'):                          # «р500» слитно — рубли
        assert pv.dengi_v_tekste(tekst)[0], tekst
    for tekst in ('p1', 'p6 и p7', '[AD2 → p6] напомни отчёт: последний ход 11:20', 'rep/p1', 'P1'):          # имена исполнителей p1…p9 и «P1» — не рубли (цена: «р5» одной цифрой не ловится)
        assert pv.dengi_v_tekste(tekst)[0] == [], tekst


@pytest.mark.parametrize('tekst', ['Rs 500', 'Rs500', 'Rs. 5', 'rs 5', 'RS 5', 'kr 5', 'kr500', 'Kr 5', 'KR500', '5 kr', '5 Rs', 'кr 5', 'Кr500', 'Rs\u00a0500', '５００ｋｒ'])
def test_a8_dob_rs_kr_priznak_dengi(c, tekst):
    assert pv.dengi_v_tekste(tekst)[0], tekst
    podskazka(c, lambda: _net(c, tekst))
    cep_k6(c)
    kontrol_chistyj(c)
    podskazka(c, lambda: _2usd(c, tekst))                                                              # объявлены USD, а валюта другая — стоп даже при малом числе


def test_a8_dob_rs_kr_bez_chisla_ne_priznak():
    assert pv.dengi_v_tekste('Rs и kr — сокращения') == ([], [])


def test_a8_dob_k6_i_id_ne_lomayutsya_dvojnikami(c):
    cep_k6(c)
    kontrol_chistyj(c)
    for tekst in ('на k6 за 1,5 USD', 'Salad k6, не больше $2', 'Z109 k6 за 2 USD'):
        _2usd(c, tekst)
    assert _net(c, 'Z109, k6, T-20261221-audit17-etap1, rab-32, P-072, P-069…P-075') is None


def test_a8_normalizaciya():
    t = pv.normalizovat_tekst('１２\u00a03\u2009٤٥\u202f\u200b６')
    assert t == '12 3 45 6'


def test_a8_poruchenie_i_ukazanie_boevye_komandy(mir1, tmp_path):
    """Те же тексты через боевые `poruchenie.vydat` и `ukazaniya.vypustit`: доработка-9 — не блок, а подсказка директору (`ad2.podozrenie`)."""
    import poruchenie as p
    import ukazaniya as uk
    akt, dom, repo, z, mid, kw = mir1
    kw['brief'].write_text(shapka(z) + 'ПЛАТНОЕ: нет\nКупи сервер за 2 тыс. р.\n', encoding='utf-8')
    p.otkryt(akt, z, 'dir-A', [mid], 'к')
    p.vydat(akt, z, 'dir-A', **kw)
    with s.tx(akt, True) as c0:
        assert c0.execute('SELECT count(*) FROM assignments').fetchone()[0] == 1
        assert f'бриф {z}: признак денег' in pv.stroki_podozrenij(c0)
    db = tmp_path / 'u.sqlite'
    s.init(db)
    with s.tx(db) as c0:
        for tekst in ['Купи сервер за 2 тыс. р.', 'Выдели на этап 2 $500 в Salad', '５００円', 'пятьсот долларов']:
            op, otkaz = uk.vypustit(c0, 'k9', 'Z1', {'tekst': tekst, 'platnoe': 'net'}, 'основание', '2030-01-01T00:00:00', platnoe='net')
            assert 'платное' not in (otkaz or ''), (tekst, otkaz)
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.podozrenie' AND subject='Z1'").fetchone()[0] == 4
