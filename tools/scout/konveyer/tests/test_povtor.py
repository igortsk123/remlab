"""povtor.py (P0-8, `konveyer-noch-razbivka.md` § 6): словарь «отказ → что менять», порядок рычагов, лимит 3 генерации (денежных пределов нет — TG 6234),
два одинаковых отказа подряд — стоп, второго запасного зерна нет, «дыра / нет полки» → mv или другое фото, а не зерно. Без сети, без Salad, 0 долл.
    python3 tools/scout/konveyer/tests/test_povtor.py          (или pytest tools/scout/konveyer/tests/test_povtor.py)"""
import copy
import os
import json
import re
import sys
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402
from tools.scout.konveyer import povtor as V  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402
from tools.scout.konveyer import schet as SCH  # noqa: E402

NOMER = '112923:10588882839817258224'
KTX = K.Kontekst(papka_progona='/nonexistent')
KTX_SUHO = K.Kontekst(papka_progona='/nonexistent', suho=True)


def vetka_k3(bez_kraski: bool = False) -> str:
    """`gen.vetka` конвейера 3 — из самого shag_gen_k3, а не копия: переименуют там — тесты povtor это увидят."""
    from tools.scout.konveyer import shag_gen_k3 as G3
    if bez_kraski:
        return G3._pasport_bez_kraski(__file__, 'брак постановки')['gen']['vetka']
    with open(G3.__file__, encoding='utf-8') as f:                                    # покрашенная ветка пишется прямо в run() — отдельного имени нет
        naydeno = set(re.findall(r"'vetka': '(hunyuan-forma \+ [^']+)'", f.read()))
    assert len(naydeno) == 1, naydeno
    return naydeno.pop()


def pasp(shag='forma', prichina='дыра в боковине', chisla=None, put=None, dollary=0.12):
    d = P.novyj(NOMER, 'test')
    d['put'] = {'put': 'odno', 'rakursov_raznyh': 3, 'vrashchayushcheesya': False, 'foto_vsego': 3} if put is None else put
    d['shagi'] = [{'imya': shag, 'status': 'ne_proshla', 'prichina': prichina, 'chisla': chisla if chisla is not None else {'n': 1}}]
    d['dollary_vsego'] = dollary
    return d


def projti(d, shag, prichina, maks=8, dollary_za_popytku=None):
    """Крутит петлю как run.py: решение → строка в popytki → тот же шаг снова отказывает, но с другими числами (рычаг что-то изменил). → список решений."""
    out = []
    for i in range(maks):
        r = V.reshit(d, KTX)
        out.append(r)
        if r.reshenie != 'popytka':
            break
        d['popytki'].append({'nomer': len(d['popytki']) + 1, 'prichina': r.popytka_tekst})
        d['dollary_vsego'] = round(d['dollary_vsego'] + (r.stoimost_ocenka if dollary_za_popytku is None else dollary_za_popytku), 6)
        d['shagi'] = [{'imya': shag, 'status': 'ne_proshla', 'prichina': prichina, 'chisla': {'n': 100 + i}}]
    return out


def rychagi_iz(resheniya):
    return [r.rychag for r in resheniya if r.reshenie == 'popytka']


# ---------- словарь ----------

def test_klassifikaciya_prichin():
    kl = V.klassificirovat
    assert kl('forma', 'дыра в боковине') == 'dyra'
    assert kl('forma', 'нет полки') == 'net_polki'
    assert kl('forma', 'неверная глубина: 0,31 против 0,44') == 'neverna_glubina'
    assert kl('forma', 'пропорции против карточки') == 'proporcii'
    assert kl('forma', 'правая боковина — трапеция') == 'trapeciya'
    assert kl('forma', 'висящая ножка') == 'visyashchaya_nozhka'
    assert kl('forma', 'лишний отдельный кусок') == 'lishnij_kusok'
    assert kl('forma', 'наклон 7° после «ровно»') == 'naklon'
    assert kl('forma', 'перекос всей модели') == 'perekos'
    assert kl('forma', 'модель повёрнута в плане на 90°') == 'povorot_v_plane'
    assert kl('forma', 'что-то странное') == V.NEIZVESTNO
    assert kl('put', 'вырезка пустая') == 'vyrezka_pustaya'
    assert kl('put', 'фото мельче порога') == 'foto_melkoe'
    assert kl('put', 'фото с лишним в кадре') == 'foto_s_lishnim'
    assert kl('gen', 'сбой сети на 2-м опросе') == 'set'
    assert kl('gen', 'что-то непонятное') == 'net_fajla'                 # у gen неизвестное = техсбой
    assert kl('cvet', 'ΔE 9 по части «обивка»') == 'cvet'
    assert kl('cvet', 'непонятно') == 'cvet'
    assert kl('upak', 'пропала ручка') == 'detali_propali'
    assert kl('upak', 'SSIM 0,91') == 'ssim'
    assert kl('upak', '5 400 000 байт') == 'ves'


