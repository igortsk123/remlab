"""«Это не план» для /try (T-try-ne-plan; ответы советника 96 и 97; владелец TG 2253–2262).
Задание читателя `labels7-try` (порядок, версия, имена файлов), разбор plan/kind/what, два голоса (код листа + читатель) → отказ, выключатель второго пути
(оба положения), ступень 0 «похоже, не план» на синтетике, справка в kachestvo_lista, таблица пуста при «нет». Сети, модели и замороженных листов в тесте нет;
настоящие снимки владельца (на DEV, в CI их нет) — отдельный тест с пропуском."""
import copy
import glob
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(2, str(ROOT / 'tools' / 'ops'))
import ne_plan as NP  # noqa: E402
import reader_labels6_try as L6  # noqa: E402

R = NP.rules()
KOD_NE = {'ne_plan': True, 'photo': False, 'why': 'похоже, не план: …'}
KOD_PLAN = {'ne_plan': False, 'photo': False, 'why': ''}
ROOMS = {'rooms': [{'name': 'Кухня', 'area_text': '9,8', 'area_m2': 9.8, 'pt': [1, 1], 'type': 'kitchen'}], 'dims': [], 'totals': []}
EMPTY = {'rooms': [], 'dims': [], 'totals': []}


def ans(plan=..., kind='screenshot', rooms=True, **kw):
    d = {'kind': kind, 'what': 'снимок экрана', **(ROOMS if rooms else EMPTY), **kw}
    d = {k: v for k, v in d.items() if k != 'plan'}
    if plan is not ...:
        d = {'plan': plan, **d}
    return d


# ── задание читателя ─────────────────────────────────────────────────────────────────────────────────────────

def test_zadanie_labels7_poryadok_versiya_imena_failov():
    z7 = L6.zadanie('labels7-try')                                  # labels7-try — по-прежнему в словаре (откат одной строкой VERSIYA)
    assert z7 == L6.PROVERKA_PLANA + L6.ZAPRETY_A8 + L6.PROMPT_LABELS5 + L6.FORMAT_PLANA
    assert L6.VERSIYA == 'labels8b-try' and L6.FAIL == 'labels6-try'   # включено 8b (совет 106 § 2.1); имена файлов прежние
    assert z7.startswith('STEP 0 - IS THIS AN APARTMENT FLOOR PLAN?') and z7.endswith('at most 8 words, in Russian.')
    for z in (z7, L6.PROMPT):                                        # «план ли это» — первым и в живом 8b
        assert z.startswith('STEP 0') and z.index('STEP 0') < z.index('This is a real-estate floor plan sheet') < z.index('ANSWER FORMAT ADDITION')
    for frag in ('plan = "unsure", never "no"', 'a wrong "no" turns a real customer away', 'no text at all (walls only - no names, no numbers)'):
        assert frag in L6.PROMPT, frag
    for k in ('floor_plan', 'photo_of_floor_plan', 'screenshot_with_floor_plan', 'render_3d', 'screenshot', 'room_photo', 'document', 'map', 'site_plan', 'building_floor', 'other'):
        assert k in L6.FORMAT_PLANA, k


