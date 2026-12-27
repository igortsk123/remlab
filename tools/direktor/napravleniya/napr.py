#!/usr/bin/env python3
"""napr — сообщения между общим директором и менеджерами-агентами направлений (Z166, этап 4; владелец TG 6636/6688/6692).

Устройство: бот @routerdevremlab_bot опрашивает ТОЛЬКО сессия общего директора на router, значит все слова владельца приходят
ему — он определяет направление («→ 🎨 Покраска») и вызывает napr-otpravit. Менеджеры Telegram не опрашивают, отвечают владельцу
через napr-otvet → napr-bot-send на router (токен только там).

  napr-otpravit N файл [--queue]   директор → менеджер направления N (реестр sessii.tsv): доставка в tmux-окно menedzher-N на
                                   машине менеджера; окна нет — менеджер поднимается (промпт menedzher-N.txt + это сообщение).
  napr-prijom   N [--queue]        принимает сообщение со стандартного ввода НА машине менеджера (зовёт napr-otpravit по ssh).
  napr-otvet    N файл             менеджер → владелец, с меткой направления первой строкой (через napr-bot-send на router).
  python3 napr.py spisok           реестр.

Путь: router(common) → pakardev → algor (router→algor напрямую нет, проверено 27.12); на router только common@192.168.0.195.
Журнал переписки — N-perepiska.jsonl рядом с кодом (время, кто, куда, №, message_id, длина, sha1; текста и токена нет) — для
квитанций AD2. Окружение для проб: NAPR_SELF, NAPR_SSH, NAPR_TMUX, NAPR_CLAUDE, NAPR_REESTR (sessii.tsv: N · машина · окно — в git), NAPR_STATE_DIR (состояние и поколение — вне git,
по умолчанию ~/.local/state/remlab/napravleniya; метки — только napr_kartochka.METKI), NAPR_ZHURNAL, NAPR_VHOD, NAPR_PROMPT_DIR,
NAPR_MEMINFO, NAPR_PROEKT, NAPR_PRIJOM_PUT, NAPR_BOT_PUT, NAPR_OTVET_KOM, NAPR_WAIT_BUSY, NAPR_PAUSE.
Коды napr-otpravit/napr-prijom: 0 доставлено; 2 неверный вызов/нет направления; 10 нет промпта менеджера; 11 менеджер занят;
12 вставка не отправлена; 13 в окне диалог; 14 нет памяти для подъёма; 15 менеджер не поднялся; 20 нет связи с машиной."""
import hashlib
import json
import os
import shlex
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
MASHINY = {'pakardev': 'pakar@192.168.0.44', 'algor': 'algor@192.168.0.33', 'router': 'common@192.168.0.195'}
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
    komanda = f'python3 {okr("NAPR_BOT_PUT", BOT_PUT)} --napr {n} --metka {shlex.quote(r["metka"])}'
    rc, out, err = zapusk('router', komanda, t, taimaut=90)
    ids, fmt = [], None
    try:
        d = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
        ids, fmt = d.get('message_ids') or [], d.get('format')
    except ValueError:
        pass
    zhurnal_bezopasno(n, {'kto': f'menedzher-{n}', 'kuda': 'vladelec', 'message_ids': ids, 'format': fmt, 'dlina': len(t), 'sha1': sha1(t),
                          'itog': 'dostavleno' if rc == 0 else f'oshibka-{rc}'})
    if rc == 0:
        print(f'отправлено владельцу ({r["metka"]}): сообщения {", ".join(str(i) for i in ids)}' + (' — без разметки' if fmt == 'text' else ''))
        return 0
    print(f'НЕ отправлено владельцу ({r["metka"]}), код {rc}', file=sys.stderr)
    if err.strip():
        print(err.strip()[-400:], file=sys.stderr)
    return rc


def cmd_spisok(_args):
    for r in reestr_chitat():
        print('\t'.join(str(r[k]) for k in ('n', 'metka', 'mashina', 'okno', 'sostoyanie', 'pokolenie')))
    return 0


def main(rol, argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    f = {'otpravit': cmd_otpravit, 'prijom': cmd_prijom, 'otvet': cmd_otvet, 'spisok': cmd_spisok}.get(rol)
    if not f:
        print('роли: otpravit | prijom | otvet | spisok', file=sys.stderr)
        return 2
    return f(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else '', sys.argv[2:]))
