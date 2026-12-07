"""T-gemini-labels8b (ответы советника 98 § 3.2 и 98б, ADR-0508; совет 102 «мелочи» (а)/(б)).
Версии задания Gemini листа /try — одной строкой (labels7-try по умолчанию, labels8-try = PRAVILA-labels7 + FORMAT_PLANA2, labels8b-try =
PRAVILA-labels8b + FORMAT_PLANA3), файлы правил с md5; "apt"/"apartments" (старый ответ → 1) до komnaty.json и документа Э2; счётчик отказов подряд;
слова «антресоль / второй свет / 2 уровень» НА ЛИСТЕ — в правило лестницы; высота с листа от Gemini. Сети и моделей нет."""
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_pravila as PP  # noqa: E402
import reader_labels6_try as L6  # noqa: E402
import test_plan_pravila as TPP  # noqa: E402  — сквозной прогон задания с подменой агента
import try_etazhi as te  # noqa: E402

sheet = TPP.sheet                                                   # фикстура листа


# ── версии задания ──────────────────────────────────────────────────────────────────────────────────────────

L7 = L6.PROVERKA_PLANA + L6.ZAPRETY_A8 + L6.PROMPT_LABELS5 + L6.FORMAT_PLANA                       # живое до включения 8b (эталон мерки)


def test_vklyucheno_labels8b_otkat_odnoj_strokoj():
    assert L6.VERSIYA == 'labels8c-try' and L6.PROMPT == L6.zadanie('labels8c-try') == L6.zadanie()
    # T-20261207-16: labels8c = labels8b слово в слово + концы p1/p2 каждого размера в той же сетке 0–1000
    assert L6.PROMPT == L6.zadanie('labels8b-try') + L6.KONCY_RAZMEROV and L6.PROMPT.count('0-1000') >= 2
    for s in ('"p1": [x, y]|null', '"p2": [x, y]|null', 'never use the value of the number', 'give null for p1 and p2'):
        assert s in L6.KONCY_RAZMEROV and s not in L6.zadanie('labels8b-try'), s
    assert 'do not straighten the segment' in L6.KONCY_RAZMEROV                          # совет 276 П6: косой лист — концы как видны
    assert L6.zadanie('labels7-try') == L7 and sorted(L6.ZADANIYA) == ['labels7-try', 'labels8-try', 'labels8b-try', 'labels8c-try', 'labels8d-try']   # 8d — русская, не включена (T-20261207-26)
    src = (Path(L6.__file__)).read_text(encoding='utf-8')
    assert src.count("\nVERSIYA = '") == 1                                                    # откат — одна строка


def test_fajly_pravil_kak_u_sovetnika():
    for kod, (f, md5) in L6.PRAVILA_FAJLY.items():
        b = (Path(L6.PRAVILA_DIR) / f).read_bytes()
        assert hashlib.md5(b).hexdigest() == md5, kod
        if f.startswith('ZADANIE-'):                                                       # задание целиком по-русски (8d, T-20261207-26, TG 4408)
            assert b.decode('utf-8').startswith('## ШАГ 0. План ли это?') and '{СПИСОК_ТИПОВ}' in b.decode('utf-8'), kod
            continue
        assert b.decode('utf-8').startswith('HOW RUSSIAN PLANS ARE LABELLED') and b.count(b'\n') <= 1, kod     # одна строка


def test_sostav_labels8_i_labels8b():
    base = L6.PROVERKA_PLANA + L6.ZAPRETY_A8 + L6.PROMPT_LABELS5
    z8, z8b = L6.zadanie('labels8-try'), L6.zadanie('labels8b-try')
    p8b = L6.pravila_rf('labels8b').strip()
    assert z8 == base + L6.pravila_rf('labels7') + L6.FORMAT_PLANA2
    # совет 106 § 2.1 (урок 1105): 8b — ПОСЛЕ запретов и ДО задания labels5; текст правил не тронут (md5 файла — тест ниже)
    assert z8b == L6.PROVERKA_PLANA + L6.ZAPRETY_A8 + p8b + ' ' + L6.PROMPT_LABELS5 + L6.FORMAT_PLANA3
    assert z8b.index('MAIN RULE:') < z8b.index('HOW RUSSIAN PLANS') < z8b.index('This is a real-estate floor plan sheet')
    assert 'never fill it in. HOW RUSSIAN PLANS' in z8b and (p8b + ' This is a real-estate') in z8b   # стыки — по одному пробелу
    assert '}]} HOW RUSSIAN PLANS' in z8 and z8.endswith('or null if it is not printed.')
    assert 'read the largest complete one' in z8 and '"apt"' not in z8                               # v7: выбирает сама, ключей квартир нет
    assert 'do not choose one: read the rooms of all complete apartments' in z8b and 'read the largest complete one' not in z8b
    assert L6.FORMAT_PLANA3.startswith(L6.FORMAT_PLANA2) and z8b.endswith('(1 when one apartment or one is highlighted).')
    for k in ('"unlabeled"', '"ceiling_height_text"'):
        assert k in L6.FORMAT_PLANA2 and k not in L6.FORMAT_PLANA


def test_minus_fajl_pravil_izmenen_zadanie_ne_sobiraetsya(tmp_path, monkeypatch):
    (tmp_path / 'PRAVILA-labels8b.txt').write_bytes((Path(L6.PRAVILA_DIR) / 'PRAVILA-labels8b.txt').read_bytes() + b' ')
    monkeypatch.setattr(L6, 'PRAVILA_DIR', str(tmp_path))
    with pytest.raises(ValueError, match='md5'):
        L6.zadanie('labels8b-try')
    assert L6.zadanie('labels7-try') == L7                                                        # прежнее задание файлов не читает


# ── квартиры в ответе ───────────────────────────────────────────────────────────────────────────────────────

def test_staryj_otvet_bez_klyuchej_odna_kvartira():
    d = {'rooms': [{'name': 'Кухня', 'pt': [1, 1]}, {'name': None, 'pt': [5, 5]}], 'dims': [], 'totals': []}
    k = L6.kvartiry(d)
    assert k['apartments'] == 1 and [r['apt'] for r in k['rooms']] == [1, 1] and 'apt' not in d['rooms'][0]   # вход не тронут
    assert L6.kvartiry({'plan': 'no', 'rooms': [], 'dims': [], 'totals': []})['apartments'] == 1
    assert L6.kvartiry(None) is None and L6.kvartiry([1]) == [1]


