#!/usr/bin/env python3
"""СИГНАЛ ЗАЛИВКИ (Z180-f3-avtosbornaya; владелец TG 1090/1096, 30.12; Astra: otvet.md в папке astra-n1-sbornaya (30.12); план — .memory_bank/plans/ai-direktor-ochered-sistema-01.md).

ЗАЧЕМ. Готовые пачки копятся в очереди c1, а их залив в main — одна сборная; пока она не собрана, окна и ведущие не знают, что делать с пачкой (дробят, пересобирают, шлют повторно), а директор — что пора звать сборную.
Код считает очередь c1 и сам сигналит; собирает и пушит ТОЛЬКО c1 (исполнитель заливки один).

ИСТОЧНИК. Файл c1 `ochered-zhdut-c1.tsv` (одна константа SB_FAJLY, читается на pakardev): строка на пачку, колонки через TAB:
  sha · kto (автор или автор/ведущий) · zadacha (первая Z… — ключ пачки) · prinyato_HHMM (Лондон) · status: zhdet | zhdet-priemki и zhdet-ispravleniya (не считаем) | v-main | [v-sborke N | konflikt | ci-krasnyj — когда c1 начнёт их писать]
Пачка = принятая задача окна (один диапазон SHA). Заголовок и «#…» пропускаются; непонятная строка — в счётчик ошибок формата. Файла нет, а в ХОД за час есть «В ОЧЕРЕДЬ c1» (старше SB_LAG_MIN мин
и новее файла) — ❗ «очередь c1 не ведётся» (ХОД — только для этого, считать по нему пачки нельзя).

ПОРОГИ (Astra). Ждущие = состояние zhdet (в сборке v_sborke — не ждут, но сборная дольше SB_ZAVISLA_MIN мин от первого вида — «зависла»).
  уровень 1: ≥4 ждущих ИЛИ старшая ≥15 мин — строка c1 «пора собирать» (он запускает сам) + шаблон окнам-авторам и их ведущим (раз на пачку);
  уровень 2: ≥8 ИЛИ ≥30 мин — ❗ директору (раз при переходе, повтор через 30 мин);
  конфликты: ≥3 или один >30 мин (от первого вида) — ❗ директору; ведущему автора — «пачка вернулась» (раз на пачку);
  снятие: уровень падает только после двух обходов подряд ниже (гистерезис: ≤3 ждущих и <15 мин → 0).
Окно с ждущей пачкой при уровне ≥1 — «ждёт сборную»: лестница простоя (6/12/20) для него не идёт, пока пачка не v_main/konflikt.

ОБЩАЯ ПАЧКА ДИРЕКТОРА (Z180-ochered-s56; Astra S52, владелец TG 1469): отдельное условие auto_batch — ровно «≥ SB_AUTO_N (6) РАЗНЫХ ждущих пачек, каждая СТАРШЕ SB_AUTO_MIN (60) мин» (60 мин — ещё нет, 61 — да; 5 старых + 20 свежих не запускают;
одна пачка в двух строках — одна). Ранние пороги c1 (≥4 / ≥15 мин) остаются как были. В auto_batch не идут: `zhdet-N` (c1 уже расписал на сборную N), v-main, «ждёт приёмки/исправления», пачка без разобранного времени. Если c1 уже собирает (есть `v-sborke`) — не запускаем.
Время пачки — «ЧЧ:ММ» (как у c1) или «ГГГГ-ММ-ДД ЧЧ:ММ» по Лондону (точный возраст за полночь и больше суток). Резервирование под одним номером, запись в файл c1 и объявление — avtosborka_c1.avto_obhoda; здесь — только условие, номер и тексты.

ЧЕГО НЕТ. Не собирает, не пушит, не добавляет окон; --bez-pinkov и `--sbornaya-suho ФАЙЛ [ЧЧ:ММ]` показывают всё без отправки и без записи состояния. Тесты — tools/ops/tests/test_signal_sbornoj.py."""
import copy
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402

