"""Z180-n33ф2 ч.4(г) (c7): наполнитель очереди рабочих из ПЛАНОВ направлений.

Зачем: очередь `ochered_rabochih` пуста — выдавать нечего. Ведущие пополняют вручную; этот скрипт берёт ГОТОВЫЕ пункты из планов и кладёт их в очередь направления.
Задач не придумывает (правило владельца): кандидат = пункт, который уже записан в плане и у которого есть путь к брифу.

Источники (каждый — функция-«читалка», возвращающая кандидатов {z, napr, sut, brief_raw, prior, srok, istochnik, zakryta}):
  1. реестр задач `zadachi.tsv` (путь — ZADACHI из obhod_rabochie; поля: 1 Z, 2 раздел, 3 суть, 4 %, 5 статус/кто, 6 TG, 7 папка/бриф, 9 направление);
  2. дороги `T-20261229-z290/dorogi-0530.tsv` (Z290, направление 7): дорога не зелёная и у неё названа своя Z в «что изменилось»/«чего нет»;
  3. планы Z152 и Z149 (`T-20261230-z152/plan.md`, `T-20261230-z149/plan.md`, таблица «Шаг»): шаг = `Z152-s2а`, направление — по реестру;
  4. `plan-zadach.md`: пункт «П…» с номером Z и `бриф <путь>`, не снятый и не 100 %.

Отбор (всё остальное отсекается с причиной): закрыто/принято · уже ВЗЯТО окном (ХОД за 6 ч: «ВЗЯЛ/ВЫДАЧА … Zнн») · нет пути брифа (или файла нет) · дубль (Z уже в очереди) ·
требует владельца / платного / выкладки на прод / секретов · строка не лезет в 300 знаков · направление неизвестно.

Режим по умолчанию — СУХО: печатает таблицу «что положил бы» и «что отсёк и почему». `--zapisat` кладёт через `ochered_rabochih.dobavit` (на router или при OCHERED_DB),
с других машин — только через ssh-CLI `ochered-rabochih dobavit …`. `--napr N` — одно направление, `--po N` — не больше N на направление (по умолчанию 5), `--kto c7`.
Коды: 0 — готово, 2 — неверные параметры, 4 — ошибка очереди, 6 — очередь недоступна."""
import csv
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
from zoneinfo import ZoneInfo

_Д = os.path.dirname(os.path.abspath(__file__))
if _Д not in sys.path:
    sys.path.insert(0, _Д)
import ochered_rabochih as Q  # noqa: E402

LOGS = os.path.expanduser('~/remlab-logs')
PROEKT = os.path.expanduser('~/igor/remlab')
BANK = PROEKT + '/.memory_bank'
HOD = LOGS + '/T-20261225-proverka/hod.txt'
HOD_CHASOV = 6
MAKS = 300
ROUTER = 'common@192.168.0.195'
CLI = '/home/common/.local/bin/ochered-rabochih'
PLANY = (('Z152', 'T-20261230-z152/plan.md'), ('Z149', 'T-20261230-z149/plan.md'))
DOROGI = ('Z290', 'T-20261229-z290/dorogi-0530.tsv', 'T-20261229-z290/dorogi-itog-0530.md', '7')
PLAN_ZADACH = BANK + '/plan-zadach.md'
BRIEF_IMENA = ('brief*.md', 'plan.md', 'plan-*.md', 'zadacha.md', 'brief*.txt', 'm-*.txt')

RE_Z = re.compile(r'Z\d+[\w-]*')
RE_ZAKRYTA = re.compile(r'(?i)принят|закрыт|PASS\b|сдан|снят[аоы]?\b|отмен|выполнен|готов[аоы]?\b|сделан')
# требует владельца / платного / выкладки на прод / секретов — такое в очередь рабочим автоматом не кладём
RE_NELZYA = re.compile(r'(?i)(?:ответ|слов|решени|согласован)\w*\s+(?:владельц|директор)|если\s+владел|владелец\s+(?:скаж|решит|подтверд|согласу|одобр|назначит)|по\s+ответу|кнопк\w*\s+владельц|'
                       r'только\s+(?:по\s+слов|словом|по\s+ответу)|❓|\bTG ?\d|платн|долл\.?|\$|деплой|выкладк|на\s+прод|на\s+проде|прод[ау]\b|рубильник|sudo|миграц|секрет|токен|api-?ключ|ждёт владельца|закрывает\s+владелец|вопрос\w* владельц|макет\w*\s+владельц')