def test_dve_kvartiry_i_musor():
    k = L6.kvartiry({'rooms': [{'apt': 1}, {'apt': 2.0}, {'apt': 'x'}, {'apt': True}, {'apt': 0}, {'apt': 99}, 'мусор'], 'apartments': 2})
    assert [r['apt'] if isinstance(r, dict) else r for r in k['rooms']] == [1, 2, 1, 1, 1, 1, 'мусор'] and k['apartments'] == 2
    assert L6.kvartiry({'rooms': [{'apt': 3}], 'apartments': 1})['apartments'] == 3                 # apt 3 при «1 квартира» — квартир 3
    assert L6.kvartiry({'rooms': [], 'apartments': float('inf')})['apartments'] == 1
    assert L6.kvartiry({'rooms': [], 'apartments': 2})['apartments'] == 2                            # число квартир модели без комнат — как есть


# ── читатель: версия, файл ответа, счётчик отказов ──────────────────────────────────────────────────────────

def _list(tmp_path, *ids):
    from PIL import Image
    for i in ids:
        (tmp_path / 'p' / i).mkdir(parents=True)
        Image.new('RGB', (40, 30), 'white').save(tmp_path / 'p' / i / 'plan.png')
    return tmp_path / 'p'


def test_chitatel_labels8b_versiya_v_trasse_i_kvartiry_v_fajle(tmp_path):
    plans, asked = _list(tmp_path, 'a-1'), []
    otvet = {'plan': 'yes', 'kind': 'floor_plan', 'what': 'два плана', 'rooms': [{'name': '1', 'pt': [1, 1], 'apt': 1}, {'name': '1', 'pt': [9, 9], 'apt': 2}],
             'dims': [], 'totals': [], 'ceiling_height_text': 'H=2,70', 'apartments': 2}

    def chat(model, msg, **kw):
        asked.append(msg[0]['content'][0]['text'])
        return {'choices': [{'message': {'content': json.dumps(otvet)}, 'finish_reason': 'stop'}], 'usage': {'cost': 0.004}}
    out = tmp_path / 'o'
    assert L6.main(['--cap', '0.30', '--versiya', 'labels8b-try', '--plans', str(plans), '--out', str(out), 'a-1'], chat=chat) == 0
    assert asked == [L6.zadanie('labels8b-try')]
    j = json.loads((out / 'a-1' / 'labels6-try.json').read_text(encoding='utf-8'))
    assert j['apartments'] == 2 and [r['apt'] for r in j['rooms']] == [1, 2] and j['ceiling_height_text'] == 'H=2,70'
    s = json.loads((out / 'a-1' / 'trace-try.jsonl').read_text(encoding='utf-8'))
    assert s['promptVersion'] == 'labels8b-try' and s['promptText'] == L6.zadanie('labels8b-try')
    assert json.loads((out / 'a-1' / 'calls.jsonl').read_text(encoding='utf-8'))['versiya'] == 'labels8b-try'


def test_chitatel_staryj_otvet_v_fajle_s_odnoj_kvartiroj(tmp_path):
    plans = _list(tmp_path, 'a-1')

    def chat(model, msg, **kw):
        return {'choices': [{'message': {'content': json.dumps({'rooms': [{'name': 'Кухня', 'pt': [1, 1]}], 'dims': [], 'totals': []})},
                             'finish_reason': 'stop'}], 'usage': {'cost': 0.003}}
    assert L6.main(['--cap', '0.30', '--plans', str(plans), '--out', str(tmp_path / 'o'), 'a-1'], chat=chat) == 0
    j = json.loads((tmp_path / 'o' / 'a-1' / 'labels6-try.json').read_text(encoding='utf-8'))
    assert j['apartments'] == 1 and j['rooms'][0]['apt'] == 1
    assert json.loads((tmp_path / 'o' / 'a-1' / 'raw-T-labels6-try.txt').read_text(encoding='utf-8')) == {
        'rooms': [{'name': 'Кухня', 'pt': [1, 1]}], 'dims': [], 'totals': []}                       # сырой ответ — как прислала модель


def test_minus_tri_otkaza_podryad_stop(tmp_path, capsys):
    plans, calls = _list(tmp_path, 'a-1', 'a-2', 'a-3', 'a-4', 'a-5'), []

    def chat(model, msg, **kw):
        calls.append(1)
        if len(calls) == 1:
            return {'choices': [{'message': {'content': 'не JSON'}, 'finish_reason': 'stop'}], 'usage': {'cost': 0.001}}
        raise TimeoutError('шлюз молчит')
    assert L6.main(['--cap', '0.30', '--plans', str(plans), '--out', str(tmp_path / 'o'), 'a-1', 'a-2', 'a-3', 'a-4', 'a-5'], chat=chat) == 0
    out = capsys.readouterr().out
    assert len(calls) == 3 and 'СТОП: 3 отказов подряд' in out and 'отказов 3' in out


def test_otkazy_ne_podryad_ne_stop(tmp_path):
    plans, calls = _list(tmp_path, 'a-1', 'a-2', 'a-3', 'a-4'), []
    ok = {'rooms': [], 'dims': [], 'totals': []}

    def chat(model, msg, **kw):
        calls.append(1)
        c = 'не JSON' if len(calls) in (1, 2, 4) else json.dumps(ok)
        return {'choices': [{'message': {'content': c}, 'finish_reason': 'stop'}], 'usage': {'cost': 0.001}}
    L6.main(['--cap', '0.30', '--plans', str(plans), '--out', str(tmp_path / 'o'), 'a-1', 'a-2', 'a-3', 'a-4'], chat=chat)
    assert len(calls) == 4


# ── komnaty.json и документ Э2 ──────────────────────────────────────────────────────────────────────────────

