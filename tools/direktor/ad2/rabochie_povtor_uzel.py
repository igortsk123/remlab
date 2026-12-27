"""AD2 · ПОВТОР СТОРОЖА ПО ЗАПИСЯМ РАЗГОВОРОВ — часть НА УЗЛЕ (Z76 проверка тени, 23.12). Запускается rabochie_povtor.py по ssh: `python3 -`, код — через stdin;
перед ним строки OT = '…', DO = '…' (ISO UTC, окно событий) и UZEL = '<исходник rabochie_uzel.py>' (разбор — ТОТ ЖЕ код, что у живого снимка). Только чтение, печатает JSON.

ЗАЧЕМ. Тень сторожа (rabochie.py storozh) смотрит живые окна раз в минуту; за прошлую ночь экранов не осталось, остались записи разговоров
~/.claude/projects/<папка>/<sessionId>.jsonl и реестр сессий ~/.claude/sessions. Здесь по записи берётся ПОСЛЕДОВАТЕЛЬНОСТЬ СОБЫТИЙ сессии — из неё
rabochie_povtor.py восстанавливает «в ходе / ждёт» по минутам и прогоняет настоящий сторож. Окна — как у снимка (сессия tmux «рабочие», реестр).
НАРУЖУ — ТОЛЬКО ИЗВЛЕЧЁННОЕ (как в rabochie_uzel): время, вид, флаги, номер Z, папки T-…, вид события отчёта и хеш строки; сырого текста нет.

События: ['v', ts, служебное, стоп, директор, уведомление]  ввод в окно (служебное — task-notification и т.п.; стоп — «до утра/стоп/свободен…» в начале слова директора;
         директор — шапка «[директор]»; уведомление — конец фоновой команды) · ['r', ts]  результат инструмента · ['u', ts, коммит, фон]  вызов инструмента
         (коммит — «git commit» в команде; фон — run_in_background) · ['a', ts, вопрос, [[вид, значение, хеш]]]  текст ответа."""
import glob
import json
import os
import re
import sys
import types

U = types.ModuleType('rabochie_uzel')
exec(compile(UZEL, 'rabochie_uzel.py', 'exec'), U.__dict__)       # noqa: F821 — UZEL подставляет вызывающий


def sessiya(put, ot, do):
    """Запись → dict(sob, poruch). Поручения — за весь файл (задача действует с брифа, он мог быть днями раньше); события — только ot..do."""
    ev, por = [], []
    with open(put, encoding='utf-8', errors='replace') as f:
        for line in f:
            if '"timestamp"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            ts = e.get('timestamp') or ''
            m = e.get('message') or {}
            c = m.get('content')
            t = e.get('type')
            if t == 'user':
                if isinstance(c, list) and any(isinstance(x, dict) and x.get('type') == 'tool_result' for x in c):
                    if ot <= ts <= do:
                        ev.append([ts, 'r'])
                    continue
                v = U.tekst(c)
                if not v.strip():
                    continue
                sl = bool(U.SLUZHEBNOE.match(v))
                if not sl:
                    p = U.poruchenie(v)
                    if p:
                        por.append([ts] + p)
                if ot <= ts <= do:
                    sh = U.SHAPKA.search(v)
                    dir_ = bool(sh and sh[1].startswith('директор') and U.poruchenie(v)[0] == 'slovo')   # Z76-n31: «[директор → окно] …» без номера — тоже слово директора; с «Zn» за шапкой — бриф
                    # [служебное, стоп (только слово директора, в начале текста — не цитата), директор, уведомление фоновой команды]
                    ev.append([ts, 'v', int(sl), int(dir_ and not sl and bool(U.STOP.search(v[:300]))), int(dir_), int(sl and v.lstrip().startswith('<task-notification'))])
            elif t == 'assistant' and ot <= ts <= do:
                if isinstance(c, list):
                    for x in c:
                        if isinstance(x, dict) and x.get('type') == 'tool_use':
                            cmd = str((x.get('input') or {}).get('command') or '')
                            ev.append([ts, 'u', int('git commit' in cmd), int(bool((x.get('input') or {}).get('run_in_background')))])
                tx = U.tekst(c)
                if tx.strip():
                    sobs = [[vid, zn, U.h(f'{ts}\n{ln}')] for ln in tx.split('\n') for vid, zn in U.sobytiya_stroki(ln)]
                    ev.append([ts, 'a', int(bool(U.ZHDU.search(tx))), sobs])
    return dict(sob=ev, poruch=por)


def glavnaya(ot, do):
    out = dict(okna=[], oshibki=[])
    paneli = {}
    try:
        for x in U.tmux('list-panes', '-a', '-F', '#{pane_id}\t#{session_name}\t#{window_name}').split('\n'):
            if x.count('\t') == 2:
                p, s, w = x.split('\t')
                paneli[p] = (s, w)
    except Exception as e:  # noqa: BLE001
        out['oshibki'].append(f'tmux: {type(e).__name__}')
        return out
    for f in sorted(glob.glob(os.path.expanduser('~/.claude/sessions/*.json'))):
        try:
            s = json.load(open(f, encoding='utf-8'))
        except (OSError, ValueError):
            out['oshibki'].append(f'реестр: {os.path.basename(f)}')
            continue
        tm = str(s.get('tmux') or '')
        p = tm.split('.')[-1]
        if not U.v_sessii_rabochih(tm, p, paneli) or not U.zhiv(int(s.get('pid') or 0)):
            continue
        imya = paneli[p][1]
        if 'sovetnik' in imya or 'совет' in imya:
            continue
        sid = str(s.get('sessionId') or '')
        put = os.path.expanduser(f"~/.claude/projects/{re.sub(r'[^A-Za-z0-9]', '-', s.get('cwd') or '')}/{sid}.jsonl")
        try:
            z = sessiya(put, ot, do) if os.path.isfile(put) else None
        except Exception as e:  # noqa: BLE001
            z = None
            out['oshibki'].append(f'запись {imya}: {type(e).__name__}')
        out['okna'].append(dict(panel=p, okno=imya, sessiya=sid, status=s.get('status'), zapis=z))
    return out


if __name__ == '__main__':
    print(json.dumps(glavnaya(OT, DO), ensure_ascii=False))      # noqa: F821
