"""Таблица комнат /try, ход А (план try-dva-hoda-01, этап 1а; владелец TG 1948/1961; советник — ответ 87): длина = большее, ширина = меньшее;
величина «с плана» — только если её число есть в OCR листа (иначе «?»); жёлтое «расхождение» — одна формула на площадь и стороны;
безымянная комната — строка «Помещение N» (образец владельца TG 1965); слова человека — `src: person`; посчитанная площадь — `calc` без жёлтого. Сети и модели в тесте нет."""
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


def room(name, area=None, pt=(500, 500), typ='other'):
    return {'name': name, 'area_text': area, 'area_m2': None, 'pt': list(pt), 'type': typ, 'unsure': False}


def dim(text, room_i, d='h', vm=None):
    return {'text': text, 'value_m': vm, 'pt': [100, 100], 'dir': d, 'room': room_i}


def ocr(*texts):
    return [[t, 0.95] for t in texts]


def test_para_dlina_bolshee_shirina_menshee():
    l5 = {'rooms': [room('Спальня', '14,4')], 'dims': [dim('3,2', 0, 'h', 3.2), dim('4,5', 0, 'h', 4.5)], 'totals': []}
    t = KT.build(l5, ocr('Спальня', '3,2×4,5', '14,4'))
    r = t['stroki'][0]
    assert r['para'] is True
    assert (r['dlina']['znach'], r['dlina']['src']) == (4.5, 'plan')
    assert (r['shirina']['znach'], r['shirina']['src']) == (3.2, 'plan')
    assert r['dlina']['zhyoltoe'] is None and r['shirina']['zhyoltoe'] is None
    assert KT.vydumano(t, ocr('Спальня', '3,2×4,5', '14,4')) == []


def test_para_kirillicheskaya_h_i_poryadok_v_stroke():
    O = KT.ocr_chisla(ocr('4,50 х 3,20'), KT.rules())                  # «х» — кириллица, большее первым
    assert (3.2, 4.5) in O['pary']


def test_ploshchad_bez_ocr_vopros():
    l5 = {'rooms': [room('Кухня', '9,8')], 'dims': [], 'totals': []}
    for lines in (None, [], ocr('Кухня', '9,6')):                    # OCR нет / пустой / там другое число
        k = KT.build(l5, lines)['stroki'][0]['ploshchad']
        assert k['znach'] == '?' and k['zhyoltoe'] == KT.ZH_NECH and k['src'] is None
        assert k['plan']['tekst'] == '9,8'
    t = KT.build(l5, None)
    assert t['schet']['plan_ne_v_ocr'] == 1 and t['schet']['plan'] == 0


def test_vopros_chitatelya_nechitaemo():
    l5 = {'rooms': [room('Кухня', '12,?')], 'dims': [], 'totals': []}
    k = KT.build(l5, ocr('Кухня', '12,7'))['stroki'][0]['ploshchad']
    assert k['znach'] == '?' and k['zhyoltoe'] == KT.ZH_NECH


