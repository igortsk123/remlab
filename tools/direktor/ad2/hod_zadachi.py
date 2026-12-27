"""Z113 (план советника 23.12, шаг 1): ход задачи — самое новое из ПЯТИ мест, а не из двух.

Раньше «стоит N ч» считалось по `hod.txt` папки задачи и по событиям окна рабочего с её номером. 23.12 у Z113 `hod.txt` стоял на 22.12 21:08, а в реестре
в 5-й колонке было «23.12 11:35 круг 9 … 350 passed» — свежий ход, и сводка писала владельцу «стоит 17 ч». Теперь ход = новейшее из:
  hod     — последняя строка `hod.txt` (наблюдение hod_last);
  sob     — события окна рабочего по задаче (при workers_v2=vkl);
  reestr  — время в начале 5-й колонки реестра («ДД.ММ ЧЧ:ММ», Лондон);
  kommit  — коммит с номером `Zn` в сообщении (`git log --all --since`, только время и номер);
  zhurnal — закрытие слова владельца, в адресе которого назван `Zn`;
  zz      — (Z76 п. 2, 25.12) последнее событие журнала задач (ХОД, СДАЛ, ВОЗВРАТ, ПОМОЩЬ…) — «стоит 3 ч» при ПОМОЩИ час назад было ложью.
«Стоит» — только если ВСЕ места старше порога и окна задачи в ходе нет; в строке — откуда последний ход. Модель не вызывается.
Задача без прежней основы (нет ни `hod.txt`, ни событий, ни окна) «стоящей» не становится — как и раньше, «нет данных» ≠ «стоит»."""
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
LONDON = ZoneInfo('Europe/London')
OKNO_KOMMITOV_CH = 48
ISTOCHNIKI_ZHURNALA = ('D05', 'D05p', 'D05c', 'D05r')      # D05r — бот router (Z166 п. 3)
IMENA = {'hod': 'hod.txt', 'sob': 'окно рабочего', 'reestr': 'реестр', 'kommit': 'коммит', 'zhurnal': 'журнал владельца', 'zz': 'журнал задач'}
ZZ_NE_HOD = ('NOVAYA', 'OCHERED')          # импорт из реестра и очередь — не ход: время такой записи ничего не говорит о работе
RX_REESTR = re.compile(r'^\s*(\d{1,2})\.(\d{2})\s+(\d{1,2}):(\d{2})(?!\d)')
RX_Z = re.compile(r'(?<![A-Za-z0-9])Z(\d+)(?!\d)')


def _dt(x):
    d = datetime.fromisoformat(x) if isinstance(x, str) else x
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def vremya_reestra(kto, now):
    """Время в начале 5-й колонки реестра («23.12 11:35 …», по Лондону) → aware datetime|None; в будущем (на год раньше при стыке декабрь/январь) — не принимается."""
    m = RX_REESTR.match(kto or '')
    if not m:
        return None
    d, mo, h, mi = (int(x) for x in m.groups())
    seychas = _dt(now).astimezone(LONDON)
    for god in (seychas.year, seychas.year - 1):
        try:
            t = datetime(god, mo, d, h, mi, tzinfo=LONDON)
        except ValueError:
            return None
        if t <= seychas + timedelta(minutes=5):
            return t.astimezone(timezone.utc)
        if t - seychas < timedelta(days=180):                      # чуть вперёд — не ход; на полгода вперёд — это прошлый год (стык декабрь/январь)
            return None
    return None


def zhurnal_zakrytiya(c):
    """{Z: ISO последнего закрытия слова владельца, в адресе которого назван Zn} — по последнему срезу журналов в базе; сбой чтения — {}."""
    import json
    from nablyudeniya import posl_batch
    out = {}
    try:
        for src in ISTOCHNIKI_ZHURNALA:
            b = posl_batch(c, src)
            if not b:
                continue
            for (raw,) in c.execute("SELECT raw FROM legacy WHERE batch=? AND source=? AND raw LIKE '%\"zakryt\"%' AND raw LIKE '%Z%'", (b, src)):
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if ev.get('t') != 'zakryt' or not ev.get('ts'):
                    continue
                for n in set(RX_Z.findall(str(ev.get('adres') or ''))):
                    z = 'Z' + n
                    if z not in out or _dt(ev['ts']) > _dt(out[z]):
                        out[z] = ev['ts']
    except Exception:  # noqa: BLE001  — сводка не падает из-за журнала
        return {}
    return out


def sobytiya_zhurnala(d=None):
    """Z76 п. 2: {Z: dict(status, ts, okno, kogo)} — ПОСЛЕДНЕЕ событие каждой задачи в журнале задач (любое: ХОД, СДАЛ, ВОЗВРАТ, ПОМОЩЬ, ПАУЗА…), кроме импорта и очереди
    (NOVAYA/OCHERED: время записи — не работа). Журнал не читается / сети нет (тесты) — {}: сводка не падает, всё как раньше."""
    if os.environ.get('AD2_BEZ_SETI'):
        return {}
    try:
        sys.path[:0] = [os.path.join(HERE, '..')]
        import zhurnal_zadach as ZZ
        st, _ = ZZ.sostoyanie(d)
        return {z: dict(status=zs['status'], ts=zs['ts'], okno=zs.get('okno'), kogo=zs.get('kogo')) for z, zs in st['z'].items()
                if zs.get('ts') and zs['status'] not in ZZ_NE_HOD}
    except Exception:  # noqa: BLE001
        return {}


