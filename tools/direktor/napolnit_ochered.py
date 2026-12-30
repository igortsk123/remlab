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
                       r'только\s+(?:по\s+слов|словом|по\s+ответу)|❓|\bTG ?\d|платн|долл\.?|\$|деплой|выкладк|на\s+прод|на\s+проде|прод[ау]\b|рубильник|sudo|миграц|секрет|токен|api-?ключ|ждёт владельца|вопрос\w* владельц|макет\w*\s+владельц')
RE_SROK = re.compile(r'(?:\bк|\bдо)\s*(\d{1,2}:\d{2})')


def teper_dt(teper=None):
    return teper or datetime.datetime.now()


# ───────── ХОД: что уже взято / закрыто за 6 ч ─────────
def hod_stroki(tekst, teper=None, chasov=HOD_CHASOV):
    """Строки ХОД за последние `chasov` ч: время ЧЧ:ММ (в начале строки, с «[ЧЧ:ММ]» или «Wed 30.12 ЧЧ:ММ») — возраст по кругу суток; без времени — продолжение предыдущей."""
    now = teper_dt(teper)
    nm = now.hour * 60 + now.minute
    res, ok = [], False
    for ln in (tekst or '').splitlines():
        m = re.match(r'\s*(?:\[?(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\d{1,2}\.\d{1,2}\s+|\[?)(\d{1,2}):(\d{2})', ln)
        if m:
            ok = (nm - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440 <= chasov * 60
        if ok:
            res.append(ln)
    return res


def hod_z(tekst, teper=None):
    """(vzyatye, zakrytye): множества Z из строк ХОД за 6 ч. Взято — строка с «ВЗЯЛ/ВЗЯЛА/ВЫДАЧА»; закрыто — «СДАЛ/СДАНО/ЗАКРЫТ/PASS/ПРИНЯТ» (в строке Z — целиком)."""
    vz, zk = set(), set()
    for ln in hod_stroki(tekst, teper):
        zs = set(RE_Z.findall(ln))
        if not zs:
            continue
        if re.search(r'(?i)ВЗЯЛ|ВЫДАЧА', ln):
            vz |= zs
        if re.search(r'(?i)СДАЛ|СДАНО|ЗАКРЫТ|\bPASS\b|ПРИНЯТ', ln):
            zk |= zs
    return vz, zk


def vo_mnozhestve(z, mn):
    """Z совпала или её «родитель» в множестве: взято `Z152` — взяты и шаги `Z152-s2`."""
    return z in mn or any(z.startswith(m + '-') for m in mn)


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
    for r in rows:
        st = (r.get('status_05_30') or '').strip()
        if not st or st.lower().startswith('зелён') or 'N/A' in st or 'НЕ удалять' in st:
            continue
        zs = [x for x in RE_Z.findall((r.get('izmenilos_s_21_40') or '') + ' ' + (r.get('chego_net') or '')) if not x.startswith(z0)]
        sut = f'дорога {r.get("id")} «{r.get("doroga")}» — {st}'
        if not zs:
            bez_z.append((f'{z0}-{r.get("id")}', 'дорога не зелёная, но своей Z в таблице нет'))
            continue
        res.append({'z': f'{z0}-{r.get("id")}', 'napr': napr, 'sut': sut, 'brief_raw': os.path.join(LOGS, itog), 'prior': 4, 'srok': '', 'istochnik': 'dorogi-0530', 'zakryta': False, 'tekst_otbora': sut})
    return res, bez_z


def kand_plan(z0, put, napr):
    """План Z0 (`plan.md`): строки таблицы «| № | Шаг | Проверка | Оценка |» → `Z0-s<№>`; приоритет первых двух шагов выше."""
    res = []
    p = os.path.join(LOGS, put)
    try:
        tekst = open(p, encoding='utf-8').read()
    except OSError:
        return res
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
                            'istochnik': f'plan {z0}', 'zakryta': False,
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
    if len(sut) > mesto:
        sut = sut[:mesto - 1].rstrip() + '…'
    return nach + sut + konec


STAROST_SUT = 3     # реестр zadachi.tsv давно не обновлялся: задача, чей бриф не менялся дольше этого, считается неподтверждённой


def otobrat(kand, zhivye=None, vzyatye=frozenset(), zakrytye=frozenset(), napr_reestr=None, napr_filtr=None, po=5, teper_ts=None):
    """→ (polozhit [kand + 'tekst'], otsecheno [(z, источник, причина)]). Порядок причин: закрыта → взята окном → закрыта в ХОД → направление → нет брифа → устарел бриф → требует владельца → длина → дубль → лимит."""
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
        elif vo_mnozhestve(z, zakrytye):
            ots.append((z, ist, 'в ХОД за 6 ч сдана/закрыта'))
        elif not nap or not nap.isdigit() or int(nap) not in Q.NAPR:
            ots.append((z, ist, 'направление неизвестно'))
        elif napr_filtr and str(napr_filtr) != nap:
            continue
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
        kand += kand_plan(z0, put, nr.get(z0, ''))
    kand += kand_plan_zadach()
    return kand, nr, bez_z


# ───────── очередь ─────────
def ssh(args, vyvod=None):
    """Команда очереди на router через ssh-CLI. → (rc, stdout)."""
    kom = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', ROUTER, shlex.join([CLI] + list(args))]
    r = subprocess.run(kom, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout


def zhivye_z(ssh_run=None):
    """Множество Z, уже лежащих в очереди (любое состояние); None — очередь недоступна (дубли не проверены)."""
    try:
        if Q.dostupna():
            return {r['z'] for r in Q.spisok(Q.otkryt())}
        rc, out = (ssh_run or ssh)(['spisok', '--json'])
        if rc != 0:
            return None
        return {r['z'] for r in json.loads(out)}
    except Exception:  # noqa: BLE001
        return None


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
    zhiv = zhivye_z()
    pol, ots = otobrat(kand, zhivye=zhiv, vzyatye=vz, zakrytye=zk, napr_reestr=nr, napr_filtr=napr, po=po)
    if '--json' in a:
        print(json.dumps({'polozhit': pol, 'otsecheno': ots}, ensure_ascii=False))
    else:
        if zhiv is None:
            print('❗ очередь недоступна — дубли НЕ проверены')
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