def test_18_protiv_17_6_ne_zhyoltoe():
    l5 = {'rooms': [room('Гостиная', '17,6')], 'dims': [], 'totals': []}
    k = KT.build(l5, ocr('Гостиная 17,6'), person_text='гостиная 18 м²')['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['person']) == (17.6, 'plan', 18.0)
    assert k['zhyoltoe'] is None


def test_12_4_protiv_14_0_zhyoltoe():
    l5 = {'rooms': [room('Спальня', '12,4')], 'dims': [], 'totals': []}
    k = KT.build(l5, ocr('Спальня', '12,4'), person_text='спальня 14,0 м²')['stroki'][0]['ploshchad']
    assert k['src'] == 'plan' and k['zhyoltoe'] == KT.ZH_RASH and k['s_chem'] == ['person']


def test_formula_odna_na_storony_i_ploshchad():
    R = KT.rules()
    assert not KT.rashoditsya(3.48, KT.polshaga(2), 3.5, KT.polshaga(1), R['dopusk_dolya'])       # ответ 87: «3,5» и 3,48
    assert KT.rashoditsya(12.4, KT.polshaga(1), 14.0, KT.polshaga(1), R['dopusk_dolya'])
    assert not KT.rashoditsya(17.6, KT.polshaga(1), 18.0, KT.polshaga(0), R['dopusk_dolya'])
    l5 = {'rooms': [room('Спальня')], 'dims': [dim('3,2', 0, 'h', 3.2), dim('4,5', 0, 'v', 4.5)], 'totals': []}
    r = KT.build(l5, ocr('3,2', '4,5', 'Спальня'), person_text='спальня 5,2 на 3,2 м')['stroki'][0]
    assert r['dlina']['zhyoltoe'] == KT.ZH_RASH and r['shirina']['zhyoltoe'] is None


def test_bezymyannaya_pomeshchenie_n():
    """Образец владельца TG 1965 (заменяет TG 3985): строки — все комнаты, безымянная — «Помещение N», N по порядку всех комнат."""
    l5 = {'rooms': [room(None, '4,90'), room('Кухня', '9,8'), room('  ', '2,0')], 'dims': [], 'totals': [{'label': 'Общая площадь', 'text': '45,2'}]}
    t = KT.build(l5, ocr('Кухня', '9,8', '4,90', '2,0', 'Общая площадь 45,2'), person_text='помещение 1 7 м²\nкомната 3 5 м²')
    assert [r['nazvanie'] for r in t['stroki']] == ['Помещение 1', 'Кухня', 'Помещение 3']
    assert [r['imya_na_liste'] for r in t['stroki']] == [False, True, False]
    assert t['stroki'][0]['ploshchad']['znach'] == 4.9 and t['stroki'][0]['ploshchad']['person'] is None   # «Помещение N» — наше слово, с текстом не сводим
    assert (t['obshchaya']['ploshchad']['znach'], t['obshchaya']['ploshchad']['src']) == (45.2, 'plan')
    assert t['zagolovok'][0] == 'Вот что удалось найти на плане.' and t['stolbcy'] == ['Комната', 'Длина', 'Ширина', 'Площадь']


def test_tekst_cheloveka_src_person():
    l5 = {'rooms': [room('Кухня')], 'dims': [], 'totals': []}
    k = KT.build(l5, ocr('Кухня'), person_text='кухня 12 м²')['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe']) == (12.0, 'person', None)
    k2 = KT.build(l5, ocr('Кухня'), listing_text='Кухня 8 м2')['stroki'][0]['ploshchad']
    assert (k2['znach'], k2['src']) == (8.0, 'listing')


def test_poschitannaya_calc_bez_zhyoltogo():
    l5 = {'rooms': [room('Спальня')], 'dims': [dim('3,2', 0, 'h', 3.2), dim('4,5', 0, 'h', 4.5)], 'totals': []}
    k = KT.build(l5, ocr('Спальня 3,2x4,5'), person_text='спальня 20 м²')['stroki'][0]['ploshchad']
    assert k['src'] == 'person'                                         # человек есть — посчитанное не показываем вместо него
    k = KT.build(l5, ocr('Спальня 3,2x4,5'))['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe']) == (14.4, 'calc', None)
    k = KT.build({**l5, 'rooms': [room('Спальня', '13,1')]}, ocr('Спальня 3,2x4,5', '13,1'))['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe'], k['calc']) == (13.1, 'plan', None, 14.4)      # 13,1 ≠ 14,4, но «посчитано» в сверку не идёт


def test_net_nigde_i_storony_bez_pary():
    l5 = {'rooms': [room('Холл', '4,1')], 'dims': [dim('2,1', 0, 'h', 2.1), dim('1,9', 0, 'h', 1.9), dim('3,0', 0, 'v', 3.0)], 'totals': []}
    r = KT.build(l5, ocr('Холл', '4,1', '2,1', '1,9', '3,0'))['stroki'][0]
    assert r['dlina']['zhyoltoe'] == KT.ZH_NET and r['shirina']['zhyoltoe'] == KT.ZH_NET     # три числа без пары — сторон не угадываем
    assert t_obsh_net(l5)


def t_obsh_net(l5):
    k = KT.build(l5, ocr('Холл'))['obshchaya']['ploshchad']
    return k['zhyoltoe'] == KT.ZH_NET


def test_storona_vopros_obe_vopros():
    l5 = {'rooms': [room('Кухня')], 'dims': [dim('3,?', 0, 'h'), dim('2,8', 0, 'v', 2.8)], 'totals': []}
    r = KT.build(l5, ocr('Кухня', '2,8'))['stroki'][0]
    assert r['dlina']['znach'] == '?' and r['shirina']['znach'] == '?'                        # какая из них длина — не знаем
    assert r['ploshchad']['src'] is None and r['ploshchad']['zhyoltoe'] == KT.ZH_NET


