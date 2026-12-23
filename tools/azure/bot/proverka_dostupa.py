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
# утверждённый короткий перечень sudo для учётки директора (тот же, что в infra/azure-guard/sudo-ustanovka.md, блок 3; тест их сверяет)
RAZRESHENO = frozenset({
    '/usr/bin/systemctl status --no-pager remlab-guard-bot.service remlab-guard-klyuch.path remlab-guard.service remlab-guard.timer',
    '/usr/bin/systemctl restart remlab-guard-bot.service remlab-guard-klyuch.path remlab-guard.service remlab-guard.timer',
    '/usr/bin/journalctl -u remlab-guard-bot.service -u remlab-guard.service --no-pager',
})
SUDO = next((p for p in ('/usr/bin/sudo', '/bin/sudo') if os.path.exists(p)), None)
ZAGOLOVOK = 'may run the following commands'
NET_SUDO_STROKA = re.compile(r'^(sorry, user \S+ may not run sudo on \S+\.?|user \S+ is not allowed to run sudo on \S+\.?|\S+ is not in the sudoers file\.?.*)$', re.I)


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
            out.append(('', ''))  # кусок, который не разобрался, — «неясно», а не пропуск (Codex r8)
            continue
        kem, ostatok = m.group(1), m.group(2)
        for c in ostatok.split(','):
            c = c.strip()
            m2 = re.match(r'^((?:[A-Za-z_]+:\s*)*)(.*)$', c)
            tegi = set(re.findall(r'[A-Za-z_]+:', m2.group(1)))
            if tegi - {'NOPASSWD:'}:  # SETENV:, EXEC:, неизвестные теги — это другие полномочия, не «та же команда» (Codex r8 [критично])
                out.append((kem, 'TEG-VNE-PERECHNYA ' + ' '.join(sorted(tegi - {'NOPASSWD:'}))))
                continue
            if m2.group(2).strip():
                out.append((kem, m2.group(2).strip()))
            else:
                out.append((kem, ''))  # пустая часть составного правила — не «потерять», а отметить как неясное
    return out


def _defaults(stroki: list[str]) -> tuple[list[str], list[str]]:
    """Блоки `Matching Defaults entries …` и `Runas and Command-specific defaults …` из `sudo -l` (до заголовка правил) → (нарушения, неясно).
    Опасно то, что возвращает LD_PRELOAD и подобное в окружение root-команды или разрешает передать переменные с командной строки:
    `setenv` (то же, что тег SETENV), `!env_reset`, `env_keep`/`env_check` с LD_* или `*`, `!env_delete`, `env_delete-=…LD_…` (круг 9, советник)."""
    narusheniya, neyasno = [], []
    v_bloke = False
    for line in stroki:
        nizhe = line.strip().lower()
        if not nizhe:
            v_bloke = False
            continue
        if nizhe.startswith('matching defaults entries') or nizhe.startswith('runas and command-specific defaults'):
            v_bloke = True
            continue
        if not v_bloke or not line[:1].isspace():
            continue
        tekst = re.sub(r'^Defaults\S*\s+', '', line.strip())  # «Defaults!/usr/bin/x !env_reset» → «!env_reset»
        for zapis in re.split(r',\s*(?=(?:[^"]*"[^"]*")*[^"]*$)', tekst):
            zapis = zapis.strip()
            m = re.match(r'^(!?)([a-z_0-9]+)(?:([+\-]?)=(.*))?$', zapis)
            if not m:
                neyasno.append('в блоке Defaults списка sudo есть запись, которую не удалось разобрать — проверьте вручную: sudo -l')
                continue
            net, imya, znak, znachenie = m.group(1), m.group(2), m.group(3), (m.group(4) or '')
            if imya == 'setenv' and not net:
                narusheniya.append('Defaults setenv: sudo принимает переменные окружения с командной строки (как тег SETENV) — LD_PRELOAD даёт root')
            elif imya in ('env_reset', 'env_delete') and net:
                narusheniya.append(f'Defaults !{imya}: окружение не очищается — через переменные (LD_*) можно запустить свой код под root')
            elif imya in ('env_keep', 'env_check') and znak != '-' and ('LD_' in znachenie.upper() or '*' in znachenie):
                narusheniya.append(f'Defaults {imya} сохраняет LD_* или всё окружение — через него можно запустить свой код под root')
            elif imya == 'env_delete' and znak == '-' and 'LD_' in znachenie.upper():
                narusheniya.append('Defaults env_delete-= снимает очистку LD_* — через него можно запустить свой код под root')
    return narusheniya, neyasno


