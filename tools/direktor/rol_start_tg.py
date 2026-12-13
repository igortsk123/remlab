#!/usr/bin/env python3
"""Поставить или снять `REMLAB_ROLE=директор` в `~/.local/bin/start-tg` ЭТОЙ машины (T-20261213-pravila/1).

Команды с нужной машиной печатает `peredacha.py`; сам он по ssh ничего не правит. Без зависимостей и без `__file__` — чтобы работать
через ssh, где репозитория нет:  ssh <машина> 'python3 - snyat' < tools/direktor/rol_start_tg.py

    rol_start_tg.py postavit|snyat|status [--fail ФАЙЛ]

Перед правкой — копия `start-tg.bak-peredacha-ММДД-ЧЧММСС`; права файла сохраняются. Действует после перезапуска вкладки tg-remlab.
"""
import argparse
import os
import re
import shutil
import socket
import sys
import tempfile
import time

FAIL = '~/.local/bin/start-tg'
ROL = 'export REMLAB_ROLE=директор'
NOVAYA = '[ "$p" = remlab ] && ' + ROL
SNYATO = '# снято peredacha: '


def _deystvuet(stroka: str, host: str) -> bool:
    """Строка ставит роль на машине `host`: не комментарий и без условия на чужое имя машины."""
    kod = stroka.strip()
    if kod.startswith('#') or ROL not in kod.split(' #')[0]:
        return False
    usl = re.search(r'\$\(hostname\)"?\s*=\s*"?([\w-]+)', kod)
    return not usl or usl.group(1) == host


def stoit(text: str, host: str) -> bool:
    return any(_deystvuet(s, host) for s in text.split('\n'))


def pravka(text: str, deystvie: str, host: str) -> str:
    """Новый текст start-tg; тот же самый — менять нечего. ValueError — некуда вставить строку."""
    rows = text.split('\n')
    if deystvie == 'snyat':
        return '\n'.join(SNYATO + s if _deystvuet(s, host) else s for s in rows)
    if stoit(text, host):
        return text
    for i, s in enumerate(rows):
        if s.startswith('cd "$papka"'):          # роль — после перехода в папку проекта, до запуска claude
            return '\n'.join(rows[:i + 1] + [NOVAYA] + rows[i + 1:])
    for i, s in enumerate(rows):
        if s.startswith('exec claude'):
            return '\n'.join(rows[:i] + [NOVAYA] + rows[i:])
    raise ValueError('в start-tg нет ни строки cd "$papka", ни exec claude — поставить вручную')


def main(argv=None, host=None) -> int:
    ap = argparse.ArgumentParser(description='роль директора в start-tg этой машины')
    ap.add_argument('deystvie', choices=('postavit', 'snyat', 'status'))
    ap.add_argument('--fail', default=FAIL)
    a = ap.parse_args(argv)
    host = host or socket.gethostname()
    path = os.path.realpath(os.path.expanduser(a.fail))
    try:
        with open(path, encoding='utf-8') as f:
            text = f.read()
    except OSError as e:
        print(f'❗ {host}: {e}')
        return 1
    if a.deystvie == 'status':
        print(f'{host}: {ROL} — {"стоит" if stoit(text, host) else "нет"}')
        return 0
    try:
        new = pravka(text, a.deystvie, host)
    except ValueError as e:
        print(f'❗ {host}: {e}')
        return 1
    if new == text:
        print(f'{host}: менять нечего — роль {"уже стоит" if a.deystvie == "postavit" else "и так не стоит"}')
        return 0
    bak = f'{path}.bak-peredacha-{time.strftime("%m%d-%H%M%S")}'
    shutil.copy2(path, bak)
    fd, tmp = tempfile.mkstemp(prefix='.start-tg-', dir=os.path.dirname(path))
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(new)
    shutil.copymode(path, tmp)
    os.replace(tmp, path)
    print(f'{host}: роль {"поставлена" if a.deystvie == "postavit" else "снята"} (копия {bak}); подействует после перезапуска вкладки tg-remlab')
    return 0


if __name__ == '__main__':
    sys.exit(main())
