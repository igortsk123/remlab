"""AD2 · доработка-7 по седьмому разбору Astra (Z109, `T-20261221-audit17-etap1/astra-audit-7.md`, вердикт «нельзя»; задание директора): (1) К3 — разборщик сумм «закрыто по умолчанию»:
уверенно читаются только «N <валюта>» и «<знак>N», всё прочее рядом с числом — стоп; регрессия `500USD`; (2) разрешения прежнего формата (без отпечатка слова) недействительны
до повторного внесения. Подготовка — только функциями, которые есть и на 91efcbb87."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import CHAT, COM, T, c, cep_k6, kontrol_chistyj, pv, slovo  # noqa: E402,F401
from test_ad2_dorabotka5 import arkhiv_bez_vozvrata, potolok_direktora, prichiny, razreshenie, zp  # noqa: E402,F401

import store as s  # noqa: E402
import vladelec as v  # noqa: E402

# ---------- п.1: К3 ----------

NET = ['Купи сервер за 500USD', 'Купи сервер за 500р.', 'Купи сервер за 500CNY', 'Купи сервер за 5 000 ₽', 'Купи сервер за $2 миллиона', 'Купи сервер за $2–5', 'Купи 2–5 $',
       'Купи за 2 млн USD', 'Купи за 5k$', 'Купи за ¥500', 'Купи за 500 юаней', 'Купи за 5 USD–10', 'Купи за $2 к', 'Купи за 1,5USD', 'Купи за 5 тыс USD', 'Купи за 2 тысячи долларов',
       'Купи за $5', 'Купи за 5$', 'Купи за USD 5', 'Купи за пять долларов']


@pytest.mark.parametrize('tekst', NET, ids=[f'net{i}' for i in range(len(NET))])
def test_a7_p1_net_stop(c, tekst):
    with pytest.raises(s.Conflict):
        pv.proverit_platnoe(c, 'net', 'net', 'ПЛАТНОЕ: нет\n' + tekst + '\n')


STOP2 = ['Salad за 500USD', 'Salad за $2 миллиона', 'Salad за $2–5', 'Salad за $2k', 'Salad за 2–5 $', 'Salad за 2 млн USD', 'Salad за 5k$', 'Salad за ¥2', 'Salad за 2 юаня',
         'Salad за 500CNY', 'Salad за 2 USD–5', 'Salad за $2 к', 'Salad за 2 тыс USD', 'Salad за 500р.', 'Salad за 3USD', 'Salad за $2 тысячи']


@pytest.mark.parametrize('tekst', STOP2, ids=[f'sum{i}' for i in range(len(STOP2))])
def test_a7_p1_summa_2_usd_stop(c, tekst):
    cep_k6(c)
    kontrol_chistyj(c)
    t = 'ПЛАТНОЕ: salad:k6:200:USD:2\n' + tekst + '\n'
    ob = pv.deklaraciya_v_tekste(t)
    with pytest.raises(s.Conflict):
        pv.proverit_platnoe(c, ob, ob, t)


@pytest.mark.parametrize('tekst', ['Аренда Salad, 1,5USD', 'Аренда Salad, $1.5', 'Аренда Salad, 2 USD', 'Аренда Salad, 2$', 'Аренда Salad за $2 за машину', 'Аренда Salad, 150 центов'])
def test_a7_p1_prostye_zapisi_v_predelah_prohodyat(c, tekst):
    cep_k6(c)
    kontrol_chistyj(c)
    t = 'ПЛАТНОЕ: salad:k6:200:USD:2\n' + tekst + '\n'
    ob = pv.deklaraciya_v_tekste(t)
    pv.proverit_platnoe(c, ob, ob, t)


@pytest.mark.parametrize('tekst,ozhidaemo', [('500USD', [('USD', 50000)]), ('500р.', [('RUB', 50000)]), ('$5', [('USD', 500)]), ('5$', [('USD', 500)]), ('$ 5', [('USD', 500)]),
                                             ('USD 5', [('USD', 500)]), ('500 руб.', [('RUB', 50000)]), ('0,5евро', [('EUR', 50)]), ('1.000,00 USD', [('USD', 100000)])])
def test_a7_p1_uverenno_chitaemye(tekst, ozhidaemo):
    nashli, bez = pv.summy_v_tekste(tekst)
    assert nashli == ozhidaemo and bez == 0, (tekst, nashli, bez)


@pytest.mark.parametrize('tekst', ['500CNY', '$2k', '$2–5', '2–5 $', '$2 миллиона', '5к руб', '2 млн USD', '5k$', '¥500', '500 юаней', '5 USD–10', 'пять долларов', '500USDT', '$2 к'])
def test_a7_p1_neponyatnoe_ne_summa(tekst):
    nashli, bez = pv.summy_v_tekste(tekst)
    assert not nashli and bez >= 1, (tekst, nashli, bez)


# ---------- п.2: разрешения прежнего формата ----------

def _razreshenie_staroe(c, monkeypatch, mid=4000, cel='k6'):
    """Разрешение, записанное до перехода на отпечатки (событие без поля `otpechatok`)."""
    m = slovo(c, COM, mid, T(2))
    with monkeypatch.context() as mp:
        mp.setattr(v, 'otpechatok_inbox', lambda con, msg: None)
        razreshenie(c, m, cel=cel)
    k = c.execute("SELECT details FROM history WHERE kind='ad2.vladelec' ORDER BY seq DESC").fetchone()[0]
    assert 'otpechatok' not in k
    return m


def test_a7_p2_razreshenie_bez_otpechatka_ne_dejstvuet(c, monkeypatch):
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    _razreshenie_staroe(c, monkeypatch)
    potolok_direktora(c)
    ok, why = prichiny(c)
    assert not ok and 'прежнем формате' in why, why


def test_a7_p2_posle_rasshifrovki_staroe_razreshenie_ne_dejstvuet(c, monkeypatch):
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    m = _razreshenie_staroe(c, monkeypatch)
    potolok_direktora(c)
    c.execute('INSERT INTO attachments(id,msg,kind,ref,digest) VALUES(?,?,?,?,?)', ('t1', m, 'transcript_fragment', 't1', s.sha('до одного цента')))
    ok, why = prichiny(c)
    assert not ok, why


def test_a7_p2_vnesti_zanovo_po_slovu_s_otpechatkom_otkryvaet(c, monkeypatch):
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    m = _razreshenie_staroe(c, monkeypatch)
    potolok_direktora(c)
    assert not prichiny(c)[0]
    otp = v.otpechatok_inbox(c, m)
    v.zapisat_slovom(c, f'{COM}/{CHAT}/4000/1@{otp}', sessiya=s.token(c)[2], tip='razreshenie', provajder='salad', summa=1000, valyuta='USD', cel='k6', osnovanie='внесено заново с отпечатком')
    ok, why = prichiny(c)
    assert ok, why


def test_a7_p2_novoe_razreshenie_hranit_otpechatok(c):
    m = slovo(c, COM, 4000, T(2))
    razreshenie(c, m)                                                                                    # внутренняя запись тоже ставит отпечаток слова
    assert 'otpechatok' in c.execute("SELECT details FROM history WHERE kind='ad2.vladelec' ORDER BY seq DESC").fetchone()[0]