def test_kvartiry_v_tablicu_i_v_dokument():
    src = {'rooms': [{'name': 'Кухня', 'pt': [100, 200], 'apt': 1}, {'name': 'Кухня', 'pt': [700, 200], 'apt': 2}], 'apartments': 2}
    tab = {'stroki': [{'nomer': 0, 'pt': [100, 200]}, {'nomer': 1, 'pt': [700, 200]}, {'nomer': 2, 'pt': None}]}
    te.kvartiry_v_tablicu(tab, src)
    assert tab['apartments'] == 2 and [s['apt'] for s in tab['stroki']] == [1, 2, None]
    doc = {'rows': [{'n': 0}, {'n': 1}, {'n': 2}]}
    import komnaty_tablica as KT
    real = KT.ekran
    try:
        KT.ekran = lambda t, R: json.loads(json.dumps(doc))
        d = te.sverka_doc(tab, {})
    finally:
        KT.ekran = real
    assert d['apartments'] == 2 and [r.get('apt') for r in d['rows']] == [1, 2, None]


def test_kvartiry_staryj_otvet_i_labels5():
    tab = {'stroki': [{'nomer': 0, 'pt': [1, 1]}]}
    assert te.kvartiry_v_tablicu(tab, {'rooms': [{'name': 'Кухня', 'pt': [1, 1]}]})['apartments'] == 1 and tab['stroki'][0]['apt'] == 1
    assert te.kvartiry_v_tablicu({'stroki': []}, None)['apartments'] == 1                         # читателя нет — одна квартира
    assert te.kvartiry_v_tablicu(None, {}) is None


def test_skvoznoj_komnaty_json_s_kvartirami(tmp_path, sheet, monkeypatch):
    """Задание /try целиком: ответ Gemini с двумя квартирами → komnaty.json (apartments, apt строк) → документ Э2 (apartments, apt строк)."""
    l6 = {'plan': 'yes', 'kind': 'floor_plan', 'what': 'два плана', 'rooms': [
        {'name': 'Кухня', 'area_text': '9,8', 'area_m2': 9.8, 'pt': [200, 300], 'type': 'kitchen', 'unsure': False, 'apt': 1},
        {'name': 'Комната', 'area_text': '17,5', 'area_m2': 17.5, 'pt': [700, 300], 'type': 'living', 'unsure': False, 'apt': 2}],
        'dims': [], 'totals': [], 'apartments': 2}
    fc = TPP.T.fake_chain
    monkeypatch.setattr(TPP.T, 'fake_chain', lambda *a, **kw: {**fc(*a, **kw), 'labels6': lambda ctx: l6})   # читатель листа — подменой цепочки
    TPP._run(tmp_path, sheet, monkeypatch, TPP.T.PLAN)
    W = next(Path(tmp_path).rglob('komnaty.json')).parent
    kom = json.loads((W / 'komnaty.json').read_text(encoding='utf-8'))
    # общей площади нет → в таблицу только квартира 1 (совет 106 § 2.1), число квартир на листе — 2
    assert kom['apartments'] == 2 and [s['apt'] for s in kom['stroki'] if s.get('pt')] == [1]
    assert kom['kvartira']['vzyata'] == 1 and 'нет' in kom['kvartira']['prichina']
    ekr = te.sverka_doc(kom)                                                        # настоящий KT.ekran (файл экрана пишет фаза komnaty)
    assert ekr['apartments'] == 2 and [r['apt'] for r in ekr['rows'] if 'apt' in r] == [1]


# ── одна квартира в таблицу (совет 106 § 2.1) ────────────────────────────────────────────────────────────────

def _dve(apt2_area='17,5', totals=None):
    return {'plan': 'yes', 'rooms': [
        {'name': 'Кухня', 'area_text': '9,8', 'area_m2': 9.8, 'pt': [200, 300], 'apt': 1},
        {'name': 'Комната', 'area_text': '20,1', 'area_m2': 20.1, 'pt': [250, 400], 'apt': 1},
        {'name': 'Кухня', 'area_text': '8,0', 'area_m2': 8.0, 'pt': [700, 300], 'apt': 2},
        {'name': 'Комната', 'area_text': apt2_area, 'area_m2': None, 'pt': [750, 400], 'apt': 2}],
        'dims': [{'text': '3,1', 'room': 0}, {'text': '4,0', 'room': 2}, {'text': '2,5', 'room': 3}, {'text': '9,9', 'room': None}],
        'totals': totals if totals is not None else [], 'apartments': 2}


def test_odna_kvartira_staryj_otvet_kak_est():
    d = {'rooms': [{'name': 'Кухня', 'area_m2': 9.8, 'pt': [1, 1]}], 'dims': [], 'totals': []}     # старый ответ без ключей
    assert te.odna_kvartira(d, 'Общая площадь 50 м²') == (d, None)
    one = {'rooms': [{'name': 'Кухня', 'apt': 1}], 'apartments': 1}
    assert te.odna_kvartira(one, '') == (one, None) and te.odna_kvartira(None) == (None, None)


def test_odna_kvartira_po_obyavleniyu():
    src = _dve(totals=[{'label': 'Общая', 'text': '29,9'}, {'label': 'Общая', 'text': '25,6'}])
    out, kv = te.odna_kvartira(src, 'Квартира. Общая площадь 25,4 м²', 'Общая площадь 30 м²')
    assert kv['vzyata'] == 2 and kv['apartments'] == 2 and kv['summy'] == {'1': 29.9, '2': 25.5}
    assert 'ближе к общей 25,4 м² из объявления' in kv['prichina'] and 'кв. 1 — 29,9' in kv['prichina']   # объявление раньше слов человека
    assert [r['area_text'] for r in out['rooms']] == ['8,0', '17,5'] and out['apartments'] == 2
    assert [(d['text'], d['room']) for d in out['dims']] == [('4,0', 0), ('2,5', 1), ('9,9', None)]   # чужие размеры ушли, индексы новые
    assert out['totals'] == [{'label': 'Общая', 'text': '25,6'}]                                     # итог своей квартиры
    assert len(src['rooms']) == 4 and len(src['totals']) == 2                                       # вход не тронут


def test_odna_kvartira_slova_cheloveka_i_bez_obshchej():
    _, kv = te.odna_kvartira(_dve(), '', 'площадь 30 м2')
    assert kv['vzyata'] == 1 and 'из слов человека' in kv['prichina']
    out, kv = te.odna_kvartira(_dve(), '', '')
    R = json.loads(te.KVARTIRA_VYBOR.read_text(encoding='utf-8'))
    assert kv['vzyata'] == R['bez_obshchej_apt'] == 1 and kv['prichina'] == 'общей площади в объявлении нет — первая'
    assert [r['area_text'] for r in out['rooms']] == ['9,8', '20,1']


