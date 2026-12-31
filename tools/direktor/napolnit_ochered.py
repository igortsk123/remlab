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
Коды: 0 — готово, 2 — неверные параметры, 4 — ошибка очереди, 6 — очередь недоступна.

Z180-ochered-s55 (c6): РЕЕСТР ПОРУЧЕНИЙ — слово владельца → план → шаги → очередь не теряется. Поручение (Z0) регистрирует ведущий: `--poruchenie Z0 --napr N [--plan путь] [--tg …]`
(путь — от remlab-logs, файл должен существовать; план можно привязать позже той же командой), закрывает `--zakryt-poruchenie Z0`, директор смотрит таблицу `--poruchenia`.
Привязанный план сам попадает в `plany()` — его шаги `Z0-s<№>` идут в очередь как у планов из napolnenie-plany.tsv. Каждое открытое поручение имеет план либо ПРОСРОЧКУ:
без плана ≥ PLAN_SROK_MIN мин — ведущему и директору (раз в 4 ч); план исчерпан (все шаги в очереди или закрыты), а поручение не закрыто — ведущему и директору (раз в 12 ч)."""
import csv
import datetime
import fcntl
import json
import os
import re
import shlex
import subprocess
import time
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
PREF_NE_GOTOV = 'пункт не готов: нет '
STATE = os.path.expanduser('~/.local/state/remlab/napolnenie.json')      # состояние контроля (Z180-f3); в crontab router ничего не пишем
PLANY_TSV = LOGS + '/napolnenie-plany.tsv'                               # планы ведущих сверх PLANY: «Z0<TAB>путь от remlab-logs<TAB>направление (можно пусто — из реестра)»
PUSTO_VED_MIN, PUSTO_DIR_MIN, POVTOR_MIN, SUTKI = 10, 20, 30, 86400
# Z180-ochered-s55: реестр поручений владельца — «Z0<TAB>напр<TAB>создано UTC 2026-12-31T18:20Z<TAB>план (от remlab-logs, можно пусто)<TAB>TG/источник<TAB>zakryto (можно пусто)»
PORUCHENIYA_IMYA = 'napolnenie-poruchenia.tsv'
PLAN_SROK_MIN = 60                  # срок на план поручения: дольше без плана — просрочка
PLAN_POVTOR_S, ISCH_POVTOR_S = 4 * 3600, 12 * 3600
SOST_PORUCHENIYA = {'bez_plana': 'нет плана', 'plan_ne_najden': 'план не найден', 'bez_shagov': 'в плане нет шагов', 'v_rabote': 'в работе', 'ischerpan': 'план исчерпан (шаги в очереди)', 'vypolnen': 'все шаги закрыты'}
# Z180-ochered-s6: запас готовых шагов у ведущего. Готовых в очереди направления < числа его рабочих окон = дефицит: ≥10 мин — служебное поручение ведущему «разметь N шагов»
# (одно на направление, обновляется при смене N или раз в 30 мин, не плодится), ≥15 мин — одна строка директору с причиной; план-поручение без шагов ≥30 мин — просрочка.
DEF_VED_MIN, DEF_DIR_MIN, BEZ_SHAGOV_MIN, PO_BEZ_OKON = 5, 15, 30, 5      # PO_BEZ_OKON — прежний лимит --po 5, пока число окон неизвестно
DEF_ZAM_MIN, CELEVOJ_K = 30, 1      # Z2371: +30 мин — срочно директору (сессия ведущего, замещающий); класть до нормы (Астра §2), множитель 1
DEF_UROVNI = (0, 5, 15, 30)      # лестница, мин (= 0, DEF_VED_MIN, DEF_DIR_MIN, DEF_ZAM_MIN); директору кроме +30 — часовая сводка (ключ zsvodka)
GORIZONT_TXT = '3 ч'
RE_GOTOV_TXT = re.compile(r'(?i)(?<![\w])готов\s+к\s+работе(?![\w])')
RE_GOTOV_YACH = re.compile(r'(?i)(?<![\w])(?:готов|✓|✔|да)(?![\w])')
RE_OTRICANIE = re.compile(r'(?i)(?<![\w])(?:не|нет|ещё|еще|пока|почти|будет)(?![\w])')
RE_NET_ZAV = re.compile(r'(?i)^(?:нет|без)(?![\w])')


def pomechen_yach(yach):
    """Ячейка «Готов»: явная отметка — целое слово «готов»/✓/«да» без отрицания; «не готов», «ещё не готов», «готовность 50», «готовится» — не отметка (глаз a16)."""
    return bool(RE_GOTOV_YACH.search(yach or '')) and not RE_OTRICANIE.search(yach or '')


def pomechen_txt(ln):
    """Слова «готов к работе» в строке плана без отрицания перед ними («ещё не готов к работе» — не отметка)."""
    for m in RE_GOTOV_TXT.finditer(ln):
        if not RE_OTRICANIE.search(ln[max(0, m.start() - 12):m.start()]):
            return True
    return False
RE_PRIOR = re.compile(r'(?i)(?<![\w])п\s*([1-9])(?![\w])')
RE_STATUS = re.compile(r'(?im)^\s*(?:status|статус)\s*:\s*[`"]?([^\s`"]+)')
RE_DEP = re.compile(r'(?i)\b(?:Z\d+[\w-]*|s\d+[а-яa-z]?)\b')
NET_YACH = frozenset({'', '—', '-', '–', 'нет', 'без'})
# обязательные поля «готового» пункта (Astra high 30.12): одной отметки «готов» мало. (поле, как назвать в сообщении ведущему, метка в строке плана без столбца)
POLYA = (('rezultat', 'результат', re.compile(r'(?i)результат\w*\s*[:—-]')), ('kriterij', 'критерий приёмки', re.compile(r'(?i)(?:критери\w*|проверк\w*)(?:\s+приём\w*)?\s*[:—-]')),
         ('zavisit', 'зависимости', re.compile(r'(?i)зависим\w*\s*[:—-]')), ('fajly', 'область правок (файлы)', re.compile(r'(?i)(?:файл\w*|област\w*(?:\s+правок)?)\s*[:—-]')))


def plan_utverzhden(tekst, prinyat_reestr=False):
    """План утверждён: пометка директора (в плане или реестре) ИЛИ статус в шапке не draft/черновик. Нет ни того ни другого — не утверждён."""
    if prinyat_reestr or RE_PRINYAT.search(tekst):
        return True
    m = RE_STATUS.search(tekst)
    return bool(m) and m.group(1).lower() not in ('draft', 'черновик')


def _kolonki(ln):
    """Строка-шапка → {поле: индекс столбца}: gotov, rezultat, zavisit, fajly, prov («Проверка»/«Критерий»)."""
    d = {}
    for i, nm in enumerate(x.strip().lower() for x in ln.strip().strip('|').split('|')):
        for pole, pref in (('prov', 'проверка'), ('prov', 'критерий'), ('gotov', 'готов'), ('rezultat', 'результат'), ('zavisit', 'зависим'), ('zavisit', 'зависит'), ('fajly', 'файл'), ('fajly', 'област')):
            if nm.startswith(pref) and pole not in d:
                d[pole] = i
    return d


def _yach(c, kol, pole):
    i = kol.get(pole)
    return re.sub(r'[`*]', '', c[i]).strip() if i is not None and i < len(c) else ''


def shagi_tablicy(tekst):
    """Строки таблицы «| № | Шаг | …» плана → (ячейки, {поле: индекс столбца}, сама строка). Один разбор для наполнителя и для `--proverit`."""
    v_tabl, kol = False, {}
    for ln in tekst.splitlines():
        if re.match(r'\|\s*№\s*\|\s*Шаг', ln):
            v_tabl, kol = True, _kolonki(ln)
            continue
        if v_tabl and ln.startswith('|---'):
            continue
        if v_tabl and ln.startswith('|'):
            c = [x.strip() for x in ln.strip().strip('|').split('|')]
            if len(c) >= 2 and re.fullmatch(r'\d+[а-яa-z]?', c[0]):
                yield c, kol, ln
        elif v_tabl:
            v_tabl = False


def proverit_plan(put):
    """`--proverit <путь>`: по каждому шагу плана — чего не хватает, чтобы наполнитель взял его как «Готов: да» (тот же разбор, что `plan_stroki`). Ничего не пишет.
    → (строки отчёта, код): 0 — годен, 1 — есть недостающее, 2 — файла нет или в нём нет таблицы «| № | Шаг |»."""
    p = put if os.path.isabs(put) or os.path.exists(put) else os.path.join(LOGS, put)
    try:
        tekst = open(os.path.expanduser(p), encoding='utf-8').read()
    except OSError as e:
        return [f'❗ план не прочитан: {e.strerror or e} ({put})'], 2
    shagi = list(shagi_tablicy(tekst))
    if not shagi:
        return ['❗ в файле нет таблицы шагов «| № | Шаг | …» (первая строка шапки — «| № | Шаг |»)'], 2
    utv = plan_utverzhden(tekst)
    nomera = {c[0] for c, _, _ in shagi}
    out, plohih = [], 0
    out.append('план: ' + ('утверждён' if utv else '❗ НЕ утверждён — нет пометки директора («принят директором», «код разрешён») и статус в шапке draft/пустой'))
    for c, kol, ln in shagi:
        sut = re.sub(r'[`*]', '', c[1])
        yach_g = _yach(c, kol, 'gotov')
        netu = []
        if not (pomechen_yach(yach_g) or pomechen_txt(ln)):
            netu.append('отметка «Готов: да»' + ('' if 'gotov' in kol else ' (столбца «Готов» нет)'))
        pole = _gotov_pole('Z0', c, kol, ln, yach_g, utv, re.sub(r'[`*]', '', c[2]) if len(c) > 2 else '')
        netu += pole['netu']
        netu += [f'зависимость s{d.rsplit("-s", 1)[1]}: такого шага в плане нет' for d in pole['zavisit'] if d.startswith('Z0-s') and d.rsplit('-s', 1)[1] not in nomera]
        plohih += bool(netu)
        out.append(f'шаг {c[0]} · {sut[:60]} · ' + ('годен' if not netu else 'не хватает: ' + '; '.join(netu)))
    ok = plohih == 0 and utv
    out.append(f'ИТОГО: {"годен" if ok else "НЕ ГОДЕН"} · шагов {len(shagi)}, с недостающим {plohih}' + ('' if utv else ', план не утверждён'))
    return out, 0 if ok else 1


def kand_plan(z0, put, napr, prinyat_reestr=False):
    """Кандидаты плана Z0 (см. `plan_stroki`)."""
    return plan_stroki(z0, put, napr, prinyat_reestr)[0]


def plan_stroki(z0, put, napr, prinyat_reestr=False):
    """План Z0 (`plan.md`): строки таблицы «| № | Шаг | Проверка | Оценка |[ Готов | Результат | Зависит | Файлы]» → `Z0-s<№>`.
    Без отметки — прежний путь: все шаги, приоритет первых двух выше, ВОРОТА (правило владельца «план или код», r14 ❗1): в плане или в строке реестра пометка «принят директором»/«код разрешён».
    С отметкой ведущего («готов» в столбце «Готов» или слова «готов к работе» в строке) — путь «готов к работе» (Z180-f3, TG 1088):
      план утверждён (пометка директора или status не draft); есть результат, критерий приёмки, зависимости («—»/«нет» = нет), область правок (файлы);
      приоритет `п1`..`п9` в столбце «Готов» (по умолчанию 4); зависимость `s1`/`Z0-s1`/`Z152` ждёт, пока та задача не принята в очереди.
      Не хватает поля — кандидат с `netu`: в очередь не идёт, ведущему «пункт не готов: нет …».
    В плане со столбцом «Готов» шаги без отметки не берутся вовсе. → (кандидаты, {'vsego', 'pomecheno', 'nepomecheno'})."""
    res = []
    st = {'vsego': 0, 'pomecheno': 0, 'nepomecheno': 0}
    p = os.path.join(LOGS, put)
    try:
        tekst = open(p, encoding='utf-8').read()
    except OSError:
        return res, st
    try:
        st['vozrast_min'] = int((time.time() - os.path.getmtime(p)) // 60)      # сколько минут плану-поручению (для «без шагов ≥30 мин — просрочка»)
    except OSError:
        pass
    vorota = '' if (prinyat_reestr or RE_PRINYAT.search(tekst)) else VOROTA_PLAN
    utv = plan_utverzhden(tekst, prinyat_reestr)
    k = 0
    for c, kol, ln in shagi_tablicy(tekst):
        st['vsego'] += 1
        sut = re.sub(r'[`*]', '', c[1])
        prov = re.sub(r'[`*]', '', c[2]) if len(c) > 2 else ''
        yach_g = _yach(c, kol, 'gotov')
        pomech = pomechen_yach(yach_g) or pomechen_txt(ln)
        kand = {'z': f'{z0}-s{c[0]}', 'napr': napr, 'sut': sut, 'brief_raw': p, 'prior': 3 if k < 2 else 5, 'srok': (RE_SROK.search(sut) or [None, ''])[1],
                'istochnik': f'plan {z0}', 'zakryta': False, 'vorota': vorota,
                # проверка шага («показать владельцу…») не повод отсекать, но «макет согласован» — ворота владельца
                'tekst_otbora': sut + (' макет владельцу' if re.search(r'(?i)макет\w*\s+согласован', prov) else '')}
        k += 1
        if 'gotov' in kol and not pomech:
            st['nepomecheno'] += 1
            continue
        if pomech:
            st['pomecheno'] += 1
            kand.update(_gotov_pole(z0, c, kol, ln, yach_g, utv, prov))
        res.append(kand)
    return res, st


def _gotov_pole(z0, c, kol, ln, yach_g, utv, prov):
    """Поля помеченного «готов» пункта: prior, vorota (план не утверждён), netu — каких обязательных полей нет, zavisit — от каких Z ждёт, gotov=True."""
    m = RE_PRIOR.search(yach_g or '') or RE_PRIOR.search(ln)
    d = {'prior': int(m.group(1)) if m else 4, 'gotov': True,
         'vorota': '' if utv else 'отметка «готов» в плане, который не утверждён (status draft/нет, пометки директора нет)'}
    netu, dep = [], []
    for pole, imya, rx in POLYA:
        v = _yach(c, kol, pole) if pole in kol else ''
        if pole == 'kriterij' and not v:
            v = prov.strip() if prov.strip() not in NET_YACH else ''
        vstroke = not v and bool(rx.search(ln))
        if pole == 'zavisit':
            if vstroke or v.lower() in NET_YACH - {""} or bool(RE_NET_ZAV.match(v)):           # «—»/«нет» в ячейке — зависимостей нет (пустая ячейка — поле не заполнено)
                continue
            dep = sorted({(x if x[0] in 'Zz' else f'{z0}-{x.lower()}') for x in RE_DEP.findall(v)}) if v else []
            if not dep:
                netu.append(imya)
            continue
        if not vstroke and v.lower() in NET_YACH:
            netu.append(imya)
    d['netu'], d['zavisit'] = netu, dep
    return d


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


def limit_napr(po, nap):
    """Сколько пунктов можно положить направлению: число (--po N) или словарь {напр: дефицит запаса}; направления нет в словаре (окон не знаем) — прежние PO_BEZ_OKON."""
    if not isinstance(po, dict):
        return po
    return po.get(int(nap), PO_BEZ_OKON) if str(nap).isdigit() else PO_BEZ_OKON


def otobrat(kand, zhivye=None, vzyatye=frozenset(), zakrytye=frozenset(), napr_reestr=None, napr_filtr=None, po=5, teper_ts=None, paneli=frozenset(), snyatye=frozenset(), prinyatye=frozenset()):
    """→ (polozhit [kand + 'tekst'], otsecheno [(z, источник, причина)]). Порядок причин: закрыта → взята окном (ХОД) → у окна на панели → закрыта в ХОД → направление → ворота плана → нет брифа → устарел бриф → требует владельца → длина → дубль → лимит."""
    pol, ots, schet = [], [], {}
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
        elif k.get('netu'):
            ots.append((z, ist, PREF_NE_GOTOV + ', '.join(k['netu'])))
        elif [d for d in k.get('zavisit', ()) if d not in prinyatye]:
            ots.append((z, ist, 'ждёт зависимость: ' + ', '.join(d for d in k['zavisit'] if d not in prinyatye) + ' (не принята)'))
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
                elif schet.get(nap, 0) >= limit_napr(po, nap):
                    ots.append((z, ist, f'сверх лимита {limit_napr(po, nap)} на направление' + (' (готовых в очереди уже не меньше числа окон)' if isinstance(po, dict) and not limit_napr(po, nap) else '')))
                else:
                    schet[nap] = schet.get(nap, 0) + 1
                    pol.append(dict(k, napr=nap, tekst=t, brief=brief))
    pol.sort(key=lambda x: (int(x['napr']), x['prior']))
    return pol, ots


def poruchenia_put():
    return os.path.join(LOGS, PORUCHENIYA_IMYA)


def _utc_v_epoch(t):
    try:
        return datetime.datetime.strptime(t.strip(), '%Y-%m-%dT%H:%MZ').replace(tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        return None


def _utc_iz_epoch(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')


def _razobrat_poruchenie(ln):
    """Строка реестра → dict(z0, napr, sozdano, plan, tg, zakryto) или None (комментарий, битая строка, неверное направление/время — пропуск, остальные строки читаются)."""
    p = [x.strip() for x in ln.rstrip('\n').split('\t')]
    if len(p) < 3 or p[0].startswith('#') or not RE_Z.fullmatch(p[0]) or not p[1].isdigit() or int(p[1]) not in Q.NAPR:
        return None
    t = _utc_v_epoch(p[2])
    if t is None:
        return None
    p += [''] * (6 - len(p))
    return dict(z0=p[0], napr=p[1], sozdano=t, plan=p[3], tg=p[4], zakryto=p[5] == 'zakryto')


def poruchenia(tsv=None):
    """Реестр поручений (Z180-ochered-s55) → [dict(z0, napr, sozdano, plan, tg, zakryto)]; нет файла — []; повтор Z0 — берётся первая строка."""
    res, vidno = [], set()
    try:
        with open(tsv or poruchenia_put(), encoding='utf-8') as f:
            for ln in f:
                d = _razobrat_poruchenie(ln)
                if d and d['z0'] not in vidno:
                    vidno.add(d['z0'])
                    res.append(d)
    except OSError:
        pass
    return res


def _stroka_poruchenia(d):
    return '\t'.join([d['z0'], str(d['napr']), _utc_iz_epoch(d['sozdano']), d['plan'], d['tg'], 'zakryto' if d['zakryto'] else ''])


def _pravit_poruchenia(z0, izmenit, tsv=None):
    """Под замком меняет строку Z0 функцией izmenit(dict) (комментарии и чужие строки — как были; запись — через временный файл). → dict до правки или None (Z0 нет)."""
    put = tsv or poruchenia_put()
    os.makedirs(os.path.dirname(put) or '.', exist_ok=True)
    with open(put + '.lock', 'a') as zamok:
        fcntl.flock(zamok, fcntl.LOCK_EX)
        try:
            with open(put, encoding='utf-8') as f:
                stroki = f.read().split('\n')
        except OSError:
            stroki = []
        for i, ln in enumerate(stroki):
            d = _razobrat_poruchenie(ln)
            if d and d['z0'] == z0:
                novyj = dict(d)
                izmenit(novyj)
                stroki[i] = _stroka_poruchenia(novyj)
                tmp = put + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    f.write('\n'.join(stroki))
                os.replace(tmp, put)
                return d
        return None


def registrirovat(z0, napr, plan='', tg='', teper=None, tsv=None):
    """Регистрация поручения владельца (Z180-ochered-s55) или привязка плана к уже зарегистрированному. → (код, сообщение): 0 — записано, 2 — неверные параметры, 3 — уже есть и менять нечего.
    План — путь от remlab-logs, файл обязан существовать (привязка к несуществующему файлу — ложная). Повтор без плана — код 3; с планом — план заменяется; закрытое поручение не трогаем (код 3)."""
    z0, plan, tg = (z0 or '').strip(), (plan or '').strip(), (tg or '').strip()
    if not RE_Z.fullmatch(z0) or not str(napr).isdigit() or int(napr) not in Q.NAPR:
        return 2, 'неверные параметры: --poruchenie Z<номер> --napr 1..7'
    if any(c in (plan + tg) for c in '\t\n\r') or plan.startswith('/') or '..' in plan.split('/'):
        return 2, 'неверные параметры: --plan — путь от remlab-logs без «..» и табуляций, --tg — без табуляций'
    if plan and not os.path.isfile(os.path.join(LOGS, plan)):
        return 2, f'плана нет: {plan} (путь от remlab-logs) — сперва создай файл плана'
    teper = time.time() if teper is None else teper
    tsv = tsv or poruchenia_put()
    est = next((d for d in poruchenia(tsv) if d['z0'] == z0), None)
    if est is None:
        os.makedirs(os.path.dirname(tsv) or '.', exist_ok=True)
        with open(tsv + '.lock', 'a') as zamok:
            fcntl.flock(zamok, fcntl.LOCK_EX)
            with open(tsv, 'a+', encoding='utf-8') as f:
                f.seek(0, os.SEEK_END)
                if f.tell():
                    f.seek(f.tell() - 1)
                    if f.read(1) != '\n':      # файл правили руками без перевода строки в конце — не склеиваем с предыдущей
                        f.write('\n')
                f.write(_stroka_poruchenia(dict(z0=z0, napr=int(napr), sozdano=teper, plan=plan, tg=tg, zakryto=False)) + '\n')
        return 0, f'поручение {z0} (напр {int(napr)}) записано' + (f', план {plan}' if plan else f' — плана нет: срок {PLAN_SROK_MIN} мин, дальше просрочка')
    if est['zakryto']:
        return 3, f'поручение {z0} закрыто — не меняю'
    if not plan:
        return 3, f'поручение {z0} уже зарегистрировано (напр {est["napr"]}, ' + (f'план {est["plan"]}' if est['plan'] else 'плана нет') + ') — чтобы привязать план, дай --plan'
    _pravit_poruchenia(z0, lambda d: d.update(plan=plan, tg=tg or d['tg']), tsv)
    return 0, f'поручение {z0}: план {plan} привязан'


def zakryt_poruchenie(z0, tsv=None):
    """→ (код, сообщение): поручение закрыто — контроль и наполнение по его плану прекращаются."""
    d = _pravit_poruchenia((z0 or '').strip(), lambda x: x.update(zakryto=True), tsv)
    return (0, f'поручение {z0} закрыто') if d else (2, f'поручения {z0} нет в реестре')


def porucheniya_itog(por, pit, teper):
    """Состояние каждого ОТКРЫТОГО поручения → [dict(z0, napr, plan, tg, vozrast_min, sost, vsego, pomecheno)]; sost — ключ SOST_PORUCHENIYA.
    Нет плана / файла плана — bez_plana / plan_ne_najden (возраст от создания поручения); есть файл — по итогу плана (plany_itogi): bez_shagov / ischerpan / vypolnen (все шаги закрыты) / v_rabote."""
    res = []
    for p in por or ():
        if p['zakryto']:
            continue
        d = dict(z0=p['z0'], napr=int(p['napr']), plan=p['plan'], tg=p['tg'], vozrast_min=int((teper - p['sozdano']) // 60), vsego=0, pomecheno=0)
        if not p['plan']:
            d['sost'] = 'bez_plana'
        elif not os.path.isfile(os.path.join(LOGS, p['plan'])):
            d['sost'] = 'plan_ne_najden'
        else:
            it = (pit or {}).get(p['z0']) or {}
            d.update(vsego=int(it.get('vsego') or 0), pomecheno=int(it.get('pomecheno') or 0))
            if not d['vsego']:
                d['sost'] = 'bez_shagov'
            elif it.get('ischerpan'):
                d['sost'] = 'vypolnen' if it.get('vse_zakryty') else 'ischerpan'
            else:
                d['sost'] = 'v_rabote'
        res.append(d)
    return res


def tablica_poruchenij(itog):
    if not itog:
        return 'поручений в реестре нет (открытых)'
    s = [f'ПОРУЧЕНИЯ (открытых {len(itog)}):']
    for d in sorted(itog, key=lambda x: (x['napr'], x['z0'])):
        s.append(f'  напр {d["napr"]} · {d["z0"]} · {SOST_PORUCHENIYA[d["sost"]]} · {d["vozrast_min"]} мин · шагов {d["vsego"]} (помечено «готов» {d["pomecheno"]})' + (f' · план {d["plan"]}' if d['plan'] else '') + (f' · {d["tg"]}' if d['tg'] else ''))
    return '\n'.join(s)


def plany(tsv=None, por_tsv=None):
    """Планы для наполнения: PLANY + строки `napolnenie-plany.tsv` (Z0, путь, направление) + планы ОТКРЫТЫХ поручений из реестра (Z180-ochered-s55). Битая/нет строка — пропуск. → [(z0, путь, напр|'')]."""
    res = [(z0, put, '') for z0, put in PLANY]
    try:
        with open(tsv or PLANY_TSV, encoding='utf-8') as f:
            for ln in f:
                p = [x.strip() for x in ln.rstrip('\n').split('\t')]
                if len(p) >= 2 and RE_Z.fullmatch(p[0]) and p[1] and not p[0].startswith('#') and all(p[0] != r[0] for r in res):
                    res.append((p[0], p[1], p[2] if len(p) > 2 and p[2].isdigit() else ''))
    except OSError:
        pass
    for p in poruchenia(por_tsv):
        if p['plan'] and not p['zakryto'] and all(p['z0'] != r[0] for r in res):
            res.append((p['z0'], p['plan'], p['napr']))
    return res


def vse_kandidaty(reestr=None, stat=None):
    """→ (кандидаты, {Z0: направление из реестра}, дороги без Z). `stat` (словарь) — заполняем {z0: {napr, vsego, pomecheno, nepomecheno}} по планам."""
    reestr = chitat_reestr() if reestr is None else reestr
    kand = kand_reestr(reestr)
    nr = napr_iz_reestra(reestr)
    dor, bez_z = kand_dorogi()
    kand += dor
    for z0, put, nap in plany():
        pr = any(p[0] == z0 and RE_PRINYAT.search(' '.join(p[2:5])) for p in reestr if len(p) > 4)
        ks, st = plan_stroki(z0, put, nap or nr.get(z0, ''), prinyat_reestr=pr)
        kand += ks
        if stat is not None:
            stat[z0] = dict(st, napr=nap or nr.get(z0, ''))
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


def stroki_ocheredi(ssh_run=None):
    """Все строки очереди (без снятых) как список словарей; None — очередь недоступна."""
    try:
        if Q.dostupna():
            return Q.spisok(Q.otkryt())
        rc, out = (ssh_run or ssh)(['spisok', '--json'])
        return json.loads(out) if rc == 0 else None
    except Exception:  # noqa: BLE001
        return None


def prinyatye_z(stroki):
    """Z, принятые в очереди (sost=prinyata): от них зависят «ждущие» пункты плана."""
    return frozenset(r['z'] for r in (stroki or ()) if r.get('sost') == 'prinyata')


PRIEMKA_IMYA = re.compile(r'-priemka\d*$')


def eto_priemka(z):
    """Задача-приёмка по имени («Z…-priemka», «Z…-priemka2»): она в запас готовых шагов НЕ засчитывается (приёмки замаскировали бы дефицит). Когда в main будет Q.eto_priemka (s3) — брать её."""
    return bool(PRIEMKA_IMYA.search(str(z or '')))


def gotovye_po_napr(stroki):
    """{напр: сколько ГОТОВЫХ к выдаче (gotova+vozvrashchena)} по всем 7 направлениям; приёмки (имя …-priemka[N]) не считаются."""
    res = {n: 0 for n in Q.NAPR}
    for r in stroki or ():
        if eto_priemka(r.get('z')):
            continue
        if r.get('sost') in ('gotova', 'vozvrashchena') and r.get('napr') in res:
            res[r['napr']] += 1
    return res


def dostupnye_napr(stroki=None, ssh_run=None):
    """Z180-ochered-s54: R по направлениям — ТО ЖЕ правило «можно выдать», что у пула (Q.prichina_nedostupna): без приёмок, пауз/сроков «жду», недоступных адресатов.
    На router — по базе; с других машин — `ochered-rabochih dostupnye --json`. Старый CLI без команды / нет связи → прежний счёт по строкам очереди (gotovye_po_napr), он считает больше."""
    try:
        if Q.dostupna():
            c = Q.otkryt_chtenie()
            return Q.dostupnye_po_napr(c, zhivye=Q.zhivye_okna(c))
        rc, out = (ssh_run or ssh)(['dostupnye', '--json'])
        if rc == 0:
            return {n: int(json.loads(out).get(str(n), 0)) for n in Q.NAPR}
    except Exception:  # noqa: BLE001
        pass
    return gotovye_po_napr(stroki) if stroki is not None else None


def okna_napr(ssh_run=None):
    """{напр: число рабочих окон} из снимков обхода (на router — база, с других машин — `ochered-rabochih okna`); None — не прочиталось (старый CLI без `okna`, нет связи): тогда лимит прежний."""
    try:
        if Q.dostupna():
            return Q.okna_po_napr(Q.otkryt_chtenie())
        rc, out = (ssh_run or ssh)(['okna'])
        return {int(k): int(v) for k, v in json.loads(out).items()} if rc == 0 else None
    except Exception:  # noqa: BLE001
        return None


def defitsit(gotovo, okna, normy=None):
    """{напр: {'d': нехватка, 'okna', 'gotovo', 'w'}} — только где окон известно и доступных к выдаче (R, gotovo) меньше нормы W. normy — {напр: W} по статистике (zapas_statistika.norma_w); нет — W = числу окон (запасной путь s54)."""
    return {n: dict(d=norma_w(o, n, normy) - gotovo.get(n, 0), okna=o, gotovo=gotovo.get(n, 0), w=norma_w(o, n, normy)) for n, o in sorted((okna or {}).items()) if o > 0 and gotovo.get(n, 0) < norma_w(o, n, normy)}


def norma_w(o, n=None, normy=None):
    """Z180-ochered-s54 / Z2371: минимальный запас W направления n при o окнах. По статистике (normy[n] = окна × 3 ч ÷ средняя длительность за 24 ч, zapas_statistika); статистика не прочиталась — числу окон. Целевой запас — 2×W (CELEVOJ_K)."""
    if normy and n in normy and int(normy[n]) > 0:
        return int(normy[n])
    return int(o)


def limity_po_defitsitu(gotovo, okna, normy=None):
    """{напр: сколько класть} вместо фиксированных 5: до целевого запаса 2×W (≥0) для каждого направления, где окна известны; gotovo — R (доступные к выдаче)."""
    return {n: max(0, CELEVOJ_K * norma_w(o, n, normy) - gotovo.get(n, 0)) for n, o in sorted((okna or {}).items()) if o > 0}


def zapas_napr(ssh_run=None):
    """Z2371: {напр: dict(okna, t_min, popytok, istochnik, w, r)} — статистика запаса (zapas_statistika.po_napr). На router — по базе; с других машин — `ochered-rabochih zapas-stat --json`. Не прочиталось — None (W = числу окон)."""
    try:
        if Q.dostupna():
            import zapas_statistika as ZS
            return ZS.po_napr(Q.otkryt_chtenie())
        rc, out = (ssh_run or ssh)(['zapas-stat', '--json'])
        return {int(k): v for k, v in json.loads(out).items()} if rc == 0 else None
    except Exception:  # noqa: BLE001
        return None


def normy_iz_zapasa(zs):
    """{напр: W} из zapas_napr; None/пусто — None."""
    return {n: int(d['w']) for n, d in zs.items() if d.get('w')} if zs else None


def prichiny_defitsita(defz, ne_legli, plany_itog):
    """{напр: причина дефицита одной строкой}: готовые пункты не легли / в планах нет помеченных «готов» / планы исчерпаны / планов с шагами нет / всё помеченное уже в очереди или ждёт зависимостей."""
    res = {}
    for n in (defz or {}):
        if (ne_legli or {}).get(n):
            res[n] = 'готовые пункты не легли в очередь: ' + ', '.join(ne_legli[n][:4])
            continue
        pl = {z0: d for z0, d in (plany_itog or {}).items() if str(d.get('napr', '')) == str(n)}
        if not pl or not any(d.get('vsego') for d in pl.values()):
            res[n] = 'у направления нет плана с таблицей шагов'
        elif any(d.get('nepomecheno') and not d.get('pomecheno') for d in pl.values()):
            res[n] = 'в плане нет пунктов с отметкой «готов»: ' + ', '.join(z0 for z0, d in sorted(pl.items()) if d.get('nepomecheno') and not d.get('pomecheno'))
        elif all(d.get('ischerpan') for d in pl.values()):
            res[n] = 'планы исчерпаны: все шаги уже в очереди или закрыты'
        else:
            res[n] = 'все помеченные «готов» шаги уже в очереди или ждут зависимостей'
    return res


def dostavit(dei, ved=None, zapusk=None, komanda=None, hod_put=None, suho=False):
    """Доставка тревог контроля (Z180-ochered-s6): 'vedushchij' — строкой в окно ведущего направления (tmux, как пинок обхода; удачно = код 0 «ввод принят»), 'direktor' — строкой в ХОД,
    'info' — никуда. Каждая доставка оставляет след в ХОД (кому, текст, итог). suho — только «доставил бы». → [(тревога, итог)]. ved — {напр: (машина, окно)}; zapusk(машина, команда, вход) → код."""
    rows, zapisi_hod = [], []
    if not any(d['kuda'] in ('vedushchij', 'direktor') for d in dei):
        return [(d, 'не требует доставки') for d in dei]
    if ved is None or zapusk is None or komanda is None:
        _tut = os.path.dirname(os.path.abspath(__file__))
        sys.path[:0] = [p for p in (_tut, _tut + '/napravleniya') if p not in sys.path]
        import obhod_rabochie as O  # noqa: E402
        import napr as NAPR  # noqa: E402
        ved = O.vedushchie() if ved is None else ved
        zapusk = zapusk or (lambda m, k, v: NAPR.zapusk(m, k, v, taimaut=60)[0])
        komanda = komanda or (lambda okno, t: O.komanda_pinka(okno, t, zanyato_ok=True))
        kody = O.ITOG_KOD
    else:
        kody = {}
    kogda = london_seychas().strftime('%a %d.%m %H:%M')
    for d in dei:
        if d['kuda'] == 'info':
            rows.append((d, 'не требует доставки'))
            continue
        if d['kuda'] == 'direktor':
            zapisi_hod.append(f'{kogda} ХОД napolnit-kron → директору, напр {d["napr"] or "—"}: {d["tekst"]}')
            rows.append((d, 'строка в ХОД' + (' (сухо — не писал)' if suho else '')))
            continue
        adr = (ved or {}).get(str(d['napr']))
        if not adr:
            zapisi_hod.append(f'{kogda} ХОД napolnit-kron → директору: ❗ тревога ведущему направления {d["napr"] or "—"} не доставлена — ведущий не определён (sessii.tsv): {d["tekst"]}')
            rows.append((d, 'не доставлена: ведущий не определён → строка директору'))
            continue
        tekst = f'[napolnit-kron → ведущему №{d["napr"]}] {d["tekst"]}'
        if suho:
            rows.append((d, f'доставил бы {adr[0]} {adr[1]}'))
            continue
        rc = zapusk(adr[0], komanda(adr[1], tekst), '')
        itog = 'доставлена (ввод принят окном)' if rc == 0 else f'НЕ доставлена: {kody.get(rc, f"код {rc}")}'
        rows.append((d, f'{itog} · {adr[0]} {adr[1]}'))
        zapisi_hod.append(f'{kogda} ХОД napolnit-kron → ведущему №{d["napr"]} ({adr[0]} {adr[1]}): {d["tekst"]} · {itog}'
                          + ('' if rc == 0 else ' · ❗ директору: тревога до ведущего не дошла'))
    if zapisi_hod and not suho:
        try:
            with open(hod_put or HOD, 'a', encoding='utf-8') as f:
                f.write('\n'.join(zapisi_hod) + '\n')
        except OSError as e:
            rows.append(({'kuda': 'hod', 'napr': '', 'tekst': ''}, f'❗ ХОД не записан: {e}'))
    return rows


def chitat_sostoyanie(put=None):
    try:
        with open(put or STATE, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def pisat_sostoyanie(sost, put=None):
    put = put or STATE
    os.makedirs(os.path.dirname(put), exist_ok=True)
    tmp = put + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(sost, f, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, put)


def ne_gotovy(kand, nr=None):
    """Помеченные «готов», но без обязательных полей: [(z, напр, 'результат, файлы')] — ведущему «пункт не готов: нет …». Закрытые и без направления не берём."""
    res = []
    for k in kand:
        nap = k.get('napr') or (nr or {}).get(k['z'].split('-')[0]) or ''
        if k.get('gotov') and k.get('netu') and not k.get('zakryta') and nap.isdigit() and int(nap) in Q.NAPR:
            res.append((k['z'], int(nap), ', '.join(k['netu'])))
    return res


def plany_itogi(stat, kand, zhiv):
    """{z0: dict(stat, ischerpan)}: план исчерпан, когда в нём есть шаги, нет шагов без отметки (в плане со столбцом «Готов»), и каждый шаг уже в очереди (любое состояние) или закрыт."""
    res = {}
    for z0, st in (stat or {}).items():
        ist = f'plan {z0}'
        sh = [k for k in kand if k['istochnik'] == ist]
        ischerpan = bool(st.get('vsego')) and not st.get('nepomecheno') and zhiv is not None and len(sh) == st['vsego'] and all(k['zakryta'] or k['z'] in zhiv for k in sh)
        res[z0] = dict(st, ischerpan=ischerpan, vse_zakryty=ischerpan and all(k['zakryta'] for k in sh))      # s55: «все закрыты» — поручение можно закрывать
    return res


def dostavleno(itog):
    """Z180-ochered-s54: итог доставки (строка из dostavit) = тревога дошла: ввод принят окном ведущего / строка записана в ХОД. «Сухо», «НЕ доставлена», «не определён» — нет."""
    t = str(itog)
    return t.startswith('доставлена') or (t.startswith('строка в ХОД') and 'сухо' not in t)


def podtverdit(sost, itogi, teper):
    """Z180-ochered-s54: после доставки записывает в состояние `podtv`-ключи ТОЛЬКО доставленных тревог (недоставленная повторится в следующий прогон). Ошибка записи ХОД (строка kuda='hod') — доставка директору не засчитана.
    → список записанных ключей."""
    hod_oshibka = any(d.get('kuda') == 'hod' for d, _i in itogi)
    zapisano = []
    for d, itog in itogi:
        kl = d.get('podtv') or []
        if not kl or not dostavleno(itog) or (hod_oshibka and d.get('kuda') == 'direktor'):
            continue
        for k in ([kl] if isinstance(kl, str) else kl):
            sost[k] = teper
            zapisano.append(k)
    return zapisano


def kontrol(sost, teper, ne_legli, v_ocheredi, svobodnye=None, ne_gotovy_=(), plany_itog=None, suho=False, defitsit_=None, prichiny_=None, poruchenia_=()):
    """Контроль наполнения (Z180-f3, TG 1088). Кодом, без модели. → [{'kuda': 'vedushchij'|'direktor'|'info', 'napr', 'kl', 'tekst'}]; `sost` — словарь состояния (napolnenie.json).
    ne_legli — {напр: [Z]} готовые пункты, которые прошли все ворота, но в очередь не легли; v_ocheredi — {напр: готовых в очереди}; svobodnye — {напр: свободных окон} (None — неизвестно = свободны).
    Очередь направления пуста + есть невзятые готовые пункты + есть свободное окно: ≥10 мин — ведущему, ≥20 мин — директору (не чаще раза в 30 мин). Условие пропало — счёт сбрасывается.
    «пункт не готов: нет …» — ведущему раз в сутки на пункт и набор полей. План исчерпан (все шаги в очереди/закрыты, не помеченных нет) — одна строка «план исчерпан» раз в сутки, БЕЗ тревоги.
    Не помечено ни одного готового, очередь направления пуста — ведущему «пункты плана не помечены готовыми» раз в сутки. suho — состояние не меняем.
    Z180-ochered-s6: defitsit_ — {напр: {'d','okna','gotovo'}} (готовых меньше числа окон), prichiny_ — {напр: причина}. Дефицит ≥10 мин — ведущему служебное «разметь N независимых шагов» (одно на направление: повтор только при смене N или раз в 30 мин),
    ≥15 мин — одна строка директору с причиной (раз в 30 мин). Условие пропало — счёт и «служебная» сбрасываются. План без шагов ≥30 мин (plany_itog[z0]['vsego']==0, 'vozrast_min') — просрочка: ведущему и директору, раз в 4 ч."""
    s = sost if not suho else json.loads(json.dumps(sost))
    out = []

    def raz(kl, interval):
        if kl in s and teper - float(s.get(kl) or 0) < interval:
            return False
        s[kl] = teper
        return True

    for n in Q.NAPR:
        kp = f'pusto:{n}'
        zs = (ne_legli or {}).get(n) or []
        sv = (svobodnye or {}).get(n, 1) if isinstance(svobodnye, dict) else 1
        if (v_ocheredi or {}).get(n, 0) == 0 and zs and sv:
            t0 = float(s.setdefault(kp, teper))
            vozr = int((teper - t0) // 60)
            spis = ', '.join(zs[:4]) + (f' и ещё {len(zs) - 4}' if len(zs) > 4 else '')
            if vozr >= PUSTO_DIR_MIN and raz(f'dir:{n}', POVTOR_MIN * 60):
                out.append({'kuda': 'direktor', 'napr': n, 'kl': f'dir:{n}', 'tekst': f'❗ очередь направления {n} пуста уже {vozr} мин при готовых пунктах плана и свободном окне: {spis} не легли в очередь — наполнитель не отработал'})
            if vozr >= PUSTO_VED_MIN and raz(f'ved:{n}', POVTOR_MIN * 60):
                out.append({'kuda': 'vedushchij', 'napr': n, 'kl': f'ved:{n}', 'tekst': f'очередь направления {n} пуста {vozr} мин, готовые пункты не легли: {spis} — проверь отметку «готов» и поля пункта'})
        else:
            s.pop(kp, None)
    for n in Q.NAPR:
        dd, kd = (defitsit_ or {}).get(n), f'defz:{n}'
        if not dd:
            s.pop(kd, None)
            s.pop(f'zapas:{n}', None)
            s.pop(f'zs:{n}:nol', None)
            for ur in DEF_UROVNI:
                s.pop(f'zs:{n}:{ur}', None)      # условие пропало — счёт и «уже доставлено» сброшены
            continue
        vozr = int((teper - float(s.setdefault(kd, teper))) // 60)
        w = dd.get('w', dd['okna'])
        opis = f'доступных к выдаче шагов R={dd["gotovo"]} из W={w} ({dd["okna"]} окон), нужно до {CELEVOJ_K * w}'
        prich = (prichiny_ or {}).get(n) or 'не определена'
        zs_ = ', '.join((ne_legli or {}).get(n) or []) or 'шаги не названы'
        ischerpan = 'исчерпан' in prich
        # Z180-ochered-s54 + Z2371 (лестница Астры §2): 0 мин — ведущему поручение; +5 — повтор с конкретными Z; +15 — план исчерпан → написать владельцу в тему / иначе просрочка разметки; +30 — срочно директору (сессия, замещающий).
        # Директору кроме +30 — только часовая сводка (ниже); при нуле выдаваемых и свободных окнах директору сразу. Выдачу рабочим не останавливаем.
        # Состояние «доставлено» (zs:N:уровень) пишет podtverdit ПОСЛЕ успешной доставки — не доставили, тревога повторится в следующий прогон.
        urovni = ((0, 'vedushchij', f'запас R<норма на {GORIZONT_TXT}: {opis}. Положи {dd["d"]} независимых шагов из плана «готов» (без приёмок, пауз и ожиданий) — окна без задачи простаивают'),
                  (DEF_VED_MIN, 'vedushchij', f'запас не пополнен {vozr} мин ({opis}). Готовые, но не легшие шаги: {zs_}. Нужно: пометь «готов» и положи недостающие'),
                  (DEF_DIR_MIN, 'vedushchij', f'запас не пополнен {vozr} мин ({opis}; причина: {prich}). ' + (f'План исчерпан: сам напиши владельцу в свою тему через napr-otvet {n} <файл> «Нужны задачи, план кончился», укажи остаток работы и что предлагаешь' if ischerpan else 'Зафиксирована просрочка разметки: укажи конкретное препятствие (какие Z ждут, чего и чьё решение нужно) или пополни очередь')),
                  (DEF_ZAM_MIN, 'direktor', f'❗ направление {n}: запас не пополнен {vozr} мин ({opis}; причина: {prich}) — проверь сессию ведущего №{n} и назначь замещающего'))
        for kuda in ('vedushchij', 'direktor'):      # адресату — одна тревога: самый высокий достигнутый, ещё не доставленный уровень; нижние уровни засчитываются вместе с ним
            due = [(ur, tekst) for ur, k, tekst in urovni if k == kuda and vozr >= ur and f'zs:{n}:{ur}' not in s]
            if due:
                ur, tekst = due[-1]
                out.append({'kuda': kuda, 'napr': n, 'kl': f'zs:{n}:{ur}', 'podtv': [f'zs:{n}:{u}' for u, _t in due], 'tekst': tekst})
        sv_ = (svobodnye or {}).get(n) if isinstance(svobodnye, dict) else None
        if dd['gotovo'] == 0 and sv_ and f'zs:{n}:nol' not in s:      # ноль выдаваемых и есть свободные окна — директору сразу
            out.append({'kuda': 'direktor', 'napr': n, 'kl': f'zs:{n}:nol', 'podtv': [f'zs:{n}:nol'], 'tekst': f'❗ направление {n}: выдаваемых задач 0, свободных окон {sv_} — окна простаивают; {opis}; причина: {prich}'})
    strochki = []      # директору — ОДНА строка раз в час по всем направлениям с дефицитом: «№N: R/W», у кого дефицит ≥20 мин — пометка «передать планирование»
    for n in Q.NAPR:
        dd = (defitsit_ or {}).get(n)
        if dd:
            vozr = int((teper - float(s.get(f'defz:{n}', teper))) // 60)
            strochki.append(f'№{n}: {dd["gotovo"]}/{dd.get("w", dd["okna"])} ({vozr} мин' + (', ≥30 мин — замещающий' if vozr >= DEF_ZAM_MIN else '') + ')')
    if strochki and teper - float(s.get('zsvodka', 0) or 0) >= 3600:
        out.append({'kuda': 'direktor', 'napr': 0, 'kl': 'zsvodka', 'podtv': ['zsvodka'], 'tekst': 'запас задач на ' + GORIZONT_TXT + ' (R/W): ' + '; '.join(strochki)})
    if not strochki:
        s.pop('zsvodka', None)
    for z0, d in sorted((plany_itog or {}).items()):
        n = int(d['napr']) if str(d.get('napr', '')).isdigit() else 0
        if d.get('vsego') == 0 and (d.get('vozrast_min') or 0) >= BEZ_SHAGOV_MIN and raz(f'bs:{z0}', 4 * 3600):
            t = f'поручение {z0} без шагов уже {d["vozrast_min"]} мин — просрочка: впиши в план таблицу шагов «| № | Шаг | Проверка | … |», проверка — napolnit_ochered.py --proverit <план>'
            if n:
                out.append({'kuda': 'vedushchij', 'napr': n, 'kl': f'bs:{z0}', 'tekst': t})
            out.append({'kuda': 'direktor', 'napr': n, 'kl': f'bsd:{z0}', 'tekst': f'❗ {t}'})
    # Z180-ochered-s55: каждое открытое поручение имеет план либо просрочку; исчерпание плана видит директор. Состояние «доставлено» пишет podtverdit ПОСЛЕ доставки (не доставили — повторится).
    def davno(kl, interval):
        return teper - float(s.get(kl) or 0) >= interval

    for p in poruchenia_ or ():
        z0, n, tg_ = p['z0'], p['napr'], (f' ({p["tg"]})' if p.get('tg') else '')
        netu_plana = p['sost'] in ('bez_plana', 'plan_ne_najden')
        isch = p['sost'] in ('ischerpan', 'vypolnen')
        if netu_plana and p['vozrast_min'] >= PLAN_SROK_MIN:
            chto = 'без плана' if p['sost'] == 'bez_plana' else f'план {p["plan"]} не найден'
            t = f'поручение {z0}{tg_} {chto} уже {p["vozrast_min"]} мин (срок {PLAN_SROK_MIN}) — просрочка'
            if davno(f'pp:{z0}:v', PLAN_POVTOR_S):
                out.append({'kuda': 'vedushchij', 'napr': n, 'kl': f'pp:{z0}:v', 'podtv': [f'pp:{z0}:v'], 'tekst': t + f': напиши план с таблицей шагов и привяжи — napolnit_ochered.py --poruchenie {z0} --napr {n} --plan <путь от remlab-logs>'})
            if davno(f'pp:{z0}:d', PLAN_POVTOR_S):
                out.append({'kuda': 'direktor', 'napr': n, 'kl': f'pp:{z0}:d', 'podtv': [f'pp:{z0}:d'], 'tekst': f'❗ направление {n}: {t} — слово владельца не стало планом'})
        elif not netu_plana:
            s.pop(f'pp:{z0}:v', None)
            s.pop(f'pp:{z0}:d', None)
        if isch:
            kon = 'все шаги закрыты — если поручение выполнено, закрой его' if p['sost'] == 'vypolnen' else 'все шаги уже в очереди или закрыты'
            if davno(f'pi:{z0}:v', ISCH_POVTOR_S):
                out.append({'kuda': 'vedushchij', 'napr': n, 'kl': f'pi:{z0}:v', 'podtv': [f'pi:{z0}:v'], 'tekst': f'план поручения {z0}{tg_} исчерпан ({p["vsego"]} шагов): {kon}; поручение не закрыто — добавь в план следующие шаги или закрой: napolnit_ochered.py --zakryt-poruchenie {z0}'})
            if davno(f'pi:{z0}:d', ISCH_POVTOR_S):
                out.append({'kuda': 'direktor', 'napr': n, 'kl': f'pi:{z0}:d', 'podtv': [f'pi:{z0}:d'], 'tekst': f'❗ направление {n}: план поручения {z0}{tg_} исчерпан — {kon}, а поручение не закрыто: запроси у ведущего №{n} следующие шаги или следующее слово владельца'})
        else:
            s.pop(f'pi:{z0}:v', None)
            s.pop(f'pi:{z0}:d', None)
    for z, n, netu in ne_gotovy_ or ():
        if raz(f'ng:{z}:{netu}', SUTKI):
            out.append({'kuda': 'vedushchij', 'napr': n, 'kl': f'ng:{z}', 'tekst': f'{z}: {PREF_NE_GOTOV}{netu} — пункт помечен «готов», в очередь не кладу'})
    for z0, d in sorted((plany_itog or {}).items()):
        n = int(d['napr']) if str(d.get('napr', '')).isdigit() else 0
        if d.get('ischerpan'):
            if raz(f'isch:{z0}', SUTKI):
                out.append({'kuda': 'info', 'napr': n, 'kl': f'isch:{z0}', 'tekst': f'план {z0} исчерпан'})
        elif d.get('nepomecheno') and not d.get('pomecheno') and n and (v_ocheredi or {}).get(n, 0) == 0 and raz(f'np:{z0}', SUTKI):
            out.append({'kuda': 'vedushchij', 'napr': n, 'kl': f'np:{z0}', 'tekst': f'очередь направления {n} пуста, а в плане {z0} нет пунктов, помеченных «готов» ({d["nepomecheno"]} без отметки) — пометь готовые'})
    return out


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
        print('napolnit_ochered [--napr N] [--po N] [--kto c7] [--zapisat] [--kontrol] [--dostavit] [--json]  (по умолчанию — СУХО: печатает, что положил бы; --po не задан — лимит по дефициту запаса «окна − готовые»; --dostavit — тревоги контроля ведущему в окно и директору в ХОД)\n'
              'napolnit_ochered --poruchenie Z0 --napr N [--plan путь] [--tg …]  — зарегистрировать поручение владельца / привязать план (путь от remlab-logs); --zakryt-poruchenie Z0 — закрыть; --poruchenia — таблица поручений: план, шаги, исчерпание\n'
              'napolnit_ochered --proverit <план.md>  — проверка плана до сдачи: по шагам, чего не хватает для «Готов: да»; ничего не читает из очереди и не пишет (код 0 годен, 1 нет, 2 план не прочитан)')
        return 0
    if '--poruchenie' in a:                            # s55: реестр — только файл, ни очереди, ни ХОД, ни ssh
        z0 = Q._arg(a, '--poruchenie')
        rc_, t_ = registrirovat(z0, Q._arg(a, '--napr'), Q._arg(a, '--plan', ''), Q._arg(a, '--tg', ''))
        print(t_)
        return rc_
    if '--zakryt-poruchenie' in a:
        rc_, t_ = zakryt_poruchenie(Q._arg(a, '--zakryt-poruchenie'))
        print(t_)
        return rc_
    if '--poruchenia' in a:                            # s55: таблица для директора (очередь читается только чтобы отличить «исчерпан»)
        stat_ = {}
        kand_, _nr, _bz = vse_kandidaty(stat=stat_)
        zhiv_ = zhivye_z()
        if zhiv_ is None:
            print('❗ очередь недоступна — «план исчерпан» не определяю')
        print(tablica_poruchenij(porucheniya_itog(poruchenia(), plany_itogi(stat_, kand_, zhiv_), time.time())))
        return 0
    if '--proverit' in a:                              # только план: ни очереди, ни ХОД, ни ssh
        put = Q._arg(a, '--proverit')
        if not put or put.startswith('--'):
            print('--proverit <путь к плану>')
            return 2
        stroki_, rc_ = proverit_plan(put)
        print('\n'.join(stroki_))
        return rc_
    napr = Q._arg(a, '--napr')
    kto = Q._arg(a, '--kto', 'c7')
    try:
        po_arg = Q._arg(a, '--po')
        po = int(po_arg) if po_arg is not None else None      # не задан — по дефициту запаса (число окон − готовые); окон не знаем — прежние PO_BEZ_OKON
        if napr is not None and int(napr) not in Q.NAPR:
            raise ValueError
    except ValueError:
        print('неверные параметры: --napr 1..7, --po число')
        return 2
    stat = {}
    kand, nr, bez_z = vse_kandidaty(stat=stat)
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
    stroki = stroki_ocheredi()
    okna = okna_napr() if stroki is not None else None
    if po is None:
        normy = normy_iz_zapasa(zapas_napr()) if okna else None      # Z2371: норма W по статистике окон и длительности за 24 ч
        po = limity_po_defitsitu(dostupnye_napr(stroki) or gotovye_po_napr(stroki), okna, normy) if okna else PO_BEZ_OKON
    pol, ots = otobrat(kand, zhivye=zhiv, vzyatye=vz, zakrytye=zk, napr_reestr=nr, napr_filtr=napr, po=po, paneli=pan, snyatye=snyat or frozenset(), prinyatye=prinyatye_z(stroki) | frozenset(k['z'] for k in kand if k.get('zakryta')))
    kontrol_nuzhen = '--kontrol' in a or '--zapisat' in a
    if '--json' in a:
        print(json.dumps({'polozhit': pol, 'otsecheno': ots, 'paneli_dyra': dyra}, ensure_ascii=False))
    else:
        if zhiv is None:
            print('❗ очередь недоступна — дубли НЕ проверены')
        if dyra:
            print(f'❗ панели окон не учтены ({dyra}) — «кто сейчас ведёт» только по ХОД за 6 ч')
        if isinstance(po, dict):
            print('ЛИМИТ по дефициту запаса (до нормы − доступные R): ' + ', '.join(f'напр {n}: до {k}' for n, k in sorted(po.items())) + f'; без данных о окнах — до {PO_BEZ_OKON}')
        print(tablica(pol, ots, bez_z))
    ok, bad, rc = [], [], 0
    if '--zapisat' in a:
        if zhiv is None:
            print('❗ --zapisat отказ: без списка очереди дубли не проверить')
            return 6
        ok, bad = zapisat(pol, kto=kto)
        print(f'ЗАПИСАНО: {len(ok)} ({", ".join(ok) or "—"})' + (f' · ОШИБКИ: {bad}' if bad else ''))
        rc = 4 if bad else 0
    if kontrol_nuzhen:
        if stroki is None or zhiv is None:
            print('КОНТРОЛЬ: очередь недоступна — не считаю')
            return rc
        stroki_posle = stroki_ocheredi() if ok else stroki      # Z2371: после записи запас ПЕРЕЧИТЫВАЕМ из очереди, а не наращиваем счётчик вручную
        gotovo = dict(dostupnye_napr(stroki_posle) or gotovye_po_napr(stroki_posle))      # s54: R — доступные к выдаче, как у пула
        ne_legli = {}
        for k in pol:
            if k['z'] not in ok:
                ne_legli.setdefault(int(k['napr']), []).append(k['z'])
        svob = None
        sv = Q._arg(a, '--svobodnye')
        if sv:
            try:
                svob = {int(x.split(':')[0]): int(x.split(':')[1]) for x in sv.split(',')}
            except (ValueError, IndexError):
                print('неверные параметры: --svobodnye напр:число,…')
                return 2
        sost = chitat_sostoyanie()
        suho = '--suho' in a
        pit = plany_itogi(stat, kand, zhiv)
        defz = defitsit(gotovo, okna, normy_iz_zapasa(zapas_napr()) if okna else None)
        dei = kontrol(sost, time.time(), ne_legli, gotovo, svob, ne_gotovy(kand, nr), pit, suho=suho, defitsit_=defz, prichiny_=prichiny_defitsita(defz, ne_legli, pit),
                      poruchenia_=porucheniya_itog(poruchenia(), pit, time.time()))
        if not suho:
            try:
                pisat_sostoyanie(sost)
            except OSError as e:
                print(f'❗ состояние контроля не записано: {e}')
        for d in dei:
            print(f'КОНТРОЛЬ → {d["kuda"]} · напр {d["napr"] or "—"} · {d["tekst"]}')
        if not dei:
            print('КОНТРОЛЬ: тревог нет')
        if '--dostavit' in a:
            itogi = dostavit(dei, suho=suho)
            for d, itog in itogi:
                print(f'ДОСТАВКА → {d["kuda"]} · напр {d["napr"] or "—"} · {itog}')
            if not suho and podtverdit(sost, itogi, time.time()):      # Z180-ochered-s54: «доставлено» пишем ТОЛЬКО после доставки
                try:
                    pisat_sostoyanie(sost)
                except OSError as e:
                    print(f'❗ состояние доставки не записано: {e}')
    return rc


if __name__ == '__main__':
    sys.exit(main())