SB_FAJLY = '~/remlab-logs/ochered-zhdut-c1.tsv ~/remlab-logs/T-*/ochered-zhdut-c1.tsv'      # ОДНА константа пути (c1 кладёт файл; формат сверяет r13)
SB_KOM = ('f=$(ls -t ' + SB_FAJLY + ' 2>/dev/null | head -1); if [ -n "$f" ] && [ -f "$f" ]; then echo "@@@MTIME $(stat -c %Y "$f")"; echo "@@@PUT $f"; cat "$f"; else echo "@@@NET"; fi')
SB_ISPOLNITEL = 'c1'
SB_N1, SB_MIN1 = 4, 15          # сборная: ≥4 пачек или старшая ≥15 мин
SB_N2, SB_MIN2, SB_MIN2_SBORKA = 8, 30, 45      # ❗ директору: ≥8 пачек или старшая ≥30 мин (сборки нет) / ≥45 мин (сборка идёт нормально) — Astra high
SB_KONF_N, SB_KONF_MIN = 3, 30  # ❗ конфликты
SB_SNYATIE = 2                  # обходов подряд ниже порога — снятие
SB_POVTOR_MIN = 30              # повтор ❗ и строки c1 без улучшения
SB_ZAVISLA_MIN = 45             # сборная в v_sborke дольше — зависла (Astra high: 45 мин)
SB_LAG_MIN = 10                 # строка «В ОЧЕРЕДЬ c1» в ХОД старше 10 мин, а файл её не отразил — «не ведётся»
SB_HOD_MIN = 60
SB_NE_VEDETSYA_RAZ_MIN = 30
SB_STARYJ_MIN = 15              # файл c1 не обновлялся дольше — «очередь c1 не ведётся», пустой очередью НЕ считаем (Astra high)
SB_VPERED_MIN = 5               # время пачки в файле впереди минуты обхода не больше чем на столько — гонка часов/округления, возраст 0
SB_POLSUTOK_MIN = 12 * 60       # впереди больше 12 ч — это «вчера» через полночь (23:50 при «сейчас» 00:10 = 20 мин)
SB_POPYTOK = 6                  # пинков одному окну на одну пачку, потом считаем «не дошло»
SB_AUTO_N, SB_AUTO_MIN = 6, 60  # Z180-ochered-s56: общая пачка директора — ≥6 разных ждущих пачек, каждая СТАРШЕ 60 мин (строго: 60 — нет, 61 — да)
SB_AUTO_MAKS = 6                # в одну общую пачку — не больше (то же, что avtosborka_c1.MAKS_V_SBORNOJ); старейшие первыми
RE_DATA_VREMYA = re.compile(r'(\d{4})-(\d{2})-(\d{2})[ T](\d{1,2}):(\d{2})')      # время с датой: «2026-12-31 20:15» (Лондон)
SOSTOYANIYA = ('zhdet', 'v_sborke', 'konflikt', 'ci_krasnyj', 'v_main')
SOSTOYANIYA_NE_CHITAT = ('zhdet_priemki', 'zhdet_ispravleniya')      # ещё без приёмки / вернули автору — в «ждут сборную» не считаем      # ci_krasnyj — красный CI: пачка сразу возвращается на разбор (строка ведущему автора)
RE_VREMYA = re.compile(r'(\d{1,2}):(\d{2})')
RE_Z = re.compile(r'\b(Z[A-Za-z0-9.]*(?:-[A-Za-z0-9.]+)*)')
RE_V_OCHERED = re.compile(r'(?i)\bв\s+очеред[ьи]\s+c1\b')
SHABLON = '⏳ Ждём сборную c1. Пачку {x} не дробить, не пересобирать и повторно не отправлять. Берите следующую независимую задачу.'


