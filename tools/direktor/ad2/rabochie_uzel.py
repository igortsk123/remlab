"""AD2 · снимок рабочих НА УЗЛЕ (Z76 этап 1б). Запускается rabochie.py по ssh: `python3 -`, код — через stdin, перед ним строка POZ = {…}
(с какого байта читать записи разговора и журнал владельца — позиции хранит rabochie.sqlite). Только чтение; печатает JSON.

Источники: реестр сессий Claude Code ~/.claude/sessions/*.json (окно tmux сессии «рабочие», status busy/idle и когда, sessionId), перечень
панелей tmux (одним вызовом), хвост экрана (только признаки: диалог разрешения, лимит, «контекст 0%», «esc to interrupt»), запись разговора
~/.claude/projects/<папка>/<sessionId>.jsonl с прошлой позиции, журнал владельца ~/.local/state/remlab/owner-journal/journal.jsonl.
НАРУЖУ — ТОЛЬКО ИЗВЛЕЧЁННОЕ (круг 2 Astra А4): номер Z, папка T-…, SHA, число тестов, вид события, время, хеш строки. Сырого текста экрана,
поручений и отчётов в ответе нет: токен, однажды показанный в окне, не уедет ни в ssh-ответ, ни в базу. Секреты (.key) не читает.
Не прочиталось — так и пишется (oshibki / ekran=None / zhurnal=None), а не «пусто»."""
import glob
import hashlib
import json
import os
import re
import subprocess

SESSIYA = 'рабочие'
SESSII = ('рабочие', 'rabochie')       # Z127: на pakardev с 25.12 13:16 сессия рабочих названа латиницей — под одним кириллическим именем AD2 не видел НИ ОДНОГО из её окон (12 рабочих)
REMLAB = r'remlab-[a-z]\d+'            # Z166 п. 1: algor — окна remlab-a1…a4, remlab-d1 общей сессии «work», common — remlab-cN; КОПИЯ правила okna_imena (узел идёт по ssh одним файлом), тест сверяет
SOVETNIK = ('sovetnik', 'совет')
KORNI_REMLAB = ('/home/pakar/igor/remlab', '/home/pakar/remlab-wt')   # КОПИЯ okna_imena (Z165-n2): проект и копии git; тест сверяет
PREFIKS_KOPIJ = '/home/pakar/igor/remlab-'
HVOST_B = 16_000_000                   # первое чтение записи без позиции — хвост; поручение старше — propusk (видно директору), не молча
MAKS_B = 32_000_000                    # за один опрос — не больше; остальное — со следующей позиции
ZHURNAL = '~/.local/state/remlab/owner-journal/journal.jsonl'

SHAPKA = re.compile(r'\[(директор(?:\s*(?:→|->)[^\]]*)?|рабочий[^\]]*|[рrcс]\d+[^\]]*|[ad]\d+\s+algor[^\]]*|rab\d+[^\]]*)\]')   # [директор] — слово директора; [директор → a1] Z167-n24 · … — шапка брифа директора окну (Z76-n31; без номера Z за шапкой — слово, см. poruchenie); [рабочий 2 router] · [р3 common] · [c6 pakardev] · [rab2 pakardev] · [a3 algor] · [d1 algor] — бриф (P-071; Z127: окна cN/rabN pakardev; Z76-n31: окна algor — ТОЛЬКО с пометкой «algor»; «[a2 → a4] …» между рабочими и «[d1–d6]» в тексте — не шапка, поручение окну даёт лишь «[директор → aN]»)
ROL = re.compile(SHAPKA.pattern + r'(?:[^\n]{0,160}?(?:приёмк|приемк)|[\s·—–:,-]*(?:Z\d+)?[\s·—–:,-]*(?:помощ|помога))', re.I)   # метка роли: «приёмк…» в строке шапки; «помощь» — только сразу за шапкой/номером («[рабочий N] Zn · помощь …»); «помощи» где-то в теме брифа исполнителя — не роль (r7 25.12)
SHAPKA_Z = re.compile(SHAPKA.pattern + r'[^\n.:;]{0,30}?\bZ(\d+)\b')   # номер сразу за шапкой (до «:.;») — этой задачи, не упомянутой дальше
PAPKA = re.compile(r'(?<![\w-])(T-\d{8}-[\w.-]*[\w])(?=[/\s`\'",):;]|$)')
SLUZHEBNOE = re.compile(r'^\s*(?:<(?:task-notification|system-reminder|command-|local-command)|This session is being continued|Caveat:)')
VIDY = (('sha', re.compile(r'(?i:\b(?:SHA|коммит)\b)[^0-9a-f\n]{0,12}([0-9a-f]{9,40})\b|\b([0-9a-f]{9,40})\b(?=[^\n]*(?i:\b(?:SHA|коммит)\b))')),
        ('passed', re.compile(r'\b(\d+) passed\b')),
        ('prinyal', re.compile(r'\bПРИНЯЛ\b(?:\s+(Z\d+-r\d+-\d+)\b)?(?:\s+([0-9a-f]{6,64})\b)?')),   # только формат квитанции poruchenie.py — чужое слово не уходит (круг 3 А4)
        ('vopros', re.compile(r'❓')))
