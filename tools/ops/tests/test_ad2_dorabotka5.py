"""AD2 · доработка-5 по пятому разбору Astra (Z109, `T-20261221-audit17-etap1/astra-audit-5.md`, вердикт «нельзя»; `brief-dorabotka-5.md`): принцип «закрыто по умолчанию» —
не угадывать регуляркой, а по умолчанию стоять. По отрицательному тесту на каждый пункт брифа; имена — test_a5_<пункт>_…. Подготовка — только функциями, которые есть и на
d59df71a4 (`slovo`, `zap`/`_zapisat`, `v._zapisat_arkhiv`, `v.reshit`, `v.razobrat`, `pv.mozhno`), чтобы тесты были красными по существу, а не «нет функции»."""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import podskazka, AD2, CHAT, COM, DIREKTOR, T, c, cep_k6, kontrol_chistyj, pv, slovo, stend_zakaza  # noqa: E402,F401
from test_ad2_dorabotka3 import _razreshenie_k6  # noqa: E402,F401
from test_ad2_dva_zhurnala import MSG, baza, pisat  # noqa: E402,F401
from test_ad2_poruchenie import mir1, shapka  # noqa: E402,F401  (фикстура)

import import_tekushchee as imp  # noqa: E402
import store as s  # noqa: E402
import vladelec as v  # noqa: E402

_ZAPISAT = getattr(v, '_zapisat', None) or v.zapisat                                                   # на d59df71a4 слово принимал `zapisat`, теперь — только `_zapisat`/`zapisat_slovom`


def zp(c, *a, **k):
    return _ZAPISAT(c, *a, sessiya=s.token(c)[2], **k)


def arkhiv_bez_vozvrata(c):
    """Архив до среза БЕЗ перезаписи разрешений (в отличие от `arkhiv` общих тестов): всё, что есть в базе, — история."""
    return v._zapisat_arkhiv(c, 'srez-testa', 'архив до среза: тест доработки-5', s.token(c)[2])


def potolok_direktora(c):
    zp(c, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=200, limit_obshchij=200, mashin=2), istochnik=DIREKTOR, na_moment=T(2),
       osnovanie='потолок директора на пробу (P-072)')


def razreshenie(c, m, **k):
    pol = dict(summa=1000, valyuta='USD', cel='k6', osnovanie='цель к6')
    pol.update(k)
    return zp(c, m, 'razreshenie', 'salad', **pol)


def prichiny(c, provajder='salad', cel='k6', summa=100):
    r = pv.mozhno(c, provajder, cel, summa, 'USD')
    return r['ok'], ' | '.join(r['prichiny'])


# ---------- п.1: архив обесценивает денежные разрешения по словам ДО границы ----------

def test_a5_p1_stop_k6_do_arkhiva_razresheniya_posle_arkhiva_ne_zhivy(c):
    """Сценарий Astra: разрешение по слову 3805, потом слово «Стоп k6» (регулярка денег в нём не видит), потом архив — прежнее разрешение НЕ должно остаться живым."""
    m = slovo(c, COM, 3805, T(5))
    slovo(c, COM, 3900, T(4))                                                                            # «Стоп k6»: слово владельца после разрешения, до архива
    razreshenie(c, m)
    potolok_direktora(c)
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    ok, why = prichiny(c)
    assert not ok and 'до архива' in why, why                                                            # разрешение записано по слову до границы — после архива не действует
    r = v.razresheno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'] and any('архив' in x for x in r['prichiny']), r