def razbor_tsv(tekst):
    """Вывод SB_KOM → dict(est, mtime, put, rows, oshibki). Нет файла (@@@NET) — est False."""
    res = dict(est=False, mtime=None, put='', rows=[], oshibki=[])
    for ln in (tekst or '').splitlines():
        if ln.startswith('@@@NET'):
            return res
        if ln.startswith('@@@MTIME'):
            try:
                res['mtime'] = float(ln.split()[1])
                res['est'] = True
            except (IndexError, ValueError):
                pass
            continue
        if ln.startswith('@@@PUT'):
            res['put'] = ln[6:].strip()
            continue
        if not ln.strip() or ln.lstrip().startswith('#'):
            continue
        p = [x.strip() for x in ln.split('\t')]
        if p[0].lower() in ('sha', ''):
            continue
        if len(p) < 5:
            res['oshibki'].append(ln.strip()[:80])
            continue
        st_ = p[4].lower()
        mn = re.search(r'(\d+)\s*$', st_)
        baza = re.sub(r'[\s:_-]*\d+\s*$', '', st_).strip().replace('-', '_').replace(' ', '_')
        if baza in SOSTOYANIYA_NE_CHITAT:
            continue
        if baza not in SOSTOYANIYA:
            res['oshibki'].append(ln.strip()[:80])
            continue
        mz = RE_Z.search(p[2])
        m = RE_VREMYA.search(p[3])
        okna = [x for x in re.split(r'[/\s]+', p[1]) if x]
        res['rows'].append(dict(polnyj=p[0], versiya=(p[5] if len(p) > 5 else ''), abs_t=epoha_londona(p[3]), pachka=(mz.group(1) if mz else p[0][:9]), okno=O.korotkoe(okna[0]) if okna else '', z=(mz.group(1) if mz else ''), sha=p[0][:9],
                                t=(int(m.group(1)) * 60 + int(m.group(2))) if m else None, sost=baza, sborka=(mn.group(1) if mn else ''), prichina=''))
    res['est'] = res['est'] or bool(res['rows'] or res['oshibki'])
    return res


def epoha_londona(tekst):
    """«2026-12-31 20:15» (Лондон) → секунды Unix; без даты или не разобрано — None."""
    m = RE_DATA_VREMYA.search(tekst or '')
    if not m:
        return None
    try:
        from zoneinfo import ZoneInfo
        import datetime
        g = [int(x) for x in m.groups()]
        return datetime.datetime(g[0], g[1], g[2], g[3], g[4], tzinfo=ZoneInfo('Europe/London')).timestamp()
    except (ValueError, OverflowError):
        return None


