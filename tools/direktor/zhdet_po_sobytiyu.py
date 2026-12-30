#!/usr/bin/env python3
"""Z180-ochered-s22 (c7; директор 21:25 по Astra п.2): автоматический zhdet по ПОДТВЕРЖДЁННОМУ событию, снятие по его исходу, освобождение подтверждённых отказов, снятие дублей, строка «взято N: в работе M, ждёт K с причиной, без причины L».

Зачем. «Взята» не значит «в работе»: окно ждёт сборку c1, влив или срок, но `zhdet` не поставило — задача держит окно и портит счёт (перекос 19:46: a15 держал 9 «vzyata»; у a16 в сверке 13 из 54 «числились зря»). Код ставит и снимает пометку сам, но только по событию, которое можно показать.

Что делает (одна функция `zhdet_po_sobytiyu`, очередь пишет только при `pishem=True`; в сухой пробе — только чтение и «сухо: …»):
  1. СТАВИТ zhdet (`авто: …`) взятой задаче без пометки, если подтверждено ожидание:
     а) файл c1 `ochered-zhdut-c1.tsv`: в строке пачки (колонка zadacha) есть эта Z, а имя окна — слово в колонке kto, статус `zhdet`, `zhdet-priemki` или `v-sborke` → «ждёт сборную c1 (статус, SHA)»; `v-main` у той же пары → событие уже исполнено, не ставим;
     б) ХОД: СВОЯ строка окна за 3 часа со словом «ЖДУ» и сроком «до ЧЧ:ММ» (срок впереди, не дальше 12 ч), в строке есть эта Z или у окна ровно одна взятая без пометки задача → «ЖДУ до ЧЧ:ММ — …».
  2. СНИМАЕТ только свою пометку (`авто: …` — чужую `zhdet` окна не трогает): для «ждёт сборную c1» — пара получила `v-main` (или SHA уже в main по `v_main(sha)`); для «ЖДУ до ЧЧ:ММ» — срок прошёл. Окну одна строка «Z: ждёте больше нечего — продолжайте»; не снялось (у окна уже другая активная) — пометка остаётся, повтор на следующем обходе.
  3. ОСВОБОЖДАЕТ (`osvobodit`, автор `obhod`) взятую задачу, у которой САМО окно написало в `zhdet` отказ, после которого её должен делать другой — причина НАЧИНАЕТСЯ с него («не моя», «не беру/не берусь», «не делать/не делаю», «не c7: это a7», «автор … — я», «приёмка своего этапа нельзя»; `OTKAZ`); а если задача БОЛЬШЕ НЕ НУЖНА («снята решением…», «остановлена», «отпала», «разделена», «передана <окно>», «выдала автору… передано cN»; `OTKAZ_SNYAT`) — освобождает и тут же СНИМАЕТ (`snyat`), в выдачу она не попадает, и пометке ≥ 10 мин (окно может передумать); не больше 5 за обход; строка в ХОД директору.
  4. СНИМАЕТ ДУБЛИ: две и более ГОТОВЫЕ задачи одного направления с одинаковым текстом (≥ 40 знаков) — остаются младшая по номеру записи, остальные `snyat` с причиной «дубль <Z>»; не больше 3 за обход.
  5. Простой окна задачу НЕ освобождает и zhdet не ставит: причина всегда событие из пп.1–3.
Освобождение и снятие дублей включаются файлом `~/.local/state/remlab/zhdet-avto.txt` (`on`); без файла — «сухо: освободил бы…» (zhdet по пп.1–2 обратим окном и работает всегда).
Отчёт `otchet_vzyatyh`: взято N: в работе M (нет пометки, признак работы ≤ 60 мин: событие очереди или своя строка окна с Z в ХОД), ждёт K с причиной (zhdet), без причины L (нет пометки и признака)."""
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402

