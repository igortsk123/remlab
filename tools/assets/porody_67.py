"""Z3473: правило «порода по названию цвета» на 67 карточках. python -I -B porody_67.py <svod.tsv p7> <выход .tsv>
Название карточки — то, что есть в своде паспортов p7 (колонка «название»). Результат — справочная таблица, в паспорт деталей не пишется."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import poroda_po_cvetu as P  # noqa: E402


def main():
    src, out = sys.argv[1], sys.argv[2]
    strok = [l.rstrip('\n').split('\t') for l in open(src, encoding='utf-8')][1:]
    res = ['товар\tназвание\tпорода\tуверенность\tслово\tв_библиотеке\tпричина']
    sch = {'nazvana': 0, 'dekor': 0, 'net': 0}
    net_v_bib = []
    for c in strok:
        if len(c) < 2:
            continue
        r = P.poroda_po_cvetu(c[1])
        sch[r['uverennost']] += 1
        if r['poroda'] != 'неизвестна' and not r['v_biblioteke']:
            net_v_bib.append(c[0])
        res.append('\t'.join([c[0], c[1], r['poroda'], r['uverennost'], str(r['slovo'] or ''), 'да' if r['v_biblioteke'] else 'нет', str(r.get('prichina') or '')]))
    open(out, 'w', encoding='utf-8').write('\n'.join(res) + '\n')
    print('товаров', len(res) - 1, 'по названию', sch['nazvana'], 'по декору', sch['dekor'], 'не определена', sch['net'], 'порода есть, образцов нет', net_v_bib)


if __name__ == '__main__':
    main()
