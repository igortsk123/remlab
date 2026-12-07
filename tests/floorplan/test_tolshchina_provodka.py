"""Шаг «толщина по пикселям» в конвейере /try (try_etazhi.tolshchina_po_pikselyam): выключатель ВЫКЛ = побайтно, ВКЛ = поля у стен, сбои молчат.
T-20261130-tolshchina-po-pikselyam. Лист и привязка — из синтетики tolshchina_sintez (листов в репозитории нет)."""
import csv
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import test_tolshchina as TT  # noqa: E402
import try_etazhi as TE  # noqa: E402


def _mk(tmp_path, switch):
    """opus/plan-clean.json + opus/overlay/{fit.json,walls.csv} + sheet.png в tmp_path; → (ctx, col, пути)."""
    plan, g, fit = TT._list('zalivka', TT.TRUTH)
    opus = tmp_path / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    pc, fp, wp, sh = opus / 'plan-clean.json', opus / 'overlay' / 'fit.json', opus / 'overlay' / 'walls.csv', tmp_path / 'sheet.png'
    pc.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    fit['sheet_px'] = [int(g.shape[1]), int(g.shape[0])]
    fp.write_text(json.dumps(fit), encoding='utf-8')
    with wp.open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['стена', 'длина_px', 'доля_на_чернилах', 'класс'])
        for x in plan['levels'][0]['walls']:
            w.writerow([x['id'], 100, 1.0, 'на линии'])
    cv2.imwrite(str(sh), g)
    sw = tmp_path / 'steny.json'
    sw.write_text(json.dumps({'tolshchina_po_pikselyam': switch}), encoding='utf-8')
    return SimpleNamespace(wd=str(tmp_path), sheet=sh), {'plan': str(pc), 'fit': str(fp)}, pc, fp, wp, sw


def test_vyklyuchatel_v_repo_vkl():
    """С 01.12 в репозитории выключатель ВКЛ (директор, T-20261201-tolshchina-vkl); откат — false в steny.json, остальные тесты выключатель подставляют сами."""
    assert TE.tolshchina_po_pikselyam_vkl() is False  # T-20261207-28 Ф1: в репозитории ВЫКЛ (владелец TG 4404, совет 283 §3)
    assert json.loads(TE.STENY_RULES.read_text(encoding='utf-8'))['tolshchina_po_pikselyam'] is False  # с 07.12 ВЫКЛ (T-20261207-28, TG 4404)


def test_vykl_pobaitno(tmp_path):
    """ВЫКЛ → план, привязка, walls.csv и лист побайтно как были, возврат None."""
    ctx, col, pc, fp, wp, sw = _mk(tmp_path, False)
    before = [p.read_bytes() for p in (pc, fp, wp, ctx.sheet)]
    assert TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw) is None
    assert [p.read_bytes() for p in (pc, fp, wp, ctx.sheet)] == before


def test_net_fayla_vyklyuchatelya_eto_vykl(tmp_path):
    """Нет файла/ключа/не булево true → ВЫКЛ."""
    assert TE.tolshchina_po_pikselyam_vkl(tmp_path / 'net.json') is False
    p = tmp_path / 'x.json'
    p.write_text(json.dumps({'tolshchina_po_pikselyam': 'true'}), encoding='utf-8')
    assert TE.tolshchina_po_pikselyam_vkl(p) is False


def test_vkl_pishet_polya_i_ne_trogaet_agenta(tmp_path):
    """ВКЛ → у измеренных стен thickness_px*, thickness агента цел."""
    ctx, col, pc, fp, wp, sw = _mk(tmp_path, True)
    old = {w['id']: w['thickness'] for w in json.loads(pc.read_text(encoding='utf-8'))['levels'][0]['walls']}
    zh = TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw)
    assert zh and zh['izmereno_ok'] >= 4, zh
    ws = {w['id']: w for w in json.loads(pc.read_text(encoding='utf-8'))['levels'][0]['walls']}
    assert {k: v['thickness'] for k, v in ws.items()} == old
    assert ws['p']['thickness_px_ok'] is True and abs(ws['p']['thickness_px'] - 0.12) <= 0.02


def test_vkl_povtor_ne_ostavlyaet_ustarevshee(tmp_path):
    """Повторный проход: поле у стены, которая теперь не измеряется, не остаётся старым."""
    ctx, col, pc, fp, wp, sw = _mk(tmp_path, True)
    TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw)
    cv2.imwrite(str(ctx.sheet), cv2.imread(str(ctx.sheet), 0) * 0 + 245)          # лист стал пустым
    TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw)
    for w in json.loads(pc.read_text(encoding='utf-8'))['levels'][0]['walls']:
        assert 'thickness_px' not in w and w.get('thickness_px_ok') is not True, w


def test_vkl_pochemu_propusk_plan_kak_est(tmp_path):
    """ВКЛ, но нет walls.csv / лист другого размера / нет привязки → пропуск, план побайтно, без исключения."""
    for sluchay in ('csv', 'razmer', 'fit'):
        d = tmp_path / sluchay
        d.mkdir()
        ctx, col, pc, fp, wp, sw = _mk(d, True)
        if sluchay == 'csv':
            wp.unlink()
        elif sluchay == 'razmer':
            cv2.imwrite(str(ctx.sheet), cv2.resize(cv2.imread(str(ctx.sheet), 0), None, fx=0.5, fy=0.5))
        else:
            fp.unlink()
        before = pc.read_bytes()
        assert TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw) is None
        assert pc.read_bytes() == before, sluchay


def test_vkl_beret_fit_ruki(tmp_path):
    """После шага А правок человека привязка — fit-ruki.json (ruki['fit']), а не исходная fit.json."""
    ctx, col, pc, fp, wp, sw = _mk(tmp_path, True)
    fr = fp.parent / 'fit-ruki.json'
    fr.write_text(fp.read_text(encoding='utf-8'), encoding='utf-8')
    fp.write_text(json.dumps({'scale_px_per_unit_cm': 9.9, 'shift_px': [0, 0]}), encoding='utf-8')   # исходная — негодная
    zh = TE.tolshchina_po_pikselyam(ctx, col, {'fit': str(fr)}, switch=sw)
    assert zh and zh['privyazka'] == 'fit-ruki.json' and zh['izmereno_ok'] >= 4, zh