STOP = re.compile(r'до утра|останов(?:и|ить|ка|лен)|\bстоп\b|не трать|пауз[аы]|ничего не делай|свободен', re.I)   # слова директора «рабочий остановлен» (Z76, TG 4722)
ZHDU = re.compile(r'❓|жду (?:вашего |твоего )?(?:слова|ответа|решения|«да»|"да"|да\b)|(?:прошу|нужно|нужен) (?:разрешени|твоё слово|ваше слово)', re.I)
# Лимит — только настоящие признаки: сообщение «limit reached»/«hit your limit»/«out of usage» вне текста работника и вне вывода команд, либо в строке состояния «5ч N%»/«7д N%» N ≥ 100.
# Голые «usage limit», «5-hour limit», «weekly limit» и «контекст N%» лимитом НЕ считаются: их пишет и работник в своих словах, и /usage (24.12: «рабочий 1 — лимит» при 5ч 26 %, контекст 88 %).
LIMIT = re.compile(r'(?:limit|usage) reached|hit your (?:usage |session |weekly |5-hour )?limit|out of (?:extra )?usage|лимит (?:исчерпан|кончился)', re.I)
STATUS_LIMIT = re.compile(r'\b(?:5ч|7д)\s*(\d{2,3})\s*%')
CHUZHOJ = ('●', '⎿', '$', '❯', '>')                                                            # слова работника, вывод и строки команд — не сообщение системы


SBROS = re.compile(r'\bresets?\b|сброс', re.I)
KONTEKST = re.compile(r'context limit reached|контекст (?:исчерпан|полон)', re.I)       # «Context limit reached» — нужен /compact, это НЕ лимит подписки (24.12, советник п. 4)
FON = re.compile(r'\b\d+ (?:background|shell|local agent)s?(?: tasks?)?\b', re.I)       # подвал Claude Code: «2 background tasks» — окно ждёт фон, а не ввод (п. 5в)
VOPROS_CHUZHOJ = re.compile(r'у владельца|владельцу (?:отправлен|ушл)|владельца ждёт', re.I)  # «❓18 у владельца» — вопрос не директору (п. 5б)


def stroki_ekrana(t):
    return [x for x in t.split('\n') if x.strip()]


def zona_limita(lines):
    """Где настоящее сообщение системы: 3 строки над полем ввода («❯») и 3 нижние строки; середина экрана (вывод команд, слова работника) не смотрится."""
    idx = max((k for k, x in enumerate(lines) if x.strip().startswith('❯')), default=None)
    zona = lines[-3:]
    if idx is not None:
        zona = lines[max(0, idx - 3):idx] + zona
    return zona


OPLATA = re.compile(r"can.?t use your Claude subscription|payment (?:is )?past due|subscription (?:is )?(?:past due|expired)|оплата (?:подписки )?(?:просрочена|не прошла)", re.I)


