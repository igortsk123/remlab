#!/usr/bin/env python3
"""Z3963 (r14, напр. 1; владелец TG 1913/1916 ❓611 «да», 01.01 10:08): АВТО-АСТРА ПО ПОРОГАМ.

Раз в час (ЧЧ:05; расписание ставит директор после PASS) код БЕЗ модели считает 5 чисел и сверяет их с порогами из файла правил
`tools/direktor/astra_porogi.json` (читается при КАЖДОМ запуске, AVTO_ASTRA_POROGI — другой путь; поменять порог = поправить файл):
  1) простой окон рабочих по снимкам обхода (snimki, круг = одно время t) — в каждом круге последнего часа;
  2) принято за 3 ч (событие prinyata, в записи сдачи есть SHA) vs влито: SHA — предок головы прогона «CI gate» на main с success,
     момент влива — конец первого такого прогона (как avtopriem: cherry-pick/squash без исходного SHA не виден);
  3) откатов пула за час (pul-zhurnal.jsonl, записи otkat);
  4) минут подряд красного «CI gate» на main (последний решённый прогон — не success; отменённые не в счёт);
  5) задач во «жду» с причиной про cpu1/Azure.
Источник не прочитан → «нет данных» (None): порог по нему НЕ срабатывает и это пишется отдельно.
Порог сработал, а Астру звали раньше чем ne_chashche_ch назад (файл состояния AVTO_ASTRA_SOST, по умолчанию ~/.local/state/remlab/avto-astra.json) —
только строка в вывод. Иначе: отчёт otchet.md (как T-20270101-astra-noch/vopros.md: пороги, цифры по часам, узкие места, слова владельца за день
из журнала бота) → остаток GPT (astra-rashod.py pered: СТОП — Астру не зовём) → Астра high через tools/direktor/astra/astra-napravlenie.sh 0
(общая сессия директора, только чтение; ворота GPT и потолок — внутри него) → ответ: строка в ХОД (ведущим), строка директору (puls, окно по kto.py),
ОДНА строка владельцу в Общее группы (vladelcu, бот router; в тихие часы — без звука), задачи из строк «ЗАДАЧА напр N · текст» ответа —
ochered-rabochih dobavit N --kto astra, не больше zadach_max.
В часы sverka_chasy (12 и 16 по Лондону) — строка директору: принято сегодня vs влито с зелёным CI.

Где работает: pakardev (git, gh, Астра, ХОД — здесь). Очередь, снимки, журнал пула, журнал владельца и адрес группы — на router: их читает
подкоманда `sbor` этого же файла, запущенная там через `ssh common@192.168.0.195 python3 -I - sbor --do T` (только чтение: mode=ro, только stdlib).

    python3 tools/direktor/avto_astra.py --suho [--do UNIX] [--json]   # проба: считает и печатает отчёт; Астру НЕ зовёт, ничего не пишет и не шлёт
    python3 tools/direktor/avto_astra.py [--do UNIX]                   # боевой запуск (раз в час)
    python3 -I - sbor --do UNIX < avto_astra.py                        # на router: сырые данные одной строкой JSON
Коды: 0 — посчитано (сработало или нет); 1 — сбор с router не удался (ничего не делается); 2 — файл порогов не прочитан или неполон."""
import argparse
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

