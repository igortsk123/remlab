#!/usr/bin/env python3
"""AD2-5 · пп. 2–3: УКАЗАНИЯ РАБОЧИМ ТОЛЬКО ИЗ НАБОРА и КОНТРОЛЬ ИХ ВЫПОЛНЕНИЯ (plan-ad2-5.md §2–3; советник 18.12 §149).

Единственный модуль AD2, которому разрешено нажимать клавиши в окнах tmux (сторож — test_ad2_g_otkat), и только с текстом из SHABLONY:
(а) «напомни отчёт…», (б) «что мешает?…». «Следующая по плану» рабочему кодом НЕ пишется — только строка директору (советник §149).
Окно до отправки: диалог/выбор, занято, фокус не в строке ввода, в строке чужой текст (не серая подсказка) — не трогаем, строка директору.
Отправка: C-u → текст (`-l`, короткий — без «Pasted text») → Enter; текст остался в строке — ОДИН Enter; не ушёл — строка директору,
без повтора и без Up (советник §149). В режиме vkl каждое указание — операция комплекта (issue → claim → квитанция) по разрешению
директора `ukazanie/rabochie` (выдаёт `zavisshie.py razreshit`); без разрешения операция не создаётся — строка директору.
Контроль (п. 3): после указания ждём K = 15 мин новую строку хода или занятое окно → «подтверждено»; нет → «нет ответа»
(п. 2 даёт один повтор — (б)); не больше 2 указаний на одно поручение, дальше — эскалация директору и тишина до нового поручения.
"""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402

SHABLONY = {
    'a': 'напомни отчёт: последний ход {hhmm}, что сделано? одной строкой в {hod}',
    'b': 'что мешает? одной строкой в {hod}',
}
PREFIKS = '[AD2 → {rab}] '
SESSIYA = 'рабочие'
SESSII = (SESSIYA, 'rabochie')                                       # common/router — «рабочие»; pakardev с 25.12 — «rabochie» (латиницей)
IMYA_OKNA = r'рабочий [pр]\d+|r\d+|c\d+|rab\d+'                      # имя окна рабочего целиком
DEJSTVIE, CEL = 'ukazanie', 'rabochie'                               # разрешение комплекта (grants.action, grants.target)
K_MIN = 15                                                           # ждать подтверждения, мин
LIMIT = 2                                                            # указаний на одно поручение
BUSY = re.compile(r'(…|\.\.\.) \(\d+[ms]|esc to interrupt|Running|Waiting|Queued')    # как obhod-rabochie-remlab
DIALOG = re.compile(r'Enter to confirm|Esc to cancel|Do you want|\(y/n\)|❯ \d+\.|Esc/Enter/Space to close|\[Pasted text #', re.I)
FON = re.compile(r'·\s*\d+\s+(?:shells?|monitors?|agents?|background)\b', re.I)       # подвал «· 1 shell · ← for agents»
DONE = re.compile(r'done (\d{1,2}):(\d{2}) ([AP]M)')
ANSI = re.compile(r'\x1b\[[0-9;]*m')


def tmux(*a, run=subprocess.run):
    try:
        r = run(['tmux', *a], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):                    # нет tmux (CI) или повис — окна неизвестны, ничего не шлём
        return None
    return r.stdout if r.returncode == 0 else None


def okna(run=subprocess.run):
    """Окна рабочих на этой машине → {ключ: цель tmux}: «рабочий pN» сессии «рабочие» (common/router; ключ 'p7') и rN, cN, rabN сессии «rabochie»
    (pakardev с 25.12; ключ — имя окна, 'r3', 'c6'). Z127: раньше смотрели одну сессию «рабочие» и только «рабочий pN» — на pakardev окон не было видно."""
    res = {}
    for ses in SESSII:
        out = tmux('list-windows', '-t', ses, '-F', '#W', run=run) or ''
        for w in out.splitlines():
            if re.fullmatch(IMYA_OKNA, w):
                res.setdefault(w.split()[-1], f'{ses}:{w}')
    return res


def panel(okno, run=subprocess.run):
    """Экран окна с escape-кодами (-e): по ним серая подсказка (dim) отличается от набранного текста."""
    return tmux('capture-pane', '-p', '-e', '-t', okno, run=run)


def stroka_vvoda(pane):
    """(текст в строке ввода без подсказки, есть ли строка ввода): серая подсказка Claude Code — dim \\x1b[2m…, её не считаем."""
    for line in reversed((pane or '').splitlines()):
        if '❯' in line:
            hvost = line.split('❯', 1)[1]
            bez_dim = re.sub(r'\x1b\[2m.*?(?:\x1b\[(?:0|22)?m|$)', '', hvost)
            return ANSI.sub('', bez_dim).strip(), True
    return '', False