def est_oplata(t):
    """Подписка не работает (сбой оплаты, 24.12 11:30–14:13 вся машина стояла молча): сообщение системы в зоне поля ввода, не вывод команды и не слова работника."""
    return any(OPLATA.search(x) and not x.strip().startswith(('●', '$', '❯', '>'))
               and not (x.strip().startswith('⎿') and not re.search(r'API Error', x, re.I))              # «⎿ payment past due» — вывод команды; системное сообщение несёт «API Error» (Astra, п.4)
               for x in zona_limita(stroki_ekrana(t)))


def est_kontekst(t):
    """Контекст окна полон («Context limit reached»): нужен /compact — отдельное состояние, не лимит."""
    return any(KONTEKST.search(x) and not x.strip().startswith('●') for x in zona_limita(stroki_ekrana(t)))


def stroka_limita(t):
    """Хвост экрана → строка, по которой решено «лимит исчерпан» (до 160 знаков), иначе None. Сообщение системы в зоне поля ввода или 100 % в строке состояния;
    «Context limit reached» — не лимит. Строку сохраняет база рабочих (ekran_limita) — по ней разбирают ложные тревоги «лимит» (владелец, ❓17, 24.12)."""
    for ln in zona_limita(stroki_ekrana(t)):
        x = ln.strip()
        if any(int(m) >= 100 for m in STATUS_LIMIT.findall(x)):
            return x[:160]
        if KONTEKST.search(x):
            continue
        if LIMIT.search(x) and (not x.startswith(CHUZHOJ) or (x.startswith('⎿') and SBROS.search(x))):         # вывод команды — не сообщение системы; настоящее сообщение несёт время сброса
            return x[:160]
    return None


def est_limit(t):
    """Хвост экрана → лимит исчерпан? (см. stroka_limita)."""
    return stroka_limita(t) is not None


def zhdu(t):
    """Последний ответ рабочего → ждёт директора? Только последний абзац; вопрос не к директору («❓18 у владельца») не считается."""
    abz = [a for a in re.split(r'\n\s*\n', t.strip()) if a.strip()]
    for x in (abz[-1].split('\n') if abz else []):
        if ZHDU.search(x) and not VOPROS_CHUZHOJ.search(x):
            return True
    return False


DIALOG = re.compile(r'Do you want to|❯\s*1\.\s*Yes|Allow (?:once|always)|\(y/n\)', re.I)


