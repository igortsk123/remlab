#!/usr/bin/env python3
"""napr — сообщения между общим директором и менеджерами-агентами направлений (Z166, этап 4; владелец TG 6636/6688/6692).

Устройство: бот @routerdevremlab_bot опрашивает ТОЛЬКО сессия общего директора на router, значит все слова владельца приходят
ему — он определяет направление («→ 🎨 Покраска») и вызывает napr-otpravit. Менеджеры Telegram не опрашивают, отвечают владельцу
через napr-otvet → napr-bot-send на router (токен только там).

  napr-otpravit N файл [--queue]   директор → менеджер направления N (реестр sessii.tsv): доставка в tmux-окно menedzher-N на
                                   машине менеджера; окна нет — менеджер поднимается (промпт menedzher-N.txt + это сообщение).
  napr-prijom   N [--queue]        принимает сообщение со стандартного ввода НА машине менеджера (зовёт napr-otpravit по ssh).
  napr-otvet    N файл             менеджер → владелец, с меткой направления первой строкой (через napr-bot-send на router).
  napr-nanyat [--proba] N машина имя бриф.md   ведущий направления N нанимает рабочего (Z180-n2): квота ≤ 2 живых на направление, на машине —
                                   память ≥ 1 ГБ, окно 5 ч < 80 %, неделя < 97 %; окно rab-<имя> в сессии рабочих (pakardev — rabochie, иначе work);
                                   след — nanyatye.tsv (состояние, вне git), строка в hod. Первая строка брифа: «[рабочий <имя> <машина>] Zn · …».
  python3 napr.py spisok           реестр.

Путь: router(common) → pakardev → algor (router→algor напрямую нет, проверено 27.12); на router только common@192.168.0.195.
Журнал переписки — N-perepiska.jsonl рядом с кодом (время, кто, куда, №, message_id, длина, sha1; текста и токена нет) — для
квитанций AD2. Окружение для проб: NAPR_SELF, NAPR_SSH, NAPR_TMUX, NAPR_CLAUDE, NAPR_REESTR (sessii.tsv: N · машина · окно — в git), NAPR_STATE_DIR (состояние и поколение — вне git,
по умолчанию ~/.local/state/remlab/napravleniya; метки — только napr_kartochka.METKI), NAPR_ZHURNAL, NAPR_VHOD, NAPR_PROMPT_DIR,
NAPR_MEMINFO, NAPR_PROEKT, NAPR_PRIJOM_PUT, NAPR_BOT_PUT, NAPR_OTVET_KOM, NAPR_WAIT_BUSY, NAPR_PAUSE,
найм: NAPR_NANYAT_PUT, NAPR_KVOTA, NAPR_LIMIT_CMD, NAPR_RAB_SESSIYA, NAPR_HOD, NAPR_MEM_MIN_MB.
Коды napr-otpravit/napr-prijom: 0 доставлено; 2 неверный вызов/нет направления; 10 нет промпта менеджера; 11 менеджер занят;
12 вставка не отправлена; 13 в окне диалог; 14 нет памяти для подъёма; 15 менеджер не поднялся; 20 нет связи с машиной."""
import hashlib
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
MASHINY = {'pakardev': 'pakar@192.168.0.44', 'algor': 'algor@192.168.0.33', 'router': 'common@192.168.0.195', 'common': 'common@192.168.0.45'}   # common — Z180-n2 (ведущие 1/3/5/7); с router — только через pakardev (прямого ssh нет)
PROEKT = '/home/pakar/igor/remlab'
PRIJOM_PUT = PROEKT + '/tools/direktor/napravleniya/napr-prijom'
BOT_PUT = '"$HOME/.local/bin/napr-bot-send"'
OTVET_KOM = 'python3 ' + PROEKT + '/tools/direktor/napravleniya/napr-otvet'
MODEL = 'claude-sonnet-5-5'
MARKERY_DIALOGA = ('Teach auto mode', 'Do you want to', 'Enter to confirm', 'Press Enter to continue', 'trust this folder')
BUSY = 'esc to interrupt'
SESSIYA = 'work'