VKL = '~/.local/state/remlab/zhdet-avto.txt'
SVOE = 'авто: '      # метка пометок, поставленных этим кодом: только их он и снимает
ZHDU_HOD_MIN = 180
ZHDU_SROK_MAX_MIN = 12 * 60
OTKAZ_MIN = 10
OSVOBODIT_MAX = 5
DUBLI_MAX = 3
DUBL_DLINA = 40
PRIZNAK_MIN = 60
OZHIDANIE = ('zhdet', 'zhdet_priemki', 'v_sborke')
# Отказ окна, после которого задачу ДЕЛАЕТ ДРУГОЙ ИСПОЛНИТЕЛЬ ПО ЭТОЙ ЖЕ Z — освободить (снова в выдачу): «не моя», «не беру», «не делаю», «автор — я», приёмка своего.
# «передана <окно>» и «выдала автору … передано cN» сюда НЕ входят: у них задачу уже ведёт/сдало другое окно или есть принятый двойник — в выдачу вернуть = дубль (s22, 00:00 31.12: Z163-priemka-etap4, -etap7-etap8).
OTKAZ = re.compile(r'(?i)^\W*(?:не\s+моя\b|не\s+моё|не\s+беру\b|не\s+берусь'
                   r'|не\s+дела(?:ть|ю)\b|не\s+[a-z]\d+\b|автор\b[^;]{0,40}[—-]\s*(?:я|[a-z]\d+)\b|ошибка\s+очереди:\s+приёмка\s+своего)')
# Задача больше НЕ НУЖНА этой очереди (решение/остановка/разбита/отпала/передана другому окну/выдана автору) — в выдачу возвращать нельзя: снять (`snyat`), в журнале остаётся (a12, 30.12 22:0x; r13 31.12 00:00).
OTKAZ_SNYAT = re.compile(r'(?i)^\W*(?:снят[аоы]?\s+решением|остановлен[аоы]?\b|отпала\b|разделена\b|передан[аоы]?\b|(?:очередь\s+)?выдала\s+автору)')
RE_SHA = re.compile(r'(?<![0-9A-Za-z])[0-9a-f]{7,40}(?![0-9A-Za-z])')
RE_Z = re.compile(r'(?<![\w-])(Z\d[A-Za-z0-9]*(?:-[A-Za-z0-9]+)*)')
RE_SROK = re.compile(r'(?i)\bдо\s+(\d{1,2}):(\d{2})')
RE_ZHDU = re.compile(r'(?<![\w])ЖДУ(?![\w])')


def vkl_avto(put=None):
    """True — файл содержит ровно «on» (освобождение и снятие дублей включены)."""
    try:
        return open(os.path.expanduser(put or VKL), encoding='utf-8').read().strip().lower() == 'on'
    except OSError:
        return False


def razbor_c1(tekst):
    """Вывод SB_KOM (@@@MTIME/@@@PUT/@@@NET + файл c1) → список dict(sha, kto, zs, status) по ВСЕМ строкам (в т. ч. v-main и zhdet-priemki). Непонятные строки пропускаются."""
    rows = []
    for ln in (tekst or '').splitlines():
        if ln.startswith('@@@') or not ln.strip() or ln.lstrip().startswith('#'):
            continue
        p = [x.strip() for x in ln.split('\t')]
        if len(p) < 5 or p[0].lower() in ('sha', ''):
            continue
        st_ = re.sub(r'[\s:_-]*\d+\s*$', '', p[4].lower()).strip().replace('-', '_').replace(' ', '_')
        rows.append(dict(sha=p[0][:9], kto=p[1], zs={z.upper() for z in RE_Z.findall(p[2])}, status=st_, polnyj=p[0], hhmm=p[3]))
    return rows


def _sobytiya_zadachi(c, z):
    """→ (текст последней сдачи | None, время возврата после неё | None): сдачи и возвраты задачи из журнала очереди."""
    sdacha = vozvrat = None
    for r in c.execute("SELECT dejstvie, t, tekst FROM sobytiya WHERE z=? AND dejstvie IN ('sdana', 'vozvrashchena') ORDER BY id", (z,)):
        if r['dejstvie'] == 'sdana':
            sdacha, vozvrat = r['tekst'] or '', None
        else:
            vozvrat = int(r['t'])
    return sdacha, vozvrat


