#!/usr/bin/env python3
"""ВХОД ПО РЕДАКЦИИ TG (очередь 4 плана Astra-2, шаг 3; промахи A10/A11/Б2/В3/В10/В11).

Что чинит (старый вход `zhurnal_vhod.py` читал хвост 800 КБ и считал строку владельца одной на (бот, номер)):
  • правка сообщения владельца после закрытия терялась: строка уже «закрыта», новое слово никто не разбирал;
  • открытое слово старше хвоста 800 КБ исчезало из чтения → эпизод «вход» гас с ложным «строка закрыта»;
  • «разобрано …» без события НЕ-ЗАДАЧА было либо ложной дырой, либо молча считалось решением.

Как теперь.
  Редакция = порядковый номер строки `msg` одного (бот, номер): первая — 0 (так в ключах журнала задач `машина/бот/номер/0`), каждая следующая — правка (+1; если у строки есть поле `rev`
  больше прежнего — берётся оно). `zakryt` относится к самой новой редакции на момент записи; `tekst` дополняет её начало. Ключ редакции 0 — `машина/бот/номер`, как и раньше;
  правки — `машина/бот/номер/N` (его же можно подставлять в `--tg`).
  Решение (задача / НЕ-ЗАДАЧА / ОТМЕНЕНА) относится к редакции, чей номер стоит в его `--tg`; решение редакции 0 правку НЕ закрывает: на правку нужен РОВНО ОДИН новый разбор, первое решение
  остаётся. У слов без правок номер в `--tg` не сверяется — как раньше (в журнале задач есть `/1` у слов, которые ни разу не правились).
  Чтение — приращением: на машину помнится смещение в файле и свёрнутые строки (`~/.local/state/remlab/vhod-redakcii/kesh.json`); читается только новое (`tail -c +N`), файл стал короче —
  читается заново. Закрытые строки старше HRANIT_DNEJ забываются, открытые — НЕ забываются никогда (хвост 800 КБ больше не граница).
  «разобрано …» без НЕ-ЗАДАЧИ решения не создаёт: ищется адрес в самом тексте (Z…) и в журнале задач по тому же слову; найденное и неоднозначное отдаётся директору СПИСКОМ
  (`razobrano_spisok`, команда `zadacha vhod-spisok`), привязывает директор сам (`privyazat` / `ne-zadacha`).

Сутки в тени. Первые TENI_CH часов результат нового чтения только пишется в `vhod-teni.jsonl` рядом с кешем (что увидело новое, сколько строк старого чтения оно пропустило), а эпизоды
по-прежнему строит старый вход. Созрело — новый вход заменяет старый, когда прошли TENI_CH часов и в журнале тени за эти часы нет ни одной записи «пропущено > 0»
(сверка с журналом владельца: каждая открытая строка и каждая закрытая за HRANIT_DNEJ, которую видит старое чтение, обязана быть в новом). Закрывает строки владельца только
штатной командой, как прежде. Модель не вызывается."""
import base64
import contextlib
import fcntl
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zhurnal_vhod as V  # noqa: E402

PAPKA = os.path.expanduser('~/.local/state/remlab/vhod-redakcii')
HRANIT_DNEJ = 7
TENI_CH = 24
RX_Z = re.compile(r'\bZ\d+\b')


def papka():
    return os.environ.get('VHOD_REDAKCII_PAPKA') or PAPKA


# ── свёртка журнала владельца по редакциям ────────────────────────────────────────────────────────────────────────────────────────────

