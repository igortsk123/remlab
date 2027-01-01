#!/usr/bin/env python3
"""Z180-ochered-s46 (r13 №1, c7) + s53 (r14): АВТОПРИЁМ по PASS — prinyat кодом сданной задачи, но ТОЛЬКО когда сходится всё:
  (1) есть вердикт PASS ТОЧНОЙ версии сдачи (s53: проверка s5 с versiya == id последнего события sdana; s3 «<Z>-priemka», заведённая И сданная ПОЗЖЕ этой сдачи); ни одного CHANGES среди вердиктов этой версии;
  (2) проверяющий НЕЗАВИСИМ (s53): не автор и не ни один из тех, кто брал/сдавал/вёл задачу (все исполнители, имена нормализованы kto_norm), не автор приёмки и не «не pN» из её текста;
  (3) SHA берётся ИЗ ЗАПИСИ сдачи (событие sdana), тот же SHA — в вердикте PASS; оба приводятся к ПОЛНОМУ 40-значному SHA на pakardev (неоднозначный/неизвестный — не принимать);
  (4) свежая база (s53): перед проверкой git fetch origin main; SHA — предок origin/main (git merge-base --is-ancestor);
  (5) CI gate на потомке SHA, лежащем В ИСТОРИИ origin/main (s53), — зелёный; нет прогона / идёт / gh не ответил — не принимать (неизвестно);
  (6) гонка (s53): в одной транзакции BEGIN IMMEDIATE перед prinyat база перечитывается: версия сдачи, набор вердиктов, отсутствие CR, статус na_priemke — всё как при разборе, иначе не принимать.
«Проверена, можно вливать» и «принята» разделены (s53): PASS есть, а SHA ещё не в origin/main — решение 'gotova' (событие proverena-k-vlivaniyu при включённом ключе); принять её кодом можно только после влива и зелёного CI.
Не совпало / не определить → не принимать: строка «нужен ведущий: причина». Каждое автопринятие — строка в ХОД «автоприём Z… по PASS …, SHA …».
Ключ ВЫКЛ по умолчанию (включает директор: `ochered-rabochih avtopriem-klyuch on --kto <директор>`). Режимы: --suho (список без действий, работает всегда) и --primenit (только при включённом ключе).
Периодический запуск — обход (obhod_rabochie.avtopriem_obhoda): при включённом ключе каждый круг; ключ выкл — обход ничего не делает (сухой список — `ochered-rabochih avtopriem`).
Приёмка основной задачи кодом = prinyat (он же закрывает её «-priemka*», s46b). Только очередь на router; git/gh — через ssh на pakardev (читают; fetch обновляет только origin/main)."""
import json
import os
import re
import shlex
import subprocess
import time

import ochered_rabochih as Q

KTO_AVTO = 'avtopriem'
KLYUCH = '/home/common/.local/share/remlab/avtopriem-vkl'
PAKARDEV = 'pakar@192.168.0.44'
PROEKT_PD = '/home/pakar/igor/remlab'
CI_WORKFLOW = 'CI gate'
DEJSTVIE_GOTOVA = 'proverena-k-vlivaniyu'      # s53: «проверена независимым PASS, можно вливать» — отдельно от «принята» (prinyata)
RE_SHA_SLOVO = re.compile(r'(?:коммит|commit|sha)[\s:=#]*([0-9a-f]{7,40})\b', re.I)
RE_HEX = re.compile(r'(?<![0-9a-zA-Z])[0-9a-f]{7,40}(?![0-9a-zA-Z])')
RE_PASS = re.compile(r'^\W*PASS', re.I)
RE_POLNYJ = re.compile(r'[0-9a-f]{40}')


def put_klyucha():
    return os.path.expanduser(os.environ.get('AVTOPRIEM_KLYUCH') or KLYUCH)


def klyuch_vkl():
    """Ключ автопринятия: файл со словом «on». Нет файла / не «on» — выключен (по умолчанию)."""
    try:
        with open(put_klyucha(), encoding='utf-8') as f:
            return f.read().strip().lower() == 'on'
    except OSError:
        return False