def test_chitatel_pishet_faily_pod_prezhnimi_imenami_i_versiya_v_trasse(tmp_path):
    from PIL import Image
    (tmp_path / 'p' / 'a-1').mkdir(parents=True)
    Image.new('RGB', (40, 30), 'white').save(tmp_path / 'p' / 'a-1' / 'plan.png')
    asked = []

    def chat(model, msg, **kw):
        asked.append(msg[0]['content'][0]['text'])
        return {'choices': [{'message': {'content': json.dumps({'plan': 'no', 'kind': 'screenshot', 'what': 'экран', 'rooms': [], 'dims': [], 'totals': []})},
                             'finish_reason': 'stop'}], 'usage': {'cost': 0.003}}
    out = tmp_path / 'o'
    assert L6.main(['--cap', '0.30', '--plans', str(tmp_path / 'p'), '--out', str(out), 'a-1'], chat=chat) == 0
    assert asked == [L6.PROMPT]
    assert json.loads((out / 'a-1' / 'labels6-try.json').read_text(encoding='utf-8'))['plan'] == 'no'                # имя файла прежнее
    assert (out / 'a-1' / 'raw-T-labels6-try.txt').exists() and (out / 'ledger-labels6-try.jsonl').exists()
    s = json.loads((out / 'a-1' / 'trace-try.jsonl').read_text(encoding='utf-8'))
    assert (s['promptId'], s['promptVersion']) == ('labels6-try', L6.VERSIYA)                                         # имя шага прежнее, версия — живая
    assert json.loads((out / 'a-1' / 'calls.jsonl').read_text(encoding='utf-8'))['versiya'] == L6.VERSIYA


# ── разбор plan / kind / what ───────────────────────────────────────────────────────────────────────────────

def test_razbor_staryj_otvet_bez_plan_eto_da():
    c = NP.chitatel_plan({'rooms': [], 'dims': [], 'totals': []})
    assert c['plan'] == 'yes' and c['zhurnal'] == []
    assert NP.chitatel_plan(None)['plan'] == 'yes'


def test_razbor_znachenie_ne_iz_treh_eto_ne_uveren():
    for v in ('maybe', '', None, 5, ['no']):
        c = NP.chitatel_plan(ans(plan=v))
        assert c['plan'] == 'unsure' and c['zhurnal'], v
    assert NP.chitatel_plan(ans(plan=' NO '))['plan'] == 'no'                    # регистр и пробелы — как есть «нет»


def test_razbor_net_pri_polozhitelnom_kind_eto_ne_uveren_i_stroka_v_zhurnal():
    for k in R['positive_kinds']:
        c = NP.chitatel_plan(ans(plan='no', kind=k))
        assert c['plan'] == 'unsure' and 'противоречие' in c['zhurnal'][0] and c['plan_raw'] == 'no' and c['kind'] == k
    assert NP.chitatel_plan(ans(plan='no', kind='room_photo'))['plan'] == 'no'    # −контроль: «нет» при отрицательном kind остаётся «нет»
    assert NP.chitatel_plan(ans(plan='yes', kind='floor_plan'))['plan'] == 'yes'


# ── решение: два голоса ─────────────────────────────────────────────────────────────────────────────────────

def decide(kod, l6, rules=None):
    return NP.reshenie(kod, NP.chitatel_plan(l6, rules), l6, rules)


def test_otkaz_kod_i_chitatel_net():
    d = decide(KOD_NE, ans(plan='no', kind='screenshot', rooms=False))
    assert d['otkaz'] is True and d['put'] == 'kod+chitatel'


def test_otkaz_kod_i_chtenie_pustoe():
    d = decide(KOD_NE, ans(plan='yes', kind='floor_plan', rooms=False))
    assert d['otkaz'] is True and d['put'] == 'kod+chitatel'
    assert decide(KOD_NE, ans(plan='unsure', kind='other', rooms=False))['otkaz'] is True        # «не уверен» + пусто + код — отказ; одно «не уверен» — нет (ниже)


def test_ne_otkaz_odin_golos_i_stroka_v_zhurnal():
    d = decide(KOD_NE, ans(plan='yes', kind='floor_plan', rooms=True))                   # код «не план», читатель «план» с комнатами → не отказ
    assert d['otkaz'] is False and any('расхождение' in x for x in d['zhurnal'])
    d = decide(KOD_PLAN, ans(plan='no', kind='screenshot', rooms=False))                  # читатель «нет», код «план» → не отказ (путь по kind выключен)
    assert d['otkaz'] is False and any('расхождение' in x for x in d['zhurnal'])
    assert decide(KOD_NE, ans(plan='unsure', kind='other', rooms=True))['otkaz'] is False  # «не уверен» с комнатами — отказа нет


