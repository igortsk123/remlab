"""Отметки владельца на /try → журнал владельца на DEV (T-try-etazhi-1, ADR-0498; владелец TG 4214/4216).

Владелец на странице проверки (`/try/<id>/check?o=…`) жмёт «можно строить» / «нужна правка» (с Э4 С1 — «Комментарий для обучения», `learn`) и пишет комментарий — сервер кладёт строку в
`trial_owner_marks` (поля читателя — из результата задания). Здесь воркер DEV забирает несинхронизированные строки (`GET /api/trial/worker/marks`),
дописывает каждую в журнал владельца и подтверждает (`POST …/marks {ids}`).

Журнал — тот же файл и формат, что у `~/.local/bin/zhurnal-vladeltsa` (строка `msg`, потом директор закрывает её адресом «задача / правило / разобрано»; не
закрыта дольше порога — напоминание в Telegram: страница не становится вторым Telegram без разбора). Номер строки = `NUMBER_BASE + id отметки` —
Telegram-номера (тысячи) с ним не пересекаются; бот — `TRIAL_MARKS_BOT` (умолчание `tg-remlab`). Строка несёт всё, что просил бриф: номер задания, лист
(sha), читатель, снимок, исход сторожа и правила, кнопка, комментарий, время. Повтор безвреден: отметка с этим номером уже в журнале — вторая строка не пишется.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

NUMBER_BASE = 9_000_000
NACHALO = 80
# learn — «Комментарий для обучения» со страницы итога Э4 (план try-skvoznoy-02, С1; `db/init/041-trial-owner-marks-learn.sql`)
KNOPKA = {'build': 'можно строить', 'fix': 'нужна правка', 'learn': 'комментарий для обучения'}
# фактура задания на DEV (лист, ответы читателя, plan-clean.json) — куда смотрит разбор строки «для обучения»
FAKTURA = '~/remlab-logs/try-faktura/{job}/'
JOURNAL_DEFAULT = '~/.local/state/remlab/owner-journal/journal.jsonl'


def journal_path(env=os.environ) -> Path:
    return Path(os.path.expanduser(env.get('OWNER_JOURNAL') or JOURNAL_DEFAULT))


def number_of(mark: dict) -> int:
    return NUMBER_BASE + int(mark['id'])


def journal_line(mark: dict, bot: str = 'tg-remlab', chat: str = 'owner') -> dict:
    """Строка `msg` журнала владельца по отметке сервера (`contracts/trial.ts:trialMarkRow`)."""
    rules = [str(r.get('code') or '') for r in mark.get('rules') or [] if isinstance(r, dict)]
    comment = ' '.join(str(mark.get('comment') or '').split())
    knopka = KNOPKA.get(str(mark.get('mark')), str(mark.get('mark')))
    head = f'/try {mark.get("jobId")}: {knopka}' + (f' — {comment}' if comment else '')
    return {
        't': 'msg', 'bot': bot, 'id': number_of(mark), 'ts': str(mark.get('createdAt') or ''), 'chat': chat, 'user': 'igor', 'tip': 'otmetka-try',
        'nachalo': head[:NACHALO],
        # полная запись: бриф T-try-etazhi-1 п.6 (читатель сверяет по ней, какой снимок и какой исход были у листа)
        'zadanie': mark.get('jobId'), 'list_sha': mark.get('sheetSha'), 'chitatel': mark.get('reader'),
        'snimok': mark.get('snapshot'), 'snimok_sha': mark.get('snapshotSha'), 'ishod': mark.get('verdict'), 'pravila': rules,
        'knopka': knopka, 'kommentarij': str(mark.get('comment') or ''), 'vremya': str(mark.get('createdAt') or ''),
        # С1/Э4: номер записи прогона (запись шагов Э2; нет — None, строка без номера) и папка фактуры для разбора
        'zapis': (str(mark['traceRunId']) if mark.get('traceRunId') not in (None, '') else None),
        'faktura': FAKTURA.format(job=mark.get('jobId')),
    }


def already(path: Path, bot: str, number: int) -> bool:
    try:
        for ln in open(path, encoding='utf-8'):
            if f'"id": {number}' not in ln and f'"id":{number}' not in ln:
                continue
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if r.get('t') == 'msg' and r.get('bot') == bot and r.get('id') == number:
                return True
    except OSError:
        pass
    return False


def chat_of(path: Path, bot: str, env=os.environ) -> str:
    """Чат владельца для строки: `TRIAL_MARKS_CHAT`, иначе чат последней строки `msg` этого бота в журнале (туда плагин шлёт напоминания); нет — `owner`."""
    if env.get('TRIAL_MARKS_CHAT'):
        return env['TRIAL_MARKS_CHAT']
    chat = 'owner'
    try:
        for ln in open(path, encoding='utf-8'):
            if '"msg"' not in ln:
                continue
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if r.get('t') == 'msg' and r.get('bot') == bot and r.get('tip') != 'otmetka-try' and r.get('chat'):
                chat = str(r['chat'])
    except OSError:
        pass
    return chat


def append(path: Path, row: dict) -> None:
    """Дописать строку (журнал только дописывается, как у `zhurnal-vladeltsa`)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')


def sync(api_get, api_post, path: Path | None = None, bot: str | None = None, log=print) -> int:
    """Забрать отметки сервера → журнал → подтвердить. `api_get()` → список отметок или None (нет связи); `api_post(ids)` → код ответа.
    → сколько отметок записано в журнал. Что не записалось (ошибка файла) — не подтверждается, придёт снова."""
    path = path or journal_path()
    bot = bot or os.environ.get('TRIAL_MARKS_BOT') or 'tg-remlab'
    marks = api_get()
    if not marks:
        return 0
    done, ok_ids = 0, []
    for m in marks:
        try:
            n = number_of(m)
            if not already(path, bot, n):
                append(path, journal_line(m, bot, chat_of(path, bot)))
                done += 1
            ok_ids.append(int(m['id']))
        except (OSError, KeyError, ValueError, TypeError) as e:
            log(f'отметка {m.get("id") if isinstance(m, dict) else m!r}: журнал не записан ({type(e).__name__}: {e}) — придёт снова')
    if ok_ids:
        st = api_post(ok_ids)
        if st != 200:
            log(f'отметки {ok_ids}: подтверждение сервера {st} — повторим (журнал дубль не пишет)')
    return done