def test_yavnyj_kod_glavnee_slov_i_chuzhoj_kod_ignoriruetsya():
    assert V.klassificirovat('forma', 'kod=trapeciya; дыра') == 'trapeciya'
    assert V.klassificirovat('forma', 'kod:perekos') == 'perekos'
    assert V.klassificirovat('forma', 'x', {'kod': 'naklon'}) == 'naklon'
    assert V.klassificirovat('forma', 'kod=ves; дыра') == 'dyra'           # код чужого шага не годится


def test_kazhdyj_kod_slovarya_celyj():
    for kod, p in V.PRICHINY.items():
        assert p['shag'] in ('put', 'gen', 'forma', 'cvet', 'upak'), kod
        assert p['rychagi'] or kod in ('pokraska_ne_doshla', 'otkaz_drajvera'), kod   # без повтора — только явные случаи: второе задание платит снова; тот же вход драйвер отклонит снова
        assert all(r in V.STOIMOST and r in V.SHAG_VOZVRATA for r in p['rychagi']), kod
        assert V.klassificirovat(p['shag'], p['slova'][0] if p['slova'] else f'kod={kod}') == kod, kod


def test_kody_shagov_svedeny_k_slovaryu():
    """Приёмка 94, P2: шаг формы пишет «код: текст» + chisla.prichina_kod, упаковка — свои имена; forma_drugoe есть в словаре."""
    kl = V.klassificirovat
    assert kl('forma', 'proporcii: пропорции против карточки') == 'proporcii'
    assert kl('forma', 'что-то', {'prichina_kod': 'trapeciya'}) == 'trapeciya'
    assert kl('forma', 'forma_drugoe: непонятный огрех') == 'forma_drugoe'
    assert kl('upak', 'detal_poteryana_pri_szhatii: ручка 3 см') == 'detali_propali'
    assert kl('upak', 'bolshe_predela') == 'ves'
    assert kl('upak', 'ssim_nizkiy') == 'ssim'
    assert kl('upak', 'x', {'kod': 'bolshe_predela'}) == 'ves'
    assert kl('cvet', 'proporcii: чужой код') == 'cvet'                          # код чужого шага не годится
    for alias, kod in V.ALIASY.items():
        assert kod in V.PRICHINY, alias


def test_forma_drugoe_idet_putyom_gruppy_A_kak_dyra():
    d = pasp(prichina='forma_drugoe: непонятный огрех', chisla={'prichina_kod': 'forma_drugoe', 'gruppa_peredelki': 'A'})
    pr = projti(d, 'forma', 'forma_drugoe: непонятный огрех')
    assert rychagi_iz(pr)[:2] == ['mv', 'drugoe_foto'] and pr[0].kod == 'forma_drugoe'


def test_upak_pod_imenami_shaga_upakovki_idyot_po_lestnice():
    d = pasp(shag='upak', prichina='detal_poteryana_pri_szhatii: ручка')
    pr = projti(d, 'upak', 'detal_poteryana_pri_szhatii: ручка')
    assert rychagi_iz(pr) == ['stupen_upak'] * 3 and pr[0].kod == 'detali_propali' and pr[-1].reshenie == 'stop'


