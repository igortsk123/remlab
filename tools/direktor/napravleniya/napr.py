#!/usr/bin/env python3
"""napr — сообщения между общим директором и менеджерами-агентами направлений (Z166, этап 4; владелец TG 6636/6688/6692).

Устройство: бот @routerdevremlab_bot опрашивает ТОЛЬКО сессия общего директора на router, значит все слова владельца приходят
ему — он определяет направление («→ 🎨 Покраска») и вызывает napr-otpravit. Менеджеры Telegram не опрашивают, отвечают владельцу
через napr-otvet → napr-bot-send на router (токен только там).

  napr-otpravit N файл [--queue]   директор → менеджер направления N (реестр sessii.tsv): доставка в tmux-окно menedzher-N на
                                   машине менеджера; окна нет — менеджер поднимается (промпт menedzher-N.txt + это сообщение).
  napr-prijom   N [--queue] [--id ЧАТ_СООБЩЕНИЕ]   принимает сообщение со стандартного ввода НА машине менеджера (зовёт napr-otpravit по ssh);
                                   с --id (постоянный идентификатор «чат+сообщение» Telegram) повтор того же сообщения в окно НЕ вставляется:
                                   журнал доставленных dostavleno-N.tsv на машине менеджера, ответ NAPR-ITOG povtor (Z180-n6, дубль при перезапуске).
  napr-otvet    N файл             менеджер → владелец, с меткой направления первой строкой (через napr-bot-send на router).
  napr-prinyal  N k                менеджер отмечает приём сообщения №k (команда стоит в конце сообщения директора); napr-otpravit ждёт отметку
                                   NAPR_ACK_WAIT с (180) и без неё выходит с кодом 17 «приём не подтверждён»; napr-neprinyatye [N] — список таких сообщений.
  napr-marshrut --thread T --msg ID [--chat C] [--ot КТО] [--vlozhenie П] файл   сообщение владельца из темы группы → направление по gruppa-temy.tsv → napr-otpravit
                                   с записью <состояние>/vhod-vladelca/<чат>_<№>.json ДО доставки; General/чужой чат/lichka → код 3 (остаётся директору);
                                   повтор того же сообщения не дублируется; napr-marshrut --povtor — добить очередь, --spisok — что не принято.
  napr-nanyat [--proba] N машина имя бриф.md   ведущий направления N нанимает рабочего (Z180-n2): квота ≤ 2 живых на направление, на машине —
                                   память ≥ 1 ГБ, окно 5 ч < 80 %, неделя < 97 %; окно rab-<имя> в сессии рабочих (pakardev — rabochie, иначе work);
                                   след — nanyatye.tsv (состояние, вне git), строка в hod. Первая строка брифа: «[рабочий <имя> <машина>] Zn · …».
  python3 napr.py spisok           реестр.

Путь: router(common) → pakardev → algor (router→algor напрямую нет, проверено 27.12); на router только common@192.168.0.195.
Журнал переписки — N-perepiska.jsonl рядом с кодом (время, кто, куда, №, message_id, длина, sha1; текста и токена нет) — для
квитанций AD2. Окружение для проб: NAPR_SELF, NAPR_SSH, NAPR_TMUX, NAPR_CLAUDE, NAPR_REESTR (sessii.tsv: N · машина · окно — в git), NAPR_STATE_DIR (состояние и поколение — вне git,
по умолчанию ~/.local/state/remlab/napravleniya; метки — только napr_kartochka.METKI), NAPR_ZHURNAL, NAPR_VHOD, NAPR_PROMPT_DIR,
NAPR_MEMINFO, NAPR_PROEKT, NAPR_PRIJOM_PUT, NAPR_BOT_PUT, NAPR_OTVET_KOM, NAPR_WAIT_BUSY, NAPR_PAUSE,
приём: NAPR_PRINYAL_PUT, NAPR_ACK_WAIT; маршрут: NAPR_GRUPPA_TEMY; найм: NAPR_NANYAT_PUT, NAPR_KVOTA, NAPR_LIMIT_CMD, NAPR_RAB_SESSIYA, NAPR_HOD, NAPR_MEM_MIN_MB.
Коды napr-otpravit/napr-prijom: 0 доставлено; 2 неверный вызов/нет направления; 10 нет промпта менеджера; 11 менеджер занят;
12 вставка не отправлена; 13 в окне диалог; 14 нет памяти для подъёма; 15 менеджер не поднялся; 20 нет связи с машиной."""
import fcntl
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
PRINYAL_PUT = PROEKT + '/tools/direktor/napravleniya/napr-prinyal'
STATE_UMOLCH = '~/.local/state/remlab/napravleniya'         # состояние вне git (на каждой машине своё)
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
    return os.path.join(okr('NAPR_STATE_DIR', os.path.expanduser(STATE_UMOLCH)), 'sostoyanie.tsv')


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