RE_SROK = re.compile(r'(?:\bк|\bдо)\s*(\d{1,2}:\d{2})')


LONDON = ZoneInfo('Europe/London')
RE_ZAG = re.compile(r'\s*\[?(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+(\d{1,2})\.(\d{1,2})\s+)?(\d{1,2}):(\d{2})\]?\s*(.*)')
# автор строки — имя окна (a5, c7, r13, a5w1, d1n56), можно «ХОД a10», «№5 r12», «[a5w1]»; директор — тоже автор
RE_AVTOR = re.compile(r'(?:ХОД\s+)?(?:№\d\s+)?(?:\[?[a-z]\d{1,2}[a-z\d]*\]?|(?:ИИ-)?директор)(?=[\s→:,\]·]|$)')
RE_TRIG_VZYAL = re.compile(r'(?i)ВЗЯЛ[АИ]?|ВЫДАЧА')
RE_TRIG_ZAKR = re.compile(r'(?i)СДАЛ[АИ]?|СДАНО|ЗАКРЫТ[АО]?|\bPASS\b|ПРИНЯТ[АО]?')
_FILL = r'[^\sZ·;—,()]\S{0,24}'
RE_POSLE = re.compile(r'(?:[\s:]+' + _FILL + r'){0,3}?[\s:]+(Z\d+[\w-]*)')
RE_DOROGA_ID = re.compile(r'\b([DK]\d{2})\b')


def london_seychas():
    """Сейчас по Лондону (не по часам машины: router в UTC, ХОД пишут по Лондону; летом разница час)."""
    return datetime.datetime.now(LONDON)


def _nach(teper):
    if teper is None:
        return london_seychas()
    return teper if teper.tzinfo else teper.replace(tzinfo=LONDON)   # наивное время в тестах = Лондон