def test_odna_kvartira_ravenstvo_menshij_nomer():
    _, kv = te.odna_kvartira(_dve(apt2_area='22,1'), 'Общая площадь 30,0 м²')                       # 29,9 и 30,1 — почти поровну
    assert kv['vzyata'] == 1
    _, kv = te.odna_kvartira(_dve(apt2_area='24,0'), 'Общая площадь 31,9 м²')                       # 29,9 и 32,0 — ближе вторая
    assert kv['vzyata'] == 2


def test_pravilo_vybora_s_why():
    R = json.loads(te.KVARTIRA_VYBOR.read_text(encoding='utf-8'))
    for k in ('bez_obshchej_apt', 'ravenstvo_m2', 'itogi_blizhe_k_summe'):
        assert k in R and R.get('_why_' + k), k
    assert R['_why']


def _skvoznoj(tmp_path, sheet, monkeypatch):
    l6 = _dve()
    fc = TPP.T.fake_chain
    monkeypatch.setattr(TPP.T, 'fake_chain', lambda *a, **kw: {**fc(*a, **kw), 'labels6': lambda ctx: l6})
    TPP._run(tmp_path, sheet, monkeypatch, TPP.T.PLAN, listing='Общая площадь 25 м²')
    return json.loads(next(Path(tmp_path).rglob('komnaty.json')).read_text(encoding='utf-8'))


def test_skvoznoj_dve_kvartiry_po_slovam_v_zhurnal(tmp_path, sheet, monkeypatch, capsys):
    """Задание /try целиком: две квартиры, человек написал общую 25 м² → в таблице комнаты квартиры 2, строка в журнале шагов."""
    kom = _skvoznoj(tmp_path, sheet, monkeypatch)
    assert kom['apartments'] == 2 and kom['kvartira']['vzyata'] == 2
    assert {s['apt'] for s in kom['stroki'] if s.get('pt')} == {2} and len([s for s in kom['stroki'] if s.get('pt')]) == 2
    assert 'на листе 2 квартир, взята 2: сумма комнат 25,5 м² ближе к общей 25 м² из слов человека' in capsys.readouterr().out


def test_minus_skvoznoj_bez_vybora_tablica_smeshivaet(tmp_path, sheet, monkeypatch):
    """−контроль: без выбора квартиры (как до совета 106) в таблицу уходят комнаты обеих квартир — тест выше это ловит."""
    monkeypatch.setattr(te, 'odna_kvartira', lambda src, *a, **kw: (src, None))
    kom = _skvoznoj(tmp_path, sheet, monkeypatch)
    assert 'kvartira' not in kom and {s['apt'] for s in kom['stroki'] if s.get('pt')} == {1, 2}
    assert not list(Path(tmp_path).rglob(te.VARIANTY_FILE))                          # нет выбора — нет и вариантов


# ── выбор квартиры человеком и таблица на каждую квартиру (совет 106 § 3.4, директор 29.11; Э2 — после vlit9) ─────────

def test_odna_kvartira_vybor_cheloveka():
    src = _dve()
    out, kv = te.odna_kvartira(src, 'Общая площадь 25,4 м²', vzyat=1)                 # по объявлению — 2, человек выбрал 1
    assert kv['vzyata'] == 1 and kv['po_umolchaniyu'] == 2
    assert kv['prichina'].startswith('выбрал человек; по умолчанию была бы 2: сумма комнат 25,5 м²')
    assert [r['area_text'] for r in out['rooms']] == ['9,8', '20,1'] and [(d['text'], d['room']) for d in out['dims']] == [('3,1', 0), ('9,9', None)]
    _, kv = te.odna_kvartira(src, 'Общая площадь 25,4 м²', vzyat=2)
    assert kv['vzyata'] == kv['po_umolchaniyu'] == 2 and kv['prichina'] == 'выбрал человек'
    for bad in (5, 0, True):                                                          # нет такой на листе / мусор — по умолчанию, причина в строке
        _, kv = te.odna_kvartira(src, 'Общая площадь 25,4 м²', vzyat=bad)
        assert kv['vzyata'] == 2 and 'нет такой квартиры на листе, взята по умолчанию' in kv['prichina'], bad
    _, kv = te.odna_kvartira(src, 'Общая площадь 25,4 м²')
    assert kv['vzyata'] == 2 and 'выбрал' not in kv['prichina']                       # −контроль: без выбора — как было
    one = {'rooms': [{'name': 'Кухня', 'apt': 1}], 'apartments': 1}
    assert te.odna_kvartira(one, '', vzyat=2) == (one, None)                          # одна квартира — выбор не нужен


def test_vybor_cheloveka_iz_fajla(tmp_path):
    assert te.vybor_cheloveka(tmp_path) is None                                       # нет файла — по умолчанию
    for text, want in (('2\n', 2), (' 1 ', 1), ('0', None), ('-1', None), ('два', None), ('', None)):
        (tmp_path / te.KVARTIRA_FAJL).write_text(text, encoding='utf-8')
        assert te.vybor_cheloveka(tmp_path) == want, text


def _sobrat(s):
    """Синтетическая «таблица»: строка на комнату ответа с её точкой (как у KT.build) — без OCR и правил."""
    return {'stroki': [{'nomer': i, 'pt': r.get('pt'), 'area': r.get('area_text')} for i, r in enumerate(s.get('rooms') or [])]}


def test_varianty_kvartir_sintetika():
    _, kv = te.odna_kvartira(_dve(), 'Общая площадь 25,4 м²')
    var = te.varianty_kvartir(_dve(), kv, _sobrat, 'Общая площадь 25,4 м²')
    assert var['apartments'] == 2 and var['po_umolchaniyu'] == 2
    assert [(v['apt'], v['summa']) for v in var['varianty']] == [(1, 29.9), (2, 25.5)]
    for v in var['varianty']:                                                         # в таблице варианта — только комнаты его квартиры
        assert {s['apt'] for s in v['tab']['stroki']} == {v['apt']} and len(v['tab']['stroki']) == 2
        assert v['tab']['kvartira']['vzyata'] == v['apt'] and v['tab']['kvartira']['prichina'] == 'вариант для выбора на Э2'
        assert v['tab']['apartments'] == 2
    assert [s['area'] for s in var['varianty'][1]['tab']['stroki']] == ['8,0', '17,5']


