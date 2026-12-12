"""Пропорции СЫРОЙ формы против карточки по списку (T-20261212-08, доп. шаг владельца TG 5155: гипотеза «ошибка камеры MoGe-2 портит форму»).
Мера — `splyushch.izmerit_glb` (габарит выровненной модели против Ш×В×Г карточки; общий масштаб не считается, только пропорции: «+» — по оси короче карточки, «−» — длиннее).
Камера (FOV) в выход шаблона Comfy НЕ пишется (узел MoGeGeometryToFOV 242 — не выходной), поэтому здесь — косвенный признак: искажение пропорций; сам FOV — только у пути Python (`metrics.camera`).
    python tools/scout/konveyer/proporcii_syroj.py СПИСОК.tsv [--out итог.tsv]
СПИСОК: строки `метка<TAB>путь_к_glb<TAB>Ш<TAB>В<TAB>Г<TAB>роль` (см)."""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import splyushch as SP  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('spisok')
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    rows = ['метка\tсырой_габарит_Ш/В/Г_см\tравный_Ш/В/Г_см\tкарточка_Ш/В/Г_см\tоткл_Ш/В/Г_%\tсамая_большая_ось\tстатус']
    for ln in open(os.path.expanduser(a.spisok), encoding='utf-8'):
        p = ln.rstrip('\n').split('\t')
        if len(p) < 6:
            continue
        met, glb = p[0], os.path.expanduser(p[1])
        card = [float(p[2]), float(p[3]), float(p[4])]
        r = SP.izmerit_glb(glb, card, p[5])
        c = r.get('chisla', {})
        rows.append('\t'.join(str(x) for x in (met, c.get('syroj_sm'), c.get('ravnyj_sm'), c.get('karta_sm'), c.get('otklonenie_pct'), f"{c.get('os', '-')} {c.get('max_pct', '-')}", r['status'])))
        print(rows[-1], flush=True)
    if a.out:
        open(os.path.expanduser(a.out), 'w', encoding='utf-8').write('\n'.join(rows) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
