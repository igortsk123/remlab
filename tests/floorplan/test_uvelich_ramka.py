"""v5 «лист для модели»: увеличение не сдвигает кадр ИСХОДНОГО листа (T-20261130-risuyushchij-v5; совет 122 § 4.5).

Точки подписей (Gemini, komnaty.json), привязка плана (fit.json) и наложение живут в пикселях исходного листа. Увеличенные байты уходят ТОЛЬКО модели
(она отвечает в метрах). Здесь настоящая привязка (`vetka_fit.py`) на синтетическом листе:
  • k = 2: привязка по исходному файлу листа — после того как модели ушли увеличенные байты — совпадает с привязкой «до» (файл не тронут, sheet_px, масштаб, сдвиг те же);
  • −контроль: если бы привязка шла по увеличенному листу, кадр был бы другим (sheet_px ×2, масштаб ×2, сдвиг ×2); без деления на k сверка КРАСНАЯ, с делением — зелёная."""
import hashlib
import json
import os
import subprocess
import sys

import cv2
import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'floorplan'))
import uvelich as U  # noqa: E402

FIT = os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'floorplan', 'etazhi', 'steny', 'work', 'vetka_fit.py')
PX_PER_M = 100.0
X0, Y0 = 40, 30          # где угол квартиры на листе, px


def _sheet(path):
    """Лист 400×320: наружный контур 3,2×2,6 м и перегородка, штрих 5 px, на нём цифры-«помехи» не рисуем."""
    rng = np.random.default_rng(3)                                 # бумага не идеально белая (слои чернил ждут живую бумагу)
    a = np.clip(228 + rng.normal(0, 2.5, (320, 400, 1)) + np.zeros((320, 400, 3)), 0, 255).astype(np.uint8)
    x1, y1 = X0 + int(3.2 * PX_PER_M), Y0 + int(2.6 * PX_PER_M)
    cv2.rectangle(a, (X0, Y0), (x1, y1), (0, 0, 0), 5)
    cv2.line(a, (X0 + 170, Y0), (X0 + 170, y1), (0, 0, 0), 4)
    cv2.line(a, (X0 + 170, Y0 + 140), (x1, Y0 + 140), (0, 0, 0), 4)
    Image.fromarray(a).save(path)


def _plan(path):
    """Тот же контур в метрах (ответ модели): координаты не зависят от размера картинки, ушедшей модели."""
    def w(i, a, b, kind):
        return {'id': 'w%d' % i, 'from': list(a), 'to': list(b), 'kind': kind, 'thickness': 0.12 if kind != 'exterior' else 0.3}
    p = [(0, 0), (3.2, 0), (3.2, 2.6), (0, 2.6)]
    walls = [w(i, p[i], p[(i + 1) % 4], 'exterior') for i in range(4)]
    walls += [w(5, (1.7, 0), (1.7, 2.6), 'partition'), w(6, (1.7, 1.4), (3.2, 1.4), 'partition')]
    json.dump({'schema': 'plan.v1', 'units': 'm', 'levels': [{'id': 'l1', 'walls': walls, 'rooms': []}]}, open(path, 'w'))


def _fit(plan, sheet, out):
    os.makedirs(out, exist_ok=True)
    # слои чернил (ink_layers) — без порога Оцу: у cv2 5.1 `THRESH_OTSU` на этом листе даёт 0 (planner-venv), а привязка проверяется по кадру, не по способу выделить чернила
    env = dict(os.environ, CORRECT_V2='1', SOFT_INK='1', OMP_NUM_THREADS='1', INK_LAYERS='1', INK_LAYERS_DIR=os.path.join(os.path.dirname(FIT), '..', '..', '..'))
    r = subprocess.run([sys.executable, '-I', FIT, '--plan', plan, '--sheet', sheet, '--out', out], env=env, capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stderr[-400:]
    return json.load(open(out + '/fit.json', encoding='utf-8'))


def sverit_kadr(fit_x, fit_0, k, tol_scale=0.03, tol_px=3.0):
    """Кадр привязки fit_x (получен по листу, увеличенному в k раз) → кадр исходного листа fit_0, если делить на k. Ложь — кадры разные."""
    if fit_0['sheet_px'] != [round(v / k) for v in fit_x['sheet_px']]:
        return False
    if abs(fit_x['scale_px_per_unit_cm'] / k / fit_0['scale_px_per_unit_cm'] - 1) > tol_scale:
        return False
    return all(abs(a / k - b) <= tol_px for a, b in zip(fit_x['shift_px'], fit_0['shift_px']))


def sha(p):
    return hashlib.sha256(open(p, 'rb').read()).hexdigest()


@pytest.fixture(scope='module')
def work(tmp_path_factory):
    d = tmp_path_factory.mktemp('ramka')
    sheet, plan = str(d / 'plan.png'), str(d / 'plan.json')
    _sheet(sheet)
    _plan(plan)
    return d, sheet, plan


def test_k2_original_frame_unchanged(work):
    d, sheet, plan = work
    f0 = _fit(plan, sheet, str(d / 'fit-0'))
    assert f0['found'] == 'fit' and f0['sheet_px'] == [400, 320]
    before = sha(sheet)
    r = U.rules()
    r['uvelich']['min_long_px'] = 800                              # длинная 400 → k = 2 ровно
    data, meta = U.for_model(Image.open(sheet), r)
    assert meta['k'] == 2.0 and meta['razmer_posle'] == [800, 640] and meta['razmer_do'] == [400, 320]
    assert sha(sheet) == before                                    # файл листа для привязки/наложения/сторожа не тронут
    f1 = _fit(plan, sheet, str(d / 'fit-1'))                       # привязка — как в раннере, по ИСХОДНОМУ файлу
    for key in ('sheet_px', 'scale_px_per_unit_cm', 'shift_px', 'rot_deg', 'flipy', 'found'):
        assert f1[key] == f0[key], key
    assert f1['sheet_px'] == meta['razmer_do']                      # то, что проверяет мерка: sheet_px = razmer_do из calls.jsonl


def test_k2_negative_control_enlarged_sheet_changes_frame(work):
    """−контроль: привязка по УВЕЛИЧЕННОМУ листу — другой кадр; без деления на k сверка красная, с делением — зелёная."""
    d, sheet, plan = work
    f0 = _fit(plan, sheet, str(d / 'fit-c0'))
    big = str(d / 'plan-x2.png')
    Image.fromarray(cv2.resize(np.array(Image.open(sheet).convert('RGB')), (800, 640), interpolation=cv2.INTER_LANCZOS4)).save(big)
    fx = _fit(plan, big, str(d / 'fit-cx'))
    assert fx['sheet_px'] == [800, 640]
    assert not sverit_kadr(fx, f0, k=1)                            # «без деления на k» — красный
    assert sverit_kadr(fx, f0, k=2)                                # «с делением на k» — те же координаты


def test_sverit_kadr_catches_wrong_k(work):
    d, sheet, plan = work
    f0 = _fit(plan, sheet, str(d / 'fit-w0'))
    fx = dict(f0, sheet_px=[800, 640], scale_px_per_unit_cm=f0['scale_px_per_unit_cm'] * 2, shift_px=[f0['shift_px'][0] * 2, f0['shift_px'][1] * 2])
    assert sverit_kadr(fx, f0, 2) and not sverit_kadr(fx, f0, 3) and not sverit_kadr(fx, f0, 1)