def test_ne_otkaz_bez_koda_i_kontrol_oba_govoryat_plan():
    assert decide(None, ans(plan='no', kind='screenshot', rooms=False))['otkaz'] is False   # кода нет (сбой, листа нет) — двух голосов нет
    d = decide(KOD_PLAN, ans(plan='yes', kind='floor_plan'))                              # −контроль: оба «план» — не отказ, журнал пуст
    assert d['otkaz'] is False and d['zhurnal'] == []
    assert NP.reshenie(KOD_NE, NP.chitatel_plan(None), None)['otkaz'] is False            # читатель не ответил (None) — «чтение пустое» не считается


def test_foto_red5_tozhe_golos_koda():
    assert decide({'ne_plan': False, 'photo': True, 'why': ''}, ans(plan='no', kind='room_photo', rooms=False))['otkaz'] is True


def test_vyklyuchatel_vtorogo_puti_po_umolchaniyu_vykl_i_oba_polozheniya():
    ke = R['kind_refusal']
    assert ke['enabled'] is False and ke['_why'] and ke['kinds'] == ['screenshot', 'document', 'map', 'room_photo']
    only_reader = ans(plan='no', kind='screenshot', rooms=False)
    assert decide(KOD_PLAN, only_reader)['otkaz'] is False                                # ВЫКЛ: читатель «нет» + kind экран, код «план» → не отказ
    on = copy.deepcopy(R)
    on['kind_refusal']['enabled'] = True                                                  # ВКЛ — одной строкой
    d = decide(KOD_PLAN, only_reader, on)
    assert d['otkaz'] is True and d['put'] == 'kind' and any('второй путь' in x for x in d['zhurnal'])
    for k in ('document', 'map', 'room_photo'):
        assert decide(KOD_PLAN, ans(plan='no', kind=k, rooms=False), on)['otkaz'] is True, k
    assert decide(KOD_PLAN, ans(plan='no', kind='other', rooms=False), on)['otkaz'] is False      # kind не из списка — нет
    assert decide(KOD_PLAN, ans(plan='unsure', kind='screenshot', rooms=False), on)['otkaz'] is False   # «не уверен» никогда не отказывает
    assert decide(KOD_PLAN, ans(plan='yes', kind='screenshot', rooms=False), on)['otkaz'] is False
    assert decide(KOD_PLAN, ans(plan='no', kind='site_plan', rooms=False), on)['otkaz'] is False


def test_pravila_s_pochemu():
    assert R['_why'] and R['not_plan_like']['_why'] and R['not_plan_like']['kind'] == 'info' and R['_why_photo'] and R['_why_positive']


# ── ступень 0 на синтетике ──────────────────────────────────────────────────────────────────────────────────

def _cv():
    cv2 = pytest.importorskip('cv2')
    return cv2, pytest.importorskip('numpy')