LONDON = ZoneInfo('Europe/London')
CHAS = 3600
ROUTER = 'common@192.168.0.195'
PROEKT_ROUTER = '/home/pakar/igor/remlab'
DB = '/home/common/.local/share/remlab/ochered-rabochih.sqlite'                 # как ochered_rabochih.DB (здесь продублировано: sbor идёт под python3 -I без соседей)
PUL = '~/.local/state/remlab/pul-zhurnal.jsonl'                                 # как pul_merilo.ZHURNAL
VLADELEC_ZHURNAL = '~/.local/state/remlab/owner-journal/journal.jsonl'          # журнал сообщений владельца (zhurnal-vladeltsa)
GRUPPA = '~/.local/state/remlab/gruppa-temy.tsv'                                # адрес группы: строка «# chat_id»
SOST = '~/.local/state/remlab/avto-astra.json'
PAPKI = '~/remlab-logs/avto-astra'
HOD = '/home/pakar/remlab-logs/T-20261225-proverka/hod.txt'
RASHOD = '/home/pakar/remlab-logs/T-20261224-ad2-astra/codex-azure/astra-rashod.py'
CI_WORKFLOW = 'CI gate'
VID_RABOTA = ('zanyat', 'fon')                                                   # как zamer_prostoya.VID_RABOTA / VID_PROSTOJ
VID_PROSTOJ = ('prostoj', 'dialog', 'vvod', 'mesto', 'hook', 'szhatie', 'sudo')
KRASNYJ = ('failure', 'timed_out', 'startup_failure')
RE_CPU1 = re.compile(r'cpu1|azure', re.I)
RE_ZADACHA = re.compile(r'^[ \t>*•-]*\**ЗАДАЧА\**[ \t]+напр\.?[ \t]*([1-7])[ \t]*[·:—–-][ \t]*(\S.{9,}?)[ \t]*$', re.M)
KLYUCHI = ('prostoj_pct', 'prostoj_min_krugov', 'vlito_dolya_min', 'prinyato_min', 'otkatov_pula_chas', 'ci_krasnyj_min', 'zhdut_cpu1',
           'ne_chashche_ch', 'zadach_max', 'sverka_chasy', 'tihie_chasy')


def vremya(t):
    return datetime.fromtimestamp(t, LONDON).strftime('%H:%M')


def _iso(s):
    try:
        return int(datetime.fromisoformat(str(s).replace('Z', '+00:00')).timestamp())
    except (TypeError, ValueError):
        return None


# --- сбор на router (только stdlib, только чтение) ----------------------------------------------------------------------------------------------

def sobrat(do, db=DB, pul=PUL, vladelec=VLADELEC_ZHURNAL, gruppa=GRUPPA):
    """Сырые данные за 3 ч (принятые — за 24 ч). Не прочитано — поле None и строка в oshibki."""
    t0, t24 = do - 3 * CHAS, do - 24 * CHAS
    r = {'do': do, 'krugi': None, 'prinyato': None, 'zhdut': None, 'otkaty': None, 'slova': None, 'chat': None, 'oshibki': []}
    try:
        c = sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=30)
        c.execute('PRAGMA query_only=1')
    except sqlite3.Error as e:
        r['oshibki'].append(f'очередь: {e}')
        c = None
    if c is not None:
        try:
            kr = {}
            for t, rol, vid in c.execute('SELECT t, rol, vid FROM snimki WHERE t>? AND t<=?', (t0, do)):
                if rol == 'vedushchij':
                    continue
                k = kr.setdefault(int(t), [0, 0])
                if vid in VID_RABOTA:
                    k[0] += 1
                elif vid in VID_PROSTOJ:
                    k[1] += 1
            r['krugi'] = sorted([t, a, b] for t, (a, b) in kr.items())
        except sqlite3.Error as e:
            r['oshibki'].append(f'снимки: {e}')
        try:
            pr = []
            for z, t in c.execute("SELECT z, MAX(t) FROM sobytiya WHERE dejstvie='prinyata' AND t>? AND t<=? AND z NOT LIKE '%-priemka%' GROUP BY z", (t24, do)):
                s = c.execute("SELECT tekst FROM sobytiya WHERE z=? AND dejstvie='sdana' AND t<=? ORDER BY id DESC LIMIT 1", (z, t)).fetchone()
                pr.append([z, int(t), (s[0] or '')[:3000] if s else ''])
            r['prinyato'] = pr
        except sqlite3.Error as e:
            r['oshibki'].append(f'принятые: {e}')
        try:
            r['zhdut'] = [[z, (p or '')[:160]] for z, p in c.execute("SELECT z, zhdet_prichina FROM zadachi WHERE sost='vzyata' AND coalesce(zhdet_prichina,'')<>''")
                          if RE_CPU1.search(p or '')]
        except sqlite3.Error as e:
            r['oshibki'].append(f'жду: {e}')
    try:
        ot = []
        with open(os.path.expanduser(pul), encoding='utf-8', errors='replace') as f:
            for ln in f:
                if '"otkat"' not in ln:
                    continue
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                t = d.get('otkat') if isinstance(d.get('otkat'), (int, float)) else d.get('t')
                if isinstance(t, (int, float)) and t0 < t <= do:
                    ot.append([int(t), str(d.get('prichina', ''))[:160]])
        r['otkaty'] = ot
    except OSError as e:
        r['oshibki'].append(f'журнал пула: {type(e).__name__}')
    try:
        den, sl = datetime.fromtimestamp(do, LONDON).date(), []
        with open(os.path.expanduser(vladelec), encoding='utf-8', errors='replace') as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                t = _iso(d.get('ts'))
                if d.get('t') in ('msg', 'tekst') and d.get('nachalo') and t and t <= do and datetime.fromtimestamp(t, LONDON).date() == den:
                    sl.append([t, str(d['nachalo'])[:200]])
        r['slova'] = sl[-40:]
    except OSError as e:
        r['oshibki'].append(f'журнал владельца: {type(e).__name__}')
    try:
        for st in open(os.path.expanduser(gruppa), encoding='utf-8'):
            k, _, v = st.lstrip('#').strip().partition('\t')
            if st.startswith('#') and k.strip() == 'chat_id' and re.fullmatch(r'-?\d{5,20}', v.strip()):
                r['chat'] = int(v.strip())
    except OSError:
        pass
    return r


