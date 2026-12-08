"""Таблица комнат /try, ход А (план try-dva-hoda-01, этап 1; владелец TG 1948/1961/1965/1980/1984/1987/1997/2000; советник — ответы 87, 88).
Длина = большее, ширина = меньшее; число листа идёт как прочитано; OCR — только подсветка `ne_v_ocr` (TG 1997) с поворотами, арифметикой-свидетелем
и флагом нечёткого листа; жёлтое «расхождение» — одна формула на площадь и стороны; «Помещение N»; приоритет руками > текст > план > объявление >
посчитано; переспросы строкой; разбор текста моделью проверяется кодом; общая площадь — всегда жёлтая. Сети и модели в тесте нет (модель — подделка)."""
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import komnaty_tablica as KT  # noqa: E402
import ocr_stroki as OS  # noqa: E402
import reader_labels6_try as L6  # noqa: E402

RO = {**KT.rules(), 'proverka_ocr': True, 'ocr_povoroty': [0, 90, 270]}   # OCR — подсветка (TG 1997); явно, не из боевых правил: флаг можно менять без падений
RB = {**RO, 'proverka_ocr': False}                                     # без OCR совсем
RJ = {**RO, 'nechyotkij_dolya': 0}                                     # «нечёткий лист» выключен — проверить саму подсветку на маленьких листах


def room(name, area=None, pt=(500, 500), typ='other'):
    return {'name': name, 'area_text': area, 'area_m2': None, 'pt': list(pt), 'type': typ, 'unsure': False}


def dim(text, room_i, d='h', vm=None):
    return {'text': text, 'value_m': vm, 'pt': [100, 100], 'dir': d, 'room': room_i}


def ocr(*texts, pov=0):
    return [[t, 0.95, pov] for t in texts]


# ── стороны, формула, «Помещение N» ──────────────────────────────────────────────────────────────────────────

def test_para_dlina_bolshee_shirina_menshee():
    l5 = {'rooms': [room('Спальня', '14,4')], 'dims': [dim('3,2', 0, 'h', 3.2), dim('4,5', 0, 'h', 4.5)], 'totals': []}
    t = KT.build(l5, ocr('Спальня', '3,2×4,5', '14,4'), R=RO)
    r = t['stroki'][0]
    assert r['para'] is True
    assert (r['dlina']['znach'], r['dlina']['src']) == (4.5, 'plan')
    assert (r['shirina']['znach'], r['shirina']['src']) == (3.2, 'plan')
    assert r['dlina']['zhyoltoe'] is None and r['shirina']['zhyoltoe'] is None
    assert KT.vydumano(t, ocr('Спальня', '3,2×4,5', '14,4')) == []


def test_para_kirillicheskaya_h_i_poryadok_v_stroke():
    O = KT.ocr_chisla(ocr('4,50 х 3,20'), RO)                          # «х» — кириллица, большее первым
    assert (3.2, 4.5) in O['pary']


def test_vopros_chitatelya_nechitaemo():
    l5 = {'rooms': [room('Кухня', '12,?')], 'dims': [], 'totals': []}
    k = KT.build(l5, ocr('Кухня', '12,7'), R=RO)['stroki'][0]['ploshchad']
    assert k['znach'] == '?' and k['zhyoltoe'] == KT.ZH_NECH


def test_18_protiv_17_6_ne_zhyoltoe():
    l5 = {'rooms': [room('Гостиная', '17,6')], 'dims': [], 'totals': []}
    k = KT.build(l5, ocr('Гостиная 17,6'), person_text='гостиная 18 м²', R=RO)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['person']) == (17.6, 'plan', 18.0)
    assert k['zhyoltoe'] is None


def test_12_4_protiv_14_0_chelovek_pobezhdaet_zhyoltoe():
    """Ответ 88 ❓2: текст человека побеждает план, клетка жёлтая «на плане 12,4» (12,4 ↔ 14,0 — не ×3, не 10ⁿ)."""
    l5 = {'rooms': [room('Спальня', '12,4')], 'dims': [], 'totals': []}
    k = KT.build(l5, ocr('Спальня', '12,4'), person_text='спальня 14,0 м²', R=RO)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe'], k['na_plane'], k['s_chem']) == (14.0, 'person', KT.ZH_RASH, '12,4', ['person'])


def test_formula_odna_na_storony_i_ploshchad():
    R = KT.rules()
    assert not KT.rashoditsya(3.48, KT.polshaga(2), 3.5, KT.polshaga(1), R['dopusk_dolya'])       # ответ 87: «3,5» и 3,48
    assert KT.rashoditsya(12.4, KT.polshaga(1), 14.0, KT.polshaga(1), R['dopusk_dolya'])
    assert not KT.rashoditsya(17.6, KT.polshaga(1), 18.0, KT.polshaga(0), R['dopusk_dolya'])
    l5 = {'rooms': [room('Спальня')], 'dims': [dim('3,2', 0, 'h', 3.2), dim('4,5', 0, 'v', 4.5)], 'totals': []}
    r = KT.build(l5, ocr('3,2', '4,5', 'Спальня'), person_text='спальня 5,2 на 3,2 м', R=RO)['stroki'][0]
    assert r['dlina']['zhyoltoe'] == KT.ZH_RASH and r['dlina']['src'] == 'person' and r['shirina']['zhyoltoe'] is None


def test_bezymyannaya_pomeshchenie_n():
    """Образец владельца TG 1965: строки — все комнаты, безымянная — «Помещение N», N по порядку всех комнат."""
    l5 = {'rooms': [room(None, '4,90'), room('Кухня', '9,8'), room('  ', '2,0')], 'dims': [], 'totals': [{'label': 'Общая площадь', 'text': '45,2'}]}
    t = KT.build(l5, ocr('Кухня', '9,8', '4,90', '2,0', 'Общая площадь 45,2'), person_text='помещение 1 7 м²\nкомната 3 5 м²', R=RO)
    assert [r['nazvanie'] for r in t['stroki']] == ['Помещение 1', 'Кухня', 'Помещение 3']
    assert [r['imya_na_liste'] for r in t['stroki']] == [False, True, False]
    assert t['stroki'][0]['ploshchad']['znach'] == 4.9 and t['stroki'][0]['ploshchad']['person'] is None   # «Помещение N» — с текстом кодом не сводим
    assert (t['obshchaya']['ploshchad']['znach'], t['obshchaya']['ploshchad']['src']) == (45.2, 'plan')
    assert t['zagolovok'][0] == 'Вот что удалось найти на плане.' and t['stolbcy'] == ['Комната', 'Длина', 'Ширина', 'Площадь']


def test_tekst_cheloveka_src_person():
    l5 = {'rooms': [room('Кухня')], 'dims': [], 'totals': []}
    k = KT.build(l5, ocr('Кухня'), person_text='кухня 12 м²', R=RO)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe']) == (12.0, 'person', None)        # разобрал код — не толкование модели
    k2 = KT.build(l5, ocr('Кухня'), listing_text='Кухня 8 м2', R=RO)['stroki'][0]['ploshchad']
    assert (k2['znach'], k2['src']) == (8.0, 'listing')


def test_poschitannaya_calc_bez_zhyoltogo():
    l5 = {'rooms': [room('Спальня')], 'dims': [dim('3,2', 0, 'h', 3.2), dim('4,5', 0, 'h', 4.5)], 'totals': []}
    k = KT.build(l5, ocr('Спальня 3,2x4,5'), person_text='спальня 20 м²', R=RO)['stroki'][0]['ploshchad']
    assert k['src'] == 'person'
    k = KT.build(l5, ocr('Спальня 3,2x4,5'), R=RO)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe']) == (14.4, 'calc', None)
    k = KT.build({**l5, 'rooms': [room('Спальня', '13,1')]}, ocr('Спальня 3,2x4,5', '13,1'), R=RO)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['calc']) == (13.1, 'plan', 14.4)      # «посчитано» в сверку двух источников не идёт и число не меняет,
    assert k['zhyoltoe'] == KT.ZH_DSH                                     # но 3,2 × 4,5 листа ≠ 13,1 листа — строка «проверьте» (TG 2352)


def test_net_nigde_i_storony_bez_pary():
    l5 = {'rooms': [room('Холл', '7,5')], 'dims': [dim('2,1', 0, 'h', 2.1), {**dim('1,9', 0, 'h', 1.9), 'pt': [700, 800]}, dim('3,0', 0, 'v', 3.0)],
          'totals': []}                                                                         # 2,1 и 1,9 далеко друг от друга — не «a×b»
    r = KT.build(l5, ocr('Холл', '7,5', '2,1', '1,9', '3,0'), R=RO)['stroki'][0]
    assert r['dlina']['zhyoltoe'] == KT.ZH_NET and r['shirina']['zhyoltoe'] == KT.ZH_NET
    k = KT.build(l5, ocr('Холл'), R=RO)['obshchaya']['ploshchad']
    assert k['znach'] is None and k['zhyoltoe'] == KT.ZH_NET                                  # нет общей — «нет нигде»