def _plan(cv2, np):
    img = np.full((960, 1400, 3), 245, np.uint8)
    x0, y0, x1, y1 = 150, 110, 1250, 850
    for p, q in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        cv2.line(img, p, q, (20, 20, 20), 8)
    for (a, b, c, d) in ((520, y0, 520, 520), (x0, 520, 900, 520), (900, y0, 900, y1), (520, 520, 520, y1), (900, 600, x1, 600)):
        cv2.line(img, (a, b), (c, d), (20, 20, 20), 8)
    for i, (cx, cy) in enumerate([(200, 260), (580, 260), (950, 260), (200, 680), (580, 680), (960, 700), (960, 400), (300, 190), (700, 190), (1050, 190)]):
        cv2.putText(img, '%.1f m2' % (10 + i * 1.7), (cx, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (20, 20, 20), 2)
    return img


def _screen(cv2, np, h=1600, w=720):
    img = np.full((h, w, 3), 250, np.uint8)
    cv2.rectangle(img, (0, 0), (w, 110), (200, 90, 30), -1)
    rng = np.random.RandomState(3)
    y = 150
    while y < h - 200:
        for _ in range(int(rng.randint(2, 5))):
            cv2.putText(img, 'Lorem ipsum dolor sit amet %d' % int(rng.randint(1000)), (40, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (30, 30, 30), 2)
            y += 38
        y += 40
    cv2.rectangle(img, (0, h - 120), (w, h), (40, 40, 40), -1)
    return img


def test_stupen0_plan_ne_pojman_snimok_ekrana_pojman_i_kontroli():
    cv2, np = _cv()
    fp = NP.ne_plan_features(_plan(cv2, np))
    assert NP.not_plan_like(fp)[0] is False and fp['frame'] >= 0.6, fp               # план с подписями: каркас есть → не «не план»
    fs = NP.ne_plan_features(_screen(cv2, np))
    ok, why = NP.not_plan_like(fs)
    assert ok is True and 'похоже, не план' in why, fs
    weak = copy.deepcopy(R['not_plan_like'])
    weak['min_char_share'] = 1.01
    assert NP.not_plan_like(fs, weak)[0] is False                                    # −контроль: порог букв выше 1 — снимок не пойман
    blank = np.full((1000, 1000, 3), 250, np.uint8)
    cv2.line(blank, (100, 300), (900, 300), (30, 30, 30), 6)
    cv2.line(blank, (100, 700), (800, 720), (30, 30, 30), 6)
    fb = NP.ne_plan_features(cv2.GaussianBlur(blank, (0, 0), 2.0))
    assert NP.not_plan_like(fb)[0] is False                                          # нет каркаса, но и букв нет — не пойман
    big = np.full((1800, 2400, 3), 250, np.uint8)
    p = _plan(cv2, np)
    big[700:700 + p.shape[0], 500:500 + p.shape[1]] = p
    assert NP.not_plan_like(NP.ne_plan_features(big))[0] is False                    # план на большом белом поле
    z = NP.ne_plan_features(np.zeros((300, 300, 3), np.uint8))
    assert all(isinstance(z[k], float) for k in ('frame', 'frame_fill', 'char_share'))   # чёрный кадр не падает


def test_spravka_v_kachestvo_lista_info_i_verdikt_ne_menyaet():
    cv2, np = _cv()
    import kachestvo_lista as K
    d = K.classify_image(_screen(cv2, np), K.load_rules())
    f = [x for x in d['flags'] if x['key'] == 'not_plan_like']
    assert len(f) == 1 and f[0]['kind'] == 'info' and 'похоже, не план' in f[0]['why']
    plan = K.classify_image(_plan(cv2, np), K.load_rules())
    assert not [x for x in plan['flags'] if x['key'] == 'not_plan_like']
    keys = {x['key'] for x in d['flags'] if x['key'] != 'not_plan_like'}
    again = K.verdict(d['features'], K.load_rules())                                 # вердикт считается без справки — тот же, что в d
    assert again['verdict'] == d['verdict'] and {x['key'] for x in again['flags']} == keys
    got = NP.kod_govorit(_screen(cv2, np))
    assert got['ne_plan'] is True and got['photo'] is False and 'похоже, не план' in got['why']
    assert NP.kod_govorit(_plan(cv2, np))['ne_plan'] is False


# ── настоящие снимки владельца (только DEV; в CI их нет) ───────────────────────────────────────────────────────

TRIAL = Path('/home/pakar/remlab-logs/trial')


def _input(jid):
    g = sorted(glob.glob(str(TRIAL / jid / '*' / 'input.*')))                       # <задание>/<попытка a1-…>/input.*
    return g[0] if g else None


@pytest.mark.skipif(not _input('x7XHQ1N--a8fjFtVRkasNg') or not _input('PRMNlujZOHUso3q2ImJvxQ'), reason='снимков владельца на этой машине нет (CI)')
def test_snimok_vladelca_otkaz_i_plan_prmnl_ne_otkaz():
    cv2 = pytest.importorskip('cv2')
    own = cv2.imread(_input('x7XHQ1N--a8fjFtVRkasNg'), cv2.IMREAD_COLOR)
    pl = cv2.imread(_input('PRMNlujZOHUso3q2ImJvxQ'), cv2.IMREAD_COLOR)
    ko, kp = NP.kod_govorit(own), NP.kod_govorit(pl)
    assert ko['ne_plan'] is True and kp['ne_plan'] is False, (ko, kp)
    no = ans(plan='no', kind='screenshot', rooms=False)
    assert decide(ko, no)['otkaz'] is True                                           # снимок владельца: код + читатель «нет» → отказ
    assert decide(kp, no)['otkaz'] is False                                          # план PRMNl: даже при «нет» читателя код «план» → не отказ


# ── таблица комнат при «нет» и запись в komnaty.json ─────────────────────────────────────────────────────────

def _ctx(tmp_path):
    sheet = tmp_path / 'sheet.png'
    sheet.write_bytes(b'x')
    return SimpleNamespace(wd=tmp_path, sheet=sheet, listing_text='', vdir=tmp_path / 'nosnap', runs_base=None, t={}, run=tmp_path / 'run', sid='try-1')


def test_net_s_komnatami_tablica_pustaya_i_chitatel_plan_v_komnaty_json(tmp_path, monkeypatch):
    import try_etazhi as te
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    ctx = _ctx(tmp_path)
    l5 = {'rooms': [], 'dims': [], 'totals': []}
    l6 = {'plan': 'no', 'kind': 'screenshot', 'what': 'снимок экрана', **ROOMS}                                                        # модель вписала комнату вопреки заданию
    tab = te.komnaty_step(ctx, l5, lambda c: l6, lambda c, l: None, kod=lambda c: KOD_NE)
    assert tab['stroki'] == []                                                          # «нет» + комнаты → таблица пустая, вписанное не берётся
    got = json.loads((tmp_path / 'komnaty.json').read_text(encoding='utf-8'))
    assert got['chitatel_plan'] == {'plan': 'no', 'plan_raw': 'no', 'kind': 'screenshot', 'what': 'снимок экрана'}
    assert got['ne_plan']['otkaz'] is True and got['ne_plan']['put'] == 'kod+chitatel' and got['ne_plan']['kod']['ne_plan'] is True
    assert json.loads((tmp_path / te.NE_PLAN_ZHURNAL).read_text(encoding='utf-8'))['ne_plan']['otkaz'] is True
    # −контроль: «да» с комнатой — таблица есть, отказа нет
    ok = te.komnaty_step(ctx, l5, lambda c: {**l6, 'plan': 'yes', 'kind': 'floor_plan'}, lambda c, l: None, kod=lambda c: KOD_PLAN)
    assert [r['nazvanie'] for r in ok['stroki']] == ['Кухня'] and ok['ne_plan']['otkaz'] is False


def test_sboj_koda_lista_ne_roniaet_tablicu_i_ne_otkaz(tmp_path, monkeypatch):
    import try_etazhi as te
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    ctx = _ctx(tmp_path)
    tab = te.komnaty_step(ctx, {'rooms': [], 'dims': [], 'totals': []}, lambda c: ans(plan='no', kind='screenshot', rooms=False), lambda c, l: None, kod=lambda c: 1 / 0)
    assert tab is not None and tab['ne_plan']['otkaz'] is False and tab['ne_plan']['kod'] is None
    tab = te.komnaty_step(ctx, {'rooms': [], 'dims': [], 'totals': []}, lambda c: None, lambda c, l: None, kod=lambda c: KOD_NE)     # читатель не ответил — отказа нет
    assert tab['chitatel'] == 'labels5' and tab['ne_plan']['otkaz'] is False