def _data_londona(t):
    from zoneinfo import ZoneInfo
    return datetime.datetime.fromtimestamp(t, ZoneInfo('Europe/London')).date()


def _c1_aktualnye(c1, c, z, teper):
    """Строка c1-файла про задачу — событие окна, только если её SHA совпадает с последней сдачей этой задачи (когда в тексте сдачи SHA есть) и она новее последнего возврата
    (время строки — ЧЧ:ММ того же дня по Лондону; возврат не сегодня или время не читается — строка не новее). Иначе игнорируем: пачка уже не про окно (его вернули на правку).
    Строки других Z и задачи без сдач/возвратов — без изменений."""
    sdacha, vozvrat = _sobytiya_zadachi(c, z)
    if sdacha is None and vozvrat is None:
        return c1
    tokeny = set(RE_SHA.findall((sdacha or '').lower()))
    zz = z.upper()
    res = []
    for r in c1:
        if zz in r['zs']:
            p = r['polnyj'].lower()
            if tokeny and not any(t.startswith(p) or p.startswith(t) for t in tokeny):
                continue      # SHA строки — не из последней сдачи этой задачи
            if vozvrat is not None:
                m = re.search(r'(\d{1,2}):(\d{2})', r.get('hhmm') or '')
                if not m or _data_londona(vozvrat) != _data_londona(teper) or int(m.group(1)) * 60 + int(m.group(2)) < O.minuta_londona(vozvrat):
                    continue      # строка старше возврата: про прежнюю сдачу
        res.append(r)
    return res


def _slovo(imya):
    return re.compile(r'(?<![\w-])' + re.escape(imya) + r'(?![\w-])', re.I)


def _sobytie_c1(c1, okno, z, v_main=None):
    """→ ('zhdet', sha, status) | ('v_main', sha, '') | None: что c1-файл говорит про пару окно+Z."""
    rx = _slovo(okno)
    zz = z.upper()
    najdeno = [r for r in c1 if zz in r['zs'] and rx.search(r['kto'])]
    for r in najdeno:
        if r['status'] == 'v_main' or (v_main and r['status'] != 'v_main' and v_main(r['polnyj'])):
            return ('v_main', r['sha'], '')
    for r in najdeno:
        if r['status'] in OZHIDANIE:
            return ('zhdet', r['sha'], r['status'])
    return None


def _avtor_okno(ln, okno):
    """Строка ХОД написана самим окном: после времени имя окна (с «[рабочий », «ХОД » спереди) целым словом."""
    m = O.HOD_VREMYA.match(ln.strip())
    if not m:
        return None
    ostatok = ln.strip()[m.end():]
    imena = {okno, re.sub(r'w\d+$', '', okno)}
    rx = re.compile(r'^\W*(?:рабочий\s+|ХОД\s+)?(?:' + '|'.join(re.escape(n) for n in sorted(imena)) + r')(?![\w-])', re.I)
    return ostatok if rx.match(ostatok) else None