# --- окружение pakardev: git и gh (только чтение) -----------------------------------------------------------------------------------------------

class Okr:
    def __init__(self, proekt=None, run=subprocess.run):
        self.proekt, self.run = proekt or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), run

    def _v(self, cmd, vhod=None, taimaut=120):
        p = self.run(cmd, cwd=self.proekt, input=vhod, capture_output=True, text=True, timeout=taimaut)
        return p.returncode, p.stdout

    def progony(self):
        """Прогоны «CI gate» на main: [dict(sha, status, vyvod, konec)] | None (gh не ответил)."""
        try:
            rc, out = self._v(['gh', 'run', 'list', '--workflow', CI_WORKFLOW, '--branch', 'main', '--limit', '100', '--json', 'headSha,status,conclusion,updatedAt'])
            runs = json.loads(out) if rc == 0 else None
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        if not isinstance(runs, list):
            return None
        return [dict(sha=x.get('headSha') or '', status=x.get('status') or '', vyvod=x.get('conclusion') or '', konec=_iso(x.get('updatedAt'))) for x in runs]

    def polnye(self, shas):
        """Короткие SHA → полные (git cat-file --batch-check одним вызовом); нет коммита — нет ключа."""
        if not shas:
            return {}
        rc, out = self._v(['git', 'cat-file', '--batch-check'], vhod='\n'.join(shas) + '\n')
        res = {}
        for s, ln in zip(shas, out.splitlines()):
            ch = ln.split()
            if len(ch) >= 2 and ch[1] == 'commit':
                res[s] = ch[0]
        return res

    def predki(self, golova):
        rc, out = self._v(['git', 'rev-list', '--max-count=5000', golova])
        return set(out.split()) if rc == 0 else None


# --- счёт ---------------------------------------------------------------------------------------------------------------------------------------