def test_storona_vopros_obe_vopros():
    l5 = {'rooms': [room('Кухня')], 'dims': [dim('3,?', 0, 'h'), dim('2,8', 0, 'v', 2.8)], 'totals': []}
    r = KT.build(l5, ocr('Кухня', '2,8'), R=RO)['stroki'][0]
    assert r['dlina']['znach'] == '?' and r['shirina']['znach'] == '?'
    assert r['ploshchad']['src'] is None and r['ploshchad']['zhyoltoe'] == KT.ZH_NET


def test_mm_v_metry_i_ocr_po_tekstu():
    l5 = {'rooms': [room('Комната')], 'dims': [dim('3200', 0, 'h', 3.2), dim('4100', 0, 'v', 4.1)], 'totals': []}
    r = KT.build(l5, ocr('3200', '4100', 'Комната'), R=RO)['stroki'][0]
    assert (r['dlina']['znach'], r['shirina']['znach']) == (4.1, 3.2)
    assert r['dlina']['plan']['polshaga'] == pytest.approx(0.0005)
    assert r['dlina']['zhyoltoe'] is None                                                      # 4100 в OCR — подсветки нет


# ── OCR — только подсветка (ДОП 4) ───────────────────────────────────────────────────────────────────────────

def test_ocr_tolko_podsvetka_znachenie_ne_menyaet():
    """TG 1997: число листа, которого нет в OCR, остаётся числом листа и жёлтое ne_v_ocr (не «?», не стирается); OCR нет — подсветки нет."""
    l5 = {'rooms': [room('Кухня', '9,8')], 'dims': [], 'totals': []}
    for lines in ([], ocr('Кухня', '9,6')):
        k = KT.build(l5, lines, R=RJ)['stroki'][0]['ploshchad']
        assert (k['znach'], k['src'], k['zhyoltoe']) == (9.8, 'plan', KT.ZH_NE_V_OCR) and k['plan']['tekst'] == '9,8'
    k = KT.build(l5, None, R=RJ)['stroki'][0]['ploshchad']
    assert (k['znach'], k['zhyoltoe'], k['plan']['v_ocr']) == (9.8, None, None)
    k = KT.build(l5, ocr('Кухня', '9,8'), R=RJ)['stroki'][0]['ploshchad']
    assert k['zhyoltoe'] is None
    t = KT.build(l5, ocr('Кухня'), R=RJ)
    assert t['schet']['plan_ne_v_ocr'] == 1 and t['schet'][KT.ZH_NE_V_OCR] == 1 and t['schet']['plan'] == 1
    k = KT.build(l5, ocr('Кухня'), person_text='кухня 9,8 м²', R=RJ)['stroki'][0]['ploshchad']
    assert k['zhyoltoe'] is None                                                              # то же число у человека — подтверждено


def test_ocr_tolko_cifry_ne_zaschityvaetsya():
    l5 = {'rooms': [room('Кухня', '4,54')], 'dims': [], 'totals': []}
    t = KT.build(l5, ocr('Кухня', '454'), R=RJ)
    k = t['stroki'][0]['ploshchad']
    assert (k['znach'], k['zhyoltoe'], k['plan']['tolko_cifry']) == (4.54, KT.ZH_NE_V_OCR, True)
    assert t['schet']['plan_tolko_cifry'] == 1


def test_ocr_povorot_nahodit_bokovuyu_podpis():
    """ДОП 4 (а): число нашёл только лист, повёрнутый на 90°, — засчитано, отмечено `povorot`; счёт «без поворота» отдельно."""
    l5 = {'rooms': [room('Кухня', '9,8')], 'dims': [dim('3,97', 0, 'v', 3.97), dim('2,5', 0, 'h', 2.5)], 'totals': []}
    lines = ocr('Кухня', '9,8', '2,5') + ocr('3,97', pov=90)
    t = KT.build(l5, lines, R=RJ)
    d = t['stroki'][0]['dlina']
    assert (d['znach'], d['zhyoltoe'], d['plan']['v_ocr'], d['plan']['povorot']) == (3.97, None, True, True)
    assert t['schet']['plan_povorot'] == 1 and t['ocr']['chisel'] == 3 and t['ocr']['chisel_bez_povorota'] == 2
    t0 = KT.build(l5, [x for x in lines if x[2] == 0], R={**RJ, 'svidetel_arifmetika': False})
    assert t0['stroki'][0]['dlina']['zhyoltoe'] == KT.ZH_NE_V_OCR                              # без поворота — жёлтое


def test_nechyotkij_list_flag_vmesto_podsvetki():
    """ДОП 4 (б): OCR нашёл меньше доли nechyotkij_dolya чисел листа — ne_v_ocr не красится, флаг листа и строка над таблицей."""
    R = RO                                                                                    # явные правила с OCR (боевой proverka_ocr выключен 30.11, TG 2516; урок 1140)
    l5 = {'rooms': [room('Кухня', '9,8'), room('Спальня', '12,1'), room('Коридор', '5,3')], 'dims': [], 'totals': [{'label': 'Общая', 'text': '40,2'}]}
    t = KT.build(l5, ocr('Кухня', '9,8'), R=R)                                                # 1 из 4 найдено — нечёткий
    assert t['nechyotkij'] is True and t['nad_tablicey'] == R['nechyotkij_tekst'] == 'План нечёткий — проверьте цифры'
    assert all(r['ploshchad']['zhyoltoe'] is None for r in t['stroki']) and t['ocr']['dolya'] == 0.25
    t = KT.build(l5, ocr('Кухня', '9,8', '12,1', '5,3'), R=R)                                 # 3 из 4 — чёткий, общая подсвечена (и всегда жёлтая)
    assert t['nechyotkij'] is False and t['nad_tablicey'] is None
    t = KT.build({**l5, 'rooms': l5['rooms'][:1], 'totals': []}, ocr('Кухня'), R=R)          # чисел меньше nechyotkij_min_chisel — не судим
    assert t['nechyotkij'] is False and t['stroki'][0]['ploshchad']['zhyoltoe'] == KT.ZH_NE_V_OCR


def test_arifmetika_svidetel_storony_i_summa():
    """ДОП 4 (в), TG 2000: длина × ширина = площадь строки / сумма площадей = общая — число, не найденное OCR, не красится,
    если в равенстве есть другое число, найденное OCR; три нечитаемых, сошедшихся между собой, — красятся (могла досчитать модель)."""
    l5 = {'rooms': [room('Спальня', '14,4')], 'dims': [dim('3,2', 0, 'h', 3.2), dim('4,5', 0, 'v', 4.5)], 'totals': []}
    r = KT.build(l5, ocr('Спальня', '14,4'), R=RJ)['stroki'][0]
    assert r['dlina']['zhyoltoe'] is None and r['shirina']['zhyoltoe'] is None and r['dlina']['svidetel'] is True
    r = KT.build(l5, ocr('Спальня'), R=RJ)['stroki'][0]
    assert r['dlina']['zhyoltoe'] == KT.ZH_NE_V_OCR and r['ploshchad']['zhyoltoe'] == KT.ZH_NE_V_OCR
    r = KT.build({**l5, 'rooms': [room('Спальня', '16,0')]}, ocr('Спальня', '16,0'), R=RJ)['stroki'][0]
    assert r['dlina']['zhyoltoe'] == KT.ZH_NE_V_OCR                                           # 3,2×4,5 ≠ 16 — не свидетель
    s = {'rooms': [room('Комната', '10,0'), room('Кухня', '5,0'), room('Балкон', '2,0', typ='balcony')], 'dims': [],
         'totals': [{'label': 'Общая площадь', 'text': '15,0'}]}
    t = KT.build(s, ocr('Комната', '10,0', 'Общая площадь 15,0', 'Балкон 2,0'), R=RJ)          # 10 + 5 = 15 без балкона
    assert t['stroki'][1]['ploshchad']['zhyoltoe'] is None and t['stroki'][1]['ploshchad']['svidetel'] is True
    assert t['schet']['plan_svidetel'] == 1
    t = KT.build(s, ocr('Комната', '10,0', 'Общая площадь 15,0', 'Балкон 2,0'), R={**RJ, 'svidetel_arifmetika': False})
    assert t['stroki'][1]['ploshchad']['zhyoltoe'] == KT.ZH_NE_V_OCR
    # контроль подмены: 5,37 вместо 5,0 — в 5 % от общей тонет, но свидетель сходится только до округления цифр → жёлтое
    s2 = {**s, 'rooms': [room('Комната', '10,0'), room('Кухня', '5,37'), s['rooms'][2]]}
    t = KT.build(s2, ocr('Комната', '10,0', 'Общая площадь 15,0', 'Балкон 2,0'), R=RJ)
    assert t['stroki'][1]['ploshchad']['zhyoltoe'] == KT.ZH_NE_V_OCR and t['stroki'][1]['ploshchad']['svidetel'] is False
    assert KT.rules()['svidetel_dopusk_dolya'] == 0