def klyuch_postavit(vkl):
    """Включает/выключает ключ (выключение — запись «off», файл не удаляется)."""
    p = put_klyucha()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        f.write('on\n' if vkl else 'off\n')


def sovmestimy(a, b):
    """Два SHA — один коммит: оба ≥ 7 знаков и один начало другого (короткая запись)."""
    a, b = str(a or '').lower(), str(b or '').lower()
    return len(a) >= 7 and len(b) >= 7 and (a.startswith(b) or b.startswith(a))


def _gruppy(shas):
    """Различные коммиты среди найденных SHA (короткая и длинная запись одного — один коммит; берётся длиннейшая)."""
    out = []
    for s in shas:
        for i, g in enumerate(out):
            if sovmestimy(s, g):
                out[i] = max(g, s, key=len)
                break
        else:
            out.append(s)
    return out


def sha_sdachi(tekst):
    """SHA из записи сдачи: сперва слева направо «коммит|commit|SHA <hex>»; нет такого — единственный hex-токен с буквой и цифрой. → (sha | None, причина)."""
    tekst = str(tekst or '')
    g = _gruppy([m.lower() for m in RE_SHA_SLOVO.findall(tekst)])
    if not g:
        g = _gruppy([m for m in RE_HEX.findall(tekst) if re.search(r'[a-f]', m) and re.search(r'\d', m)])
    if len(g) == 1:
        return g[0], ''
    return None, ('в записи сдачи нет SHA' if not g else 'в записи сдачи несколько разных SHA: ' + ', '.join(x[:9] for x in g))


def shas_verdikta(tekst):
    return [m for m in RE_HEX.findall(str(tekst or '').lower()) if re.search(r'\d', m)]


# --- окружение (git/gh на pakardev) -----------------------------------------------------------------------------------------------------------------------------------

def _q(s):
    return shlex.quote(s)


class Udalennoe:
    """Проверки на pakardev через ssh. obnovit() → bool (git fetch origin main — единственная запись, и только в origin/main);
    polnyj(shas) → {sha: полный 40-знач. | None}; predok(shas) → {sha: True | False | 'net' (коммита нет) | None (не удалось)};
    ci(shas) → {sha: True | False | None}: True — зелёный прогон на потомке SHA, лежащем в истории origin/main; False — прогоны есть, все завершены, зелёного нет; None — прогона нет / идёт / gh не ответил."""

    def __init__(self, host=PAKARDEV, proekt=PROEKT_PD, taimaut=120):
        self.host, self.proekt, self.taimaut = host, proekt, taimaut

    def _ssh(self, skript):
        try:
            p = subprocess.run(['ssh', '-o', 'BatchMode=yes', self.host, 'bash -lc ' + _q(f'cd {self.proekt} && ' + skript)], capture_output=True, text=True, timeout=self.taimaut)
        except (subprocess.TimeoutExpired, OSError):
            return 255, ''
        return p.returncode, p.stdout

    @staticmethod
    def _shas(shas):
        return [s for s in shas if re.fullmatch(r'[0-9a-f]{7,40}', s)]

    def obnovit(self):
        rc, _ = self._ssh('git fetch -q origin main')
        return rc == 0

    def polnyj(self, shas):
        shas = self._shas(shas)
        if not shas:
            return {}
        rc, out = self._ssh('for s in ' + ' '.join(shas) + '; do f=$(git rev-parse --verify --quiet "$s^{commit}" 2>/dev/null) && echo "$s $f" || echo "$s -"; done')
        res = {s: None for s in shas}
        for ln in out.splitlines():
            s, _, v = ln.partition(' ')
            if s in res and RE_POLNYJ.fullmatch(v.strip()):
                res[s] = v.strip()
        return res

    def predok(self, shas):
        shas = self._shas(shas)
        if not shas:
            return {}
        rc, out = self._ssh('for s in ' + ' '.join(shas) + '; do if git cat-file -e "$s^{commit}" 2>/dev/null; then if git merge-base --is-ancestor "$s" origin/main; then echo "$s 1"; else echo "$s 0"; fi; else echo "$s n"; fi; done')
        res = {s: None for s in shas}
        for ln in out.splitlines():
            s, _, v = ln.partition(' ')
            if s in res and v in ('0', '1', 'n'):
                res[s] = {'1': True, '0': False, 'n': 'net'}[v]
        return res

    def ci(self, shas):
        shas = self._shas(shas)
        if not shas:
            return {}
        rc, out = self._ssh(f'gh run list --workflow "{CI_WORKFLOW}" --branch main --limit 100 --json headSha,conclusion,status')
        res = {s: None for s in shas}
        if rc != 0:
            return res
        try:
            runs = json.loads(out)
        except ValueError:
            return res
        po_h = {}
        for r in runs:
            h = r.get('headSha') or ''
            if RE_POLNYJ.fullmatch(h):
                po_h.setdefault(h, []).append((r.get('conclusion') or '', r.get('status') or ''))
        if not po_h:
            return res
        rc2, out2 = self._ssh('for s in ' + ' '.join(shas) + '; do for h in ' + ' '.join(po_h) + '; do if git merge-base --is-ancestor "$s" "$h" 2>/dev/null && git merge-base --is-ancestor "$h" origin/main 2>/dev/null; then echo "$s $h"; fi; done; done')
        if rc2 != 0:
            return res
        potomki = {}
        for ln in out2.splitlines():
            s, _, h = ln.partition(' ')
            if s in res and h in po_h:
                potomki.setdefault(s, []).append(h)
        for s in shas:
            progony = [p for h in potomki.get(s, []) for p in po_h[h]]
            if any(c == 'success' for c, _ in progony):
                res[s] = True
            elif not progony or any(st != 'completed' for _, st in progony):
                res[s] = None      # прогона на потомке в истории main нет или он ещё идёт — неизвестно
            else:
                res[s] = False
        return res


