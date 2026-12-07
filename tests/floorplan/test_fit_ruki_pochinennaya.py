"""T-20261207-01: правки человека на ПОЧИНЕННОЙ вырожденной подгонке (sterlitamak-12949932: fit.json 0,00083 px/см, починенная 0,27877).
`try_etazhi.plan_po_rukam` чинит привязку в памяти (`podgonka.proverit`) и считает `fit-ruki.json` от неё; сверка (`sostoyanie.fit_posle_pravok`) ждала `fit.json / k` и отвечала
«не от этих правок» — второй проход не получал мерку. Теперь писатель кладёт базу в журнал (`fit_baza`). Всё настоящее: починка, укладка правок, загрузчик; сети и моделей нет."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_ruki as PR  # noqa: E402
import podgonka as PG  # noqa: E402
import sostoyanie as SO  # noqa: E402
import test_plan_ruki as TR  # noqa: E402  — таблица комнат и задание с подменой агента
import test_podgonka as TP  # noqa: E402  — план, лист и вырожденная привязка
import try_etazhi as te  # noqa: E402
import try_vtoroj_prohod as VT  # noqa: E402

sheet = TR.sheet                                           # фикстура листа для задания целиком
VYROZHD = {'s': 0.024, 'shift': [500.0, 400.0], 'inl': 0.97}


def _j(p: Path, d) -> None:
    p.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')


def _l(p: Path):
    return json.loads(p.read_text(encoding='utf-8'))


def _komplekt(tmp_path, total_k=1.08, fit=None):
    """Папка задания после `plan_po_rukam`, журнала правок (как `build_result`) и замера по итоговому состоянию (печать хешей, walls.csv)."""
    wd = tmp_path / 'wd'
    opus = wd / 'etazhi' / 'run' / 's' / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    list_ = TP.sheet_png(wd)
    plan = TP.plan()
    _j(opus / 'plan-clean.json', plan)
    _j(opus / 'overlay' / 'fit.json', fit or TP.fit_of(**VYROZHD))
    rows = [TR.row(i, 'Помещение %d' % (i + 1), (x1 - x0) * (y1 - y0)) for i, (x0, y0, x1, y1) in enumerate(TP.GRID)]
    total = None if total_k is None else round(PR.izmereniya(plan, TR.R)['_S'] * total_k, 4)
    _j(wd / 'komnaty.json', TR.kom(rows, total=total))
    ctx = SimpleNamespace(wd=wd, sheet=list_, sid='s', root=wd / 'etazhi', run=wd / 'etazhi' / 'run', t={}, opus=opus, plans=wd / 'etazhi' / 'plans')
    ruki = te.plan_po_rukam(ctx, {'plan': str(opus / 'plan-clean.json'), 'fit': str(opus / 'overlay' / 'fit.json')})
    assert ruki
    _j(wd / 'ruki.json', ruki['zh'])
    fit_itog = _l(opus / 'overlay' / 'fit-ruki.json')
    (opus / 'overlay' / 'walls.csv').write_text('id,klass\nw1,na_linii\n', encoding='utf-8')
    _j(opus / 'overlay.json', {'overlay_status': 'легло', SO.PECHAT: SO.pechat(_l(opus / 'plan-clean.json'), list_, fit_itog)})
    return ctx, wd, opus, ruki


def _zagruzit(ctx):
    return SO.zagruzit(ctx.opus, list_ishodnyj=ctx.sheet, zhurnal=ctx.wd / 'ruki.json')


def test_pochinennaya_privyazka_s_pravkoj_masshtaba_izmeryaetsya(tmp_path):
    ctx, wd, opus, ruki = _komplekt(tmp_path)
    k = ruki['zh']['k']
    assert k == pytest.approx(math.sqrt(1.08), abs=1e-4)                                     # правка человека: масштаб
    zb, fr, f0 = ruki['zh'][SO.FIT_BAZA], _l(opus / 'overlay' / 'fit-ruki.json'), _l(opus / 'overlay' / 'fit.json')
    assert fr['vyrozhd']['itog'] == 'ispravlena' and f0['scale_px_per_unit_cm'] == VYROZHD['s']   # fit.json не тронут
    assert zb['iz']['scale_px_per_unit_cm'] == VYROZHD['s'] and abs(zb['baza']['scale_px_per_unit_cm'] - TP.S_TRUE) < 0.05
    assert fr['scale_px_per_unit_cm'] == pytest.approx(zb['baza']['scale_px_per_unit_cm'] / k, abs=2e-6)
    S = _zagruzit(ctx)
    assert S.fit_imya == 'fit-ruki.json' and S.zamer.izmereno, S.zamer.prichina
    got = VT.vhod_pervogo(ctx, {'overlay': {}}, opus)                                        # вход мерки В3 второго прохода — тот самый путь, что отказывал
    assert got[0] == opus / 'plan-clean.json' and got[2]['scale_px_per_unit_cm'] == fr['scale_px_per_unit_cm']
    assert SO.fit_posle_pravok(opus / 'overlay' / 'fit.json', None, wd / 'ruki.json') == opus / 'overlay' / 'fit-ruki.json'   # защита подтяжки нового плана — то же


@pytest.mark.parametrize('fajl,pole,znach', [
    ('fit-ruki.json', 'scale_px_per_unit_cm', 0.5),             # чужой масштаб
    ('fit-ruki.json', 'shift_px', [1.0, 2.0]),                  # тот же масштаб, чужое положение
    ('fit-ruki.json', 'rot_deg', 90.0),
    ('fit.json', 'scale_px_per_unit_cm', 0.025),                # fit.json уже другой — журнал от прежнего прохода
    ('fit.json', 'shift_px', [10.0, 10.0]),
])
def test_minus_chuzhaya_privyazka_po_prezhnemu_ne_ot_etih_pravok(tmp_path, fajl, pole, znach):
    ctx, _wd, opus, _ruki = _komplekt(tmp_path)
    p = opus / 'overlay' / fajl
    _j(p, dict(_l(p), **{pole: znach}))
    with pytest.raises(ValueError, match='не от этих правок'):
        _zagruzit(ctx)


def test_minus_podlozhennyj_chuzhoj_fajl_i_zhurnal_bez_bazy(tmp_path):
    ctx, wd, opus, ruki = _komplekt(tmp_path)
    fr = opus / 'overlay' / 'fit-ruki.json'
    cel = _l(fr)
    _j(fr, TP.fit_of(s=0.7, shift=[40.0, 40.0]))                                             # подложен файл другого листа
    with pytest.raises(ValueError, match='не от этих правок'):
        _zagruzit(ctx)
    _j(fr, cel)
    assert _zagruzit(ctx).zamer.izmereno
    _j(wd / 'ruki.json', {k: v for k, v in ruki['zh'].items() if k != SO.FIT_BAZA})          # старый журнал без базы — сверка прежняя: fit.json / k
    with pytest.raises(ValueError, match='не от этих правок'):
        _zagruzit(ctx)
    _j(wd / 'ruki.json', dict(ruki['zh'], **{SO.FIT_BAZA: {'iz': {}}}))                      # запись о базе побита — отказ, не догадка
    with pytest.raises(ValueError, match='не сверить'):
        _zagruzit(ctx)
    _j(wd / 'ruki.json', ruki['zh'])
    fr.rename(fr.with_name('ubran.json'))                                                    # файла починенной привязки нет — вырожденный fit.json вместо него не берём
    with pytest.raises(ValueError, match='не сверить'):
        _zagruzit(ctx)


def test_bez_pravki_masshtaba_pochinka_ne_teryaetsya(tmp_path):
    """k = 1: раньше `fit-ruki.json` был копией вырожденной `fit.json` — все шаги после правок мерили план, стянутый в точку."""
    ctx, _wd, opus, ruki = _komplekt(tmp_path, total_k=None)
    fr = _l(opus / 'overlay' / 'fit-ruki.json')
    assert ruki['zh']['k'] == 1.0 and fr['vyrozhd']['itog'] == 'ispravlena' and abs(fr['scale_px_per_unit_cm'] - TP.S_TRUE) < 0.05
    S = _zagruzit(ctx)
    assert S.fit_imya == 'fit-ruki.json' and S.zamer.izmereno, S.zamer.prichina


def test_minus_zdorovaya_privyazka_vsyo_kak_bylo(tmp_path):
    ctx, _wd, opus, ruki = _komplekt(tmp_path, total_k=None, fit=TP.fit_of())
    assert SO.FIT_BAZA not in ruki['zh']
    assert (opus / 'overlay' / 'fit-ruki.json').read_bytes() == (opus / 'overlay' / 'fit.json').read_bytes()
    assert _zagruzit(ctx).zamer.izmereno


def test_job_pochinennaya_privyazka_na_stranice_i_v_zhurnale(tmp_path, sheet, monkeypatch):
    """Задание целиком, правок масштаба нет: страница рисует лист по той же починенной привязке, что у замера; журнал несёт базу. Починка — подмена (сама она проверена выше)."""
    monkeypatch.setattr(PG, 'proverit', lambda fit, *a, **kw: dict(fit, scale_px_per_unit_cm=0.4) if fit else fit)
    res, pc, wd = TR._run(tmp_path, sheet, monkeypatch, TR.dva(), TR.kom([TR.row(0, 'A', 20.0), TR.row(1, 'B', 12.0)]))
    zh = _l(wd / 'ruki.json')
    assert zh[SO.FIT_BAZA]['baza']['scale_px_per_unit_cm'] == 0.4 and zh[SO.FIT_BAZA]['iz']['scale_px_per_unit_cm'] == 0.5
    assert res['panels'][0]['sheet']['pxPerCm'] == pytest.approx(0.4)
    assert SO.fit_posle_pravok(pc.parent / 'overlay' / 'fit.json', None, wd / 'ruki.json').name == 'fit-ruki.json'