# ── общая площадь, приоритет, переспросы (ДОП 3) ────────────────────────────────────────────────────────────

def test_obshchaya_vsegda_zhyoltaya():
    """TG 1984: строка «Общая площадь (без балкона и лоджии)» — всегда, всегда жёлтая (даже подтверждённая)."""
    l5 = {'rooms': [room('Кухня', '9,8')], 'dims': [], 'totals': [{'label': 'Общая площадь', 'text': '40,2'}]}
    t = KT.build(l5, ocr('Кухня 9,8', 'Общая площадь 40,2'), person_text='общая площадь 40,2 м²', R=RO)
    o = t['obshchaya']
    assert o['nazvanie'] == 'Общая площадь (без балкона и лоджии)' and o['ploshchad']['znach'] == 40.2 and o['ploshchad']['zhyoltoe'] == KT.ZH_OBSH
    assert KT.build({'rooms': [], 'dims': [], 'totals': []}, None)['obshchaya']['ploshchad']['zhyoltoe'] == KT.ZH_NET


def pp(*komnaty, obshchaya=None, zhilaya=None):
    return {'komnaty': list(komnaty), 'obshchaya': obshchaya, 'zhilaya': zhilaya}


def it(ssylka, ploshchad=None, citata='', primerno=False, stroki=(), nazvanie='', dlina=None, shirina=None):
    return {'ssylka': ssylka, 'stroki': list(stroki), 'nazvanie': nazvanie, 'ploshchad': ploshchad, 'dlina': dlina, 'shirina': shirina,
            'primerno': primerno, 'citata': citata}


def test_prioritet_ruki_tekst_plan_calc():
    """Ответ 88 ❓2: руками > текст > план > посчитано; победа текста — жёлтое с «на плане X» и цитатой; руками — не жёлтое, журнал в komnaty.json."""
    l5 = {'rooms': [room(None, '17,3'), room(None, '12,2')], 'dims': [], 'totals': []}
    p = pp(it(1, '15.3', 'Зал квадратный 15.3 кв.м.'), it(2, '12,2', 'Спальня 12,2'))
    t = KT.build(l5, ocr('17,3', '12,2'), person_parsed=p, R=RO)
    z, s = t['stroki'][0]['ploshchad'], t['stroki'][1]['ploshchad']
    assert (z['znach'], z['src'], z['zhyoltoe'], z['na_plane'], z['citata']) == (15.3, 'person', KT.ZH_RASH, '17,3', 'Зал квадратный 15.3 кв.м.')
    assert (s['znach'], s['src'], s['zhyoltoe']) == (12.2, 'plan', None)
    ed = [{'stroka': 0, 'pole': 'ploshchad', 'bylo': 15.3, 'stalo': 16.0, 'vremya': '2026-11-29T12:00:00'},
          {'stroka': 0, 'pole': 'ploshchad', 'bylo': 16.0, 'stalo': 17.0, 'vremya': '2026-11-29T12:05:00'}]
    t = KT.build(l5, ocr('17,3', '12,2'), person_parsed=p, edits=list(reversed(ed)), R=RO)
    z = t['stroki'][0]['ploshchad']
    assert (z['znach'], z['src'], z['zhyoltoe'], z['na_plane']) == (17.0, 'ruki', None, '17,3')   # последняя по времени
    assert len(t['pravki']) == 2 and {'bylo', 'stalo', 'vremya', 'stroka', 'pole'} <= set(t['pravki'][0])
    t = KT.build(l5, ocr('17,3', '12,2'), edits=[{'stroka': 'obshchaya', 'pole': 'ploshchad', 'bylo': None, 'stalo': 31.0, 'vremya': 't'}], R=RO)
    assert (t['obshchaya']['ploshchad']['src'], t['obshchaya']['ploshchad']['zhyoltoe']) == ('ruki', KT.ZH_OBSH)  # общая — жёлтая всегда


def test_tekst_modeli_bez_plana_zhyoltyy_s_citatoy_i_primerno():
    l5 = {'rooms': [room(None), room(None, '19,80')], 'dims': [], 'totals': []}
    p = pp(it(1, '5', 'Кухня — 5 м²'), it(2, '20', 'кухня-гостиная почти 20 кв.м', primerno=True))
    t = KT.build(l5, ocr('19,80'), person_parsed=p, R=RO)
    a, b = t['stroki'][0]['ploshchad'], t['stroki'][1]['ploshchad']
    assert (a['znach'], a['src'], a['zhyoltoe'], a['citata']) == (5.0, 'person', KT.ZH_TEKST, 'Кухня — 5 м²')
    assert (b['znach'], b['src'], b['zhyoltoe']) == (19.8, 'plan', None)                        # «почти 20» точное число листа не перезаписывает


def test_perespros_razy_i_x10():
    R = KT.rules()
    assert KT.pereprosit(14.5, 145, R) and KT.pereprosit(3.45, 3450, R) and KT.pereprosit(10, 31, R)
    assert not KT.pereprosit(14.5, 14.0, R) and not KT.pereprosit(12.4, 14.0, R) and not KT.pereprosit(10, 25, R)
    l5 = {'rooms': [room('Кухня', '14,5')], 'dims': [], 'totals': []}
    t = KT.build(l5, ocr('Кухня 14,5'), person_text='кухня 145 м²', R=RO)
    k = t['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe'], k['perespros']) == (14.5, 'plan', KT.ZH_PERESPROS, 145.0)     # опечатка ×10 не побеждает
    assert [p['tekst'] for p in t['pereprosy']] == ['Кухня: вы имели в виду 14,5?']


def test_perespros_summa_bolshe_obshchey():
    l5 = {'rooms': [room('Комната', '30,0'), room('Кухня', '15,0'), room('Лоджия', '6,0', typ='loggia')], 'dims': [],
          'totals': [{'label': 'Общая площадь', 'text': '40,0'}]}
    t = KT.build(l5, ocr('30,0', '15,0', '6,0', 'Общая площадь 40,0'), R=RO)
    assert [p['vid'] for p in t['pereprosy']] == ['summa'] and t['pereprosy'][0]['summa'] == 45.0            # лоджия не в сумме
    assert t['pereprosy'][0]['tekst'] == 'Общая 40 меньше суммы комнат 45 — проверьте'
    ok = {**l5, 'totals': [{'label': 'Общая площадь', 'text': '45,0'}]}
    assert KT.build(ok, ocr('30,0', '15,0', '6,0', 'Общая площадь 45,0'), R=RO)['pereprosy'] == []


def test_neskolko_ne_perezapisyvaet_i_sverka_summy():
    l5 = {'rooms': [room('Спальня', '14,54'), room('Гардеробная', '7,21')], 'dims': [], 'totals': []}
    p = pp(it('neskolko', '21,75', 'мастер-спальня общей площадью – 21,75 кв.м', stroki=[1, 2]))
    t = KT.build(l5, ocr('14,54', '7,21'), person_parsed=p, R=RO)
    assert [r['ploshchad']['znach'] for r in t['stroki']] == [14.54, 7.21] and all(r['ploshchad']['person'] is None for r in t['stroki'])
    q = t['pereprosy'][0]
    assert (q['vid'], q['summa_strok'], q['shoditsya'], q['tekst']) == ('neskolko', 21.75, True, '21,75 — это Спальня и Гардеробная вместе?')


def test_obshchaya_s_balkonom_ne_beryotsya_zhilaya_otdelno():
    l5 = {'rooms': [room('Комната', '14,1')], 'dims': [], 'totals': []}
    p = pp(obshchaya={'znach': '35,3', 's_balkonom': True, 'primerno': False, 'citata': '35,3 м² (с балконом)'},
           zhilaya={'znach': '14,1', 'citata': 'жилая — 14.1'})
    t = KT.build(l5, ocr('14,1'), person_parsed=p, R=RO)
    assert t['obshchaya']['ploshchad']['znach'] is None and t['obshchaya']['zhilaya']['znach'] == 14.1
    assert [q['vid'] for q in t['pereprosy']] == ['s_balkonom'] and 'с балконом' in t['pereprosy'][0]['tekst']
    p['obshchaya']['s_balkonom'] = False
    t = KT.build(l5, ocr('14,1'), person_parsed=p, R=RO)
    assert (t['obshchaya']['ploshchad']['znach'], t['obshchaya']['ploshchad']['src']) == (35.3, 'person')