def zhurnal_objekt(ln):
    """Строка журнала → dict; не json или не объект (5, null, [..], обрыв) → None: одна битая строка не роняет разбор остальных."""
    try:
        e = json.loads(ln)
    except ValueError:
        return None
    return e if isinstance(e, dict) else None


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
            e = zhurnal_objekt(ln)
            if e and e.get('kto') == 'direktor':
                k += 1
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
        p = subprocess.run(argv_tsepochki(cel, komanda), input=vhod if isinstance(vhod, bytes) else vhod.encode('utf-8'), capture_output=True, timeout=taimaut)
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
RX_ID = re.compile(r'^-?[0-9A-Za-z_.\-]{1,80}$')


def vyrezat_parametr(args, imya):
    """['--id', 'X', …] → (значение|None, остальные args); значение без аргумента — (False, args)."""
    if imya not in args:
        return None, args
    i = args.index(imya)
    if i + 1 >= len(args):
        return False, args
    return args[i + 1], args[:i] + args[i + 2:]


def zhurnal_est_k(n, k):
    """В журнале уже есть отправка директора №k (значит № потрачен и повторная запись его не удвоит)."""
    try:
        for ln in open(zhurnal_put(n), encoding='utf-8'):
            z = zhurnal_objekt(ln)
            if z and z.get('kto') == 'direktor' and z.get('k') == k:
                return True
    except OSError:
        pass
    return False


def cmd_otpravit(args):
    queue = '--queue' in args
    args = [a for a in args if a != '--queue']
    id_soobsch, args = vyrezat_parametr(args, '--id')
    k_zadan, args = vyrezat_parametr(args, '--k')
    if len(args) != 2 or not args[0].isdigit() or id_soobsch is False or k_zadan is False or (id_soobsch and not RX_ID.match(id_soobsch)) or (k_zadan and not k_zadan.isdigit()):
        print('использование: napr-otpravit N файл [--queue] [--id ЧАТ_СООБЩЕНИЕ] [--k №]', file=sys.stderr)
        return 2
    n = args[0]
    r = metka_ili_oshibka(n)
    t = prochitat(args[1]) if r else None
    if not r or t is None:
        return 2
    k = int(k_zadan) if k_zadan else nomer_soobscheniya(n)           # № закреплён за сообщением при повторе (Z180-n6): тот же №, а не следующий
    soobschenie = (f'[директор → {r["metka"]} · №{k}]\n{t}\n\n'
                   f'(ответ владельцу — только так: {okr("NAPR_OTVET_KOM", OTVET_KOM)} {n} <файл с текстом>)\n'
                   f'(ПЕРВЫМ ДЕЛОМ, до работы, подтверди приём №{k}: python3 {okr("NAPR_PRINYAL_PUT", PRINYAL_PUT)} {n} {k})')
    komanda = f'python3 {shlex.quote(okr("NAPR_PRIJOM_PUT", PRIJOM_PUT))} {n}' + (' --queue' if queue else '') + (f' --id {shlex.quote(id_soobsch)}' if id_soobsch else '')
    rc, out, err = zapusk(r['mashina'], komanda, soobschenie)
    podnyat = 'NAPR-ITOG podnyat' in out
    povtor = rc == 0 and 'NAPR-ITOG povtor' in out                     # получатель уже вставлял это сообщение: второго раза нет
    itog = ('dostavleno-ranee' if povtor else 'dostavleno') if rc == 0 else f'oshibka-{rc}'
    if povtor and zhurnal_est_k(n, k):
        zhurnal_bezopasno(n, {'kto': 'napr', 'kuda': 'direktor', 'k': k, 'itog': 'povtor-ne-vstavlen', 'id': id_soobsch})     # № уже потрачен: не «direktor», чтобы не удвоить счёт
    else:
        zhurnal_bezopasno(n, {'kto': 'direktor', 'kuda': f'menedzher-{n}', 'k': k, 'dlina': len(t), 'sha1': sha1(t), 'itog': itog,
                              'podnyat': podnyat, 'mashina': r['mashina'], **({'id': id_soobsch} if id_soobsch else {})})
    if rc == 0:
        try:
            gen = int(r['pokolenie'] or 0) + (1 if podnyat else 0)
            reestr_obnovit(n, sostoyanie='zhivoj', pokolenie=gen)
        except OSError as e:
            print(f'внимание: реестр не обновлён ({e.strerror})', file=sys.stderr)
        print(f'доставлено: {r["metka"]} №{k}' + (' (менеджер поднят заново)' if podnyat else '') + (' — повтор, второй раз в окно НЕ вставлен' if povtor else ''))
        zhdat = int(okr('NAPR_ACK_WAIT', '180'))
        if zhdat < 0:                                      # -1 — приём не проверять (только для проб и разовых случаев; по умолчанию проверяется)
            return 0
        if prinyato_li(r['mashina'], n, k, zhdat):
            zhurnal_bezopasno(n, {'kto': f'menedzher-{n}', 'kuda': 'direktor', 'k': k, 'itog': 'prinyato'})
            print(f'приём подтверждён менеджером: №{k}')
            return 0
        zhurnal_bezopasno(n, {'kto': 'napr', 'kuda': 'direktor', 'k': k, 'itog': 'ne-podtverzhdeno', 'zhdali_s': zhdat})
        print(f'ПРИЁМ №{k} НЕ ПОДТВЕРЖДЁН: окно получило текст, но менеджер за {zhdat} с не отметил приём — не считать прочитанным; '
              f'повторять не надо, смотри `napr-neprinyatye`', file=sys.stderr)
        return 17
    prichiny = {10: 'нет промпта менеджера (menedzher-N.txt)', 11: 'менеджер занят — повторить позже или с --queue',
                12: 'вставка не отправлена', 13: 'в окне менеджера диалог Claude — нужен человек', 14: 'не хватает памяти для подъёма',
                15: 'менеджер не поднялся', 16: 'окно ведущего не найдено на его машине', 17: 'приём не подтверждён менеджером', 20: 'нет связи с машиной ' + r['mashina']}
    print(f'НЕ доставлено ({r["metka"]}): {prichiny.get(rc, "код " + str(rc))}', file=sys.stderr)
    if err.strip():
        print(err.strip()[-400:], file=sys.stderr)
    return rc