def test_mm_v_metry_i_ocr_po_tekstu():
    l5 = {'rooms': [room('Комната')], 'dims': [dim('3200', 0, 'h', 3.2), dim('4100', 0, 'v', 4.1)], 'totals': []}
    r = KT.build(l5, ocr('3200', '4100', 'Комната'))['stroki'][0]
    assert (r['dlina']['znach'], r['shirina']['znach']) == (4.1, 3.2)
    assert r['dlina']['plan']['polshaga'] == pytest.approx(0.0005)


def test_tolko_cifry_ne_zaschityvaetsya():
    l5 = {'rooms': [room('Кухня', '4,54')], 'dims': [], 'totals': []}
    t = KT.build(l5, ocr('Кухня', '454'))
    k = t['stroki'][0]['ploshchad']
    assert k['znach'] == '?' and k['plan']['tolko_cifry'] is True
    assert t['schet']['plan_tolko_cifry'] == 1


def test_vydumano_lovit_podmenu():
    l5 = {'rooms': [room('Кухня', '9,8')], 'dims': [], 'totals': []}
    t = KT.build(l5, ocr('Кухня', '9,8'))
    assert KT.vydumano(t, ocr('Кухня', '9,8')) == []
    assert KT.vydumano(t, ocr('Кухня', '9,6')) == [{'komnata': 'Кухня', 'pole': 'ploshchad', 'tekst': '9,8'}]   # ± контроль


def test_pravila_s_why_i_bez_id_listov():
    R = KT.rules()
    for k in R:
        if not k.startswith('_'):
            assert any(w.startswith('_why') for w in R), k
    src = (ROOT / 'tools' / 'floorplan' / 'komnaty_tablica.py').read_text(encoding='utf-8')
    assert not re.search(r'\b[a-z]+-\d{6,}\b', src), 'id листа в коде'
    assert re.fullmatch(r'[0-9a-f]{12}', KT.build({}, None)['pravila'])


def test_ocr_kesh_po_sha(tmp_path):
    ws = tmp_path / 'ws'
    ws.mkdir()
    (ws / 'words_rules.json').write_text('{"a": 1}', encoding='utf-8')
    sheet = tmp_path / 'list.png'
    sheet.write_bytes(b'png-1')
    cache = tmp_path / 'c.json'
    assert OS.cache_get(cache, sheet, ws) is None
    OS.cache_put(cache, sheet, ws, [['Кухня 9,8', 0.9]])
    assert OS.cache_get(cache, sheet, ws) == [['Кухня 9,8', 0.9]]
    assert KT.ocr_stroki(sheet, cache, ws, py='/nonexistent/python') == [['Кухня 9,8', 0.9]]    # попадание кэша — без venv
    sheet.write_bytes(b'png-2')                                                                # другой файл под тем же именем — промах
    assert OS.cache_get(cache, sheet, ws) is None
    assert KT.ocr_stroki(sheet, cache, ws, py='/nonexistent/python') is None                   # нет venv — None, не падаем
    sheet.write_bytes(b'png-1')
    (ws / 'words_rules.json').write_text('{"a": 2}', encoding='utf-8')                         # другие правила OCR — промах
    assert OS.cache_get(cache, sheet, ws) is None


def test_shag_try_pishet_komnaty_json(tmp_path, monkeypatch):
    import try_etazhi as te
    sheet = tmp_path / 'sheet.png'
    sheet.write_bytes(b'x')
    ctx = SimpleNamespace(wd=tmp_path, sheet=sheet, listing_text='кухня 12 м²', vdir=tmp_path / 'nosnap', runs_base=None, t={})
    l5 = {'rooms': [room('Кухня', '11,9'), room(None, '2,0')], 'dims': [], 'totals': []}
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c: ocr('Кухня', '11,9', '2,0'))
    tab = te.komnaty_step(ctx, l5)
    got = json.loads((tmp_path / 'komnaty.json').read_text(encoding='utf-8'))
    assert got == tab and [r['nazvanie'] for r in got['stroki']] == ['Кухня', 'Помещение 2']
    assert got['stroki'][0]['ploshchad']['src'] == 'plan' and got['stroki'][0]['ploshchad']['person'] == 12.0
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c: 1 / 0)                                    # сбой шага не роняет задание
    assert te.komnaty_step(ctx, l5) is None