def vozrast_pachki_abs(teper, abs_t):
    """Минут с приёма пачки по времени с датой. Впереди обхода ≤ SB_VPERED_MIN мин — 0 (гонка часов), дальше — None (время из будущего)."""
    d = int((teper - abs_t) // 60)
    if d >= 0:
        return d
    return 0 if d >= -SB_VPERED_MIN else None


def vozrast_pachki(seichas, t):
    """Минут с приёма пачки (оба — минуты суток по Лондону). Со знаком: впереди ≤ SB_VPERED_MIN мин — 0 (штатная гонка, не 1439 мин); впереди от 5 мин до 12 ч — время из будущего, None;
    впереди больше 12 ч — вчерашняя пачка через полночь, возраст через круг суток."""
    d = seichas - t
    if d >= 0:
        return d
    if d >= -SB_VPERED_MIN:
        return 0
    if d > -SB_POLSUTOK_MIN:
        return None
    return d + 1440


def uroven_syroj(n, vozrast, sborka_idet=False, nz=SB_N1, mz=SB_MIN1, n2=SB_N2):
    """Уровень по порогам без памяти: 0 / 1 (≥4 или ≥15 мин) / 2 (≥8 или старшая ≥30 мин; если сборка идёт нормально — ≥45 мин). vozrast — мин старшей ждущей (None — нет ждущих)."""
    v = vozrast or 0
    return 2 if n >= n2 or v >= (SB_MIN2_SBORKA if sborka_idet else SB_MIN2) else 1 if n >= nz or v >= mz else 0


def histereziz(syroj, st):
    """Повышение — сразу, понижение — после SB_SNYATIE обходов подряд ниже текущего. st['uroven'], st['nizko']. → новый уровень."""
    tek = st.get('uroven', 0)
    if syroj >= tek:
        st['nizko'] = 0
        st['uroven'] = syroj
        return syroj
    st['nizko'] = st.get('nizko', 0) + 1
    if st['nizko'] >= SB_SNYATIE:
        st['nizko'] = 0
        st['uroven'] = syroj
    return st['uroven']


def _ne_vedetsya(hod_tekst, teper):
    """Файла нет, а в ХОД за последний час (не моложе SB_LAG_MIN мин — c1 ещё вносит) есть строка «В ОЧЕРЕДЬ c1». → текст причины | None."""
    seichas = O.minuta_londona(teper)
    for ln in (hod_tekst or '').splitlines():
        m = O.HOD_VREMYA.match(ln.strip())
        if not m or not RE_V_OCHERED.search(ln):
            continue
        v = (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440
        if v < SB_LAG_MIN or v > SB_HOD_MIN:
            continue
        return f'файла ochered-zhdut-c1.tsv нет, а в ХОД {m.group(1).zfill(2)}:{m.group(2)} строка «В ОЧЕРЕДЬ c1»'
    return None


def _ispolnitel(ved):
    for n, (m, ok) in sorted((ved or {}).items(), key=lambda kv: str(kv[0])):
        if O.korotkoe(ok) == SB_ISPOLNITEL:
            return n, m, ok
    return None


def _otpravit(zapusk, m, okno, tx, zanyato_ok, suho):
    """→ (доставлено, итог)."""
    if suho:
        return False, 'сухо: не шлём'
    try:
        rc = zapusk(m, O.komanda_pinka(okno, tx, zanyato_ok=zanyato_ok), '')
    except Exception as e:      # noqa: BLE001  один сбой ssh — «не дошло», остальные отправки и состояние не теряем
        return False, f'не дошло (исключение {type(e).__name__})'
    return rc == 0, 'отправлено' if rc == 0 else f'не дошло ({O.ITOG_KOD.get(rc, f"код {rc}")})'


def _soobshit(st, kluch, pachki, tekst_fn, zapusk, m, okno, zanyato_ok, suho, res, kto):
    """Раз на пачку: окно kluch ещё не знает про pachki → одна строка со всеми новыми. Не дошло — повтор в следующий обход (до SB_POPYTOK)."""
    opov = st.setdefault('opov', {})
    novye = [p for p in pachki if p not in opov.get(kluch, [])]
    if not novye:
        return
    pop = st.setdefault('popytki', {})
    tx = tekst_fn(novye)
    ok, itog = _otpravit(zapusk, m, okno, tx, zanyato_ok, suho)
    if not suho:
        pop[kluch] = pop.get(kluch, 0) + 1
        if ok or pop[kluch] >= SB_POPYTOK:
            opov[kluch] = list(opov.get(kluch, [])) + novye
            pop.pop(kluch, None)
            if not ok:
                itog += ' — больше не пытаюсь'
    res['adresaty'].append(dict(kto=kto, tekst=tx, itog=itog))


def avto_pachki(rows, st=None):
    """Z180-ochered-s56: условие общей пачки директора. rows — строки razbor_tsv с 'vozrast'; st — состояние сборной (счётчик номеров).
    → dict(uslovie, starye [старейшие первыми, ≤SB_AUTO_MAKS при запуске], vse_starye (число), zanyato (текст про сборку c1 или ''), zapusk, nomer).
    Берём пачки: статус `zhdet` БЕЗ номера (с номером c1 уже расписал сборную; у резерва директора тоже номер), не v-main (по первым 9 знакам SHA), возраст СТРОГО больше SB_AUTO_MIN, одна пачка (SHA) — один раз.
    zanyato: хоть одна `v-sborke` — c1 уже собирает, общую пачку не стартуем. nomer — следующий за самым большим номером в файле и в счётчике состояния."""
    st = st or {}
    vmain = {r['sha'] for r in rows if r['sost'] == 'v_main'}
    vidnye, starye = set(), []
    for r in rows:
        if r['sost'] != 'zhdet' or r['sborka'] or r['sha'] in vmain or r['sha'] in vidnye:
            continue
        vidnye.add(r['sha'])
        if r['vozrast'] is not None and r['vozrast'] > SB_AUTO_MIN:
            starye.append(r)
    starye.sort(key=lambda r: -r['vozrast'])
    nomera = [int(r['sborka']) for r in rows if str(r['sborka']).isdigit()] + [int(st.get('auto_posl', 0) or 0)]
    sbornye = sorted({r['sborka'] or '?' for r in rows if r['sost'] == 'v_sborke'})
    zanyato = ('c1 уже собирает сборную ' + ', '.join(sbornye)) if sbornye else ''
    uslovie = len(starye) >= SB_AUTO_N
    return dict(uslovie=uslovie, starye=starye[:SB_AUTO_MAKS], vse_starye=len(starye), zanyato=zanyato, zapusk=uslovie and not zanyato, nomer=max(nomera) + 1)


def tekst_obshchej(nomer, z_spisok):
    """Объявление: ХОД, ведущим и окнам-авторам (Astra S52)."""
    return (f'Директор собирает общую пачку №{nomer}: {", ".join(z_spisok)}. Ответственный за вливание — c1 (собирает по номеру {nomer}). Повторно эти SHA не отправлять, пачки не дробить и не пересобирать. Конфликты сообщу отдельно.')


def adresaty_obshchej(stroki, ved, pachki):
    """Кому объявлять: все ведущие (из ved) и окна-авторы пачек, которые есть среди живых. → [(ключ, машина, окно, подпись)] без повторов, ведущие первыми."""
    out, vidnye = [], set()
    for n, (m, ok) in sorted((ved or {}).items(), key=lambda kv: str(kv[0])):
        if (m, ok) not in vidnye:
            vidnye.add((m, ok))
            out.append((f'{m} {ok}', m, ok, f'ведущий №{n} {O.korotkoe(ok)}'))
    avtory = {r['okno'] for r in pachki if r.get('okno')}
    for s in stroki:
        if O.korotkoe(s['okno']) in avtory and (s['mashina'], s['okno']) not in vidnye:
            vidnye.add((s['mashina'], s['okno']))
            out.append((f'{s["mashina"]} {s["okno"]}', s['mashina'], s['okno'], f'окно {O.korotkoe(s["okno"])}'))
    return out


def sbornaya(zapusk, zapusk_vyvod, stroki, ved, hod, sost, teper, suho=False, fajl=None):
    """Один обход сигнала заливки. fajl — (текст вывода SB_KOM) для проб/тестов вместо чтения pakardev. Состояние — sost['sbornaya'] (пишется только без suho).
    → dict(stroki=[печать], dir=[(ключ, текст, raz_min)], adresaty=[dict(kto, tekst, itog)], ozhidayut={(машина, окно)}, uroven, ostalnoe…). Любая ошибка наверх — вызывающий ловит (sbornaya_obhoda)."""
    st = copy.deepcopy(sost.get('sbornaya')) if isinstance(sost.get('sbornaya'), dict) else {}
    res = dict(stroki=[], dir=[], adresaty=[], ozhidayut=set(), uroven=st.get('uroven', 0), syroj=0, rows=[], oshibki_formata=0)
    if fajl is None:
        rc, fajl = zapusk_vyvod('pakardev', SB_KOM, '')
        if rc != 0:
            res['stroki'].append(f'сборная: файл очереди c1 не прочитан (код {rc})')
            return res
    rez = razbor_tsv(fajl)
    res['oshibki_formata'] = len(rez['oshibki'])
    st_hod = None
    if rez['est'] and rez['mtime'] and teper - rez['mtime'] > SB_STARYJ_MIN * 60:      # устаревший файл — не пустая очередь: уровни и ожидания не трогаем, окна идут по лестнице
        st_hod = f'файл ochered-zhdut-c1.tsv не менялся {int((teper - rez["mtime"]) // 60)} мин (порог {SB_STARYJ_MIN})'
        res['stroki'].append(f'сборная: очередь c1 не ведётся — {st_hod}; уровни не пересчитываю')
        res['dir'].append(('sb-ne-vedetsya', f'❗ очередь заливки c1 не ведётся: {st_hod}; сигнал сборной слеп — c1 обновляет файл при каждой перемене пачки и не реже раза в {SB_STARYJ_MIN} мин', SB_NE_VEDETSYA_RAZ_MIN))
        return res
    if not rez['est']:
        st_hod = _ne_vedetsya(O.chitat_hod(zapusk_vyvod), teper)
    if st_hod:
        res['stroki'].append(f'сборная: очередь c1 не ведётся — {st_hod}')
        res['dir'].append(('sb-ne-vedetsya', f'❗ очередь заливки c1 не ведётся: {st_hod}; сигнал сборной слеп — c1 пишет файл при приёмке пачки и при «В MAIN»', SB_NE_VEDETSYA_RAZ_MIN))
    if not rez['est']:
        if not st_hod:
            res['stroki'].append('сборная: файла очереди c1 нет (в ХОД за час «В ОЧЕРЕДЬ c1» тоже нет) — сигнала нет')
        return res
    if rez['oshibki']:
        res['stroki'].append(f'сборная: строк не разобрано {len(rez["oshibki"])} (первая: «{rez["oshibki"][0]}»)')
        if not rez['rows']:
            res['dir'].append(('sb-format', f'❗ очередь заливки c1: файл {rez["put"] or "ochered-zhdut-c1.tsv"} не разобран ({len(rez["oshibki"])} строк, формат: sha · kto · zadacha · prinyato_HHMM · status) — сигнал сборной слеп', SB_NE_VEDETSYA_RAZ_MIN))
            return res
    seichas = O.minuta_londona(teper)
    rows = rez['rows']
    for r in rows:
        if r.get('abs_t') is not None:
            r['vozrast'] = vozrast_pachki_abs(teper, r['abs_t'])
        else:
            r['vozrast'] = vozrast_pachki(seichas, r['t']) if r['t'] is not None else None
        if (r['t'] is not None or r.get('abs_t') is not None) and r['vozrast'] is None:
            res['oshibki_formata'] += 1
            res['stroki'].append(f'сборная: время пачки {r["pachka"]} впереди обхода больше {SB_VPERED_MIN} мин — не разобрано, возраст не считаю')
    zhd = [r for r in rows if r['sost'] == 'zhdet']
    sbk = [r for r in rows if r['sost'] == 'v_sborke']
    kon = [r for r in rows if r['sost'] == 'konflikt']
    cik = [r for r in rows if r['sost'] == 'ci_krasnyj']
    vozr = max((r['vozrast'] for r in zhd if r['vozrast'] is not None), default=None)
    res['rows'] = rows
    res['put'] = rez['put']
    res['avto'] = avto_pachki(rows, st)
    # --- первый вид: сборка и конфликты (для «зависла» и «>30 мин»)
    sb_t, kf_t = st.setdefault('sborka_t', {}), st.setdefault('konf_t', {})
    for r in sbk:
        sb_t.setdefault(r['sborka'] or '?', teper)
    for k in [k for k in sb_t if k not in {r['sborka'] or '?' for r in sbk}]:
        sb_t.pop(k)
    for r in kon:
        kf_t.setdefault(r['pachka'], teper)
    for k in [k for k in kf_t if k not in {r['pachka'] for r in kon}]:
        kf_t.pop(k)
    zavisli = sorted(k for k, t in sb_t.items() if teper - t >= SB_ZAVISLA_MIN * 60)
    starye_kon = [r['pachka'] for r in kon if teper - kf_t.get(r['pachka'], teper) > SB_KONF_MIN * 60]
    # --- уровень с гистерезисом
    staryj = st.get('uroven', 0)
    syroj = uroven_syroj(len(zhd), vozr, bool(sbk) and not zavisli)
    uroven = histereziz(syroj, st)
    res.update(syroj=syroj, uroven=uroven, n_zhd=len(zhd), n_sbk=len(sbk), n_kon=len(kon), n_ci=len(cik), vozrast=vozr)
    pr = (f'ждут {len(zhd)}' + (f', старшая {vozr} мин' if vozr is not None else '') + f', в сборке {len(sbk)}, конфликтов {len(kon)}' + (f', красный CI {len(cik)}' if cik else ''))
    res['stroki'].append(f'сборная: уровень {uroven}' + (f' (по порогам сейчас {syroj}, снятие — после {SB_SNYATIE} обходов подряд)' if syroj < uroven else '') + f' — {pr}')
    for r in rows:
        if r['sost'] != 'v_main':
            res['stroki'].append(f'  пачка {r["pachka"]} {r["okno"]} {r["sost"]}' + (f' {r["vozrast"]} мин' if r['vozrast'] is not None else '') + (f' сборная {r["sborka"]}' if r['sborka'] else ''))
    konf_aktiv = len(kon) >= SB_KONF_N or bool(starye_kon)
    spisok = ', '.join(r['pachka'] for r in zhd)
    # --- ❗ директору
    if uroven >= 2:
        if staryj < 2 and not suho:
            sost.pop('sb-dir', None)
        res['dir'].append(('sb-dir', f'❗ очередь заливки c1: в очереди {len(zhd)} готовых пачек' + (f', старшая {vozr} мин' if vozr is not None else '') + f' (порог ❗: ≥{SB_N2} или ≥{SB_MIN2_SBORKA if sbk and not zavisli else SB_MIN2} мин) — собрать сборную сейчас; исполнитель заливки один, c1. Окна: {", ".join(sorted({r["okno"] for r in zhd}))}', SB_POVTOR_MIN))
        st['dir_poslan'] = True
    if konf_aktiv:
        if not st.get('konf_aktiv') and not suho:
            sost.pop('sb-konf', None)
        res['dir'].append(('sb-konf', f'❗ очередь заливки c1: конфликтных пачек {len(kon)}' + (f', одна из них дольше {SB_KONF_MIN} мин' if starye_kon else '') + ' — вернуть авторам с причиной; окна: ' + ', '.join(sorted({r['okno'] for r in kon})), SB_POVTOR_MIN))
        st['dir_poslan'] = True
    st['konf_aktiv'] = konf_aktiv
    if zavisli:
        res['dir'].append(('sb-zavisla', f'❗ очередь заливки c1: сборная в сборке дольше {SB_ZAVISLA_MIN} мин' + (f' (сборная {", ".join(zavisli)})' if zavisli != ['?'] else '') + ' — зависла или не отметила результат; пачек в сборке ' + str(len(sbk)), SB_POVTOR_MIN))
        st['dir_poslan'] = True
    if staryj >= 1 and uroven == 0 and st.get('dir_poslan'):
        res['dir'].append(('sb-snyato', 'очередь заливки c1 разобрана: перегрузка снята (ждут ≤3 пачек, старшая <15 мин)', 0))
        st['dir_poslan'] = False
    # --- окна и ведущие
    idx = {O.korotkoe(s['okno']): s for s in stroki}
    if uroven >= 1:
        ispoln = _ispolnitel(ved)
        if zhd:
            povtor = (teper - st.get('c1_t', 0)) >= SB_POVTOR_MIN * 60
            if ispoln and (st.get('c1_t') is None or (povtor and not sbk)):
                tx = (f'[обход заливки] в очереди c1 ждут {len(zhd)} пачек' + (f', старшая {vozr} мин' if vozr is not None else '') + f' (порог сборной: ≥{SB_N1} или ≥{SB_MIN1} мин) — пора собирать сборную. Пачки: {spisok}.')
                ok, itog = _otpravit(zapusk, ispoln[1], ispoln[2], tx, True, suho)
                res['adresaty'].append(dict(kto=f'c1 (№{ispoln[0]})', tekst=tx, itog=itog))
                if ok and not suho:
                    st['c1_t'] = teper
            elif not ispoln:
                res['adresaty'].append(dict(kto='c1', tekst='', itog='исполнитель c1 среди ведущих не найден'))
        avtory = {}
        for r in zhd + sbk:
            avtory.setdefault(r['okno'], []).append(r['pachka'])
        po_vedushchim = {}
        for avtor, pachki in sorted(avtory.items()):
            s = idx.get(avtor)
            if not s:
                res['adresaty'].append(dict(kto=avtor, tekst='', itog='окна нет среди живых — не шлём'))
                continue
            res['ozhidayut'].add((s['mashina'], s['okno']))
            _soobshit(st, f'okno {avtor}', pachki, lambda nov: '[обход заливки] ' + SHABLON.format(x=', '.join(nov)), zapusk, s['mashina'], s['okno'], False, suho, res, f'окно {avtor}')
            adr = O.adresat(s, ved, hod)
            if adr and not (adr[1] == s['mashina'] and adr[2] == s['okno']):
                po_vedushchim.setdefault((adr[1], adr[2]), {})[avtor] = pachki
        for (m, ok_), sl in sorted(po_vedushchim.items()):
            vse = sorted(p for ps in sl.values() for p in ps)      # по порядку, не по алфавиту окон
            sostav = {p: a for a, ps in sl.items() for p in ps}
            _soobshit(st, f'ved {ok_}', vse, lambda nov, sostav=sostav: '[обход заливки] ' + SHABLON.format(x=', '.join(nov)) + ' (окна: ' + ', '.join(f'{sostav[p]} {p}' for p in nov) + ')',
                      zapusk, m, ok_, True, suho, res, f'ведущий {O.korotkoe(ok_)}')
    # красный CI — пачка сразу возвращается на разбор: строка ведущему автора (раз на пачку)
    for r in cik:
        s_ = idx.get(r['okno'])
        adr = O.adresat(s_, ved, hod) if s_ else None
        if adr:
            _soobshit(st, f'konf ci{r["pachka"]}', [r['pachka']], lambda nov, r=r: f'[обход заливки] пачка {r["pachka"]} ({r["okno"]}) вернулась на разбор: красный CI' + (f' — {r["prichina"]}' if r['prichina'] else ' (причину пишет c1)') + '. Автору — починить на свежем main и сдать заново.',
                      zapusk, adr[1], adr[2], True, suho, res, f'ведущий {O.korotkoe(adr[2])} (красный CI)')
    # конфликт — ведущему автора: «пачка вернулась»
    for r in kon:
        s = idx.get(r['okno'])
        adr = O.adresat(s, ved, hod) if s else None
        if adr:
            _soobshit(st, f'konf {r["pachka"]}', [r['pachka']], lambda nov, r=r: f'[обход заливки] пачка {r["pachka"]} ({r["okno"]}) вернулась из сборной c1: конфликт' + (f' — {r["prichina"]}' if r['prichina'] else ' (причину пишет c1)') + '. Автору — переснять на свежий main и сдать заново.',
                      zapusk, adr[1], adr[2], True, suho, res, f'ведущий {O.korotkoe(adr[2])} (конфликт)')
    # забыть то, чего в очереди уже нет
    zhivye = {r['pachka'] for r in zhd + sbk}
    for k, v in list(st.get('opov', {}).items()):
        if k.startswith('konf '):
            if k[5:] not in {r['pachka'] for r in kon} | {'ci' + r['pachka'] for r in cik}:
                st['opov'].pop(k)
            continue
        nov = [p for p in v if p in zhivye]
        if nov:
            st['opov'][k] = nov
        else:
            st['opov'].pop(k)
    if uroven == 0:
        st.pop('c1_t', None)
    if not suho:
        sost['sbornaya'] = st
    return res


def pechat_adresatov(res):
    out = []
    for a in res.get('adresaty', []):
        out.append(f'  → {a["kto"]}: {a["itog"]}' + (f' — «{a["tekst"]}»' if a['tekst'] else ''))
    for kl, tx, raz in res.get('dir', []):
        out.append(f'  → директору (ХОД, ключ {kl}, повтор не чаще {raz} мин): {tx}')
    return out


def ozhidayut_sbornuyu(stroki, ozhidayut, sost, suho=False):
    """Лестница простоя не идёт для окон с ждущими пачками (при уровне ≥1): убираем их из списка и сбрасываем их ступени (после v_main/конфликта счёт простоя начнётся заново)."""
    if not ozhidayut:
        return list(stroki)
    ostalnye = []
    for s in stroki:
        if (s['mashina'], s['okno']) in ozhidayut:
            if not suho:
                sost.pop(f'lest {s["mashina"]} {s["okno"]}', None)
            continue
        ostalnye.append(s)
    return ostalnye


def sbornaya_obhoda(zapusk, zapusk_vyvod, stroki, ved, hod, sost, teper, suho=False, fajl=None):
    """Обёртка для main: любой сбой — строка ошибки, обход идёт дальше. → (res | None, ошибка | None)."""
    try:
        return sbornaya(zapusk, zapusk_vyvod, stroki, ved, hod, sost, teper, suho=suho, fajl=fajl), None
    except Exception as e:      # noqa: BLE001
        return None, f'{type(e).__name__}: {e}'[:200]
