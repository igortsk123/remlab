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

R = NP.rules()                                                                            # действующие правила (файл) — только для проверок самого файла
R_OFF = copy.deepcopy(R)                                                                  # второй путь kind_refusal ВЫКЛ — явно, чтобы тесты двух голосов не зависели от файла
R_OFF['kind_refusal']['enabled'] = False
R_ON = copy.deepcopy(R)                                                                   # ВКЛ — тоже явно: оба положения проверяются при любом значении в файле
R_ON['kind_refusal']['enabled'] = True
KOD_NE ={'ne_plan': True, 'photo': False, 'why': 'похоже, не план: …'}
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
    assert L6.VERSIYA.startswith('labels9-') and L6.FAIL == 'labels6-try'   # 8c = 8b + концы размеров (T-20261207-16); имена файлов прежние
    assert z7.startswith('STEP 0 - IS THIS AN APARTMENT FLOOR PLAN?') and z7.endswith('at most 8 words, in Russian.')
    z8c = L6.zadanie('labels8c-try')
    assert 'plan: "unsure"' not in z8c and '`"unsure"`, не `"no"`' in L6.PROMPT           # v3: то же правило словами владельца
    for z in (z7, z8c):                                              # «план ли это» — первым и в 8b
        assert z.startswith('STEP 0') and z.index('STEP 0') < z.index('This is a real-estate floor plan sheet') < z.index('ANSWER FORMAT ADDITION')
    for frag in ('plan = "unsure", never "no"', 'a wrong "no" turns a real customer away', 'no text at all (walls only - no names, no numbers)'):
        assert frag in z8c, frag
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
    rules = R_OFF if rules is None else rules                                            # по умолчанию — два голоса, второй путь выкл (независимо от файла правил)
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


def test_vyklyuchatel_vtorogo_puti_oba_polozheniya_nezavisimo_ot_fajla():
    ke = R['kind_refusal']
    assert isinstance(ke['enabled'], bool) and ke['_why'] and ke['kinds'] == ['screenshot', 'document', 'map', 'room_photo']   # список kind — как решено, не расширять; значение выключателя в файле — решение директора
    only_reader = ans(plan='no', kind='screenshot', rooms=False)
    assert decide(KOD_PLAN, only_reader, R_OFF)['otkaz'] is False                        # ВЫКЛ: читатель «нет» + kind экран, код «план» → не отказ
    on = R_ON                                                                             # ВКЛ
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
    monkeypatch.setattr(NP, 'rules', lambda path=None: R_OFF)                              # два голоса; значение выключателя в файле правил тест не задевает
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
    monkeypatch.setattr(NP, 'rules', lambda path=None: R_OFF)                              # два голоса, второй путь выкл (при ВКЛ читатель «нет» + kind экран отказал бы и без кода — см. тест ниже)
    ctx = _ctx(tmp_path)
    tab = te.komnaty_step(ctx, {'rooms': [], 'dims': [], 'totals': []}, lambda c: ans(plan='no', kind='screenshot', rooms=False), lambda c, l: None, kod=lambda c: 1 / 0)
    assert tab is not None and tab['ne_plan']['otkaz'] is False and tab['ne_plan']['kod'] is None
    tab = te.komnaty_step(ctx, {'rooms': [], 'dims': [], 'totals': []}, lambda c: None, lambda c, l: None, kod=lambda c: KOD_NE)     # читатель не ответил — отказа нет
    assert tab['chitatel'] == 'labels5' and tab['ne_plan']['otkaz'] is False


# ── второй путь kind_refusal: ВКЛ и ВЫКЛ проверяются явно (R_ON / R_OFF), при любом значении выключателя в файле правил (T-ne-plan-merka, ответы советника 105) ─────────

@pytest.mark.parametrize('kind', ['screenshot', 'document', 'map', 'room_photo'])
@pytest.mark.parametrize('kod', [KOD_NE, KOD_PLAN], ids=['kod-ne-plan', 'kod-plan'])
def test_kind_refusal_vkl_net_i_kind_iz_spiska_otkaz_dazhe_esli_kod_skazal_plan(kind, kod):
    l6 = ans(plan='no', kind=kind, rooms=False)
    d = decide(kod, l6, R_ON)
    assert d['otkaz'] is True and d['put'] == ('kod+chitatel' if kod is KOD_NE else 'kind')     # код «план» → путь по kind; код «не план» → прежний путь двух голосов
    assert decide(kod, l6, R_OFF)['otkaz'] is (kod is KOD_NE)                                  # ВЫКЛ — как раньше: без «не план» кода отказа нет