def test_a5_p1_vnesti_zanovo_po_slovu_posle_granicy_i_novoe_slovo_stopit(c):
    m = slovo(c, COM, 3805, T(5))
    slovo(c, COM, 3900, T(4))
    razreshenie(c, m)
    potolok_direktora(c)
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    assert not prichiny(c)[0]
    m2 = slovo(c, COM, 4000, T(1))                                                                       # слово ПОСЛЕ границы: «разрешаю до 10 долл. на k6»
    razreshenie(c, m2, osnovanie='слово 4000: разрешаю заново')
    assert prichiny(c)[0], prichiny(c)                                                                   # разрешение по слову после границы живо (слово «Стоп k6» — старее разрешения, в архиве)
    m3 = slovo(c, COM, 4001, T(0, 1))                                                                    # новое слово владельца после разрешения, ещё не прочитано
    ok, why = prichiny(c)
    assert not ok and 'не разобрано' in why, why                                                         # платное стоит, пока слово не разобрано (п.2)
    otmena = zp(c, m3, 'otmena', 'salad', cel='k6', osnovanie='слово 4001 «отмени Salad на k6»')       # решение по слову — тоже закрывает
    assert otmena and not prichiny(c)[0]


def test_a5_p1_flag_posle_arkhiva_tolko_dlya_slov_do_granicy_i_s_arkhivom(c):
    m_staroe = slovo(c, COM, 3805, T(5))
    with pytest.raises(s.Conflict, match='архив'):
        razreshenie(c, m_staroe, posle_arkhiva=True)                                                     # архива нет — флагу нечего «после»
    arkhiv_bez_vozvrata(c)
    m_novoe = slovo(c, COM, 4000, T(1))
    with pytest.raises(s.Conflict, match='ПОСЛЕ|после'):
        razreshenie(c, m_novoe, posle_arkhiva=True)                                                      # слово уже после границы — флаг не нужен и не принимается
    assert razreshenie(c, m_staroe, posle_arkhiva=True)                                                  # слово до границы + явный флаг (перечитано директором) — записано
    assert not prichiny(c)[0]                                                                            # слово 4000 пришло позже разрешения и не разобрано — платное стоит
    v.reshit(c, m_novoe, 'не деньги: слово прочитано', sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, m_novoe))
    potolok_direktora(c)
    kontrol_chistyj(c)
    assert prichiny(c)[0], prichiny(c)


# ---------- п.2: непрочитанное слово владельца стопорит платное по ВСЕМ провайдерам ----------

def test_a5_p2_neprochitannoe_slovo_posle_razresheniya_stopit_vse_provajdery_i_celi(c):
    arkhiv_bez_vozvrata(c)
    kontrol_chistyj(c)
    m = slovo(c, COM, 4000, T(2))
    razreshenie(c, m)
    potolok_direktora(c)
    zp(c, slovo(c, COM, 4002, T(2)), 'razreshenie', 'clore', summa=1000, valyuta='USD', cel='k6', osnovanie='clore k6')       # разрешение и у второго провайдера
    assert prichiny(c)[0]
    slovo(c, COM, 4001, T(0, 3))                                                                         # «Стоп k6» — регулярка не ловит, значит не важно: стоп всё равно
    for provajder, cel in (('salad', 'k6'), ('salad', 'k7'), ('clore', 'k6')):
        ok, why = prichiny(c, provajder, cel)
        assert not ok and 'не разобрано' in why, (provajder, cel, why)
    m4001 = v.najti_slovo(c, f'{COM}/{CHAT}/4001/1')
    v.razobrat(c, m4001, 'прочитал: «Стоп k6» — отмена владельца записана отдельно', sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, m4001))
    assert prichiny(c)[0]                                                                                # разобрано с отпечатком — платное по разрешению идёт


# ---------- п.3: переписанное сообщение-разрешение недействительно, ключ — провайдер и цель ----------

def test_a5_p3_perepisano_k6_na_k7_ne_snimaetsya_resheniem_po_drugoj_celi(c):
    """Сценарий Astra: редакция 1 разрешала k6, редакция 2 говорит k7; запись «k7» не должна снимать «переписано» у k6."""
    k1 = razreshenie(c, slovo(c, COM, 3805, T(5)))
    potolok_direktora(c)
    kontrol_chistyj(c)
    assert prichiny(c)[0]
    m2 = slovo(c, COM, 3805, T(2), rev=2)
    razreshenie(c, m2, cel='k7', osnovanie='редакция 2: теперь k7')                                       # решение по ДРУГОЙ цели из той же редакции
    ok, why = prichiny(c)
    assert not ok and 'переписано' in why, why                                                           # k6 остаётся закрытой
    zp(c, m2, 'razreshenie', 'clore', summa=1000, valyuta='USD', cel='k6', osnovanie='редакция 2: другой провайдер')
    assert not prichiny(c)[0]                                                                            # другой провайдер тоже не снимает
    assert k1


