"""Проверка «моя учётка (директор/pakar/агент) не читает ключи сторожа» — Z113, раздел «директор теряет доступ».

Запуск — БЕЗ sudo, под той учёткой, доступ которой проверяем:  python3 -I proverka_dostupa.py
Ничего не читает и не печатает из файлов сторожа: только вопрос системе «можно ли мне прочитать» (os.access, список папки) и
разбор своего списка sudo (`sudo -n -l`: пароль не спрашивает, ничего не запускает от имени других). Код выхода 0 — всё закрыто.
Честная граница: если у учётки `sudo` без ограничений (ALL), закрыть доступ техникой нельзя — скрипт скажет об этом прямо.
"""
import os
import re
import subprocess
import sys

KORNI = ('/etc/remlab-guard', '/var/lib/remlab-guard')
ZAKRYTO = KORNI + ('/etc/remlab-guard/bot.token', '/etc/remlab-guard/guard.env',
                   '/var/lib/remlab-guard/bot.log', '/var/lib/remlab-guard/bot-state.json')
# программы, которыми можно прочитать или скопировать любой файл: если sudo разрешает их с любыми аргументами — доступ открыт
CHITAYUT = {'sh', 'bash', 'dash', 'zsh', 'su', 'env', 'python', 'python3', 'perl', 'ruby', 'node', 'vi', 'vim', 'nano', 'less', 'more',
            'cat', 'tee', 'cp', 'dd', 'find', 'tar', 'rsync', 'sed', 'awk', 'head', 'tail', 'grep', 'systemd-run', 'install', 'mv', 'strings',
            'xxd', 'od', 'base64', 'openssl', 'curl', 'wget', 'git', 'ssh', 'scp'}
SVOJ_POLZOVATEL = 'remlab-guard'


def proverit_puti(dostup=os.access, spisok=os.listdir, uid=None, puti=ZAKRYTO, korni=KORNI) -> list[str]:
    """Находки по файлам: что эта учётка МОЖЕТ прочитать из закрытого. Пусто — всё закрыто. Содержимое не читается."""
    uid = os.getuid() if uid is None else uid
    if uid == 0:
        return ['запущено от root: проверка ничего не доказывает — запустите под своей обычной учёткой без sudo']
    nahodki = []
    for p in puti:
        if dostup(p, os.R_OK):
            nahodki.append(f'ОТКРЫТО на чтение: {p}')
    for d in korni:
        try:
            spisok(d)
            nahodki.append(f'ОТКРЫТ список файлов: {d}')
        except PermissionError:
            continue  # так и должно быть
        except FileNotFoundError:
            nahodki.append(f'нет папки {d}: установка не сделана — проверять нечего')
        except OSError as e:
            nahodki.append(f'не смог проверить {d}: {e.strerror}')
    return nahodki


def razobrat_sudo(tekst: str) -> list[str]:
    """Находки по выводу `sudo -n -l` (разрешённые команды). Пусто — широких прав и путей сторожа нет."""
    t = tekst.strip()
    if not t:
        return ['список sudo пуст или не прочитан — проверьте вручную: sudo -l']
    if 'password is required' in t.lower():
        return ['sudo просит пароль для списка — проверьте вручную: sudo -l']
    nahodki = []
    for line in t.splitlines():
        m = re.match(r'^\s+\(([^)]*)\)\s*(.*)$', line)
        if not m:
            continue
        kem, ostalnoe = m.group(1), re.sub(r'^(?:[A-Z_]+:\s*)+', '', m.group(2).strip())
        kem_polzovatel = kem.split(':')[0].strip()
        for komanda in (c.strip() for c in ostalnoe.split(',') if c.strip()):
            if komanda == 'ALL':
                nahodki.append(f'sudo БЕЗ ОГРАНИЧЕНИЙ ({kem}) ALL: этой учёткой всё равно можно прочитать любой файл — '
                               'нужно заменить ALL перечнем конкретных команд (решение владельца)')
                continue
            if any(k in komanda for k in KORNI):
                nahodki.append(f'sudo разрешает команду с папкой сторожа: {komanda}')
                continue
            if kem_polzovatel == SVOJ_POLZOVATEL:
                nahodki.append(f'sudo разрешает работать от имени {SVOJ_POLZOVATEL}: {komanda}')
                continue
            ish = komanda.split()
            imya = os.path.basename(ish[0]) if ish else ''
            if imya in CHITAYUT and (len(ish) == 1 or '*' in komanda):
                nahodki.append(f'sudo разрешает «{imya}» с любыми аргументами: {komanda} — им читается всё')
    return nahodki


def spisok_sudo() -> str:
    try:
        r = subprocess.run(['sudo', '-n', '-l'], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ''
    return (r.stdout or '') + (r.stderr or '')


def main() -> int:
    nahodki = proverit_puti()
    nahodki += razobrat_sudo(spisok_sudo())
    if nahodki:
        print('ДОСТУП НЕ ЗАКРЫТ:')
        for n in nahodki:
            print(' •', n)
        return 1
    print('закрыто: файлы сторожа этой учёткой не читаются, sudo без ALL и без путей сторожа')
    return 0


if __name__ == '__main__':
    sys.exit(main())