def test_parametry_ploskie_i_nakopitelnye_s_klyuchami_shagi_json():
    """Договор попытки (приёмка 94, P1-1): `parametry` — один плоский словарь, накопительный; ключи — имена povtor.py, их читают `tovar.popytka.get('<ключ>')`."""
    klyuchi = {'nomer', 'rychag', 'put', 'foto_glavnoe', 'seed_formy_plus', 'seed_tekstury_plus', 'chasti_po_materialam', 'stupen_upak', 'povorot_kodom', 'povtor_zadaniya'}
    d = pasp(prichina='наклон 7°')
    prev = None
    for r in [x for x in projti(d, 'forma', 'наклон 7°', dollary_za_popytku=0.0) if x.reshenie == 'popytka']:
        assert klyuchi <= set(r.parametry) and not any(isinstance(v, (dict, list)) for v in r.parametry.values()), r.parametry
        if prev:                                                                                    # прежняя смена не пропала (накопительно)
            assert r.parametry['seed_formy_plus'] >= prev['seed_formy_plus']
        prev = r.parametry
    assert prev['seed_formy_plus'] == 1 and prev['put'] == 'mv'


# ---------- forma: порядок рычагов ----------

def test_dyra_i_net_polki_mv_ili_drugoe_foto_a_ne_zerno():
    for prich in ('дыра в боковине', 'нет полки', 'неверная глубина', 'трапеция', 'висящая ножка', 'пропорции против карточки'):
        d = pasp(prichina=prich)
        pr = projti(d, 'forma', prich)
        assert rychagi_iz(pr)[:2] == ['mv', 'drugoe_foto'], (prich, rychagi_iz(pr))
        assert 'zerno_plus1' not in rychagi_iz(pr)[:2]
        assert pr[0].shag_vozvrata == 'put' and pr[0].parametry['put'] == 'mv' and pr[0].schitaetsya_generaciej


def test_dyra_bez_mv_berem_drugoe_foto():
    d = pasp(put={'put': 'odno', 'rakursov_raznyh': 1, 'foto_vsego': 3})
    r = V.reshit(d, KTX)
    assert (r.reshenie, r.rychag) == ('popytka', 'drugoe_foto') and r.parametry['foto_glavnoe'] == 1


def test_dyra_zerno_tolko_poslednim_kogda_net_ni_mv_ni_foto():
    d = pasp(put={'put': 'odno', 'rakursov_raznyh': 1, 'foto_vsego': 1})
    r = V.reshit(d, KTX)
    assert (r.reshenie, r.rychag) == ('popytka', 'zerno_plus1') and r.parametry['seed_formy_plus'] == 1


def test_vrashchayushcheesya_kreslo_bez_mv():
    d = pasp(put={'put': 'odno', 'rakursov_raznyh': 4, 'vrashchayushcheesya': True, 'foto_vsego': 1})
    r = V.reshit(d, KTX)
    assert r.rychag == 'zerno_plus1'                                           # mv нельзя, другого фото нет → только зерно


def test_mv_trebuet_dvuh_raznyh_rakursov_i_znaniya_o_nih():
    assert not V.mv_dostupen(pasp(put={'put': 'odno', 'rakursov_raznyh': 1}), V.sostoyanie(pasp()))
    assert not V.mv_dostupen(pasp(put={'put': 'odno'}), V.sostoyanie(pasp()))                 # поля нет — нельзя
    assert V.mv_dostupen(pasp(put={'put': 'odno', 'rakursov_raznyh': 2}), V.sostoyanie(pasp()))


def test_lishnij_kusok_naklon_perekos_snachala_zerno_potom_mv():
    for prich in ('лишний отдельный кусок', 'наклон 7° после «ровно»', 'перекос всей модели'):
        d = pasp(prichina=prich)
        pr = projti(d, 'forma', prich)
        assert rychagi_iz(pr) == ['zerno_plus1', 'mv'], (prich, rychagi_iz(pr))
        assert pr[0].shag_vozvrata == 'gen' and pr[0].parametry['seed_formy_plus'] == 1


def test_vtorogo_zapasnogo_zerna_net():
    d = pasp(prichina='наклон')
    d['popytki'] = [{'nomer': 1, 'prichina': V.tekst_popytki('forma', 'naklon', 'zerno_plus1', 'aaaaaaaa', 0.08)}]
    assert not V.rychag_dostupen('zerno_plus1', d, V.sostoyanie(d))
    r = V.reshit(d, KTX)
    assert r.rychag == 'mv' and r.parametry['seed_formy_plus'] == 1


def test_povorot_v_plane_tolko_povtor_koda_bez_deneg_i_bez_generacii():
    d = pasp(prichina='модель повёрнута в плане на 90°')
    r = V.reshit(d, KTX)
    assert (r.rychag, r.shag_vozvrata, r.stoimost_ocenka, r.schitaetsya_generaciej) == ('povtor_koda', 'forma', 0.0, False)
    assert r.parametry['povorot_kodom'] is True
    pr = projti(pasp(prichina='повёрнута в плане 90°'), 'forma', 'повёрнута в плане 90°')
    assert rychagi_iz(pr) == ['povtor_koda'] and pr[-1].reshenie == 'stop'                          # второй раз кодом не лечится