def okr(name, default=None):
    return os.environ.get(name, default)


def seychas():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def sha1(text):
    return hashlib.sha1(text.encode('utf-8')).hexdigest()


def pauza(s):
    time.sleep(float(okr('NAPR_PAUSE', '1')) * s)


# ───────────────────────────── реестр ─────────────────────────────
POLYA = ('n', 'mashina', 'okno')                 # sessii.tsv в git — только постоянное
POLYA_SOST = ('n', 'sostoyanie', 'pokolenie')    # изменяемое — вне репозитория (sostoyanie.tsv)


def reestr_put():
    return okr('NAPR_REESTR', os.path.join(HERE, 'sessii.tsv'))


def sostoyanie_put():
    return os.path.join(okr('NAPR_STATE_DIR', os.path.expanduser('~/.local/state/remlab/napravleniya')), 'sostoyanie.tsv')


def metka_napravleniya(n):
    """Метка направления — ОДИН источник: napr_kartochka.METKI (a5). Нет модуля или номера — None (вызов откажет понятной строкой)."""
    try:
        import napr_kartochka as nk
    except Exception as e:  # noqa: BLE001 — любой сбой импорта → отказ с причиной, а не своя метка
        print(f'метки направлений не прочитаны (napr_kartochka: {type(e).__name__})', file=sys.stderr)
        return None
    return nk.METKI.get(int(n))


def _tsv(put):
    try:
        for ln in open(put, encoding='utf-8'):
            if ln.strip() and not ln.lstrip().startswith('#'):
                yield ln.rstrip('\n').split('\t')
    except FileNotFoundError:
        return


def sostoyaniya():
    return {p[0]: dict(zip(POLYA_SOST, p[:3])) for p in _tsv(sostoyanie_put()) if len(p) >= 3}


def reestr_chitat():
    """Строки реестра: постоянное из sessii.tsv + метка из napr_kartochka.METKI + состояние из sostoyanie.tsv (нет — net/0)."""
    sost = sostoyaniya()
    rows = []
    for p in _tsv(reestr_put()):
        if len(p) < 3:
            continue
        r = dict(zip(POLYA, p[:3]))
        r['metka'] = metka_napravleniya(r['n'])
        s = sost.get(r['n'], {})
        r['sostoyanie'] = s.get('sostoyanie', 'net')
        r['pokolenie'] = s.get('pokolenie', '0')
        rows.append(r)
    return rows


def reestr_stroka(n):
    for r in reestr_chitat():
        if r['n'] == str(n):
            return r
    return None


def reestr_obnovit(n, **kw):
    """Меняет состояние/поколение направления в sostoyanie.tsv (вне git); запись атомарная (временный файл → rename)."""
    sost = sostoyaniya()
    sost.setdefault(str(n), {'n': str(n), 'sostoyanie': 'net', 'pokolenie': '0'}).update({k: str(v) for k, v in kw.items()})
    put = sostoyanie_put()
    os.makedirs(os.path.dirname(put), exist_ok=True)
    tmp = put + f'.tmp{os.getpid()}'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('# изменяемое состояние менеджеров (не в git): N · состояние · поколение\n')
        for k in sorted(sost, key=int):
            f.write('\t'.join(sost[k][c] for c in POLYA_SOST) + '\n')
    os.replace(tmp, put)


# ───────────────────────────── журнал ─────────────────────────────
def zhurnal_put(n):
    return os.path.join(okr('NAPR_ZHURNAL', HERE), f'{n}-perepiska.jsonl')


def zhurnal_dopisat(n, zapis):
    zapis = dict(zapis, t=seychas())
    with open(zhurnal_put(n), 'a', encoding='utf-8') as f:
        f.write(json.dumps(zapis, ensure_ascii=False) + '\n')