def razobrat_sudo(tekst: str, kod: int | None = None) -> tuple[list[str], list[str]]:
    """Вывод `sudo -n -l` → (нарушения, неясно). Закрытым считается ТОЛЬКО распознанное: «sudo не разрешён» или перечень правил без
    опасного. Всё остальное (пусто, пароль, ошибка, незнакомый формат, заголовок без правил) — «неясно», а не «закрыто»."""
    t = (tekst or '').strip()
    nizhe = t.lower()
    if t and kod in (None, 1) and all(NET_SUDO_STROKA.match(s.strip()) for s in t.splitlines() if s.strip()):
        return [], []  # sudo этой учётке не разрешён вовсе: ВЕСЬ вывод — одно сообщение системы, ни правил, ни примесей (Codex r8)
    if not t:
        return [], ['список sudo пуст или не прочитан — проверьте вручную: sudo -l']
    if 'password is required' in nizhe or 'a terminal is required' in nizhe:
        return [], ['sudo просит пароль даже для списка правил — проверьте вручную: sudo -l']
    if kod not in (None, 0):
        return [], [f'sudo -n -l завершился с ошибкой (код {kod}) — проверьте вручную: sudo -l']
    if ZAGOLOVOK not in nizhe:
        return [], ['вывод sudo не распознан (нет списка разрешённых команд) — проверьте вручную: sudo -l']
    narusheniya, neyasno, pravil = [], [], 0
    stroki = t.splitlines()
    nachalo = next(k for k, s in enumerate(stroki) if ZAGOLOVOK in s.lower()) + 1
    n_def, ne_def = _defaults(stroki[:nachalo - 1])
    narusheniya += n_def
    neyasno += ne_def
    for line in stroki[nachalo:]:
        if not line.strip():
            continue
        m = re.match(r'^\s*(\([^)]*\)\s*.*)$', line)
        if not m:  # строка после заголовка, которая не правило (продолжение, предупреждение, вывод другого потока): не знаем, что это
            neyasno.append('в списке sudo есть строка, которую не удалось разобрать — проверьте вручную: sudo -l')
            continue
        pravil += 1
        for kem, komanda in _komandy(m.group(1)):  # пустая и неразобранная часть приходит как ('…', '') → «неясно» ниже
            if not komanda:
                neyasno.append('в правиле sudo есть пустая или не разобранная часть — проверьте вручную: sudo -l')
                continue
            if komanda.startswith('TEG-VNE-PERECHNYA'):
                narusheniya.append(f'sudo даёт команде теги полномочий вне перечня ({komanda.split(" ", 1)[1]}): допустим только NOPASSWD')
                continue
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
            elif ' '.join(ish) not in RAZRESHENO:
                # закрытым считается только утверждённый короткий перечень (Codex r7 [критично] №3): всё прочее — нарушение, даже если
                # программа не в списке «читающих» (chmod, chown, install в каталог кода, systemctl edit…)
                narusheniya.append(f'sudo разрешает команду вне утверждённого перечня (программа «{imya}»): допустимы только три команды из инструкции')
    if not pravil:
        return [], ['заголовок списка есть, а правил не найдено — вывод sudo не распознан, проверьте вручную: sudo -l']
    return narusheniya, neyasno


def spisok_sudo() -> tuple[str, int | None]:
    """Вывод `sudo -n -l` на английском (LC_ALL=C) и код возврата; не вышло запустить — ('', None)."""
    if not SUDO:
        return '', None
    try:
        r = subprocess.run([SUDO, '-n', '-l'], capture_output=True, text=True, timeout=15,
                           env={'LC_ALL': 'C', 'LANG': 'C', 'PATH': '/usr/bin:/bin'})  # sudo — по абсолютному пути, PATH не наследуем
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
    print('закрыто: файлы сторожа этой учёткой не читаются, sudo — только утверждённый перечень из трёх команд '
          '(другие каналы доступа этим скриптом не проверяются — см. начало файла)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