# --- разбор ------------------------------------------------------------------------------------------------------------------------------------------------------------

def _posledniaya_sdacha(c, z):
    return c.execute("SELECT id, t, tekst, kto FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (z,)).fetchone()


def ispolniteli_vse(c, z, sd=None):
    """s53: ВСЕ, кто был исполнителем z: текущий ispolnitel, брали/сдавали/вели/ждали (sobytiya vzyata, sdana, shag, zhdet), автор последней сдачи; имена — kto_norm."""
    r = c.execute('SELECT ispolnitel FROM zadachi WHERE z=?', (z,)).fetchone()
    kto = Q._ispolniteli(c, z, r['ispolnitel'] if r else None)
    if sd is not None and sd['kto']:
        kto.add(Q.kto_norm(sd['kto']))
    kto.discard('')
    return kto


def _nezavisim(kto, vse, avtory=()):
    k = Q.kto_norm(kto)
    return bool(k) and k != KTO_AVTO and k not in vse and k not in avtory


def verdikty_aktualnoj_versii(c, z, sdacha_id, vse=None):
    """→ (aktualnye, ustarevshie): списки dict(id, istochnik, itog 'PASS'|'CHANGES', sha_list, kto, nezavisim).
    s5 — priemka_proverka, versiya РАВНА id сдачи (s53: не ≥); s3 — «<Z>-priemka*», заведённая И сданная после этой сдачи Z. nezavisim — проверяющий не из исполнителей z."""
    vse = ispolniteli_vse(c, z, _posledniaya_sdacha(c, z)) if vse is None else vse
    sid = int(sdacha_id)
    akt, ust = [], []
    if Q._tablica_est(c):
        for p in c.execute("SELECT * FROM priemka_proverka WHERE z=? AND verdikt IS NOT NULL ORDER BY id", (z,)):
            try:
                v = json.loads(p['verdikt'])
            except ValueError:
                continue
            itog = str(v.get('itog', '')).upper()
            if itog not in ('PASS', 'CHANGES'):
                continue
            x = dict(id=f's5:{p["id"]}', istochnik=f'проверка {p["proveryayushchij"]}', itog=itog, sha_list=[str(v.get('sha') or '').lower()], kto=Q.kto_norm(p['proveryayushchij']),
                     nezavisim=_nezavisim(p['proveryayushchij'], vse))
            (akt if int(p['versiya']) == sid else ust).append(x)
    for pr in Q.priemki_osnovy(c, z):
        s = _posledniaya_sdacha(c, pr['z'])
        if not s:
            continue
        m = re.match(r'^\W*(PASS|CHANGES)', str(s['tekst'] or ''), re.I)
        if not m:
            continue
        kto = Q.kto_norm(s['kto'] or pr['ispolnitel'] or '')
        sozd = c.execute("SELECT MIN(id) AS i FROM sobytiya WHERE z=? AND dejstvie='dobavlena'", (pr['z'],)).fetchone()['i']
        novaya = int(s['id']) > sid and sozd is not None and int(sozd) > sid
        x = dict(id=f's3:{pr["z"]}:{s["id"]}', istochnik=pr['z'], itog=m.group(1).upper(), sha_list=shas_verdikta(s['tekst']), kto=kto,
                 nezavisim=_nezavisim(kto, vse, Q.avtory_priemki(c, pr['z'])))
        (akt if novaya else ust).append(x)
    return akt, ust


def _baza_odnoj(c, r):
    """Часть разбора по ОДНОЙ базе (без git/gh): d(reshenie 'zhdet'|'vedushchij'|'kandidat', snimok). snimok = (id сдачи, набор вердиктов актуальной версии, SHA сдачи) — по нему primenit
    в транзакции убеждается, что пока шли git/CI, версия, вердикты и CR не изменились."""
    d = dict(z=r['z'], napr=r['napr'], reshenie='zhdet', prichina='', sha='', vsha='', istochnik='', snimok=None)
    sd = _posledniaya_sdacha(c, r['z'])
    if not sd:
        d.update(reshenie='vedushchij', prichina='в журнале нет записи сдачи')
        return d
    vse = ispolniteli_vse(c, r['z'], sd)
    akt, ust = verdikty_aktualnoj_versii(c, r['z'], sd['id'], vse)
    if not akt:
        d['prichina'] = 'вердикт PASS на прошлую версию сдачи (после сдачи вердикта нет)' if any(x['itog'] == 'PASS' for x in ust) else 'вердикта ещё нет'
        return d
    if any(x['itog'] == 'CHANGES' for x in akt):
        d.update(reshenie='vedushchij', prichina='вердикт CHANGES (CR) актуальной версии: решает ведущий')
        return d
    sha, pr = sha_sdachi(sd['tekst'])
    if not sha:
        d.update(reshenie='vedushchij', prichina=pr)
        return d
    d['sha'] = sha
    ok = [x for x in akt if x['itog'] == 'PASS' and any(sovmestimy(sha, s) for s in x['sha_list'])]
    if not ok:
        d.update(reshenie='vedushchij', prichina=f'SHA вердикта PASS не совпадает с SHA сдачи {sha[:9]} (вердикт указал: ' + (', '.join(sorted({s[:9] for x in akt for s in x['sha_list'] if s})) or 'SHA нет') + ')')
        return d
    nez = [x for x in ok if x['nezavisim']]
    if not nez:
        d.update(reshenie='vedushchij', prichina='PASS дан не независимым проверяющим (' + ', '.join(sorted({x['kto'] or 'имя не указано' for x in ok})) + ': он среди исполнителей/авторов задачи или имя не указано)')
        return d
    d['istochnik'] = nez[0]['istochnik']
    d['vsha'] = next(s for s in nez[0]['sha_list'] if sovmestimy(sha, s))
    d['snimok'] = (int(sd['id']), tuple(sorted(x['id'] for x in akt)), sha)
    d['reshenie'] = 'kandidat'
    return d


def _udalenno(kandidaty, okr):
    """Git/CI часть: свежая база, полный SHA, предок origin/main, CI на потомке в истории main. Меняет d в kandidaty: 'prinyat' | 'gotova' | 'vedushchij'."""
    def vsem(prichina):
        for d in kandidaty:
            d.update(reshenie='vedushchij', prichina=prichina)
    if not okr.obnovit():
        return vsem('не удалось обновить origin/main (git fetch на pakardev) — решает ведущий')
    pol = okr.polnyj(sorted({d['sha'] for d in kandidaty} | {d['vsha'] for d in kandidaty}))
    for d in kandidaty:
        a, b = pol.get(d['sha']), pol.get(d['vsha'])
        if not a or not b:
            d.update(reshenie='vedushchij', prichina=f'SHA {(d["sha"] if not a else d["vsha"])[:9]} не привести к полному (неоднозначный или нет в репозитории pakardev)')
        elif a != b:
            d.update(reshenie='vedushchij', prichina=f'SHA сдачи {d["sha"][:9]} и вердикта {d["vsha"][:9]} — разные коммиты')
        else:
            d['sha'] = a
    ost = [d for d in kandidaty if d['reshenie'] == 'kandidat']
    if not ost:
        return
    shas = sorted({d['sha'] for d in ost})
    pred, ci = okr.predok(shas), okr.ci(shas)
    for d in ost:
        p, g = pred.get(d['sha']), ci.get(d['sha'])
        if p is None:
            d.update(reshenie='vedushchij', prichina='не удалось проверить, предок ли SHA origin/main (pakardev недоступен?)')
        elif p == 'net':
            d.update(reshenie='vedushchij', prichina=f'SHA {d["sha"][:9]} нет в репозитории pakardev')
        elif not p:
            d.update(reshenie='gotova', prichina=f'проверена независимым PASS, SHA сдачи {d["sha"][:9]} ещё не предок origin/main — ждёт вливания (если влит squash/rebase — решает ведущий)')
        elif g is None:
            d.update(reshenie='vedushchij', prichina='не удалось проверить CI gate: на потомке в истории main нет прогона или он идёт (gh run list)')
        elif not g:
            d.update(reshenie='vedushchij', prichina=f'CI gate на SHA {d["sha"][:9]} и потомках в истории main не зелёный')
        else:
            d['reshenie'] = 'prinyat'


def razbor(c, okr, zadachi=None):
    """По КАЖДОЙ сданной (na_priemke) основной задаче → dict(z, napr, reshenie 'prinyat'|'gotova'|'vedushchij'|'zhdet', prichina, sha, istochnik, snimok).
    zhdet — вердикта актуальной версии ещё нет (в том числе только устаревший); vedushchij — вердикт есть, но условие не сошлось (строка «нужен ведущий: причина»);
    gotova — независимый PASS есть, SHA ещё не в origin/main (проверена, можно вливать); prinyat — всё сошлось, включая влив и зелёный CI."""
    out, kandidaty = [], []
    for r in (zadachi if zadachi is not None else c.execute("SELECT * FROM zadachi WHERE sost='na_priemke' ORDER BY id").fetchall()):
        if Q.imya_priemki(r['z']):      # приёмка сама автопринятию не подлежит: её закрывает prinyat основы
            continue
        d = _baza_odnoj(c, r)
        out.append(d)
        if d['reshenie'] == 'kandidat':
            kandidaty.append(d)
    if kandidaty:
        _udalenno(kandidaty, okr)
    return out


def stroka_prinyatiya(d):
    return f'автоприём {d["z"]} по PASS {d["istochnik"]}, SHA {d["sha"]}'


def _zamok_priemki(d):
    """Проверка ВНУТРИ транзакции prinyat: база перечитана и совпадает со снимком разбора (версия, вердикты, нет CR, статус)."""
    def proverka(c, r):
        d2 = _baza_odnoj(c, r)
        if d2['reshenie'] != 'kandidat' or d2['snimok'] != d['snimok']:
            raise Q.OcheredError(f'{d["z"]}: пока проверяли git и CI, изменились версия сдачи, вердикты или статус — не принято, решает ведущий')
    return proverka


def otmetit_gotova(c, d, teper=None):
    """Один раз на (z, SHA): событие proverena-k-vlivaniyu — «проверена, можно вливать». → True, если записано."""
    t = int(teper if teper is not None else time.time())
    with Q._Tx(c):
        if c.execute('SELECT 1 FROM sobytiya WHERE z=? AND dejstvie=? AND tekst=?', (d['z'], DEJSTVIE_GOTOVA, d['sha'])).fetchone():
            return False
        Q._log(c, t, d['z'], d['napr'], KTO_AVTO, DEJSTVIE_GOTOVA, d['sha'])
    return True


def primenit(c, okr, teper=None, propushcheno=None, otmecheno=None):
    """Автопринятие. Ключ выключен — отказ (OcheredError). Разбор делается заново на текущем состоянии; перед prinyat ещё и в той же транзакции (гонка: версия/вердикт/CR/статус).
    propushcheno — список, куда попадают отказанные в транзакции; otmecheno — «проверена, можно вливать» (запись события). → список принятых dict."""
    if not klyuch_vkl():
        raise Q.OcheredError('автопринятие выключено: ключ off по умолчанию, включает директор (ochered-rabochih avtopriem-klyuch on --kto …); сухой список — avtopriem без --primenit')
    prinyato = []
    for d in razbor(c, okr):
        if d['reshenie'] == 'gotova':
            if otmetit_gotova(c, d, teper) and otmecheno is not None:
                otmecheno.append(d)
            continue
        if d['reshenie'] != 'prinyat':
            continue
        try:
            Q.prinyat(c, d['z'], KTO_AVTO, teper=teper, proverka=_zamok_priemki(d))
        except Q.OcheredError as e:
            d.update(reshenie='vedushchij', prichina=str(e))
            if propushcheno is not None:
                propushcheno.append(d)
            continue
        prinyato.append(d)
    return prinyato


def cli(c, a, kto, okr=None):
    """ochered-rabochih avtopriem [--suho | --primenit]; без режима — сухо. Печатает число, «нужен ведущий: …» (только где вердикт есть, но не сошлось), «готова к вливанию: …» и строки в ХОД."""
    okr = okr or Udalennoe()
    primenit_ = '--primenit' in a
    rz = razbor(c, okr)
    sv = {k: sum(1 for d in rz if d['reshenie'] == k) for k in ('prinyat', 'gotova', 'vedushchij', 'zhdet')}
    print(f'на приёмке основных задач: {len(rz)} · можно принять кодом {sv["prinyat"]} · проверены, ждут вливания {sv["gotova"]} · нужен ведущий {sv["vedushchij"]} · ждут вердикта {sv["zhdet"]} · ключ {"ВКЛ" if klyuch_vkl() else "выкл"}')
    for d in rz:
        if d['reshenie'] == 'vedushchij':
            print(f'нужен ведущий: {d["z"]} — {d["prichina"]}')
        elif d['reshenie'] == 'gotova':
            print(f'готова к вливанию: {d["z"]} — {d["prichina"]}')
        elif d['reshenie'] == 'zhdet' and 'прошлую' in d['prichina']:
            print(f'ждёт: {d["z"]} — {d["prichina"]}')
    if not primenit_:
        for d in rz:
            if d['reshenie'] == 'prinyat':
                print(f'сухо: принял бы {d["z"]} — {stroka_prinyatiya(d)}')
        print('сухо: ничего не менялось')
        return 0
    propushcheno, otmecheno = [], []
    for d in primenit(c, okr, propushcheno=propushcheno, otmecheno=otmecheno):
        print('строка в ХОД: ' + stroka_prinyatiya(d))
    for d in propushcheno:
        print(f'нужен ведущий: {d["z"]} — {d["prichina"]}')
    for d in otmecheno:
        print(f'отмечено «проверена, можно вливать»: {d["z"]}, SHA {d["sha"]}')
    return 0