def test_a5_p3_ne_dengi_ne_snimaet_perepisano(c):
    razreshenie(c, slovo(c, COM, 3805, T(5)))
    potolok_direktora(c)
    kontrol_chistyj(c)
    m2 = slovo(c, COM, 3805, T(2), rev=2)
    m2 = v.najti_slovo(c, f'{COM}/{CHAT}/3805/2')
    v.reshit(c, m2, 'не деньги: прочитал, решение по k6 прежнее', sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, m2))
    ok, why = prichiny(c)
    assert not ok and 'переписано' in why, why                                                           # «не деньги» очередь разбирает, но разрешение не восстанавливает
    razreshenie(c, m2, osnovanie='по новой редакции: решение прежнее')                                   # снимает только решение того же ключа по новой редакции
    assert prichiny(c)[0]


def test_a5_p3_zapisat_so_slovom_bez_otpechatka_zakryta(c):
    m = slovo(c, COM, 3805, T(5))
    with pytest.raises(s.Conflict, match='штатн'):
        v.zapisat(c, m, 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='напрямую', sessiya=s.token(c)[2])      # нижняя запись по слову без редакции и отпечатка
    assert not c.execute("SELECT 1 FROM history WHERE kind='ad2.vladelec'").fetchone()
    assert v.zapisat(c, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=200), istochnik=DIREKTOR, na_moment=T(2), osnovanie='ограничение директора',
                     sessiya=s.token(c)[2])                                                              # без слова владельца (ограничение директора) — по-прежнему можно


# ---------- п.4: сумма и деньги в тексте поручения/указания ----------

def _k6_gotov(c):
    cep_k6(c)
    kontrol_chistyj(c)
    assert prichiny(c)[0]


def test_a5_p4_summa_v_tekste_bolshe_ob_yavlennoj_stop(c):
    _k6_gotov(c)
    tekst = 'ПЛАТНОЕ: salad:k6:200:USD:2\nАрендуй две машины за 5 долларов\n'                           # final-g/g-step2.sh:59–60 — прежде проходило (провайдер брался из самой строки)
    ob = pv.deklaraciya_v_tekste(tekst)
    podskazka(c, lambda: pv.proverit_platnoe(c, ob, ob, tekst))
    tekst2 = 'ПЛАТНОЕ: salad:k6:200:USD:2\nАрендуй две машины Salad на k6 за 5 долларов\n'                 # провайдер назван, но сумма больше объявленной
    ob2 = pv.deklaraciya_v_tekste(tekst2)
    podskazka(c, lambda: pv.proverit_platnoe(c, ob2, ob2, tekst2))
    tekst3 = 'ПЛАТНОЕ: salad:k6:200:USD:2\nАрендуй две машины Salad на k6, не больше 1.5 долларов\n'     # в пределах объявленного — проходит
    ob3 = pv.deklaraciya_v_tekste(tekst3)
    pv.proverit_platnoe(c, ob3, ob3, tekst3)


@pytest.mark.parametrize('tekst', ['Купи сервер за 500 рублей', 'оплатить 300 руб.', 'потратить 50 евро', 'заплатить 10 €', 'снять ₽ 100', 'бюджет 5 USD'])
def test_a5_p4_net_s_summoj_v_tekste_stop(c, tekst):
    podskazka(c, lambda: pv.proverit_platnoe(c, 'net', 'net', 'ПЛАТНОЕ: нет\n' + tekst + '\n'))


