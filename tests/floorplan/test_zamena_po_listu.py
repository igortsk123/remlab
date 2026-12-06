"""Ворота замены «по листу» — ключ `zamena_po_listu` (совет 267, T-20261206-22; требование владельца TG 3596; zamena.py: `proverki`, `reshit`, `okna_so_stenoj_novogo`, `obshchie_podpisi`).

Со старым планом сравниваем только то, что у старого подтверждено листом: комнаты — при эталонном нынешнем; окна — окна нынешнего, которых новый не закрыл своим окном, но рядом (snap_m) нет и стены нового —
«неприменимо»; площади — по подписям, общим для обоих планов (меньше трёх — «неприменимо»); плюс замок `v3_ne_huzhe` (доля стен на линии нового не ниже нынешней). Умолчание ВЫКЛ.
Настоящие планы — fixtures/zamena_po_listu_realnye.json (T-01 прогон 100, T-28; поле `bylo` — выход СТАРОГО кода до ключа); `tools/floorplan/etazhi/tests/test_zamena.py` не затронут.
Страховка подтяжки (reshit и по сырому, и по подтянутому) — в try_vtoroj_prohod, часть Б задачи, здесь не проверяется.
"""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
pytest.importorskip('cv2')
pytest.importorskip('numpy')
import zamena as Z  # noqa: E402

REAL = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'zamena_po_listu_realnye.json').read_text(encoding='utf-8'))
TRI = {'kontur_vetki': True, 'ploshchad_odna_komnata': True, 'bez_balkonov': True}      # три ключа совета 264 — как в репо; значения zamena.json тестам не нужны
FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [10.0, 10.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False}


def vk(po_listu):
    return {**TRI, 'zamena_po_listu': po_listu}


def rs(imya, po_listu):
    """reshit на настоящей паре → (ok, pochemu, {kod: проверка})."""
    c = REAL[imya]
    ok, pochemu, prov = Z.reshit(c['old'], c['new'], {}, '', vkl=vk(po_listu))
    return ok, pochemu, {p['kod']: p for p in prov}


def zapis(ok, pochemu, prov):
    return {'ok': ok, 'pochemu': pochemu, 'proverki': [[p['kod'], p['ok'], p['tekst']] for p in prov]}


# --- ключ ВЫКЛ: решения побайтно как было ----------------------------------------------------------------------------------------
@pytest.mark.parametrize('imya', [k for k in REAL if k != '_'])
def test_klyuch_vykl_pobajtno_kak_bylo(imya):
    """выход `reshit` без ключа и с явным ВЫКЛ совпадает с записанным выходом старого кода (ok, pochemu, все проверки с текстом) — на каждой настоящей паре."""
    c = REAL[imya]
    for vkl in (None, vk(False)):
        res = zapis(*Z.reshit(c['old'], c['new'], {}, '', **({} if vkl is None else {'vkl': vkl})))
        assert json.dumps(res, ensure_ascii=False, sort_keys=True) == json.dumps(c['bylo'], ensure_ascii=False, sort_keys=True)


def test_umolchanie_vykl_i_nikakih_novyh_porogov():
    assert Z.POROGI['zamena_po_listu'] is False and Z.po_listu() is False and Z.po_listu({'zamena_po_listu': True}) is True
    assert set(Z.vkl_klyuchi({'zamena_po_listu': True})) == set(Z.VKL_KLYUCHI)         # три ключа совета 264 — как раньше; новый ключ их набор не меняет
    with pytest.raises(KeyError):
        Z.po_listu({'zamena_po_listu_': True})
    with pytest.raises(KeyError):
        Z.proverki({'levels': []}, {'levels': []}, vkl={'zamena_po_lsitu': True})


# --- настоящие планы ----------------------------------------------------------------------------------------------------------
def test_real_sterlitamak_12949932_otkaz_ostaetsya():
    """глаз «хуже» (старый ровный 36/36, новый шире листа 27/36): с ключом отказ держат novyj_horoshij и v3_ne_huzhe; комнаты/площади/окна «неприменимо» — не они его ловят."""
    ok0, _, p0 = rs('sterlitamak-12949932', False)
    ok, pochemu, p = rs('sterlitamak-12949932', True)
    assert ok0 is False and ok is False
    assert p['novyj_horoshij']['ok'] is False and p['v3_ne_huzhe']['ok'] is False and 'v3_ne_huzhe' in pochemu
    assert p['komnat']['ok'] and 'нынешний не эталон' in p['komnat']['tekst']
    assert p['ploshchadi']['ok'] and 'неприменимо' in p['ploshchadi']['tekst']
    assert p['okna']['ok'] and 'неприменимо' in p['okna']['tekst']