def tekst(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(x.get('text', '') for x in content if isinstance(x, dict) and x.get('type') == 'text')
    return ''


def h(x):
    return hashlib.sha256(x.encode()).hexdigest()[:16]


def poruchenie(t):
    """Ввод → [вид, Z|None, [папки]] или None (не поручение). вид: brif — шапка брифа (новая задача: нет номера — задачи нет),
    slovo — слово директора (нет номера — та же задача, что была). «[директор → окно] Zn · …» с номером сразу за шапкой — brif (новая задача), без номера — slovo (Z76-n31)."""
    m = SHAPKA.search(t)
    papki = sorted(set(PAPKA.findall(t)))
    if not m and not papki:
        return None
    mz = SHAPKA_Z.search(t)
    if m and m[1].startswith('директор'):
        vid = 'brif' if (mz and m[1] != 'директор') else 'slovo'
    else:
        vid = 'brif' if m else 'papka'
    if vid == 'brif' and ROL.match(t[m.start():]):
        vid = 'rol'                                                   # «[рабочий N] Zn · приёмка …» — участник, не исполнитель: «назначение не подтверждено» и «журнал о назначении не знает» ему не про него
    return [vid, ('Z' + mz[2]) if mz else None, papki]


def sobytiya_stroki(x):
    """Строка отчёта → [[вид, значение]] — КАЖДЫЙ вид отдельно (SHA и «12 passed» в одной строке — два события)."""
    out = []
    for vid, rx in VIDY:
        m = rx.search(x)
        if m:
            out.append([vid, ' '.join(g for g in m.groups() if g) if m.groups() else ''])
    return out


def chitat(put, poz):
    """Строки файла с позиции poz (байт, на границе строки) → (строки [(смещение, текст)], новая позиция, propusk).
    Без позиции или файл стал короче — хвост HVOST_B, начало пропущено (propusk); недописанная последняя строка — в следующий раз."""
    size = os.path.getsize(put)
    propusk = False
    with open(put, 'rb') as f:
        if poz is None or poz > size:
            start = max(0, size - HVOST_B)
            propusk = start > 0 or (poz is not None and poz > size)
            if start > 0:                                     # с середины строки — до её конца; строка с начала файла не теряется
                f.seek(start - 1)
                start += f.read(MAKS_B).find(b'\n')
        else:
            start = poz
        f.seek(start)
        data = f.read(MAKS_B)
    end = data.rfind(b'\n')
    if end < 0:
        if len(data) >= MAKS_B:                              # строка длиннее MAKS_B — пропустить кусок, курсор не встаёт навсегда (круг 3 Б4)
            return [], start + len(data), True
        return [], start, propusk
    out, off = [], start
    for b in data[:end + 1].split(b'\n')[:-1]:
        out.append((off, b.decode('utf-8', 'replace')))
        off += len(b) + 1
    return out, start + end + 1, propusk


GOLOVA_MAKS_B = 400_000_000            # голову записи читаем ради одних поручений; длиннее — propusk остаётся
GOLOVA_SROK_S = 20
GOLOVA_PRE = re.compile('\\[(?:директор|рабочий|(?:[rc]|р|с)\\d|[ad]\\d+\\s+algor)|T-\\d{8}-'.encode())   # дешёвый отсев: строка без шапки и без папки задачи поручением быть не может


def golova(put, do_b, srok=GOLOVA_SROK_S):
    """Поручения из НАЧАЛА записи — байты [0, do_b). Бриф лежит в начале файла, а первое чтение берёт хвост HVOST_B: у длинной сессии (>16 МБ)
    поручение оказывалось «раньше прочитанной записи» навсегда и задача была не видна (ложная тревога 23.12: common рабочий 2/6/7, router r3/r4).
    → (поручения [[ts, вид, Z, папки]], прочитано ли всё до do_b). События (sob) и ввод отсюда не берутся — только поручения."""
    import time
    out, off, t0 = [], 0, time.monotonic()
    with open(put, 'rb') as f:
        for b in f:
            if off >= do_b:
                break
            if off > GOLOVA_MAKS_B or time.monotonic() - t0 > srok:
                return out, False
            off += len(b)
            if b'"type":"user"' not in b or b'"tool_result"' in b or not GOLOVA_PRE.search(b):
                continue
            try:
                e = json.loads(b.decode('utf-8', 'replace'))
            except ValueError:
                continue
            if not isinstance(e, dict) or e.get('type') != 'user':
                continue
            v = tekst((e.get('message') or {}).get('content'))
            if not v.strip() or SLUZHEBNOE.match(v):
                continue
            p = poruchenie(v)
            if p:
                out.append([e.get('timestamp')] + p)
    return out, True


KOMMIT_OK = re.compile(r'\[[^\]\n]{1,80} [0-9a-f]{7,40}\]')      # строка итога `git commit`: «[ветка хеш] …» — есть только у состоявшегося коммита
NOTIF_ID = re.compile(r'<tool-use-id>\s*([\w-]{6,80})\s*</tool-use-id>')
OZHID_DNEJ = 1                                                    # открытый вызов старше суток — забыт (запись ушла, окно перезапущено)


def rez_tekst(x, e):
    """Текст результата инструмента для разбора МАРКЕРА (наружу не идёт): блоки content + stdout из toolUseResult."""
    c = x.get('content')
    t = c if isinstance(c, str) else ' '.join(str(b.get('text') or '') for b in c if isinstance(b, dict)) if isinstance(c, list) else ''
    tur = e.get('toolUseResult')
    return t + (' ' + str(tur.get('stdout') or '') if isinstance(tur, dict) else '')


def zapis(cwd, sid, poz, golova_nado=False, ozhid=None):
    """Запись разговора с позиции → dict: poruch [[ts, вид, Z, папки]], sob [[ts, вид, значение, хеш строки]], vvod_ts — последний ввод
    человека/директора (не служебный), vopros_ts — последний ответ рабочего с ❓ / «жду слова», poz, propusk, golova — начало записи
    дочитано ради поручений (propusk снят). Начало читается, когда хвост его пропустил (первое чтение длинной записи) или его просят
    (golova_nado: в базе стоит старый propusk). Нет файла — None."""
    put = os.path.expanduser(f"~/.claude/projects/{re.sub(r'[^A-Za-z0-9]', '-', cwd)}/{sid}.jsonl")
    if not os.path.isfile(put):
        return None
    stroki, nov, propusk = chitat(put, poz)
    d = dict(poruch=[], sob=[], vvod_ts=None, vopros_ts=None, otvet_ts=None, otvet_vopros=None, poz=nov, propusk=propusk, golova=False,
             kommit_ts=None, fon_ts=None, fon_konec_ts=None, stop_ts=None)
    ozh = {k: list(v) for k, v in (ozhid or {}).items() if isinstance(v, (list, tuple)) and len(v) == 2}      # {id вызова: [вид kom|fon, ts]} — открытые вызовы с прошлых чтений
    if propusk or golova_nado:
        pg, polno = golova(put, stroki[0][0] if stroki else nov)
        d['poruch'] += pg
        if polno:
            d['propusk'], d['golova'] = False, True
    for _, line in stroki:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        m = e.get('message') or {}
        ts = e.get('timestamp')
        if e.get('type') == 'user' and isinstance(m.get('content'), list):
            tur = e.get('toolUseResult')
            for x in m['content']:
                if not (isinstance(x, dict) and x.get('type') == 'tool_result'):
                    continue
                tid, kind = str(x.get('tool_use_id') or ''), (ozh.get(str(x.get('tool_use_id') or '')) or [None])[0]
                if kind == 'kom':
                    ozh.pop(tid, None)
                    if not x.get('is_error') and KOMMIT_OK.search(rez_tekst(x, e)):
                        d['kommit_ts'] = ts                      # коммит УДАЛСЯ — есть строка итога git; отказ крюка/«нечего коммитить» — нет
                elif kind != 'fon' and isinstance(tur, dict) and tur.get('backgroundTaskId') and tid:
                    ozh[tid] = ['fon', ts]                       # команда ушла в фон сама (по таймауту) — ждём уведомление с этим же id вызова
        if e.get('type') == 'user':
            v = tekst(m.get('content'))
            if not v.strip():
                continue
            if SLUZHEBNOE.match(v):
                if v.lstrip().startswith('<task-notification'):
                    d['fon_konec_ts'] = ts                   # фоновая команда закончилась (уведомление разбудило сессию)
                    for i_ in NOTIF_ID.findall(v):
                        if (ozh.get(i_) or [None])[0] == 'fon':
                            ozh.pop(i_)                      # закрыта именно ЭТА фоновая команда (круг 4 Astra Г: по id вызова, не «любое уведомление»)
                continue
            d['vvod_ts'] = max(d['vvod_ts'] or '', ts or '') or None
            p = poruchenie(v)
            if p:
                d['poruch'].append([ts] + p)
                if p[0] == 'slovo' and STOP.search(v[:300]):         # только в начале слова директора — не цитата длинного текста
                    d['stop_ts'] = ts                        # директор написал «до утра / стоп / свободен» — рабочий остановлен им (метка в строке простоя, сторож НЕ глохнет)
        elif e.get('type') == 'assistant':
            for x in (m.get('content') if isinstance(m.get('content'), list) else []):
                if isinstance(x, dict) and x.get('type') == 'tool_use':
                    inp = x.get('input') or {}
                    tid = str(x.get('id') or '')
                    if tid and 'git commit' in str(inp.get('command') or ''):
                        ozh[tid] = ['kom', ts]               # успех — по результату этого вызова, не по самому вызову
                    if tid and inp.get('run_in_background'):
                        ozh[tid] = ['fon', ts]
            t = tekst(m.get('content'))
            if not t.strip():
                continue
            d['otvet_ts'] = ts
            d['otvet_vopros'] = zhdu(t)             # ждёт — только если ПОСЛЕДНИЙ ответ с ❓/«жду слова» (закончил «готово» — не ждёт; круг 3 Б1)
            if d['otvet_vopros']:
                d['vopros_ts'] = ts
            for x in t.split('\n'):
                for vid, zn in sobytiya_stroki(x):
                    d['sob'].append([ts, vid, zn, h(f'{ts}\n{x}')])
    d['ozhid'] = ozh                                             # состояние открытых вызовов — в базу сторожа, назад в следующее чтение
    d['fon_ts'] = min((v[1] for v in ozh.values() if v[0] == 'fon' and v[1]), default=None)   # самая давняя ещё не закончившаяся фоновая команда
    return d


def zhurnal(poz):
    """Журнал владельца этой машины с позиции → dict(sob [[вид msg|zakryt, бот, id, ts, смещение]], poz, propusk); нет файла — {'est': False}."""
    put = os.path.expanduser(ZHURNAL)
    if not os.path.isfile(put):
        return dict(est=False)
    stroki, nov, propusk = chitat(put, poz)
    sob = []
    for off, line in stroki:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get('t') in ('msg', 'zakryt') and 'id' in e:
            sob.append([e['t'], str(e.get('bot') or ''), str(e['id']), e.get('ts'), off])
    return dict(est=True, sob=sob, poz=nov, propusk=propusk)


def tmux(*a):
    r = subprocess.run(['tmux', *a], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        raise RuntimeError(f'tmux {a[0]}: rc={r.returncode}')
    return r.stdout


def priznaki(panel):
    """Хвост экрана → признаки (без текста); не снялся — None (а не «ждёт ввода»)."""
    try:
        t = tmux('capture-pane', '-p', '-t', panel)
    except Exception:  # noqa: BLE001
        return None
    return priznaki_teksta(t)


def priznaki_teksta(t):
    """Текст экрана (любой длины) → признаки по последним 15 непустым строкам; тот же разбор, что у узла (свежая проверка перед отправкой берёт им экран по ssh)."""
    t = '\n'.join([x for x in t.split('\n') if x.strip()][-15:])
    fon = any(FON.search(x) for x in stroki_ekrana(t)[-3:])
    lim = stroka_limita(t)
    r = dict(dialog=bool(DIALOG.search(t)), limit=lim is not None, kontekst=est_kontekst(t), oplata=est_oplata(t), pusto='контекст 0%' in t, esc='esc to interrupt' in t or fon, fon=fon)
    if lim:
        r['limit_stroka'] = lim                                  # основание тревоги «лимит» — строка экрана; нет лимита — ключа нет
    return r


def papka_remlab(cwd):
    """Копия okna_imena.papka_remlab: True/False; None — папка не прочитана."""
    c = cwd.strip() if isinstance(cwd, str) else ''
    if not c.startswith('/'):
        return None
    c = c.rstrip('/')
    return any(c == k or c.startswith(k + '/') for k in KORNI_REMLAB) or c.startswith(PREFIKS_KOPIJ)


def okno_rabochego(sessiya, okno, cwd=None):
    """Копия okna_imena.okno_rabochego: сессия рабочих — любое окно, кроме советника; другая сессия — только окно remlab-<буква><номер>; папка известна и не remlab — не рабочий."""
    okno = okno or ''
    if any(x in okno for x in SOVETNIK):
        return False
    if papka_remlab(cwd) is False:
        return False
    return sessiya in SESSII or bool(re.fullmatch(REMLAB, okno))


def v_sessii_rabochih(tm, p, paneli, cwd=None):
    """Запись реестра Claude Code (`tmux` = «сессия:@окно.%панель») → это панель окна рабочего (okno_rabochego: сессия SESSII или имя remlab-…),
    и tmux её видит под тем же именем сессии."""
    sess = tm.split(':', 1)[0] if ':' in tm else ''
    return bool(sess) and p in paneli and paneli[p][0] == sess and okno_rabochego(sess, paneli[p][1], cwd)


def zhiv(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


LIMIT_TEKST = '~/.local/bin/limit-tekst'


def uchetka(put=LIMIT_TEKST, run=subprocess.run):
    """Z166 п. 2: лимит учётки Claude ЭТОЙ машины — та же команда, что у limity-mashin (`limit-tekst --chisla` → «п5 сброс5 п7 сброс7», целые; 0 — нет данных).
    Учётка на 100 % недели — её окна стоят, хоть экран и пишет «в ходе» (pakardev 26–27.12: 100 % до чт 31.12, а сводка считала рабочих «в работе»).
    → dict(p5, sbros5, p7, sbros7) | None — команды нет; ответ не разобран — исключение (узел пишет «не прочитан», а не «лимита нет»)."""
    put = os.path.expanduser(put)
    if not os.path.isfile(put):
        return None
    r = run([put, '--chisla'], capture_output=True, text=True, timeout=20)
    ch = (r.stdout or '').split()
    if r.returncode != 0 or len(ch) != 4 or not all(x.isdigit() for x in ch):
        raise ValueError('ответ limit-tekst не разобран')
    p5, s5, p7, s7 = map(int, ch)
    return dict(p5=p5, sbros5=s5, p7=p7, sbros7=s7)


def glavnaya(POZ):
    out = dict(okna=None, zhurnal=None, oshibki=[], uchetka=None)
    try:
        out['uchetka'] = uchetka()          # нет команды — None без строки ошибки (машина без счётчика лимита; «стоит: лимит» тогда только по экрану)
    except Exception as e:  # noqa: BLE001
        out['oshibki'].append(f'лимит учётки не прочитан: {type(e).__name__}')
    try:                                                       # журнал — только если спросили (машины ботов владельца); -1 — позиции нет
        if 'zhurnal' in POZ:
            out['zhurnal'] = zhurnal(None if POZ['zhurnal'] is None or POZ['zhurnal'] < 0 else POZ['zhurnal'])
    except Exception as e:  # noqa: BLE001
        out['oshibki'].append(f'журнал: {type(e).__name__}')
    try:
        paneli = {}
        for x in tmux('list-panes', '-a', '-F', '#{pane_id}\t#{session_name}\t#{window_name}').split('\n'):
            if x.count('\t') == 2:
                p, s, w = x.split('\t')
                paneli[p] = (s, w)
    except Exception as e:  # noqa: BLE001 — tmux не ответил: окна НЕ ВИДНЫ (не «пропали»)
        out['oshibki'].append(f'tmux: {type(e).__name__}')
        return out
    d = os.path.expanduser('~/.claude/sessions')
    if not os.path.isdir(d):
        out['oshibki'].append('нет реестра сессий')
        return out
    okna = []
    for f in sorted(glob.glob(os.path.join(d, '*.json'))):
        try:
            s = json.load(open(f, encoding='utf-8'))
        except (OSError, ValueError):
            out['oshibki'].append(f'реестр: {os.path.basename(f)} не прочитан')
            continue
        tm = str(s.get('tmux') or '')
        p = tm.split('.')[-1]
        if not v_sessii_rabochih(tm, p, paneli, s.get('cwd')) or not zhiv(int(s.get('pid') or 0)):
            continue
        imya = paneli[p][1]
        sid = str(s.get('sessionId') or '')
        try:
            z = zapis(s.get('cwd') or '', sid, POZ.get(sid), bool(POZ.get(f'{sid}:golova')), POZ.get(f'{sid}:ozhid'))
        except Exception as e:  # noqa: BLE001
            z = None
            out['oshibki'].append(f'запись {imya}: {type(e).__name__}')
        okno_d = dict(panel=p, okno=imya, sessiya=sid, status=s.get('status'), status_ms=s.get('statusUpdatedAt'), ekran=priznaki(p), zapis=z)
        if papka_remlab(s.get('cwd')) is None:                  # Z165-n2: папка окна не прочитана — считаем рабочим, как раньше, но с пометкой
            okno_d['pometka'] = 'рабочая папка не прочитана — окно считается рабочим по имени'
        okna.append(okno_d)
    out['okna'] = okna
    return out


if __name__ == '__main__':
    print(json.dumps(glavnaya(globals().get('POZ') or {}), ensure_ascii=False))