def test_novaya_stroka_i_ne_ponyal():
    l5 = {'rooms': [room('Кухня', '9,8')], 'dims': [], 'totals': []}
    p = pp(it('novaya', '3,8', 'Лоджия — 3,8 м²', nazvanie='Лоджия'), it('ne_ponyal', '17', 'В гостиной площадью 17 м²'))
    t = KT.build(l5, ocr('9,8'), person_parsed=p, R=RO)
    n = t['stroki'][1]
    assert (n['nazvanie'], n['iz_teksta'], n['ulica'], n['ploshchad']['znach'], n['ploshchad']['zhyoltoe']) == ('Лоджия', True, True, 3.8, KT.ZH_TEKST)
    assert [q['vid'] for q in t['pereprosy']] == ['ne_ponyal'] and '17 м²' in t['pereprosy'][0]['tekst']


# ── T-try-E8 (В): имена строк — тот же источник, что у плана (`etazhi/neutral_names.table_name`) ─────────────────

def test_imena_strok_kak_v_plane_odnim_istochnikom():
    """Голые номера листа («2», «4», «2а») → «Комната N» (номер листа сохраняется), английское — перевод, русское и безымянная — как были. Источник один:
    `neutral_names.table_name`, своей копии правил в таблице нет; модуль не кладётся в sys.modules['neutral_names'] (сторож сверяет его со снимком)."""
    sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
    try:
        import neutral_names as NN                                          # noqa: E402 — только чтобы сверить ответ с единственным источником
    finally:
        sys.path.pop(0)
    sys.modules.pop('neutral_names', None)                                  # тест не оставляет модуль в процессе
    names = ['2', '4', '2а', 'Hall', '5 (room)', 'Кухня', 'Спальня 2', None]
    l5 = {'rooms': [room(n, '10,0') for n in names], 'dims': [], 'totals': []}
    t = KT.build(l5, ocr('Кухня', '10,0'), R=RO)
    assert [r['nazvanie'] for r in t['stroki']] == ['Комната 2', 'Комната 4', 'Комната 2а', 'Прихожая', 'Комната 5', 'Кухня', 'Спальня 2', 'Помещение 8']
    assert [r['nazvanie'] for r in t['stroki']][:5] == [NN.table_name(n) for n in names[:5]]
    assert 'neutral_names' not in sys.modules
    assert [r['imya_na_liste'] for r in t['stroki']] == [True] * 7 + [False]                # «есть ли имя на листе» не меняется
    assert t['stroki'][0]['imya_v_ocr'] is True and t['stroki'][3]['imya_v_ocr'] is not None   # слова «комната» в OCR искать не надо — они наши
    assert [s['nazvanie'] for s in KT.spisok_strok(l5)][:3] == ['Комната 2', 'Комната 4', 'Комната 2а']       # и модель разбора видит те же имена


def test_golyj_nomer_i_vid_chitatelya_imya_po_vidu():
    """Приёмка менеджера 29.11: балкон «2а» не «Комната 2а» («Комната» = жилая). Голый номер + вид читателя балкон/лоджия/терраса/санузел/туалет/кухня →
    имя вида из словаря neutral_names + номер; жилые виды читателя (гостиная, спальня…) — только догадка: «Комната N»."""
    spec = [('2а', 'balcony'), ('3', 'loggia'), ('4', 'terrace'), ('5', 'bathroom'), ('6', 'wc'), ('7', 'kitchen'), ('8', 'bedroom'), ('9', 'living'), ('10', 'other'), ('11', None)]
    l5 = {'rooms': [room(n, '5,0', typ=t) for n, t in spec], 'dims': [], 'totals': []}
    t = KT.build(l5, ocr('5,0'), R=RO)
    # T-20261202-10 ч.3 (владелец 9000010/9000012: «нельзя называть балконом помещение, если оно не огорожено стеной»): балкон/лоджия/терраса ПО ВИДУ без слова и без двух площадей — «Помещение N»
    assert [r['nazvanie'] for r in t['stroki']] == ['Помещение 2а', 'Помещение 3', 'Помещение 4', 'Санузел 5', 'Туалет 6', 'Кухня 7', 'Комната 8', 'Комната 9', 'Комната 10', 'Комната 11']
    assert [r['ulica'] for r in t['stroki']][:3] == [True, True, True]                      # «на улице» (для сумм таблицы) по типу — как было: строка остаётся «уличной»
    assert not any(r['nazvanie'].startswith('Комната') for r in t['stroki'][:6])           # у видов улица…кухня слова «Комната» нет (жилая)
    l5 = {'rooms': [room('c/y', '3,0', typ='bathroom'), room('c/y', '3,0', typ='other')], 'dims': [], 'totals': []}      # «с/у» латиницей (живые листы krasnodar/omsk)
    assert [r['nazvanie'] for r in KT.build(l5, ocr('3,0'), R=RO)['stroki']] == ['Санузел', 'Санузел']     # T-v98-kod-d (TG 2288): «с/у» = санузел при любом виде читателя


def test_podpisi_rf_v_tablice():
    """T-v98-kod-d (владелец TG 2288): словарь подписей РФ-планов в строках таблицы — тот же `neutral_names.rf_label`, что у плана:
    «С/У», «S/U», «C/У» → Санузел; «1ж», «2 ж» → «Комната 1/2» (жилая, номер листа); римские → «Помещение III», с видом читателя — имя вида."""
    spec = [('С/У', None), ('S/U', None), ('C/У', 'wc'), ('1ж', None), ('2 ж', 'living'), ('III', None), ('IV', 'wc'), ('Кухня', 'kitchen')]
    l5 = {'rooms': [room(n, '5,0', typ=t) for n, t in spec], 'dims': [], 'totals': []}
    assert [r['nazvanie'] for r in KT.build(l5, ocr('5,0'), R=RO)['stroki']] == ['Санузел', 'Санузел', 'Санузел', 'Комната 1', 'Комната 2', 'Помещение III',
                                                                               'Туалет IV', 'Кухня']


def test_kuhnya_po_vidu_chitatelya_nahoditsya_slovami_cheloveka():
    """Читатель дал строке «3» вид «кухня» → имя «Кухня 3», и «кухня 11 м2» сопоставляется со строкой кодом (раньше голый «3» слово «кухня» не находил)."""
    l5 = {'rooms': [room('1', '16,5'), room('2', '15,8'), room('3', '10,7', typ='kitchen')], 'dims': [], 'totals': []}
    t = KT.build(l5, ocr('10,7'), person_text='кухня 11 м2', R=RO)
    assert [r['nazvanie'] for r in t['stroki']] == ['Комната 1', 'Комната 2', 'Кухня 3']
    k = t['stroki'][2]['ploshchad']
    assert k['person'] == 11.0 and k['citata'] == 'кухня 11 м2' and t['pereprosy'] == []


# ── T-try-E8 (Г): «кухня 11 м²» ↔ единственная комната с такой площадью (±10 %) ───────────────────────────────

def _kuhnya_11(rooms, ssylka='ne_ponyal'):
    l5 = {'rooms': rooms, 'dims': [], 'totals': []}
    p = pp(it(ssylka, '11', 'кухня 11 м2', nazvanie='кухня'))
    return KT.build(l5, ocr('10,7', '4,0', '17,0'), person_text='кухня 11 м2', person_parsed=p, R=RO)


def test_kuhnya_11_edinstvennaya_komnata_v_dopuske():
    """Живой случай msk-14882126: на листе «2», «4», «6»…, человек написал «кухня 11 м2», комната 10,7 м² — одна → строка «Кухня», не «Не поняли»."""
    t = _kuhnya_11([room('2', '10,7'), room('4', '4,0'), room('6', '17,0')])
    assert [r['nazvanie'] for r in t['stroki']] == ['Кухня', 'Комната 4', 'Комната 6']
    r = t['stroki'][0]
    assert r['imya_iz_slov'] is True and [x['imya_iz_slov'] for x in t['stroki'][1:]] == [False, False]
    assert r['ploshchad']['znach'] == 10.7 and r['ploshchad']['person'] == 11.0 and r['ploshchad']['citata'] == 'кухня 11 м2' and r['ploshchad']['zhyoltoe'] is None
    assert t['pereprosy'] == [] and len(t['stroki']) == 3                                  # ни «Не поняли», ни лишней строки
    t2 = _kuhnya_11([room('2', '10,7'), room('4', '4,0'), room('6', '17,0')], ssylka='novaya')
    assert [r['nazvanie'] for r in t2['stroki']] == ['Кухня', 'Комната 4', 'Комната 6'] and t2['pereprosy'] == []     # «новая» — то же


def test_kuhnya_11_dve_komnaty_v_dopuske_sprashivaem():
    t = _kuhnya_11([room('2', '10,7'), room('4', '11,6'), room('6', '17,0')])             # 10,7 и 11,6 — обе в ±10 % от 11
    assert [r['nazvanie'] for r in t['stroki']] == ['Комната 2', 'Комната 4', 'Комната 6']
    assert [q['vid'] for q in t['pereprosy']] == ['ne_ponyal'] and '11 м2' in t['pereprosy'][0]['tekst']
    assert t['stroki'][0]['ploshchad']['person'] is None and t['stroki'][1]['ploshchad']['person'] is None         # цифра никому не приписана