def test_real_kaliningrad_13570409_odna_podpis_ploshchadi_neprimenimo():
    """у нынешнего одна подпись площади (общих с новым — меньше трёх): без ключа площади — отказ, с ключом «неприменимо» (одна комната делится на свою медиану: разброс 0 по арифметике)."""
    assert rs('kaliningrad-13570409', False)[2]['ploshchadi']['ok'] is False
    ok, pochemu, p = rs('kaliningrad-13570409', True)
    assert p['ploshchadi']['ok'] is True and 'неприменимо: общих подписей' in p['ploshchadi']['tekst']
    assert ok is True and p['v3_ne_huzhe']['ok'] is True


def test_real_kazan_10500019_ploshchadi_po_obshchim_podpisyam():
    """глаз «лучше»: без ключа отказ только по площадям, с ключом — замена."""
    ok0, pochemu0, p0 = rs('kazan-10500019', False)
    assert ok0 is False and pochemu0.endswith('ploshchadi')
    ok, _, p = rs('kazan-10500019', True)
    assert ok is True and p['ploshchadi']['ok'] is True and p['v3_ne_huzhe']['ok'] is True


def test_real_kazan_7723203_zamena_po_syromu_i_posle():
    """kazan-7723203: reshit по этому новому проходит и без ключа, и с ним (v3_ne_huzhe — да); отказ при замене даёт только подтяжка старым кодом — страховка в try_vtoroj_prohod (часть Б)."""
    assert rs('kazan-7723203-posle', False)[0] is True
    ok, _, p = rs('kazan-7723203-posle', True)
    assert ok is True and p['v3_ne_huzhe']['ok'] is True


def test_real_neftekamsk_14828782_okno_sudit_ono_poteryano():
    """окно нынешнего стоит в 7 см от стены нового (в пределах snap_m), а окна нового рядом нет — окно судится и подтверждает потерю: отказ по окнам остаётся с ключом (в брифе ожидали «неприменимо»
    — по настоящему плану стена нового у окна есть, расстояния — в отчёте T-20261206-22). Площади и комнаты при этом проходят."""
    ok, pochemu, p = rs('neftekamsk-14828782', True)
    assert ok is False and pochemu.endswith('okna')
    assert p['okna']['ok'] is False and 'неприменимо ещё 0' in p['okna']['tekst'] and 'покрыто новым 0 %' in p['okna']['tekst']
    assert p['ploshchadi']['ok'] is True and p['komnat']['ok'] is True and p['v3_ne_huzhe']['ok'] is True


def test_real_kaliningrad_7718681_okno_na_chuzhoj_chasti_lista_neprimenimo():
    """старый читал весь этаж: одно из трёх его окон стоит в 5,5 м от ближайшей стены нового и окном нового не закрыто — «неприменимо ещё 1» (отказ по контуру этим не снимается)."""
    ok, _, p = rs('kaliningrad-7718681', True)
    assert 'неприменимо ещё 1' in p['okna']['tekst'] and p['kontur']['ok'] is False and ok is False


def test_real_proba5_sochi_okna_vse_neprimenimy_zamena():
    """все три окна нынешнего стоят в 24 см от стен нового (дальше snap_m) и окнами нового не закрыты: без ключа отказ по окнам, с ключом «неприменимо» → замена (глаз: новый читает всю квартиру)."""
    assert rs('proba5-sochi-7564914', False)[0] is False
    ok, _, p = rs('proba5-sochi-7564914', True)
    assert ok is True and 'неприменимо' in p['okna']['tekst']


def test_real_E_03_okna_neprimenimy_zamena():
    """нынешний — три прямоугольника мимо листа (окна старого на чужой части), новый ровно на квартире: с ключом замена."""
    assert rs('E-03-RtaEpFG190uT', False)[0] is False
    ok, _, p = rs('E-03-RtaEpFG190uT', True)
    assert ok is True and 'неприменимо' in p['okna']['tekst']