@pytest.mark.parametrize('kind', ['floor_plan', 'photo_of_floor_plan', 'screenshot_with_floor_plan', 'render_3d'])
@pytest.mark.parametrize('rules', [R_OFF, R_ON], ids=['vykl', 'vkl'])
def test_nastoyashchij_list_ne_otkaz_pri_vkl_i_vykl(kind, rules):
    for kod in (KOD_PLAN, KOD_NE):                                                             # в т.ч. когда код ложно сказал «не план» (kazan-14248123 в мерке)
        assert decide(kod, ans(plan='yes', kind=kind, rooms=True), rules)['otkaz'] is False
    assert decide(KOD_PLAN, ans(plan='yes', kind=kind, rooms=False), rules)['otkaz'] is False   # пустое чтение без «не план» кода — не отказ
    assert decide(KOD_PLAN, ans(plan='no', kind=kind, rooms=False), rules)['otkaz'] is False    # «нет» при положительном kind = «не уверен» — не отказ даже при ВКЛ
    assert decide(KOD_PLAN, ans(plan='unsure', kind=kind, rooms=False), rules)['otkaz'] is False


@pytest.mark.parametrize('kind', ['other', 'site_plan', 'building_floor'])
def test_kind_refusal_vkl_net_s_kind_ne_iz_spiska_ne_otkaz(kind):
    l6 = ans(plan='no', kind=kind, rooms=False)
    assert decide(KOD_PLAN, l6, R_ON)['otkaz'] is False                                        # kind не из списка (список НЕ расширяем) — второго пути нет
    assert decide(KOD_PLAN, l6, R_OFF)['otkaz'] is False
    assert decide(KOD_NE, l6, R_ON)['otkaz'] is True                                           # прежний путь двух голосов от выключателя не зависит


def test_kind_refusal_vkl_komnaty_step_otkaz_po_kind_bez_koda_i_pri_sboe_koda(tmp_path, monkeypatch):
    import try_etazhi as te
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    monkeypatch.setattr(NP, 'rules', lambda path=None: R_ON)
    ctx = _ctx(tmp_path)
    empty = {'rooms': [], 'dims': [], 'totals': []}
    tab = te.komnaty_step(ctx, empty, lambda c: ans(plan='no', kind='document', rooms=False), lambda c, l: None, kod=lambda c: KOD_PLAN)
    assert tab['ne_plan']['otkaz'] is True and tab['ne_plan']['put'] == 'kind' and any('второй путь' in x for x in tab['ne_plan']['zhurnal'])
    tab = te.komnaty_step(ctx, empty, lambda c: ans(plan='no', kind='screenshot', rooms=False), lambda c, l: None, kod=lambda c: 1 / 0)   # сбой кода листа: голос читателя + kind решают
    assert tab['ne_plan']['otkaz'] is True and tab['ne_plan']['kod'] is None
    ok = te.komnaty_step(ctx, empty, lambda c: {**ans(plan='yes', kind='floor_plan'), 'plan': 'yes'}, lambda c, l: None, kod=lambda c: KOD_PLAN)   # −контроль: настоящий лист — таблица, не отказ
    assert ok['ne_plan']['otkaz'] is False and [r['nazvanie'] for r in ok['stroki']] == ['Кухня']


# ответы читателя из мерки на настоящих листах: (класс, код «не план», plan, kind, чтение пустое) → сколько листов. Класс da10 — 10 «да» директора (макет экрана с планом внутри),
# net90 — 90 «нет», real57 — 57 настоящих листов (24 трудных). Картинок и номеров листов в фикстуре нет, только ответы (цикл 2 и цикл 3, T-ne-plan-merka).
MERKA = {
    ('da10', 0, 'yes', 'screenshot_with_floor_plan', 0): 5,
    ('da10', 1, 'yes', 'screenshot_with_floor_plan', 0): 5,
    ('net90', 0, 'no', 'building_floor', 1): 2,
    ('net90', 0, 'no', 'document', 1): 9,
    ('net90', 0, 'no', 'map', 1): 4,
    ('net90', 0, 'no', 'other', 1): 8,
    ('net90', 0, 'no', 'room_photo', 1): 17,
    ('net90', 0, 'no', 'screenshot', 1): 6,
    ('net90', 0, 'no', 'site_plan', 1): 3,
    ('net90', 0, 'yes', 'floor_plan', 0): 1,
    ('net90', 1, 'no', 'document', 1): 3,
    ('net90', 1, 'no', 'map', 1): 2,
    ('net90', 1, 'no', 'room_photo', 1): 1,
    ('net90', 1, 'no', 'screenshot', 1): 32,
    ('net90', 1, 'yes', 'screenshot_with_floor_plan', 0): 2,
    ('real57', 0, 'yes', 'floor_plan', 0): 23,
    ('real57', 0, 'yes', 'floor_plan', 1): 3,
    ('real57', 0, 'yes', 'photo_of_floor_plan', 0): 28,
    ('real57', 0, 'yes', 'render_3d', 0): 1,
    ('real57', 0, 'yes', 'render_3d', 1): 1,
    ('real57', 1, 'yes', 'photo_of_floor_plan', 0): 1,
}