def test_kuhnya_11_nikakaya_ne_podhodit_ili_vid_drugoj():
    t = _kuhnya_11([room('2', '14,0'), room('4', '4,0'), room('6', '17,0')])             # 14 — вне ±10 % от 11
    assert [q['vid'] for q in t['pereprosy']] == ['ne_ponyal'] and t['stroki'][0]['nazvanie'] == 'Комната 2'
    t = _kuhnya_11([room('Спальня', '10,7'), room('4', '4,0'), room('6', '17,0')])        # единственная, но уже «Спальня» — не переименовываем
    assert [q['vid'] for q in t['pereprosy']] == ['ne_ponyal'] and t['stroki'][0]['nazvanie'] == 'Спальня'
    t = _kuhnya_11([room('2', '10,7'), room('Кухня', '10,9'), room('6', '17,0')])         # «Кухня» уже есть на листе и сама подходит — вторую не выдумываем
    assert [r['nazvanie'] for r in t['stroki']] == ['Комната 2', 'Кухня', 'Комната 6'] and not any(r['imya_iz_slov'] for r in t['stroki'])


# ── разбор текста моделью: проверка кодом, вызов, трейс ─────────────────────────────────────────────────────

def test_proverit_razbor_vydumka_ne_prohodit():
    text = 'Продаётся квартира 47,2 м². Комната – 14,40, Кухня – 8,05. Телевизор 75" в зале. Потолки 2.7 м'
    o = {'komnaty': [it(1, '14,40', 'Комната – 14,40'), it(2, '8,05', 'Кухня — 8,05'),                         # тире другое — то же
                     it(3, '9,5', 'Комната – 9,5'), it(1, '75', 'Телевизор 75" в зале'.replace('75', '76')), it(9, '8,05', 'Кухня – 8,05'),
                     it('neskolko', '8,05', 'Кухня – 8,05', stroki=[1]), it(2, None, 'Кухня – 8,05')],
         'obshchaya': {'znach': '47,2', 'citata': 'квартира 47,2 м²'}, 'zhilaya': {'znach': '30', 'citata': 'жилая 30'}}
    v = KT.proverit_razbor(o, text, 3)
    assert [(x['ssylka'], x['ploshchad']) for x in v['komnaty']] == [(1, '14,40'), (2, '8,05'), ('ne_ponyal', '8,05'), ('ne_ponyal', '8,05')]
    assert [x['pochemu'] for x in v['otbrosheno']] == ['цитаты нет в тексте', 'цитаты нет в тексте', 'нет числа', 'цитаты нет в тексте']
    assert v['obshchaya']['znach'] == '47,2' and v['zhilaya'] is None
    o2 = {'komnaty': [it(1, '14,4', 'Комната – 14,40')]}                                       # 14,4 = 14,40 по значению
    assert KT.proverit_razbor(o2, text, 3)['komnaty'][0]['ploshchad'] == '14,4'
    o3 = {'komnaty': [it(1, '15', 'Комната – 14,40')]}                                         # числа нет в цитате
    assert KT.proverit_razbor(o3, text, 3)['otbrosheno'][0]['pochemu'].startswith('числа')


def test_razbor_vyzov_trace_i_kod_snachala(tmp_path):
    l5 = {'rooms': [room('Кухня', '9,8'), room(None, '14,1')], 'dims': [dim('3,2', 1, 'h')], 'totals': []}
    assert [s['nazvanie'] for s in KT.spisok_strok(l5)] == ['Кухня', 'Помещение 2'] and KT.spisok_strok(l5)[1]['chisla'] == ['14,1', '3,2']
    assert not KT.nuzhen_razbor('кухня 9,8 м²', l5)                     # код разобрал всё — модель не зовём
    assert not KT.nuzhen_razbor('светлая кухня', l5)
    assert KT.nuzhen_razbor('кухня 9,8 м²\nжилая — 14.1', l5)
    asked = []

    def chat(model, msg, **kw):
        asked.append((model, msg[0]['content'], kw))
        return {'choices': [{'message': {'content': '```json\n{"komnaty":[{"ssylka":2,"ploshchad":"14.1","citata":"жилая — 14.1"}],'
                                                    '"obshchaya":null,"zhilaya":{"znach":"14.1","citata":"жилая — 14.1"}}\n```'},
                             'finish_reason': 'stop'}], 'usage': {'cost': 0.0004}}
    tr = tmp_path / 'trace-try.jsonl'
    res = KT.razbor('кухня 9,8 м²\nжилая — 14.1', l5, chat=chat, trace=tr)
    assert asked[0][0] == KT.rules()['razbor_model'] == 'google/gemini-3.8-flash' and asked[0][2]['temperature'] == 0
    assert KT.RAZBOR_ZADANIE in asked[0][1] and '"Помещение 2"' in asked[0][1] and 'жилая — 14.1' in asked[0][1]
    assert 'image' not in json.dumps(asked[0][1])                                               # картинки модель разбора не видит
    assert res['usd'] == 0.0004 and res['json_ok'] and res['otvet']['zhilaya']['znach'] == '14.1'
    s = json.loads(tr.read_text(encoding='utf-8'))
    assert {'stepName', 'kind', 'provider', 'model', 'promptId', 'promptVersion', 'promptText', 'params', 'inputText', 'outputText', 'status',
            'errorKind', 'errorMessage', 'latencyMs', 'costUsd', 'startedAt', 'finishedAt'} <= set(s)
    assert (s['stepName'], s['status'], s['costUsd'], s['promptText']) == ('try_razbor_teksta', 'ok', 0.0004, KT.RAZBOR_ZADANIE)
    for k in ('startedAt', 'finishedAt'):                                                       # UTC с поясом (директор 29.11)
        assert re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z', s[k]), s[k]
    assert KT.utc_iso(0) == '1970-01-01T00:00:00.000Z'

    def boom(model, msg, **kw):
        raise TimeoutError('шлюз молчит')
    with pytest.raises(TimeoutError):
        KT.razbor('жилая 14', l5, chat=boom, trace=tr)
    assert json.loads(tr.read_text(encoding='utf-8').splitlines()[-1])['status'] == 'error'


# ── правила, OCR-кэш, читатель, шаг /try ───────────────────────────────────────────────────────────────────

def test_pravila_s_why_i_bez_id_listov():
    R = KT.rules()
    for k in R:
        if not k.startswith('_'):
            assert any(w.startswith('_why') for w in R), k
    for k in ('proverka_ocr', 'ocr_povoroty', 'nechyotkij_dolya', 'svidetel_arifmetika', 'perespros_razy', 'summa_bolshe_obshchey_dolya', 'razbor_model', 'imya_po_ploshchadi_dolya'):
        assert k in R, k
    assert R['imya_po_ploshchadi_dolya'] == 0.1 and 'TG 2176' in R['_why_imya_po_ploshchadi']        # число — из правил, с «откуда»
    assert isinstance(R['proverka_ocr'], bool) and R['ocr_povoroty'] and all(p in (0, 90, 180, 270) for p in R['ocr_povoroty'])   # значения — решение директора
    assert R['sverka_tekst'].strip()                                    # пометка «сверяем с листом» (T-try-bystro-tablica)
    src = (ROOT / 'tools' / 'floorplan' / 'komnaty_tablica.py').read_text(encoding='utf-8')
    assert not re.search(r'\b[a-z]+-\d{6,}\b', src), 'id листа в коде'
    assert re.fullmatch(r'[0-9a-f]{12}', KT.build({}, None)['pravila'])


def test_ocr_kesh_po_sha_i_povorotam(tmp_path):
    ws = tmp_path / 'ws'
    ws.mkdir()
    (ws / 'words_rules.json').write_text('{"a": 1}', encoding='utf-8')
    sheet = tmp_path / 'list.png'
    sheet.write_bytes(b'png-1')
    cache = tmp_path / 'c.json'
    assert OS.cache_get(cache, sheet, ws) is None
    OS.cache_put(cache, sheet, ws, [['Кухня 9,8', 0.9]])                                       # старый вид записи: без поворотов = 0°
    assert OS.cache_get(cache, sheet, ws) == [['Кухня 9,8', 0.9, 0]]
    assert OS.cache_get(cache, sheet, ws, [0, 90]) is None                                     # поворотов в кэше нет — промах
    assert KT.ocr_stroki(sheet, cache, ws, py='/nonexistent/python', povoroty=[0]) == [['Кухня 9,8', 0.9, 0]]
    OS.cache_put(cache, sheet, ws, [['Кухня 9,8', 0.9, 0], ['3,97', 0.8, 90]], [0, 90, 270])
    assert OS.cache_get(cache, sheet, ws, [0]) == [['Кухня 9,8', 0.9, 0]]
    assert KT.ocr_stroki(sheet, cache, ws, py='/nonexistent/python') == [['Кухня 9,8', 0.9, 0], ['3,97', 0.8, 90]]   # повороты — из правил
    sheet.write_bytes(b'png-2')
    assert OS.cache_get(cache, sheet, ws) is None
    assert KT.ocr_stroki(sheet, cache, ws, py='/nonexistent/python') is None
    sheet.write_bytes(b'png-1')
    (ws / 'words_rules.json').write_text('{"a": 2}', encoding='utf-8')
    assert OS.cache_get(cache, sheet, ws) is None


