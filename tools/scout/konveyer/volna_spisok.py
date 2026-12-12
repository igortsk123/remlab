"""Волнистость фасада по списку моделей (T-20261212-08, TG 5215): TSV `метка<TAB>glb<TAB>Ш,В,Г см или -<TAB>роль` → таблица чисел (vol_p95_mm, vol_rms_mm, ugol_p95_grad) в stdout и `--tsv`.
    python tools/scout/konveyer/volna_spisok.py спиcок.tsv [--tsv выход.tsv]"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import volnistost as VO  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('spisok')
    ap.add_argument('--tsv', default='')
    a = ap.parse_args(argv)
    rows = ['метка\tстатус\tvol_p95_мм\tvol_rms_мм\tразмах_мм\tугол_p95_град\tфасад\tпримечание']
    print(rows[0], flush=True)
    for ln in open(a.spisok, encoding='utf-8'):
        p = ln.rstrip('\n').split('\t')
        if len(p) < 4 or ln.startswith('#'):
            continue
        meta, glb, karta, role = p[:4]
        try:
            v, f = VO.zagruzit(os.path.expanduser(glb), role, None if karta == '-' else [float(x) for x in karta.split(',')])
            r = VO.izmerit_vershiny(v, f, role)
            c = r['chisla']
            row = f"{meta}\t{r['status']}\t{c.get('vol_p95_mm', '-')}\t{c.get('vol_rms_mm', '-')}\t{c.get('vol_razmah_mm', '-')}\t{c.get('ugol_p95_grad', '-')}\t{c.get('fasad', '-')}\t{r['prichina']}"
        except Exception as e:  # noqa: BLE001
            row = f"{meta}\tошибка\t-\t-\t-\t-\t-\t{type(e).__name__}: {str(e)[:120]}"
        rows.append(row)
        print(row, flush=True)
    if a.tsv:
        open(a.tsv, 'w', encoding='utf-8').write('\n'.join(rows) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