def _otkazov(rules, klass):
    n = 0
    for (c, kod, plan, kind, pusto), cnt in MERKA.items():
        if c == klass and decide(KOD_NE if kod else KOD_PLAN, ans(plan=plan, kind=kind, rooms=not pusto), rules)['otkaz']:
            n += cnt
    return n


def test_kind_refusal_na_otvetah_merki_vkl_vykl():
    assert [sum(v for k, v in MERKA.items() if k[0] == c) for c in ('da10', 'net90', 'real57')] == [10, 90, 57]
    assert (_otkazov(R_OFF, 'net90'), _otkazov(R_ON, 'net90')) == (38, 74)                      # «нет» директора: связка двух голосов 38 из 90, со вторым путём 74 из 90
    assert (_otkazov(R_OFF, 'da10'), _otkazov(R_ON, 'da10')) == (0, 0)                          # 10 «да»: ложных отказов нет ни при ВЫКЛ, ни при ВКЛ
    assert (_otkazov(R_OFF, 'real57'), _otkazov(R_ON, 'real57')) == (0, 0)                      # 57 настоящих листов (в т.ч. kazan-14248123 с ложным «не план» кода): 0 ложных




# ── партнёр API: «нет» читателя — отказ одним голосом (план partner-api-01 v4, TG 4851 ❓306) ───────────────────────────────────────────────

def _partner(kod, l6, rules=None, partner=True):
    rules = R if rules is None else rules
    return NP.reshenie(kod, NP.chitatel_plan(l6, rules), l6, rules, partner=partner)


def test_partner_net_odin_golos_otkaz_ne_uveren_i_polozhitelnyj_kind_net():
    pr = R['partner_refusal']
    assert pr['enabled'] is True and 'TG 4851' in pr['_why']
    for kod in (KOD_PLAN, None, KOD_NE):                                                  # код «план», кода нет, код «не план» — решает читатель
        d = _partner(kod, ans(plan='no', kind='other', rooms=True))
        assert d['otkaz'] is True and d['put'] == 'partner' and any('партнёр' in x for x in d['zhurnal']), kod
    assert _partner(KOD_PLAN, ans(plan='unsure', kind='other', rooms=False))['otkaz'] is False       # «не уверен» не отказывает
    assert _partner(KOD_NE, ans(plan='no', kind='floor_plan', rooms=False))['put'] != 'partner'        # «нет» при положительном kind → «не уверен»
    assert _partner(KOD_PLAN, ans(plan='yes', kind='floor_plan'))['otkaz'] is False                 # −контроль: план
    assert _partner(KOD_PLAN, ans(plan='no', kind='other'), partner=False)['otkaz'] is False        # −контроль: человек /try — прежние два голоса
    off = copy.deepcopy(R)
    off['partner_refusal']['enabled'] = False
    assert _partner(KOD_PLAN, ans(plan='no', kind='other'), off)['otkaz'] is False                  # откат одной строкой


def test_partner_na_otvetah_merki():
    n = {c: sum(cnt for (k, kod, plan, kind, pusto), cnt in MERKA.items()
                if k == c and _partner(KOD_NE if kod else KOD_PLAN, ans(plan=plan, kind=kind, rooms=not pusto))['otkaz']) for c in ('da10', 'net90', 'real57')}
    assert n == {'da10': 0, 'net90': 87, 'real57': 0}                                     # «нет» 87 из 90 (3 — «yes» читателя), ложных отказов 0 из 57 и 0 из 10


def test_partner_komnaty_step_beryot_priznak_iz_ctx(tmp_path, monkeypatch):
    import try_etazhi as te
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    ctx = _ctx(tmp_path)
    no = lambda c: ans(plan='no', kind='other', rooms=True)                              # noqa: E731
    assert te.komnaty_step(ctx, ROOMS, no, lambda c, l: None, kod=lambda c: KOD_PLAN)['ne_plan']['otkaz'] is False   # без признака — человек
    ctx.partner = True
    tab = te.komnaty_step(ctx, ROOMS, no, lambda c, l: None, kod=lambda c: KOD_PLAN)
    assert tab['ne_plan']['otkaz'] is True and tab['ne_plan']['put'] == 'partner'


# ── включение второго пути (решение советника 105, TG 2380) и счётчик «вероятно ложных» ────────────────────────────────────────────────────────────

def test_kind_refusal_vkljuchen_v_pravilah_s_pochemu_spisok_kind_ne_izmenen():
    ke = R['kind_refusal']
    assert ke['enabled'] is True and ke['kinds'] == ['screenshot', 'document', 'map', 'room_photo']
    assert '74' in ke['_why'] and '0/67' in ke['_why'] and '105' in ke['_why'] and 'enabled' in ke['_why']          # мерка, решение, откат — слова в самом правиле
    assert decide(KOD_PLAN, ans(plan='no', kind='room_photo', rooms=False), R)['put'] == 'kind'                    # действующие правила (файл): фото комнаты → отказ путём kind