def zhurnal_bezopasno(n, zapis):
    """Сообщение уже доставлено — сбой записи журнала (sshfs) не должен ронять вызов."""
    try:
        zhurnal_dopisat(n, zapis)
    except OSError as e:
        print(f'внимание: журнал не записан ({e.strerror})', file=sys.stderr)


def nomer_soobscheniya(n):
    """Сквозной № сообщения директора направлению (по журналу)."""
    k = 0
    try:
        for ln in open(zhurnal_put(n), encoding='utf-8'):
            try:
                if json.loads(ln).get('kto') == 'direktor':
                    k += 1
            except ValueError:
                pass
    except OSError:
        pass
    return k + 1


# ───────────────────────────── транспорт ─────────────────────────────
def kto_ya():
    return okr('NAPR_SELF') or socket.gethostname().split('.')[0]


def tsepochka(cel, ya=None):
    ya = ya or kto_ya()
    if cel == ya:
        return []
    if cel == 'pakardev':
        return [MASHINY['pakardev']]
    if ya == 'pakardev':
        return [MASHINY[cel]]
    return [MASHINY['pakardev'], MASHINY[cel]]


def argv_tsepochki(cel, komanda):
    hops = tsepochka(cel)
    if not hops:
        return ['bash', '-c', komanda]
    ssh = okr('NAPR_SSH', 'ssh')
    opts = ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'ServerAliveInterval=15']
    cmd = komanda
    for h in reversed(hops[1:]):
        cmd = shlex.join([ssh, *opts, h, cmd])
    return [ssh, *opts, hops[0], cmd]


def zapusk(cel, komanda, vhod='', taimaut=240):
    """→ (код, stdout, stderr). Код 255 ssh = нет связи → 20."""
    try:
        p = subprocess.run(argv_tsepochki(cel, komanda), input=vhod.encode('utf-8'), capture_output=True, timeout=taimaut)
    except subprocess.TimeoutExpired:
        return 20, '', f'таймаут {taimaut} с на {cel}'
    rc = 20 if p.returncode == 255 else p.returncode
    return rc, p.stdout.decode('utf-8', 'replace'), p.stderr.decode('utf-8', 'replace')


def metka_ili_oshibka(n):
    r = reestr_stroka(n)
    if not r:
        print(f'нет направления {n} в реестре {reestr_put()}', file=sys.stderr)
    elif not r['metka']:
        print(f'у направления {n} нет метки в napr_kartochka.METKI', file=sys.stderr)
        return None
    return r


def prochitat(put):
    try:
        t = open(put, encoding='utf-8').read().strip()
    except OSError as e:
        print(f'файл не читается: {put}: {e.strerror}', file=sys.stderr)
        return None
    if not t:
        print(f'файл пуст: {put}', file=sys.stderr)
        return None
    return t


# ───────────────────────────── директор → менеджер ─────────────────────────────
def cmd_otpravit(args):
    queue = '--queue' in args
    args = [a for a in args if a != '--queue']
    if len(args) != 2 or not args[0].isdigit():
        print('использование: napr-otpravit N файл [--queue]', file=sys.stderr)
        return 2
    n = args[0]
    r = metka_ili_oshibka(n)
    t = prochitat(args[1]) if r else None
    if not r or t is None:
        return 2
    k = nomer_soobscheniya(n)
    soobschenie = (f'[директор → {r["metka"]} · №{k}]\n{t}\n\n'
                   f'(ответ владельцу — только так: {okr("NAPR_OTVET_KOM", OTVET_KOM)} {n} <файл с текстом>)')
    komanda = f'python3 {shlex.quote(okr("NAPR_PRIJOM_PUT", PRIJOM_PUT))} {n}' + (' --queue' if queue else '')
    rc, out, err = zapusk(r['mashina'], komanda, soobschenie)
    podnyat = 'NAPR-ITOG podnyat' in out
    itog = 'dostavleno' if rc == 0 else f'oshibka-{rc}'
    zhurnal_bezopasno(n, {'kto': 'direktor', 'kuda': f'menedzher-{n}', 'k': k, 'dlina': len(t), 'sha1': sha1(t), 'itog': itog,
                          'podnyat': podnyat, 'mashina': r['mashina']})
    if rc == 0:
        try:
            gen = int(r['pokolenie'] or 0) + (1 if podnyat else 0)
            reestr_obnovit(n, sostoyanie='zhivoj', pokolenie=gen)
        except OSError as e:
            print(f'внимание: реестр не обновлён ({e.strerror})', file=sys.stderr)
        print(f'доставлено: {r["metka"]} №{k}' + (' (менеджер поднят заново)' if podnyat else ''))
        return 0
    prichiny = {10: 'нет промпта менеджера (menedzher-N.txt)', 11: 'менеджер занят — повторить позже или с --queue',
                12: 'вставка не отправлена', 13: 'в окне менеджера диалог Claude — нужен человек', 14: 'не хватает памяти для подъёма',
                15: 'менеджер не поднялся', 20: 'нет связи с машиной ' + r['mashina']}
    print(f'НЕ доставлено ({r["metka"]}): {prichiny.get(rc, "код " + str(rc))}', file=sys.stderr)
    if err.strip():
        print(err.strip()[-400:], file=sys.stderr)
    return rc