def test_real_E_L02_zamena_snimaetsya_zamkom_v3_ne_huzhe():
    """E-L02: обе версии читают лист верно (кадр), без ключа замена, с ключом v3_ne_huzhe (на линии у нового ниже) — отказ; сдвиг в строгую сторону, виден в отчёте T-20261206-22."""
    assert rs('E-L02-kazan-10821280', False)[0] is True
    ok, pochemu, p = rs('E-L02-kazan-10821280', True)
    assert ok is False and p['v3_ne_huzhe']['ok'] is False and pochemu.endswith('v3_ne_huzhe')


def test_real_cheboksary_ne_menyaetsya():
    for flag in (False, True):
        assert rs('cheboksary-14195041', flag)[0] is True


# --- синтетика и минус-контроли ----------------------------------------------------------------------------------------------------
def kvartira(okna=2, area=(4.0, 4.0, 4.0, 4.0), razdut=None, stena_a_y=0.0):
    """4×4 м: четыре наружные стены, крест перегородок → четыре комнаты 2×2 м с подписями `area`; `razdut` — (индекс комнаты, коэффициент по ширине); `stena_a_y` — где стоит стена a (по y)."""
    w = [{'id': 'a', 'from': [0, stena_a_y], 'to': [4, stena_a_y], 'kind': 'exterior', 'thickness': 0.3},
         {'id': 'b', 'from': [4, 0], 'to': [4, 4], 'kind': 'exterior', 'thickness': 0.3},
         {'id': 'c', 'from': [4, 4], 'to': [0, 4], 'kind': 'exterior', 'thickness': 0.3},
         {'id': 'd', 'from': [0, 4], 'to': [0, 0], 'kind': 'exterior', 'thickness': 0.3},
         {'id': 'p1', 'from': [2, 0], 'to': [2, 4], 'kind': 'interior', 'thickness': 0.1},
         {'id': 'p2', 'from': [0, 2], 'to': [4, 2], 'kind': 'interior', 'thickness': 0.1}]
    op = [{'id': 'win%d' % i, 'wall': 'a', 'type': 'window', 'offset': 0.5 + 1.5 * i, 'width': 1.0} for i in range(okna)]
    op.append({'id': 'd_entrance', 'wall': 'c', 'type': 'door', 'offset': 1.0, 'width': 0.9})
    boxes = [(0, 0), (2, 0), (0, 2), (2, 2)]
    rooms = []
    for i, (x, y) in enumerate(boxes):
        sx = razdut[1] if razdut and razdut[0] == i else 1.0
        rooms.append({'id': 'r%d' % i, 'name': str(i + 1), 'area': area[i], 'polygon': [[x, y], [x + 2 * sx, y], [x + 2 * sx, y + 2], [x, y + 2]]})
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L1', 'walls': w, 'openings': op, 'rooms': rooms}]}


def ocenka_v3(horoshij, status='легло', mesto_verno=True, n=9):
    return {'mera': 'В3', 'kind': 'floor_plan', 'status': status, 'horoshij': horoshij, 'mesto_verno': mesto_verno, 'sten_na_linii': n, 'sten': 10, 'na_linii': n / 10}


def prov(star, nov, po_listu=True, ocenka_star=None, klassy_star=None):
    return {p['imya']: p for p in Z.proverki(star, nov, FIT, FIT, klassy_star if klassy_star is not None else {'a': 'на линии'}, None, vk(po_listu), ocenka_star=ocenka_star)}


def test_minus_kontrol_okna_poteryano_okno_na_stene_na_linii_otkaz():
    """−контроль окон: у нового удалено одно из двух окон нынешнего, стена на месте (на линии) — окно судится, покрыто 50 % < 80 %: отказ и с ключом, и без."""
    star, nov = kvartira(okna=2), kvartira(okna=1)
    for flag in (False, True):
        p = prov(star, nov, flag)
        assert p['окна']['proshla'] is False and '50 %' in p['окна']['podrobno']
    assert prov(star, kvartira(okna=2))['окна']['proshla'] is True                                         # все окна на месте — проходит


def test_okna_neprimenimy_stena_novogo_daleko():
    """окна нынешнего на стене y=0, у нового стена a стоит в 1,5 м (дальше snap_m 0,15 м; другие стены ещё дальше) и окон нет: без ключа отказ, с ключом «неприменимо» (разница в стенах, её судят В3 и контур)."""
    star, nov = kvartira(okna=2), kvartira(okna=0, stena_a_y=1.5)
    assert prov(star, nov, False)['окна']['proshla'] is False
    p = prov(star, nov, True)['окна']
    assert p['proshla'] is True and 'неприменимо' in p['podrobno']