# ───────────────────────────── на машине менеджера ─────────────────────────────
def tmux(*a, vhod=None):
    argv = shlex.split(okr('NAPR_TMUX', 'tmux')) + list(a)
    p = subprocess.run(argv, input=vhod, capture_output=True, text=True)
    return p.returncode, p.stdout


def okno_id(nazvanie, sessiya=None):
    rc, out = tmux('list-windows', '-t', sessiya or SESSIYA, '-F', '#{window_id} #{window_name}')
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


def dostavleno_lokalno(n):
    return os.path.join(os.path.dirname(sostoyanie_put()), f'dostavleno-{n}.tsv')


def cmd_prijom(args):
    queue = '--queue' in args
    args = [a for a in args if a != '--queue']
    id_soobsch, args = vyrezat_parametr(args, '--id')
    if len(args) != 1 or not args[0].isdigit() or id_soobsch is False or (id_soobsch and not RX_ID.match(id_soobsch)):
        print('использование: napr-prijom N [--queue] [--id ЧАТ_СООБЩЕНИЕ] < сообщение', file=sys.stderr)
        return 2
    n = args[0]
    text = sys.stdin.read().strip()
    if not text:
        print('пустое сообщение', file=sys.stderr)
        return 2
    if not id_soobsch:
        return prijom_vstavit(n, text, queue)
    # Защита от дубля (Z180-n6): постоянный идентификатор «чат+сообщение» на стороне ПОЛУЧАТЕЛЯ. Отправитель мог упасть после вставки и до подтверждения —
    # его повтор приходит с тем же id: уже вставлено — в окно второй раз не кладём. Проверка и вставка — под замком (два повтора разом не вставят дважды),
    # запись в журнал — сразу после успешной вставки (сбой вставки id не записывает: такое сообщение можно доставить заново).
    try:
        put_zh = dostavleno_lokalno(n)
        os.makedirs(os.path.dirname(put_zh), exist_ok=True)
        zh = open(put_zh, 'a+', encoding='utf-8')
    except OSError as e:
        print(f'журнал доставленных не открыт ({e.strerror}) — доставка не начата, чтобы не задвоить', file=sys.stderr)
        return 2
    with zh:
        fcntl.flock(zh, fcntl.LOCK_EX)
        zh.seek(0)
        if id_soobsch in {ln.split('\t')[0] for ln in zh.read().splitlines()}:
            print('NAPR-ITOG povtor')
            return 0
        rc = prijom_vstavit(n, text, queue)
        if rc == 0:
            zh.write(f'{id_soobsch}\t{seychas()}\n')
            zh.flush()
            os.fsync(zh.fileno())
        return rc


def prijom_vstavit(n, text, queue):
    put = sohranit_vhod(n, text)
    r = reestr_stroka(n)
    if r and ':' in r['okno']:                              # Z180-n13: ведущий — уже живое окно (common:remlab-c1), менеджера menedzher-N не заводим
        ses, _, nazv = r['okno'].partition(':')
        okno = okno_id(nazv, ses)
        if okno is None:
            print(f'окно ведущего {r["okno"]} на этой машине не найдено — ничего не поднимаю', file=sys.stderr)
            return 16
        rc = vstavit(okno, put, queue)
        if rc == 0:
            print('NAPR-ITOG dostavleno')
        return rc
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


# ───────────────────────────── подтверждение приёма конкретного сообщения (Z180-n2, приёмка Astra P1) ─────────────────────────────
# Окно и «занят» не доказывают, что менеджер прочёл именно это сообщение: в конце каждого сообщения стоит команда napr-prinyal N k,
# менеджер выполняет её первым делом, она пишет строку «k · время» в prinyato-N.tsv НА его машине. Отправитель после вставки ждёт эту строку.
def prinyato_lokalno(n):
    return os.path.join(os.path.dirname(sostoyanie_put()), f'prinyato-{n}.tsv')