# ───────────────────────────── на машине менеджера ─────────────────────────────
def tmux(*a, vhod=None):
    argv = shlex.split(okr('NAPR_TMUX', 'tmux')) + list(a)
    p = subprocess.run(argv, input=vhod, capture_output=True, text=True)
    return p.returncode, p.stdout


def okno_id(nazvanie):
    rc, out = tmux('list-windows', '-t', SESSIYA, '-F', '#{window_id} #{window_name}')
    if rc != 0:
        return None
    for ln in out.splitlines():
        p = ln.split(' ', 1)
        if len(p) == 2 and p[1] == nazvanie:
            return p[0]
    return None


def ekran(okno):
    return tmux('capture-pane', '-p', '-t', okno)[1]


def zanyato(txt):
    return BUSY in '\n'.join(txt.rstrip().splitlines()[-15:])


def dialog(txt):
    return any(m in txt for m in MARKERY_DIALOGA)


def svobodno_mb():
    try:
        for ln in open(okr('NAPR_MEMINFO', '/proc/meminfo')):
            if ln.startswith('MemAvailable:'):
                return int(ln.split()[1]) // 1024
    except (OSError, ValueError):
        pass
    return 0


def sohranit_vhod(n, text, suffix=''):
    papka = okr('NAPR_VHOD', os.path.expanduser('~/napravleniya/vhod'))
    os.makedirs(papka, exist_ok=True)
    put = os.path.join(papka, f'{n}-{datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")}{suffix}.txt')
    with open(put, 'w', encoding='utf-8') as f:
        f.write(text + '\n')
    return put


def podnyat(n, text):
    """Нет окна менеджера: промпт + первое сообщение → новое окно. → код."""
    prompt = os.path.join(okr('NAPR_PROMPT_DIR', HERE), f'menedzher-{n}.txt')
    if not os.path.isfile(prompt):
        print(f'нет промпта менеджера {prompt}', file=sys.stderr)
        return 10
    nuzhno = int(okr('NAPR_MEM_MIN_MB', '600'))
    if svobodno_mb() < nuzhno:
        print(f'свободно {svobodno_mb()} МБ < {nuzhno} МБ — менеджера не поднимаю', file=sys.stderr)
        return 14
    start = sohranit_vhod(n, open(prompt, encoding='utf-8').read().rstrip() +
                          '\n\n---\nПервое сообщение от общего директора (ты только что поднят):\n\n' + text, '-start')
    nazv = f'menedzher-{n}'
    claude = shlex.join(shlex.split(okr('NAPR_CLAUDE', 'claude')) + ['--model', MODEL, '--effort', 'high', '--permission-mode', 'auto', '-n', nazv])
    shell = f'cd {shlex.quote(okr("NAPR_PROEKT", PROEKT))} || exit 1; exec env REMLAB_ROLE=рабочий {claude} "$(cat {shlex.quote(start)})"'
    cmd = ['bash', '-c', shell]
    if tmux('has-session', '-t', SESSIYA)[0] == 0:
        rc, _ = tmux('new-window', '-d', '-t', SESSIYA + ':', '-n', nazv, *cmd)
    else:
        rc, _ = tmux('new-session', '-d', '-s', SESSIYA, '-n', nazv, '-x', '200', '-y', '50', *cmd)
    if rc != 0:
        return 15
    for _ in range(20):
        pauza(1)
        if okno_id(nazv):
            tmux('set-window-option', '-t', f'{SESSIYA}:{nazv}', 'automatic-rename', 'off')
            return 0
    return 15