def test_okno_zakrytoe_oknom_novogo_ostaetsya_v_sverke():
    """окно нынешнего, которое новый закрыл своим окном, остаётся в сверке даже при стене нового дальше snap_m: ключ только снимает ложные отказы, новый не создаёт."""
    star, nov = kvartira(okna=2), kvartira(okna=2, stena_a_y=0.2)                                           # стена нового в 20 см (> 15), окна — на ней же, рядом с окнами нынешнего
    assert prov(star, nov, False)['окна']['proshla'] is True
    p = prov(star, nov, True)['окна']
    assert p['proshla'] is True and 'покрыто новым 100 %' in p['podrobno']


def test_minus_kontrol_ploshchadi_komnata_plus_40_pri_4_obshchih_podpisyah_otkaz():
    """−контроль площадей: у нового одна комната раздута на 40 % (5,6 м² при подписи 4,0), общих подписей четыре — разброс 10 % против допуска 8,25 п. п.: отказ с ключом и без."""
    star, nov = kvartira(), kvartira(razdut=(0, 1.4))
    for flag in (False, True):
        p = prov(star, nov, flag)['площади']
        assert p['proshla'] is False, p['podrobno']
    assert 'по 4 общим подписям' in prov(star, nov, True)['площади']['podrobno']
    assert prov(star, kvartira(), True)['площади']['proshla'] is True


def test_ploshchadi_obshchih_podpisej_men_3_neprimenimo():
    """общих подписей одна (у нового другие числа): без ключа отказ, с ключом «неприменимо»; общих три — сравнение идёт."""
    star = kvartira()
    nov1 = kvartira(area=(4.0, 9.9, 8.8, 7.7), razdut=(1, 1.7))                 # подпись 4,0 общая одна; комнаты 2–4 с другими подписями и раздутой второй
    assert prov(star, nov1, False)['площади']['proshla'] is False
    p = prov(star, nov1, True)['площади']
    assert p['proshla'] is True and 'неприменимо: общих подписей 1' in p['podrobno']
    nov3 = kvartira(area=(4.0, 4.0, 4.0, 7.7), razdut=(0, 1.4))                 # общих подписей три (4,0 ×3), у первой комнаты раздутие → сравнение идёт и ловит
    p3 = prov(star, nov3, True)['площади']
    assert 'по 3 общим подписям' in p3['podrobno'] and p3['proshla'] is False


def test_ploshchadi_u_novogo_net_podpisej_pri_3_u_starogo_provval():
    star = kvartira()
    nov = kvartira(area=(None, None, None, None))
    assert prov(star, nov, True)['площади']['proshla'] is False
    star2 = kvartira(area=(4.0, 4.0, None, None))                               # у нынешнего две подписи, у нового нет — меньше трёх: «неприменимо»
    assert prov(star2, nov, True)['площади']['proshla'] is True
    assert prov(star2, nov, False)['площади']['proshla'] is False


def test_komnat_tolko_pri_etalonnom_starom():
    """старый — эталон (статус «легло», место верно): новый с меньшим числом комнат — отказ; не эталон — «неприменимо: нынешний не эталон»; без ключа — отказ всегда."""
    star = kvartira()
    nov = kvartira()
    nov['levels'][0]['rooms'] = nov['levels'][0]['rooms'][:3]
    et, ne = ocenka_v3(False, 'легло', True), ocenka_v3(False, 'не легло', False)
    assert prov(star, nov, True, et)['комнат']['proshla'] is False
    p = prov(star, nov, True, ne)['комнат']
    assert p['proshla'] is True and 'нынешний не эталон' in p['podrobno']
    assert prov(star, nov, True, ocenka_v3(False, 'легло', False))['комнат']['proshla'] is True                # место неверно — не эталон
    assert prov(star, nov, False, ne)['комнат']['proshla'] is False
    assert prov(star, nov, True, None)['комнат']['proshla'] is True                                          # нет оценки = не эталон
    assert Z.proverki(star, nov, FIT, FIT, {'a': 'на линии'}, None, vk(True))[0]['proshla'] is True


