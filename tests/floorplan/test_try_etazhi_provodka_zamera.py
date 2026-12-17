"""T-20261206-18-fix2 (совет 269 п. 2): ПРОВОДКА перемера итога сквозь `try_etazhi.build_result` на настоящем итоге kazan-14137580 (T-12) БЕЗ принятого поиска формы и без `os.utime`.

Папка — как после агента: план после подтяжки, привязка на листе, замер `collect` (старый `overlay.json` без хешей и `walls.csv`, он старше плана). Шаг «окна по ряду» переписывает `plan-clean.json` ПОСЛЕ
замера (подставка: он правит план, как правит боевой) — сборка обязана перемерить итог (`zamer_posle_okon` → `overlay_po_poisku`, настоящий) и положить печать. После сборки загрузчик состояния признаёт
замер ПО ХЕШУ, а `try_vtoroj_prohod.vhod_pervogo` берёт его. −контроль: без `zamer_posle_okon` в сборке — «замер старше входа», `vhod_pervogo` отказывает (ValueError)."""
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.append(str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402,F401 — `pipeline` листа ДО остальных (одноимённый tools/scout/pipeline.py исполняет прогон при импорте)
import sostoyanie as SO  # noqa: E402
import try_etazhi as TE  # noqa: E402
import try_vtoroj_prohod as VT  # noqa: E402

SNAP = ROOT / 'tools' / 'floorplan' / 'etazhi' / 'steny' / 'work'
FIX = Path(__file__).resolve().parent / 'fixtures' / 'zamer_poisk' / 'kazan-14137580'
JOB = 'JOB'


def _papka(tmp_path: Path):
    base = tmp_path / 'etazhi-copy'                                                  # снимок — в той же раскладке, что в репо: overlay_po_poisku ищет ../../rules/podtyazhka.json
    shutil.copytree(ROOT / 'tools' / 'floorplan' / 'etazhi', base, ignore=shutil.ignore_patterns('__pycache__'))
    snap = base / 'steny' / 'work'
    shutil.copy(base / 'plan_to_result.py', snap / 'plan_to_result.py')
    sheet = tmp_path / 'sheet.png'
    shutil.copyfile(FIX / 'poisk-formy' / 'list-poisk.png', sheet)
    ctx = TE.Ctx(tmp_path, {'dir': str(snap), 'name': 'snap-test', 'sums_sha': 'a' * 64, 'date': '2026-12-06'}, JOB, sheet, '', None, 60.0, sys.executable)
    opus = ctx.opus
    shutil.copytree(FIX, opus, ignore=shutil.ignore_patterns('poisk-formy', 'overlay.do-poiska.json', 'fit-poisk.json', 'fit-ruki.json', 'fit.json'))
    fit = (FIX / 'poisk-formy' / 'fit-g2.json').read_text(encoding='utf-8')          # привязка на листе, которым меряем (лист без поиска)
    (opus / 'overlay' / 'fit.json').write_text(fit, encoding='utf-8')
    (opus / 'guard.json').write_text(json.dumps({'исход': 'готово'}, ensure_ascii=False), encoding='utf-8')
    (opus / 'overlay.json').write_text((FIX / 'overlay.do-poiska.json').read_text(encoding='utf-8'), encoding='utf-8')      # замер `collect`: без хешей и печати
    pl = ctx.plans / ctx.sid
    pl.mkdir(parents=True)
    shutil.copyfile(sheet, pl / 'plan.png')                                          # исходный лист покупателя — тот же файл, что лист сборки
    t0 = 1_780_000_000
    for p in (opus / 'overlay.json', opus / 'overlay' / 'walls.csv'):
        os.utime(p, (t0 - 600, t0 - 600))                                            # замер collect — до правок плана
    os.utime(opus / 'plan-clean.json', (t0, t0))
    return ctx, opus


def _sobrat(ctx, monkeypatch, perezamer: bool):
    monkeypatch.setattr(TE, 'podtyazhka_vkl', lambda *a, **k: (False, False))        # подтяжка выкл: план меняет только подставной шаг
    def okna(ctx_, col, ruki, **kw):                                                 # noqa: E306 — как боевой шаг: переписывает plan-clean.json после замера
        pc = Path(col['plan'])
        plan = json.loads(pc.read_text(encoding='utf-8'))
        plan['perepis_proba'] = 1
        pc.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(TE, 'tolshchina_po_pikselyam', okna)                           # любой шаг сборки, правящий план после замера (окна по ряду убраны 17.12.2026)
    if not perezamer:
        monkeypatch.setattr(TE, 'zamer_posle_okon', lambda *a, **k: None)
    col = TE.collect(ctx)
    TE.build_result(ctx, col, None)
    return col


def test_provodka_build_result_zamer_perezamerian_vhod_pervogo_beryot_po_heshu_kazan_14137580(tmp_path, monkeypatch):
    ctx, opus = _papka(tmp_path)
    list_ = VT._list_pokupatelya(ctx)
    assert not SO.zagruzit(opus, list_ishodnyj=list_).zamer.izmereno, 'исходно замер collect старше плана'
    col = _sobrat(ctx, monkeypatch, perezamer=True)
    S = SO.zagruzit(opus, list_ishodnyj=list_)
    assert S.zamer.izmereno and S.zamer.osnovanie == 'hesh' and not S.poisk_prinyat, S.zamer.prichina
    z = json.loads((opus / 'overlay' / 'zamer.json').read_text(encoding='utf-8'))
    assert z['ustarel'] is False and z['plan_sha256'] == TE._sha_plana(opus / 'plan-clean.json') and 'perepis_proba' in S.plan
    assert ctx.shagi.get('perezamer_itoga') is not None, 'секунды перемера — в строке «время шагов»'
    plan_p, sheet, fit, ov, walls = VT.vhod_pervogo(ctx, {'plan': opus / 'plan-clean.json', 'fit': opus / 'overlay' / 'fit.json'}, opus)
    assert Path(walls) == opus / 'overlay' / 'walls.csv' and isinstance(ov, dict) and ov.get(SO.PECHAT)


def test_provodka_kontrol_bez_perezamera_zamer_starshe_vhoda_vhod_pervogo_otkazyvaet_kazan_14137580(tmp_path, monkeypatch):
    ctx, opus = _papka(tmp_path)
    _sobrat(ctx, monkeypatch, perezamer=False)
    Z = SO.zagruzit(opus, list_ishodnyj=VT._list_pokupatelya(ctx)).zamer
    assert not Z.izmereno and 'старше входа' in (Z.prichina or ''), Z.prichina
    with pytest.raises(ValueError, match='замер не посчитан для этого состояния'):
        VT.vhod_pervogo(ctx, {'plan': opus / 'plan-clean.json', 'fit': opus / 'overlay' / 'fit.json'}, opus)