def sloit(km, tekst):
    """Дописать строки журнала в свёртку машины km = dict(smeshenie, rows={'бот|номер': {'revs': [dict(rev, ts, nachalo, adres, closed_ts)]}}). Учитываются ТОЛЬКО полные строки (до последнего
    перевода строки); возвращает число байтов, которое можно считать прочитанным."""
    kon = tekst.rfind('\n')
    if kon < 0:
        return 0
    gotovo = tekst[:kon + 1]
    for ln in gotovo.splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            km['bitye'] = km.get('bitye', 0) + 1                                  # битая законченная строка: не теряем молча — счёт идёт в тень (тень с битыми строками не созревает) и в ответ чтения
            km['bitaya'] = ln[:80]
            continue
        if not isinstance(e, dict):
            km['bitye'] = km.get('bitye', 0) + 1
            km['bitaya'] = ln[:80]
            continue
        if not isinstance(e.get('id'), int):
            continue
        k = f"{e.get('bot', '')}|{e['id']}"
        t = e.get('t')
        row = km['rows'].get(k)
        if t == 'msg':
            if row is None:
                r0 = e.get('rev')
                km['rows'][k] = dict(revs=[dict(rev=r0 if isinstance(r0, int) and r0 > 0 else 0, ts=e.get('ts'), nachalo=e.get('nachalo', ''), adres=None, closed_ts=None)])
            else:
                posl = row['revs'][-1]['rev']
                r = e.get('rev')
                row['revs'].append(dict(rev=r if isinstance(r, int) and r > posl else posl + 1, ts=e.get('ts'), nachalo=e.get('nachalo', ''), adres=None, closed_ts=None))
        elif row is not None and t == 'zakryt':
            r = e.get('rev')
            cel = row['revs'][-1] if not isinstance(r, int) else next((x for x in row['revs'] if x['rev'] == r), None)      # закрытие несёт редакцию, которую видел директор (zakryt --rev): правка, пришедшая позже, остаётся открытой
            if cel is not None:
                cel['adres'], cel['closed_ts'] = e.get('adres'), e.get('ts')
        elif row is not None and t == 'tekst' and e.get('nachalo'):
            row['revs'][-1]['nachalo'] = e['nachalo']
    return len(gotovo.encode('utf-8'))


def zabyt_starye(km, now):
    """Закрытые строки старше HRANIT_DNEJ забываются (правку так давно закрытого слова Telegram уже не даёт); открытые остаются всегда."""
    granica = now - timedelta(days=HRANIT_DNEJ)
    for k in list(km['rows']):
        posl = km['rows'][k]['revs'][-1]
        if posl['adres'] and posl['closed_ts'] and V.dt_(posl['closed_ts']) < granica:
            del km['rows'][k]


@contextlib.contextmanager
def zamok(put=None):
    """Общий замок на кеш: будильник и команда директора `vhod-spisok` не читают и не пишут кеш одновременно (чтение журнала — до минуты, ssh)."""
    put = (put or os.path.join(papka(), 'kesh.json')) + '.lock'
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def kesh_zagruzit(put=None):
    try:
        with open(put or os.path.join(papka(), 'kesh.json'), encoding='utf-8') as f:
            k = json.load(f)
        return k if isinstance(k, dict) and isinstance(k.get('mashiny'), dict) else dict(mashiny={})
    except (OSError, ValueError):
        return dict(mashiny={})


def kesh_sohranit(kesh, put=None):
    put = put or os.path.join(papka(), 'kesh.json')
    os.makedirs(os.path.dirname(put), exist_ok=True)
    tmp = put + f'.tmp{os.getpid()}'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(kesh, f, ensure_ascii=False)
    os.replace(tmp, put)


HVOST_B = 256                                                                  # сколько последних прочитанных байтов запоминаем как отпечаток «тот же файл»


def _sh_chteniya(smeshenie, n_hvosta=0):
    """Размер, номер файла (inode), отпечаток уже прочитанного конца (n_hvosta байтов перед смещением) и приращение."""
    a = max(smeshenie - n_hvosta, 0) + 1
    return (f'F={V.FAJL}; echo RAZMER=$(wc -c < $F); echo INODE=$(stat -c %i $F); '
            f'echo KONEC=$(tail -c +{a} $F | head -c {n_hvosta} | sha1sum | cut -c1-16); tail -c +{smeshenie + 1} $F')


def _otpechatok(b):
    return hashlib.sha1(b).hexdigest()[:16]