def test_varianty_kvartir_minus():
    one = {'rooms': [{'name': 'Кухня', 'area_text': '9,8', 'pt': [1, 1], 'apt': 1}], 'apartments': 1}
    assert te.varianty_kvartir(one, None, _sobrat) is None                            # одна квартира — вариантов нет
    assert te.varianty_kvartir(_dve(), None, _sobrat) is None                        # нет выбора по умолчанию — нет и вариантов
    R = json.loads(te.KVARTIRA_VYBOR.read_text(encoding='utf-8'))
    mnogo = {'rooms': [{'name': 'К', 'area_text': '10', 'pt': [i * 100, 10], 'apt': i} for i in range(1, R['variantov_max'] + 2)],
             'apartments': R['variantov_max'] + 1}
    _, kvm = te.odna_kvartira(mnogo, '')
    assert kvm['apartments'] == R['variantov_max'] + 1 and te.varianty_kvartir(mnogo, kvm, _sobrat) is None   # лист этажа — без переключателя
    rovno = {**mnogo, 'rooms': mnogo['rooms'][:R['variantov_max']], 'apartments': R['variantov_max']}
    assert len(te.varianty_kvartir(rovno, te.odna_kvartira(rovno, '')[1], _sobrat)['varianty']) == R['variantov_max'] == 4
    assert R['_why_variantov_max']


# Ответы Gemini 8b мерки l8b-mera2 (c8b, 29.11): комнаты с номером квартиры, как пришли (pt не нужен порогу). Общая — из объявления листа.
def _r(apt, typ, area, name=None):
    return {'name': name, 'type': typ, 'area_text': area, 'area_m2': float(area) if area else None, 'apt': apt}


SPB_10463179 = {'plan': 'yes', 'apartments': 2, 'dims': [], 'totals': [], 'rooms': [          # две квартиры по ~40 м², в объявлении 56,5
    _r(1, 'bedroom', '11.0', '6'), _r(1, 'living', '19.1', '5'), _r(1, 'kitchen', '5.1', '4'), _r(1, 'hall', '4.4', '1'),
    _r(1, 'bathroom', None, '3'), _r(1, 'wc', None, '2'),
    _r(2, 'bedroom', '11.2', '9'), _r(2, 'living', '17.7', '4'), _r(2, 'hall', '4.9', '1'), _r(2, 'kitchen', '5.2', '3'),
    _r(2, 'bathroom', None, '2'), _r(2, 'storage', '0.4', '5'), _r(2, 'storage', '0.9', '8')]}
SPB_OBYAVLENIE = '3к, 56.5м², 2/5 этаж, ул. Московское шоссе, 4, Пушкин, квартира'
KAZAN_10643283 = {'plan': 'yes', 'apartments': 2, 'dims': [], 'totals': [{'text': '46.62/83.35/87.30'}, {'text': '19.52/40.38/41.73'}], 'rooms': [
    _r(1, 'bedroom', '15.10', 'Спальня'), _r(1, 'living', '17.32', 'Общая комната'), _r(1, 'kitchen', '14.37', 'Кухня'),
    _r(1, 'storage', '3.13', 'Кладовая'), _r(1, 'bathroom', '3.06'), _r(1, 'wc', '1.55'), _r(1, 'corridor', '14.62'),
    _r(1, 'bedroom', '14.20', 'Спальня'), _r(1, 'balcony', '4.26'), _r(1, 'balcony', '3.64'),
    _r(2, 'living', '19.52', 'Общая комната'), _r(2, 'kitchen', '10.56', 'Кухня'), _r(2, 'hall', '6.50'), _r(2, 'bathroom', '3.80'),
    _r(2, 'balcony', '4.50')]}
KAZAN_OBYAVLENIE = '3к, 82.3м², 9/18 этаж, ул. Наиля Юсупова, 9, Казань, квартира'


def test_porog_spb_ni_odna_ne_sovpala_vybor_nuzhen():
    """Директор 29.11: spb-10463179 — 39,6 и 40,3 м² при 56,5 в объявлении (дальше 10 %) → по умолчанию не выбрано, выбор человека обязателен;
    таблица пока — ближайшей (кв. 2), выбор человека берёт свою и K (номер для Opus) — из выбора."""
    R = json.loads(te.KVARTIRA_VYBOR.read_text(encoding='utf-8'))
    assert R['sovpadenie_dolya'] == 0.10 and R['_why_sovpadenie_dolya'] and R['summa_bez_ulicy'] is True and R['_why_summa_bez_ulicy']
    out, kv = te.odna_kvartira(SPB_10463179, SPB_OBYAVLENIE)
    assert kv['summy'] == {'1': 39.6, '2': 40.3} and kv['po_umolchaniyu'] is None and kv['vybor_nuzhen'] is True
    assert kv['vzyata'] == 2 and {r['apt'] for r in out['rooms']} == {2}                # пока не выбрано — таблица ближайшей (40,3)
    assert kv['prichina'].startswith('ни одна квартира не совпала с общей 56,5 м² из объявления (ближе всех кв. 2 — 40,3 м²')
    _, kv2 = te.odna_kvartira(SPB_10463179, SPB_OBYAVLENIE, vzyat=1)
    assert kv2['vzyata'] == 1 and kv2['po_umolchaniyu'] is None and kv2['prichina'].startswith('выбрал человек; ни одна')
    assert {r['apt'] for r in te.odna_kvartira(SPB_10463179, SPB_OBYAVLENIE, vzyat=1)[0]['rooms']} == {1}
    var = te.varianty_kvartir(SPB_10463179, kv, _sobrat, SPB_OBYAVLENIE)
    assert var['po_umolchaniyu'] is None and [v['apt'] for v in var['varianty']] == [1, 2]
    doc = te.s_variantami({'v': 1, 'rows': [], 'kvartira': 2}, var)
    assert doc['vyborNuzhen'] is True and 'kvartira' not in doc and [k['apt'] for k in doc['kvartiry']] == [1, 2]


