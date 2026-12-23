"""Проверка «моя учётка (директор/pakar/агент) не читает ключи сторожа» — Z113, раздел «директор теряет доступ».

Запуск — БЕЗ sudo, под той учёткой, доступ которой проверяем:  python3 -I proverka_dostupa.py
Ничего не читает и не печатает из файлов сторожа: только вопрос системе «можно ли мне прочитать» (os.access, список папки) и
разбор своего списка sudo (`sudo -n -l`: пароль не спрашивает, ничего не запускает от имени других). В вывод идут категория
нарушения и имя программы, не полные аргументы команд.
Три исхода (Codex r6): 0 — закрыто (всё распознано и опасного нет); 1 — доступ открыт (находки); 2 — ПРОВЕРКА НЕ ЗАВЕРШЕНА
(вывод sudo не распознан, нужен пароль, ошибка, пустой список правил и т. п.): код 2 — НЕ «закрыто», решать вручную.
Честная граница: проверяется только то, что видно из своего списка sudo и прав на файлы; другие учётки, группы docker/lxd, root-крон,
чтение памяти процесса (ptrace), копии секретов в резервных копиях и истории терминалов этим скриптом НЕ проверяются.
"""
import os
import re
import subprocess
import sys

KORNI = ('/etc/remlab-guard', '/var/lib/remlab-guard')
ZAKRYTO = KORNI + ('/etc/remlab-guard/bot.token', '/etc/remlab-guard/guard.env',
                   '/var/lib/remlab-guard/bot.log', '/var/lib/remlab-guard/bot-state.json')
# программы, которыми можно прочитать или скопировать любой файл или стать другим пользователем: если sudo разрешает их без
# аргументов (то есть с любыми) — доступ открыт
CHITAYUT = {'sh', 'bash', 'dash', 'zsh', 'su', 'env', 'python', 'python3', 'perl', 'ruby', 'node', 'vi', 'vim', 'nano', 'less', 'more',
            'cat', 'tee', 'cp', 'dd', 'find', 'tar', 'rsync', 'sed', 'awk', 'head', 'tail', 'grep', 'systemd-run', 'install', 'mv', 'strings',
            'xxd', 'od', 'base64', 'openssl', 'curl', 'wget', 'git', 'ssh', 'scp', 'sudoedit', 'docker', 'lxc', 'nsenter', 'chroot',
            'unshare', 'machinectl', 'systemctl', 'script', 'gdb', 'strace', 'ltrace', 'busctl'}
SVOJ_POLZOVATEL = 'remlab-guard'
ZAGOLOVOK = 'may run the following commands'
NET_SUDO = ('may not run sudo', 'is not allowed to run sudo', 'not in the sudoers file')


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


def _komandy(ostalnoe: str) -> list[tuple[str, str]]:
    """Строка правила `(кем) [ТЕГИ:] команда, [ТЕГИ:] команда, (кем) команда` → пары (кем, команда без тегов)."""
    out = []
    for kusok in re.split(r',\s*(?=\()', ostalnoe):
        m = re.match(r'^\s*\(([^)]*)\)\s*(.*)$', kusok)
        if not m:
            continue
        kem, ostatok = m.group(1), m.group(2)
        for c in ostatok.split(','):
            c = re.sub(r'^(?:[A-Z_]+:\s*)+', '', c.strip())
            if c:
                out.append((kem, c))
    return out


def razobrat_sudo(tekst: str, kod: int | None = None) -> tuple[list[str], list[str]]:
    """Вывод `sudo -n -l` → (нарушения, неясно). Закрытым считается ТОЛЬКО распознанное: «sudo не разрешён» или перечень правил без
    опасного. Всё остальное (пусто, пароль, ошибка, незнакомый формат, заголовок без правил) — «неясно», а не «закрыто»."""
    t = (tekst or '').strip()
    nizhe = t.lower()
    if any(s in nizhe for s in NET_SUDO):
        return [], []  # sudo этой учётке не разрешён вовсе
    if not t:
        return [], ['список sudo пуст или не прочитан — проверьте вручную: sudo -l']
    if 'password is required' in nizhe or 'a terminal is required' in nizhe:
        return [], ['sudo просит пароль даже для списка правил — проверьте вручную: sudo -l']
    if kod not in (None, 0):
        return [], [f'sudo -n -l завершился с ошибкой (код {kod}) — проверьте вручную: sudo -l']
    if ZAGOLOVOK not in nizhe:
        return [], ['вывод sudo не распознан (нет списка разрешённых команд) — проверьте вручную: sudo -l']
    narusheniya, pravil = [], 0
    for line in t.splitlines():
        m = re.match(r'^\s*(\([^)]*\)\s*.*)$', line)
        if not m:
            continue
        pravil += 1
        for kem, komanda in _komandy(m.group(1)):
            if komanda.startswith('!'):
                continue  # исключение, не разрешение
            polzovateli = {x for x in re.split(r'[,:\s]+', kem) if x}
            ish = komanda.split()
            prog = ish[0] if ish else ''
            imya = os.path.basename(prog)
            if komanda == 'ALL':
                narusheniya.append(f'sudo БЕЗ ОГРАНИЧЕНИЙ ({kem}) ALL: этой учёткой всё равно можно прочитать любой файл — '
                                   'нужно заменить ALL перечнем конкретных команд (решение владельца)')
            elif any(k in komanda for k in KORNI):
                narusheniya.append(f'sudo разрешает команду с папкой сторожа (программа «{imya}»)')
            elif SVOJ_POLZOVATEL in polzovateli:
                narusheniya.append(f'sudo разрешает работать от имени {SVOJ_POLZOVATEL} (программа «{imya}»)')
            elif re.search(r'[*?\[]', prog) or prog.endswith('/'):
                narusheniya.append(f'sudo разрешает шаблон или целый каталог программ («{imya or prog}») — под ним может быть любая читающая программа')
            elif imya in CHITAYUT and (len(ish) == 1 or '*' in komanda):
                narusheniya.append(f'sudo разрешает «{imya}» с любыми аргументами — им читается всё')
    if not pravil:
        return [], ['заголовок списка есть, а правил не найдено — вывод sudo не распознан, проверьте вручную: sudo -l']
    return narusheniya, []


def spisok_sudo() -> tuple[str, int | None]:
    """Вывод `sudo -n -l` на английском (LC_ALL=C) и код возврата; не вышло запустить — ('', None)."""
    try:
        r = subprocess.run(['sudo', '-n', '-l'], capture_output=True, text=True, timeout=15,
                           env={'LC_ALL': 'C', 'LANG': 'C', 'PATH': os.environ.get('PATH', '/usr/bin:/bin')})
    except (OSError, subprocess.SubprocessError):
        return '', None
    return (r.stdout or '') + (r.stderr or ''), r.returncode


def main() -> int:
    nahodki = proverit_puti()
    tekst, kod = spisok_sudo()
    narusheniya, neyasno = razobrat_sudo(tekst, kod)
    nahodki += narusheniya
    if nahodki:
        print('ДОСТУП НЕ ЗАКРЫТ:')
        for n in nahodki:
            print(' •', n)
        for n in neyasno:
            print(' ? ', n)
        return 1
    if neyasno:
        print('ПРОВЕРКА НЕ ЗАВЕРШЕНА (это НЕ «закрыто»):')
        for n in neyasno:
            print(' ?', n)
        return 2
    print('закрыто: файлы сторожа этой учёткой не читаются, sudo без ALL, без шаблонов и без путей сторожа '
          '(другие каналы доступа этим скриптом не проверяются — см. начало файла)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