def test_a5_p4_poruchenie_i_ukazanie_s_summoj_v_tekste(mir1, tmp_path):
    import poruchenie as p
    import ukazaniya as uk
    akt, dom, repo, z, mid, kw = mir1
    kw['brief'].write_text(shapka(z) + 'ПЛАТНОЕ: нет\nКупи сервер за 500 рублей\n', encoding='utf-8')
    p.otkryt(akt, z, 'dir-A', [mid], 'к')
    p.vydat(akt, z, 'dir-A', **kw)                                                                        # доработка-9: сумма в тексте — подсказка, не блок
    with s.tx(akt, True) as c0:
        assert c0.execute('SELECT count(*) FROM assignments').fetchone()[0] == 1
        assert f'бриф {z}: ' in pv.stroki_podozrenij(c0)
    db = tmp_path / 'u.sqlite'
    s.init(db)
    with s.tx(db) as c0:
        op, otkaz = uk.vypustit(c0, 'k9', 'Z1', {'tekst': 'Купи сервер за 500 рублей', 'platnoe': 'net'}, 'основание', '2030-01-01T00:00:00', platnoe='net')
        assert 'платное' not in (otkaz or ''), otkaz
        assert 'указание Z1: ' in pv.stroki_podozrenij(c0)


# ---------- п.5: К4 — длина начала в единицах UTF-16, неразобранные proverit архив не снимает ----------

@pytest.mark.parametrize('nachalo', ['ж' * 78 + '\U0001F642', '\U0001F642' * 40])
def test_a5_p5_nachalo_80_edinic_utf16_nepolnoe(nachalo):
    assert len(nachalo) < 80 and len(nachalo.encode('utf-16-le')) // 2 == 80                             # в знаках Python меньше 80, в единицах UTF-16 ровно 80 — как №5846 и №2311
    assert imp.otpechatok(dict(MSG, nachalo=nachalo)).startswith('u'), nachalo                          # без хеша и длины (строки до патча): патч режет `slice(0, 80)` — текст мог быть обрезан


def test_a5_p5_korotkoe_nachalo_polnyj_otpechatok():
    assert not imp.otpechatok(dict(MSG, nachalo='коротко', dlina=7)).startswith('u')
    assert not imp.otpechatok(dict(MSG, nachalo='ж' * 78 + '!')).startswith('u')                         # 79 единиц — текст виден целиком


def test_a5_p5_nerazobrannyj_proverit_arkhiv_ne_snimaet(tmp_path):
    from test_ad2_dva_zhurnala import baza as baza_, pisat as pisat_
    import dozapis as dz
    db, b = baza_(tmp_path)
    nach = 'ж' * 80
    pisat_(b / 'journal-common.jsonl', dict(MSG, id=900, ts=T(0, 9), nachalo=nach, dlina=100), dict(MSG, id=3805, ts=T(5)))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    pisat_(b / 'journal-common.jsonl', dict(MSG, id=900, ts=T(0, 9), nachalo=nach, dlina=100))             # повтор того же обрезанного текста: правка за 80-м знаком или нет — неизвестно
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c0:
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.proverit'").fetchone()[0] == 1
        arkhiv_bez_vozvrata(c0)                                                                          # архив после появления проверки
        assert any(w['vid'] == 'vozvrat' for w in pv.neposmotrennye(c0)), pv.neposmotrennye(c0)           # неразобранная проверка в очереди и после архива


# ---------- п.6: мелочи ----------

def test_a5_p6_schyotchik_arkhiva_uchityvaet_fragmenty_rasshifrovok(c):
    slovo(c, COM, 3805, T(5))
    gr, n, podsk = arkhiv_bez_vozvrata(c)
    assert n == 1 and podsk in (0, 1)                                                                    # счёт один и тот же, что у очереди (`pohozhe_na_dengi` с фрагментами)
    zap = c.execute("SELECT details FROM history WHERE kind='ad2.arkhiv'").fetchone()
    assert zap and '"pohozhe_na_dengi"' in zap[0]


def test_a5_p6_ustarevshie_komentarii_ubrany():
    for fajl, plokhoe in (('proverka.py', 'на очередь не влияет'), ('vladelec.py', 'на очередь не влияет')):
        tekst = open(os.path.join(AD2, fajl), encoding='utf-8').read()
        assert plokhoe not in tekst, (fajl, plokhoe)
