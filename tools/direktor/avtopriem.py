#!/usr/bin/env python3
"""Z180-ochered-s46 (r13 №1, c7): АВТОПРИЁМ по PASS — prinyat кодом сданной задачи, но ТОЛЬКО когда сходится всё:
  (1) есть вердикт PASS АКТУАЛЬНОЙ версии сдачи: проверка s5 (priemka_proverka.versiya ≥ id последнего события sdana задачи) либо s3 «<Z>-priemka», сданная ПОЗЖЕ сдачи Z;
      ни одного CHANGES среди вердиктов актуальной версии;
  (2) SHA берётся ИЗ ЗАПИСИ сдачи базовой задачи (событие sdana), и он предок origin/main (git merge-base --is-ancestor, через ssh на pakardev);
  (3) тот же SHA указан в вердикте PASS (SHA вердикта = верх main не годится: сравнивается именно с SHA сдачи);
  (4) CI gate на этом SHA или на потомке — зелёный (gh run list).
Не совпало / не определить → не принимать: строка «нужен ведущий: причина». Каждое автопринятие — строка в ХОД «автоприём Z… по PASS …, SHA …».
Ключ ВЫКЛ по умолчанию (включает директор: `ochered-rabochih avtopriem-klyuch on --kto <директор>`). Режимы: --suho (список без действий, работает всегда) и --primenit (только при включённом ключе).
Приёмка основной задачи кодом = prinyat (он же закрывает её «-priemka*», s46b). Только очередь на router; git/gh — через ssh на pakardev (читают, ничего не меняют)."""
import json
import os
import re
import subprocess

import ochered_rabochih as Q

KTO_AVTO = 'avtopriem'
KLYUCH = '/home/common/.local/share/remlab/avtopriem-vkl'
PAKARDEV = 'pakar@192.168.0.44'
PROEKT_PD = '/home/pakar/igor/remlab'
CI_WORKFLOW = 'CI gate'
RE_SHA_SLOVO = re.compile(r'(?:коммит|commit|sha)[\s:=#]*([0-9a-f]{7,40})\b', re.I)
RE_HEX = re.compile(r'(?<![0-9a-zA-Z])[0-9a-f]{7,40}(?![0-9a-zA-Z])')
RE_PASS = re.compile(r'^\W*PASS', re.I)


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

class Udalennoe:
    """Проверки на pakardev через ssh, только чтение. predok(shas) → {sha: True|False|None}; ci(shas) → {sha: True|False|None} (None — не удалось проверить)."""

    def __init__(self, host=PAKARDEV, proekt=PROEKT_PD, taimaut=120):
        self.host, self.proekt, self.taimaut = host, proekt, taimaut

    def _ssh(self, skript):
        p = subprocess.run(['ssh', '-o', 'BatchMode=yes', self.host, 'bash -lc ' + _q(f'cd {self.proekt} && ' + skript)], capture_output=True, text=True, timeout=self.taimaut)
        return p.returncode, p.stdout

    def predok(self, shas):
        shas = [s for s in shas if re.fullmatch(r'[0-9a-f]{7,40}', s)]
        if not shas:
            return {}
        rc, out = self._ssh('for s in ' + ' '.join(shas) + '; do if git cat-file -e "$s^{commit}" 2>/dev/null; then if git merge-base --is-ancestor "$s" origin/main; then echo "$s 1"; else echo "$s 0"; fi; else echo "$s 0"; fi; done')
        res = {s: None for s in shas}
        for ln in out.splitlines():
            s, _, v = ln.partition(' ')
            if s in res and v in ('0', '1'):
                res[s] = v == '1'
        return res

    def ci(self, shas):
        shas = [s for s in shas if re.fullmatch(r'[0-9a-f]{7,40}', s)]
        if not shas:
            return {}
        rc, out = self._ssh(f'gh run list --workflow "{CI_WORKFLOW}" --branch main --limit 100 --json headSha,conclusion,status')
        res = {s: None for s in shas}
        try:
            runs = json.loads(out)
        except ValueError:
            return res
        zel = [r['headSha'] for r in runs if r.get('conclusion') == 'success' and re.fullmatch(r'[0-9a-f]{40}', r.get('headSha') or '')]
        if rc != 0:
            return res
        if not zel:
            return {s: False for s in shas}
        rc2, out2 = self._ssh('for s in ' + ' '.join(shas) + '; do ok=0; for h in ' + ' '.join(zel) + '; do if git merge-base --is-ancestor "$s" "$h" 2>/dev/null; then ok=1; break; fi; done; echo "$s $ok"; done')
        for ln in out2.splitlines():
            s, _, v = ln.partition(' ')
            if s in res and v in ('0', '1'):
                res[s] = v == '1'
        return res