def _golova(vyvod):
    """→ (razmer, inode, konec, telo) | None."""
    chasti = vyvod.split('\n', 3)
    if len(chasti) < 4 or not (chasti[0].startswith('RAZMER=') and chasti[1].startswith('INODE=') and chasti[2].startswith('KONEC=')):
        return None
    try:
        return int(chasti[0][7:]), chasti[1][6:].strip(), chasti[2][6:].strip(), chasti[3]
    except ValueError:
        return None


def chitat(mashiny_spisok, kesh, now, run=None, mashiny=None):
    """Приращение по каждой названной машине. → nedostupno {машина: причина}. Не прочиталась — её свёртка не меняется (по ней вывода «нет» не делаем)."""
    import subprocess
    run = run or subprocess.run
    ned = {}
    for m in mashiny_spisok:
        km = kesh['mashiny'].setdefault(m, dict(smeshenie=0, rows={}))
        for popytka in (0, 1):
            try:
                r = run(V.komanda(m, _sh_chteniya(km['smeshenie'], len(base64.b64decode(km.get('hvost') or ''))), mashiny), capture_output=True, encoding='utf-8', errors='replace', timeout=60)
            except (KeyError, OSError, subprocess.SubprocessError) as e:
                ned[m] = f'{type(e).__name__}: {e}'[:120]
                break
            if r.returncode != 0:
                ned[m] = f'код {r.returncode}: {(r.stderr or "").strip()[-100:]}'
                break
            g = _golova(r.stdout or '')
            if g is None:
                ned[m] = 'размер журнала не прочитан'
                break
            razmer, inode, konec, telo = g
            hvost = base64.b64decode(km.get('hvost') or '')
            zamenen = razmer < km['smeshenie'] or (km.get('inode') and km['inode'] != inode) or konec != _otpechatok(hvost)       # короче, другой файл или не тот конец: журнал заменён — читаем заново с начала
            if zamenen and popytka == 0:
                km['smeshenie'], km['rows'], km['hvost'], km['inode'] = 0, {}, '', None
                continue
            if zamenen:
                ned[m] = 'журнал меняется под руками: отпечаток не сошёлся дважды'
                break
            prochitano = sloit(km, telo)
            km['hvost'] = base64.b64encode((hvost + telo.encode('utf-8')[:prochitano])[-HVOST_B:]).decode('ascii')
            km['inode'] = inode
            km['smeshenie'] += prochitano
            zabyt_starye(km, now)
            ned.pop(m, None)
            break
    return ned


def vhody_iz_keshi(kesh, mashiny_spisok):
    """→ {(машина, бот, номер): row} для сверки: row = последняя редакция (ts, adres, closed_ts, nachalo, rev) + revizii (все)."""
    out = {}
    for m in mashiny_spisok:
        for k, row in kesh['mashiny'].get(m, {}).get('rows', {}).items():
            bot, nomer = k.rsplit('|', 1)
            p = row['revs'][-1]
            out[(m, bot, int(nomer))] = dict(ts=p['ts'], adres=p['adres'], closed_ts=p['closed_ts'], nachalo=p['nachalo'], rev=p['rev'], revizii=row['revs'])
    return out


# ── сверка по редакциям ───────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _po_slovu(pary):
    """[(m, bot, nomer, rev, значение)] → {(m, bot, nomer): {rev: значение}}."""
    d = {}
    for m, bot, nomer, rev, v in pary:
        d.setdefault((m, bot, nomer), {})[rev] = v
    return d


def _naiti(d, k, rev, mnogo):
    """Решение редакции rev слова k. У слова без правок номер не сверяется (старые связки с «/1»); у правленого — только точный."""
    r = d.get(k)
    if not r:
        return None
    if rev in r:
        return r[rev]
    return None if mnogo else next(iter(r.values()))


def klyuch_stroki(k, rev):
    kl = '/'.join(str(x) for x in k)
    return kl if rev == 0 else f'{kl}/{rev}'