def prinyato_udalyonno(n):
    """Путь prinyato-N.tsv для команды на машине менеджера (домашняя папка — ЕЁ, не отправителя)."""
    p = okr('NAPR_STATE_DIR', STATE_UMOLCH).rstrip('/') + f'/prinyato-{n}.tsv'
    return '"$HOME"' + shlex.quote(p[1:]) if p.startswith('~') else shlex.quote(p)


def prinyatye(mashina, n):
    """→ (множество принятых №, связь есть). Отметку napr-prinyal пишет та машина, где команду ЗАПУСТИЛИ: ведущие гоняют проектные команды через r, то есть на pakardev,
    а не на своей машине (проверка 7 тем 29.12: все 7 приняли за 5–26 с, а отправитель видел «не подтверждён»). Поэтому смотрим на машину ведущего И на pakardev;
    № сообщения в направлении сквозной, отметки разных машин не спутаются. «Связь есть» — по машине ведущего, как раньше."""
    est, svyaz = set(), False
    for m in ([mashina] if mashina == 'pakardev' else [mashina, 'pakardev']):
        rc, out, _ = zapusk(m, f'cut -f1 {prinyato_udalyonno(n)} 2>/dev/null; true', taimaut=60)
        if rc == 0:
            est |= set(out.split())
            svyaz = svyaz or m == mashina
    return est, svyaz