def test_labels6_try_zadanie():
    """labels6-try = запреты A8 + задание labels5 слово в слово (labels5 не меняем — урок 1105); сверка со снимком, где он есть (на CI его нет)."""
    import ast
    for frag in ('do not guess', 'exactly as it is printed', 'do not round', "put '?' in its place", 'do not translate', 'is null; never fill it in'):
        assert frag in L6.ZAPRETY_A8, frag
    assert L6.zadanie('labels7-try') == L6.PROVERKA_PLANA + L6.ZAPRETY_A8 + L6.PROMPT_LABELS5 + L6.FORMAT_PLANA and L6.FAIL == 'labels6-try'   # T-try-ne-plan (ответ 97 ❓2)
    assert L6.VERSIYA.startswith('labels9-') and L6.ZAPRETY_A8 + L6.pravila_rf('labels8b').strip() + ' ' + L6.PROMPT_LABELS5 in L6.zadanie('labels8c-try')   # 8b, совет 106 § 2.1
    snap = Path('/home/pakar/remlab-logs/etazhi-walls/voronka/versii/20261128-0400/reader_v2.py')
    if snap.exists():
        tree = ast.parse(snap.read_text(encoding='utf-8'))
        got = [ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and any(getattr(t, 'id', '') == 'PROMPT' for t in n.targets)]
        assert got == [L6.PROMPT_LABELS5]


def test_labels6_try_chitatel_potolok_propusk_i_trace(tmp_path):
    from PIL import Image
    (tmp_path / 'p' / 'a-1').mkdir(parents=True)
    Image.new('RGB', (40, 30), 'white').save(tmp_path / 'p' / 'a-1' / 'plan.png')
    asked = []

    def chat(model, msg, **kw):
        asked.append((model, msg[0]['content'][0]['text'], kw))
        return {'choices': [{'message': {'content': '```json\n{"rooms": [{"name": "Кухня", "area_text": "9,8"}], "dims": [], "totals": []}\n```'},
                             'finish_reason': 'stop'}], 'usage': {'cost': 0.0031}}
    out = tmp_path / 'o'
    p = str(tmp_path / 'p')
    assert L6.main(['--cap', '0.30', '--dry', '--plans', p, '--out', str(out), 'a-1'], chat=chat) == 0 and asked == []
    assert L6.main(['--cap', '0.001', '--plans', p, '--out', str(out), 'a-1'], chat=chat) == 0 and asked == []
    assert L6.main(['--cap', '0.30', '--plans', p, '--out', str(out), 'a-1', 'net-2'], chat=chat) == 0
    assert len(asked) == 1 and asked[0][1] == L6.PROMPT and asked[0][2]['temperature'] == 0 and asked[0][2]['direct_fallback'] is False
    assert json.loads((out / 'a-1' / 'labels6-try.json').read_text(encoding='utf-8'))['rooms'][0]['name'] == 'Кухня'
    assert json.loads((out / 'ledger-labels6-try.jsonl').read_text(encoding='utf-8'))['usd'] == 0.0031
    s = json.loads((out / 'a-1' / 'trace-try.jsonl').read_text(encoding='utf-8'))              # шаг трейсинга (TG 2011)
    assert (s['stepName'], s['kind'], s['status'], s['costUsd'], s['promptText']) == ('try_labels6', 'vision', 'ok', 0.0031, L6.PROMPT)
    assert 'base64' not in s['inputText'] and len(json.loads(s['inputText'])['sha256']) == 64
    assert s['startedAt'].endswith('Z') and s['finishedAt'].endswith('Z') and s['startedAt'] <= s['finishedAt']
    L6.main(['--cap', '0.30', '--plans', p, '--out', str(out), 'a-1'], chat=chat)
    assert len(asked) == 1


def test_shag_try_pishet_komnaty_json(tmp_path, monkeypatch):
    import try_etazhi as te
    sheet = tmp_path / 'sheet.png'
    sheet.write_bytes(b'x')
    ctx = SimpleNamespace(wd=tmp_path, sheet=sheet, listing_text='кухня 12 м²', vdir=tmp_path / 'nosnap', runs_base=None, t={},
                          run=tmp_path / 'run', sid='try-1')
    l5 = {'rooms': [room('Кухня', '11,9'), room(None, '2,0')], 'dims': [], 'totals': []}
    l6 = {'rooms': [room('Кухня', '11,9'), room(None, '2,0'), room('Лоджия', '3,1')], 'dims': [], 'totals': []}
    monkeypatch.setattr(KT, 'rules', lambda path=None: dict(RO))       # явные правила: OCR включён
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: ocr('Кухня 11,9', '2,0', '3,1'))
    tab = te.komnaty_step(ctx, l5, lambda c: l6, lambda c, l: None)
    got = json.loads((tmp_path / 'komnaty.json').read_text(encoding='utf-8'))
    assert got == tab and got['chitatel'] == 'labels6-try' and [r['nazvanie'] for r in got['stroki']] == ['Кухня', 'Помещение 2', 'Лоджия']
    assert got['stroki'][0]['ploshchad']['src'] == 'plan' and got['stroki'][0]['ploshchad']['person'] == 12.0 and got['ocr']['naideno'] == 3
    tab = te.komnaty_step(ctx, l5, lambda c: None, lambda c, l: None)
    assert tab['chitatel'] == 'labels5' and len(tab['stroki']) == 2
    tab = te.komnaty_step(ctx, l5, lambda c: l6, lambda c, l: 1 / 0)                         # сбой разбора — таблица без него
    assert tab is not None and tab['razbor'] is None
    (tmp_path / 'komnaty-pravki.json').write_text(json.dumps([{'stroka': 1, 'pole': 'ploshchad', 'bylo': 2.0, 'stalo': 2.4, 'vremya': 't'}]), encoding='utf-8')
    tab = te.komnaty_step(ctx, l5, lambda c: l6, lambda c, l: None)
    assert (tab['stroki'][1]['ploshchad']['znach'], tab['stroki'][1]['ploshchad']['src']) == (2.4, 'ruki') and len(tab['pravki']) == 1
    assert te.komnaty_step(ctx, l5, lambda c: 1 / 0) is None


def test_shag_try_razbor_cena_i_trace(tmp_path):
    import try_etazhi as te
    ctx = SimpleNamespace(wd=tmp_path, listing_text='кухня 9,8 м²\nжилая — 14.1', run=tmp_path / 'run', sid='try-1')
    l6 = {'rooms': [room('Кухня', '9,8')], 'dims': [], 'totals': []}

    def chat(model, msg, **kw):
        return {'choices': [{'message': {'content': '{"komnaty":[],"obshchaya":null,"zhilaya":{"znach":"14.1","citata":"жилая — 14.1"}}'},
                             'finish_reason': 'stop'}], 'usage': {'cost': 0.0005}}
    pp_ = te._komnaty_razbor(ctx, l6, chat=chat)
    assert pp_['zhilaya']['znach'] == '14.1' and pp_['model'] == 'google/gemini-3.8-flash'
    assert te.labels6_usd(ctx) == 0.0005                                                       # цена разбора — в costUsd/spent задания
    assert json.loads(te.trace_path(ctx).read_text(encoding='utf-8'))['stepName'] == 'try_razbor_teksta'
    assert json.loads((tmp_path / 'komnaty-razbor.json').read_text(encoding='utf-8'))['usd'] == 0.0005
    ctx.listing_text = 'кухня 9,8 м²'
    assert te._komnaty_razbor(ctx, l6, chat=lambda *a, **k: 1 / 0) is None                    # код разобрал всё — модель не зовём


def test_bez_ocr_chislo_kak_prochitano():
    """proverka_ocr=false (TG 1980): число листа как прочитано, без подсветки; «?» читателя — «нечитаемо»; вне пределов — не берётся."""
    l5 = {'rooms': [room('Кухня', '9,8'), room('Спальня', '12,?'), room('Кладовая', '2300')], 'dims': [], 'totals': []}
    t = KT.build(l5, ocr('Кухня'), R=RB)
    k, q, big = (r['ploshchad'] for r in t['stroki'])
    assert (k['znach'], k['src'], k['zhyoltoe'], k['plan']['v_ocr']) == (9.8, 'plan', None, None)
    assert q['znach'] == '?' and q['zhyoltoe'] == KT.ZH_NECH
    assert big['src'] != 'plan'
    assert t['proverka_ocr'] is False and t['chitatel'] == 'labels6-try'
    assert t['schet']['plan'] == 1 and t['schet']['plan_ne_v_ocr'] == 0