def test_porog_kazan_yavnoe_sovpadenie_bez_balkonov():
    """Явное совпадение: kazan-10643283 — кв. 1 без балконов 83,35 м² (итог на листе) при 82,3 в объявлении (1,3 %) → по умолчанию кв. 1, выбора не нужно.
    −контроль: с балконами (91,25 м², 10,9 %) не совпала бы — правило summa_bez_ulicy нужно."""
    out, kv = te.odna_kvartira(KAZAN_10643283, KAZAN_OBYAVLENIE)
    assert kv['summy'] == {'1': 83.35, '2': 40.38} and kv['po_umolchaniyu'] == 1 == kv['vzyata'] and 'vybor_nuzhen' not in kv
    assert out['totals'] == [{'text': '46.62/83.35/87.30'}]
    var = te.varianty_kvartir(KAZAN_10643283, kv, _sobrat, KAZAN_OBYAVLENIE)
    doc = te.s_variantami({'v': 1, 'rows': [], 'vyborNuzhen': True}, var)
    assert doc['kvartira'] == 1 and 'vyborNuzhen' not in doc
    assert [v['summa'] for v in var['varianty']] == [83.35, 40.38]                    # на переключателе — сумма без балконов, как общая в объявлении
    s_balkonami = sum(r['area_m2'] for r in KAZAN_10643283['rooms'] if r['apt'] == 1)
    assert round(s_balkonami, 2) == 91.25 and abs(s_balkonami - 82.3) > 0.10 * 82.3


def test_minus_porog_bez_obshchej_i_vypolnyaetsya_rovno(monkeypatch, tmp_path):
    """−контроль: общей нет — порог не применяется (первая, как раньше); ровно на границе 10 % — совпала; правило снято — выбор не требуется."""
    _, kv = te.odna_kvartira(SPB_10463179, '')
    assert kv['po_umolchaniyu'] == 1 and 'vybor_nuzhen' not in kv
    _, kv = te.odna_kvartira(SPB_10463179, 'Общая площадь 44,5 м²')                     # кв. 2: 4,2 м² < 10 % от 44,5 (4,45) — совпала
    assert kv['po_umolchaniyu'] == 2 and 'vybor_nuzhen' not in kv
    _, kv = te.odna_kvartira(SPB_10463179, 'Общая площадь 45 м²')                       # ближе кв. 2: 4,7 м² > 4,5 — не совпала
    assert kv['po_umolchaniyu'] is None and kv['vybor_nuzhen'] is True
    R = json.loads(te.KVARTIRA_VYBOR.read_text(encoding='utf-8'))
    f = tmp_path / 'kv.json'
    f.write_text(json.dumps({k: v for k, v in R.items() if k not in ('sovpadenie_dolya', 'summa_bez_ulicy')}), encoding='utf-8')
    monkeypatch.setattr(te, 'KVARTIRA_VYBOR', f)
    _, kv = te.odna_kvartira(SPB_10463179, SPB_OBYAVLENIE)
    assert kv['po_umolchaniyu'] == 2 and 'vybor_nuzhen' not in kv                    # без правила — как до него (ближайшая по умолчанию)
    _, kv = te.odna_kvartira(KAZAN_10643283, KAZAN_OBYAVLENIE)
    assert kv['summy']['1'] == 91.25                                                  # без summa_bez_ulicy — балконы в сумме


def test_skvoznoj_varianty_v_fajl(tmp_path, sheet, monkeypatch, capsys):
    """Задание /try целиком (настоящий KT.build): две квартиры → komnaty.json — квартира по умолчанию, komnaty-varianty.json — таблица на каждую."""
    kom = _skvoznoj(tmp_path, sheet, monkeypatch)
    var = json.loads(next(Path(tmp_path).rglob(te.VARIANTY_FILE)).read_text(encoding='utf-8'))
    assert kom['kvartira']['vzyata'] == var['po_umolchaniyu'] == 2 and var['apartments'] == 2
    assert [v['apt'] for v in var['varianty']] == [1, 2]
    for v in var['varianty']:
        assert {s['apt'] for s in v['tab']['stroki'] if s.get('pt')} == {v['apt']}
    d2 = next(v['tab'] for v in var['varianty'] if v['apt'] == 2)                      # вариант по умолчанию = таблица по умолчанию
    assert [s.get('nazvanie') for s in d2['stroki']] == [s.get('nazvanie') for s in kom['stroki']]
    assert 'варианты таблицы по квартирам: кв. 1 — 29,9 м², кв. 2 — 25,5 м²' in capsys.readouterr().out


def test_skvoznoj_vybor_cheloveka_iz_fajla(tmp_path, sheet, monkeypatch, capsys):
    """«Далее» с выбором человека (файл кладёт воркер): по объявлению была бы 2, человек выбрал 1 → в таблице комнаты квартиры 1, строка в журнал."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_razbor', lambda ctx, src: None)
    fc = TPP.T.fake_chain
    monkeypatch.setattr(TPP.T, 'fake_chain', lambda *a, **kw: {**fc(*a, **kw), 'labels6': lambda ctx: _dve()})
    lf = tmp_path / 'listing.txt'
    lf.write_text('Общая площадь 25 м²', encoding='utf-8')
    a = TPP.T.job_args(tmp_path, sheet, listing_file=str(lf))
    Path(a.workdir).mkdir(parents=True, exist_ok=True)
    (Path(a.workdir) / te.KVARTIRA_FAJL).write_text('1', encoding='utf-8')
    assert te.run_job(a, TPP.T.fake_chain(tmp_path, plan=TPP.T.PLAN)) == 0
    kom = json.loads((Path(a.workdir) / 'komnaty.json').read_text(encoding='utf-8'))
    assert kom['kvartira']['vzyata'] == 1 and kom['kvartira']['po_umolchaniyu'] == 2
    assert {s['apt'] for s in kom['stroki'] if s.get('pt')} == {1}
    assert 'на листе 2 квартир, взята 1: выбрал человек; по умолчанию была бы 2' in capsys.readouterr().out


def _e2_i_daleye(tmp_path, sheet, monkeypatch, vybor: str | None):
    """Э2 (фаза komnaty) с двумя квартирами → документ экрана; затем «Далее» (фаза build в той же папке) с выбором человека из файла воркера."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_razbor', lambda ctx, src: None)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    lf = tmp_path / 'listing.txt'
    lf.write_text('Общая площадь 25 м²', encoding='utf-8')
    ch = {**TPP.T.fake_chain(tmp_path, plan=TPP.T.PLAN), 'labels6': lambda ctx: _dve()}
    a = TPP.T.job_args(tmp_path, sheet, listing_file=str(lf), phase='komnaty')
    assert te.run_job(a, ch) == 0
    wd = Path(a.workdir)
    doc = json.loads((wd / te.EKRAN_FILE).read_text(encoding='utf-8'))
    (wd / 'komnaty-pravki.json').write_text('[]', encoding='utf-8')
    if vybor is not None:
        (wd / te.KVARTIRA_FAJL).write_text(vybor, encoding='utf-8')
    assert te.run_job(TPP.T.job_args(tmp_path, sheet, listing_file=str(lf), phase='build'), ch) == 0
    return doc, json.loads((wd / 'komnaty.json').read_text(encoding='utf-8'))