# ---------- лимиты ----------

def test_limit_tryoh_generacij():
    d = pasp(prichina='наклон')
    d['popytki'] = [{'nomer': 1, 'prichina': V.tekst_popytki('forma', 'naklon', 'zerno_plus1', 'aaaaaaaa', 0.08)},
                    {'nomer': 2, 'prichina': V.tekst_popytki('forma', 'naklon', 'mv', 'bbbbbbbb', 0.12)}]
    assert V.sostoyanie(d)['generacij'] == 3
    r = V.reshit(d, KTX)
    assert r.reshenie == 'stop' and 'лимит 3' in r.prichina and r.prichina.startswith('не годен')


def test_vsego_dve_peredelki_formy_i_stop():
    d = pasp(prichina='дыра в боковине')
    pr = projti(d, 'forma', 'дыра в боковине', dollary_za_popytku=0.01)
    assert rychagi_iz(pr) == ['mv', 'drugoe_foto'] and pr[-1].reshenie == 'stop' and 'лимит 3' in pr[-1].prichina


def test_dengi_ne_stop_a_popytki_stop():
    """Владелец TG 6234: денежных пределов нет — сколько ни потрачено, переделка идёт; конец кладут счётчики попыток."""
    assert V.reshit(pasp(dollary=100.0), KTX).reshenie == 'popytka'
    assert V.reshit(pasp(shag='cvet', prichina='ΔE 9', dollary=100.0), KTX).reshenie == 'popytka'
    pr = projti(pasp(dollary=100.0), 'forma', 'дыра в боковине', maks=20, dollary_za_popytku=50.0)
    assert pr[-1].reshenie == 'stop' and len(pr) <= 8 and 'долл' not in pr[-1].prichina


def test_dva_odinakovyh_otkaza_podryad_stop():
    d = pasp(prichina='дыра', chisla={'dyr': 2})
    r1 = V.reshit(d, KTX)
    assert r1.reshenie == 'popytka'
    d['popytki'].append({'nomer': 1, 'prichina': r1.popytka_tekst})
    r2 = V.reshit(d, KTX)                                                                       # тот же отказ, те же числа
    assert r2.reshenie == 'stop' and 'два одинаковых отказа' in r2.prichina and 'mv' in r2.prichina
    d['shagi'][0]['chisla'] = {'dyr': 1}                                                        # числа другие — рычаг что-то изменил
    assert V.reshit(d, KTX).reshenie == 'popytka'


def test_nevedomaya_prichina_formy_stop_bez_deneg():
    d = pasp(prichina='странное что-то')
    r = V.reshit(d, KTX)
    assert r.reshenie == 'stop' and 'вне словаря' in r.prichina and r.stoimost_ocenka == 0.0


# ---------- put, gen, cvet, upak ----------

def test_put_do_dvuh_zamen_foto_potom_net_prigodnogo_foto():
    d = pasp(shag='put', prichina='фото мельче порога', put={'put': 'odno', 'foto_vsego': 4})
    pr = projti(d, 'put', 'фото мельче порога')
    assert rychagi_iz(pr) == ['sleduyushchee_foto', 'sleduyushchee_foto']
    assert pr[0].shag_vozvrata == 'put' and pr[0].stoimost_ocenka == 0.0 and not pr[0].schitaetsya_generaciej
    assert [r.parametry['foto_glavnoe'] for r in pr[:2]] == [1, 2]
    assert pr[-1].reshenie == 'stop' and 'нет пригодного фото' in pr[-1].prichina
    d1 = pasp(shag='put', prichina='вырезка пустая', put={'put': 'odno', 'foto_vsego': 1})
    assert 'нет пригодного фото' in V.reshit(d1, KTX).prichina