def test_bez_ocr_18_i_12_4_kak_v_brife():
    l5 = {'rooms': [room('Гостиная', '17,6'), room('Спальня', '12,4')], 'dims': [], 'totals': []}
    g, s = (r['ploshchad'] for r in KT.build(l5, None, person_text='гостиная 18 м²\nспальня 14,0 м²')['stroki'])
    assert (g['src'], g['zhyoltoe']) == ('plan', None)
    assert (s['src'], s['zhyoltoe'], s['s_chem']) == ('person', KT.ZH_RASH, ['person'])


def test_para_po_blizosti():
    """Пара «a×b» у читателя — два числа комнаты одного направления рядом (para_blizko); 3,2×4,5 → длина 4,5, ширина 3,2, площадь calc 14,4."""
    near = {'rooms': [room('Спальня')], 'dims': [{**dim('3,2', 0, 'h', 3.2), 'pt': [300, 400]}, {**dim('4,5', 0, 'h', 4.5), 'pt': [340, 402]}], 'totals': []}
    r = KT.build(near, None)['stroki'][0]
    assert r['para'] is True and (r['dlina']['znach'], r['shirina']['znach']) == (4.5, 3.2)
    assert (r['ploshchad']['znach'], r['ploshchad']['src'], r['ploshchad']['zhyoltoe']) == (14.4, 'calc', None)
    far = {**near, 'dims': [{**near['dims'][0], 'pt': [100, 100]}, {**near['dims'][1], 'pt': [800, 900]}]}
    r = KT.build(far, None)['stroki'][0]
    assert r['dlina']['zhyoltoe'] == KT.ZH_NET and r['shirina']['zhyoltoe'] == KT.ZH_NET


def test_para_po_ploshchadi_edinstvennaya():
    """Директор 29.11 (omsk «Помещение 4»): три числа у комнаты, площадь 4.1 → пара 2.82×1.45 (=4,09); две подходящих пары — не угадываем."""
    l5 = {'rooms': [room(None, '4.1 м²')], 'dims': [{**dim('2.82', 0, 'h', 2.82), 'pt': [516, 712]}, {**dim('1.45', 0, 'v', 1.45), 'pt': [430, 750]},
                                                    {**dim('1.22', 0, 'h', 1.22), 'pt': [719, 792]}], 'totals': []}
    r = KT.build(l5, None)['stroki'][0]
    assert (r['dlina']['znach'], r['dlina']['src'], r['shirina']['znach'], r['shirina']['src']) == (2.82, 'plan', 1.45, 'plan')
    assert r['para'] is False and r['ploshchad']['znach'] == 4.1 and r['ploshchad']['zhyoltoe'] is None
    dvoe = {**l5, 'dims': l5['dims'] + [{**dim('2.83', 0, 'v', 2.83), 'pt': [900, 100]}]}
    r = KT.build(dvoe, None)['stroki'][0]
    assert r['dlina']['zhyoltoe'] == KT.ZH_NET and r['shirina']['zhyoltoe'] == KT.ZH_NET
    bez = {**l5, 'rooms': [room(None, '9,0')]}
    assert KT.build(bez, None)['stroki'][0]['dlina']['zhyoltoe'] == KT.ZH_NET
    vyk = {**KT.rules(), 'para_po_ploshchadi': False}
    assert KT.build(l5, None, R=vyk)['stroki'][0]['dlina']['zhyoltoe'] == KT.ZH_NET


def test_obedinyonnaya_ne_s_odinochnoy():
    """Директор 29.11 (krasnodar): «Кухня-гостиная 17,9» листа не сверяется с «Кухня 4 м2» объявления; с «кухня-гостиная 14» — сверяется."""
    l5 = {'rooms': [room('Кухня-гостиная', '17,9 м²', typ='kitchen_living'), room('С/У', '3,2 м²', typ='bathroom')], 'dims': [], 'totals': []}
    k = KT.build(l5, None, listing_text='Кухня 4 м2')['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe'], k['listing']) == (17.9, 'plan', None, None)
    k = KT.build(l5, None, listing_text='Кухня-гостиная 14 м2')['stroki'][0]['ploshchad']
    assert k['zhyoltoe'] == KT.ZH_RASH and k['listing'] == 14.0
    one = {'rooms': [room('Кухня', '9,8', typ='kitchen')], 'dims': [], 'totals': []}
    assert KT.build(one, None, person_text='кухня-гостиная 20 м²')['stroki'][0]['ploshchad']['person'] is None
    assert KT.build(one, None, person_text='кухня 9,8 м²')['stroki'][0]['ploshchad']['person'] == 9.8
    R = KT.rules()
    assert KT.sravnimy('Кухня-столовая', None, 'кухня-столовая 12 м2', R) and not KT.sravnimy('Кухня-столовая', None, 'столовая 6 м2', R)
    assert KT.vidy('Кухня-гостиная') == {'kitchen', 'living'} and KT.vidy('Комната 1') == frozenset()


# ── длина × ширина ≠ площади → вся строка жёлтая (владелец TG 2352, порог proverka_dsh_dolya 3 %) ───────────────────────────────

def _dsh(area, a='4,0', b='3,0', **kw):
    l5 = {'rooms': [room('Спальня', area)], 'dims': [dim(a, 0, 'h'), dim(b, 0, 'v')], 'totals': []}
    return KT.build(l5, None, R=RB, **kw)


def test_dsh_ne_ploshchad_vsya_stroka_zhyoltaya():
    t = _dsh('14,0')                                                    # 4 × 3 = 12 против 14 — 14 %
    r = t['stroki'][0]
    assert r['dsh_ne_ploshchad'] is True
    assert [r[p]['zhyoltoe'] for p in KT.POLYA] == [KT.ZH_DSH] * 3
    assert [r[p]['znach'] for p in KT.POLYA] == [4.0, 3.0, 14.0]        # числа не трогаем — только подсветка
    assert t['schet']['dsh_strok'] == 1 and t['schet'][KT.ZH_DSH] == 3
    e = KT.ekran(t)['rows'][0]['cells']
    why = KT.rules()['zhyoltoe_teksty'][KT.ZH_DSH]
    assert all(e[p]['yellow'] and e[p]['why'] == why for p in KT.POLYA) and len(why) <= 40   # коротко — на телефоне в строку


def test_dsh_porog_3_procenta_a_ne_5():
    assert not _dsh('12,3')['stroki'][0]['dsh_ne_ploshchad']             # −контроль: 12 против 12,3 — 2,4 % < 3 %
    r = _dsh('15,0', '4,5', '3,2')['stroki'][0]                          # 14,4 против 15,0 — 4 %: 5 % «расхождения» пропустил бы, 3 % — нет
    assert r['dsh_ne_ploshchad'] and r['ploshchad']['zhyoltoe'] == KT.ZH_DSH
    assert not KT.rashoditsya(14.4, 0.05, 15.0, 0.05, KT.rules()['dopusk_dolya'])
    assert KT.rules()['proverka_dsh_dolya'] == 0.03 and 'TG 2352' in KT.rules()['_why_proverka_dsh']
    assert KT.rules()['dopusk_dolya'] == 0.05 and KT.rules()['svidetel_dopusk_dolya'] == 0      # другие правила не тронуты


def test_dsh_okruglenie_18_ne_zhyoltoe():
    r = _dsh('18', '4,2', '4,3')['stroki'][0]                            # 18,06 против «18» — округление
    assert not r['dsh_ne_ploshchad'] and all(r[p]['zhyoltoe'] is None for p in KT.POLYA)
    r = _dsh('18', '4,2', '4,5')['stroki'][0]                            # 18,9 против «18» (±0,5) — в пределах полшага печатных цифр
    assert not r['dsh_ne_ploshchad']


def test_dsh_poschitannaya_ne_v_schet_i_vyklyuchatel():
    r = _dsh(None)['stroki'][0]                                          # площади нет — посчитана нами (calc), правило не работает
    assert r['ploshchad']['src'] == 'calc' and not r['dsh_ne_ploshchad']
    l5 = {'rooms': [room('Спальня', '14,0')], 'dims': [dim('4,0', 0, 'h'), dim('3,0', 0, 'v')], 'totals': []}
    assert not KT.build(l5, None, R={**RB, 'proverka_dsh_dolya': None})['stroki'][0]['dsh_ne_ploshchad']