def _imena(rows):
    return [(r['n'], r['name']) for r in rows]


def _imena_tablicy(tab):
    """Номер строки и имя ЭКРАНА таблицы (`komnaty.json`): `stroki.nazvanie` сырое, имя с номером комнаты собирает `KT.ekran` (один путь с Э2)"""
    import komnaty_tablica as KT
    return _imena(KT.ekran(tab)['rows'])


def test_e2_pereklyuchatel_i_vybor_kvartiry(tmp_path, sheet, monkeypatch):
    """Документ Э2 несёт экран КАЖДОЙ квартиры (`kvartiry`) и квартиру по умолчанию (`kvartira`); экран по умолчанию = сам документ.
    Человек выбрал 1 → сборка после «Далее» строит таблицу квартиры 1 с теми же номерами строк, что на её экране (правки идут к ним)."""
    doc, kom = _e2_i_daleye(tmp_path, sheet, monkeypatch, '1')
    assert doc['kvartira'] == 2 and [k['apt'] for k in doc['kvartiry']] == [1, 2] and [k['summa'] for k in doc['kvartiry']] == [29.9, 25.5]
    ek = {k['apt']: k['doc'] for k in doc['kvartiry']}
    assert _imena(ek[2]['rows']) == _imena(doc['rows']) and ek[2]['total'] == doc['total']
    assert all('kvartiry' not in d and 'zadaniya' not in d and d['v'] == doc['v'] for d in ek.values())
    assert {r['apt'] for r in ek[1]['rows'] if 'apt' in r} == {1} and {r['apt'] for r in ek[2]['rows'] if 'apt' in r} == {2}
    assert kom['kvartira']['vzyata'] == 1
    assert _imena_tablicy(kom) == _imena(ek[1]['rows'])
    # номера комнат у экрана КАЖДОЙ квартиры — тем же путём, что основной (директор router 30.11): кружок на листе — номер листа; имя — без номера
    # у слова вида («Кухня», TG 2334), с номером у нейтральной («Комната 2»)
    for d in ek.values():
        assert d['rows'] and all(r.get('metka') and r.get('pt') for r in d['rows'])
    assert [r['name'] for r in ek[1]['rows']] == ['Кухня', 'Комната 2']
    # −контроль: сырые имена строк (`stroki.nazvanie`) без номера — сравнение по ним и было ошибкой стыка
    assert [s['nazvanie'] for s in kom['stroki']] == ['Кухня', 'Комната'] != [r['name'] for r in ek[1]['rows']]


def test_minus_e2_bez_vybora_kvartira_po_umolchaniyu(tmp_path, sheet, monkeypatch):
    """−контроль: «Далее» без выбора (файл пустой — старый воркер / человек не трогал) — таблица квартиры по умолчанию, как до кнопки."""
    doc, kom = _e2_i_daleye(tmp_path, sheet, monkeypatch, '')
    assert kom['kvartira']['vzyata'] == 2 and 'выбрал' not in kom['kvartira']['prichina']
    assert _imena_tablicy(kom) == _imena(doc['rows']) == _imena(next(k['doc']['rows'] for k in doc['kvartiry'] if k['apt'] == 2))