def vstavit(okno, put, queue):
    """Окно живое: ждём не занят → C-u → вставка → пауза → Enter → проверка «esc to interrupt». → код."""
    dozhdatsya = float(okr('NAPR_WAIT_BUSY', '120'))
    t0 = time.time()
    while True:
        e = ekran(okno)
        if dialog(e):
            return 13
        if not zanyato(e) or queue:
            break
        if time.time() - t0 > dozhdatsya:
            return 11
        time.sleep(3 * float(okr('NAPR_PAUSE', '1')))
    imya = f'napr-{os.getpid()}-{int(time.time() * 1000)}'
    tmux('send-keys', '-t', okno, 'C-u')
    if tmux('load-buffer', '-b', imya, put)[0] != 0:
        return 12
    tmux('paste-buffer', '-p', '-d', '-b', imya, '-t', okno)
    pauza(2)
    tmux('send-keys', '-t', okno, 'Enter')
    for popytka in range(2):
        for _ in range(10):
            pauza(1)
            e = ekran(okno)
            if dialog(e):
                return 13
            if zanyato(e):
                return 0
        if popytka == 0:
            tmux('send-keys', '-t', okno, 'Enter')
    return 12


def cmd_prijom(args):
    queue = '--queue' in args
    args = [a for a in args if a != '--queue']
    if len(args) != 1 or not args[0].isdigit():
        print('использование: napr-prijom N [--queue] < сообщение', file=sys.stderr)
        return 2
    n = args[0]
    text = sys.stdin.read().strip()
    if not text:
        print('пустое сообщение', file=sys.stderr)
        return 2
    put = sohranit_vhod(n, text)
    nazv = f'menedzher-{n}'
    okno = okno_id(nazv)
    if okno is None:
        rc = podnyat(n, text)
        if rc == 0:
            print('NAPR-ITOG podnyat')
        return rc
    rc = vstavit(okno, put, queue)
    if rc == 0:
        print('NAPR-ITOG dostavleno')
    return rc


# ───────────────────────────── менеджер → владелец ─────────────────────────────
def cmd_otvet(args):
    if len(args) != 2 or not args[0].isdigit():
        print('использование: napr-otvet N файл', file=sys.stderr)
        return 2
    n = args[0]
    r = metka_ili_oshibka(n)
    t = prochitat(args[1]) if r else None
    if not r or t is None:
        return 2
    komanda = f'python3 {okr("NAPR_BOT_PUT", BOT_PUT)} --napr {n} --metka {shlex.quote(r["metka"])} --tema {n}'      # тема группы — из gruppa-temy.tsv на router; нет группы — личный чат (Z180-n2 К1)
    rc, out, err = zapusk('router', komanda, t, taimaut=90)
    ids, fmt, adres, tema = [], None, None, None
    try:
        d = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
        ids, fmt = d.get('message_ids') or [], d.get('format')
        adres, tema = d.get('adres'), d.get('tema')
    except ValueError:
        pass
    zhurnal_bezopasno(n, {'kto': f'menedzher-{n}', 'kuda': 'vladelec', 'message_ids': ids, 'format': fmt, 'adres': adres, 'tema': tema, 'dlina': len(t), 'sha1': sha1(t),
                          'itog': 'dostavleno' if rc == 0 else f'oshibka-{rc}'})
    if rc == 0:
        print(f'отправлено владельцу ({r["metka"]}): сообщения {", ".join(str(i) for i in ids)}' + (f' в тему группы {tema}' if adres == 'gruppa' else ' в личный чат') +
              (' — без разметки' if fmt == 'text' else ''))
        return 0
    print(f'НЕ отправлено владельцу ({r["metka"]}), код {rc}', file=sys.stderr)
    if err.strip():
        print(err.strip()[-400:], file=sys.stderr)
    return rc


