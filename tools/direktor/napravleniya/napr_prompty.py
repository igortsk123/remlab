#!/usr/bin/env python3
"""Стартовые промпты менеджеров: menedzher-shablon.txt + номер, название и метка направления → menedzher-<N>.txt (Z166 этап 3).
    napr_prompty.py            — записать menedzher-1…7.txt рядом с шаблоном
    napr_prompty.py --proverit — проверить, что файлы в репо = то, что даёт шаблон (код возврата 1 — разошлись)
Название — из napr_kartochka.VSTROENNYJ_SPISOK (тот же список, что в карточках), метка — napr_kartochka.METKI."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import napr_kartochka as nk  # noqa: E402

MARKERY = ('{N}', '{NAZV}', '{METKA}')


def otrisovat(shablon, n, nazv, metka):
    return shablon.replace('{NAZV}', nazv).replace('{METKA}', metka).replace('{N}', str(n))


def vse(papka=HERE):
    with open(os.path.join(papka, 'menedzher-shablon.txt'), encoding='utf-8') as f:
        sh = f.read()
    return {f'menedzher-{n}.txt': otrisovat(sh, n, nazv, nk.METKI[n]) for n, nazv in nk.VSTROENNYJ_SPISOK}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    gotovye = vse()
    if '--proverit' in argv:
        plohie = []
        for imya, tekst in gotovye.items():
            try:
                with open(os.path.join(HERE, imya), encoding='utf-8') as f:
                    if f.read() != tekst:
                        plohie.append(imya)
            except OSError:
                plohie.append(imya)
        print('разошлись с шаблоном: ' + ', '.join(plohie) if plohie else 'ok')
        return 1 if plohie else 0
    for imya, tekst in gotovye.items():
        with open(os.path.join(HERE, imya), 'w', encoding='utf-8') as f:
            f.write(tekst)
        print(imya)
    return 0


if __name__ == '__main__':
    sys.exit(main())