def test_minus_odna_kvartira_pereklyuchatelya_net(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    one = {**_dve(), 'rooms': _dve()['rooms'][:2], 'apartments': 1}
    a = TPP.T.job_args(tmp_path, sheet, phase='komnaty')
    assert te.run_job(a, {**TPP.T.fake_chain(tmp_path), 'labels6': lambda ctx: one}) == 0
    doc = json.loads((Path(a.workdir) / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert 'kvartiry' not in doc and 'kvartira' not in doc


def test_s_variantami_bez_variantov_kak_est():
    d = {'v': 1, 'rows': []}
    assert te.s_variantami(d, None) == {'v': 1, 'rows': []} and te.s_variantami(d, {'varianty': []}) == {'v': 1, 'rows': []}


def _vhod_sverki(wd, **kw):
    src, kv = te.odna_kvartira(_dve(), 'Общая площадь 25 м²')
    vhod = {'src': src, 'chitatel': 'labels6-try', 'pp': None, 'person_text': '', 'listing_text': 'Общая площадь 25 м²',
            'sverka': 'idet', 'npl': {}, 'kvartira': kv, 'src_vse': _dve(), **kw}
    (wd / te.VHOD_FILE).write_text(json.dumps(vhod, ensure_ascii=False), encoding='utf-8')


def test_sverka_peresobiraet_varianty(tmp_path):
    _vhod_sverki(tmp_path)
    out = te.run_sverka(tmp_path, lambda: None, None, wait_s=1, poll_s=0.01)
    assert 'пометка снята' in out
    var = json.loads((tmp_path / te.VARIANTY_FILE).read_text(encoding='utf-8'))
    assert [v['apt'] for v in var['varianty']] == [1, 2] and {v['tab']['sverka'] for v in var['varianty']} == {'sboj'}
    assert json.loads((tmp_path / 'komnaty.json').read_text(encoding='utf-8'))['kvartira']['vzyata'] == 2
    doc = json.loads((tmp_path / te.EKRAN_FILE).read_text(encoding='utf-8'))            # экран, что сверка шлёт на сайт, — с переключателем
    assert doc['kvartira'] == 2 and [k['apt'] for k in doc['kvartiry']] == [1, 2]


def test_sverka_sboj_variantov_pereklyuchatel_ostaetsya(tmp_path, monkeypatch):
    """Пересборка вариантов упала — переключатель с прежнего экрана не пропадает (сверка служебная)."""
    _vhod_sverki(tmp_path)
    te.run_sverka(tmp_path, lambda: None, None, wait_s=1, poll_s=0.01)                     # первый экран — с переключателем
    was = json.loads((tmp_path / te.EKRAN_FILE).read_text(encoding='utf-8'))
    _vhod_sverki(tmp_path)                                                                 # сверка снова идёт
    monkeypatch.setattr(te, 'varianty_kvartir', lambda *a, **kw: 1 / 0)
    sent = []
    assert 'пометка снята' in te.run_sverka(tmp_path, lambda: None, lambda d: (sent.append(d), 200)[1], wait_s=1, poll_s=0.01)
    assert sent[0]['kvartiry'] == was['kvartiry'] and sent[0]['kvartira'] == 2


def test_sverka_nesyot_vybor_nuzhen(tmp_path, monkeypatch):
    """Ни одна не совпала: экран сверки — без kvartira, с vyborNuzhen; упала пересборка вариантов — признак берётся с прежнего экрана."""
    src, kv = te.odna_kvartira(SPB_10463179, SPB_OBYAVLENIE)
    vhod = {'src': src, 'chitatel': 'labels6-try', 'pp': None, 'person_text': '', 'listing_text': SPB_OBYAVLENIE,
            'sverka': 'idet', 'npl': {}, 'kvartira': kv, 'src_vse': SPB_10463179}
    (tmp_path / te.VHOD_FILE).write_text(json.dumps(vhod, ensure_ascii=False), encoding='utf-8')
    te.run_sverka(tmp_path, lambda: None, None, wait_s=1, poll_s=0.01)
    doc = json.loads((tmp_path / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert doc['vyborNuzhen'] is True and 'kvartira' not in doc and [k['apt'] for k in doc['kvartiry']] == [1, 2]
    (tmp_path / te.VHOD_FILE).write_text(json.dumps(vhod, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(te, 'varianty_kvartir', lambda *a, **kw: 1 / 0)
    sent = []
    te.run_sverka(tmp_path, lambda: None, lambda d: (sent.append(d), 200)[1], wait_s=1, poll_s=0.01)
    assert sent[0]['vyborNuzhen'] is True and 'kvartira' not in sent[0] and sent[0]['kvartiry'] == doc['kvartiry']


def test_minus_sverka_bez_vseh_kvartir_variantov_net(tmp_path):
    _vhod_sverki(tmp_path, src_vse=None)
    te.run_sverka(tmp_path, lambda: None, None, wait_s=1, poll_s=0.01)
    assert (tmp_path / 'komnaty.json').exists() and not (tmp_path / te.VARIANTY_FILE).exists()


# ── слова о двух уровнях на листе и высота от Gemini (совет 102 (а)/(б)) ──────────────────────────────────────

def plan1(stairs=1):
    return TPP.plan(TPP.lv('L0', stairs=stairs))


@pytest.mark.parametrize('podpisi', ['Антресоль\n5,50', 'второй свет', 'ВТОРОЙ  СВЕТ', '2 уровень', '2-й уровень', 'Уровень 2', 'второй уровень',
                                     'План 2 уровня', 'двухуровневая квартира'])
def test_slova_na_liste_lestnica_ostaetsya(podpisi):
    p = plan1()
    p2, n = PP.bez_lestnic(p, '', podpisi)
    assert p2 is p and n and 'на листе' in n


@pytest.mark.parametrize('podpisi', ['', None, 'Кухня\nКомната\n2 этаж', 'План 4 этажа', 'Двухуровневый потолок', 'уровень 25', 'Холл 2,30'])
def test_minus_bez_slov_na_liste_lestnica_ubrana(podpisi):
    p2, n = PP.bez_lestnic(plan1(), '', podpisi)
    assert p2['levels'][0]['stairs'] == [] and n and 'на листе' not in n


def test_slova_na_liste_bez_lestnicy_zametki_net():
    p = plan1(stairs=0)
    assert PP.bez_lestnic(p, '', 'антресоль') == (p, None)


def test_gemini_podpisi_iz_otveta(tmp_path):
    ctx = SimpleNamespace(run=str(tmp_path), sid='a-1')
    assert te.gemini_podpisi(ctx) == ''
    d = tmp_path / 'vlm6' / 'a-1'
    d.mkdir(parents=True)
    (d / 'labels6-try.json').write_text(json.dumps({'rooms': [{'name': 'Холл'}, {'name': None}, {'name': 'антресоль'}, 'x'],
                                                    'totals': [{'label': '2 уровень', 'text': '23,9'}]}, ensure_ascii=False), encoding='utf-8')
    assert te.gemini_podpisi(ctx) == 'Холл\nантресоль\n2 уровень\n23,9'
    (d / 'labels6-try.json').write_text('[1]', encoding='utf-8')
    assert te.gemini_podpisi(ctx) == ''


def test_skvoznoj_antresol_na_liste_i_vysota_gemini(tmp_path, sheet, monkeypatch):
    """Задание /try: план одного уровня с лестницей, на листе «антресоль» → лестница осталась; высоты у Opus нет → «h=2,73» Gemini в 3D."""
    monkeypatch.setattr(te, 'gemini_podpisi', lambda ctx: 'Холл\nантресоль')
    monkeypatch.setattr(te, 'gemini_potolok', lambda ctx: 'h=2,73')
    p = TPP.with_level(stairs=[{'id': 's1', 'from': [0, 0], 'to': [0, 3], 'width': 1, 'steps': 14}])
    res, pc, _ = TPP._run(tmp_path, sheet, monkeypatch, p)
    assert len(pc['levels'][0]['stairs']) == 1 and res['ceilingCm'] == 273.0


def test_minus_skvoznoj_bez_slov_lestnica_ubrana(tmp_path, sheet, monkeypatch):
    monkeypatch.setattr(te, 'gemini_podpisi', lambda ctx: 'Холл\nКухня')
    p = TPP.with_level(stairs=[{'id': 's1', 'from': [0, 0], 'to': [0, 3], 'width': 1, 'steps': 14}])
    _res, pc, _ = TPP._run(tmp_path, sheet, monkeypatch, p)
    assert pc['levels'][0]['stairs'] == []