# ───────────────────────────── ведущий нанимает рабочего (Z180-n2, К3; слово владельца TG 7617) ─────────────────────────────
NANYAT_PUT = PROEKT + '/tools/direktor/napravleniya/napr-nanyat'
HOD_PUT = '~/remlab-logs/T-20261225-proverka/hod.txt'
RAB_SESSII = {'pakardev': 'rabochie'}              # tmux-сессия рабочих; на остальных машинах — work (как окна ведущих)
KVOTA = 2                                          # живых нанятых рабочих на одно направление (директор 28.12)
OKNO_MAKS, NEDELYA_MAKS, MIN_MB = 80, 97, 1024     # окно 5 ч < 80 %, неделя < 97 %, свободно ≥ 1 ГБ — правила распределения нагрузки владельца
RX_IMYA = re.compile(r'^[a-z][a-z0-9-]{1,19}$')
RX_PERVAYA = re.compile(r'^\[рабочий (\S+) (\S+)\] (Z\d+) · \S')
KODY_NANYAT = {2: 'неверный вызов', 14: 'не хватает памяти на машине', 15: 'рабочий не поднялся', 20: 'нет связи с машиной',
               30: 'квота: у направления уже столько живых рабочих, сколько разрешено', 31: 'бриф не по формату (первая строка «[рабочий <имя> <машина>] Zn · …»)',
               32: 'машина неизвестна', 33: 'окно 5 часов на машине ≥ 80 %', 34: 'неделя на машине ≥ 97 %', 35: 'лимит машины не прочитан',
               36: 'окно с таким именем уже есть'}


def nanyatye_put():
    return os.path.join(os.path.dirname(sostoyanie_put()), 'nanyatye.tsv')


def nanyatye_chitat():
    """Нанятые рабочие (постоянный след, вне git): [dict(vremya, n, imya, mashina, okno, z)]. Нет файла — пусто."""
    out = []
    try:
        for ln in open(nanyatye_put(), encoding='utf-8'):
            p = ln.rstrip('\n').split('\t')
            if len(p) >= 6 and p[1].isdigit():
                out.append(dict(zip(('vremya', 'n', 'imya', 'mashina', 'okno', 'z'), p)))
    except OSError:
        pass
    return out


def okna_mashiny(mashina):
    """Имена всех окон tmux на машине → (множество, ssh_ok). Нет связи — (пусто, False)."""
    rc, out, _ = zapusk(mashina, 'tmux list-windows -a -F "#{window_name}" 2>/dev/null; true', taimaut=45)
    return set(out.split()) if rc == 0 else set(), rc == 0


def london_chm():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo('Europe/London')).strftime('%H:%M')
    except Exception:  # noqa: BLE001 — нет таблицы часовых поясов: UTC (зимой совпадает с Лондоном)
        return datetime.now(timezone.utc).strftime('%H:%M')


def limity_mashiny():
    """На ЭТОЙ машине: limit-tekst → (окно 5 ч %, неделя %); не прочитано — None на месте числа."""
    p = subprocess.run(['bash', '-c', okr('NAPR_LIMIT_CMD', '~/.local/bin/limit-tekst 2>/dev/null')], capture_output=True, text=True)
    t = p.stdout
    a, b = re.search(r'5 часов\D{1,6}(\d+)\s*%', t), re.search(r'неделя\D{1,6}(\d+)\s*%', t)
    return (int(a[1]) if a else None), (int(b[1]) if b else None)