def test_dsh_svoya_prichina_i_ruki_sohranyayutsya():
    t = _dsh('14,0', person_text='спальня 16 м²')                          # площадь — со слов человека (жёлтая «на плане 14,0»), стороны — лист
    r = t['stroki'][0]
    assert r['dsh_ne_ploshchad'] and r['ploshchad']['zhyoltoe'] == KT.ZH_RASH and r['dlina']['zhyoltoe'] == KT.ZH_DSH
    ruki = [{'stroka': 0, 'pole': 'ploshchad', 'bylo': 14.0, 'stalo': 13.0, 'vremya': '2026-11-29T19:00:00Z'}]
    r = _dsh('14,0', edits=ruki)['stroki'][0]                            # человек вписал 13 руками — его клетка не красится, стороны — да
    assert r['dsh_ne_ploshchad'] and r['ploshchad']['zhyoltoe'] is None and r['shirina']['zhyoltoe'] == KT.ZH_DSH
    ruki[0]['stalo'] = 12.0                                              # вписал 12 = 4 × 3 — строка чистая
    assert not _dsh('14,0', edits=ruki)['stroki'][0]['dsh_ne_ploshchad']


# ── объявление с сайта: описание выше листа, характеристики ниже (владелец TG 2357) ──────────────────────────────────────────

def _metka():
    return KT._s_sajta().rules()['slova']['opisanie']


def _sajt(har='', opis=''):
    return har + (('\n' + _metka() + '\n' + opis) if opis else '')


def _kuhnya(area):
    return {'rooms': [room('Кухня', area, typ='kitchen')], 'dims': [], 'totals': []}


def test_opisanie_glavnee_lista():
    t = KT.build(_kuhnya('10'), None, listing_text=_sajt('Кухня 6 м²', 'Кухня 11,2 м²'), R=RB)
    k = t['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe'], k['na_plane'], k['opisanie'], k['listing']) == (11.2, 'opisanie', KT.ZH_RASH, '10', 11.2, 6.0)
    assert KT.ekran(t)['rows'][0]['cells']['ploshchad']['why'] == 'на плане 10 — проверьте'
    assert t['schet']['opisanie'] == 1


def test_harakteristiki_nizhe_lista():
    k = KT.build(_kuhnya('11,2'), None, listing_text=_sajt('Кухня 6 м²'), R=RB)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src']) == (11.2, 'plan') and k['zhyoltoe'] == KT.ZH_RASH     # в клетке лист, характеристики — только сверка
    k = KT.build(_kuhnya('11,2'), None, listing_text=_sajt('Кухня 6 м²', 'Кухня 11,2 м²'), R=RB)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe']) == (11.2, 'plan', None)              # описание подтвердило лист — характеристики не красят


def test_opisanie_minus_kontrol_i_poryadok():
    k = KT.build(_kuhnya('10'), None, listing_text='Кухня 11,2 м²', R=RB)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['opisanie']) == (10.0, 'plan', None)               # −контроль: без метки — характеристики, как было
    k = KT.build(_kuhnya('10'), None, person_text='кухня 9,8 м²', listing_text=_sajt('', 'Кухня 11,2 м²'), R=RB)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe']) == (10.0, 'plan', None)               # слова человека подтвердили лист — описание ниже их
    k = KT.build(_kuhnya('10'), None, listing_text=_sajt('', 'Кухня 33 м²'), R=RB)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe']) == (10.0, 'plan', KT.ZH_RASH)         # ×3 — скорее чужое число: лист остаётся, жёлтое
    k = KT.build(_kuhnya(None), None, listing_text=_sajt('Кухня 6 м²', 'Кухня 11,2 м²'), R=RB)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe']) == (11.2, 'opisanie', KT.ZH_OPISANIE)  # листа нет — описание, жёлтое «из описания»
    ruki = [{'stroka': 0, 'pole': 'ploshchad', 'bylo': 11.2, 'stalo': 9.0, 'vremya': '2026-11-29T19:00:00Z'}]
    k = KT.build(_kuhnya('10'), None, listing_text=_sajt('', 'Кухня 11,2 м²'), edits=ruki, R=RB)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src']) == (9.0, 'ruki')                                     # руки — главнее всего


# ── несколько квартир на листе (T-pravila-98-dobavki, otvet-98б § 5 п.2): поле `apartments` ответа Gemini → строка и поле комментария под таблицей ──

_NET = object()


def _l5_kv(apartments):
    l5 = {'rooms': [room('Кухня', '9,8')], 'dims': [], 'totals': []}
    if apartments is not _NET:
        l5['apartments'] = apartments
    return l5


@pytest.mark.parametrize('val,want', [(2, True), (3, True), (2.0, True), ('2', True), (1, False), (0, False), (-2, False), (None, False),
                                      (True, False), ('много', False), (2.5, False), (_NET, False)])
def test_neskolko_kvartir_pole_apartments(val, want):
    """Есть `apartments` ≥ 2 — таблица помечена, документ экрана несёт `manyApts`; нет поля / 1 / не число / bool — ничего (−контроль: старый ответ)."""
    t = KT.build(_l5_kv(val), None, R=RB)
    assert t['neskolko_kvartir'] is want
    e = KT.ekran(t)
    assert ('manyApts' in e) is want and (not want or e['manyApts'] is True)
    assert t['stroki'][0]['nazvanie'] == 'Кухня' and len(e['rows']) == 1       # таблица и «Далее» не затронуты


def test_neskolko_kvartir_porog_v_pravilah_i_pustaya_tablica():
    assert KT.rules()['neskolko_kvartir_min'] == 2 and KT.rules()['_why_neskolko_kvartir']
    t = KT.build(_l5_kv(3), None, R={**RB, 'neskolko_kvartir_min': 4})        # порог — из правил, не из кода
    assert t['kvartir'] == 3 and t['neskolko_kvartir'] is False and 'manyApts' not in KT.ekran(t)
    assert 'manyApts' not in KT.ekran(None)                                   # таблицы нет — документа-признака тоже
    e = KT.ekran(KT.build({'rooms': [], 'dims': [], 'totals': [], 'apartments': 2}, None, R=RB))
    assert e['manyApts'] is True and e['rows'] == []                          # комнат нет, но квартир несколько — просьба остаётся, «Далее» работает


# ── номера комнат одним источником (T-nomera-komnat, совет 96 ❓2): имя строки Э2 и кружок на листе — из `nomera` таблицы ────────

@pytest.fixture
def imena_staroe(monkeypatch):
    """Имена по-старому (выключатель `imena_bez_nomera` выкл — слово + номер листа побайтно): эти проверки — контроль «выкл = как раньше»;
    правило ВКЛ — `test_imena_bez_nomera.py`."""
    import komnaty_tablica as KT
    monkeypatch.setattr(KT, 'imena_bez_nomera', lambda R=None: False)


@pytest.mark.parametrize('stroka, metka, imya', [
    ({'nazvanie': 'Спальня', 'imya_na_liste': True}, '2', 'Спальня 2'),             # номер после имени (как на листе; тур переводит «Bedroom 2»)
    ({'nazvanie': 'Кухня 1', 'imya_na_liste': True}, '1', 'Кухня 1'),                # номер уже в имени — не дважды
    ({'nazvanie': 'Комната 2а', 'imya_na_liste': True}, '2а', 'Комната 2а'),
    ({'nazvanie': 'Помещение 3', 'imya_na_liste': False}, '5', 'Помещение 5'),        # без имени на листе — наш номер, не порядок строк
    ({'nazvanie': 'Помещение 3', 'imya_na_liste': True}, '5', '5 · Помещение 3'),     # «Помещение 3» напечатано на листе — не наше, не трогаем
    ({'nazvanie': 'Спальня 12', 'imya_na_liste': True}, '1', '1 · Спальня 12'),       # «1» внутри «12» — не номер
    ({'nazvanie': 'Спальня', 'imya_na_liste': True}, None, 'Спальня'),               # номера нет — как раньше
])
def test_imya_s_nomerom(stroka, metka, imya, imena_staroe):
    assert KT.imya_s_nomerom(stroka, {'metka': metka} if metka else None) == imya


def test_ekran_nomera_v_strokah_i_tochki(imena_staroe):
    sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
    import nomera as NM
    l5 = {'rooms': [room('1', '9,0', (200, 200), 'kitchen'), room('Спальня', '12', (600, 200), 'bedroom'), room('', '3', (300, 600))],
          'dims': [], 'totals': []}
    t = KT.build(l5, None, R=RB)
    assert [r['name'] for r in KT.ekran(t)['rows']] == ['Кухня 1', 'Спальня', 'Помещение 3']
    assert all('metka' not in r and 'pt' not in r for r in KT.ekran(t)['rows'])                  # без номеров — экран как прежде
    t['nomera'] = NM.sobrat(t, l5)
    rows = KT.ekran(t)['rows']
    assert [(r['name'], r['metka'], r['pt']) for r in rows] == [
        ('Кухня 1', '1', [200.0, 200.0]), ('Спальня 2', '2', [600.0, 200.0]), ('Помещение 3', '3', [300.0, 600.0])]
    t['nomera']['nomera'][0]['pt'] = [-5, 1200]                                                     # точка за краем листа — к краю сетки (контракт 0–1000)
    assert KT.ekran(t)['rows'][0]['pt'] == [0.0, 1000.0]