def test_gen_povtor_zadaniya_ne_popytka_i_ne_generaciya():
    d = pasp(shag='gen', prichina='сбой сети')
    pr = projti(d, 'gen', 'сбой сети')
    assert pr[0].rychag == 'povtor_zadaniya' and not pr[0].schitaetsya_generaciej and pr[0].stoimost_ocenka == 0.0
    assert V.sostoyanie(d)['generacij'] == 1
    assert pr[-1].reshenie == 'stop'                                                            # на второй такой же сбой — стоп (одинаковые отказы)
    d2 = pasp(shag='gen', prichina='таймаут')
    for i in range(V.MAX_POVTOROV_ZADANIYA):                                                    # разные числа каждый раз: до 3 повторов и стоп
        d2['shagi'][0]['chisla'] = {'i': i}
        r = V.reshit(d2, KTX)
        assert r.reshenie == 'popytka', i
        d2['popytki'].append({'nomer': i + 1, 'prichina': r.popytka_tekst})
    d2['shagi'][0]['chisla'] = {'i': 99}
    assert V.reshit(d2, KTX).reshenie == 'stop'
    assert V.sostoyanie(d2)['generacij'] == 1                                                   # повторы в лимит генераций не шли


def test_cvet_snachala_pereschet_potom_zerno_tekstury_potom_stop():
    d = pasp(shag='cvet', prichina='ΔE 9 по части «обивка»')
    pr = projti(d, 'cvet', 'ΔE 9 по части «обивка»')
    assert rychagi_iz(pr) == ['pereschet_chastej', 'zerno_tekstury']
    assert pr[0].shag_vozvrata == 'cvet' and not pr[0].schitaetsya_generaciej and pr[0].parametry['chasti_po_materialam']
    assert pr[1].schitaetsya_generaciej and pr[1].parametry['seed_tekstury_plus'] == 1 and pr[1].parametry['luchshee_iz_dvuh_po_merke']
    assert pr[-1].reshenie == 'stop' and 'цвет' in pr[-1].prichina


def test_cvet_ne_peregeneriruet_formu():
    d = pasp(shag='cvet', prichina='ΔE 9')
    for r in projti(d, 'cvet', 'ΔE 9'):
        assert r.rychag not in ('mv', 'drugoe_foto', 'zerno_plus1')


def test_upak_do_tryoh_stupenej_potom_ves():
    d = pasp(shag='upak', prichina='5 400 000 байт')
    pr = projti(d, 'upak', '5 400 000 байт')
    assert rychagi_iz(pr) == ['stupen_upak'] * 3 and [r.parametry['stupen_upak'] for r in pr[:3]] == [1, 2, 3]
    assert all(r.stoimost_ocenka == 0.0 and r.shag_vozvrata == 'upak' for r in pr[:3])
    assert pr[-1].reshenie == 'stop' and 'вес' in pr[-1].prichina


# ---------- общие свойства ----------

def test_odna_popytka_menyaet_odno():
    for shag, prich in (('forma', 'наклон'), ('forma', 'дыра в боковине'), ('cvet', 'ΔE 9'), ('upak', 'SSIM 0,91'), ('put', 'фото мельче порога')):
        d = pasp(shag=shag, prichina=prich, put={'put': 'odno', 'rakursov_raznyh': 3, 'foto_vsego': 4})
        d['dollary_vsego'] = 0.0
        pr = [r for r in projti(d, shag, prich, dollary_za_popytku=0.0) if r.reshenie == 'popytka']
        prev = {'put': None, 'foto_glavnoe': 0, 'seed_formy_plus': 0, 'seed_tekstury_plus': 0, 'chasti_po_materialam': False, 'stupen_upak': 0, 'povorot_kodom': False, 'povtor_zadaniya': 0}
        for r in pr:
            izm = [k for k in prev if r.parametry[k] != prev[k]]
            assert len(izm) == 1, (shag, prich, r.rychag, izm)                               # ровно одно изменение за попытку
            prev = {k: r.parametry[k] for k in prev}


def test_suhoj_progon_platnoe_ne_zapuskaetsya_a_besplatnoe_da():
    r = V.reshit(pasp(), KTX_SUHO)
    assert r.reshenie == 'ne_provereno' and 'сухой' in r.prichina
    r2 = V.reshit(pasp(prichina='повёрнута в плане 90°'), KTX_SUHO)
    assert r2.reshenie == 'popytka' and r2.rychag == 'povtor_koda'


