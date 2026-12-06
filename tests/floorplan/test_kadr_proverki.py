"""T-20261130-kadr-masshtab: кадр проверки `__b-opus.png` кладёт линии плана на лист ПО `fit.json` — тому же источнику, что и верное наложение.

Хороший молчит: линии стен на кадре лежат на чернилах листа (≤2 px) — и на листе привязки, и на увеличенном ×2 (`__m.jpg`), если привязку посчитали на неувеличенном.
Плохой ловит (−контроль): масштаб вдвое мельче (так рисовала прежняя рисовалка снимка со своей подгонкой) или без поправки на размер листа — линии мимо чернил > 2 px.
Нет привязки — кадр не врёт: лист и подпись. Запись кадра: прежний сохранён в `put-agent/kadr-agent.png`, нет листа/плана — причина строкой, не исключение.
Модель, сеть, снимок воронки не нужны."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import kadr_proverki as K  # noqa: E402

S, TX, TY = 0.5, 40.0, 60.0                         # привязка листа: px/см и сдвиг
BOX = [(100, 120), (460, 120), (460, 380), (100, 380)]   # контур стен на листе, px (на нём нарисованы чёрные линии)
FIT = {'found': 'fit', 'scale_px_per_unit_cm': S, 'shift_px': [TX, TY], 'flipy': False, 'rot_deg': 0.0, 'rot_center_cm': None, 'sheet_px': [600, 500],
       'residual_median_px': 1.0}


def sheet(k=1.0):
    img = np.full((int(500 * k), int(600 * k), 3), 255, np.uint8)
    pts = [(int(x * k), int(y * k)) for x, y in BOX]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        cv2.line(img, a, b, (0, 0, 0), max(2, int(2 * k)))
    return img


def plan():
    """Стены контура в метрах плана — из пикселей листа обратно через привязку (как их дал бы план, лёгший на лист)."""
    def m(p):
        return [round((p[0] - TX) / S / 100.0, 4), round((p[1] - TY) / S / 100.0, 4)]
    walls = [{'id': 'w%d' % i, 'from': m(a), 'to': m(b), 'kind': 'exterior'} for i, (a, b) in enumerate(zip(BOX, BOX[1:] + BOX[:1]))]
    return {'units': 'm', 'levels': [{'walls': walls, 'rooms': [], 'openings': []}]}


def wall_pixels(big, width_sheet):
    """Пиксели цвета наружной стены на ПРАВОЙ панели кадра → (N×2 координаты в пикселях листа)."""
    k = big.shape[1] / (2.0 * width_sheet)                      # кадр мог быть сжат до MAX_W
    right = big[:, big.shape[1] // 2:]
    bar = int(round(30 * k))                                    # полоса с подписью над панелью
    ys, xs = np.where(np.all(right[bar:] == K.WALL_EXT, axis=2))
    assert len(xs) > 50, 'линий стен на кадре нет'
    return np.stack([xs / k, ys / k], 1)


def dist_to_ink(pts, img):
    ink = (img.max(axis=2) < 100).astype(np.uint8)
    dt = cv2.distanceTransform(1 - ink, cv2.DIST_L2, 3)
    return dt[np.clip(np.round(pts[:, 1]).astype(int), 0, dt.shape[0] - 1), np.clip(np.round(pts[:, 0]).astype(int), 0, dt.shape[1] - 1)]


def test_good_frame_walls_lie_on_sheet_ink():
    img = sheet()
    big = K.narisovat(img, plan(), FIT)
    d = dist_to_ink(wall_pixels(big, 600), img)
    assert np.percentile(d, 95) <= 2.0 and d.max() <= 3.0


def test_good_frame_on_enlarged_sheet_uses_size_correction():
    img2 = sheet(2.013)                                         # лист агента ×2, привязка посчитана на неувеличенном (sheet_px 600×500)
    big = K.narisovat(img2, plan(), FIT)
    d = dist_to_ink(wall_pixels(big, img2.shape[1]), img2)
    assert np.percentile(d, 95) <= 2.0 + 2.0, d.max()          # допуск ±2 px неувеличенного листа = ≈ ±4 px увеличенного


def test_control_half_scale_is_caught():
    img = sheet()
    bad = dict(FIT, scale_px_per_unit_cm=S / 2.0)              # прежний дефект: план вдвое мельче листа
    big = K.narisovat(img, plan(), bad)
    assert np.median(dist_to_ink(wall_pixels(big, 600), img)) > 2.0


def test_control_no_size_correction_is_caught(monkeypatch):
    img2 = sheet(2.013)
    monkeypatch.setattr(K, 'privyazka', lambda fit, wh: (S, TX, TY, 0.0, None, False))     # без поправки на размер листа
    big = K.narisovat(img2, plan(), FIT)
    assert np.median(dist_to_ink(wall_pixels(big, img2.shape[1]), img2)) > 4.0


def test_privyazka_rules():
    assert K.privyazka({'found': 'no'}, (600, 500)) is None and K.privyazka(None, (600, 500)) is None
    assert K.privyazka({'found': 'fit', 'shift_px': [1, 2]}, (600, 500)) is None            # нет масштаба (как kazan-14066977) — не KeyError
    s, tx, ty, rot, rc, fl = K.privyazka(FIT, (600, 500))
    assert (s, tx, ty, rot, fl) == (S, TX, TY, 0.0, False)
    s, tx, ty, *_ = K.privyazka(FIT, (1200, 1000))
    assert (s, tx, ty) == (2 * S, 2 * TX, 2 * TY)


def test_transform_matches_project_sources():
    """Один источник: поворот — как vetka_fit.rot_about, единицы — как overlay_status.UNIT, порядок поворот→отражение→масштаб→сдвиг — как steny_core._px."""
    work = ROOT / 'tools' / 'floorplan' / 'etazhi' / 'steny' / 'work'
    sys.path.insert(0, str(work))
    import vetka_fit as vf
    import overlay_status as OV
    assert K.UNIT == OV.UNIT
    P = np.array([[10.0, 20.0], [300.0, -40.0]])
    assert np.allclose(K.rot_about(P, 7.5, [100.0, 50.0]), vf.rot_about(P, 7.5, [100.0, 50.0]))
    fit = dict(FIT, rot_deg=7.5, rot_center_cm=[100.0, 50.0], flipy=True)
    pv = K.privyazka(fit, (600, 500))
    Q = vf.rot_about(P, 7.5, [100.0, 50.0])
    Q[:, 1] = -Q[:, 1]
    assert np.allclose(K.to_px(P, pv), Q * S + [TX, TY])


def test_no_fit_frame_does_not_draw_plan():
    img = sheet()
    big = K.narisovat(img, plan(), {'found': 'no'})
    right = big[:, big.shape[1] // 2:]
    assert not np.any(np.all(right == K.WALL_EXT, axis=2))      # линий плана нет, а подпись «no sheet fit» есть (панель не пустая красным)
    assert np.any(np.all(right == (0, 0, 255), axis=2))


def make_run(tmp_path, fit=True, with_sheet=True, with_old=True):
    run = tmp_path / 'run'
    opus = run / 'try-X' / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    (opus / 'plan-clean.json').write_text(json.dumps(plan()), encoding='utf-8')
    if fit:
        (opus / 'overlay' / 'fit.json').write_text(json.dumps(FIT), encoding='utf-8')
    (run / 'vetka-a' / 'input').mkdir(parents=True)
    (run / 'vetka-a' / 'kadry').mkdir(parents=True)
    if with_sheet:
        cv2.imwrite(str(run / 'vetka-a' / 'input' / 'try-X__b.jpg'), sheet())
    if with_old:
        (run / 'vetka-a' / 'kadry' / 'try-X__b-opus.png').write_bytes(b'OLD')
    return run, opus


def test_zapisat_replaces_frame_and_keeps_old(tmp_path):
    run, opus = make_run(tmp_path)
    assert K.zapisat(opus, run, 'try-X') is None
    target = run / 'vetka-a' / 'kadry' / 'try-X__b-opus.png'
    img = cv2.imread(str(target))
    assert img is not None and img.shape[1] == 1200
    assert (opus / 'put-agent' / K.KADR_AGENT).read_bytes() == b'OLD'
    assert K.zapisat(opus, run, 'try-X') is None                # повтор: прежний кадр раннера не затирается нашим
    assert (opus / 'put-agent' / K.KADR_AGENT).read_bytes() == b'OLD'


def test_zapisat_uses_guard_variant(tmp_path):
    run, opus = make_run(tmp_path, with_old=False)
    cv2.imwrite(str(run / 'vetka-a' / 'input' / 'try-X__d.jpg'), sheet())
    (opus / 'guard.json').write_text(json.dumps({'вар': 'd'}, ensure_ascii=False), encoding='utf-8')
    assert K.zapisat(opus, run, 'try-X') is None
    assert (run / 'vetka-a' / 'kadry' / 'try-X__d-opus.png').exists()


@pytest.mark.parametrize('kw, word', [({'with_sheet': False}, 'нет листа'), ({'fit': False}, None)])
def test_zapisat_missing_inputs_never_raises(tmp_path, kw, word):
    run, opus = make_run(tmp_path, **kw)
    why = K.zapisat(opus, run, 'try-X')
    if word:
        assert why and word in why
        assert (run / 'vetka-a' / 'kadry' / 'try-X__b-opus.png').read_bytes() == b'OLD'     # причина строкой, кадр остался прежним
    else:
        assert why is None                                      # привязки нет — кадр «лист + подпись», не ложная картинка


def test_zapisat_no_plan_gives_reason(tmp_path):
    run, opus = make_run(tmp_path)
    (opus / 'plan-clean.json').rename(opus / 'plan-staryj.json')
    assert 'plan-clean' in K.zapisat(opus, run, 'try-X')


def test_step_redraws_frame_after_install(tmp_path, monkeypatch):
    """try_polnyj.step после install зовёт перерисовку кадра для ЭТОГО листа; сбой кадра задание не валит."""
    import try_polnyj as tp
    import try_ploshchad
    run, opus = make_run(tmp_path)
    ctx = type('C', (), {'opus': opus, 'run': run, 'sid': 'try-X'})()
    monkeypatch.setattr(try_ploshchad, 'podgotovit', lambda c: {'m2': None, 'istochnik': None, 'pochemu': 'x'})
    monkeypatch.setattr(try_ploshchad, 'zapisat', lambda *a, **k: None)
    monkeypatch.setattr(tp, 'schitat', lambda c: None)
    monkeypatch.setattr(tp, 'install', lambda o, r, **k: {})
    (opus / 'plan.json').write_text('{}', encoding='utf-8')
    assert tp.step(ctx) is None
    assert cv2.imread(str(run / 'vetka-a' / 'kadry' / 'try-X__b-opus.png')) is not None
    monkeypatch.setattr(K, 'zapisat', lambda *a, **k: 'кадр проверки: сбой')
    assert tp.step(ctx) is None


# --- T-20261206-09: итог после замены — привязка `frame` и `fit-ruki.json`, как у сайта ---------------------------------------------------------
# Папка — настоящий итог kazan-14137580 (прогон 100, замена): `plan-clean.json`, `overlay/fit.json` (frame, 0,93164 — до правок человека), `fit-ruki.json`
# (frame, 0,96181 — по нему сайт кладёт рамку в result.json), `fit-poisk.json`; лист уменьшен вдвое (поправка по `sheet_px`).
ITOG = ROOT / 'tests' / 'floorplan' / 'fixtures' / 'kadr_itog_zamena'


def itog_run(tmp_path, bez=()):
    """копия итога: <run>/try-X/opus (+overlay, без файлов из `bez`) и лист <run>/vetka-a/input/try-X__b.jpg."""
    run = tmp_path / 'run'
    opus = run / 'try-X' / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    (opus / 'plan-clean.json').write_bytes((ITOG / 'plan-clean.json').read_bytes())
    for f in (ITOG / 'overlay').iterdir():
        if f.name not in bez:
            (opus / 'overlay' / f.name).write_bytes(f.read_bytes())
    (run / 'vetka-a' / 'input').mkdir(parents=True)
    (run / 'vetka-a' / 'input' / 'try-X__b.jpg').write_bytes((ITOG / 'list.jpg').read_bytes())
    return run, opus


def texts(monkeypatch):
    """подписи, которые рисует кадр (cv2.putText)."""
    got = []
    real = cv2.putText
    monkeypatch.setattr(cv2, 'putText', lambda img, t, *a, **k: (got.append(t), real(img, t, *a, **k))[1])
    return got


def test_privyazka_prinimaet_frame():
    assert K.privyazka(dict(FIT, found='frame'), (600, 500)) is not None
    assert K.privyazka(dict(FIT, found='ne_prinyat'), (600, 500)) is None


def test_itog_fit_ruki_pered_fit(tmp_path):
    _, opus = itog_run(tmp_path)
    fit, name = K.itog_fit(opus)
    assert name == 'fit-ruki.json' and fit['scale_px_per_unit_cm'] == 0.961813 and fit['found'] == 'frame'
    _, opus = itog_run(tmp_path / 'b', bez=('fit-ruki.json',))
    fit, name = K.itog_fit(opus)
    assert name == 'fit.json' and fit['scale_px_per_unit_cm'] == 0.93164


def test_real_itog_posle_zameny_risuet_po_fit_ruki(tmp_path, monkeypatch):
    run, opus = itog_run(tmp_path)
    got = texts(monkeypatch)
    assert K.zapisat(opus, run, 'try-X') is None
    big = cv2.imread(str(run / 'vetka-a' / 'kadry' / 'try-X__b-opus.png'))
    assert big is not None and not any('no sheet fit' in t for t in got)
    assert any('fit-ruki.json: 0.962 px/cm' in t for t in got)          # 0,96181 — масштаб из fit-ruki (не fit.json 0,93164)
    right = big[:, big.shape[1] // 2:]
    assert np.any(np.all(right == K.WALL_EXT, axis=2)) or np.any(np.all(right == K.WALL_INT, axis=2))      # план на листе нарисован
    assert any('fit-poisk' in t for t in got)                           # найденное положение (гомография) тоже применилось


def test_real_itog_bez_ruki_beret_fit_json(tmp_path, monkeypatch):
    run, opus = itog_run(tmp_path, bez=('fit-ruki.json',))
    got = texts(monkeypatch)
    assert K.zapisat(opus, run, 'try-X') is None
    assert any('fit.json: 0.932 px/cm' in t for t in got) and not any('no sheet fit' in t for t in got)      # fit.json 0,93164


def test_control_real_itog_net_ni_ruki_ni_fit(tmp_path, monkeypatch):
    run, opus = itog_run(tmp_path, bez=('fit-ruki.json', 'fit.json'))
    got = texts(monkeypatch)
    assert K.zapisat(opus, run, 'try-X') is None                       # кадр пишется, но подпись честная
    assert any('no sheet fit' in t for t in got)
    assert not any('px/cm' in t for t in got)
