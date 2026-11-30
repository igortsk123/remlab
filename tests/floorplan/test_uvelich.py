"""Лист для модели: увеличение и контраст + добавка v5 (T-20261130-risuyushchij-v5; владелец TG 2599/2601/2605, совет 121 §§ 1в, 2)."""
import ast
import hashlib
import io
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import addendum_v5 as A5  # noqa: E402
import try_etazhi as TE  # noqa: E402
import uvelich as U  # noqa: E402

R = U.rules()


def sheet(w, h, fill=(255, 255, 255), ink=(0, 0, 0), scale=1.0):
    """Лист-заглушка: фон, залитая «квартира» в рамке, две перегородки. scale < 1 — блёклый (все цвета к серому 200)."""
    a = np.full((h, w, 3), 255, np.uint8)
    x0, y0, x1, y1 = w // 8, h // 8, w - w // 8, h - h // 8
    a[y0:y1, x0:x1] = fill
    t = max(1, w // 60)
    for (p, q) in (((x0, y0), (x1, y0)), ((x0, y1), (x1, y1)), ((x0, y0), (x0, y1)), ((x1, y0), (x1, y1)), (((x0 + x1) // 2, y0), ((x0 + x1) // 2, y1))):
        cv2.line(a, p, q, ink, t)
    if scale < 1.0:
        a = (200 + (a.astype(np.float32) - 200) * scale).astype(np.uint8)
    return Image.fromarray(a)


def test_factor_simple_rule_800():
    """Длинная < 800 → k = min(4, 800 / длинная); длинная ≥ 800 — 1.0 (владелец TG 2640/2641)."""
    assert U.factor(231, 217, R) == pytest.approx(800 / 231)     # лист 9NpB: ≈ 3,46 (проба ×3 исправила форму)
    assert U.factor(606, 645, R) == pytest.approx(800 / 645)     # по ДЛИННОЙ стороне
    assert U.factor(50, 60, R) == 4.0                            # 800/60 = 13 → потолок ×4
    for w, h in ((50, 60), (231, 217), (400, 799), (799, 799), (700, 100)):
        k = U.factor(w, h, R)
        assert 1.0 < k <= R['uvelich']['k_max'] <= 4.0           # k ≤ 4 всегда
        assert max(w, h) * k <= 800.0 + 1e-6 or k == 4.0         # длинная не уходит за 800, пока потолок не мешает


def test_factor_big_sheet_untouched_and_switch():
    for w, h in ((800, 600), (900, 400), (1000, 600), (1291, 964), (1200, 1200)):
        assert U.factor(w, h, R) == 1.0
    off = {**R, 'uvelich': {**R['uvelich'], 'on': False}}
    assert U.factor(231, 217, off) == 1.0


def test_small_sheet_size_after_and_meta():
    out, m = U.prepare(sheet(231, 217), R)
    assert out.size[0] == 800 and abs(out.size[1] - 217 * 800 / 231) <= 1
    assert m['k'] == pytest.approx(800 / 231, abs=1e-3) and m['razmer_do'] == [231, 217] and m['razmer_posle'] == list(out.size)


def test_big_sheet_size_untouched():
    big = sheet(1200, 900)
    out, m = U.prepare(big, R)
    assert out.size == (1200, 900) and m['k'] == 1.0 and m['razmer_posle'] == [1200, 900]


def test_input_not_mutated():
    im = sheet(231, 217, scale=0.3)
    before = np.array(im).copy()
    U.prepare(im, R)
    assert np.array_equal(np.array(im), before)


def test_pale_sheet_gets_clahe_and_contrast_grows():
    pale = sheet(800, 600, fill=(255, 235, 150), ink=(150, 150, 150), scale=0.35)
    r0, s0 = U.contrast_stats(np.array(pale))
    out, m = U.prepare(pale, R)
    assert m['kontrast'] is True and m['clip'] == R['kontrast']['clip'] and m['myagko'] is False
    r1, s1 = U.contrast_stats(np.array(out))
    assert r1 > r0 and s1 > s0


def test_contrasty_sheet_gets_mild_clahe_and_is_not_spoiled():
    """Контраст — ВСЕМ листам (TG 2634/2635); уже контрастному — мягко (clip_ok), картинка не портится (−контроль)."""
    good = sheet(800, 600, fill=(255, 235, 150))
    out, m = U.prepare(good, R)
    assert m['razmah'] >= R['kontrast']['range_max'] and m['kontrast'] is True and m['clip'] == R['kontrast']['clip_ok'] < R['kontrast']['clip']
    a, b = np.array(good).astype(int), np.array(out).astype(int)
    assert np.abs(a - b).mean() < 12                                  # правка мягкая: среднее отклонение пикселя мало
    ha, hb = cv2.cvtColor(np.array(good), cv2.COLOR_RGB2HSV)[..., 0].astype(int), cv2.cvtColor(np.array(out), cv2.COLOR_RGB2HSV)[..., 0].astype(int)
    sat = cv2.cvtColor(np.array(good), cv2.COLOR_RGB2HSV)[..., 1] > 40
    d = np.minimum(np.abs(ha - hb), 180 - np.abs(ha - hb))
    assert int(d[sat].max()) <= 5                                     # цвет заливки не уехал


def test_contrast_switch_off_gives_plain_bytes():
    pale = sheet(800, 600, scale=0.3)
    off = {**R, 'kontrast': {**R['kontrast'], 'on': False}}
    _, m = U.prepare(pale, off)
    assert m['kontrast'] is False and m['kontrast_on'] is False and m['uvelich_on'] is True
    both_off = {**off, 'uvelich': {**off['uvelich'], 'on': False}}
    data, m2 = U.for_model(pale, both_off)
    buf = io.BytesIO()
    pale.convert('RGB').save(buf, 'JPEG', quality=92)
    assert data == buf.getvalue() and m2['k'] == 1.0                   # оба выключателя — те же байты, что и раньше (JPEG q92)


def test_fill_hue_preserved_within_5():
    """Цвет заливки не трогаем: оттенок H (OpenCV 0–179, по кругу) насыщенных точек после CLAHE ≤ 5."""
    pale = sheet(1200, 900, fill=(255, 225, 120), ink=(120, 120, 120), scale=0.4)        # крупный лист: без увеличения, точки совпадают
    out, m = U.prepare(pale, R)
    assert m['kontrast'] is True and m['k'] == 1.0
    h0 = cv2.cvtColor(np.array(pale), cv2.COLOR_RGB2HSV)
    h1 = cv2.cvtColor(np.array(out), cv2.COLOR_RGB2HSV)
    sat = (h0[:, :, 1] > 40) & (h1[:, :, 1] > 40)
    assert sat.sum() > 1000
    d = np.abs(h0[:, :, 0].astype(int) - h1[:, :, 0].astype(int))
    d = np.minimum(d, 180 - d)
    assert int(d[sat].max()) <= 5


def test_gray_uneven_scan_gets_soft_clip():
    h, w = 700, 500
    yy, xx = np.mgrid[0:h, 0:w]
    bg = (205 + 35 * np.sin(xx / 70.0) * np.cos(yy / 90.0)).astype(np.float32)        # неровный серый фон «фото листа»
    a = np.repeat(bg[:, :, None], 3, axis=2)
    cv2.rectangle(a, (60, 60), (w - 60, h - 60), (120, 120, 120), 4)
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    out, m = U.prepare(img, R)
    assert U.is_soft_scan(np.array(out.resize(img.size)), R) or m['myagko']
    assert m['kontrast'] is True and m['myagko'] is True and m['clip'] == R['kontrast']['clip_soft'] < R['kontrast']['clip']


def test_for_model_meta_hash_and_jpeg():
    big = sheet(1200, 900)
    data, m = U.for_model(big, R)
    assert m['sha256'] == hashlib.sha256(data).hexdigest() and m['bytes'] == len(data)
    assert Image.open(io.BytesIO(data)).format == 'JPEG' and Image.open(io.BytesIO(data)).size == (1200, 900)
    small, ms = U.for_model(sheet(231, 217), R)
    assert Image.open(io.BytesIO(small)).size == tuple(ms['razmer_posle']) and ms['razmer_posle'][0] == 800


def test_all_thresholds_in_one_rules_file():
    """Пороги — в `uvelich_rules.json`, а не числами в коде: в модуле нет числовых литералов порогов."""
    src = Path(U.__file__).read_text(encoding='utf-8')
    consts = {n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool)}
    for number in (800, 170, 50, 2.5, 1.5, 1.2, 4, 4.0, 92, 25, 10):
        assert number not in consts, number
    assert R['uvelich']['min_long_px'] == 800 and R['uvelich']['k_max'] == 4.0
    assert R['kontrast']['range_max'] == 170 and R['kontrast']['std_max'] == 50 and (R['kontrast']['clip'], R['kontrast']['clip_soft']) == (2.5, 1.5)


# ---------------------------------------------------------------- добавка v5 ----
def _plans(tmp_path, kn=None, dlya='no listing text was provided'):
    ob = {'dlya_llm': dlya}
    if kn is not None:
        ob['kvartira_kn'] = kn
    (tmp_path / 'sid').mkdir()
    (tmp_path / 'sid' / 'listing.json').write_text(json.dumps({'obyavlenie': ob}), encoding='utf-8')
    return str(tmp_path)


def _runner_addendum():
    """Функция добавки так, как её берёт /try из раннера снимка: РАЗБОРОМ, исполнением с одними json/os (`try_etazhi._iz_runnera`)."""
    fn = next(n for n in ast.parse(Path(A5.__file__).read_text(encoding='utf-8')).body if isinstance(n, ast.FunctionDef) and n.name == 'addendum')
    src = "prompt0 = open('/x/PROMPT.md', encoding='utf-8').read()\n" + ast.unparse(fn)
    put, f = TE._iz_runnera(src)
    assert put == '/x/PROMPT.md'
    return f


def test_addendum_n1_or_no_key_is_empty(tmp_path):
    f = _runner_addendum()
    assert f(_plans(tmp_path), 'sid') == ''
    (tmp_path / 'b').mkdir()
    assert f(_plans(tmp_path / 'b', kn={'K': 1, 'N': 1}), 'sid') == ''


@pytest.mark.parametrize('dlya', ['no listing text was provided', 'Комнат: 2. Общая площадь 66,5 м²'])
def test_addendum_n2_is_one_line_without_quotes_or_listing(tmp_path, dlya):
    f = _runner_addendum()
    t = f(_plans(tmp_path, kn={'K': 2, 'N': 3}, dlya=dlya), 'sid')
    assert t == ('\n\nTrace apartment 2 of the 3 complete apartments on this sheet (counting left to right, then top to bottom); leave the others out.')
    for bad in ('"', 'From the listing', 'matches these numbers', 'no listing text', '66', 'Комнат'):
        assert bad not in t                                         # объявления и его площади рисующему нет (урок 1103)
    assert t.strip().count('\n') == 0


def test_addendum_bad_kn_is_empty(tmp_path):
    f = _runner_addendum()
    for i, kn in enumerate(({'K': 4, 'N': 3}, {'K': 0, 'N': 2}, {'K': True, 'N': 2}, {'K': '1', 'N': 2}, 'x')):
        d = tmp_path / str(i)
        d.mkdir()
        assert f(_plans(d, kn=kn), 'sid') == ''


def test_addendum_key_dlya_llm_still_there_for_has_addendum(tmp_path):
    """Ключ остаётся — `opus_agent.has_addendum` смотрит на него; текст при этом не печатается."""
    import opus_agent as AG
    p = _plans(tmp_path)
    assert AG.has_addendum(p, 'sid') is True
    assert _runner_addendum()(p, 'sid') == ''


def test_addendum_source_self_contained():
    """В функции нет ничего, кроме json/os и её аргументов (иначе `_iz_runnera` её не исполнит)."""
    fn = next(n for n in ast.parse(Path(A5.__file__).read_text(encoding='utf-8')).body if isinstance(n, ast.FunctionDef) and n.name == 'addendum')
    names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    builtin = {'isinstance', 'dict', 'int', 'bool', 'open'}
    assert names - builtin <= {'json', 'd', 'kn', 'k', 'n', 'plans', 'sid'}, names