def test_v3_ne_huzhe_zamok_v_reshit():
    """доля стен на линии нового ниже нынешней (5 из 10 против 7 из 10) при «хорошем» новом — отказ v3_ne_huzhe; не ниже — замена; без ключа замка нет (в проверках нет такой строки)."""
    star, nov = kvartira(), kvartira()
    o_star = ocenka_v3(False, n=7)
    o_nov_huzhe = dict(ocenka_v3(True), sten_na_linii=5, na_linii=0.5)
    o_nov_ok = ocenka_v3(True, n=9)
    old = {'plan': star, 'ocenka': o_star, 'fit': FIT, 'klassy': {'a': 'на линии'}}
    ok, pochemu, pr = Z.reshit(old, {'plan': nov, 'ocenka': o_nov_huzhe, 'fit': FIT}, {}, '', vkl=vk(True))
    assert ok is False and pochemu.endswith('v3_ne_huzhe') and next(p for p in pr if p['kod'] == 'v3_ne_huzhe')['tekst'].startswith('стен на линии: новый 5 из 10 (50 %), нынешний 7 из 10 (70 %)')
    ok, _, pr = Z.reshit(old, {'plan': nov, 'ocenka': o_nov_ok, 'fit': FIT}, {}, '', vkl=vk(True))
    assert ok is True and next(p for p in pr if p['kod'] == 'v3_ne_huzhe')['ok'] is True
    ok, _, pr = Z.reshit(old, {'plan': nov, 'ocenka': o_nov_huzhe, 'fit': FIT}, {}, '', vkl=vk(False))
    assert ok is True and all(p['kod'] != 'v3_ne_huzhe' for p in pr)


def test_minus_kontrol_okna_reshit_otkaz_imenno_vorot_okna():
    """−контроль окон на уровне `reshit` (поправка директора): у НОВОГО удалено подтверждённое окно нынешнего, стена нового на месте. Нынешний нехороший, новый хороший, остальные ворота зелёные —
    отказ обязан дать ровно ворота okna (а не staryj_nehoroshij и не другие); с целыми окнами — замена."""
    star = kvartira(okna=2)
    old = {'plan': star, 'ocenka': ocenka_v3(False, n=7), 'fit': FIT, 'klassy': {'a': 'на линии'}}
    nov_ok = {'plan': kvartira(okna=2), 'ocenka': ocenka_v3(True), 'fit': FIT}
    nov_bez = {'plan': kvartira(okna=1), 'ocenka': ocenka_v3(True), 'fit': FIT}
    assert Z.reshit(old, nov_ok, {}, '', vkl=vk(True))[0] is True
    ok, pochemu, pr = Z.reshit(old, nov_bez, {}, '', vkl=vk(True))
    assert ok is False and pochemu == 'не заменён: не прошло — okna'
    assert [p['kod'] for p in pr if not p['ok']] == ['okna']
    assert next(p for p in pr if p['kod'] == 'staryj_nehoroshij')['ok'] is True


def _godny_dlya_minus_kontrolya():
    """настоящие пары, где с ключом замена, у нынешнего есть подтверждённые окна (на стенах «на линии/неполная»), новый их закрывает и стена нового стоит рядом с ними (≤ snap_m) — окно можно «потерять»."""
    out = []
    for imya, c in REAL.items():
        if imya == '_' or not Z.reshit(c['old'], c['new'], {}, '', vkl=vk(True))[0]:
            continue
        sw = Z.okna_px(c['old']['plan'], c['old']['fit'], c['old'].get('klassy'))
        if sw and Z.okna_pokryto(sw, Z.okna_px(c['new']['plan'], c['new']['fit'])) >= Z.OKNA_DOLYA_MIN and Z.okna_so_stenoj_novogo(sw, [], c['new']['plan'], c['new']['fit'])[0]:
            out.append(imya)
    return out


def test_minus_kontrol_okna_est_nastoyashchie_plany():
    assert len(_godny_dlya_minus_kontrolya()) >= 1                              # (сейчас одна — kaliningrad-13570409; остальные настоящие: стена нового дальше snap_m от окон) иначе параметризованный −контроль ниже молча опустеет


