"""Чтение кусками (tools/floorplan/kuski.py + opus_agent.build_message; T-20261201-kuski-kod, план try-podtyazhka-sten-01 § 13, владелец TG 2857).
Хороший молчит: ВЫКЛ — сообщение агенту прежнее байт в байт; мелкий лист — кусков нет; лист — первая картинка.
Плохой ловит: баннер → рамка по подписям, не весь лист; рамка накрывает подписи и касающиеся линии; куски покрывают рамку с перекрытием;
≤ 4 куска, сторона ≤ предела; подпись куска = вырез; нет подписей → маска; нет маски → весь лист. Без сети, без модели."""
import ast
import base64
import hashlib
import json
import os
import subprocess
import sys
import textwrap
import types

import cv2
import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'floorplan'))
import kuski as KU  # noqa: E402
import opus_agent as AG  # noqa: E402
import uvelich as UV  # noqa: E402

RU = UV.rules()
CAP = RU['gaps']['model_long_max']
PROMPT = 'PROMPT TEXT\n\nTrace apartment 1 of the 2 complete apartments on this sheet.'
IMG = b'\xff\xd8\xff\xe0fake-jpeg-bytes' * 50


def on_rules():
    r = KU.rules()
    r['on'] = True
    return r


def ref_build_message(prompt, img):
    """Копия build_message ДО кусков (opus_agent.py на c13ba1263) — эталон «ВЫКЛ = байт в байт»."""
    return {'type': 'user', 'message': {'role': 'user', 'content': [
        {'type': 'text', 'text': prompt},
        {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': base64.b64encode(img).decode()}}]}}


def wire(msg):
    """Байты, которые уходят программе (как opus_agent._run)."""
    return (json.dumps(msg, ensure_ascii=False) + '\n').encode('utf-8')


def plan_sheet(w, h, plan, t=None, photo=None, bg=(255, 255, 255)):
    """Лист: фон, план — прямоугольник стен plan=(x0, y0, x1, y1) с перегородками; photo — залитый тёмный прямоугольник (фото дома на баннере)."""
    a = np.full((h, w, 3), bg, np.uint8)
    x0, y0, x1, y1 = plan
    t = t or max(4, (x1 - x0) // 60)
    cv2.rectangle(a, (x0, y0), (x1, y1), (0, 0, 0), t)
    cv2.line(a, ((x0 + x1) // 2, y0), ((x0 + x1) // 2, y1), (0, 0, 0), t)
    cv2.line(a, (x0, (y0 + y1) // 2), ((x0 + x1) // 2, (y0 + y1) // 2), (0, 0, 0), t)
    if photo:
        cv2.rectangle(a, photo[:2], photo[2:], (40, 60, 120), -1)
    return a


def pts_in(plan, w, h, inset=0.3):
    """Точки подписей комнат (сетка 0–1000) внутри плана, отступ inset от стен — как ставит читатель подписей (центры комнат)."""
    x0, y0, x1, y1 = plan
    xs = (x0 + inset * (x1 - x0), x1 - inset * (x1 - x0))
    ys = (y0 + inset * (y1 - y0), y1 - inset * (y1 - y0))
    return [(1000.0 * x / w, 1000.0 * y / h) for x in xs for y in ys]


def inside(inner, outer, tol=0):
    return inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol


# ---------------- хороший молчит ----------------

def test_battle_file_is_off():
    """Боевой файл правил — ВЫКЛ (включение — после пробы, советника и слова владельца, § 13)."""
    assert KU.rules()['on'] is False


def test_off_no_pieces_and_message_byte_identical():
    a = plan_sheet(3000, 2000, (100, 100, 2900, 1900))
    pts = pts_in((100, 100, 2900, 1900), 3000, 2000)
    ks, meta = KU.dlya_modeli(Image.fromarray(a), {'k': 1.0}, pts)              # боевые правила: ВЫКЛ
    assert ks is None and meta['kuski_on'] is False and meta['kuski_n'] == 0
    for kus in (None, ks, {'kuski': []}):
        assert wire(AG.build_message(PROMPT, IMG, kus)) == wire(ref_build_message(PROMPT, IMG))
    assert hashlib.sha256(wire(AG.build_message(PROMPT, IMG))).hexdigest() == hashlib.sha256(wire(ref_build_message(PROMPT, IMG))).hexdigest()
    assert AG.kuski_rec(None) == {'kuski_n': 0}


def test_small_sheet_no_pieces():
    """Мелкий лист: uvelich уже ×4 — кусок дал бы ×1, новых точек нет → кусков нет, причина в мете."""
    a = plan_sheet(400, 320, (20, 20, 380, 300), t=4)
    ks, meta = KU.dlya_modeli(Image.fromarray(a), {'k': 4.0}, pts_in((20, 20, 380, 300), 400, 320), on_rules())
    assert ks is None and meta['kuski_n'] == 0 and meta['kuski_vyigrysh'] < 1.5 and 'выигрыш' in meta['kuski_pochemu']


def test_sheet_is_first_image_then_crops():
    a = plan_sheet(3000, 2000, (100, 100, 2900, 1900))
    ks, meta = KU.dlya_modeli(Image.fromarray(a), {'k': 1.0}, pts_in((100, 100, 2900, 1900), 3000, 2000), on_rules())
    assert ks and meta['kuski_n'] == len(ks['kuski']) >= 2
    c = AG.build_message(PROMPT, IMG, ks)['message']['content']
    assert c[0] == {'type': 'text', 'text': PROMPT + KU.PRIPISKA}
    assert c[1]['type'] == 'image' and base64.b64decode(c[1]['source']['data']) == IMG          # лист целиком — ПЕРВАЯ картинка
    for j, k in enumerate(ks['kuski']):
        assert c[2 + 2 * j] == {'type': 'text', 'text': k['podpis']} and k['podpis'].startswith('Crop %d/%d:' % (j + 1, len(ks['kuski'])))
        assert base64.b64decode(c[3 + 2 * j]['source']['data']) == k['data']
    assert len(c) == 2 + 2 * len(ks['kuski'])
    rec = AG.kuski_rec(ks)
    assert rec['kuski_n'] == len(ks['kuski']) and all('data' not in x and x['sha256'] == hashlib.sha256(k['data']).hexdigest() for x, k in zip(rec['kuski'], ks['kuski']))


# ---------------- плохой ловит ----------------

def test_banner_frame_by_labels_not_whole_sheet():
    """Баннер: план в углу, фото дома справа. Рамка — по подписям + линиям плана: весь план внутри, фото и пустой лист — снаружи."""
    w, h, plan = 3000, 1800, (120, 900, 1100, 1700)
    a = plan_sheet(w, h, plan, photo=(1700, 100, 2900, 1200))
    cv2.rectangle(a, (8, 8), (w - 9, h - 9), (0, 0, 0), 6)                    # рамка страницы во весь лист — внутри рамки плана её точек нет, не берём
    box, kak = KU.rama(a, pts_in(plan, w, h), on_rules(), RU)
    assert kak == 'подписи+линии'
    assert inside(plan, box)                                                  # весь план (и наружные стены) в рамке
    assert box[2] < 1700 and (box[2] - box[0]) * (box[3] - box[1]) < 0.35 * w * h   # фото и пустое — нет; не весь лист


def test_frame_grows_to_touching_walls():
    """Подписи — в середине комнат: рамка «подписи + 40 %» до наружных стен не достаёт, линии плана её дотягивают — и когда план во весь лист
    (габарит стен > 60 % листа, но линии редкие — не фон)."""
    w, h, plan = 2400, 2400, (200, 200, 2200, 2200)
    a = plan_sheet(w, h, plan)
    pts = pts_in(plan, w, h, inset=0.4)
    raw = KU.rama_podpisi(pts, w, h, on_rules())
    assert not inside(plan, raw)                                              # без дорастания план резался бы (как первая версия замера)
    box, _ = KU.rama(a, pts, on_rules(), RU)
    assert inside(plan, box) and all(inside((p[0] * w / 1000, p[1] * h / 1000) * 2, box) for p in pts)


def test_split_outer_wall_segments_kept():
    """Наружная стена разбита окнами и дверью на отдельные куски (как ekb-10804522): у куска «верх справа + правая стена» нет точек внутри рамки
    подписей, но габарит её задевает — берём, иначе рамка отрезает правую стену (первая правка 01.12 так и резала)."""
    w, h, t = 2400, 2400, 40
    a = np.full((h, w, 3), 255, np.uint8)
    for p, q in (((200, 200), (1300, 200)), ((200, 200), (200, 2200)), ((200, 2200), (1500, 2200)), ((1200, 200), (1200, 2200)),   # левая часть плана
                 ((1450, 200), (2200, 200)), ((2200, 200), (2200, 1100)),                                                           # верх справа + правая (за окном)
                 ((2200, 1250), (2200, 2200)), ((1650, 2200), (2200, 2200))):                                                       # правая низ + низ справа (за дверью)
        cv2.line(a, p, q, (0, 0, 0), t)
    plan = (200, 200, 2200, 2200)
    pts = pts_in(plan, w, h, inset=0.4)
    raw = KU.rama_podpisi(pts, w, h, on_rules())
    assert raw[2] < 2200 - t and raw[1] > 200 + t                              # рамка подписей правую стену не накрывает, верхней стены внутри нет
    box, _ = KU.rama(a, pts, on_rules(), RU)
    assert inside(plan, box, tol=t)


def test_pieces_cover_frame_with_overlap():
    r = on_rules()
    for box in ((0, 0, 3000, 3000), (100, 50, 2900, 1300), (40, 40, 1000, 2900)):
        ps = KU.narezat(box, 3000, 3000, r)
        assert 1 <= len(ps) <= r['narezka']['max_kuskov']
        m = np.zeros((3000, 3000), bool)
        for p in ps:
            assert inside(p, box)
            m[p[1]:p[3], p[0]:p[2]] = True
        assert m[box[1]:box[3], box[0]:box[2]].all()                           # рамка покрыта целиком
        xs = sorted({(p[0], p[2]) for p in ps})
        if len(xs) == 2:                                                       # перекрытие соседей ≥ 12 % стороны рамки (−1 точка на округление)
            assert xs[0][1] - xs[1][0] >= r['narezka']['perekrytie'] * (box[2] - box[0]) - 1
        ys = sorted({(p[1], p[3]) for p in ps})
        if len(ys) == 2:
            assert ys[0][1] - ys[1][0] >= r['narezka']['perekrytie'] * (box[3] - box[1]) - 1
    assert len(KU.narezat((100, 50, 2900, 1300), 3000, 3000, r)) == 2          # вытянутый план (высота < половины ширины) — 2×1, не 2×2
    assert KU.narezat((0, 0, 1000, 900), 3000, 3000, r) == [(0, 0, 1000, 900)]   # план мал на листе — 1 кусок = рамка


def test_at_most_four_pieces_side_within_cap_and_caption_matches_crop():
    w, h, plan = 5200, 4000, (100, 100, 5100, 3900)
    a = plan_sheet(w, h, plan, t=12)
    ks, meta = KU.dlya_modeli(Image.fromarray(a), {'k': 0.5}, pts_in(plan, w, h), on_rules())
    assert ks and 1 <= len(ks['kuski']) <= 4
    for k in ks['kuski']:
        assert max(k['razmer']) <= CAP
        b, d = k['box'], k['dolya']
        assert abs(d[0] * w / 100.0 - b[0]) <= 0.01 * w and abs(d[1] * w / 100.0 - b[2]) <= 0.01 * w
        assert abs(d[2] * h / 100.0 - b[1]) <= 0.01 * h and abs(d[3] * h / 100.0 - b[3]) <= 0.01 * h
        assert k['podpis'] == KU.podpis(k['i'], k['n'], d, k['k'])
        im = Image.open(__import__('io').BytesIO(k['data']))
        assert list(im.size) == k['razmer']


def test_no_labels_frame_by_mask():
    w, h, plan = 2000, 1600, (300, 300, 1500, 1300)
    a = plan_sheet(w, h, plan, t=14)
    box, kak = KU.rama(a, [], on_rules(), RU)
    assert kak == 'маска стен' and inside(plan, box, tol=20) and box != (0, 0, w, h)


def test_no_mask_whole_sheet():
    a = np.full((1200, 1600, 3), 255, np.uint8)
    box, kak = KU.rama(a, [(100.0, 100.0)], on_rules(), RU)                  # < 3 подписей и пустой лист
    assert kak == 'весь лист' and box == (0, 0, 1600, 1200)


def test_labels_pts_bad_input(tmp_path):
    assert KU.labels_pts(str(tmp_path / 'net.json')) == []
    (tmp_path / 'bad.json').write_text('{oops')
    assert KU.labels_pts(str(tmp_path / 'bad.json')) == []
    (tmp_path / 'ok.json').write_text(json.dumps({'rooms': [{'pt': [10, 20]}, {'pt': [True, 1]}, {'pt': 'x'}, {'name': 'a'}]}))
    assert KU.labels_pts(str(tmp_path / 'ok.json')) == [(10.0, 20.0)]


def test_labels_before_opus_reads_only_missing_and_respects_cap():
    have = {'a'}
    calls = []

    def call(s):
        calls.append(s)
        if s != 'c':
            have.add(s)
    budget = iter([True, True, False])
    st = KU.podpisi_do_opus(['a', 'b', 'c', 'd'], lambda s: s in have, call, lambda: next(budget))
    assert st == {'a': 'было', 'b': 'прочитано', 'c': 'не получено', 'd': 'потолок'} and calls == ['b', 'c']


# ---------------- вызов агента: ВЫКЛ — прежние байты, ВКЛ — куски и журнал ----------------

@pytest.fixture
def agent(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, msg, env):
        seen['wire'] = wire(msg)
        out = [{'type': 'system', 'subtype': 'init', 'apiKeySource': 'none'},
               {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': '{"version": 1}', 'stop_reason': 'end_turn', 'total_cost_usd': 0.2,
                'usage': {'input_tokens': 3, 'cache_creation_input_tokens': 9000, 'cache_read_input_tokens': 0, 'output_tokens': 7000}}]
        return subprocess.CompletedProcess(cmd, 0, '\n'.join(json.dumps(x) for x in out) + '\n', '')
    (tmp_path / 'vetka-a').mkdir()
    monkeypatch.setattr(AG, '_run', fake_run)
    monkeypatch.setattr(AG, 'find_claude', lambda: 'claude')
    monkeypatch.setattr(AG, 'limit_numbers', lambda: (0, 0, 10, 0))
    monkeypatch.setattr(AG, 'gate_reserve', lambda nums, now=None: ('go', '', 0, None))
    monkeypatch.setattr(AG, 'A', str(tmp_path / 'vetka-a'))
    monkeypatch.setattr(AG, 'OUT', str(tmp_path))
    monkeypatch.setattr(AG, 'KUSKI', {})
    monkeypatch.setattr(AG, 'IMG_META', {})
    monkeypatch.setitem(AG.STATE, 'fails', 0)
    seen['rows'] = lambda: [json.loads(x) for x in (tmp_path / 'vetka-a' / 'calls.jsonl').read_text().splitlines()]
    return seen


def test_one_off_sends_old_bytes(agent):
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is True
    assert agent['wire'] == wire(ref_build_message(PROMPT, IMG))
    r = agent['rows']()[-1]
    assert r['kuski_n'] == 0 and 'kuski' not in r and r['tokens_out'] == 7000


def test_one_on_sends_crops_and_logs_them(agent):
    a = plan_sheet(3000, 2000, (100, 100, 2900, 1900))
    ks, meta = KU.dlya_modeli(Image.fromarray(a), {'k': 1.0}, pts_in((100, 100, 2900, 1900), 3000, 2000), on_rules())
    AG.KUSKI[hashlib.sha256(IMG).hexdigest()] = ks
    AG.IMG_META[hashlib.sha256(IMG).hexdigest()] = meta
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is True
    assert agent['wire'] == wire(AG.build_message(PROMPT, IMG, ks)) != wire(ref_build_message(PROMPT, IMG))
    r = agent['rows']()[-1]
    assert r['kuski_n'] == len(ks['kuski']) >= 2 and [x['sha256'] for x in r['kuski']] == [k['sha256'] for k in ks['kuski']]
    assert r['kuski_vyigrysh'] == meta['kuski_vyigrysh'] and r['tokens_in'] == 9003 and r['tokens_out'] == 7000 and r['sec'] is not None
    assert r['text_sha256'] == hashlib.sha256(PROMPT.encode()).hexdigest()   # задание без приписки — то же, что без кусков (сверка с кнопкой «Задание»)


def test_black_bar_of_screenshot_not_taken_for_walls():
    """Снимок экрана с чёрной полосой справа и бледными тонкими стенами: рамка была полосой (9 % ширины), куски резали пустоту."""
    a = np.full((912, 1157, 3), 190, np.uint8)
    a[:, 1095:] = 0
    for x0, y0, x1, y1 in ((60, 40, 480, 160), (180, 160, 360, 390), (160, 390, 460, 650), (470, 40, 800, 650), (810, 150, 1060, 650)):
        cv2.rectangle(a, (x0, y0), (x1, y1), (110, 110, 110), 2)
    assert KU.rama(a, [], on_rules(), RU) == ((0, 0, 1157, 912), 'весь лист')


def test_narrow_real_plan_keeps_its_frame():
    w, h, plan = 2000, 1600, (300, 300, 900, 1300)                         # план в 30 % ширины листа — это план, а не полоса
    box, kak = KU.rama(plan_sheet(w, h, plan, t=14), [], on_rules(), RU)
    assert kak == 'маска стен' and inside(plan, box, tol=20) and box != (0, 0, w, h)


# ---------------- раннер чтения кладёт куски (без этого выключатель ничего не включает) ----------------

def _list_i_meta():
    a = plan_sheet(3000, 2000, (100, 100, 2900, 1900))
    return Image.fromarray(a), {'k': 1.0, 'sha256': hashlib.sha256(IMG).hexdigest()}


def test_runner_calls_polozhit():
    src = open(os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'floorplan', 'etazhi', 'run_sb100.agent.py'), encoding='utf-8').read()
    calls = [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'polozhit']
    assert len(calls) == 1 and [getattr(x, 'id', None) for x in (calls[0].args[0], calls[0].args[2])] == ['AG', '_m']


def test_polozhit_off_changes_nothing(monkeypatch):
    monkeypatch.setattr(AG, 'KUSKI', {})
    monkeypatch.setattr(AG, 'IMG_META', {})
    im, m = _list_i_meta()
    off = dict(KU.rules(), on=False)                                    # явное «выкл»: тест не зависит от боевого файла
    assert KU.polozhit(AG, im, m, off)['kuski_on'] is False and AG.KUSKI == {} and AG.IMG_META == {}


def test_polozhit_on_puts_crops_and_frame_in_journal(monkeypatch):
    monkeypatch.setattr(AG, 'KUSKI', {})
    monkeypatch.setattr(AG, 'IMG_META', {hashlib.sha256(IMG).hexdigest(): {'k': 1.0}})
    im, m = _list_i_meta()
    KU.polozhit(AG, im, m, on_rules())
    sha = m['sha256']
    assert len(AG.KUSKI[sha]['kuski']) >= 2
    assert AG.IMG_META[sha]['k'] == 1.0 and AG.IMG_META[sha]['kuski_ramka_kak'] == 'маска стен' and AG.IMG_META[sha]['kuski_n'] == len(AG.KUSKI[sha]['kuski'])


def test_polozhit_crash_does_not_break_reading(monkeypatch):
    monkeypatch.setattr(AG, 'KUSKI', {})
    monkeypatch.setattr(AG, 'IMG_META', {})
    monkeypatch.setattr(KU, 'rama', lambda *a, **k: 1 / 0)
    im, m = _list_i_meta()
    KU.polozhit(AG, im, m, on_rules())
    assert AG.KUSKI == {} and 'сбой нарезки: ZeroDivisionError' in AG.IMG_META[m['sha256']]['kuski_pochemu']


def test_polozhit_broken_rules_says_off_with_reason(monkeypatch):
    monkeypatch.setattr(AG, 'KUSKI', {})
    monkeypatch.setattr(AG, 'IMG_META', {})
    monkeypatch.setattr(KU, 'rules', lambda *a, **k: 1 / 0)
    im, m = _list_i_meta()
    mm = KU.polozhit(AG, im, m)
    assert mm['kuski_on'] is False and 'сбой правил: ZeroDivisionError' in mm['kuski_pochemu']
    assert AG.KUSKI == {} and AG.IMG_META[m['sha256']] == mm


@pytest.mark.parametrize('sboj', ['net_modulya', 'net_polozhit'])
def test_runner_without_kuski_reads_as_before(monkeypatch, sboj):
    """Кусок раннера «куски» как есть: модуля нет или он старый — чтение идёт, сообщение агенту прежнее, причина в журнале (ответ 16 § 3)."""
    src = open(os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'floorplan', 'etazhi', 'run_sb100.agent.py'), encoding='utf-8').read()
    lines = src.split('\n')
    a = next(i for i, x in enumerate(lines) if x.strip().startswith('try:') and 'старый kuski.py' in x)
    b = next(i for i in range(a, len(lines)) if lines[i].strip().startswith("print(sid, 'куски:'"))
    blok = textwrap.dedent('\n'.join(lines[a:b + 1]))
    monkeypatch.setattr(AG, 'KUSKI', {})
    monkeypatch.setattr(AG, 'IMG_META', {})
    monkeypatch.setitem(sys.modules, 'kuski', None if sboj == 'net_modulya' else types.ModuleType('kuski'))
    do = AG.build_message(PROMPT, IMG)
    im, m = _list_i_meta()
    exec(compile(blok, 'run_sb100.agent.py', 'exec'), {'AG': AG, 'im': im, '_m': m, 'sid': 'a1'})
    assert AG.build_message(PROMPT, IMG, AG.KUSKI.get(m['sha256'])) == do
    assert AG.IMG_META[m['sha256']]['kuski_on'] is False and 'сбой кусков' in AG.IMG_META[m['sha256']]['kuski_pochemu']