def nanyat_na_mashine(n, imya, proba):
    """Выполняется НА машине рабочего: бриф — со стандартного ввода. Проверки → окно `rab-<имя>` в сессии рабочих. → код."""
    brif = sys.stdin.read().strip()
    sessiya = okr('NAPR_RAB_SESSIYA') or RAB_SESSII.get(kto_ya(), SESSIYA)
    nazv = f'rab-{imya}'
    if not brif or not RX_PERVAYA.match(brif.splitlines()[0]) or not RX_IMYA.match(imya):
        print('бриф не по формату', file=sys.stderr)
        return 31
    rc, out = tmux('list-windows', '-a', '-F', '#{window_name}')
    if nazv in out.split():
        print(f'окно {nazv} уже есть', file=sys.stderr)
        return 36
    svobodno, nuzhno = svobodno_mb(), int(okr('NAPR_MEM_MIN_MB', str(MIN_MB)))
    if svobodno < nuzhno:
        print(f'свободно {svobodno} МБ < {nuzhno} МБ — рабочего не поднимаю', file=sys.stderr)
        return 14
    okno5, nedelya = limity_mashiny()
    if okno5 is None or nedelya is None:
        print('лимит машины не прочитан (limit-tekst)', file=sys.stderr)
        return 35
    if okno5 >= OKNO_MAKS:
        print(f'окно 5 часов {okno5} % ≥ {OKNO_MAKS} %', file=sys.stderr)
        return 33
    if nedelya >= NEDELYA_MAKS:
        print(f'неделя {nedelya} % ≥ {NEDELYA_MAKS} %', file=sys.stderr)
        return 34
    if proba:
        print(f'NAPR-ITOG proba ok память {svobodno} МБ окно5ч {okno5} % неделя {nedelya} %')
        return 0
    start = sohranit_vhod(n, brif, f'-rab-{imya}-start')
    claude = shlex.join(shlex.split(okr('NAPR_CLAUDE', 'claude')) + ['--model', MODEL, '--effort', 'high', '--permission-mode', 'auto', '-n', imya])
    shell = f'cd {shlex.quote(okr("NAPR_PROEKT", PROEKT))} || exit 1; exec env REMLAB_ROLE=рабочий {claude} "$(cat {shlex.quote(start)})"'
    cmd = ['bash', '-c', shell]
    if tmux('has-session', '-t', sessiya)[0] == 0:
        rc, _ = tmux('new-window', '-d', '-t', sessiya + ':', '-n', nazv, *cmd)
    else:
        rc, _ = tmux('new-session', '-d', '-s', sessiya, '-n', nazv, '-x', '200', '-y', '50', *cmd)
    if rc != 0:
        return 15
    for _ in range(20):
        pauza(1)
        if nazv in tmux('list-windows', '-a', '-F', '#{window_name}')[1].split():
            tmux('set-window-option', '-t', f'{sessiya}:{nazv}', 'automatic-rename', 'off')
            print(f'NAPR-ITOG nanyat {sessiya}:{nazv}')
            return 0
    return 15


