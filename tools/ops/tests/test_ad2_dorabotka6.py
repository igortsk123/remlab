"""AD2 · доработка-6 по шестому разбору Astra (Z109, `T-20261221-audit17-etap1/astra-audit-6.md`, вердикт «нельзя»; `brief-dorabotka-6.md`): «закрыто по умолчанию» —
один поток владельца на все боты, поздняя расшифровка голоса = новая редакция слова, номер редакции важнее времени, суммы в тексте читаются по классу записей.
По отрицательному тесту на каждый сценарий Astra; имена — test_a6_<пункт>_…. Подготовка — только функциями, которые есть и на 8e11d241f."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import CHAT, COM, DIREKTOR, PAK, T, arkhiv, c, cep_k6, kontrol_chistyj, pv, slovo  # noqa: E402,F401
from test_ad2_dorabotka5 import arkhiv_bez_vozvrata, potolok_direktora, prichiny, razreshenie, zp  # noqa: E402,F401

import store as s  # noqa: E402
import vladelec as v  # noqa: E402


def _bez_slova(c, mid, bot=COM):
    return v.najti_slovo(c, f'{bot}/{CHAT}/{mid}/1')


# ---------- п.1: один поток владельца — архив не скрывает слова других ботов и промежуточные отмены ----------

def test_a6_p1_stop_k6_drugogo_bota_do_arkhiva_ne_skryt(c):
    """Сценарий Astra: разрешение №4166 (common), позднейший «Стоп k6» №4167 (другой бот, своего разрешения у него нет), архив, разрешение внесено заново."""
    m = slovo(c, COM, 4166, T(5))
    slovo(c, PAK, 4167, T(4))                                                                            # «Стоп k6» из другого бота
    razreshenie(c, m)
    potolok_direktora(c)
    arkhiv(c)                                                                                            # разрешение вносится заново после архива (posle_arkhiva)
    kontrol_chistyj(c)
    ok, why = prichiny(c)
    assert not ok and 'не разобрано' in why, why                                                         # слово другого бота позже разрешения — стоп, архив его не снимает
    m4167 = v.najti_slovo(c, f'{PAK}/{CHAT}/4167/1')
    v.razobrat(c, m4167, 'прочитал: «Стоп k6» записано отменой', sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, m4167))
    assert prichiny(c)[0]


def test_a6_p1_razreshenie_posle_arkhiva_so_staroj_datoj_otmena_drugogo_bota_v_arkhive(c):
    """Вариант Astra: разрешение пришло ПОСЛЕ архива, но датировано раньше; более поздняя отмена другого бота уже в архиве."""
    slovo(c, PAK, 4167, T(4))                                                                            # «Стоп k6» (другой бот) — в архиве
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    m = slovo(c, COM, 4166, T(5))                                                                        # разрешение после границы, дата старее отмены
    razreshenie(c, m)
    potolok_direktora(c)
    ok, why = prichiny(c)
    assert not ok and 'не разобрано' in why, why


def test_a6_p1_k6_stop_k6_k7_arkhiv_vnesti_oba_zanovo(c):
    """Сценарий Astra: разрешение k6 → «Стоп k6» → разрешение k7 → архив → оба внесены заново: промежуточный стоп не скрыт (раньше брался только самый свежий — k7)."""
    m6 = slovo(c, COM, 3805, T(6))
    slovo(c, COM, 3900, T(5))                                                                            # «Стоп k6»
    m7 = slovo(c, COM, 3901, T(4))
    razreshenie(c, m6)
    razreshenie(c, m7, cel='k7', osnovanie='цель к7')
    potolok_direktora(c)
    arkhiv(c)
    kontrol_chistyj(c)
    ok, why = prichiny(c, cel='k6')
    assert not ok and 'не разобрано' in why, why
    ok, why = prichiny(c, cel='k7')
    assert not ok and 'не разобрано' in why, why                                                         # очередь общая: платное стоит и по k7


def test_a6_p1_ohrannyj_slova_posle_arkhiva_raznyh_botov_stopyat(c):
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    razreshenie(c, slovo(c, COM, 4000, T(2)))
    potolok_direktora(c)
    assert prichiny(c)[0]
    slovo(c, PAK, 4001, T(0, 3))
    ok, why = prichiny(c)
    assert not ok and 'не разобрано' in why, why


def test_a6_p1_stari_slova_do_vseh_razreshenij_arkhiv_snimaet(c):
    """Охранный: слово ДО всех действующих разрешений (и по поступлению, и по времени) в архиве — история."""
    slovo(c, PAK, 3000, T(9))
    slovo(c, COM, 3001, T(8))
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    razreshenie(c, slovo(c, COM, 4000, T(2)))
    potolok_direktora(c)
    assert prichiny(c)[0], prichiny(c)


# ---------- п.2: поздняя расшифровка голоса = новая редакция слова ----------

def _rasshifrovka(c, mid, tekst, bot=COM):
    msg = v.najti_slovo(c, f'{bot}/{CHAT}/{mid}/1')
    c.execute('INSERT INTO attachments(id,msg,kind,ref,digest) VALUES(?,?,?,?,?)', (f'{bot}:{mid}:tekst:{tekst}', msg, 'transcript_fragment', f'{bot}:{mid}:tekst', s.sha(tekst)))


def test_a6_p2_golosovoe_ne_dengi_potom_rasshifrovka_stop_k6(c):
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    razreshenie(c, slovo(c, COM, 4000, T(2)))
    potolok_direktora(c)
    slovo(c, COM, 4200, T(0, 5))                                                                         # голосовое: расшифровки пока нет
    m = _bez_slova(c, 4200)
    v.razobrat(c, m, 'голосовое без текста: не деньги', sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, m))
    assert prichiny(c)[0]
    _rasshifrovka(c, 4200, 'Стоп k6')                                                                    # поздняя расшифровка
    ok, why = prichiny(c)
    assert not ok and 'не разобрано' in why, why                                                         # прежняя пометка к новому содержанию не относится
    m = _bez_slova(c, 4200)
    v.razobrat(c, m, 'расшифровку прочитал: «Стоп k6» записано отменой', sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, m))
    assert prichiny(c)[0]


def test_a6_p2_rasshifrovka_samogo_razresheniya_razreshenie_ne_dejstvuet(c):
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    m = slovo(c, COM, 4000, T(2))
    otp = v.otpechatok_inbox(c, m)
    v.zapisat_slovom(c, f'{COM}/{CHAT}/4000/1@{otp}', sessiya=s.token(c)[2], tip='razreshenie', provajder='salad', summa=1000, valyuta='USD', cel='k6', osnovanie='голосовое: до 10 долл. на k6')
    potolok_direktora(c)
    assert prichiny(c)[0]
    _rasshifrovka(c, 4000, 'до 1 доллара, но не на k6')                                                  # пришла расшифровка с другим смыслом
    ok, why = prichiny(c)
    assert not ok, why                                                                                   # разрешение — по слову, содержание которого изменилось: недействительно
    m = _bez_slova(c, 4000)
    otp2 = v.otpechatok_inbox(c, m)
    assert otp2 != otp
    v.zapisat_slovom(c, f'{COM}/{CHAT}/4000/1@{otp2}', sessiya=s.token(c)[2], tip='razreshenie', provajder='salad', summa=1000, valyuta='USD', cel='k6', osnovanie='расшифровку прочитал: до 10 долл. на k6')
    assert prichiny(c)[0], prichiny(c)                                                                   # внесено заново по новой редакции — живо


# ---------- п.3: номер редакции против времени слова ----------

@pytest.mark.parametrize('sdvig', [(5, 0, 1), (5, 0, 0), (4, 0, 0)], ids=['otmena_na_sekundu_ranshe', 'to_zhe_vremya', 'pozzhe'])
def test_a6_p3_razreshenie_red1_otmena_red2_bez_zamenyaet(c, sdvig):
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    m1 = slovo(c, COM, 4300, T(5))
    razreshenie(c, m1)
    potolok_direktora(c)
    assert prichiny(c)[0]
    m2 = slovo(c, COM, 4300, T(*sdvig), rev=2)                                                           # та же запись владельца, правка: «отмени k6»
    zp(c, m2, 'otmena', 'salad', cel='k6', osnovanie='редакция 2: отмена k6')
    ok, why = prichiny(c)
    assert not ok, (sdvig, why)


def test_a6_p3_protivorechie_nomera_i_vremeni_v_ocheredi(c):
    """Новая редакция, датированная РАНЬШЕ прежней, — слово в очереди (какая правда, неизвестно); при равном и позднем времени и без решений очередь — как раньше (по редакции)."""
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    razreshenie(c, slovo(c, COM, 4000, T(2)))
    potolok_direktora(c)
    slovo(c, COM, 4300, T(1))
    slovo(c, COM, 4300, T(1, 0, 5), rev=2)                                                               # редакция 2 датирована на 5 секунд раньше редакции 1
    m = v.najti_slovo(c, f'{COM}/{CHAT}/4300/2')
    v.razobrat(c, m, 'не деньги: рев.2', sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, m))
    ok, why = prichiny(c)
    assert ok, why                                                                                       # слово разобрано директором — очередь чистая (противоречие без решений по деньгам)


def test_a6_p3_protivorechie_bez_pometki_stopit(c):
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    razreshenie(c, slovo(c, COM, 4000, T(2)))
    potolok_direktora(c)
    slovo(c, COM, 4300, T(1))
    slovo(c, COM, 4300, T(1, 0, 5), rev=2)
    ok, why = prichiny(c)
    assert not ok and 'не разобрано' in why, why


# ---------- п.4: К3 — любые суммы и деньги в любых записях, точная десятичная арифметика ----------

NET = ['5$', '$5', '5 USD', 'USD 5', 'пять долларов', '5к руб', '5 000 ₽', '0,5 евро', 'Купи сервер за 500 р.', 'оплатить 500 CNY', 'Salad за $1,000', 'Salad за $2k',
       'Salad за 1.000,00 USD', '50 центов', '3 фунта', 'тысяча рублей', '€ 3', '5 тыс. рублей', 'бюджет 2,5 USDT', 'в долларах', '1 000 000 руб', '100 коп.']


@pytest.mark.parametrize('tekst', NET, ids=[f'net{i}' for i in range(len(NET))])
def test_a6_p4_net_lyubaya_summa_stop(c, tekst):
    with pytest.raises(s.Conflict):
        pv.proverit_platnoe(c, 'net', 'net', 'ПЛАТНОЕ: нет\n' + tekst + '\n')


@pytest.mark.parametrize('tekst', ['Аренда Salad за $1,000', 'Аренда Salad за $2k', 'Аренда Salad за 1.000,00 USD', 'Аренда Salad, 500 р.', 'Аренда Salad, 500 CNY', 'Аренда Salad, 0,5 евро',
                                   'Аренда Salad, 5$', 'Аренда Salad, пять долларов'])
def test_a6_p4_summa_bolshe_ili_neponyatna_stop(c, tekst):
    cep_k6(c)
    kontrol_chistyj(c)
    t = 'ПЛАТНОЕ: salad:k6:200:USD:2\n' + tekst + '\n'
    ob = pv.deklaraciya_v_tekste(t)
    with pytest.raises(s.Conflict):
        pv.proverit_platnoe(c, ob, ob, t)


def test_a6_p4_v_predelah_obyavlennogo_prohodit(c):
    cep_k6(c)
    kontrol_chistyj(c)
    t = 'ПЛАТНОЕ: salad:k6:200:USD:2\nАренда Salad, 1,5 USD\n'
    ob = pv.deklaraciya_v_tekste(t)
    pv.proverit_platnoe(c, ob, ob, t)


@pytest.mark.parametrize('tekst,ozhidaemo', [('Salad за $1,000', [('USD', 100000)]), ('Salad за $2k', [('USD', 200000)]), ('Salad за 1.000,00 USD', [('USD', 100000)]),
                                             ('19,99 USD', [('USD', 1999)]), ('500 р.', [('RUB', 50000)]), ('500 CNY', [('CNY', 50000)]), ('5$', [('USD', 500)]),
                                             ('5 000 ₽', [('RUB', 500000)]), ('0,5 евро', [('EUR', 50)]), ('50 центов', [('USD', 50)])])
def test_a6_p4_razbor_summ_tochno(tekst, ozhidaemo):
    nashli, bez = pv.summy_v_tekste(tekst)
    assert nashli == ozhidaemo and bez == 0, (tekst, nashli, bez)