def prinyato_li(mashina, n, k, zhdat):
    for popytka in range(zhdat // 5 + 1):
        if popytka:
            pauza(5)
        if str(k) in prinyatye(mashina, n)[0]:
            return True
    return False


def cmd_prinyal(args):
    """napr-prinyal N k — менеджер отмечает, что прочёл сообщение №k директора (запускается НА машине менеджера)."""
    if len(args) != 2 or not args[0].isdigit() or not args[1].isdigit():
        print('использование: napr-prinyal N k', file=sys.stderr)
        return 2
    put = prinyato_lokalno(args[0])
    try:
        os.makedirs(os.path.dirname(put), exist_ok=True)
        with open(put, 'a', encoding='utf-8') as f:
            f.write(f'{args[1]}\t{seychas()}\n')
    except OSError as e:
        print(f'приём не записан: {e.strerror}', file=sys.stderr)
        return 1
    print(f'принято №{args[1]} (направление {args[0]})')
    return 0


def cmd_neprinyatye(args):
    """napr-neprinyatye [N] — сообщения директора, доставленные в окно, но не отмеченные менеджером (по журналу и prinyato-N.tsv машины)."""
    nn = [a for a in args if a.isdigit()]
    est = False
    for r in reestr_chitat():
        if nn and r['n'] not in nn:
            continue
        dostavleno, prinyato = {}, set()
        try:
            for ln in open(zhurnal_put(r['n']), encoding='utf-8'):
                z = zhurnal_objekt(ln)
                if not z:
                    continue
                if z.get('kto') == 'direktor' and z.get('itog') == 'dostavleno':
                    dostavleno[str(z.get('k'))] = z.get('t', '')
                elif z.get('itog') == 'prinyato':
                    prinyato.add(str(z.get('k')))
        except OSError:
            continue
        udalyonnye, svyaz = prinyatye(r['mashina'], r['n'])
        for k, t in dostavleno.items():
            if k not in prinyato and k not in udalyonnye:
                est = True
                print(f'{r["metka"]} №{k} — доставлено {t}, приём не подтверждён' + ('' if svyaz else ' (связи с машиной нет — не проверено)'))
    if not est:
        print('неподтверждённых нет')
    return 0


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


# ───────────────────────────── слово владельца без ответа ведущего: напоминание (Z180-n16; цель 5 направления №1, владелец TG 759) ─────────────────────────────
NEOTVET_CHASOV = 2.0       # без ответа столько часов → строка ведущему в окно и директору (раз на слово)
NEOTVET_OKNO = 48.0        # слова старше — не трогаем (давно разобраны вручную или потеряли смысл)


def vremya_razbor(s):
    try:
        return datetime.strptime(s, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def otvechal_li(n, s):
    """Ведущий направления n ответил владельцу в тему не раньше времени слова s? По журналу направления: kuda=vladelec, itog=dostavleno.
    → True | False | None (журнал не читается — неизвестно, не напоминаем)."""
    try:
        with open(zhurnal_put(n), encoding='utf-8') as f:
            for ln in f:
                e = zhurnal_objekt(ln)
                if e and e.get('kuda') == 'vladelec' and e.get('itog') == 'dostavleno' and str(e.get('t', '')) >= s:
                    return True
    except FileNotFoundError:
        return False
    except OSError:
        return None
    return False


def tolchok_direktoru(tekst):
    """Строка директору в его окно (так же, как сторож CI: машина — из шапки плана). Не вышло — False (строка в ХОД всё равно пишется)."""
    kom = okr('NAPR_DIREKTORU_KOM')
    if kom:                                                    # для проб: команда, получающая строку на stdin
        return zapusk('router', kom, tekst, taimaut=60)[0] == 0
    try:
        for p in (PROEKT + '/tools/direktor', PROEKT + '/tools/ops'):
            if p not in sys.path:
                sys.path.insert(0, p)
        import kto as KTO
        import ci_watch as CW
        return bool(CW.Real().tmux(KTO.iz_plana(), tekst))
    except Exception:  # noqa: BLE001 — любой сбой: окно директора не достали
        return False


def cmd_napomni(args):
    """napr-napomni [--chasov X] [--proba]: слова владельца без ответа ведущего X часов (по умолчанию 2) → строка ведущему и директору, раз на слово.
    Ответ — запись журнала направления «kuda=vladelec, itog=dostavleno» не раньше слова. --proba — только показать, ничего не слать и не помечать."""
    proba = '--proba' in args
    args = [a for a in args if a != '--proba']
    try:
        chasov = float(okr('NAPR_NEOTVET_CHASOV', NEOTVET_CHASOV))
        okno = float(okr('NAPR_NEOTVET_OKNO', NEOTVET_OKNO))
        if args[:1] == ['--chasov'] and len(args) == 2:
            chasov = float(args[1])
        elif args:
            raise ValueError
    except ValueError:
        print('использование: napr-napomni [--chasov ЧАСОВ] [--proba]', file=sys.stderr)
        return 2
    os.environ.setdefault('NAPR_ACK_WAIT', '-1')              # напоминание приём не ждёт: ведущий отметит его сам
    teper = datetime.now(timezone.utc)
    nashlos = 0
    for imya in sorted(os.listdir(vhod_papka())) if os.path.isdir(vhod_papka()) else []:
        put = os.path.join(vhod_papka(), imya)
        z = vhod_chitat(put)
        if not isinstance(z, dict) or not all(z.get(k) for k in ('n', 'chat', 'msg')):     # битая запись входа: пропускаем, остальные слова не страдают
            continue
        t = vremya_razbor(z.get('vremya'))
        if t is None or (z.get('napomneno_ved') and z.get('napomneno_dir')):
            continue
        chasy = (teper - t).total_seconds() / 3600
        if chasy < chasov or chasy > okno or otvechal_li(z['n'], z['vremya']) is not False:
            continue
        nashlos += 1
        n, idv = str(z['n']), f'{z["chat"]}_{z["msg"]}'
        slova = ' '.join(str(z.get('tekst') or '').split())[:100]
        r = reestr_stroka(n)
        metka = r['metka'] if r else f'направление {n}'
        stroka = f'слово владельца без ответа {int(chasy)} ч: сообщение {z["msg"]} (тема №{n}, {z["vremya"]}) «{slova}». Ответь в ту же тему: napr-otvet {n} <файл>.'
        if proba:
            print(f'{metka}: {stroka}')
            continue
        if not z.get('napomneno_ved'):
            tmp = sohranit_vhod(n, '⏰ Напоминание: ' + stroka, '-napomni')
            if cmd_otpravit([n, tmp, '--id', f'napomni-{idv}', '--queue']) in (0, 17):
                z['napomneno_ved'] = seychas()
        if not z.get('napomneno_dir'):
            tolchok = tolchok_direktoru(f'⏰ {metka}: {stroka}')
            hod_stroka = f'[{london_chm()}] direktor-napr{n} БЕЗ ОТВЕТА {int(chasy)} ч: слово владельца {z["msg"]} в теме №{n}, ведущему {metka} напомнено: «{slova}»'
            hod_rc = zapusk('pakardev', f'printf "%s\\n" {shlex.quote(hod_stroka)} >> {okr("NAPR_HOD", HOD_PUT)}', taimaut=60)[0]
            if tolchok or hod_rc == 0:
                z['napomneno_dir'] = seychas()
        vhod_zapisat(put, z)
    print(f'слов без ответа ≥ {chasov:g} ч: {nashlos}' + (' (проба — ничего не отправлено)' if proba else ''))
    return 0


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


# ───────────────────────────── авто-маршрут сообщения владельца из темы группы (Z180-n2, К4) ─────────────────────────────
# Цепочка из приёмки Astra: сообщение Telegram (чат + № + тема) → постоянная запись → ведущий направления → отметка приёма → ответ в ту же тему.
# Запись лежит в <состояние>/vhod-vladelca/<чат>_<№>.json ДО доставки; пока приём не отмечен, она остаётся в очереди (--povtor, --spisok).
STATUSY_OTKRYTYE = ('ozhidaet', 'peredaetsya', 'bez-priema')      # peredaetsya — «передано» записано ДО отправки (Z180-n6): итог неизвестен, повтор безопасен (получатель не вставит второй раз)


def gruppa_chitat():
    """gruppa-temy.tsv → dict(rezhim, chat_id, temy={thread: N}); файла нет — режим lichka."""
    put = os.path.expanduser(okr('NAPR_GRUPPA_TEMY', '~/.local/state/remlab/gruppa-temy.tsv'))
    g = dict(rezhim='lichka', chat_id='', temy={}, vedushchie='')
    try:
        for ln in open(put, encoding='utf-8'):
            ln = ln.rstrip('\n')
            if ln.startswith('#'):
                k, _, v = ln[1:].strip().partition('\t')
                if k.strip() == 'rezhim':
                    g['rezhim'] = v.strip()
                elif k.strip() == 'chat_id':
                    g['chat_id'] = v.strip()
                elif k.strip() == 'vedushchie':
                    g['vedushchie'] = v.strip()
                continue
            p = ln.split('\t')
            if len(p) >= 2 and p[0].isdigit() and p[1].lstrip('-').isdigit():
                g['temy'][p[1]] = p[0]
    except OSError:
        pass
    return g


def tema_vklyuchena(g, n):
    """Тема направления n ведёт к ведущему? «# vedushchie» (4,5 | vse | net) главнее режима; строки нет — по режиму gruppa (как до Z180-n13)."""
    v = (g.get('vedushchie') or '').strip().lower()
    if not v:
        return g['rezhim'] == 'gruppa'
    if v == 'net':
        return False
    if v == 'vse':
        return True
    return str(n) in {x.strip() for x in v.split(',')}


def vhod_papka():
    return os.path.join(os.path.dirname(sostoyanie_put()), 'vhod-vladelca')


def vhod_put(chat, msg):
    return os.path.join(vhod_papka(), f'{chat}_{msg}.json'.replace('/', '_'))


def vhod_chitat(put):
    try:
        return json.load(open(put, encoding='utf-8'))
    except (OSError, ValueError):
        return None


def vhod_zapisat(put, z):
    os.makedirs(os.path.dirname(put), exist_ok=True)
    tmp = put + f'.tmp{os.getpid()}'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(z, f, ensure_ascii=False, indent=1)
    os.replace(tmp, put)


def reakciya_prinyato(z):
    """Реакция 👀 на слово владельца — ТОЛЬКО при NAPR_REAKCIYA=1 (по умолчанию выключена: владелец 29.12, TG 393 «перестань мне лайки ставить»); приём виден в записи и в выводе хука. Не получилось — не беда: слово доставлено, пишем итог в запись."""
    if okr('NAPR_REAKCIYA', '0') != '1' or not str(z.get('msg', '')).isdigit():
        return
    komanda = f'python3 {okr("NAPR_BOT_PUT", BOT_PUT)} --reakciya {shlex.quote(str(z["chat"]))} {shlex.quote(str(z["msg"]))}'
    rc, _, _ = zapusk('router', komanda, '', taimaut=60)
    z['reakciya'] = 'ok' if rc == 0 else f'kod-{rc}'


def dostavit_vhod(put, z, queue=False):
    """Одна попытка: запись z → ведущему (napr-otpravit внутри). Обновляет файл записи. → код."""
    n = z['n']
    k = z.get('k') or nomer_soobscheniya(n)                # № закреплён за сообщением владельца: повтор после падения идёт с тем же №
    idv = f'{z["chat"]}_{z["msg"]}'
    z.update(status='peredaetsya', k=k, id=idv, popytok=z.get('popytok', 0) + 1)
    vhod_zapisat(put, z)                                   # «передано» — ДО отправки: упали после вставки в окно, но до записи итога — повтор опознает запись
    zagolovok = (f'[из Telegram: чат {z["chat"]}, сообщение {z["msg"]}, тема {z["thread"]}, от {z.get("ot") or "владелец"}, {z["vremya"]}]'
                 f'\n(ответить владельцу — в ту же тему: napr-otvet {n} <файл>)')
    vl = ''.join(stroka_vlozheniya(v) for v in z.get('vlozheniya') or [])
    tmp = sohranit_vhod(n, f'{zagolovok}\n{z["tekst"]}{vl}', '-marshrut')
    rc = cmd_otpravit([n, tmp, '--id', idv, '--k', str(k)] + (['--queue'] if queue else []))
    if rc == 0:
        z.update(status='prinyato', k=k)
        reakciya_prinyato(z)
    elif rc == 17:
        z.update(status='bez-priema', k=k)
    else:
        z['status'], z['posledniy_kod'] = 'ozhidaet', rc
    vhod_zapisat(put, z)
    zhurnal_bezopasno(n, {'kto': 'marshrut', 'kuda': f'menedzher-{n}', 'chat': z['chat'], 'msg': z['msg'], 'thread': z['thread'], 'k': k, 'itog': z['status']})
    return rc


def proverit_priem(put, z):
    """Запись уже доставлена, приём не отмечен: смотрим отметку менеджера (повторно НЕ отправляем). → код."""
    r = reestr_stroka(z['n'])
    if r and z.get('k') and str(z['k']) in prinyatye(r['mashina'], z['n'])[0]:
        z['status'] = 'prinyato'
        vhod_zapisat(put, z)
        return 0
    return 17


def cmd_marshrut(args):
    """napr-marshrut [--chat C] --thread T --msg ID [--ot КТО] [--vlozhenie ПУТЬ]... [--queue] файл | --povtor | --spisok."""
    queue = '--queue' in args
    args = [a for a in args if a != '--queue']
    if args[:1] == ['--spisok']:
        est = False
        for imya in sorted(os.listdir(vhod_papka())) if os.path.isdir(vhod_papka()) else []:
            z = vhod_chitat(os.path.join(vhod_papka(), imya))
            if z and z.get('status') in STATUSY_OTKRYTYE:
                est = True
                print(f'{z["chat"]}/{z["msg"]} · направление {z["n"]} · {z["status"]} · попыток {z.get("popytok", 0)} · {z["vremya"]}')
        if not est:
            print('неподтверждённых сообщений владельца нет')
        return 0
    if args[:1] == ['--povtor']:
        ostalos = 0
        for imya in sorted(os.listdir(vhod_papka())) if os.path.isdir(vhod_papka()) else []:
            put = os.path.join(vhod_papka(), imya)
            z = vhod_chitat(put)
            if not z or z.get('status') not in STATUSY_OTKRYTYE:
                continue
            rc = proverit_priem(put, z) if z['status'] == 'bez-priema' else dostavit_vhod(put, z, queue)
            if rc != 0:
                ostalos += 1
        print(f'осталось в очереди: {ostalos}')
        return 0 if ostalos == 0 else 1
    chat, thread, msg, ot, vl, fayl = '', '', '', '', [], None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ('--chat', '--thread', '--msg', '--ot', '--vlozhenie') and i + 1 < len(args):
            v = args[i + 1]
            if a == '--chat':
                chat = v
            elif a == '--thread':
                thread = v
            elif a == '--msg':
                msg = v
            elif a == '--ot':
                ot = v
            else:
                vl.append(v)
            i += 2
        elif fayl is None and not a.startswith('--'):
            fayl, i = a, i + 1
        else:
            print('использование: napr-marshrut [--chat C] --thread T --msg ID [--ot КТО] [--vlozhenie ПУТЬ]... [--queue] файл | --povtor | --spisok', file=sys.stderr)
            return 2
    if not msg.lstrip('-').isdigit() or fayl is None:
        print('нужны --msg <число> и файл с текстом сообщения', file=sys.stderr)
        return 2
    g = gruppa_chitat()
    n = g['temy'].get(thread) if thread and thread != '0' else None
    if n is not None and not tema_vklyuchena(g, n):
        n = None
    if n is None or (chat and g['chat_id'] and chat != g['chat_id']):
        print('не направление: сообщение без темы направления (General, чужой чат, режим личных сообщений или тема не в таблице) — остаётся директору', file=sys.stderr)
        return 3
    chat = chat or g['chat_id']
    put = vhod_put(chat, msg)
    z = vhod_chitat(put)
    if z and z.get('status') == 'prinyato':
        print(f'уже принято: {chat}/{msg} (№{z.get("k")}) — повторно не отправляю')
        return 0
    if z and z.get('status') == 'bez-priema':
        print(f'уже доставлено, приём не отмечен: {chat}/{msg} (№{z.get("k")}) — повторно не отправляю, проверяю отметку')
        return proverit_priem(put, z)
    t = prochitat(fayl)
    if t is None:
        return 2
    z = z or dict(chat=chat, msg=msg, thread=thread, n=n, ot=ot, vremya=seychas(), tekst=t, vlozheniya=vl, status='ozhidaet', popytok=0)
    vhod_zapisat(put, z)                                     # запись ДО доставки: сбой не теряет сообщение
    return dostavit_vhod(put, z, queue)


STT_UMOLCH = '~/.local/bin/stt'
VLOZHENIE_MAKS = 20 * 1024 * 1024
RX_IMYA_FAILA = re.compile(r'[^\w.-]+', re.UNICODE)


def stroka_vlozheniya(v):
    """Строка вложения в письме ведущему. Копия на машине ведущего — «📎 вложение (на common): /home/common/…»: полный путь
    и машина, чтобы ведущий не искал «~/…» через r на pakardev или на router (Z4317: c2 не нашла фото владельца TG 2054)."""
    return f'\n📎 вложение {v}' if v.startswith('(на ') else f'\n📎 вложение: {v}'


def kopiya_vlozheniya(n, chat, msg, lokalnyj):
    """Файл владельца (фото, документ) → на машину ведущего: $HOME/napravleniya/vlozheniya/ЧАТ_СООБЩЕНИЕ-имя.
    → «(на МАШИНА): /полный/путь» (путь печатает сама машина ведущего) или None — не скопировано или путь не получен."""
    try:
        if os.path.getsize(lokalnyj) > VLOZHENIE_MAKS:
            print(f'вложение больше {VLOZHENIE_MAKS // 1048576} МБ: {lokalnyj}', file=sys.stderr)
            return None
        dannye = open(lokalnyj, 'rb').read()
    except OSError as e:
        print(f'вложение не читается: {lokalnyj}: {e.strerror}', file=sys.stderr)
        return None
    r = reestr_stroka(n)
    if not r:
        return None
    imya = RX_IMYA_FAILA.sub('_', f'{chat}_{msg}-{os.path.basename(lokalnyj)}')
    kuda = f'$HOME/napravleniya/vlozheniya/{imya}'                  # imya — только буквы, цифры, _ . - (RX_IMYA_FAILA)
    rc, out, err = zapusk(r['mashina'], f'mkdir -p "$HOME/napravleniya/vlozheniya" && cat > "{kuda}" && printf "%s\\n" "{kuda}"', dannye, taimaut=120)
    if rc != 0:
        print(f'вложение не скопировано на {r["mashina"]} (код {rc}) {err.strip()[-200:]}', file=sys.stderr)
        return None
    polnyj = (out.strip().splitlines() or [''])[-1].strip()
    if not polnyj.startswith('/') or not polnyj.endswith(f'/napravleniya/vlozheniya/{imya}'):
        print(f'вложение на {r["mashina"]}: полный путь не получен ({polnyj[-200:]!r}) — без пути ведущий файл не найдёт', file=sys.stderr)
        return None
    return f'(на {r["mashina"]}): {polnyj}'


def raspoznat_golos(fayl):
    """Голос → текст через stt; не вышло — None (слово всё равно доставляется, с пометкой)."""
    stt = os.path.expanduser(okr('NAPR_STT', STT_UMOLCH))
    try:
        p = subprocess.run([stt, fayl], capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        return None
    t = (p.stdout or '').strip()
    return t if p.returncode == 0 and t else None


def cmd_vhod(args):
    """napr-vhod [--chat C] --thread T --msg ID [--ot КТО] [--tekst СЛОВА] [--golos ФАЙЛ] [--foto ФАЙЛ]... [--queue] — слово владельца из темы одной командой."""
    kakie = {'--chat': 'chat', '--thread': 'thread', '--msg': 'msg', '--ot': 'ot', '--tekst': 'tekst', '--golos': 'golos'}
    d, fotki, queue, i = {}, [], False, 0
    while i < len(args):
        a = args[i]
        if a == '--queue':
            queue, i = True, i + 1
        elif a == '--foto' and i + 1 < len(args):
            fotki.append(args[i + 1])
            i += 2
        elif a in kakie and i + 1 < len(args):
            d[kakie[a]] = args[i + 1]
            i += 2
        else:
            print('использование: napr-vhod [--chat C] --thread T --msg ID [--ot КТО] [--tekst СЛОВА] [--golos ФАЙЛ] [--foto ФАЙЛ]... [--queue]', file=sys.stderr)
            return 2
    thread, msg = d.get('thread', ''), d.get('msg', '')
    if not msg.lstrip('-').isdigit() or not (d.get('tekst') or d.get('golos') or fotki):
        print('нужны --msg <число> и хотя бы одно из --tekst / --golos / --foto', file=sys.stderr)
        return 2
    g = gruppa_chitat()
    n = g['temy'].get(thread) if thread and thread != '0' else None
    if n is None or not tema_vklyuchena(g, n) or (d.get('chat') and g['chat_id'] and d['chat'] != g['chat_id']):
        print('не направление: сообщение без включённой темы направления — остаётся директору', file=sys.stderr)
        return 3
    chat = d.get('chat') or g['chat_id']
    chasti, vl = [], []
    if d.get('tekst'):
        chasti.append(d['tekst'].strip())
    if d.get('golos'):
        t = raspoznat_golos(d['golos'])
        chasti.append(f'🎤 {t}' if t else '🎤 (голосовое сообщение, расшифровать не удалось — файл во вложении)')
        if not t:
            fotki.append(d['golos'])
    for f in fotki:
        v = kopiya_vlozheniya(n, chat, msg, f)
        if v is None:
            chasti.append(f'⚠ вложение {os.path.basename(f)} до тебя не дошло — скажи директору, пусть пришлёт снова')
            print(f'⚠ вложение {os.path.basename(f)} до тебя не дошло', file=sys.stderr)                    # хук по этой строке ставит foto=ne-doshlo
        else:
            vl.append(v)
    tmp = sohranit_vhod(n, '\n'.join(x for x in chasti if x) or '(без текста)', '-vhod')
    a = ['--chat', chat, '--thread', thread, '--msg', msg, '--ot', d.get('ot') or 'владелец']
    for v in vl:
        a += ['--vlozhenie', v]
    return cmd_marshrut(a + [tmp] + (['--queue'] if queue else []))


def cmd_spisok(_args):
    for r in reestr_chitat():
        print('\t'.join(str(r[k]) for k in ('n', 'metka', 'mashina', 'okno', 'sostoyanie', 'pokolenie')))
    return 0


def main(rol, argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    f = {'otpravit': cmd_otpravit, 'prijom': cmd_prijom, 'otvet': cmd_otvet, 'nanyat': cmd_nanyat, 'prinyal': cmd_prinyal, 'neprinyatye': cmd_neprinyatye, 'napomni': cmd_napomni, 'marshrut': cmd_marshrut, 'vhod': cmd_vhod, 'spisok': cmd_spisok}.get(rol)
    if not f:
        print('роли: otpravit | prijom | otvet | nanyat | prinyal | neprinyatye | napomni | marshrut | vhod | spisok', file=sys.stderr)
        return 2
    return f(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else '', sys.argv[2:]))