def kto_iz_zhurnala(kto, ev, now):
    """Z76 п. 2: строка «кто» реестра (zadachi.tsv) → строка по журналу задач, если событие журнала НОВЕЕ строки реестра (у строки без времени в начале — любое событие:
    реестр её не датирует). Иначе None — реестр остаётся как есть. Так «ждёт: отбор r5…» не переживает возврат и сдачу, а «стоит N ч» не считается от старой строки.
    Фраза не содержит « — », «;», «. » (kto_kratko режет по ним) и годится после «ждёт: » / «дальше: »."""
    if not ev:
        return None
    t = _dt(ev['ts'])
    tr = vremya_reestra(kto, now)
    if tr is not None and t <= tr:
        return None
    hhmm = t.astimezone(LONDON).strftime('%H:%M') if t.astimezone(LONDON).date() == _dt(now).astimezone(LONDON).date() else t.astimezone(LONDON).strftime('%d.%m %H:%M')
    okno = ev.get('okno') or 'окно не названо'
    st = ev['status']
    if st == 'SDAL':
        return f'ждёт приёмки (сдано {okno}, {hhmm})'
    if st == 'ZHDU':
        return f"ждёт {ev.get('kogo') or 'внешнего'} (журнал, {hhmm})"
    if st == 'PAUZA':
        return f'пауза владельца (журнал, {hhmm})'
    if st == 'STOP':
        return f'остановлена рабочим {okno} (журнал, {hhmm})'
    if st == 'ZAKRYT':
        return f'закрыта (журнал, {hhmm})'
    if st == 'OTMENENA':
        return f'снята (журнал, {hhmm})'
    return f'в работе у {okno} (журнал, {hhmm})'                      # PRINYAL / HOD / NAZNACHENA


def kommity(now, repo=HERE, run=subprocess.run):
    """{Z: ISO последнего коммита с Zn в сообщении} за OKNO_KOMMITOV_CH ч (все ветки репозитория); git недоступен — {}. Читает только время и тему."""
    since = (_dt(now) - timedelta(hours=OKNO_KOMMITOV_CH)).isoformat()
    try:
        r = run(['git', '-C', repo, 'log', '--all', f'--since={since}', '--format=%cI%x1f%s'], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return {}
    if getattr(r, 'returncode', 1) != 0:
        return {}
    out = {}
    potolok = _dt(now) + timedelta(minutes=5)                      # коммит «из будущего» ход не продлевает
    for line in (r.stdout or '').splitlines():
        t, _, tema = line.partition('\x1f')
        for n in set(RX_Z.findall(tema)):
            z = 'Z' + n
            try:
                if _dt(t) <= potolok and (z not in out or _dt(t) > _dt(out[z])):
                    out[z] = t
            except ValueError:
                continue
    return out


def metka(klyuch, t, now):
    """«реестр 11:35» (по Лондону; чужой день — с датой «22.12 21:08»)."""
    lt, ln = _dt(t).astimezone(LONDON), _dt(now).astimezone(LONDON)
    kogda = lt.strftime('%H:%M') if lt.date() == ln.date() else lt.strftime('%d.%m %H:%M')
    return f'{IMENA[klyuch]} {kogda}'


def ocenit(hod_txt, sob, zanyata, dop, now, *, porog, okna):
    """→ dict(ch, stoit, svezho, posledniy, ist): ch — часов от самого свежего хода (None — хода нет вовсе); stoit — часов «стоит» или None; svezho — ход свежий
    (None — основы нет, как раньше); ist — «реестр 11:35». okna=True — режим workers_v2 (порог включительно, окно в ходе — не стоит, часы до 0,1), иначе —
    только hod.txt (порог строго «больше», часы без округления). dop — {'reestr'|'kommit'|'zhurnal': ISO|datetime|None}."""
    osnova = bool(hod_txt or sob or zanyata) if okna else bool(hod_txt)
    if not osnova:
        return dict(ch=None, stoit=None, svezho=None, posledniy=None, ist=None)
    kand = {'hod': hod_txt, **({'sob': sob} if okna else {}), **dop}
    kand = {k: _dt(v) for k, v in kand.items() if v}
    if not kand:
        return dict(ch=None, stoit=None, svezho=True if zanyata else None, posledniy=None, ist=None)
    k = max(kand, key=lambda x: kand[x])
    ch = (_dt(now) - kand[k]).total_seconds() / 3600
    ist = metka(k, kand[k], now)
    if okna:
        stoit = None if zanyata else (round(ch, 1) if ch >= porog else None)
    else:
        stoit = ch if ch > porog else None
    return dict(ch=ch, stoit=stoit, svezho=stoit is None if okna else ch <= porog, posledniy=k, ist=ist)