def sha_sdachi(tekst):
    """SHA из записи сдачи — тем же правилом, что автоприём (avtopriem.sha_sdachi; один источник)."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import avtopriem
    return avtopriem.sha_sdachi(tekst)[0]


def vlivy(prinyato, progony, okr):
    """→ {z: время влива} для принятых с SHA (нет влива — нет ключа); None — нет данных (gh или git не ответил)."""
    if progony is None:
        return None
    sha = {z: s for z, _t, tx in prinyato for s in [sha_sdachi(tx)] if s}
    polnye = okr.polnye(sorted(set(sha.values())))
    zel = sorted((p for p in progony if p['status'] == 'completed' and p['vyvod'] == 'success' and p['konec'] and re.fullmatch(r'[0-9a-f]{40}', p['sha'])),
                 key=lambda p: p['konec'])
    t_min = min((t for _z, t, _tx in prinyato), default=None)
    ostalis = {z: polnye[s] for z, s in sha.items() if s in polnye}
    res = {}
    for p in zel:
        if not ostalis:
            break
        if t_min is not None and p['konec'] < t_min:
            continue
        nabor = okr.predki(p['sha'])
        if nabor is None:
            return None
        for z in [z for z, f in ostalis.items() if f in nabor]:
            res[z] = p['konec']
            del ostalis[z]
    return res


def ci_krasnyj_min(progony, do):
    """Минут подряд красного CI gate на main к моменту do: 0 — последний решённый зелёный; None — нет данных."""
    if progony is None:
        return None
    resh = sorted((p for p in progony if p['status'] == 'completed' and p['konec'] and p['konec'] <= do and (p['vyvod'] == 'success' or p['vyvod'] in KRASNYJ)),
                  key=lambda p: p['konec'])
    if not resh:
        return None
    if resh[-1]['vyvod'] == 'success':
        return 0
    i = len(resh) - 1
    while i > 0 and resh[i - 1]['vyvod'] != 'success':
        i -= 1
    return int((do - resh[i]['konec']) // 60)


def schitat(s, progony, okr, do):
    """Числа по часам (h=0 — последний час) и текущие. Любое None — «нет данных»."""
    pr = s['prinyato']
    sha = {z for z, _t, tx in (pr or []) if sha_sdachi(tx)}
    vl = vlivy([x for x in pr if x[0] in sha], progony, okr) if pr is not None else None
    chasy = []
    for h in range(3):
        a, b = do - (h + 1) * CHAS, do - h * CHAS
        kr = [100.0 * p / (r + p) for t, r, p in (s['krugi'] or []) if a < t <= b and r + p > 0]
        chasy.append(dict(s=a, do=b, krugov=len(kr) if s['krugi'] is not None else None,
                          prostoj_sr=round(sum(kr) / len(kr), 1) if kr else None, prostoj_min=round(min(kr), 1) if kr else None,
                          prinyato=None if pr is None else sum(1 for z, t, _ in pr if z in sha and a < t <= b),
                          bez_sha=None if pr is None else sum(1 for z, t, _ in pr if z not in sha and a < t <= b),
                          vlito=None if vl is None else sum(1 for t in vl.values() if a < t <= b),
                          otkatov=None if s['otkaty'] is None else sum(1 for t, _ in s['otkaty'] if a < t <= b)))
    polnoch = int(datetime.fromtimestamp(do, LONDON).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    return dict(do=do, chasy=chasy, ci_min=ci_krasnyj_min(progony, do), zhdut=None if s['zhdut'] is None else len(s['zhdut']),
                prinyato_3=None if pr is None else sum(c['prinyato'] for c in chasy), vlito_3=None if vl is None else sum(c['vlito'] for c in chasy),
                segodnya_prinyato=None if pr is None else sum(1 for z, t, _ in pr if z in sha and t >= polnoch),
                segodnya_vlito=None if vl is None else sum(1 for t in vl.values() if t >= polnoch),
                progony_3=None if progony is None else sorted((p['konec'], p['vyvod'] or p['status']) for p in progony if p['konec'] and do - 3 * CHAS < p['konec'] <= do))


def proverit(ch, porogi):
    """→ (сработавшие [(ключ, строка)], нет данных [строка])."""
    srab, nd = [], []
    h0 = ch['chasy'][0]
    if h0['krugov'] is None or h0['krugov'] < porogi['prostoj_min_krugov']:
        nd.append(f'простой: кругов снимков за час {h0["krugov"] if h0["krugov"] is not None else "—"} (нужно ≥ {porogi["prostoj_min_krugov"]})')
    elif h0['prostoj_min'] > porogi['prostoj_pct']:
        srab.append(('prostoj', f'простой окон > {porogi["prostoj_pct"]} % весь час: в каждом из {h0["krugov"]} кругов, меньший {h0["prostoj_min"]} %, в среднем {h0["prostoj_sr"]} %'))
    if ch['prinyato_3'] is None or ch['vlito_3'] is None:
        nd.append('влито: нет данных (очередь, gh или git не ответили)')
    elif ch['prinyato_3'] >= porogi['prinyato_min'] and ch['vlito_3'] < porogi['vlito_dolya_min'] * ch['prinyato_3']:
        srab.append(('vlito', f'влито с зелёным CI за 3 ч {ch["vlito_3"]} < {porogi["vlito_dolya_min"]} × принято {ch["prinyato_3"]}'))
    ot = ch['chasy'][0]['otkatov']
    if ot is None:
        nd.append('откаты пула: журнал не прочитан')
    elif ot >= porogi['otkatov_pula_chas']:
        srab.append(('otkaty', f'откатов пула за час {ot} (порог ≥ {porogi["otkatov_pula_chas"]})'))
    if ch['ci_min'] is None:
        nd.append('CI gate: нет данных (gh не ответил или решённых прогонов нет)')
    elif ch['ci_min'] > porogi['ci_krasnyj_min']:
        srab.append(('ci', f'CI gate на main красный {ch["ci_min"]} мин подряд (порог > {porogi["ci_krasnyj_min"]})'))
    if ch['zhdut'] is None:
        nd.append('жду cpu1: очередь не прочитана')
    elif ch['zhdut'] > porogi['zhdut_cpu1']:
        srab.append(('zhdut', f'задач «жду cpu1/Azure» {ch["zhdut"]} (порог > {porogi["zhdut_cpu1"]})'))
    return srab, nd


def _n(x, pct=False):
    return '—' if x is None else (f'{x} %' if pct else str(x))


def otchet(ch, srab, nd, s):
    """Текст вопроса Астре — по образцу T-20270101-astra-noch/vopros.md."""
    do = ch['do']
    st = ['Ты — Астра, главный советник проекта remlab. Тебя позвал КОД по порогам (Z3963, владелец TG 1913/1916 ❓611 «да»): '
          'ТВОЁ РЕШЕНИЕ окончательное (правило TG 1769/1795).',
          'Отвечай по-русски, коротко, таблицей «решение → кто делает → к какому часу → мерка успеха». Без юридических вопросов. '
          'Деньги — только с ценой строкой и пометкой «нужно слово владельца».',
          'Новые задачи (если нужны, не больше 5) — отдельными строками ровно так: «ЗАДАЧА напр N · что сделать, мерка» (N — направление 1–7); '
          'их код кладёт в очередь сам, остальной текст идёт ведущим.', '',
          f'## Сработали пороги ({datetime.fromtimestamp(do, LONDON).strftime("%d.%m %H:%M")} по Лондону)']
    st += [f'- {t}' for _k, t in srab]
    st += ['', '## Цифры по часам (последние 3 ч)', '| час | простой окон, % (меньший/средний по кругам) | кругов | принято (с SHA) | без SHA | влито с зелёным CI | откатов пула |',
           '|---|---|---|---|---|---|---|']
    for c in ch['chasy']:
        st.append(f'| {vremya(c["s"])}–{vremya(c["do"])} | {_n(c["prostoj_min"])} / {_n(c["prostoj_sr"])} | {_n(c["krugov"])} | {_n(c["prinyato"])} | '
                  f'{_n(c["bez_sha"])} | {_n(c["vlito"])} | {_n(c["otkatov"])} |')
    ci = 'нет данных' if ch['ci_min'] is None else ('зелёный' if ch['ci_min'] == 0 else 'красный %s мин подряд' % ch['ci_min'])
    pg = 'нет данных' if ch['progony_3'] is None else (', '.join('%s %s' % (vremya(t), v) for t, v in ch['progony_3']) or 'нет')
    st.append(f'- CI gate на main сейчас: {ci}; прогоны за 3 ч: {pg}')
    zh = s['zhdut'] or []
    st.append(f'- Ждут cpu1/Azure: {_n(ch["zhdut"])} задач' + (': ' + '; '.join(f'{z} «{p[:80]}»' for z, p in zh[:10]) if zh else ''))
    if s['otkaty']:
        st.append('- Откаты пула: ' + '; '.join(f'{vremya(t)} «{p[:100]}»' for t, p in s['otkaty'][-5:]))
    if nd:
        st.append('- Нет данных: ' + '; '.join(nd))
    st += ['', '## Узкие места (по порогам)'] + [f'- {t}' for _k, t in srab]
    st += ['', '## Слова владельца за сегодня (начала сообщений из журнала бота)']
    st += [f'- {vremya(t)} «{x}»' for t, x in (s['slova'] or [])] or ['- нет']
    st += ['', '## Что решить', '1. Что сделать в ближайшие 3 ч, чтобы снять сработавшие пороги (кто, к какому часу, мерка).',
           '2. Нужна ли перестановка окон между направлениями или приоритетов в очереди.']
    return '\n'.join(st) + '\n'


def zadachi_iz_otveta(tekst, maks):
    """Строки «ЗАДАЧА напр N · текст» из ответа Астры → [(N, текст)], не больше maks (лишние — в отчёт, не в очередь)."""
    return [(int(n), t.strip()) for n, t in RE_ZADACHA.findall(tekst or '')][:max(0, int(maks))]


def prochitat_porogi(put=None):
    put = put or os.environ.get('AVTO_ASTRA_POROGI') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'astra_porogi.json')
    with open(put, encoding='utf-8') as f:
        p = json.load(f)
    net = [k for k in KLYUCHI if k not in p]
    if net:
        raise ValueError(f'в {put} нет: {", ".join(net)}')
    return p


def tiho(do, porogi):
    h = datetime.fromtimestamp(do, LONDON).hour
    a, b = porogi['tihie_chasy']
    return h >= a or h < b if a > b else a <= h < b


# --- действия (боевые; в тестах подменяются) ----------------------------------------------------------------------------------------------------

class Boevye:
    def __init__(self, run=subprocess.run):
        self.run = run
        self.here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, self.here)

    def sbor(self, do):
        with open(os.path.abspath(__file__), encoding='utf-8') as f:
            kod = f.read()
        p = self.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', ROUTER, f'python3 -I - sbor --do {int(do)}'], input=kod, capture_output=True, text=True, timeout=180)
        if p.returncode != 0:
            raise RuntimeError(f'сбор на router: код {p.returncode} {(p.stderr or "").strip()[-160:]}')
        return json.loads(p.stdout)

    def sostoyanie(self):
        try:
            with open(os.path.expanduser(os.environ.get('AVTO_ASTRA_SOST') or SOST), encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def zapomnit(self, d):
        put = os.path.expanduser(os.environ.get('AVTO_ASTRA_SOST') or SOST)
        os.makedirs(os.path.dirname(put), exist_ok=True)
        with open(put + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(put + '.tmp', put)

    def papka(self, do):
        p = os.path.join(os.path.expanduser(os.environ.get('AVTO_ASTRA_PAPKI') or PAPKI), datetime.fromtimestamp(do, LONDON).strftime('%d%m-%H%M'))
        os.makedirs(p, exist_ok=True)
        return p

    def ostatok_gpt(self):
        p = self.run(['python3', '-I', RASHOD, 'pered'], capture_output=True, text=True, timeout=60)
        return p.returncode == 0, ((p.stdout or '') + (p.stderr or '')).strip().splitlines()[-1:] or ['']

    def astra(self, vopros, papka):
        p = self.run(['bash', os.path.join(self.here, 'astra', 'astra-napravlenie.sh'), '0', vopros, papka], env=dict(os.environ, ASTRA_EFFORT='high'),
                     capture_output=True, text=True, timeout=2400)
        try:
            with open(os.path.join(papka, 'otvet.md'), encoding='utf-8') as f:
                otv = f.read()
        except OSError:
            otv = ''
        return p.returncode, otv, ((p.stdout or '') + (p.stderr or '')).strip()[-300:]

    def hod(self, stroka):
        with open(HOD, 'a', encoding='utf-8') as f:
            f.write(stroka + '\n')

    def direktoru(self, stroka):
        import puls
        return puls.stroka_direktoru(stroka, shapka='[авто-Астра] ', run=self.run)

    def vladelcu(self, stroka, chat, bez_zvuka):
        import vladelcu
        return vladelcu.soobshchit('router', stroka, run=self.run, chat=chat, tiho=bez_zvuka)

    def dobavit(self, napr, tekst):
        import puls
        sh = f'cd {PROEKT_ROUTER} && python3 tools/direktor/ochered_rabochih.py dobavit {int(napr)} --kto astra --prior 2 --tekst {shlex.quote(tekst)}'
        p = self.run(puls.komanda('router', sh), capture_output=True, text=True, timeout=120)
        return (p.stdout or '').strip().splitlines()[-1:][0] if p.returncode == 0 and (p.stdout or '').strip() else f'не добавлена: код {p.returncode} {(p.stderr or "").strip()[-120:]}'


# --- один запуск --------------------------------------------------------------------------------------------------------------------------------

def progon(do, porogi, d, okr, suho=False):
    """Один часовой запуск. → dict(chisla, srab, nd, vyvod=[строки], vopros, zvali, zadachi)."""
    s = d.sbor(do)
    progony = okr.progony()
    ch = schitat(s, progony, okr, do)
    srab, nd = proverit(ch, porogi)
    kogda = datetime.fromtimestamp(do, LONDON)
    c0 = ch['chasy'][0]
    kratko = (f'простой {_n(c0["prostoj_min"])}/{_n(c0["prostoj_sr"])} %, принято {_n(ch["prinyato_3"])} · влито {_n(ch["vlito_3"])} за 3 ч, '
              f'откатов {_n(c0["otkatov"])}, CI красный {_n(ch["ci_min"])} мин, жду cpu1 {_n(ch["zhdut"])}')
    r = dict(chisla=ch, srab=srab, nd=nd, vyvod=[], vopros=None, zvali=False, zadachi=[], oshibki_sbora=s.get('oshibki') or [])
    r['vyvod'].append(f'авто-Астра {kogda.strftime("%d.%m %H:%M")}{" (проба)" if suho else ""}: ' + (('СРАБОТАЛО: ' + '; '.join(k for k, _ in srab)) if srab else 'пороги не сработали') + ' · ' + kratko)
    if nd:
        r['vyvod'].append('нет данных: ' + '; '.join(nd))
    if kogda.hour in porogi['sverka_chasy']:
        sv = f'сверка {kogda.strftime("%H:%M")}: сегодня принято {_n(ch["segodnya_prinyato"])} задач с SHA, влито с зелёным CI gate {_n(ch["segodnya_vlito"])}'
        r['vyvod'].append(sv)
        if not suho:
            ok = d.direktoru(sv)
            if ok:
                r['vyvod'].append(f'❗ сверка директору не ушла: {ok}')
    if not srab:
        return r
    r['vopros'] = otchet(ch, srab, nd, s)
    posl = d.sostoyanie().get('poslednij')
    if isinstance(posl, (int, float)) and do - posl < porogi['ne_chashche_ch'] * CHAS:
        r['vyvod'].append(f'Астру не зову: звали в {vremya(posl)}, не чаще раза в {porogi["ne_chashche_ch"]} ч')
        return r
    if suho:
        r['vyvod'].append('проба: Астру позвал бы сейчас (отчёт ниже), ничего не пишу и не шлю')
        return r
    ok, stroka = d.ostatok_gpt()
    if not ok:
        r['vyvod'].append(f'Астру не зову: потолок GPT — {stroka[0][:200]}')
        return r
    papka = d.papka(do)
    vopros = os.path.join(papka, 'otchet.md')
    with open(vopros, 'w', encoding='utf-8') as f:
        f.write(r['vopros'])
    d.zapomnit(dict(poslednij=do, papka=papka, srab=[k for k, _ in srab]))
    rc, otv, hvost = d.astra(vopros, os.path.join(papka, 'astra'))
    r['zvali'] = True
    hh = kogda.strftime('%H:%M')
    pervaya = next((x.strip(' #|*') for x in otv.splitlines() if x.strip(' #|*-')), '')[:150]
    if not otv.strip():
        r['vyvod'].append(f'❗ ответа Астры нет (код {rc}): {hvost[-200:]}')
        d.hod(f'[{hh}] авто-Астра → сработало: {"; ".join(k for k, _ in srab)}; Астра НЕ ответила (код {rc}), отчёт {vopros}')
        ok = d.direktoru(f'сработали пороги ({"; ".join(t for _, t in srab)[:300]}), Астра не ответила (код {rc}); отчёт {vopros}')
        if ok:
            r['vyvod'].append(f'❗ строка директору не ушла: {ok}')
        return r
    for n, t in zadachi_iz_otveta(otv, porogi['zadach_max']):
        r['zadachi'].append(d.dobavit(n, f'[авто-Астра {kogda.strftime("%d.%m %H:%M")}] {t}'))
    otvet = os.path.join(papka, 'astra', 'otvet.md')
    d.hod(f'[{hh}] авто-Астра → ведущим: сработало {"; ".join(t for _, t in srab)[:400]} · ответ Астры {otvet}: {pervaya} · задач в очередь {len(r["zadachi"])}')
    ok = d.direktoru(f'сработали пороги: {"; ".join(t for _, t in srab)[:400]}. Ответ Астры {otvet}; задач в очередь {len(r["zadachi"])}')
    if ok:
        r['vyvod'].append(f'❗ строка директору не ушла: {ok}')
    ok = d.vladelcu(f'🧭 Авто-Астра {hh}: {"; ".join(t for _, t in srab)[:300]}. Астра решила, ведущие делают; задач добавлено {len(r["zadachi"])}.',
                    s.get('chat'), tiho(do, porogi)) if s.get('chat') else 'адрес группы не прочитан'
    if ok:
        r['vyvod'].append(f'❗ строка владельцу не ушла: {ok}')
    r['vyvod'].append(f'Астра ответила: {otvet}; задач в очередь: {len(r["zadachi"])}')
    return r


def main(argv=None, d=None, okr=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['sbor']:
        ap = argparse.ArgumentParser(prog='avto_astra.py sbor')
        ap.add_argument('--do', type=int, default=None)
        ap.add_argument('--db', default=os.environ.get('OCHERED_DB') or DB)
        a = ap.parse_args(argv[1:])
        print(json.dumps(sobrat(a.do or int(time.time()), db=a.db), ensure_ascii=False))
        return 0
    ap = argparse.ArgumentParser(description='авто-Астра по порогам (Z3963)')
    ap.add_argument('--suho', action='store_true')
    ap.add_argument('--do', type=int, default=None)
    ap.add_argument('--porogi', default=None)
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    try:
        porogi = prochitat_porogi(a.porogi)
    except (OSError, ValueError) as e:
        print(f'❗ авто-Астра: файл порогов не прочитан — {e}')
        return 2
    d = d or Boevye()
    okr = okr or Okr()
    do = a.do or int(time.time())
    try:
        r = progon(do, porogi, d, okr, suho=a.suho)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
        print(f'❗ авто-Астра: сбор не удался — {str(e)[:300]}')
        return 1
    if a.json:
        print(json.dumps({k: v for k, v in r.items()}, ensure_ascii=False, default=str))
        return 0
    print('\n'.join(r['vyvod']))
    if a.suho and r['vopros']:
        print('\n--- отчёт Астре (как ушёл бы) ---\n' + r['vopros'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