def sostoyanie(pane):
    """→ dialog | zanyat | fokus | vvod | fon (ждёт свой фоновый процесс) | svoboden | net (окна нет)."""
    if pane is None:
        return 'net'
    chist = ANSI.sub('', pane)
    lines = [x for x in chist.splitlines() if x.strip()]
    hvost = '\n'.join(lines[-14:])
    if DIALOG.search(hvost):
        return 'dialog'
    if BUSY.search(hvost):
        return 'zanyat'
    tekst, est = stroka_vvoda(pane)
    if not est:
        return 'fokus'
    nizh = lines[max(i for i, x in enumerate(lines) if '❯' in x) + 1:]
    if any(re.match(r'\s*[◯●] \S+', x) for x in nizh) and '← for agents' not in hvost:   # список агентов под строкой держит фокус
        return 'fokus'
    if tekst:
        return 'vvod'
    if FON.search('\n'.join(nizh)):                                  # ждёт свой фоновый shell/monitor/агент — работает (проба 18.12: p3, p4)
        return 'fon'
    return 'svoboden'


def prostoj_min(pane, now):
    """Минут с «done HH:MM AM» на экране (как obhod-rabochie-remlab); нет отметки — None."""
    m = None
    for m in DONE.finditer(ANSI.sub('', pane or '')):
        pass
    if not m:
        return None
    h = int(m[1]) % 12 + (12 if m[3] == 'PM' else 0)
    loc = now.astimezone()
    t = loc.replace(hour=h, minute=int(m[2]), second=0, microsecond=0)
    mins = int((loc - t).total_seconds() // 60)
    return mins + 1440 if mins < 0 else mins


def tekst(shablon, rab, **kw):
    s.check(shablon in SHABLONY, 'указание не из набора')
    t = PREFIKS.format(rab=rab) + SHABLONY[shablon].format(**kw)
    s.check(len(t) <= 200 and '\n' not in t, 'указание длинное или многострочное')
    return t


def _klavishi(okno, t, *, run=subprocess.run, pauza=2.0):
    """Единственное место send-keys в AD2: C-u → текст → Enter; остался в строке — один Enter; не ушёл — 'ne_ushlo'."""
    tmux('send-keys', '-t', okno, 'C-u', run=run)
    tmux('send-keys', '-t', okno, '-l', t, run=run)
    time.sleep(pauza)
    tmux('send-keys', '-t', okno, 'Enter', run=run)
    for povtor in (True, False):
        time.sleep(pauza)
        v, _ = stroka_vvoda(panel(okno, run=run))
        if t[:40] not in v:
            return 'ushlo'
        if povtor:
            tmux('send-keys', '-t', okno, 'Enter', run=run)
    return 'ne_ushlo'


def otpravit(rab, okno, shablon, *, run=subprocess.run, pauza=2.0, **kw):
    """Указание из набора в окно рабочего. → (итог, текст): ushlo | ne_ushlo | ne_trogal:<состояние>."""
    t = tekst(shablon, rab, **kw)
    st = sostoyanie(panel(okno, run=run))
    if st != 'svoboden':
        return 'ne_trogal:' + st, t
    return _klavishi(okno, t, run=run, pauza=pauza), t


def razreshenie(c):
    """Действующее разрешение директора на указания (grants) → id или None."""
    t = s.token(c)
    r = c.execute("""SELECT id FROM grants WHERE action=? AND target=? AND revoked=0 AND policy=? AND expires_at>unixepoch()
                     ORDER BY expires_at DESC LIMIT 1""", (DEJSTVIE, CEL, t[3])).fetchone()
    return r[0] if r else None


def vypustit(c, klyuch, zadacha, payload, osnovanie, due, *, platnoe):
    """Операция комплекта на указание (vkl). → id операции или причина отказа строкой (нет разрешения, задача не в работе…).
    platnoe — ОБЯЗАТЕЛЬНО (Astra Б3): (провайдер, цель, сумма_центы, валюта) — общая проверка «можно ли» (`proverka.mozhno`) до выпуска; или `proverka.BEZ_PLATNOGO`
    («net») — тогда в тексте указания не должно быть слов платных провайдеров."""
    import proverka
    try:
        ob = payload.get('platnoe') if isinstance(payload, dict) else None             # объявление в самом указании (аудит-3 К3): payload['platnoe'] = «net» | «провайдер:цель:центы:валюта[:машин]»
        telo = {k: x for k, x in payload.items() if k != 'platnoe'} if isinstance(payload, dict) else payload      # аудит-5 п.4: объявление не засчитывается как название провайдера и сумма в содержании
        proverka.proverit_platnoe(c, platnoe, proverka.razobrat_platnoe(ob) if ob is not None else None, json.dumps(telo, ensure_ascii=False),
                                 subekt=zadacha, vid='указание')
    except s.Conflict as e:
        return None, f'платное: {e}'
    g = razreshenie(c)
    if not g:
        return None, 'нет разрешения директора ukazanie/rabochie'
    row = c.execute('SELECT version FROM tasks WHERE id=?', (zadacha,)).fetchone()
    if not row:
        return None, f'задачи {zadacha} нет в AD2'
    try:
        op = s.issue(c, s.token(c), 'ukaz:' + klyuch, zadacha, row[0], g, DEJSTVIE, CEL, json.dumps(payload, ensure_ascii=False),
                     basis=osnovanie, forecast='рабочий ответит строкой хода за 15 мин', due=due)
        s.claim(c, s.token(c), op)
    except Exception as e:  # noqa: BLE001 — комплект отказал (задача legacy/inbox, лимит разрешения, режим) — строка директору
        return None, f'комплект отказал: {e}'
    return op, None


def kvitanciya(c, op, ishod, dokaz):
    """Итог операции: confirmed | failed (квитанция комплекта + переход статуса)."""
    s.reconcile(c, op, 'tmux', op, ishod, dokaz)
    c.execute('UPDATE operations SET status=? WHERE id=? AND status IN (?,?)', (ishod, op, 'inflight', 'unknown'))


def kontrol(c, okna_sost, mtime_hoda, now_ts, *, k_min=K_MIN, okna_z=None):
    """П. 3: по каждому указанию без итога — подтверждено (новая строка хода после отправки или окно занято) / нет ответа за K мин.
    → [(klyuch, rab, itog, ten)]. Итог — событие ukazanie.itog; для vkl — квитанция операции.
    Z76 (Astra к1 п.4): «окно занято» подтверждает указание, только если окно занято ТОЙ ЖЕ задачей: okna_z = {окно: задача его поручения сейчас};
    известная ДРУГАЯ задача — не подтверждение (рабочий занят другим, на указание не ответил); окна нет в okna_z — как раньше (по занятости)."""
    out = []
    itogi = {json.loads(d)['klyuch'] for (d,) in c.execute("SELECT details FROM history WHERE kind='ukazanie.itog'")}
    for (d,) in c.execute("SELECT details FROM history WHERE kind='ukazanie.ad2' ORDER BY rowid").fetchall():
        u = json.loads(d)
        if u['klyuch'] in itogi or u.get('itog_srazu'):
            continue
        m = mtime_hoda(u['hod'])
        tozhe = okna_z is None or okna_z.get(u['rab']) in (None, u.get('z'))                         # занято другой задачей — не ответ на это указание
        if (m and m > u['ts'] + 5) or (okna_sost.get(u['rab']) == 'zanyat' and tozhe):
            itog = 'podtverzhdeno'
        elif now_ts - u['ts'] >= k_min * 60:
            itog = 'net_otveta'
        else:
            continue
        s.audit(c, 'ukazanie.itog', u['klyuch'], klyuch=u['klyuch'], rab=u['rab'], itog=itog, ten=u['ten'], poruchenie=u['poruchenie'])
        if u.get('op'):
            kvitanciya(c, u['op'], 'confirmed' if itog == 'podtverzhdeno' else 'failed',
                       'новая строка хода / окно занято' if itog == 'podtverzhdeno' else f'нет ответа {k_min} мин')
        out.append((u['klyuch'], u['rab'], itog, u['ten']))
    return out


def schet(c, ot):
    """Для сводки: указаний, подтверждено, эскалаций с момента ot (без тени)."""
    n = dict(ukazanij=0, podtverzhdeno=0, eskalacij=0)
    for kind, d in c.execute("SELECT kind,details FROM history WHERE kind IN ('ukazanie.ad2','ukazanie.itog','ukazanie.eskalaciya') AND at>=?",
                             (ot,)):
        z = json.loads(d)
        if z.get('ten'):
            continue
        if kind == 'ukazanie.ad2':
            n['ukazanij'] += 1
        elif kind == 'ukazanie.itog':
            n['podtverzhdeno'] += z['itog'] == 'podtverzhdeno'
        else:
            n['eskalacij'] += 1
    return n


def stroka(c, ot):
    n = schet(c, ot)
    return f"указаний {n['ukazanij']}, подтверждено {n['podtverzhdeno']}, эскалаций {n['eskalacij']}" if any(n.values()) else None