def cmd_nanyat(args):
    """napr-nanyat [--proba] N машина имя бриф.md — ведущий направления N нанимает рабочего (проверки кодом, потом окно на машине)."""
    proba = '--proba' in args
    na_mashine = '--na-mashine' in args
    args = [a for a in args if a not in ('--proba', '--na-mashine')]
    if na_mashine:
        if len(args) != 2 or not args[0].isdigit():
            return 2
        return nanyat_na_mashine(args[0], args[1], proba)
    if len(args) != 4 or not args[0].isdigit():
        print('использование: napr-nanyat [--proba] N машина имя бриф.md', file=sys.stderr)
        return 2
    n, mashina, imya, put = args
    r = metka_ili_oshibka(n)
    brif = prochitat(put) if r else None
    if not r or brif is None:
        return 2

    def otkaz(rc, dop=''):
        print(f'НЕ нанят ({r["metka"]}): {KODY_NANYAT.get(rc, "код " + str(rc))}' + (f' — {dop}' if dop else ''), file=sys.stderr)
        zhurnal_bezopasno(n, {'kto': f'menedzher-{n}', 'kuda': 'nanyat', 'imya': imya, 'mashina': mashina, 'itog': f'oshibka-{rc}'})
        return rc

    if mashina not in MASHINY:
        return otkaz(32, f'есть: {", ".join(MASHINY)}')
    m = RX_PERVAYA.match(brif.splitlines()[0]) if RX_IMYA.match(imya) else None
    if not m or m[1] != imya or m[2] != mashina:
        return otkaz(31, f'ждали «[рабочий {imya} {mashina}] Zn · …»')
    z = m[3]
    kvota = int(okr('NAPR_KVOTA', str(KVOTA)))
    zhivye, bez_svyazi = [], False
    po_mashinam = {}
    for row in (x for x in nanyatye_chitat() if x['n'] == n):
        if row['mashina'] not in po_mashinam:
            po_mashinam[row['mashina']] = okna_mashiny(row['mashina'])
        okna, ok = po_mashinam[row['mashina']]
        if row['okno'] in okna or not ok:
            zhivye.append(row['imya'])
            bez_svyazi = bez_svyazi or not ok
    if len(zhivye) >= kvota:
        return otkaz(30, f'живых {len(zhivye)} из {kvota}: {", ".join(zhivye)}' + (' (связи с машиной нет — считаю живыми)' if bez_svyazi else ''))
    komanda = f'python3 {shlex.quote(okr("NAPR_NANYAT_PUT", NANYAT_PUT))} --na-mashine' + (' --proba' if proba else '') + f' {n} {shlex.quote(imya)}'
    rc, out, err = zapusk(mashina, komanda, brif, taimaut=180)
    if rc != 0:
        if err.strip():
            print(err.strip()[-300:], file=sys.stderr)
        return otkaz(rc)
    if proba:
        print(f'проверки пройдены, рабочий не нанят (--proba): {out.strip().splitlines()[-1] if out.strip() else ""}')
        return 0
    okno = f'rab-{imya}'
    try:
        os.makedirs(os.path.dirname(nanyatye_put()), exist_ok=True)
        with open(nanyatye_put(), 'a', encoding='utf-8') as f:
            f.write('\t'.join([seychas(), n, imya, mashina, okno, z]) + '\n')
    except OSError as e:
        print(f'внимание: след найма не записан ({e.strerror})', file=sys.stderr)
    stroka = f'[{london_chm()}] direktor-napr{n} НАНЯТ рабочий {imya} ({mashina}, окно {okno}) на {z}: ведущий {r["metka"]}; у направления живых {len(zhivye) + 1} из {kvota}'
    zapusk('pakardev', f'printf "%s\\n" {shlex.quote(stroka)} >> {okr("NAPR_HOD", HOD_PUT)}', taimaut=60)
    zhurnal_bezopasno(n, {'kto': f'menedzher-{n}', 'kuda': 'nanyat', 'imya': imya, 'mashina': mashina, 'z': z, 'itog': 'nanyat', 'zhivyh': len(zhivye) + 1})
    print(f'нанят: {imya} на {mashina} ({okno}), {z}; у направления живых {len(zhivye) + 1} из {kvota}')
    return 0


def cmd_spisok(_args):
    for r in reestr_chitat():
        print('\t'.join(str(r[k]) for k in ('n', 'metka', 'mashina', 'okno', 'sostoyanie', 'pokolenie')))
    return 0


def main(rol, argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    f = {'otpravit': cmd_otpravit, 'prijom': cmd_prijom, 'otvet': cmd_otvet, 'nanyat': cmd_nanyat, 'spisok': cmd_spisok}.get(rol)
    if not f:
        print('роли: otpravit | prijom | otvet | nanyat | spisok', file=sys.stderr)
        return 2
    return f(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else '', sys.argv[2:]))
