"""T-20261202-6 ч. 1: наложение плана на лист — по найденному положению (`fit-poisk.json`, шаг 1 /try, поиск формы взят), а не по замороженной привязке `fit.json`.

Хороший молчит: на листе под наклоном (стены нарисованы через известную гомографию) план по `fit-poisk.json` ложится на чернила — и в кадре проверки (`kadr_proverki`),
и в гомографии `sheet.h` для страницы (`plan_to_result.sheet_h`: точка плана → пиксель исходного листа).
Плохой ловит (−контроль): по `fit.json` без поиска на таком листе стены мимо чернил > 3 px; устаревший `fit-poisk.json` (привязка другая) и «не принят» молчат — как без поиска.
Нет `fit-poisk.json` — побайтно как раньше (результат без `h`, кадр тот же). Модель, сеть и снимок воронки не нужны."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import kadr_proverki as K  # noqa: E402
import plan_to_result as PTR  # noqa: E402

S, TX, TY = 0.5, 40.0, 60.0                                    # привязка fit: px/см, сдвиг (система «выпрямленного» листа)
FIT = {'found': 'fit', 'scale_px_per_unit_cm': S, 'shift_px': [TX, TY], 'flipy': False, 'rot_deg': 0.0, 'rot_center_cm': None, 'sheet_px': [600, 500],
       'residual_median_px': 4.0, 'inliers_share_le_3px': 0.4}
HP = np.array([[0.93, 0.12, 18.0], [-0.07, 0.97, 22.0], [0.00035, -0.00020, 1.0]])    # лист под углом и с наклоном: пиксель по привязке → пиксель листа
BOX = [(100, 120), (460, 120), (460, 380), (100, 380)]         # контур стен в системе привязки, px


def hom(P, H=HP):
    P = np.asarray(P, float).reshape(-1, 2)
    w = H[2, 0] * P[:, 0] + H[2, 1] * P[:, 1] + H[2, 2]
    return np.stack([(H[0, 0] * P[:, 0] + H[0, 1] * P[:, 1] + H[0, 2]) / w, (H[1, 0] * P[:, 0] + H[1, 1] * P[:, 1] + H[1, 2]) / w], 1)


def sheet():
    """Лист под наклоном: стены контура BOX, прогнанные гомографией, нарисованы чёрным (600×500)."""
    img = np.full((500, 600, 3), 255, np.uint8)
    pts = [tuple(int(round(v)) for v in q) for q in hom(BOX)]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        cv2.line(img, a, b, (0, 0, 0), 2)
    return img


def plan():
    """Стены контура в метрах плана — из системы привязки обратно (как их дал бы план, лёгший по fit)."""
    def m(p):
        return [round((p[0] - TX) / S / 100.0, 4), round((p[1] - TY) / S / 100.0, 4)]
    walls = [{'id': 'w%d' % i, 'from': m(a), 'to': m(b), 'kind': 'exterior'} for i, (a, b) in enumerate(zip(BOX, BOX[1:] + BOX[:1]))]
    return {'units': 'm', 'levels': [{'id': 'L1', 'walls': walls, 'rooms': [{'id': 'r1', 'name': 'Гостиная', 'use': 'living', 'polygon': [m(p) for p in BOX]}], 'openings': []}]}


def poisk(fit=FIT, H=HP):
    return dict(fit, gomografiya=H.tolist(), istochnik='poisk-formy', iz='fit.json')


def wall_pixels(big, width_sheet=600):
    k = big.shape[1] / (2.0 * width_sheet)
    right = big[:, big.shape[1] // 2:]
    bar = int(round(30 * k))
    ys, xs = np.where(np.all(right[bar:] == K.WALL_EXT, axis=2))
    assert len(xs) > 50, 'линий стен на кадре нет'
    return np.stack([xs / k, ys / k], 1)


def dist_to_ink(pts, img):
    ink = (img.max(axis=2) < 100).astype(np.uint8)
    dt = cv2.distanceTransform(1 - ink, cv2.DIST_L2, 3)
    return dt[np.clip(np.round(pts[:, 1]).astype(int), 0, dt.shape[0] - 1), np.clip(np.round(pts[:, 0]).astype(int), 0, dt.shape[1] - 1)]


# ── кадр проверки ──────────────────────────────────────────────────────────────────────────────────────────────

def test_kadr_with_poisk_walls_lie_on_ink():
    img = sheet()
    d = dist_to_ink(wall_pixels(K.narisovat(img, plan(), FIT, poisk=poisk())), img)
    assert np.percentile(d, 95) <= 2.0 and d.max() <= 3.0, d.max()


def test_kadr_control_without_poisk_is_off_ink():
    img = sheet()
    d = dist_to_ink(wall_pixels(K.narisovat(img, plan(), FIT)), img)       # прежний путь: по fit.json, лист под наклоном — стены мимо
    assert d.max() > 6.0, d.max()


def test_kadr_no_poisk_is_byte_identical_to_old_call():
    img = sheet()
    a = K.narisovat(img, plan(), FIT)
    for p in (None, {}, {'found': 'ne_prinyat'}, poisk(dict(FIT, shift_px=[41.0, 60.0]))):    # нет / пусто / не принят / посчитан на другой привязке (устарел)
        b = K.narisovat(img, plan(), FIT, poisk=p)
        assert a.shape == b.shape and np.array_equal(a, b), p


def test_kadr_identity_homography_equals_old():
    img = sheet()
    a, b = K.narisovat(img, plan(), FIT), K.narisovat(img, plan(), FIT, poisk=poisk(H=np.eye(3)))
    assert a.shape == b.shape and np.array_equal(a[30:], b[30:])                  # картинка та же; отличается только подпись над панелью («fit-poisk.json»)
    assert not np.array_equal(a[:30], b[:30])


def test_kadr_on_enlarged_sheet_uses_size_correction():
    img = sheet()
    img2 = cv2.resize(img, None, fx=2.0, fy=2.0)                           # лист агента ×2, привязка и гомография — на неувеличенном (sheet_px 600×500)
    d = dist_to_ink(wall_pixels(K.narisovat(img2, plan(), FIT, poisk=poisk()), 1200), img2)
    assert np.percentile(d, 95) <= 4.0, d.max()


def test_zapisat_reads_fit_poisk(tmp_path):
    run = tmp_path / 'run'
    opus = run / 'try-X' / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    (opus / 'plan-clean.json').write_text(json.dumps(plan()), encoding='utf-8')
    (opus / 'overlay' / 'fit.json').write_text(json.dumps(FIT), encoding='utf-8')
    (opus / 'overlay' / 'fit-poisk.json').write_text(json.dumps(poisk()), encoding='utf-8')
    (run / 'vetka-a' / 'input').mkdir(parents=True)
    (run / 'vetka-a' / 'kadry').mkdir(parents=True)
    cv2.imwrite(str(run / 'vetka-a' / 'input' / 'try-X__b.jpg'), sheet())
    assert K.zapisat(opus, run, 'try-X') is None
    big = cv2.imread(str(run / 'vetka-a' / 'kadry' / 'try-X__b-opus.png'))
    d = dist_to_ink(wall_pixels(big), sheet())
    assert np.percentile(d, 95) <= 3.5, d.max()                           # jpg: чуть шире допуск
    (opus / 'overlay' / 'fit-poisk.json').write_text('{битый json', encoding='utf-8')     # битый файл — кадр как без поиска, не исключение
    assert K.zapisat(opus, run, 'try-X') is None


# ── гомография для страницы ────────────────────────────────────────────────────────────────────────────────────

def test_sheet_h_maps_panel_cm_to_sheet_px():
    h = PTR.sheet_h(FIT, poisk())
    assert h is not None and len(h) == 9 and h[8] == 1.0
    H3 = np.array(h).reshape(3, 3)
    P = np.array([[0.0, 0.0], [300.0, 100.0], [-50.0, 700.0], [720.0, 520.0]])        # см панели (= см плана при единицах см)
    want = hom(P * S + [TX, TY])
    assert np.allclose(hom(P, H3), want, atol=0.02), (hom(P, H3), want)


def test_sheet_h_follows_rot_flip_in_cm():
    fit = dict(FIT, rot_deg=7.5, rot_center_cm=[100.0, 50.0], flipy=True)
    h = PTR.sheet_h(fit, poisk(fit))                                        # панель в см, привязка fit.json — в см: делителя нет (9taTjy2I: с делителем план уезжал за лист)
    P = np.array([[300.0, 50.0], [100.0, 200.0]])
    pv = K.privyazka(fit, (600, 500))
    want = hom(K.to_px(P, pv))                                              # тот же порядок, что steny_core._px (поворот → отражение → масштаб → сдвиг), потом гомография
    assert np.allclose(hom(P, np.array(h).reshape(3, 3)), want, atol=0.05)


@pytest.mark.parametrize('p', [None, {}, {'found': 'ne_prinyat'}, {'found': 'fit'}, 'x'])
def test_sheet_h_none_when_no_poisk(p):
    assert PTR.sheet_h(FIT, p) is None


def test_sheet_h_none_when_stale_or_broken():
    assert PTR.sheet_h(FIT, poisk(dict(FIT, scale_px_per_unit_cm=0.6))) is None          # посчитан на другой привязке — устарел
    assert PTR.sheet_h(FIT, poisk(dict(FIT, shift_px=[41.0, 60.0]))) is None
    assert PTR.sheet_h(FIT, dict(poisk(), gomografiya=[[1, 0], [0, 1]])) is None            # не 3×3
    assert PTR.sheet_h(FIT, dict(poisk(), gomografiya=[[1, 0, 0], [0, 1, 0], [0, 0, float('nan')]])) is None
    assert PTR.sheet_h(FIT, dict(poisk(), gomografiya=[[1, 0, 0], [0, 1, 0], [0, 0, 0]])) is None   # нет знаменателя
    assert PTR.sheet_h(None, poisk()) is None


def run_main(tmp_path, monkeypatch, fit=True, poisk_obj=None, name='out'):
    pl, sh, ft, fp = tmp_path / 'plan.json', tmp_path / 'sheet.png', tmp_path / 'fit.json', tmp_path / 'fit-poisk.json'
    pl.write_text(json.dumps(plan()), encoding='utf-8')
    cv2.imwrite(str(sh), sheet())
    ft.write_text(json.dumps(FIT), encoding='utf-8')
    argv = ['plan_to_result.py', '--plan', str(pl), '--sheet', str(sh), '--out', str(tmp_path / name)]
    if fit:
        argv += ['--fit', str(ft)]
    if poisk_obj is not None:
        fp.write_text(json.dumps(poisk_obj), encoding='utf-8')
        argv += ['--fit-poisk', str(fp)]
    monkeypatch.setattr(sys, 'argv', argv)
    PTR.main()
    return json.loads((tmp_path / name / 'result.json').read_text(encoding='utf-8'))


def test_result_sheet_has_h_only_with_poisk(tmp_path, monkeypatch):
    old = run_main(tmp_path, monkeypatch, name='old')
    new = run_main(tmp_path, monkeypatch, poisk_obj=poisk(), name='new')
    s_old, s_new = old['panels'][0]['sheet'], new['panels'][0]['sheet']
    assert s_old == {'x0': TX, 'y0': TY, 'pxPerCm': S} and 'h' not in s_old                 # без поиска — как раньше
    assert {k: v for k, v in s_new.items() if k != 'h'} == s_old and len(s_new['h']) == 9      # рамка листа та же, добавлена гомография
    old['panels'][0]['sheet'] = new['panels'][0]['sheet']
    assert old == new                                                                       # больше ничего не изменилось


def test_result_ignores_stale_poisk_and_missing_file(tmp_path, monkeypatch):
    base = run_main(tmp_path, monkeypatch, name='base')
    for i, p in enumerate((dict(poisk(), found='ne_prinyat'), poisk(dict(FIT, shift_px=[1.0, 2.0])), {'x': 1})):
        assert run_main(tmp_path, monkeypatch, poisk_obj=p, name='o%d' % i) == base
    monkeypatch.setattr(sys, 'argv', ['plan_to_result.py', '--plan', str(tmp_path / 'plan.json'), '--sheet', str(tmp_path / 'sheet.png'), '--out', str(tmp_path / 'nf'),
                                      '--fit', str(tmp_path / 'fit.json'), '--fit-poisk', str(tmp_path / 'net-takogo.json')])
    PTR.main()                                                                              # файла нет — не ошибка
    assert json.loads((tmp_path / 'nf' / 'result.json').read_text(encoding='utf-8')) == base


def test_result_matches_contract_schema(tmp_path, monkeypatch):
    """Результат с `h` проходит схему контракта `tests/fixtures/trial-result.schema.json` (additionalProperties: false у sheet)."""
    jsonschema = pytest.importorskip('jsonschema')
    schema = json.loads((ROOT / 'tests' / 'fixtures' / 'trial-result.schema.json').read_text(encoding='utf-8'))
    res = run_main(tmp_path, monkeypatch, poisk_obj=poisk(), name='sc')
    sheet_schema = schema['properties']['panels']['items']['properties']['sheet']
    jsonschema.validate(res['panels'][0]['sheet'], sheet_schema)


# ── to_result (try_etazhi) ────────────────────────────────────────────────────────────────────────────────────

def to_result_cmd(tmp_path, monkeypatch, with_poisk, supported=True):
    import try_etazhi as TE
    vdir = tmp_path / 'snap'
    vdir.mkdir()
    (vdir / 'plan_to_result.py').write_text('# --fit-poisk\n' if supported else '# старый переходник\n', encoding='utf-8')
    wd = tmp_path / 'wd'
    (wd / 'overlay').mkdir(parents=True)
    (wd / 'overlay' / 'fit.json').write_text('{}', encoding='utf-8')
    if with_poisk:
        (wd / 'overlay' / 'fit-poisk.json').write_text('{}', encoding='utf-8')
    seen = {}

    def fake_run(cmd, **kw):
        seen['cmd'] = cmd
        out = tmp_path / 'root' / 'out'
        out.mkdir(parents=True, exist_ok=True)
        (out / 'result.json').write_text('{"panels": []}', encoding='utf-8')
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(TE.subprocess, 'run', fake_run)
    ctx = SimpleNamespace(root=tmp_path / 'root', vdir=vdir, sheet=tmp_path / 'sheet.png')
    TE.to_result(ctx, {'plan': str(tmp_path / 'p.json'), 'fit': str(wd / 'overlay' / 'fit.json')}, 'not_verified')
    return seen['cmd']


def test_to_result_passes_fit_poisk_only_when_file_and_supported(tmp_path, monkeypatch):
    cmd = to_result_cmd(tmp_path, monkeypatch, True)
    assert '--fit-poisk' in cmd and cmd[cmd.index('--fit-poisk') + 1].endswith('overlay/fit-poisk.json')
    assert '--fit-poisk' not in to_result_cmd(tmp_path / 'b', monkeypatch, False) if (tmp_path / 'b').mkdir() is None else False       # файла нет — ключа нет
    (tmp_path / 'c').mkdir()
    assert '--fit-poisk' not in to_result_cmd(tmp_path / 'c', monkeypatch, True, supported=False)                                      # переходник в снимке старый — задание не роняем