def _zadanie(base, jid, put, kind, poprobyval=False, gotovo=False, age_h=0.0, plan='no'):
    import os
    d = Path(base) / jid / 'a1-000000'
    d.mkdir(parents=True)
    doc = {'chitatel_plan': {'plan': plan, 'plan_raw': plan, 'kind': kind, 'what': 'x'}, 'ne_plan': {'otkaz': put is not None, 'put': put, 'kod': {'ne_plan': put == 'kod+chitatel', 'photo': False, 'why': ''}, 'zhurnal': []}}
    if poprobyval:
        doc.update({'poprobyval': True, 'itog': 'не план, попробовал'})
    z = d / 'ne-plan-zhurnal.json'
    z.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    if gotovo:
        (d / 'result.json').write_text('{}', encoding='utf-8')
    t = __import__('time').time() - age_h * 3600
    os.utime(z, (t, t))


def test_schetchik_stroka_kind_obojdeno_veroyatno_lozhnyh(tmp_path):
    import ne_plan_schetchik as SC
    _zadanie(tmp_path, 'j1', 'kind', 'room_photo')                                                  # отказ путём kind, человек не нажимал
    _zadanie(tmp_path, 'j2', 'kind', 'document', poprobyval=True)                                   # обойдён, до плана не дошло — настоящий «не план»
    _zadanie(tmp_path, 'j3', 'kod+chitatel', 'screenshot', poprobyval=True, gotovo=True)            # ложный первого пути
    _zadanie(tmp_path, 'j4', None, 'floor_plan', plan='yes')                                        # не отказ — в счёт не идёт
    _zadanie(tmp_path, 'j5', 'kind', 'map', poprobyval=True, gotovo=True, age_h=30)                 # старше суток — вне окна
    s = SC.schet(SC.zapisi(tmp_path))
    assert (s['otkazov'], s['kind'], s['obojdeno'], s['veroyatno_lozhnyh'], s['lozhnyh_kind'], s['otkat']) == (3, 2, 2, 1, 0, False)
    assert SC.stroka(s) == 'отказов 3, из них путём kind 2, обойдено 2, вероятно ложных 1 (из них путём kind 0) за 24 ч'
    assert [x['zadanie'] for x in s['lozhnye']] == ['j3']


def test_schetchik_porog_otkata_dva_lozhnyh_kind_za_sutki(tmp_path):
    import ne_plan_schetchik as SC
    _zadanie(tmp_path, 'a', 'kind', 'screenshot', poprobyval=True, gotovo=True)
    assert SC.schet(SC.zapisi(tmp_path))['otkat'] is False                                          # один ложный — ещё нет
    _zadanie(tmp_path, 'b', 'kind', 'document', poprobyval=True, gotovo=True)
    s = SC.schet(SC.zapisi(tmp_path))
    assert s['lozhnyh_kind'] == 2 and s['otkat'] is True and 'ПОРОГ ОТКАТА' in SC.stroka(s)
    assert SC.main([str(tmp_path)]) == 3                                                            # код выхода 3 — сторож может откатить по нему


def test_schetchik_odin_lozhnyj_iz_20_ne_otkat_lozhnye_pervogo_puti_porog_ne_dvigayut(tmp_path):
    import ne_plan_schetchik as SC
    s = SC.schet([{'zadanie': str(i), 'put': 'kind', 'kind': 'screenshot', 'plan': 'no', 'kod': 'план', 'poprobyval': i == 0, 'gotovo': i == 0, 'mtime': 0} for i in range(20)])
    assert s['kind'] == 20 and s['lozhnyh_kind'] == 1 and s['otkat'] is False                      # 1/20 = 5 % — не больше 5 %, и L < 2
    z = [{'zadanie': str(i), 'put': 'kind', 'kind': 'screenshot', 'plan': 'no', 'kod': 'план', 'poprobyval': False, 'gotovo': False, 'mtime': 0} for i in range(25)]
    z += [{'zadanie': 'x', 'put': 'kod+chitatel', 'kind': 'screenshot', 'plan': 'no', 'kod': 'не план', 'poprobyval': True, 'gotovo': True, 'mtime': 0}] * 5   # ложные ПЕРВОГО пути порог kind не двигают
    s = SC.schet(z)
    assert s['kind'] == 25 and s['veroyatno_lozhnyh'] == 5 and s['lozhnyh_kind'] == 0 and s['otkat'] is False
    assert SC.schet([])['otkat'] is False and SC.main([str(tmp_path / 'net-takoj-papki')]) == 0     # пустая база — строка с нулями, не ошибка
