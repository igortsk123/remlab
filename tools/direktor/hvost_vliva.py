#!/usr/bin/env python3
"""Z4111 (держит вливание, директор 1407, цель 5): СВЕРКА ХВОСТА «принято → SHA → в main → CI gate» КОДОМ, а не руками.
ЗАЧЕМ. Единого учёта «принято → выпущено» нет (Астра 08:50): r13 в 09:30 считала вручную — 184 задачи, ~60 карточек приёмки и 10 сдач без SHA путали счёт.
ТОЛЬКО ЧТЕНИЕ: очередь открывается mode=ro (или читается по ssh скриптом, который тоже только читает), git — rev-parse/rev-list/log/show/cat-file/merge-base/patch-id, gh — `run list`.
Ничего не пишет: ни в очередь, ни в репозиторий (без fetch), ни в копии и процессы c1. Какой origin/main виден — в шапке вывода (устарел — `git fetch` делает человек/c1, не этот модуль).

ЧТО ДЕЛАЕТ. По очереди берёт задачи «принята» и «на приёмке» за последние --dni суток (по последней сдаче/принятию), по каждой:
  • SHA ПОСЛЕДНЕЙ СДАЧИ (запись события sdana; разбор — `avtopriem.sha_sdachi`, один источник) и ВЕРДИКТ приёмки (проверка s5 или карточка «<Z>-priemka»: PASS/CHANGES + SHA вердикта, устаревший — помечен);
  • «В main» = ЛЮБОЙ из четырёх признаков (в таком порядке, первый найденный называется):
      1. SHA — предок origin/main;
      2. тот же patch-id: каждый коммит сдачи (origin/main..SHA) имеет двойника среди коммитов main (`git patch-id --stable`, -U0: перенос поверх изменившегося кода не мешает);
      3. файл ТЕСТА из текста сдачи (путь с «test»/«spec») есть в origin/main;
      4. номер Z назван в сообщении коммита main (граница: Z41 не цепляет Z411 и Z41-часть).
  • для влитых — CI gate (имя workflow — CI_WORKFLOW) на коммите, где задача влилась, ИЛИ на потомке: зелёный / красный (потомки только падали) / нет запусков / не проверено (gh недоступен).
ОТДЕЛЬНО, НЕ ХВОСТ: карточки «…-priemka» (это проверка, не код) и сдачи БЕЗ КОДА (в тексте нет SHA, и ни тест, ни номер Z в main не нашлись — посчитать нельзя, ведущий смотрит сам).
ХВОСТ = принята, код есть (SHA или файл), в main не найден. Ещё не принятые («на приёмке») в строку «принято…» не входят — отдельной строкой.

ВЫВОД: по направлениям «принято N · влито с зелёным M · ждут K»; списки «ждут» и «влито, но CI не зелёный»; карточки и «без кода»; ПОСЛЕДНЯЯ строка — «принято N · влито с зелёным M · ждут K» для сверок 12:00/16:00 (N = M + влито без зелёного + K).
  hvost_vliva.py [--dni 2] [--napr N] [--vse] [--repo ПУТЬ]        --vse печатает и строки влитых
Запуск — на pakardev (git/gh там); очередь: локальный файл, иначе ssh на router. Тесты — tools/ops/tests/test_hvost_vliva.py."""
import argparse
import inspect
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import avtopriem as A  # noqa: E402  (sha_sdachi, sovmestimy — один источник разбора SHA)

DB = '/home/common/.local/share/remlab/ochered-rabochih.sqlite'
ROUTER = 'common@192.168.0.195'
REPO = '~/igor/remlab'
REF = 'origin/main'
CI_WORKFLOW = 'CI gate'
DNI = 2
ZAPAS_DNEI = 7          # коммиты main ищутся не глубже «окно + запас»: задача не может влиться раньше, чем появилась
MAX_KOMMITOV_SDACHI = 50
MAX_TEKST = 6000


