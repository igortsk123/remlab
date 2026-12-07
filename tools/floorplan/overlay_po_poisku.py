"""Наложение, мерки и статус «легло/не легло» по НАЙДЕННОМУ положению плана (поиск формы принят) — T-20261202-6 (дефект ч. 1, директор 08:58).
`opus/overlay/overlay.png`, `ink.json` и `overlay.json` считает `overlay_status.measure` → `vetka_fit` со своей подгонкой (подобие по чернилам) ДО подтяжки: шапка кадра «привязка: fit»,
проценты покрытия — по старой привязке, хотя шаг 1 шёл по найденному положению (`fit-poisk.json`) и сайт кладёт план по нему. Здесь — те же `overlay_status` и `vetka_fit` СНИМКА
(из его папки, снимок не меняется), но `vetka_fit` не подгоняет, а берёт привязку выправленного листа: `--no-fit --frame x0,y0,масштаб [--rot …]` (подобие в системе листа, выправленного
найденной гомографией; та же, по которой шла подтяжка) → колонка `column(...)`, как в `overlay_status`.
Запуск (из `try_etazhi.nalozhenie_poisk`): python -B -I overlay_po_poisku.py --snap <снимок> --plan <plan-clean.json> --sheet <выправленный лист.png> --out <папка> --fit <fit_g2.json>
stdout — JSON колонки; в <папке> — fit.json, walls.csv, ink.json, overlay.png (frame-привязка). $0, без сети."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def frame_args(fit: dict) -> list[str]:
    """привязка листа (`scale_px_per_unit_cm`, `shift_px`, `rot_deg`, `rot_center_cm`, `flipy`) → ключи `vetka_fit --no-fit`: x0 = −tx/s, y0 = −ty/s (tx = −x0·s), поворот вокруг центра."""
    s = float(fit['scale_px_per_unit_cm'])
    tx, ty = (float(v) for v in fit['shift_px'])
    out = ['--no-fit', '--frame=%r,%r,%r' % (-tx / s, -ty / s, s)]               # «--ключ=значение»: значение с минусом argparse иначе принимает за ключ
    rot, rc = fit.get('rot_deg') or 0.0, fit.get('rot_center_cm')
    if rot and rc:
        out += ['--rot=%r,%r,%r' % (float(rot), float(rc[0]), float(rc[1]))]
    if fit.get('flipy'):
        out += ['--flipy']
    return out


def kolonka(snap: str, plan: str, sheet: str, out: str, fit: dict, mestnyj: bool = False) -> dict:
    """колонка наложения (`overlay_status.column`) по заданной привязке; сбой привязки/чернил → 'не проверено' с причиной (как у `measure`).
    mestnyj — чернила по местному контрасту (`vetka_fit.INK_LOCAL`, бледный лист); снимок без него — СТОП, а не тихий обычный замер."""
    snap = os.path.realpath(snap)
    for k in ('INK_PALE', 'INK_THICK', 'INK_LAYERS', 'KEEP_FRAME', 'INK_LOCAL'):
        os.environ.pop(k, None)
    sys.path.insert(0, snap)
    if mestnyj:
        os.environ['INK_LOCAL'] = '1'
        import vetka_fit
        if not hasattr(vetka_fit, 'ink_local'):
            raise SystemExit('СТОП: снимок не умеет местный контраст: %s' % vetka_fit.__file__)
    import overlay_status as OV
    if os.path.dirname(os.path.realpath(OV.__file__)) != snap:
        raise SystemExit('СТОП: overlay_status взят не из снимка: %s' % OV.__file__)
    extra = frame_args(fit)

    def run_fit(plan_path, sheet_path, out_dir):
        os.makedirs(out_dir, exist_ok=True)
        env = dict(os.environ, CORRECT_V2='1', SOFT_INK='1', OMP_NUM_THREADS='1')
        env.pop('INK_PALE', None)
        env.pop('KEEP_FRAME', None)
        r = subprocess.run([OV.PY, '-I', os.path.join(snap, 'vetka_fit.py'), '--plan', plan_path, '--sheet', sheet_path, '--out', out_dir] + extra,
                           env=env, capture_output=True, text=True, timeout=900)
        return r.returncode, r.stderr[-300:]
    OV._run_fit = run_fit                                              # измерение то же (`_measure_once` + `_zone`), подгонку заменяет заданная привязка
    cfg = OV.load_cfg()
    sheet_n, bled = (sheet, None) if mestnyj else _list_dlya_privyazki(sheet, out)
    m = OV._measure_once(plan, sheet_n, out, cfg)
    m['вход'] = 'как есть'
    kol = OV.column(m, cfg)
    return kol if bled is None else dict(kol, blednyj_list=bled)


def _list_dlya_privyazki(sheet: str, out: str) -> tuple:
    """Бледный лист → замер по копии с поднятым контрастом в `<out>` (`etazhi/blednyj_list.py`, T-20261207-06); выключатель ВЫКЛ или лист не бледный → (тот же путь, None)."""
    d = str(Path(__file__).resolve().parent / 'etazhi')
    if d not in sys.path:
        sys.path.append(d)                                              # в КОНЕЦ: модули снимка не затеняются
    import blednyj_list
    return blednyj_list.podgotovit(sheet, os.path.join(out, 'list-kontrast.png'))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--snap', required=True)
    ap.add_argument('--plan', required=True)
    ap.add_argument('--sheet', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--fit', required=True, help='json привязки выправленного листа (fit_g2)')
    ap.add_argument('--mestnyj', action='store_true', help='чернила по местному контрасту (бледный лист)')
    a = ap.parse_args(argv)
    fit = json.loads(Path(a.fit).read_text(encoding='utf-8'))
    print(json.dumps(kolonka(a.snap, a.plan, a.sheet, a.out, fit, a.mestnyj), ensure_ascii=False, default=float))
    return 0


if __name__ == '__main__':
    sys.exit(main())