def kandidaty(zst, k, adres):
    """Z, которые можно считать адресом решения «разобрано»: названные в тексте закрытия и привязанные к этому слову любой редакцией. → отсортированный список существующих Z."""
    nazv = {z for z in RX_Z.findall(adres or '') if z in zst['z']}
    for z, zs in zst['z'].items():
        for tg in zs['tg']:
            try:
                m, bot, nomer, _ = V.razobrat_tg(tg)
            except ValueError:
                continue
            if (m, bot, nomer) == k:
                nazv.add(z)
    return sorted(nazv, key=lambda z: int(z[1:]))


def sverka(zst, vhody, s_ts, now):
    """Как `zhurnal_vhod.sverka`, но по редакциям. → dict(zakryt, rashozhdeniya, ne_razobrano, razobrano_spisok)."""
    zakryt, rash, neraz, spisok = [], [], [], []
    tg_z, tg_nz = [], []
    for z, zs in zst['z'].items():
        for tg in zs['tg']:
            try:
                m, bot, nomer, rev = V.razobrat_tg(tg)
            except ValueError:
                continue
            tg_z.append((m, bot, nomer, rev, (z, tg)))
    for tg, prichina in zst['ne_zadacha'].items():
        try:
            m, bot, nomer, rev = V.razobrat_tg(tg)
        except ValueError:
            continue
        tg_nz.append((m, bot, nomer, rev, (tg, prichina)))
    tz, tnz = _po_slovu(tg_z), _po_slovu(tg_nz)
    otm = _po_slovu([(m, bot, nomer, rev, True) for m, bot, nomer, rev, (z, _) in tg_z if zst['z'][z]['status'] == 'OTMENENA'])
    for k, row in sorted(vhody.items()):
        rev = row['rev']
        mnogo = len(row['revizii']) > 1 or rev > 0                                      # правка, чей оригинал в журнале не виден (хвост/смена файла), — тоже слово с правками
        kl = klyuch_stroki(k, rev)
        ad = row['adres'] or ''
        zr, nzr, otr = _naiti(tz, k, rev, mnogo), _naiti(tnz, k, rev, mnogo), _naiti(otm, k, rev, mnogo)
        if not ad:                                                                       # строка (самой новой редакции) открыта
            if zr:
                zakryt.append((zr[1], f'задача {zr[0]}'))
            elif nzr:
                zakryt.append((nzr[0], f'разобрано {nzr[1]}'))
            elif row.get('ts') and V.dt_(row['ts']) >= V.dt_(s_ts):
                neraz.append(dict(klyuch=kl, vozrast_min=int((now - V.dt_(row['ts'])).total_seconds() // 60), nachalo=row.get('nachalo', '')[:80], redakciya=rev))
            continue
        poslezhe = bool(row.get('closed_ts')) and V.dt_(row['closed_ts']) >= V.dt_(s_ts)
        mz = V.RX_ADRES_Z.match(ad)
        if mz and poslezhe and not (zr and zr[0] == mz[1]):
            rash.append(dict(vid='adres_bez_zapisi', klyuch=kl, chto=f'строка закрыта «{ad}», а у {mz[1]} в журнале задач {"этой редакции" if mnogo else "этого TG"} нет'))
        elif ad.startswith('разобрано') and poslezhe and not nzr and not otr and not zr:                      # привязал Z сам — решение есть, из списка уходит
            kand = kandidaty(zst, k, ad)
            spisok.append(dict(klyuch=kl, adres=ad[:160], kandidaty=kand, ocenka='нет' if not kand else 'одно' if len(kand) == 1 else 'несколько'))
            chto = 'строка закрыта «разобрано …», а события НЕ-ЗАДАЧА с этим TG в журнале нет' + (
                ' · адрес решения не найден — привяжи задачу или запиши НЕ-ЗАДАЧУ с причиной' if not kand else
                f' · в журнале есть похожий адрес: {", ".join(kand)} — проверь и привяжи сам (`zadacha privyazat Z --tg {kl}`)' if len(kand) == 1 else
                f' · похожих адресов несколько: {", ".join(kand)} — выбери сам')
            rash.append(dict(vid='razobrano_bez_ne_zadachi', klyuch=kl, chto=chto))
    return dict(zakryt=zakryt, rashozhdeniya=rash, ne_razobrano=neraz, razobrano_spisok=spisok)


# ── тень, созревание, сверка «пропущено 0» ────────────────────────────────────────────────────────────────────────────────────────────

def sverka_propuskov(stare, novye, now):
    """Что старое чтение (хвост 800 КБ) видит, а новое — нет. stare/novye — {(машина, бот, номер): row}. Сверяются открытые у старого и закрытые за HRANIT_DNEJ; у слова без правок
    ещё и состояние (адрес). → список строк-причин (пусто — «пропущено 0»)."""
    granica = now - timedelta(days=HRANIT_DNEJ)
    out = []
    for k, s in sorted(stare.items()):
        if s['adres'] and (not s.get('closed_ts') or V.dt_(s['closed_ts']) < granica):
            continue
        n = novye.get(k)
        kl = '/'.join(str(x) for x in k)
        if n is None:
            out.append(f'{kl}: старое чтение видит, новое — нет')
        elif len(n['revizii']) == 1 and (n['adres'] or '') != (s['adres'] or ''):
            out.append(f'{kl}: адрес закрытия различается («{s["adres"]}» ≠ «{n["adres"]}»)')
    return out


def teni_put():
    return os.path.join(papka(), 'vhod-teni.jsonl')


def start_teni(now, put=None):
    """Время начала тени: первая запись журнала тени (нет файла — now, и запись создаётся)."""
    put = put or teni_put()
    try:
        with open(put, encoding='utf-8') as f:
            for ln in f:
                return V.dt_(json.loads(ln)['ts'])
    except (OSError, ValueError, KeyError):
        pass
    return now


def zapisat_teni(zapis, put=None):
    put = put or teni_put()
    try:
        os.makedirs(os.path.dirname(put), exist_ok=True)
        with open(put, 'a', encoding='utf-8') as f:
            f.write(json.dumps(zapis, ensure_ascii=False) + '\n')
    except OSError:
        pass


MASHINY_TENI = ('pakardev', 'common', 'algor')
SVEROK_V_SUTKI = 24                                                           # на каждую машину — не меньше стольких УДАВШИХСЯ сверок за сутки (раз в час и чаще)
SVEZHEST_SVERKI_CH = 2                                                        # и последняя удавшаяся — не старше стольких часов (сторож встал — тень не зреет)


def sozrelo(now, put=None, chasov=TENI_CH, mashiny=MASHINY_TENI):
    """Тень прошла: за последние chasov часов у КАЖДОЙ машины — удавшиеся сверки пропусков (запись `proverennye`; недоступная машина сверкой не считается) в числе не меньше
    SVEROK_V_SUTKI, первая — не позже чем chasov часов назад, последняя — свежая; и ни в одной записи за срок нет propusheno > 0 или битых строк журнала."""
    put = put or teni_put()
    try:
        with open(put, encoding='utf-8') as f:
            zap = [json.loads(ln) for ln in f if ln.strip()]
    except (OSError, ValueError):
        return False
    granica = now - timedelta(hours=chasov)
    if any(z.get('propusheno', 0) > 0 or z.get('bitye_novyh', 0) > 0 for z in zap if V.dt_(z['ts']) >= granica):
        return False
    for m in mashiny:
        ts = sorted(V.dt_(z['ts']) for z in zap if m in (z.get('proverennye') or ()))
        v_sutkah = [t for t in ts if t >= granica]
        if not ts or (now - ts[0]).total_seconds() < chasov * 3600 or len(v_sutkah) < SVEROK_V_SUTKI or (now - ts[-1]).total_seconds() > SVEZHEST_SVERKI_CH * 3600:
            return False
    return True


def vhod_chitat(zst, s_ts, now, run=None, mashiny=None, mashiny_spisok=('pakardev', 'common', 'algor'), kesh_put=None, teni=None):
    """Один проход чтения входа для будильника. Тень — результат старого чтения (эпизоды строит оно) + запись в журнал тени; созрело — результат нового.
    → dict(sverka, nedostupno=[…], rezhim='teni'|'redakcii')."""
    kesh_put = kesh_put or os.path.join(papka(), 'kesh.json')
    with zamok(kesh_put):
        kesh = kesh_zagruzit(kesh_put)
        bit0 = sum(km.get('bitye', 0) for km in kesh['mashiny'].values())
        ned = chitat(mashiny_spisok, kesh, now, run, mashiny)
        kesh_sohranit(kesh, kesh_put)
    bitye_novyh = sum(km.get('bitye', 0) for km in kesh['mashiny'].values()) - bit0
    novye = vhody_iz_keshi(kesh, mashiny_spisok)
    nov_sv = sverka(zst, novye, s_ts, now)
    teni = teni or teni_put()
    zrelo = sozrelo(now, teni, mashiny=mashiny_spisok)
    if zrelo:
        return dict(sverka=nov_sv, nedostupno=list(ned), rezhim='redakcii', bitye=bitye_novyh)
    stare, ned_st = V.chitat_vhody(mashiny_spisok, run or __import__('subprocess').run, mashiny)
    st_sv = V.sverka(zst, stare, s_ts, now)
    prov = [m for m in mashiny_spisok if m not in ned and m not in ned_st]       # сверка — по каждой машине отдельно: недоступность одной не обнуляет проверку остальных
    propusk = sverka_propuskov({k: v for k, v in stare.items() if k[0] in prov}, {k: v for k, v in novye.items() if k[0] in prov}, now)
    zapisat_teni(dict(ts=now.isoformat(timespec='seconds'), propusheno=len(propusk), propusk=propusk[:5], proverennye=prov, bitye_novyh=bitye_novyh, nedostupno=sorted(set(ned) | set(ned_st)),
                      ne_razobrano_staroe=len(st_sv['ne_razobrano']), ne_razobrano_novoe=len(nov_sv['ne_razobrano']),
                      s_pravkami=sum(1 for v in novye.values() if len(v['revizii']) > 1), razobrano_spisok=len(nov_sv['razobrano_spisok'])), teni)
    return dict(sverka=st_sv, nedostupno=sorted(set(ned_st)), rezhim='teni', bitye=bitye_novyh)


def spisok_razobrano(zst, s_ts, now, run=None, mashiny=None, mashiny_spisok=('pakardev', 'common', 'algor'), kesh_put=None):
    """Для директора: слова, закрытые «разобрано …» без НЕ-ЗАДАЧИ, с кандидатами адреса. Читает (и обновляет) кеш; ничего не закрывает и не создаёт."""
    kesh_put = kesh_put or os.path.join(papka(), 'kesh.json')
    with zamok(kesh_put):
        kesh = kesh_zagruzit(kesh_put)
        ned = chitat(mashiny_spisok, kesh, now, run, mashiny)
        kesh_sohranit(kesh, kesh_put)
    sv = sverka(zst, vhody_iz_keshi(kesh, mashiny_spisok), s_ts, now)
    return dict(spisok=sv['razobrano_spisok'], nedostupno=ned)


def tekst_spiska(r):
    """Список для директора: по строке на слово; привязывает директор сам — из слова «разобрано» решение не создаётся."""
    out = []
    for s in r['spisok']:
        kand = ', '.join(s['kandidaty'])
        out.append(f'{s["klyuch"]} · «{s["adres"]}» · ' + ('адрес решения не найден: привяжи задачу (`privyazat Z --tg …`) или запиши НЕ-ЗАДАЧУ с причиной' if not s['kandidaty'] else
                                                         f'кандидат: {kand} — проверь и привяжи сам' if len(s['kandidaty']) == 1 else f'кандидаты: {kand} — выбери сам'))
    if r.get('nedostupno'):
        out.append('❗ не прочитались журналы: ' + ', '.join(f'{m} ({p})' for m, p in sorted(r['nedostupno'].items())) + ' — список неполный')
    return '\n'.join(out) if out else 'слов, закрытых «разобрано» без НЕ-ЗАДАЧИ, нет'