def iso(t):
    return datetime.fromtimestamp(int(t), timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


# --- очередь: только чтение -----------------------------------------------------------------------------------------------------------------------------------------

def vygruzit(c, cutoff, napr=None):
    """→ список dict по задачам «принята»/«на приёмке», чья последняя сдача/принятие не старше cutoff (epoch): z, napr, sost, karta, sdacha_id, sdacha_t, tekst, verdikt.
    Самодостаточна (только sqlite-курсор и json/re внутри): её исходник уходит на router по ssh как есть. Ничего не пишет."""
    import json
    import re
    rk = re.compile(r'^(.+)-priemka\d*$')
    rh = re.compile(r'(?<![0-9a-zA-Z])(?=[0-9a-f]*[0-9])[0-9a-f]{7,40}(?![0-9a-zA-Z])')
    sdachi, prinyato_t, karty = {}, {}, {}
    for id_, t, z, dej, tekst in c.execute("SELECT id, t, z, dejstvie, tekst FROM sobytiya WHERE dejstvie IN ('sdana','prinyata') ORDER BY id").fetchall():
        if dej == 'sdana':
            sdachi[z] = (id_, t, tekst or '')
            m = rk.match(z)
            if m:
                karty.setdefault(m.group(1), []).append((id_, t, tekst or '', z))
        else:
            prinyato_t[z] = t
    proverki = {}
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='priemka_proverka'").fetchone():
        for z, ver, vj, t in c.execute("SELECT z, versiya, verdikt, COALESCE(zakryta_t, priznak_t, vzyata_t, 0) FROM priemka_proverka WHERE verdikt IS NOT NULL ORDER BY id").fetchall():
            try:
                v = json.loads(vj)
            except ValueError:
                continue
            itog = str(v.get('itog', '')).upper()
            if itog in ('PASS', 'CHANGES'):
                proverki.setdefault(z, []).append((ver, t, itog, str(v.get('sha') or '').lower(), 'проверка ' + str(v.get('kto') or '')))
    sql, par = "SELECT z, napr, sost FROM zadachi WHERE sost IN ('prinyata','na_priemke') ORDER BY id", []
    if napr is not None:
        sql, par = "SELECT z, napr, sost FROM zadachi WHERE sost IN ('prinyata','na_priemke') AND napr=? ORDER BY id", [int(napr)]
    out = []
    for z, n, sost in c.execute(sql, par).fetchall():
        sd = sdachi.get(z)
        t_posl = max([x for x in (sd[1] if sd else 0, prinyato_t.get(z, 0) if sost == 'prinyata' else 0) if x] or [0])
        if not t_posl or t_posl < cutoff:
            continue
        sid = sd[0] if sd else 0
        kand = []
        for ver, t, itog, sha, ist in proverki.get(z, []):
            kand.append((t, itog, sha, ist, ver >= sid))
        for kid, kt, ktekst, kz in karty.get(z, []):
            m = re.search(r'PASS|CHANGES', ktekst[:80], re.I)
            if m:
                kand.append((kt, m.group(0).upper(), (rh.findall(ktekst.lower()) or [''])[0], kz, kid > sid))
        vd = None
        if kand:
            t, itog, sha, ist, akt = max(kand, key=lambda x: x[0])
            vd = dict(itog=itog, sha=sha, istochnik=ist, aktualen=bool(akt))
        out.append(dict(z=z, napr=n, sost=sost, karta=bool(rk.match(z)), sdacha_id=sid, sdacha_t=sd[1] if sd else 0, tekst=(sd[2] if sd else '')[:6000], verdikt=vd))
    return out


def skript_vygruzki(put, cutoff, napr):
    """Текст скрипта для `ssh router python3 -I -`: исходник vygruzit + чтение базы mode=ro + JSON в stdout."""
    return ('import json\nimport sqlite3\n' + inspect.getsource(vygruzit) +
            f"\nc = sqlite3.connect('file:' + {quote(put)!r} + '?mode=ro', uri=True, timeout=30)\nc.execute('PRAGMA query_only=1')\n"
            f"print(json.dumps(vygruzit(c, {int(cutoff)}, {napr!r})))\n")        # ASCII-вывод: на router кодировка терминала не важна


def chitat_ochered(cutoff, napr=None, put=None, run=subprocess.run):
    """Локальный файл очереди есть — читаем его (mode=ro); нет — ssh на router. Недоступна — исключение (модуль молча пустым не отвечает)."""
    import json
    put = put or os.environ.get('OCHERED_DB') or DB
    if os.path.exists(put):
        c = sqlite3.connect('file:' + quote(put) + '?mode=ro', uri=True, timeout=30)
        try:
            c.execute('PRAGMA query_only=1')
            return vygruzit(c, cutoff, napr)
        finally:
            c.close()
    p = run(['ssh', '-o', 'BatchMode=yes', ROUTER, 'python3', '-I', '-'], input=skript_vygruzki(DB, cutoff, napr), capture_output=True, encoding='utf-8', timeout=180)
    if p.returncode != 0:
        raise RuntimeError('очередь недоступна: ssh router rc=%s %s' % (p.returncode, (p.stderr or '').strip()[:200]))
    return json.loads(p.stdout)


# --- git и CI: только чтение --------------------------------------------------------------------------------------------------------------------------------------

class Git:
    def __init__(self, repo=None, ref=REF, run=subprocess.run):
        self.repo = os.path.expanduser(repo or os.environ.get('HVOST_REPO') or REPO)
        self.ref, self.run = ref, run
        self._pid = {}
        self._pid_main = {}
        self._predki = None
        self._log_main = None

    def g(self, *a, inp=None, timeout=120):
        try:
            # surrogateescape: в диффах живого main бывают байты не UTF-8 (0xd4 …) — без этого весь отчёт падал; и в patch-id байты уходят обратно те же
            p = self.run(['git', '-C', self.repo, *a], input=inp, capture_output=True, encoding='utf-8', errors='surrogateescape', timeout=timeout)
        except (subprocess.TimeoutExpired, OSError):
            return 124, ''
        return p.returncode, p.stdout

    def verh(self):
        rc, out = self.g('log', '-1', '--format=%H %cI', self.ref)
        return out.strip() if rc == 0 else ''

    def polnyj(self, sha):
        """Полный SHA коммита или None (нет такого объекта в этой копии)."""
        if not re.fullmatch(r'[0-9a-fA-F]{7,40}', sha or ''):
            return None
        rc, out = self.g('rev-parse', '--verify', '--quiet', sha + '^{commit}')
        return out.strip() if rc == 0 and out.strip() else None

    def predok(self, sha):
        """sha — предок (или сам) origin/main. Один `git rev-list` на отчёт вместо merge-base на каждую задачу; сбой → по одному."""
        if self._predki is None:
            rc, out = self.g('rev-list', self.ref, timeout=120)
            self._predki = set(out.split()) if rc == 0 and out.strip() else set()
        if self._predki:
            return sha in self._predki
        return self.g('merge-base', '--is-ancestor', sha, self.ref)[0] == 0

    def svoi_kommity(self, sha):
        """Коммиты сдачи: достижимые из SHA и не достижимые из main (старые первыми); None — слишком много/не удалось."""
        rc, out = self.g('rev-list', '--reverse', '--no-merges', f'{self.ref}..{sha}')
        if rc != 0:
            return None
        ls = out.split()
        return ls if len(ls) <= MAX_KOMMITOV_SDACHI else None

    def patch_id(self, kommit):
        """patch-id коммита (-U0: перенос поверх изменившегося кода не мешает); None — пустой дифф или сбой. Считается один раз на коммит."""
        if kommit not in self._pid:
            self._pid[kommit] = None
            rc, out = self.g('diff-tree', '-p', '-U0', '--no-commit-id', kommit)
            if rc == 0 and out.strip():
                rc, o2 = self.g('patch-id', '--stable', inp=out)
                self._pid[kommit] = o2.split()[0] if rc == 0 and o2.split() else None
        return self._pid[kommit]

    def patchi_main(self, since):
        """{patch-id: коммит main} за окно: ОДИН `git log -p -U0 | git patch-id --stable` на весь отчёт (кэш по since); пусто при сбое.
        Ограничение по файлам коммита сдачи (git log -- файлы на каждую задачу) было втрое дольше: сотни вызовов по 0,1 с."""
        if since not in self._pid_main:
            pm = self._pid_main[since] = {}
            rc, out = self.g('log', '-p', '-U0', '--no-merges', '--no-color', '--since=' + iso(since), '--format=commit %H', self.ref, timeout=300)
            if rc == 0 and out.strip():
                rc2, o2 = self.g('patch-id', '--stable', inp=out, timeout=300)
                for ln in (o2 if rc2 == 0 else '').splitlines():
                    a = ln.split()
                    if len(a) == 2:
                        pm.setdefault(a[0], a[1])          # первый в выводе log = самый новый
        return self._pid_main[since]

    def dvojnik_v_main(self, kommit, since):
        """Коммит main (не старше since) с тем же patch-id, что у kommit; None — нет."""
        pid = self.patch_id(kommit)
        return self.patchi_main(since).get(pid) if pid else None

    def sushchestvuet_v_main(self, put):
        return self.g('cat-file', '-e', f'{self.ref}:{put}')[0] == 0

    def kommit_dobavivshij(self, put):
        rc, out = self.g('log', '--format=%H', '--diff-filter=A', self.ref, '--', put)
        ls = out.split() if rc == 0 else []
        if ls:
            return ls[-1]
        rc, out = self.g('log', '-1', '--format=%H', self.ref, '--', put)
        return out.strip() if rc == 0 else ''

    def log_main(self, since):
        """[(коммит, полное сообщение)] за окно."""
        if self._log_main is None:
            rc, out = self.g('log', '--no-color', '--since=' + iso(since), '--format=%H%x1f%B%x1e', self.ref, timeout=300)
            self._log_main = []
            if rc == 0:
                for blok in out.split('\x1e'):
                    h, _, msg = blok.strip().partition('\x1f')
                    if re.fullmatch(r'[0-9a-f]{40}', h):
                        self._log_main.append((h, msg))
        return self._log_main

    def dostizhimye(self, golovy):
        """Множество коммитов, достижимых из любой из голов (каждая голова, которой нет в копии, пропускается)."""
        ok = [h for h in golovy if re.fullmatch(r'[0-9a-f]{40}', h or '') and self.g('cat-file', '-e', h + '^{commit}')[0] == 0]
        if not ok:
            return set()
        rc, out = self.g('rev-list', *ok, timeout=300)
        return set(out.split()) if rc == 0 else set()


class Ci:
    """Запуски workflow «CI gate» на main: gh run list (только чтение). zapuski() → список dict(headSha, conclusion, status) или None (gh недоступен)."""

    def __init__(self, repo=None, workflow=CI_WORKFLOW, run=subprocess.run):
        self.repo = os.path.expanduser(repo or os.environ.get('HVOST_REPO') or REPO)
        self.workflow, self.run = workflow, run

    def zapuski(self):
        import json
        try:
            p = self.run(['gh', 'run', 'list', '--workflow', self.workflow, '--branch', 'main', '--limit', '300', '--json', 'headSha,conclusion,status'], cwd=self.repo, capture_output=True, text=True, timeout=90)
            if p.returncode != 0:
                return None
            return json.loads(p.stdout)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            return None


# --- разбор ----------------------------------------------------------------------------------------------------------------------------------------------------------

RE_PUT = re.compile(r'(?<![\w./~-])((?:[\w.\-\[\]@]+/)+[\w.\-\[\]@]+\.(?:py|tsx?|jsx?|mjs|sh))(?![\w/])')


def puti_testov(tekst):
    """Пути файлов тестов из текста сдачи: внутри репо (не ~/, не remlab-logs, не абсолютные), в пути есть «test» или «spec»."""
    out = []
    for m in RE_PUT.finditer(str(tekst or '')):
        p = m.group(1)
        if re.search(r'remlab-logs|^\.\./|^/', p) or not re.search(r'test|spec', p, re.I) or p in out:
            continue
        out.append(p)
    return out


def z_v_soobshchenii(z, msg):
    """Номер Z назван в сообщении коммита: слева не буква/цифра, справа не буква/цифра/«-буква» (Z41 ≠ Z411, Z41 ≠ Z41-ochered-s53)."""
    return re.search(r'(?<![A-Za-zА-Яа-я0-9])' + re.escape(z) + r'(?![\w])(?!-\w)', msg or '') is not None


def _mesto_vliva(d, git, since_zapas):
    """→ (признак, коммит main, где приземлилась) первый найденный по порядку 1,2,4,3; иначе ('', '')."""
    sha = d['sha_polnyj']
    if sha and git.predok(sha):
        return 'предок main', sha
    if sha:
        ks = git.svoi_kommity(sha)
        if ks:
            nashli = []
            for k in ks:
                h = git.dvojnik_v_main(k, since_zapas)
                if not h:
                    nashli = None
                    break
                nashli.append(h)
            if nashli:
                return 'тот же patch-id', nashli[-1]
    for h, msg in git.log_main(since_zapas):
        if z_v_soobshchenii(d['z'], msg):
            return 'номер Z в коммите', h
    for p in puti_testov(d['tekst']):
        if git.sushchestvuet_v_main(p):
            return 'файл теста в main', git.kommit_dobavivshij(p)
    return '', ''


def mnozhestva_ci(git, zapuski):
    """(зелёные, красные): коммиты, достижимые из головы зелёного / красного запуска «CI gate»; None — gh недоступен."""
    if zapuski is None:
        return None
    return (git.dostizhimye([r.get('headSha') for r in zapuski if r.get('conclusion') == 'success']),
            git.dostizhimye([r.get('headSha') for r in zapuski if r.get('conclusion') == 'failure']))


def status_ci(mn, kommit):
    """«зелёный» (этот коммит или потомок с зелёным CI gate) | «красный» (потомки есть, и все падали) | «нет запусков» | «не проверено» (gh недоступен)."""
    if mn is None:
        return 'не проверено'
    zel, kr = mn
    if kommit in zel:
        return 'зелёный'
    if kommit in kr:
        return 'красный'
    return 'нет запусков'


def razobrat(zadachi, git, zapuski, cutoff):
    """По каждой задаче → dict: z, napr, sost, kategoriya 'karta'|'vlito'|'zhdet'|'bez_koda', sha, vverdikt, priznak, kommit, ci, prichina."""
    since = cutoff - ZAPAS_DNEI * 86400
    mn = mnozhestva_ci(git, zapuski)
    out = []
    for r in zadachi:
        d = dict(z=r['z'], napr=r['napr'], sost=r['sost'], kategoriya='', sha='', sha_polnyj='', tekst=r.get('tekst') or '', verdikt=r.get('verdikt'),
                 priznak='', kommit='', ci='', prichina='')
        out.append(d)
        if r.get('karta'):
            d['kategoriya'] = 'karta'
            continue
        sha, pr = A.sha_sdachi(d['tekst'])
        d['sha'] = sha or ''
        est_sha = bool(sha) or 'несколько' in pr
        if sha:
            d['sha_polnyj'] = git.polnyj(sha) or ''
            if not d['sha_polnyj']:
                d['prichina'] = f'SHA {sha[:9]} нет в основной копии'
        elif est_sha:
            d['prichina'] = pr
        priznak, kommit = _mesto_vliva(d, git, since)
        if priznak:
            d.update(kategoriya='vlito', priznak=priznak, kommit=kommit, prichina='')
            d['ci'] = status_ci(mn, kommit) if kommit else 'нет запусков'
        elif est_sha or puti_testov(d['tekst']):
            d['kategoriya'] = 'zhdet'
            d['prichina'] = d['prichina'] or (f'SHA {sha[:9]} не в main' if sha else 'файл теста не в main, SHA нет')
        else:
            d['kategoriya'] = 'bez_koda'
            d['prichina'] = 'в сдаче нет SHA, тест и номер Z в main не найдены' if r.get('sdacha_id') else 'нет записи сдачи'
    return out


def podschet(rz):
    """{принято, zel, vlito_ne_zel, zhdet} по принятым задачам с кодом (карточки и «без кода» не входят) + {na_priemke, karty, bez_koda}."""
    pr = [d for d in rz if d['sost'] == 'prinyata' and d['kategoriya'] in ('vlito', 'zhdet')]
    s = dict(prinyato=len(pr),
             zel=sum(1 for d in pr if d['kategoriya'] == 'vlito' and d['ci'] == 'зелёный'),
             vlito_ne_zel=sum(1 for d in pr if d['kategoriya'] == 'vlito' and d['ci'] != 'зелёный'),
             zhdet=sum(1 for d in pr if d['kategoriya'] == 'zhdet'))
    s['na_priemke'] = sum(1 for d in rz if d['sost'] == 'na_priemke' and d['kategoriya'] in ('vlito', 'zhdet'))
    s['karty'] = sum(1 for d in rz if d['kategoriya'] == 'karta')
    s['bez_koda'] = sum(1 for d in rz if d['kategoriya'] == 'bez_koda')
    return s


def stroka_itog(s):
    return f'принято {s["prinyato"]} · влито с зелёным {s["zel"]} · ждут {s["zhdet"]}'


def _vd(d):
    v = d.get('verdikt')
    if not v:
        return 'вердикта нет'
    t = v['itog'] + ('' if v.get('aktualen') else ' (на прошлую сдачу)')
    if v.get('sha') and d['sha'] and not A.sovmestimy(v['sha'], d['sha']):
        t += f' (SHA вердикта {v["sha"][:9]})'
    return t


def otchet(rz, shapka='', vse=False):
    """Текст отчёта (список строк); последняя — итоговая строка для сверок."""
    L = [shapka] if shapka else []
    for n in sorted({d['napr'] for d in rz}):
        L.append(f'напр {n}: ' + stroka_itog(podschet([d for d in rz if d['napr'] == n])))
    zh = [d for d in rz if d['sost'] == 'prinyata' and d['kategoriya'] == 'zhdet']
    L.append(f'ждут — принято, в main не найдено ({len(zh)}):')
    L += [f'  {d["z"]} напр {d["napr"]} · SHA {d["sha"][:9] or "—"} · {_vd(d)} · {d["prichina"]}' for d in zh] or ['  нет']
    ne = [d for d in rz if d['sost'] == 'prinyata' and d['kategoriya'] == 'vlito' and d['ci'] != 'зелёный']
    L.append(f'влито, но CI gate не зелёный ({len(ne)}):')
    L += [f'  {d["z"]} напр {d["napr"]} · {d["priznak"]} · коммит {d["kommit"][:9]} · CI: {d["ci"]}' for d in ne] or ['  нет']
    pp = [d for d in rz if d['sost'] == 'na_priemke' and d['kategoriya'] in ('vlito', 'zhdet')]
    L.append(f'на приёмке с кодом (в «принято» не входят): {len(pp)} · из них уже в main {sum(1 for d in pp if d["kategoriya"] == "vlito")}')
    if vse:
        L += [f'  {d["z"]} напр {d["napr"]} · {d["sost"]} · SHA {d["sha"][:9] or "—"} · {_vd(d)} · ' + (f'в main: {d["priznak"]} · CI: {d["ci"]}' if d['kategoriya'] == 'vlito' else d['prichina']) for d in pp]
    bk = [d for d in rz if d['kategoriya'] == 'bez_koda']
    sp = bk if vse else bk[:12]
    L.append(f'сдачи без кода — не хвост ({len(bk)}): ' + ((', '.join(d['z'] for d in sp) + (' … (все — с --vse)' if len(bk) > len(sp) else '')) if bk else 'нет'))
    kt = [d for d in rz if d['kategoriya'] == 'karta']
    L.append(f'карточки приёмки — не хвост ({len(kt)}): ' + (', '.join(d['z'] for d in kt[:12]) + (' …' if len(kt) > 12 else '') if kt else 'нет'))
    if vse:
        L.append('все принятые с кодом:')
        L += [f'  {d["z"]} напр {d["napr"]} · SHA {d["sha"][:9] or "—"} · ' + (f'в main: {d["priznak"]} · CI: {d["ci"]}' if d['kategoriya'] == 'vlito' else 'ЖДЁТ: ' + d['prichina']) for d in rz if d['sost'] == 'prinyata' and d['kategoriya'] in ('vlito', 'zhdet')]
    L.append(stroka_itog(podschet(rz)))
    return L


def sobrat(a, teper=None, git=None, ci=None, chitat=None):
    teper = int(teper if teper is not None else time.time())
    cutoff = teper - int(a.dni) * 86400
    git = git or Git(a.repo)
    ci = ci or Ci(a.repo)
    zad = (chitat or chitat_ochered)(cutoff, a.napr)
    rz = razobrat(zad, git, ci.zapuski(), cutoff)
    shapka = f'Хвост вливания · {git.ref} {git.verh() or "НЕ ВИДЕН"} · окно {a.dni} сут · задач в окне {len(rz)}'
    return otchet(rz, shapka, a.vse)


def main(argv=None, **kw):
    ap = argparse.ArgumentParser(description='Сверка хвоста «принято → SHA → в main → CI gate» (только чтение).')
    ap.add_argument('--dni', type=int, default=DNI)
    ap.add_argument('--napr', type=int, default=None)
    ap.add_argument('--vse', action='store_true')
    ap.add_argument('--repo', default=None)
    a = ap.parse_args(argv)
    for ln in sobrat(a, **kw):
        print(ln)
    return 0


if __name__ == '__main__':
    sys.exit(main())
