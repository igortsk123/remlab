"""Z180-n1: деление задач по направлениям из файла delenie-*.tsv (N · название · Z-номера · пути) — один источник для контекстов Astra и карточек.
Файл правит директор; код ничего не угадывает. Команды:
    python3 -I delenie.py baza <delenie.tsv> <папка-новой-базы> [--baza ~/.local/share/remlab]
        → в папке: zadachi.tsv (9-е поле = направление по делению, у прочих пустое), glavnye-zadachi.txt (шапка с названиями из деления),
          копии fakty-vladeltsa.tsv и voprosy-otkrytye.tsv — для `napr_kartochka.py --baza <папка> --out …`; прежний реестр не меняется."""
import os
import re
import shutil
import sys

DIAP = re.compile(r'^Z(\d+)\s*[–-]\s*Z?(\d+)$')
ODNA = re.compile(r'^Z(\d+)$')


class Oshibka(ValueError):
    pass


def razvernut(spisok):
    """«Z76, Z143–Z145, Z174–176» → ['Z76', 'Z143', 'Z144', 'Z145', 'Z174', 'Z175', 'Z176']."""
    out = []
    for x in re.split(r'[,;]\s*', spisok.strip()):
        x = x.strip()
        if not x:
            continue
        m = DIAP.match(x)
        if m:
            a, b = int(m[1]), int(m[2])
            if b < a or b - a > 50:
                raise Oshibka(f'диапазон «{x}» неверный')
            out += [f'Z{i}' for i in range(a, b + 1)]
        elif ODNA.match(x):
            out.append(x)
        else:
            raise Oshibka(f'«{x}» — не Z-номер и не диапазон')
    return out


def chitat(tekst):
    """→ [dict(n, nazv, z=[…], puti)] в порядке файла. Номера 1…N подряд; одна задача — в одном направлении."""
    out, videl = [], {}
    for ln in tekst.splitlines():
        if not ln.strip() or ln.startswith('#'):
            continue
        c = ln.split('\t')
        if len(c) < 3 or not c[0].strip().isdigit():
            raise Oshibka(f'строка деления не вида «N · название · задачи · пути»: {ln[:60]}')
        n = int(c[0])
        zz = razvernut(c[2])
        for z in zz:
            if z in videl:
                raise Oshibka(f'{z} стоит и в направлении {videl[z]}, и в {n}')
            videl[z] = n
        out.append(dict(n=n, nazv=c[1].strip(), z=zz, puti=c[3].strip() if len(c) > 3 else ''))
    if [d['n'] for d in out] != list(range(1, len(out) + 1)):
        raise Oshibka('номера направлений не 1…N подряд')
    return out


def po_zadache(delenie):
    return {z: d['n'] for d in delenie for z in d['z']}


def shapka(delenie):
    return ('# НАПРАВЛЕНИЯ сводки (деление Astra 28.12, Z180-n1): ' + ' · '.join(f'{d["n"]} {d["nazv"]}' for d in delenie) + '.\n')


def baza(delenie, iz, v):
    """Папка v — копия данных карточек с делением Astra. iz — исходная база (zadachi.tsv и др.)."""
    po = po_zadache(delenie)
    os.makedirs(v, exist_ok=True)
    stroki = []
    for ln in open(os.path.join(iz, 'zadachi.tsv'), encoding='utf-8').read().splitlines():
        if ln.startswith('#') or not ln.strip():
            stroki.append(ln)
            continue
        c = ln.split('\t')
        c += [''] * (9 - len(c))
        c[8] = str(po.get(c[0].strip(), ''))
        stroki.append('\t'.join(c))
    open(os.path.join(v, 'zadachi.tsv'), 'w', encoding='utf-8').write('\n'.join(stroki) + '\n')
    open(os.path.join(v, 'glavnye-zadachi.txt'), 'w', encoding='utf-8').write(shapka(delenie))
    for im in ('fakty-vladeltsa.tsv', 'voprosy-otkrytye.tsv'):
        if os.path.isfile(os.path.join(iz, im)):
            shutil.copyfile(os.path.join(iz, im), os.path.join(v, im))


def main(argv):
    if len(argv) >= 3 and argv[0] == 'baza':
        iz = argv[argv.index('--baza') + 1] if '--baza' in argv else os.path.expanduser('~/.local/share/remlab')
        try:
            d = chitat(open(argv[1], encoding='utf-8').read())
        except (Oshibka, OSError) as e:
            sys.exit(f'деление не прочитано: {e}')
        baza(d, iz, argv[2])
        print(f'база карточек по делению: {argv[2]} ({len(d)} направлений, {len(po_zadache(d))} задач)')
        return 0
    sys.exit('использование: delenie.py baza <delenie.tsv> <папка> [--baza исходная]')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