@pytest.mark.parametrize('imya', _godny_dlya_minus_kontrolya())
def test_minus_kontrol_okna_na_nastoyashchem_plane_okno_udaleno_u_novogo(imya):
    """то же на настоящем плане: с ключом замена; удаляем у нового ВСЕ окна (подтверждённые окна нынешнего и стены нового остаются) → отказ ровно по okna."""
    c = copy.deepcopy(REAL[imya])
    assert Z.reshit(c['old'], c['new'], {}, '', vkl=vk(True))[0] is True
    for lv in c['new']['plan']['levels']:
        lv['openings'] = [o for o in lv.get('openings') or [] if o.get('type') != 'window']
    ok, pochemu, pr = Z.reshit(c['old'], c['new'], {}, '', vkl=vk(True))
    assert ok is False and [x['kod'] for x in pr if not x['ok']] == ['okna'] and pochemu.endswith('okna')


def test_snap_m_v_pikselyah_i_obshchaya_sistema_lista():
    """snap_m (0,15 м) → px листа = snap_m·100·s: стена нового в 10 см — рядом, в 20 см — нет, при любом масштабе привязки (s = 0,5 / 1 / 2 px/см); сырые координаты плана значения не имеют — новый,
    сдвинутый в своих координатах на 100 см с компенсирующим сдвигом привязки, даёт то же («общая система листа»). Расстояние — до ОТРЕЗКА: за концом стены (на продолжении) стена не считается рядом."""
    okno = (110.0, 10.0, 100.0)                                                    # центр окна нынешнего в px листа при FIT: (100 см, 0) → (110, 10)
    for s in (0.5, 1.0, 2.0):
        for dy_cm, ozhid in ((10.0, True), (20.0, False)):
            fit = {**FIT, 'scale_px_per_unit_cm': s, 'shift_px': [110.0 - 100.0 * s, 10.0 - 0.0]}    # окно (100 см, 0) нынешнего попадает в (110, 10) и при другом масштабе
            nov = {'version': 1, 'units': 'cm', 'levels': [{'id': 'L1', 'walls': [{'id': 'w', 'from': [0, dy_cm], 'to': [400, dy_cm], 'kind': 'exterior'}], 'openings': [], 'rooms': []}]}
            sverku, neprim = Z.okna_so_stenoj_novogo([(110.0, 10.0 + 0.0, 100.0)], [], nov, fit)
            assert (len(sverku) == 1) is ozhid, (s, dy_cm)
    nov = {'version': 1, 'units': 'cm', 'levels': [{'id': 'L1', 'walls': [{'id': 'w', 'from': [0, 0], 'to': [400, 0], 'kind': 'exterior'}], 'openings': [], 'rooms': []}]}
    sdvig = copy.deepcopy(nov)
    for w in sdvig['levels'][0]['walls']:
        w['from'], w['to'] = [w['from'][0] + 100, w['from'][1] + 100], [w['to'][0] + 100, w['to'][1] + 100]
    fit2 = {**FIT, 'shift_px': [FIT['shift_px'][0] - 100.0, FIT['shift_px'][1] - 100.0]}   # координаты +100 см, сдвиг привязки −100 px при s = 1: тот же лист
    assert Z.okna_so_stenoj_novogo([okno], [], nov, FIT) == Z.okna_so_stenoj_novogo([okno], [], sdvig, fit2)
    koroche = copy.deepcopy(nov)
    koroche['levels'][0]['walls'][0].update({'from': [200, 0], 'to': [400, 0]})        # стена начинается в 200 см: окно в 100 см стоит на её продолжении, до конца отрезка 100 см
    assert Z.okna_so_stenoj_novogo([okno], [], koroche, FIT)[0] == [] and len(Z.okna_so_stenoj_novogo([okno], [], nov, FIT)[0]) == 1


def test_obshchie_podpisi_s_raskhodom():
    """две комнаты по 4,0 у старого и одна у нового — общая одна; ±0,01; лоджии исключены заранее."""
    star, nov = kvartira(), kvartira(area=(4.0, 9.0, 8.0, 7.0))
    assert Z.obshchie_podpisi(star, nov) == [4.0]
    nov2 = copy.deepcopy(star)
    nov2['levels'][0]['rooms'][0]['area'] = 4.005
    assert Z.obshchie_podpisi(star, nov2) == [4.0, 4.0, 4.0, 4.0]
    assert Z.obshchie_podpisi(star, nov2, bez_podpisej=[4.0]) == []