# ───────── ХОД: что уже взято / закрыто за 6 ч (с датами) ─────────
def hod_zapisi(tekst, teper=None, chasov=HOD_CHASOV):
    """Записи ХОД (заголовок со временем + строки-продолжения), попавшие в последние `chasov` ч. Читаем С КОНЦА файла.
    Строка с датой («Wed 30.12 ЧЧ:ММ») — возраст точный. Без даты («[ЧЧ:ММ]», «ЧЧ:ММ») — пока время идёт назад, возраст копится; первый скачок вперёд >20 мин
    = вчера (стоп); скачок вперёд >12 ч = переход через полночь (возраст копится); скачок вперёд ≤20 мин — запись не по порядку, возраст не меняем.
    Хвост без даты берётся по кругу суток от «сейчас» (дата у него неизвестна — возраст >6 ч отсекает стоп)."""
    now = _nach(teper)
    nm = now.hour * 60 + now.minute
    zapisi = []
    for ln in (tekst or '').splitlines():
        m = RE_ZAG.match(ln)
        if m:
            zapisi.append({'data': (int(m.group(1)), int(m.group(2))) if m.group(1) else None, 'min': int(m.group(3)) * 60 + int(m.group(4)), 'tekst': m.group(5)})
        elif zapisi:
            zapisi[-1]['tekst'] += '\n' + ln
    res, vozr, prev = [], None, None
    lim = chasov * 60
    for z in reversed(zapisi):
        t = z['min']
        if z['data']:
            d, mo = z['data']
            try:
                god = now.year if (mo, d) <= (now.month, now.day) else now.year - 1
                vozr = max(0, int((now - datetime.datetime(god, mo, d, t // 60, t % 60, tzinfo=LONDON)).total_seconds() // 60))
            except ValueError:
                break
        elif vozr is None:
            vozr = (nm - t) % 1440
        else:
            d = prev - t
            if d >= 0:
                vozr += d
            elif -d <= 20:
                pass
            elif -d > 720:
                vozr += d + 1440
            else:
                break
        if vozr > lim:
            break
        prev = t if (prev is None or z['data'] or t <= prev) else prev
        res.append(z['tekst'])
    return res


def hod_stroki(tekst, teper=None, chasov=HOD_CHASOV):
    return hod_zapisi(tekst, teper, chasov)


def hod_z(tekst, teper=None):
    """(vzyatye, zakrytye): Z из записей ХОД за 6 ч. Только если запись начинается с имени окна и Z стоит ПОСЛЕ слова-триггера в той же клаузе
    (клауза — кусок между « · » / «;» / переводом строки), не дальше трёх слов от него, и берётся ПЕРВАЯ Z: «СДАНО … Z1, Z2, Z3» закрывает только Z1.
    ВЗЯЛ/ВЫДАЧА — взято; СДАЛ/СДАНО/ЗАКРЫТ/PASS/ПРИНЯТ — закрыто. «ВЫДАЧА … D06» при Z290 в записи = взята дорога `Z290-D06`."""
    vz, zk = set(), set()
    for rec in hod_zapisi(tekst, teper):
        if not RE_AVTOR.match(rec.strip()):
            continue
        for kl in re.split(r'\s[·;]\s|;\s|\n', rec):
            for rx, mn in ((RE_TRIG_VZYAL, vz), (RE_TRIG_ZAKR, zk)):
                for t in rx.finditer(kl):
                    m = RE_POSLE.match(kl[t.end():])
                    if m:
                        mn.add(m.group(1))
                    elif mn is vz and DOROGI[0] in rec:
                        mn.update(f'{DOROGI[0]}-{x}' for x in RE_DOROGA_ID.findall(kl[t.end():]))
    return vz, zk


def vo_mnozhestve(z, mn):
    """Z совпала или её «родитель» в множестве: взято `Z152` — взяты и шаги плана `Z152-s2` (но не `Z152-n3`, не дороги `Z290-D05`);
    и обратно: идёт `Z180-n36` — задача `Z180` уже в работе."""
    return z in mn or any(z.startswith(m + '-s') for m in mn) or any(m.startswith(z + '-') for m in mn)   # третье: ведут часть задачи (Z180 ← Z180-n36)


# ───────── панели окон: второй источник «кто сейчас ведёт» ─────────
PANELI_LOG = '~/.local/state/remlab/obhod-rabochie.log'
PANELI_STAROST = 20     # минут: блок «[ЧЧ:ММ] обход» старше — панели не считаем свежими
RE_OBHOD = re.compile(r'^\[(\d{1,2}):(\d{2})\] обход')


def paneli_z(tekst, teper=None):
    """→ (множество Z с шапок окон из ПОСЛЕДНЕГО блока obhod-rabochie.log, пометка-дыра или ''). Берём строки окон раздела «ВСЕ окна remlab» и «ЛЕСТНИЦА» («… (Z177) → …»).
    Блок старше PANELI_STAROST мин или не найден — пусто и пометка (открытая дыра, не молчим)."""
    now = _nach(teper)
    ln = (tekst or '').splitlines()
    idx = [i for i, s in enumerate(ln) if RE_OBHOD.match(s)]
    if not idx:
        return set(), 'в obhod-rabochie.log нет блока «[ЧЧ:ММ] обход»'
    koncy = idx[1:] + [len(ln)]
    for i, kon in zip(reversed(idx), reversed(koncy)):     # блок = «[ЧЧ:ММ] обход» + таблицы до следующего «обход»; последний мог быть ещё не дописан (строк окон нет) — тогда предыдущий
        stroki = [s for s in ln[i:kon] if re.search(r'remlab-|рабочие:', s)]
        if not stroki:
            continue
        m = RE_OBHOD.match(ln[i])
        vozr = ((now.hour * 60 + now.minute) - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440
        if vozr > PANELI_STAROST:
            return set(), f'последний обход панелей {vozr} мин назад (> {PANELI_STAROST})'
        return {z for s in stroki for z in RE_Z.findall(s)}, ''
    return set(), 'в obhod-rabochie.log нет блока со строками окон'


def chitat_paneli(teper=None, ssh_run=None):
    """Хвост obhod-rabochie.log: локально (router), иначе ssh на router. → (Z, пометка-дыра)."""
    p = os.path.expanduser(PANELI_LOG)
    try:
        if os.path.exists(p):
            with open(p, encoding='utf-8', errors='replace') as f:
                tekst = ''.join(f.readlines()[-400:])
        else:
            r = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', ROUTER, 'tail -n 400 ' + PANELI_LOG], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            if r.returncode != 0:
                return set(), 'не прочитался (ssh на router)'
            tekst = r.stdout
    except Exception as e:  # noqa: BLE001
        return set(), f'не прочитался: {e}'
    return paneli_z(tekst, teper)


# ───────── брифы ─────────
def najti_brief(raw):
    """Строка пути из реестра/плана → существующий файл брифа или None. Папка — первый из BRIEF_IMENA."""
    raw = (raw or '').strip().strip('`').split(',')[0].strip()
    if not raw or ' ' in raw:
        return None
    var = [os.path.expanduser(raw), os.path.join(LOGS, raw), os.path.join(LOGS, re.sub(r'^(?:~/)?remlab-logs/', '', raw)),
           os.path.join(BANK, raw), os.path.join(PROEKT, raw)]
    import glob
    for p in var:
        if os.path.isfile(p):
            if p.endswith(('.md', '.txt')):    # бриф — текст; код/таблица брифом не считается
                return p
            continue
        if os.path.isdir(p):
            for imya in BRIEF_IMENA:
                nayd = sorted(glob.glob(os.path.join(p, imya)))
                if nayd:
                    return nayd[0]
    return None


def kratko_put(p):
    p = p.replace(os.path.expanduser('~'), '~')
    return p


# ───────── читалки ─────────
def zadachi_puti():
    try:
        import obhod_rabochie as O
        return list(O.ZADACHI)
    except Exception:  # noqa: BLE001 — не импортировался (нет зависимостей): те же два пути
        return ['~/.local/share/remlab/zadachi.tsv', '/home/pakar/.local/share/remlab/zadachi.tsv']


def chitat_reestr(puti=None):
    """zadachi.tsv → список строк-списков (первый существующий файл). Поля с 0: Z, раздел, суть, %, статус, TG, папка, —, направление."""
    for put in (puti or zadachi_puti()):
        try:
            with open(os.path.expanduser(put), encoding='utf-8') as f:
                return [ln.rstrip('\n').split('\t') for ln in f if ln.strip()]
        except OSError:
            continue
    return []


def napr_iz_reestra(reestr):
    return {p[0]: p[8].strip() for p in reestr if len(p) > 8 and p[8].strip().isdigit()}


def kand_reestr(reestr):
    res = []
    for p in reestr:
        if len(p) < 7 or not RE_Z.fullmatch(p[0]):
            continue
        pct = p[3].strip()
        sut = (p[1] + ': ' + p[2]).strip(': ')
        stat = p[4]
        res.append({'z': p[0], 'napr': p[8].strip() if len(p) > 8 and p[8].strip().isdigit() else '', 'sut': sut, 'brief_raw': p[6], 'prior': 3 if pct.isdigit() and int(pct) >= 50 else 5,
                    'srok': '', 'svezhest': True, 'istochnik': 'zadachi.tsv', 'zakryta': (pct.isdigit() and int(pct) >= 100) or bool(RE_ZAKRYTA.search(stat)), 'tekst_otbora': sut + ' ' + stat})
    return res


def kand_dorogi(spec=None):
    """Дороги Z290: не зелёная (не «зелёная», не N/A) и в «изменилось»/«чего нет» названа своя Z (не Z290) → кандидат `Z290-D05`; без своей Z — отсечена в читалке."""
    z0, tsv, itog, napr = spec or DOROGI
    res, bez_z = [], []
    try:
        with open(os.path.join(LOGS, tsv), encoding='utf-8') as f:
            rows = list(csv.DictReader(f, delimiter='\t'))
    except OSError:
        return res, bez_z
    try:
        with open(os.path.join(LOGS, itog), encoding='utf-8') as f:
            vorota = '' if RE_PRINYAT.search(f.read()) else VOROTA_PLAN.replace('план', 'свод дорог', 1)
    except OSError:
        vorota = VOROTA_PLAN.replace('план', 'свод дорог', 1)
    for r in rows:
        st = (r.get('status_05_30') or '').strip()
        if not st or st.lower().startswith('зелён') or 'N/A' in st or 'НЕ удалять' in st:
            continue
        zs = [x for x in RE_Z.findall((r.get('izmenilos_s_21_40') or '') + ' ' + (r.get('chego_net') or '')) if not x.startswith(z0)]
        sut = f'дорога {r.get("id")} «{r.get("doroga")}» — {st}'
        if not zs:
            bez_z.append((f'{z0}-{r.get("id")}', 'дорога не зелёная, но своей Z в таблице нет'))
            continue
        res.append({'z': f'{z0}-{r.get("id")}', 'napr': napr, 'sut': sut, 'brief_raw': os.path.join(LOGS, itog), 'prior': 4, 'srok': '', 'istochnik': 'dorogi-0530', 'zakryta': False, 'vorota': vorota, 'tekst_otbora': sut})
    return res, bez_z


RE_PRINYAT = re.compile(r'(?i)принят\w*\s+директор\w*|директор\w*\s+принял\w*|код\s+разрешён|код\s+разрешен|разрешён\w*\s+(?:на\s+)?код|разрешен\w*\s+(?:на\s+)?код')
VOROTA_PLAN = 'план не принят директором (нет пометки «принят директором»/«код разрешён» в плане или реестре)'


def kand_plan(z0, put, napr, prinyat_reestr=False):
    """План Z0 (`plan.md`): строки таблицы «| № | Шаг | Проверка | Оценка |» → `Z0-s<№>`; приоритет первых двух шагов выше.
    ВОРОТА (правило владельца «план или код», r14 ❗1): шаг чужого плана берётся, только если в плане или в строке реестра есть пометка «принят директором»/«код разрешён»."""
    res = []
    p = os.path.join(LOGS, put)
    try:
        tekst = open(p, encoding='utf-8').read()
    except OSError:
        return res
    vorota = '' if (prinyat_reestr or RE_PRINYAT.search(tekst)) else VOROTA_PLAN
    v_tabl = False
    k = 0
    for ln in tekst.splitlines():
        if re.match(r'\|\s*№\s*\|\s*Шаг', ln):
            v_tabl = True
            continue
        if v_tabl and ln.startswith('|---'):
            continue
        if v_tabl and ln.startswith('|'):
            c = [x.strip() for x in ln.strip().strip('|').split('|')]
            if len(c) >= 2 and re.fullmatch(r'\d+[а-яa-z]?', c[0]):
                sut = re.sub(r'[`*]', '', c[1])
                prov = re.sub(r'[`*]', '', c[2]) if len(c) > 2 else ''
                res.append({'z': f'{z0}-s{c[0]}', 'napr': napr, 'sut': sut, 'brief_raw': p, 'prior': 3 if k < 2 else 5, 'srok': (RE_SROK.search(sut) or [None, ''])[1],
                            'istochnik': f'plan {z0}', 'zakryta': False, 'vorota': vorota,
                            # проверка шага («показать владельцу…») не повод отсекать, но «макет согласован» — ворота владельца
                            'tekst_otbora': sut + (' макет владельцу' if re.search(r'(?i)макет\w*\s+согласован', prov) else '')})
                k += 1
        elif v_tabl:
            v_tabl = False
    return res


def kand_plan_zadach(put=None):
    """`plan-zadach.md`: пункт «П… · … — … бриф `путь`» с Z, не снятый и не 100 %."""
    res = []
    try:
        tekst = open(put or PLAN_ZADACH, encoding='utf-8').read()
    except OSError:
        return res
    for ln in tekst.splitlines():
        m = re.match(r'\W*(П[\d.]+)\b', ln)
        if not m or re.search(r'СНЯТА|100\s*%', ln):
            continue
        zs, bm = RE_Z.findall(ln), re.search(r'бриф\s+`([^`]+)`', ln)
        if not zs or not bm:
            continue
        res.append({'z': zs[0], 'napr': '', 'sut': re.sub(r'[`*]', '', ln)[:160], 'brief_raw': bm.group(1), 'prior': 5, 'srok': '', 'istochnik': 'plan-zadach.md', 'zakryta': bool(RE_ZAKRYTA.search(ln)), 'tekst_otbora': ln})
    return res


# ───────── отбор ─────────
def stroka(k, brief):
    """«<Z> · <суть одной строкой> · бриф: <путь>» ≤ MAKS знаков, без переводов строки; не лезет даже с обрезкой сути — None."""
    put = kratko_put(brief)
    sut = re.sub(r'\s+', ' ', k['sut']).strip()
    nach, konec = f'{k["z"]} · ', f' · бриф: {put}'
    mesto = MAKS - len(nach) - len(konec)
    if mesto < 20:
        return None
    sut = re.split(r'(?<=[.!?])\s+(?=[А-ЯЁA-Z«(])', sut, maxsplit=1)[0]      # одно предложение: второй пункт/«Плюс …» не склеиваем
    if len(sut) > mesto:
        obr = sut[:mesto - 1]
        gr = max(obr.rfind(' '), obr.rfind(', '), obr.rfind('; '))              # по границе слова, не посреди слова и не посреди скобки
        sut = obr[:gr if gr >= 20 else len(obr)].rstrip(' ,;:—-(') + '…'
        if sut.count('(') > sut.count(')'):
            sut = sut[:sut.rfind('(')].rstrip(' ,;:—-') + '…'
    return nach + sut + konec


STAROST_SUT = 3     # реестр zadachi.tsv давно не обновлялся: задача, чей бриф не менялся дольше этого, считается неподтверждённой


def otobrat(kand, zhivye=None, vzyatye=frozenset(), zakrytye=frozenset(), napr_reestr=None, napr_filtr=None, po=5, teper_ts=None, paneli=frozenset(), snyatye=frozenset()):
    """→ (polozhit [kand + 'tekst'], otsecheno [(z, источник, причина)]). Порядок причин: закрыта → взята окном (ХОД) → у окна на панели → закрыта в ХОД → направление → ворота плана → нет брифа → устарел бриф → требует владельца → длина → дубль → лимит."""
    pol, ots, schet = [], [], {}
    import time
    teper_ts = time.time() if teper_ts is None else teper_ts
    vid = set()
    for k in kand:
        z, ist = k['z'], k['istochnik']
        if z in vid:
            ots.append((z, ist, 'повтор в источниках'))
            continue
        vid.add(z)
        nap = k['napr'] or (napr_reestr or {}).get(z) or (napr_reestr or {}).get(z.split('-')[0]) or ''
        if k.get('zakryta'):
            ots.append((z, ist, 'уже закрыта/принята/снята'))
        elif vo_mnozhestve(z, vzyatye):
            ots.append((z, ist, 'уже ВЗЯТА окном (ХОД за 6 ч)'))
        elif vo_mnozhestve(z, paneli):
            ots.append((z, ist, 'у окна на панели (obhod-rabochie.log)'))
        elif vo_mnozhestve(z, zakrytye):
            ots.append((z, ist, 'в ХОД за 6 ч сдана/закрыта'))
        elif not nap or not nap.isdigit() or int(nap) not in Q.NAPR:
            ots.append((z, ist, 'направление неизвестно'))
        elif napr_filtr and str(napr_filtr) != nap:
            continue
        elif k.get('vorota'):
            ots.append((z, ist, k['vorota']))
        else:
            brief = najti_brief(k['brief_raw'])
            if not brief:
                ots.append((z, ist, 'нет пути брифа (или файла нет)'))
            elif k.get('svezhest') and teper_ts - os.path.getmtime(brief) > STAROST_SUT * 86400:
                ots.append((z, ist, f'устарела: бриф не менялся больше {STAROST_SUT} сут, реестр не обновлялся'))
            elif RE_NELZYA.search(k.get('tekst_otbora') or k['sut']):
                ots.append((z, ist, 'требует владельца/платного/выкладки'))
            else:
                t = stroka(k, brief)
                if not t:
                    ots.append((z, ist, 'путь брифа не лезет в 300 знаков'))
                elif z in snyatye:
                    ots.append((z, ist, 'дубль, снята (snyata) — повторно не кладу'))
                elif zhivye is not None and z in zhivye:
                    ots.append((z, ist, 'дубль: Z уже в очереди'))
                elif schet.get(nap, 0) >= po:
                    ots.append((z, ist, f'сверх лимита {po} на направление'))
                else:
                    schet[nap] = schet.get(nap, 0) + 1
                    pol.append(dict(k, napr=nap, tekst=t, brief=brief))
    pol.sort(key=lambda x: (int(x['napr']), x['prior']))
    return pol, ots


def vse_kandidaty(reestr=None):
    reestr = chitat_reestr() if reestr is None else reestr
    kand = kand_reestr(reestr)
    nr = napr_iz_reestra(reestr)
    dor, bez_z = kand_dorogi()
    kand += dor
    for z0, put in PLANY:
        pr = any(p[0] == z0 and RE_PRINYAT.search(' '.join(p[2:5])) for p in reestr if len(p) > 4)
        kand += kand_plan(z0, put, nr.get(z0, ''), prinyat_reestr=pr)
    kand += kand_plan_zadach()
    return kand, nr, bez_z


# ───────── очередь ─────────
def ssh(args, vyvod=None):
    """Команда очереди на router через ssh-CLI. → (rc, stdout)."""
    kom = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', ROUTER, shlex.join([CLI] + list(args))]
    r = subprocess.run(kom, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout


def _z_ochered(ssh_run=None, snyatye_tolko=False):
    """Z из очереди. Снятые (snyata) `spisok` по умолчанию не показывает, а `dobavit` той же Z после снятия пишет новую запись — поэтому их читаем отдельно:
    локально `spisok(c, snyatye=True)`, по ssh — второй вызов `spisok --sost snyata --json`. None — очередь недоступна (дубли не проверены)."""
    try:
        if Q.dostupna():
            c = Q.otkryt()
            return {r['z'] for r in (Q.spisok(c, sost=Q.SNYATA) if snyatye_tolko else Q.spisok(c, snyatye=True))}
        zs = set()
        for args in ((['spisok', '--sost', 'snyata', '--json'],) if snyatye_tolko else (['spisok', '--json'], ['spisok', '--sost', 'snyata', '--json'])):
            rc, out = (ssh_run or ssh)(args)
            if rc != 0:
                return None
            zs |= {r['z'] for r in json.loads(out)}
        return zs
    except Exception:  # noqa: BLE001
        return None


def zhivye_z(ssh_run=None):
    """Множество Z, уже лежащих в очереди в ЛЮБОМ состоянии, в т.ч. снятых; None — очередь недоступна (дубли не проверены)."""
    return _z_ochered(ssh_run)


def snyatye_z(ssh_run=None):
    """Множество снятых Z (sost=snyata); None — очередь недоступна."""
    return _z_ochered(ssh_run, snyatye_tolko=True)


def zapisat(pol, kto='c7', ssh_run=None):
    """Кладёт `pol` в очередь: локально (router/OCHERED_DB) через Q.dobavit, иначе ssh-CLI. → (записано [z], ошибки [(z, текст)])."""
    ok, bad = [], []
    kto = Q.kto_norm(kto)
    lokalno = Q.dostupna()
    c = Q.otkryt() if lokalno else None
    for k in pol:
        try:
            if lokalno:
                Q.dobavit(c, k['z'], int(k['napr']), kto=kto, prioritet=k['prior'], srok=k['srok'], tekst=k['tekst'])
            else:
                a = ['dobavit', k['z'], str(k['napr']), '--kto', kto, '--prior', str(k['prior']), '--tekst', k['tekst']]
                if k['srok']:
                    a += ['--srok', k['srok']]
                rc, out = (ssh_run or ssh)(a)
                if rc != 0:
                    raise Q.OcheredError(out.strip() or f'rc={rc}')
            ok.append(k['z'])
        except Q.OcheredError as e:
            bad.append((k['z'], str(e)))
    return ok, bad


def tablica(pol, ots, bez_z=()):
    s = [f'ПОЛОЖИЛ БЫ: {len(pol)}']
    for k in pol:
        s.append(f'  напр {k["napr"]} · приор {k["prior"]} · срок {k["srok"] or "—"} · {k["istochnik"]} · {k["tekst"]}')
    s.append(f'ОТСЕЧЕНО: {len(ots) + len(bez_z)}')
    for z, ist, pr in list(ots) + [(z, 'dorogi-0530', pr) for z, pr in bez_z]:
        s.append(f'  {z} ({ist}) — {pr}')
    return '\n'.join(s)


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if '-h' in a or '--help' in a:
        print('napolnit_ochered [--napr N] [--po N] [--kto c7] [--zapisat] [--json]  (по умолчанию — СУХО: печатает, что положил бы)')
        return 0
    napr = Q._arg(a, '--napr')
    kto = Q._arg(a, '--kto', 'c7')
    try:
        po = int(Q._arg(a, '--po', '5'))
        if napr is not None and int(napr) not in Q.NAPR:
            raise ValueError
    except ValueError:
        print('неверные параметры: --napr 1..7, --po число')
        return 2
    kand, nr, bez_z = vse_kandidaty()
    try:
        hod = open(HOD, encoding='utf-8', errors='replace').read()
    except OSError:
        hod = ''
    vz, zk = hod_z(hod)
    pan, dyra = chitat_paneli()
    zhiv = zhivye_z()
    snyat = snyatye_z() if zhiv is not None else None
    if zhiv is not None and snyat is None:
        zhiv = None                                   # снятые не прочитались — дубли проверены не полностью: как «очередь недоступна»
    pol, ots = otobrat(kand, zhivye=zhiv, vzyatye=vz, zakrytye=zk, napr_reestr=nr, napr_filtr=napr, po=po, paneli=pan, snyatye=snyat or frozenset())
    if '--json' in a:
        print(json.dumps({'polozhit': pol, 'otsecheno': ots, 'paneli_dyra': dyra}, ensure_ascii=False))
    else:
        if zhiv is None:
            print('❗ очередь недоступна — дубли НЕ проверены')
        if dyra:
            print(f'❗ панели окон не учтены ({dyra}) — «кто сейчас ведёт» только по ХОД за 6 ч')
        print(tablica(pol, ots, bez_z))
    if '--zapisat' in a:
        if zhiv is None:
            print('❗ --zapisat отказ: без списка очереди дубли не проверить')
            return 6
        ok, bad = zapisat(pol, kto=kto)
        print(f'ЗАПИСАНО: {len(ok)} ({", ".join(ok) or "—"})' + (f' · ОШИБКИ: {bad}' if bad else ''))
        return 4 if bad else 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