def test_brak_glazom_direktora_cherez_otkaz():
    d = pasp(shag='forma', prichina='x')
    d['shagi'] = [{'imya': 'forma', 'status': 'proshla', 'prichina': '', 'chisla': {}}]          # программа пропустила
    assert V.reshit(d, KTX).reshenie == 'stop'                                                  # отказа нет — переделывать нечего
    r = V.reshit(d, KTX, otkaz={'shag': 'forma', 'kod': 'trapeciya', 'prichina': 'глаз директора'})
    assert r.reshenie == 'popytka' and r.rychag == 'mv' and r.kod == 'trapeciya'


def test_stroka_popytki_tuda_i_obratno():
    s = V.tekst_popytki('forma', 'trapeciya', 'mv', 'ab12cd34', 0.12, 'трапеция → mv')
    p = V.razobrat_popytku(s)
    assert p == {'shag': 'forma', 'kod': 'trapeciya', 'rychag': 'mv', 'gen': 1, 'otkaz': 'ab12cd34', 'usd': 0.12}
    assert V.razobrat_popytku('чужая строка без полей') == {}
    assert V.razobrat_popytku(V.tekst_popytki('upak', 'ves', 'stupen_upak', 'x', 0.0))['gen'] == 0


def test_reshit_ne_menyaet_pasport():
    d = pasp()
    kopiya = copy.deepcopy(d)
    V.reshit(d, KTX)
    assert d == kopiya


def test_stroka_popytki_prinimaetsya_pasportom():
    """Паспорт принимает строку попытки как есть (причина обязательна), и `sostoyanie` читает её обратно."""
    d = P.novyj(NOMER, 'test')
    r = V.reshit(pasp(), KTX)
    assert r.popytka_tekst.strip()
    d['popytki'].append({'nomer': 1, 'prichina': r.popytka_tekst})
    assert V.sostoyanie(d)['generacij'] == 2 and V.sostoyanie(d)['mv_byl']


# ---------- к3: проверки формы внутри gen (14.12) ----------

DYRA_GEN = 'dyra: форма: в модели провал там, где в фото предмет: кусок 0.0159 площади; lishnij_kusok: форма: в модели лишнее'


def pasp_k3(prichina=DYRA_GEN, foto=5, seed=43):
    d = pasp(shag='gen', prichina=prichina, chisla={'shvy': '', 'dollary': 0.0057},
             put={'put': 'odno', 'rakursov_raznyh': foto, 'vrashchayushcheesya': False, 'foto_vsego': foto})
    d['gen'] = {'vetka': vetka_k3(bez_kraski=True), 'seed': seed}
    return d


def test_otkaz_formy_na_gen_eto_drugoe_foto_a_ne_net_fajla():
    for prichina in (DYRA_GEN, 'proporcii: пропорции расходятся на 254 %; naklon: стойки наклонены'):
        r = V.reshit(pasp_k3(prichina), KTX)
        assert (r.reshenie, r.kod, r.rychag, r.shag_vozvrata) == ('popytka', 'forma_na_gen', 'drugoe_foto', 'put'), prichina
        assert r.parametry['foto_glavnoe'] == 1 and r.parametry['put'] is None and r.parametry['seed_formy_plus'] == 0


def test_otkaz_formy_na_gen_bez_drugogo_foto_i_s_menyannym_zernom_zhdyot_glaza():
    for prichina in (DYRA_GEN, 'совмещение формы с фото: IoU 75 % < 90 %; модель без краски'):
        for seed in (43, 44):
            r = V.reshit(pasp_k3(prichina, foto=1, seed=seed), KTX)
            assert r.reshenie == 'ne_provereno' and 'нет другого фото — ждёт глаза/владельца' in r.prichina, (prichina, seed)


def test_otkaz_formy_na_gen_na_pervom_zerne_bez_foto_odno_zerno():
    d = pasp_k3(foto=1, seed=42)
    pr = projti(d, 'gen', DYRA_GEN)
    assert rychagi_iz(pr) == ['zerno_plus1'] and pr[-1].reshenie != 'popytka'


def test_raznye_ogrehi_formy_na_gen_ne_odinakovye_otkazy():
    d = pasp_k3()
    r = V.reshit(d, KTX)
    d['popytki'].append({'nomer': 1, 'prichina': r.popytka_tekst})
    d['shagi'][0]['prichina'] = 'naklon: стойки наклонены вбок'
    assert V.reshit(d, KTX).rychag == 'drugoe_foto'
    d['shagi'][0]['prichina'] = DYRA_GEN
    assert 'два одинаковых отказа' in V.reshit(d, KTX).prichina