def _q(s):
    import shlex
    return shlex.quote(s)


# --- разбор ------------------------------------------------------------------------------------------------------------------------------------------------------------

def _posledniaya_sdacha(c, z):
    return c.execute("SELECT id, t, tekst FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (z,)).fetchone()


def verdikty_aktualnoj_versii(c, z, sdacha_id):
    """→ (aktualnye, ustarevshie): списки dict(istochnik, itog 'PASS'|'CHANGES', sha_list, kto). s5 — priemka_proverka (versiya ≥ id сдачи), s3 — «<Z>-priemka*», последняя сдача которой позже сдачи Z."""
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
            x = dict(istochnik=f'проверка {p["proveryayushchij"]}', itog=itog, sha_list=[str(v.get('sha') or '').lower()], kto=p['proveryayushchij'])
            (akt if int(p['versiya']) >= int(sdacha_id) else ust).append(x)
    for pr in Q.priemki_osnovy(c, z):
        s = _posledniaya_sdacha(c, pr['z'])
        if not s:
            continue
        m = re.match(r'^\W*(PASS|CHANGES)', str(s['tekst'] or ''), re.I)
        if not m:
            continue
        x = dict(istochnik=pr['z'], itog=m.group(1).upper(), sha_list=shas_verdikta(s['tekst']), kto=pr['ispolnitel'] or '')
        (akt if int(s['id']) > int(sdacha_id) else ust).append(x)
    return akt, ust


def razbor(c, okr, zadachi=None):
    """По КАЖДОЙ сданной (na_priemke) основной задаче → dict(z, napr, reshenie 'prinyat'|'vedushchij'|'zhdet', prichina, sha, istochnik).
    zhdet — вердикта актуальной версии ещё нет (в том числе только устаревший); vedushchij — вердикт есть, но условие не сошлось (строка «нужен ведущий: причина»); prinyat — всё сошлось."""
    out, kandidaty = [], []
    for r in (zadachi if zadachi is not None else c.execute("SELECT * FROM zadachi WHERE sost='na_priemke' ORDER BY id").fetchall()):
        if Q.imya_priemki(r['z']):      # приёмка сама автопринятию не подлежит: её закрывает prinyat основы
            continue
        sd = _posledniaya_sdacha(c, r['z'])
        d = dict(z=r['z'], napr=r['napr'], reshenie='zhdet', prichina='', sha='', istochnik='')
        out.append(d)
        if not sd:
            d.update(reshenie='vedushchij', prichina='в журнале нет записи сдачи')
            continue
        akt, ust = verdikty_aktualnoj_versii(c, r['z'], sd['id'])
        if not akt:
            d['prichina'] = 'вердикт PASS на прошлую версию сдачи (после сдачи вердикта нет)' if any(x['itog'] == 'PASS' for x in ust) else 'вердикта ещё нет'
            continue
        if any(x['itog'] == 'CHANGES' for x in akt):
            d.update(reshenie='vedushchij', prichina='вердикт CHANGES (CR) актуальной версии: решает ведущий')
            continue
        sha, pr = sha_sdachi(sd['tekst'])
        if not sha:
            d.update(reshenie='vedushchij', prichina=pr)
            continue
        d['sha'] = sha
        ok = [x for x in akt if x['itog'] == 'PASS' and any(sovmestimy(sha, s) for s in x['sha_list'])]
        if not ok:
            d.update(reshenie='vedushchij', prichina=f'SHA вердикта PASS не совпадает с SHA сдачи {sha[:9]} (вердикт указал: ' + (', '.join(sorted({s[:9] for x in akt for s in x['sha_list'] if s})) or 'SHA нет') + ')')
            continue
        d['istochnik'] = ok[0]['istochnik']
        kandidaty.append(d)
    if kandidaty:
        shas = sorted({d['sha'] for d in kandidaty})
        pred, ci = okr.predok(shas), okr.ci(shas)
        for d in kandidaty:
            p, g = pred.get(d['sha']), ci.get(d['sha'])
            if p is None:
                d.update(reshenie='vedushchij', prichina='не удалось проверить, предок ли SHA origin/main (pakardev недоступен?)')
            elif not p:
                d.update(reshenie='vedushchij', prichina=f'SHA сдачи {d["sha"][:9]} не предок origin/main (не влит)')
            elif g is None:
                d.update(reshenie='vedushchij', prichina='не удалось проверить CI gate (gh run list)')
            elif not g:
                d.update(reshenie='vedushchij', prichina=f'CI gate на SHA {d["sha"][:9]} и потомках не зелёный / не найден')
            else:
                d['reshenie'] = 'prinyat'
    return out


def stroka_prinyatiya(d):
    return f'автоприём {d["z"]} по PASS {d["istochnik"]}, SHA {d["sha"]}'


def primenit(c, okr, teper=None):
    """Автопринятие. Ключ выключен — отказ (OcheredError). Перед каждым prinyat разбор делается заново на текущем состоянии (задача всё ещё na_priemke). → (список принятых dict, остальные разборы)."""
    if not klyuch_vkl():
        raise Q.OcheredError('автопринятие выключено: ключ off по умолчанию, включает директор (ochered-rabochih avtopriem-klyuch on --kto …); сухой список — avtopriem без --primenit')
    prinyato = []
    for d in razbor(c, okr):
        if d['reshenie'] != 'prinyat':
            continue
        r = c.execute('SELECT sost FROM zadachi WHERE z=?', (d['z'],)).fetchone()
        if not r or r['sost'] != 'na_priemke':
            continue
        Q.prinyat(c, d['z'], KTO_AVTO, teper=teper)
        prinyato.append(d)
    return prinyato


def cli(c, a, kto, okr=None):
    """ochered-rabochih avtopriem [--suho | --primenit]; без режима — сухо. Печатает число, «нужен ведущий: …» (только где вердикт есть, но не сошлось) и строки в ХОД."""
    okr = okr or Udalennoe()
    primenit_ = '--primenit' in a
    rz = razbor(c, okr)
    sv = {k: sum(1 for d in rz if d['reshenie'] == k) for k in ('prinyat', 'vedushchij', 'zhdet')}
    print(f'на приёмке основных задач: {len(rz)} · можно принять кодом {sv["prinyat"]} · нужен ведущий {sv["vedushchij"]} · ждут вердикта {sv["zhdet"]} · ключ {"ВКЛ" if klyuch_vkl() else "выкл"}')
    for d in rz:
        if d['reshenie'] == 'vedushchij':
            print(f'нужен ведущий: {d["z"]} — {d["prichina"]}')
        elif d['reshenie'] == 'zhdet' and 'прошлую' in d['prichina']:
            print(f'ждёт: {d["z"]} — {d["prichina"]}')
    if not primenit_:
        for d in rz:
            if d['reshenie'] == 'prinyat':
                print(f'сухо: принял бы {d["z"]} — {stroka_prinyatiya(d)}')
        print('сухо: ничего не менялось')
        return 0
    for d in primenit(c, okr):
        print('строка в ХОД: ' + stroka_prinyatiya(d))
    return 0