def _min_nazad(ln, seichas):
    m = O.HOD_VREMYA.match(ln.strip())
    return (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440 if m else None


def _sobytie_hod(hod_tekst, okno, z, odna_zadacha, seichas):
    """→ (срок 'ЧЧ:ММ', текст) | None: СВОЯ строка окна за ZHDU_HOD_MIN мин со словом «ЖДУ» и сроком впереди; Z в строке или у окна единственная взятая."""
    luchshaya = None
    zz = z.upper()
    for ln in (hod_tekst or '').splitlines():
        ost = _avtor_okno(ln, okno)
        nazad = _min_nazad(ln, seichas)
        if ost is None or nazad is None or nazad > ZHDU_HOD_MIN or not RE_ZHDU.search(ost):
            continue
        ms = RE_SROK.search(ost)
        if not ms:
            continue
        srok = int(ms.group(1)) * 60 + int(ms.group(2))
        vpered = (srok - seichas) % 1440
        if not (0 < vpered <= ZHDU_SROK_MAX_MIN):
            continue
        zs = {x.upper() for x in RE_Z.findall(ost)}
        if not (zz in zs or (not zs and odna_zadacha)):      # в строке названа другая Z — это ожидание другой задачи
            continue
        luchshaya = (f'{int(ms.group(1)):02d}:{ms.group(2)}', re.sub(r'\s+', ' ', RE_SROK.sub('', ost.split('ЖДУ', 1)[-1], count=1)).strip(' ·:—-')[:80])
    return luchshaya


def _srok_proshel(prichina, seichas):
    ms = RE_SROK.search(prichina or '')
    if not ms:
        return False
    return (seichas - (int(ms.group(1)) * 60 + int(ms.group(2)))) % 1440 < 12 * 60


def _priznak_raboty(c, Q, r, hod_tekst, seichas, teper):
    """Есть ли признак работы у взятой без пометки задачи: событие очереди ≤ PRIZNAK_MIN или своя строка окна с Z в ХОД за PRIZNAK_MIN."""
    ev = c.execute("SELECT t FROM sobytiya WHERE z=? ORDER BY id DESC LIMIT 1", (r['z'],)).fetchone()
    if ev and (int(teper) - int(ev['t'])) // 60 < PRIZNAK_MIN:
        return True
    rz = _slovo(r['z'])
    for ln in (hod_tekst or '').splitlines():
        ost = _avtor_okno(ln, Q.kto_norm(r['ispolnitel']))
        nazad = _min_nazad(ln, seichas)
        if ost is not None and nazad is not None and nazad <= PRIZNAK_MIN and rz.search(ost):
            return True
    return False


def otchet_vzyatyh(c, Q, hod_tekst, teper):
    """→ dict(n, rabota, zhdet, bez, spisok=[(okno, z, kategoriya, prichina)]), строка. Только чтение."""
    seichas = O.minuta_londona(teper)
    res = dict(n=0, rabota=0, zhdet=0, bez=0, spisok=[])
    for r in c.execute("SELECT * FROM zadachi WHERE sost='vzyata' ORDER BY ispolnitel, id"):
        if Q.eto_priemka(c, r['z']):
            continue
        res['n'] += 1
        if (r['zhdet_prichina'] or '').strip():
            kat = 'zhdet'
        elif _priznak_raboty(c, Q, r, hod_tekst, seichas, teper):
            kat = 'rabota'
        else:
            kat = 'bez'
        res[kat] += 1
        res['spisok'].append((r['ispolnitel'], r['z'], kat, (r['zhdet_prichina'] or '')))
    res['stroka'] = f'взято {res["n"]}: в работе {res["rabota"]}, ждёт {res["zhdet"]} с причиной, без причины {res["bez"]}'
    return res


def zhdet_po_sobytiyu(stroki, hod_tekst, c1_tekst, teper, Q, c, zapusk=None, pishem=True, vkl=None, v_main=None):
    """→ [dict(deistvie, okno, z, itog, hod)]: что сделано (в сухой пробе — «сухо: …»). deistvie: zhdet | snyat_zhdet | osvobodit | snyat_otkaz | snyat_dubl."""
    if not hod_tekst:
        return []
    seichas = O.minuta_londona(teper)
    c1 = razbor_c1(c1_tekst)
    avto = bool(vkl) if vkl is not None else vkl_avto()
    okna = {}
    for s in stroki:
        okna.setdefault(Q.kto_norm(O.korotkoe(s['okno'])), s)
    out = []
    vzyatye = [r for r in c.execute("SELECT * FROM zadachi WHERE sost='vzyata' ORDER BY id").fetchall() if not Q.eto_priemka(c, r['z'])]
    bez_zhdet = {}
    for r in vzyatye:
        if not (r['zhdet_prichina'] or '').strip():
            bez_zhdet.setdefault(Q.kto_norm(r['ispolnitel']), []).append(r)
    osvobozhdeno = 0
    for r in vzyatye:
        kto = Q.kto_norm(r['ispolnitel'])
        pr = (r['zhdet_prichina'] or '').strip()
        z = r['z']
        c1z = _c1_aktualnye(c1, c, z, teper) if c1 else c1      # строки c1, которые ещё про последнюю сдачу этой задачи (после возврата на правку — старые не считаются)
        if pr.startswith(SVOE.strip()):      # своя пометка — снимаем по исходу события
            snyat = False
            if 'ждёт сборную c1' in pr:      # файл c1 недоступен/пуст — не снимаем; есть строки, а ожидающей по паре нет (v-main, исправления, строка убрана, возврат) — ждать нечего
                snyat = bool(c1) and (_sobytie_c1(c1z, kto, z, v_main) or ('', '', ''))[0] != 'zhdet'
            elif 'ЖДУ до' in pr:
                snyat = _srok_proshel(pr, seichas)
            if snyat:
                out.append(_snyat_zhdet(c, Q, r, kto, okna.get(kto), zapusk, pishem, teper, pr))
            continue
        if pr:      # чужая пометка окна: только подтверждённый отказ → освободить
            if (OTKAZ.search(pr) or OTKAZ_SNYAT.search(pr)) and (int(teper) - int(r['shag_t'] or 0)) // 60 >= OTKAZ_MIN and osvobozhdeno < OSVOBODIT_MAX:
                osvobozhdeno += 1
                if OTKAZ.search(pr):
                    out.append(_osvobodit(c, Q, r, kto, pr, pishem and avto, teper))
                else:
                    out.append(_snyat_otkaz(c, Q, r, kto, pr, pishem and avto, teper))
            continue
        ev = _sobytie_c1(c1z, kto, z, v_main)
        prichina = None
        if ev and ev[0] == 'zhdet':
            prichina = f'{SVOE}ждёт сборную c1 ({ev[2].replace("_", "-")}, {ev[1]})'
        elif not (ev and ev[0] == 'v_main'):
            h = _sobytie_hod(hod_tekst, kto, z, len(bez_zhdet.get(kto, [])) == 1, seichas)
            if h:
                prichina = f'{SVOE}ЖДУ до {h[0]}' + (f' — {h[1]}' if h[1] else '')
        if prichina:
            row = dict(deistvie='zhdet', okno=kto, z=z, itog='', hod=None)
            if pishem:
                try:
                    Q.zhdet(c, z, kto, prichina, teper=int(teper))
                    row['itog'] = f'zhdet поставлен: {prichina}'
                except Q.OcheredError as e:
                    row['itog'] = f'не поставлен: {e}'
            else:
                row['itog'] = f'сухо: поставил бы zhdet: {prichina}'
            out.append(row)
    out += _snyat_dubli(c, Q, pishem and avto, teper)
    return out


def _snyat_zhdet(c, Q, r, kto, s, zapusk, pishem, teper, prichina):
    z = r['z']
    row = dict(deistvie='snyat_zhdet', okno=kto, z=z, itog='', hod=None)
    if not pishem:
        row['itog'] = f'сухо: снял бы {prichina}'
        return row
    try:
        Q.zhdet(c, z, kto, '', teper=int(teper))
    except Q.OcheredError as e:
        row['itog'] = f'не снято: {e}'
        return row
    row['itog'] = 'zhdet снят'
    if s is not None and zapusk is not None:
        rc = zapusk(s['mashina'], O.komanda_pinka(s['okno'], f'[служебная] {z}: ожидание закончилось ({prichina.replace(SVOE, "")}). Ждёте больше нечего — продолжайте работу или сдайте (`ochered-rabochih sdat {z} --kto {kto} <результат>`).', zanyato_ok=True), '')
        row['itog'] += ', окну написано' if rc == 0 else f', окну не дошло (код {rc})'
    return row


def _osvobodit(c, Q, r, kto, pr, pishem, teper):
    z = r['z']
    row = dict(deistvie='osvobodit', okno=kto, z=z, itog='', hod=None)
    if not pishem:
        row['itog'] = f'сухо: освободил бы — окно само написало «{pr[:60]}»'
        return row
    try:
        Q.osvobodit(c, z, 'obhod', f'авто: подтверждённый отказ окна — {pr[:80]}', teper=int(teper))
    except Q.OcheredError as e:
        row['itog'] = f'не освобождена: {e}'
        return row
    row['itog'] = 'освобождена'
    row['hod'] = f'АВТО-ОСВОБОЖДЕНА {z}: окно {kto} само написало «{pr[:70]}» — снова в готовых'
    return row


def _snyat_otkaz(c, Q, r, kto, pr, pishem, teper):
    """Окно написало, что задача остановлена/снята решением/разделена/отпала: освободить окно и тут же СНЯТЬ задачу — в выдачу она не попадает (обход один процесс, выдача идёт после).
    Снять не вышло — ❗ строка с состоянием «готова, но не снята» (задачу видит выдача — разобрать руками)."""
    z = r['z']
    row = dict(deistvie='snyat_otkaz', okno=kto, z=z, itog='', hod=None)
    if not pishem:
        row['itog'] = f'сухо: снял бы — окно само написало «{pr[:60]}» (в выдачу не вернулась бы)'
        return row
    prichina = f'авто: окно {kto} само написало «{pr[:70]}» — задача больше не нужна'
    try:
        Q.osvobodit(c, z, 'obhod', prichina, teper=int(teper))
    except Q.OcheredError as e:
        row['itog'] = f'не снята: {e}'
        return row
    try:
        Q.snyat(c, z, 'obhod', prichina, teper=int(teper))
    except Q.OcheredError as e:
        row['itog'] = f'❗ освобождена, но не снята: {e}'
        row['hod'] = f'❗ АВТО-СНЯТИЕ {z} НЕ ДОВЕДЕНО: окно {kto} написало «{pr[:60]}», задача вернулась в готовые, снять не вышло ({e}) — снимите вручную: ochered-rabochih snyat {z}'
        return row
    row['itog'] = 'снята'
    row['hod'] = f'АВТО-СНЯТА {z}: окно {kto} само написало «{pr[:70]}» — задача больше не нужна, в выдачу не вернулась'
    return row


def _snyat_dubli(c, Q, pishem, teper):
    gruppy = {}
    for r in c.execute("SELECT * FROM zadachi WHERE sost='gotova' ORDER BY id").fetchall():
        if Q.eto_priemka(c, r['z']):
            continue
        tx = re.sub(r'\s+', ' ', r['tekst'] or '').strip()
        if len(tx) >= DUBL_DLINA:
            gruppy.setdefault((r['napr'], tx), []).append(r)
    out = []
    for lst in gruppy.values():
        for dub in lst[1:]:
            if len(out) >= DUBLI_MAX:
                return out
            row = dict(deistvie='snyat_dubl', okno='', z=dub['z'], itog='', hod=None)
            if not pishem:
                row['itog'] = f'сухо: снял бы дубль {lst[0]["z"]}'
            else:
                try:
                    Q.snyat(c, dub['z'], 'obhod', f'дубль {lst[0]["z"]}: текст совпадает', teper=int(teper))
                    row['itog'] = f'снята как дубль {lst[0]["z"]}'
                    row['hod'] = f'АВТО-СНЯТА {dub["z"]}: дубль {lst[0]["z"]} (текст задачи совпадает, направление {dub["napr"]})'
                except Q.OcheredError as e:
                    row['itog'] = f'не снята: {e}'
            out.append(row)
    return out


def zhdet_obhoda(stroki, hod_tekst, zapusk, zapusk_vyvod, teper, suho=False):
    """Обёртка для main: очередь только на router; сбой — в строку, обход идёт дальше. → (строки, строка отчёта | None, ошибка | None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None, None
        import signal_sbornoj as SS
        rc, c1 = zapusk_vyvod('pakardev', SS.SB_KOM, '') if zapusk_vyvod else (1, '')
        c = Q.otkryt_chtenie() if suho else Q.otkryt()
        rows = zhdet_po_sobytiyu(stroki, hod_tekst, c1 if rc == 0 else '', teper, Q, c, zapusk=zapusk, pishem=not suho)
        return rows, otchet_vzyatyh(c, Q, hod_tekst, teper)['stroka'], None
    except Exception as e:      # noqa: BLE001
        return [], None, f'{type(e).__name__}: {e}'[:200]