def test_zerno_k3_u_pokrashennogo_seed_pokraski_ne_zerno_formy():
    d = pasp(prichina='lishnij_kusok: форма: в модели лишнее вне силуэта фото')
    d['gen'] = {'vetka': vetka_k3(), 'seed': 12345}
    r = V.reshit(d, KTX)
    assert (r.reshenie, r.rychag, r.parametry['seed_formy_plus']) == ('popytka', 'zerno_plus1', 1)
    d['gen'] = {'vetka': vetka_k3(bez_kraski=True), 'seed': 43}   # контроль: зерно формы уже меняли — второго запасного нет
    assert V.reshit(d, KTX).rychag != 'zerno_plus1'


def test_k3_brak_formy_bez_mv_a_drugoe_foto():
    d = pasp(prichina='дыра в боковине')
    assert V.reshit(d, KTX).rychag == 'mv'                                          # контроль: не к3 — «несколько фото»
    d['gen'] = {'vetka': vetka_k3(), 'seed': 12345}
    assert V.reshit(d, KTX).rychag == 'drugoe_foto'


def test_zerno_k3_sveryaetsya_s_shagom():
    from tools.scout.konveyer import shag_gen_k3
    assert V.ZERNO_FORMY_K3 == shag_gen_k3.SEED_FORMY


if __name__ == '__main__':
    n = 0
    for nm, fn in sorted(globals().items()):
        if nm.startswith('test_') and callable(fn):
            fn()
            n += 1
    print(f'{n} passed')


def test_otpechatok_bez_vremeni_sha_deneg_i_okruglyaet():
    """Приёмка 95, P2: пустой повтор даёт тот же отпечаток, настоящее изменение чисел — другой."""
    a = {"vremya_s": 1.2, "sha_glb_syroy": "aa", "dollary": 0.12, "popytka": {"nomer": 1}, "x": {"ssim": 0.9312, "vremya_s": 3}, "proporcii": 1.2101}
    b = {"vremya_s": 9.9, "sha_glb_syroy": "bb", "dollary": 0.24, "popytka": {"nomer": 2}, "x": {"ssim": 0.9314, "vremya_s": 7}, "proporcii": 1.2149}
    assert V.otpechatok_otkaza("forma", "dyra", a) == V.otpechatok_otkaza("forma", "dyra", b)
    c = dict(b, proporcii=1.35)
    assert V.otpechatok_otkaza("forma", "dyra", a) != V.otpechatok_otkaza("forma", "dyra", c)
    assert V.otpechatok_otkaza("forma", "dyra", a) != V.otpechatok_otkaza("forma", "naklon", a)


@pytest.mark.parametrize('v_istorii', [0, 1, 3])
def test_bolshe_tryoh_peredelok_ne_delaem(v_istorii):
    """Владелец TG 3586: на товар не больше 3 переделок — считаются и те, что после отката лежат в istoriya."""
    zapis = lambda r, i: {'prichina': V.tekst_popytki('cvet', 'cvet', r, f'o{i}', 0.0, 'проба'), 'parametry': {}}  # noqa: E731
    vse = [zapis(r, i) for i, r in enumerate(('povtor_koda', 'povtor_koda', 'povtor_koda'))]
    d = pasp('cvet', 'брак: цвет — часть вне мерки: Door')
    assert V.reshit(d, KTX).reshenie == 'popytka'
    d['popytki'] = vse[v_istorii:]
    d['istoriya'] = [{'popytki': vse[:v_istorii]}]
    r = V.reshit(d, KTX)
    assert V.peredelok(d) == 3 and r.reshenie == 'stop' and 'брак окончательный: переделок уже 3' in r.prichina, r
    d['popytki'], d['istoriya'] = vse[1:] , []
    assert V.reshit(d, KTX).reshenie == 'popytka'                                        # две — ещё можно
    d['popytki'].append(zapis('povtor_zadaniya', 9))                                        # сбой задания переделкой не считается
    assert V.peredelok(d) == 2


