"""«Спросить площади» (план try-ploshchadi-01, владелец TG 3965/3980/3985): `tools/floorplan/ask_areas.py` и его проводка.

Лёгкие, без стенда и сети: выбор экрана (одно правило — 4 ветки), список — ТОЛЬКО комнаты с названием, числа человека → план
(общая площадь с источником `person`, площадь комнаты по точке подписи), ни одного ВТОРОГО платного вызова читателя на загрузку
(счётчик вызовов `ensure_vlm`), вопрос не ломает чтение плана, пересчёт по кэшу принимает числа человека (`conveyor.person_applied`).
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import ask_areas as aa  # noqa: E402
import conveyor  # noqa: E402
import listing  # noqa: E402
import pipeline as pl  # noqa: E402


def room(name=None, area=None, dims=None, pt=(100, 100), unsure=False):
    return {'name': name, 'area_m2': area, 'dims_m': dims, 'pt': list(pt), 'unsure': unsure}


# ── выбор экрана: одно правило, 4 ветки ─────────────────────────────────────────────────────────────

def test_three_figures_enough_nothing_asked():
    raw = {'rooms': [room('Кухня', 9, pt=(100, 100)), room('Комната', 14, pt=(300, 100)), room('Спальня', 12, pt=(500, 100)), room('Ванная', pt=(700, 100))]}
    a = aa.build_ask(raw)
    assert a['screen'] == 'none' and a['rooms'] == [] and a['figures'] == 3


def test_figures_may_be_sides_area_is_their_product():
    raw = {'rooms': [room('Гостиная', dims=[4.8, 3.6]), room('Спальня', dims=[3.0, 3.0]), room('Кухня', dims=[3.5, 2.5])]}
    assert aa.build_ask(raw)['screen'] == 'none'                       # 3 комнаты с размерами сторон — вопрос не нужен
    raw['rooms'][2]['dims_m'] = None
    a = aa.build_ask(raw)
    assert a['screen'] == 'check' and a['figures'] == 2                  # 2 — «Проверьте и допишите»
    assert [r['areaM2'] for r in a['rooms']] == [17.3, 9.0, None]        # 4.8 × 3.6 = 17.28 → 17.3, число — «с плана»


def test_one_or_two_figures_check_screen_found_prefilled():
    raw = {'rooms': [room('Кухня', 6.0, pt=(294, 313)), room('Комната 1', pt=(474, 477)), room('Ванная', 2.7, pt=(665, 485)),
                     room('Комната 2', pt=(269, 569)), room('Коридор', pt=(319, 755)), room('Кладовка', pt=(659, 770))]}
    a = aa.build_ask(raw)
    assert a['screen'] == 'check' and a['found'] == 2 and a['named'] == 6 and len(a['rooms']) == 6
    assert [r['n'] for r in a['rooms']] == [1, 2, 3, 4, 5, 6]            # номер в списке = комната читателя
    assert a['rooms'][0] == {'n': 1, 'name': 'Кухня', 'x': 294, 'y': 313, 'areaM2': 6.0}
    assert a['cyr'] is True


def test_names_but_no_figures_rooms_screen():
    raw = {'rooms': [room('Kitchen', pt=(100, 100)), room('Bedroom', pt=(500, 500))]}
    a = aa.build_ask(raw)
    assert a['screen'] == 'rooms' and a['found'] == 0 and a['cyr'] is False and len(a['rooms']) == 2


def test_no_names_no_figures_total_screen_and_list_empty():
    a = aa.build_ask({'rooms': [room(None, pt=(100, 100)), room('', pt=(300, 300))]})
    assert a['screen'] == 'total' and a['rooms'] == []
    assert aa.build_ask({'rooms': []})['screen'] == 'total'
    assert aa.build_ask(None)['screen'] == 'total'                       # нет ответа читателя — общую спросить можно всегда
    assert aa.build_ask({'rooms': 'oops'})['screen'] == 'total'


def test_list_has_only_rooms_with_a_name_on_the_sheet():
    """Владелец TG 3985: в списке только комнаты с найденным на листе названием; безымянные — только общая площадь."""
    raw = {'rooms': [room('Кухня', pt=(100, 100)), room(None, 8.0, pt=(200, 200)), room('  ', pt=(300, 300)), room('Спальня', pt=(400, 400))]}
    a = aa.build_ask(raw)
    assert [r['name'] for r in a['rooms']] == ['Кухня', 'Спальня'] and [r['n'] for r in a['rooms']] == [1, 2]
    assert a['screen'] == 'rooms' and a['figures'] == 1                  # цифра безымянной комнаты есть, но номера ей нет
    raw2 = {'rooms': [room(None, 9, pt=(100, 100)), room(None, pt=(200, 200))]}
    assert aa.build_ask(raw2)['screen'] == 'total'                       # цифра одна, названий нет — спрашиваем общую


def test_unsure_and_absurd_figures_do_not_count():
    raw = {'rooms': [room('A', 9, unsure=True, pt=(1, 1)), room('B', 9000, pt=(2, 2)), room('C', 0.1, pt=(3, 3)), room('D', dims=[0.1, 0.1], pt=(4, 4))]}
    a = aa.build_ask(raw)
    assert a['figures'] == 0 and a['screen'] == 'rooms'


def test_rooms_without_a_point_are_not_listed_and_long_lists_fall_back():
    assert aa.build_ask({'rooms': [{'name': 'Кухня', 'area_m2': None}]})['screen'] == 'total'
    many = {'rooms': [room(f'К{i}', pt=(i, i)) for i in range(aa.MAX_ROWS + 1)]}
    assert aa.build_ask(many)['screen'] == 'total'                       # не план одной квартиры — общая площадь
    ok = {'rooms': [room(f'К{i}', pt=(i, i)) for i in range(aa.MAX_ROWS)]}
    assert aa.build_ask(ok)['screen'] == 'rooms' and len(aa.build_ask(ok)['rooms']) == aa.MAX_ROWS


def test_choose_screen_is_the_only_place_of_the_rule():
    assert aa.choose_screen(3, []) == 'none' and aa.choose_screen(7, [{'areaM2': None}]) == 'none'
    assert aa.choose_screen(0, []) == 'total' and aa.choose_screen(2, []) == 'total'
    assert aa.choose_screen(1, [{'areaM2': 5.0}, {'areaM2': None}]) == 'check'
    assert aa.choose_screen(1, [{'areaM2': None}]) == 'rooms'


# ── вопрос → файлы воркера ────────────────────────────────────────────────────────────────────────────

def png(path: Path, size=(1600, 1200)):
    from PIL import Image
    Image.new('RGB', size, (250, 250, 250)).save(path)
    return path


def test_write_ask_and_payload(tmp_path):
    raw = tmp_path / 'raw-T-labels4.txt'
    raw.write_text(json.dumps({'rooms': [room('Кухня', pt=(294, 313)), room('Спальня', pt=(474, 477))]}, ensure_ascii=False))
    a = aa.write_ask(tmp_path, png(tmp_path / 'x.png'), raw)
    assert a['screen'] == 'rooms' and a['sheet'] is True
    jpg = (tmp_path / 'ask-sheet.jpg').read_bytes()
    assert jpg[:3] == b'\xff\xd8\xff'
    from PIL import Image
    assert max(Image.open(tmp_path / 'ask-sheet.jpg').size) == aa.SHEET_PX
    p = aa.ask_payload(tmp_path)
    assert p['ask']['screen'] == 'rooms' and 'sheet' not in p['ask'] and isinstance(p['sheet'], str)


def test_nothing_to_ask_nothing_sent(tmp_path):
    raw = tmp_path / 'raw-T-labels4.txt'
    raw.write_text(json.dumps({'rooms': [room('A', 9, pt=(1, 1)), room('B', 9, pt=(2, 2)), room('C', 9, pt=(3, 3))]}))
    assert aa.write_ask(tmp_path, png(tmp_path / 'x.png'), raw)['screen'] == 'none'
    assert not (tmp_path / 'ask-sheet.jpg').exists()
    assert aa.ask_payload(tmp_path) is None
    assert aa.ask_payload(tmp_path / 'nope') is None


def test_write_ask_never_raises(tmp_path, capsys):
    assert aa.write_ask(tmp_path, tmp_path / 'none.png', tmp_path / 'missing.txt') is None     # нет ответа — молча, чтение плана идёт
    bad = tmp_path / 'raw-T-labels4.txt'
    bad.write_text('не JSON')
    assert aa.write_ask(tmp_path, tmp_path / 'none.png', bad) is not None                      # ответ непонятен — спрашиваем общую
    assert aa.build_ask(None)['screen'] == 'total'
    # картинку не удалось собрать — вопрос уходит без неё
    ok = tmp_path / 'raw-T-labels4.txt'
    ok.write_text(json.dumps({'rooms': [room('Кухня', pt=(1, 1))]}))
    a = aa.write_ask(tmp_path, tmp_path / 'broken.png', ok)
    assert a['screen'] == 'rooms' and 'sheet' not in a


# ── второго платного вызова нет ────────────────────────────────────────────────────────────────────────

def counting_ask(log, answers):
    def ask(plan, kind, out, image=None, cap_usd=None):
        log.append(kind)
        Path(out).mkdir(parents=True, exist_ok=True)
        (Path(out) / 'calls.jsonl').write_text(json.dumps({'kind': kind, 'usd': 0.005}) + '\n')
        (Path(out) / f'raw-{plan}-{kind}.txt').write_text(answers.get(kind, '{"rooms": [], "panels": [], "spaces": []}'))
    return ask


def test_reader_is_the_same_single_call_not_a_second_one(tmp_path):
    """Новая загрузка: три вопроса к VLM, как и без вопроса человеку (labels4 + panels + unlabeled); читатель вопроса — тот же labels4."""
    log, got = [], []
    ans = {'labels4': json.dumps({'rooms': [room('Кухня', pt=(100, 100))]})}
    v = pl.ensure_vlm(tmp_path / 'x.png', tmp_path, ask=counting_ask(log, ans), cap_usd=0.09, on_labels=got.append)
    assert sorted(log) == ['labels4', 'panels', 'unlabeled']              # ровно три платных вызова, как было
    assert [Path(p).name for p in got] == ['raw-T-labels4.txt']           # вопрос — от ответа labels4, один раз
    assert aa.build_ask(json.loads(Path(got[0]).read_text()))['screen'] == 'rooms'
    assert v['asked'] and v['usd'] == pytest.approx(0.015)
    log.clear()
    got.clear()
    pl.ensure_vlm(tmp_path / 'x.png', tmp_path, ask=counting_ask(log, ans), on_labels=got.append)
    assert log == [] and len(got) == 1                                    # повтор того же листа — 0 вызовов; вопрос из кэша, тоже без платного


def test_cache_only_pass_has_no_hook_and_no_calls(tmp_path):
    (tmp_path / 'raw-T-labels4.txt').write_text('{"rooms": []}')
    log = []
    pl.ensure_vlm(tmp_path / 'x.png', tmp_path, ask=counting_ask(log, {}))
    assert sorted(log) == ['panels', 'unlabeled']                          # labels4 уже в кэше — не спрашивали


def test_hook_failure_never_breaks_reading(tmp_path, capsys):
    def boom(_):
        raise RuntimeError('нет места')
    log = []
    v = pl.ensure_vlm(tmp_path / 'x.png', tmp_path, ask=counting_ask(log, {}), on_labels=boom)
    assert sorted(log) == ['labels4', 'panels', 'unlabeled'] and v['asked']
    assert 'on_labels' in capsys.readouterr().out


def test_hook_ignores_other_kinds(tmp_path):
    seen = []
    pl.ensure_vlm(tmp_path / 'x.png', tmp_path, ask=counting_ask([], {}), on_labels=lambda p: seen.append(Path(p).name))
    assert seen == ['raw-T-labels4.txt']                                   # panels и unlabeled вопроса не задают


# ── числа человека → план ───────────────────────────────────────────────────────────────────────────────

def G(*pts, names=None):
    names = names or [f'Комната {i}' for i in range(len(pts))]
    return {'rooms': [{'pt': list(p), 'name0': nm, 'area_m2': None} for p, nm in zip(pts, names)]}


def sheet(m2=52.0):
    return {'m2': m2, 'src': 'sheet', 'approx': False, 'excl': [], 'conv': 'gia', 'raw': 'лист', 'flags': []}


def test_load_person_validates(tmp_path):
    p = tmp_path / 'p.json'
    p.write_text(json.dumps({'total': 45, 'rooms': [{'x': 294, 'y': 313, 'm2': 9.5}, {'x': 1, 'y': 1, 'm2': 9000}, {'x': 1, 'y': 1}], 'doubtful': True}))
    got = aa.load_person(p)
    assert got == {'total': 45.0, 'rooms': [{'x': 294, 'y': 313, 'm2': 9.5}], 'doubtful': True}
    p.write_text(json.dumps({'total': 5, 'rooms': []}))
    assert aa.load_person(p) is None                                       # общая вне 10…5000 и комнат нет — нечего применять
    p.write_text('{oops')
    assert aa.load_person(p) is None and aa.load_person(None) is None and aa.load_person(tmp_path / 'no.json') is None


def test_person_total_only_becomes_scale_anchor_with_source_person():
    g = G((100, 100))
    area, fl, base = aa.apply_person(g, {'total': 45.0, 'rooms': [], 'doubtful': False}, None, None)
    assert base is None and area['m2'] == 45.0 and area['src'] == 'person'
    assert area['conv'] == 'rooms'                                          # названия кириллицей — РФ: «общая» без лоджий (как у объявления)
    assert 'area_from_person' in fl
    assert conveyor.person_applied({'flags': fl})


def test_person_total_agrees_with_sheet_keeps_both_and_conflict_is_a_flag_not_a_guess():
    area, fl, _ = aa.apply_person(G((1, 1)), {'total': 52.0, 'rooms': [], 'doubtful': False}, sheet(52.0), None)
    assert area['src'] == 'both' and 'area_from_person' in fl
    area, fl, base = aa.apply_person(G((1, 1)), {'total': 80.0, 'rooms': [], 'doubtful': False}, sheet(52.0), None)
    assert area is None and 'area_conflict' in fl and base['m2'] == 52.0 and 'area_from_person' not in fl   # не угадываем
    assert not conveyor.person_applied({'flags': fl, 'scale': {}})


def test_person_room_by_point_not_by_name_and_only_nearby():
    g = G((294, 313), (474, 477), (660, 480), names=['Комната', 'Комната', 'Комната'])         # дубли имён — по точке
    person = {'total': None, 'rooms': [{'x': 474, 'y': 477, 'm2': 14.5}, {'x': 900, 'y': 900, 'm2': 7.0}], 'doubtful': False}
    area, fl, _ = aa.apply_person(g, person, None, None)
    by = [(r['area_m2'], r.get('area_src')) for r in g['rooms']]
    assert by == [(None, None), (14.5, 'person'), (None, None)]            # чужая точка никуда не легла
    assert area is None and 'area_from_person' in fl


def test_person_room_point_is_grid_scaled_to_sheet_pixels():
    g = G((600, 300))                                                       # px листа 1200×600 → сетка (500, 500)
    aa.apply_person(g, {'total': None, 'rooms': [{'x': 500, 'y': 500, 'm2': 12.0}], 'doubtful': False}, None, None, size=(1200, 600))
    assert g['rooms'][0]['area_m2'] == 12.0 and g['rooms'][0]['area_src'] == 'person'


def test_person_corrects_printed_found_area_because_human_saw_it():
    g = G((294, 313))
    g['rooms'][0]['area_m2'] = 6.0
    aa.apply_person(g, {'total': None, 'rooms': [{'x': 294, 'y': 313, 'm2': 7.0}], 'doubtful': False}, None, None)
    assert g['rooms'][0]['area_m2'] == 7.0 and g['rooms'][0]['area_src'] == 'person'


def test_doubtful_numbers_get_their_own_flag():
    _, fl, _ = aa.apply_person(G((1, 1)), {'total': 40.0, 'rooms': [], 'doubtful': True}, None, None)
    assert 'person_figures_doubtful' in fl


def test_no_person_means_exactly_the_old_behaviour():
    text = {'m2': 61.0, 'src': 'text', 'approx': False, 'excl': [], 'conv': 'gia', 'raw': 'x', 'flags': []}
    area, fl, base = aa.apply_person(G((1, 1)), None, sheet(61.0), text)
    assert (area, fl) == listing.pick_area(text, sheet(61.0)) and base == area
    assert aa.apply_person(G((1, 1)), None, None, None) == (None, [], None)


def test_person_applied_decides_no_match():
    assert conveyor.person_applied({'flags': ['area_from_person']})
    assert conveyor.person_applied({'flags': [], 'scale': {'areaSrc': 'person'}})
    assert not conveyor.person_applied({'flags': ['x'], 'scale': {'areaSrc': 'sheet'}})
    assert not conveyor.person_applied({})
