"""Точки стен в задании чтения (T-20261207-16 добавка; владелец 07.12 TG 4054, совет 274 §1): лист для модели не крупнее того, что она принимает без своего ужатия,
и {W} x {H} задания = размер картинки, которая реально уходит. Моделей не зовём."""
import ast
import hashlib
import io
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

REPO = Path(__file__).resolve().parents[2]
FP = REPO / 'tools' / 'floorplan'
sys.path.insert(0, str(FP))
import uvelich as U  # noqa: E402

PROMPT = (FP / 'etazhi' / 'PROMPT.md').read_text(encoding='utf-8')
RUNNER_SRC = (FP / 'etazhi' / 'run_sb100.agent.py').read_text(encoding='utf-8')
PM = U.rules()['predel_modeli']
LEGKIE = {**U.rules(), 'gaps': {**U.rules()['gaps'], 'on': False}}                       # без замера проходов: там, где проверяем не его (быстрее)


def s_razmerom():
    fn = next(n for n in ast.walk(ast.parse(RUNNER_SRC)) if isinstance(n, ast.FunctionDef) and n.name == 's_razmerom')
    ns = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), 'run_sb100.agent.py', 'exec'), ns)  # noqa: S102
    return ns['s_razmerom']


def list_s_liniyami(w, h):
    a = np.full((h, w, 3), 235, np.uint8)
    a[h // 4:h // 4 + 3, :] = 20
    a[:, w // 3:w // 3 + 3] = 20
    return Image.fromarray(a)


def test_primer_iz_dokumentacii():
    assert U.resized_size(1075, 1520, 1568, 1568) == (924, 1307)       # пример A4 из vision-coordinates
    assert (PM['max_edge'], PM['max_tokens']) == (2576, 4784) and PM['on'] is True


@pytest.mark.parametrize('wh', [(231, 217), (1200, 900), (1656, 2576), (2576, 1449), (4000, 3000), (3000, 3000), (5000, 800), (901, 3999)])
def test_razmer_prislannoj_kartinki_ravno_zadaniyu(wh):
    data, meta = U.for_model(list_s_liniyami(*wh))
    razmer = Image.open(io.BytesIO(data)).size
    assert list(razmer) == meta['razmer_posle'] and meta['razmer_do'] == list(wh)
    assert U.resized_size(*razmer, PM['max_edge'], PM['max_tokens']) == razmer          # модель сама не ужмёт
    tekst = s_razmerom()(PROMPT, data)
    assert tuple(map(int, re.search(r'The image is (\d+) x (\d+) pixels', tekst).groups())) == razmer
    assert f'"image_px": [{razmer[0]}, {razmer[1]}]' in tekst
    assert '{W}' not in tekst and '{H}' not in tekst
    assert abs(razmer[0] / razmer[1] - wh[0] / wh[1]) < 0.02 * wh[0] / wh[1]            # пропорции целы


def test_krupnyj_uzhat_a_vlezayushchij_net():
    _d, m = U.for_model(list_s_liniyami(4000, 3000), LEGKIE)
    assert m['k'] < 1 and 'ужато до размера' in m['k_pochemu']
    _d, m = U.for_model(list_s_liniyami(1200, 900), LEGKIE)
    assert m['razmer_posle'] == [1200, 900] and 'ужато' not in m['k_pochemu']
    off = {**LEGKIE, 'predel_modeli': {**PM, 'on': False}}                              # −контроль: выключатель
    assert U.for_model(list_s_liniyami(4000, 3000), off)[1]['razmer_posle'] == [4000, 3000]


def test_runner_podstavlyaet_razmer_uhodyashchih_bajt():
    stroka = 'texts[sid] = s_razmerom(prompt0, imgs[sid]) + addendum(plans, sid)'
    assert RUNNER_SRC.count(stroka) == 1
    assert RUNNER_SRC.index('imgs[sid], _m = UV.for_model(im)') < RUNNER_SRC.index(stroka)      # сначала ужали, потом назвали размер


def test_v_zadanii_stroki_tochek_i_obrazec():
    assert '"px_from" and "px_to"' in PROMPT and 'Do not compute one from the other' in PROMPT
    steny = [json.loads(s.strip().rstrip(',')) for s in PROMPT.split('\n') if s.strip().startswith('{"id": "w') and '"from"' in s]
    assert len(steny) == 4 and all(len(w['px_from']) == 2 and len(w['px_to']) == 2 for w in steny)
    assert all(a['px_to'] == b['px_from'] for a, b in zip(steny, steny[1:] + steny[:1], strict=True))      # общий угол — одна точка


def test_vid_lista_v_zadanii_i_obrazce():
    # строки 275b п.4 дословно, кроме конца второй: дописана фраза про настоящую косую стену (совет 276 П3)
    assert "%s A wall that is really slanted on the drawing stays slanted" % 'distortion of the picture.' in PROMPT
    assert '\n  "image_px": [{W}, {H}],\n' in PROMPT                                     # образец ответа (совет 276 П5)
    obshchie = PROMPT.split('\nAdditional rules\n')[1].split('\nRussian floor plan conventions (mandatory)\n')[0]
    for nachalo in ('- First judge how this picture shows the sheet and set a top-level "sheet_view": "flat"', '- On any sheet that is not "flat", trace',
                    '- The pixel points "px_from" and "px_to" always show', '- If you set "sheet_view" to anything but "flat"'):
        assert sum(s.startswith(nachalo) for s in obshchie.split('\n')) == 1, nachalo
    for vid in ('"flat"', '"rotated"', '"perspective"', '"bent"'):
        assert vid in obshchie
    assert '"units": "m", "sheet_view": "flat",' in PROMPT


def test_knopka_zadanie_shodit_s_vyzovom(tmp_path):
    import try_etazhi as T
    snap = tmp_path / 'snap'
    snap.mkdir()
    put = tmp_path / 'PROMPT.md'
    put.write_text(PROMPT, encoding='utf-8')
    (snap / T.RUNNER).write_text("prompt0 = open(%r, encoding='utf-8').read()\n\ndef addendum(plans, sid):\n    return '\\nADD'\n" % str(put), encoding='utf-8')
    data, meta = U.for_model(list_s_liniyami(4000, 3000), LEGKIE)
    ushlo = s_razmerom()(PROMPT, data) + '\nADD'
    run = tmp_path / 'run'
    (run / 'vetka-a').mkdir(parents=True)
    (run / 'vetka-a' / 'calls.jsonl').write_text(json.dumps({'id': 's1__b', 'model': 'm', 'razmer_posle': meta['razmer_posle'],
                                                             'text_sha256': hashlib.sha256(ushlo.encode()).hexdigest()}) + '\n', encoding='utf-8')
    (tmp_path / 'plans' / 's1').mkdir(parents=True)
    (tmp_path / 'plans' / 's1' / 'listing.json').write_text('{}', encoding='utf-8')
    got = T.zadanie_reader(SimpleNamespace(run=run, sid='s1', snap={'dir': str(snap)}, plans=tmp_path / 'plans'))
    assert got is not None and got['text'] == ushlo


def test_vtoroj_prohod_bez_strok_tochek(tmp_path):
    import try_vtoroj_prohod as V
    bez = V.bez_tochek(PROMPT)
    assert 'px_from' not in bez and 'image_px' not in bez and '{W}' not in bez and 'pixels from the lines you see' not in bez
    assert len(PROMPT.split('\n')) - len(bez.split('\n')) == 8 and 'sheet_view' not in bez        # 3 строки точек + 4 строки вида листа + строка image_px образца
    for novoe, prezhnee in V.SLOVA_PERVOGO:                                           # совет 276: в задании первого прохода — новые слова, второму — прежние
        assert PROMPT.count(novoe) == 1 and novoe not in bez and bez.count(prezhnee) == 1, novoe[:60]
    assert '{"id": "w1", "from": [0, 0], "to": [4, 0], "kind": "exterior", "thickness": 0.3},' in bez
    rules = json.loads((REPO / 'tools' / 'scout' / 'rules' / 'try-vtoroj-prohod.json').read_text(encoding='utf-8'))['vtoroj_prohod']
    sheet = tmp_path / 'sheet.png'
    list_s_liniyami(900, 700).save(sheet)
    V.sobrat(tmp_path / 'v', sheet, (0, 0, 900, 700), rules, repo=REPO)
    tekst = json.loads((tmp_path / 'v' / 'msg.json').read_text(encoding='utf-8'))['message']['content'][0]['text']
    assert tekst.startswith(bez) and 'px_from' not in tekst and '{W}' not in tekst