def test_stupeni_szhatiya_ne_peredelki_v_zhurnale_i_schete(monkeypatch):
    """Проба Z32 (18.12): в паспорте 4 записи, из них 2 «ступень сжатия» (не переделка); по правилу «не больше 3» это вторая переделка, а не четвёртая."""
    monkeypatch.setattr(R, '_papki_vseh_konvejerov', lambda: [])
    stupen = {'prichina': 'ступень 1: текстуры 2048/q82, доля граней 1.0: влезло, ssim 0.9902'}
    perechet = {'prichina': V.tekst_popytki('cvet', 'cvet', 'pereschet_chastej', 'o1', 0.0, 'проба'), 'parametry': {}}
    zerno = {'prichina': V.tekst_popytki('cvet', 'cvet', 'zerno_tekstury', 'o2', 0.0, 'проба'), 'parametry': {}}
    d = pasp('cvet', 'брак: цвет — часть вне мерки: Door')
    d['popytki'] = [stupen, perechet, stupen, zerno]
    assert V.peredelok(d) == 2
    assert R.podpis_peredelki(d, len(d['popytki'])) == 'переделка 2 из 3 (запись 4 в паспорте)'


def test_predel_peredelok_na_tovar_po_vsem_konvejeram(tmp_path, monkeypatch):
    """У товара паспорт в каждом конвейере; три переделки в СОСЕДНИХ папках запрещают четвёртую, копия той же попытки не удваивается."""
    zapis = lambda i, r='povtor_koda': {'prichina': V.tekst_popytki('cvet', 'cvet', r, f'o{i}', 0.0, 'проба'), 'parametry': {}}  # noqa: E731
    d = pasp('cvet', 'брак: цвет — часть вне мерки: Door')
    nastrojka = tmp_path / 'konvejery.json'
    nastrojka.write_text(json.dumps({'konvejery': [{'klyuch': k, 'progony': [str(tmp_path / k)]} for k in ('k1', 'k2', 'k3')]}), encoding='utf-8')
    monkeypatch.setattr(SCH, 'NASTROJKA_STRANICY', str(nastrojka))
    monkeypatch.setattr(R, '_papki_vseh_konvejerov', SCH.vse_papki_konvejerov)

    def sosed(konv, popytki):
        papka = tmp_path / konv / NOMER.replace(':', '_', 1)
        papka.mkdir(parents=True, exist_ok=True)
        (papka / 'pasport.json').write_text(json.dumps({'nomer': NOMER, 'popytki': popytki}), encoding='utf-8')

    def reshenie():
        pas = SimpleNamespace(d=d)
        return R.reshenie_o_peredelke(pas, KTX, V.reshit, None)

    sosed('k1', [zapis(1), zapis(2)])
    sosed('k2', [zapis(2)])                                                    # скопированная из k1 — та же переделка
    assert V.peredelok(*SCH.pasporta_tovara(NOMER, SCH.vse_papki_konvejerov())) == 2 and reshenie()[0]
    sosed('k3', [zapis(3)])
    r, pochemu, okonchatelno = reshenie()
    assert r is None and okonchatelno and 'брак окончательный: переделок уже 3 по всем конвейерам' in pochemu, pochemu


@pytest.mark.parametrize('kod', ['dyra', 'net_polki', 'perekos', 'lishnij_kusok', 'visyashchaya_nozhka'])
def test_kod_posle_slova_brak_uznayotsya(kod):
    """14.12: шаг постановки пишет «брак: <код>: …» — такие отказы молча уходили в «причина вне словаря» и не переделывались."""
    assert V.klassificirovat('forma', f'брак: {kod}: форма: проверка не пройдена', {}) == kod
    assert V.klassificirovat('forma', f'замечание: {kod}: форма: проверка не пройдена', {}) == kod      # Z99 21.12: постановка пишет «замечание:»


@pytest.mark.parametrize('put,dop,probnaya', [('k5-proba1', None, True), ('kodom-proba/progon2', None, True), ('k5-s1', {'proba': True}, True), ('k5-s1', {}, False)])
def test_popytki_probnyh_papok_v_schet_ne_idut(tmp_path, put, dop, probnaya):
    papka = tmp_path / put / NOMER.replace(':', '_', 1)
    papka.mkdir(parents=True)
    (papka / 'pasport.json').write_text(json.dumps({'nomer': NOMER}), encoding='utf-8')
    if dop is not None:
        (tmp_path / put / 'dop.json').write_text(json.dumps(dop), encoding='utf-8')
    assert len(SCH.pasporta_tovara(NOMER, [str(tmp_path / put)])) == (0 if probnaya else 1)
