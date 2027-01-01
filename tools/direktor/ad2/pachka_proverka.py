#!/usr/bin/env python3
"""AD2 · ОБЩАЯ ПРОВЕРКА ПАЧКИ (Z180-pachka-p2; решение Астры napr1 31.12 23:09 — «гибрид»).

Приёмщик уже проверил каждую задачу по одной (PASS). Здесь ведущий направления проверяет ОДОБРЕННЫЕ задачи пачки ВМЕСТЕ: по списку «Z = SHA» модуль
1. берёт СВЕЖИЙ origin/main (fetch), фиксирует его SHA;
2. делает отдельную копию (git worktree --detach) ВНЕ основной папки и вливает в неё ветки по SHA по порядку списка (merge --no-ff);
   задача, что не влилась (конфликт или нет SHA), отделяется — `merge --abort`, причина = файлы конфликта; остальные идут дальше;
3. запускает ОДИН na-azure на копию: typecheck + eslint (если в diff есть .ts/.tsx), pytest и vitest файлов задач — одним скриптом;
4. при провале делит пачку пополам (не больше 2 раз), «невыясненные» после двух делений проверяет по одной;
5. выдаёт результат ПО КАЖДОЙ Z: ok / upala / konflikt / ne_proveryeno (cpu1 недоступна — задачу НЕ винит), SHA итогового дерева (слияния без отделённых),
   SHA main, по которому собрано, и журнал прогонов. Копию чистит (`git worktree remove`), сколько бы прогонов ни было и что бы ни упало.

Если после отделения хоть одной задачи пачка изменилась — итоговое дерево (только ok-задачи) проверяется ещё раз (`final`); c1 вливает пачку ОДНИМ влитием именно по этому SHA.
Модуль ничего не пушит, в очередь и окна не пишет, свои ветки не трогает. Вердикты по задачам остаются отдельными.

    python pachka_proverka.py proverit --z Z1=SHA1 --z Z2=SHA2 [--main origin/main] [--bez-fetch] [--koren ДИР] [--json ФАЙЛ]
    python pachka_proverka.py proverit --pachka N [--db ФАЙЛ]      # состав из таблицы pachka_z (создаёт pachka_podbor.py)
Код возврата: 0 — все ok (или «нечего запускать» — отдельный признак nechego_zapuskat, не ok); 1 — есть upala/konflikt; 2 — cpu1 недоступна (ничего не проверено);
3 — отказ до прогона (fetch не удался, пачка пуста, нет базы/таблицы pachka_z). Итоговое дерево держится ссылкой refs/pachka-proverka/<SHA> (переживает worktree remove и gc).
"""
import argparse
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import time
from urllib.parse import quote

MAX_DELENIJ = 2                    # «делит пополам ≤ 2 раза», потом по одной
NA_AZURE = os.path.expanduser('~/remlab-logs/na-azure')
PY_CPU1 = '/home/remlab/venvs/scout/bin/python'      # как в na-azure: pytest на cpu1
SKRIPT = '.pachka-proverka.sh'      # лежит в копии (не в индексе) — едет на cpu1 вместе с ней
KOREN_KOPIJ = '~/remlab-wt'
NECHEGO = 'nechego_zapuskat'        # признак: слияние чистое, но проверять нечем (в diff нет ни тестов, ни ts) — НЕ «ok»
REF_DEREVA = 'refs/pachka-proverka'    # итоговое дерево держим ссылкой, чтобы оно не пропало после worktree remove (c1 берёт по SHA)
ZELENYE = ('ok', NECHEGO)              # статусы «не упала, не в конфликте»
NEDOSTUPNO_RC = (125, 126)          # код azure_run «cpu1 недоступна / нет места»
DB_PO_UMOLCHANIYU = '~/.local/share/remlab/ochered-rabochih.sqlite'
_GIT = ['git', '-c', 'user.name=pachka-proverka', '-c', 'user.email=pachka@localhost', '-c', 'commit.gpgsign=false']


class PachkaProverkaError(Exception):
    pass


class Nedostupno(Exception):
    """cpu1 не смогла принять копию или прогон (код 125/126) — это не вина задач."""


def git(repo, *args, check=True):
    env = {k: v for k, v in os.environ.items() if k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE')}
    p = subprocess.run(_GIT + list(args), cwd=repo, capture_output=True, text=True, env=env)
    if check and p.returncode != 0:
        raise PachkaProverkaError(f'git {" ".join(args)}: {(p.stderr or p.stdout).strip()[:300]}')
    return p


# ── какие проверки нужны задачам ───────────────────────────────────────────────────────────────────────────────────────────────────────
_PYTEST_RE = re.compile(r'(^|/)test_[^/]*\.py$')
_VITEST_RE = re.compile(r'(^|/)tests/unit/.*\.test\.ts$')      # vitest берёт только tests/unit/**/*.test.ts (.tsx не запускает)


def klassy(files):
    """Файлы diff → {'pytest': [...], 'vitest': [...], 'ts': [...], 'py_kod': [...]} (без повторов, по порядку)."""
    out = {'pytest': [], 'vitest': [], 'ts': [], 'py_kod': []}
    for f in files:
        if _PYTEST_RE.search(f):
            out['pytest'].append(f)
        elif f.endswith('.py'):
            out['py_kod'].append(f)
        if _VITEST_RE.search(f):
            out['vitest'].append(f)
        if f.endswith(('.ts', '.tsx')):
            out['ts'].append(f)
    return {k: list(dict.fromkeys(v)) for k, v in out.items()}


def testy_k_kodu(f):
    """`d/x.py` → `d/tests/test_x.py` (рядом лежащий тест модуля, если есть)."""
    d, n = os.path.split(f)
    return os.path.join(d, 'tests', 'test_' + n)


def plan_proverok(kopiya, files):
    """План одного прогона по объединённому списку файлов задач, только по тем, что есть в копии. → dict(typecheck, eslint[], pytest[], vitest[])."""
    k = klassy(files)
    est = lambda f: os.path.isfile(os.path.join(kopiya, f))      # noqa: E731
    pytest_ = [f for f in k['pytest'] if est(f)]
    for f in k['py_kod']:
        t = testy_k_kodu(f)
        if est(t) and t not in pytest_:
            pytest_.append(t)
    ts = [f for f in k['ts'] if est(f)]
    return dict(typecheck=bool(ts), eslint=ts, pytest=pytest_, vitest=[f for f in k['vitest'] if est(f)])


def tekst_skripta(plan):
    """Один bash-скрипт: шаги по очереди, все выполняются; в конце «== rc <шаг> <код>» по каждому и «== itog <0|1>»."""
    s = ['#!/usr/bin/env bash', 'cd "$(dirname "$0")"', 'itog=0']

    def shag(imya, cmd):
        s.append(f'echo "== shag {imya}"')
        s.append(cmd)
        s.append(f'r=$?; echo "== rc {imya} $r"; [ "$r" -ne 0 ] && itog=1')
    if plan['typecheck']:
        shag('typecheck', 'pnpm typecheck')
    if plan['eslint']:
        shag('eslint', 'pnpm exec eslint ' + ' '.join(shlex.quote(f) for f in plan['eslint']))
    if plan['pytest']:
        shag('pytest', f'{PY_CPU1} -m pytest -q -x ' + ' '.join(shlex.quote(f) for f in plan['pytest']))
    if plan['vitest']:
        shag('vitest', 'pnpm exec vitest run ' + ' '.join(shlex.quote(f) for f in plan['vitest']))
    if not (plan['typecheck'] or plan['pytest'] or plan['vitest']):
        s.append('echo "== nechego"')
    s.append('echo "== itog $itog"; exit $itog')
    return '\n'.join(s) + '\n'


def razobrat_vyvod(out):
    """Вывод прогона → ({шаг: код}, есть_ли_итог). Упавшие шаги — по «== rc …»."""
    rcs = {m.group(1): int(m.group(2)) for m in re.finditer(r'^== rc (\w+) (\d+)\s*$', out or '', re.M)}
    return rcs, bool(re.search(r'^== itog \d', out or '', re.M))


def na_azure(kopiya, skript, okno, t):
    """Один прогон на cpu1: `na-azure bash <скрипт>` из корня копии. → (код, вывод). Код 125/126 — Nedostupno выше по стеку."""
    env = dict(os.environ, REMLAB_OKNO=okno, NA_AZURE_T=str(t))
    p = subprocess.run(['bash', NA_AZURE, 'bash', skript], cwd=kopiya, capture_output=True, text=True, env=env, timeout=t + 120)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


# ── копия и слияние ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def svezhij_main(repo, main_ref, fetch):
    if fetch and '/' in main_ref:
        udal, vetka = main_ref.split('/', 1)
        p = git(repo, 'fetch', '-q', udal, vetka, check=False)
        if p.returncode != 0:
            raise PachkaProverkaError(f'fetch {main_ref} не удался: {(p.stderr or "").strip()[:200]} — свежий main не получен, пачку не собираю')
    return git(repo, 'rev-parse', '--verify', main_ref + '^{commit}').stdout.strip()


def derzhat_derevo(repo, derevo):
    """Ссылка refs/pachka-proverka/<SHA> на итоговое дерево: переживает worktree remove и gc. Возвращает имя ссылки."""
    ref = f'{REF_DEREVA}/{derevo}'
    git(repo, 'update-ref', ref, derevo)
    return ref


def sdelat_kopiyu(repo, main_sha, koren, metka):
    koren = os.path.expanduser(koren)
    os.makedirs(koren, exist_ok=True)
    put = os.path.join(koren, f'pachka-{metka}-{int(time.time() * 1000) % 10**9}')
    git(repo, 'worktree', 'add', '-q', '--detach', put, main_sha)
    return put


def ubrat_kopiyu(repo, put):
    """Убрать копию через git (не rm). → True, если её больше нет."""
    git(repo, 'worktree', 'remove', '--force', put, check=False)
    git(repo, 'worktree', 'prune', check=False)
    return not os.path.exists(put)


def vlit(repo, kopiya, main_sha, items):
    """Влить ветки по SHA в копию по порядку. → (влитые [(z, sha)], отделённые {z: причина}). Конфликтную — merge --abort, в дерево не попадает."""
    vlity, otdeleny = [], {}
    for z, sha in items:
        if git(repo, 'cat-file', '-e', sha + '^{commit}', check=False).returncode != 0:
            otdeleny[z] = f'SHA {sha[:12]} нет в репозитории'
            continue
        p = git(kopiya, 'merge', '--no-ff', '--no-edit', '-m', f'pachka: {z}', sha, check=False)
        if p.returncode == 0:
            vlity.append((z, sha))
            continue
        fajly = [x for x in git(kopiya, 'diff', '--name-only', '--diff-filter=U', check=False).stdout.split() if x]
        git(kopiya, 'merge', '--abort', check=False)
        otdeleny[z] = ('конфликт при слиянии с main и уже влитыми задачами пачки: ' + ', '.join(fajly[:8])) if fajly else f'слияние не удалось: {(p.stderr or p.stdout).strip()[:160]}'
    return vlity, otdeleny


def izmenennye(repo, main_sha, sha):
    p = git(repo, 'diff', '--name-only', f'{main_sha}...{sha}', check=False)
    return [x for x in p.stdout.split('\n') if x]


# ── прогон и разбор ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
class Proverka:
    def __init__(self, repo, main_ref='origin/main', fetch=True, koren=KOREN_KOPIJ, okno='pachka', t=1200, runner=None, final=True, log=None):
        self.repo, self.main_ref, self.fetch, self.koren, self.okno, self.t = repo, main_ref, fetch, koren, okno, t
        self.runner = runner or na_azure
        self.final = final
        self.log = log or (lambda s: print(s, file=sys.stderr))
        self.main_sha = None
        self.rez = {}          # z → dict(status, prichina, sha)
        self.progony = []      # журнал: dict(z=[…], rc, ok, derevo, shagi)
        self.kopij_ostalos = []

    def _mark(self, z, sha, status, prichina=''):
        self.rez[z] = dict(status=status, prichina=prichina, sha=sha)

    def progon(self, items, metka):
        """Один прогон: копия от main_sha → слияние items → один na-azure → копия убрана. → dict(ok, vlity, derevo, rc, shagi). Отделённые при слиянии — сразу 'konflikt'."""
        put = sdelat_kopiyu(self.repo, self.main_sha, self.koren, metka)
        try:
            vlity, otdeleny = vlit(self.repo, put, self.main_sha, items)
            for z, prichina in otdeleny.items():
                self._mark(z, dict(items)[z], 'konflikt', prichina)
            derevo = git(put, 'rev-parse', 'HEAD').stdout.strip()
            if not vlity:
                return dict(ok=False, vlity=[], derevo=derevo, rc=None, shagi={}, pusto=True)
            files = []
            for z, sha in vlity:
                files += izmenennye(self.repo, self.main_sha, sha)
            plan = plan_proverok(put, list(dict.fromkeys(files)))
            with open(os.path.join(put, SKRIPT), 'w', encoding='utf8') as f:
                f.write(tekst_skripta(plan))
            rc, out = self.runner(put, SKRIPT, self.okno, self.t)
            if rc in NEDOSTUPNO_RC:
                raise Nedostupno((out or '').strip().splitlines()[-1][:200] if (out or '').strip() else f'код {rc}')
            shagi, est_itog = razobrat_vyvod(out)
            ok = rc == 0 and est_itog and all(v == 0 for v in shagi.values())
            r = dict(ok=ok, vlity=vlity, derevo=derevo, rc=rc, shagi=shagi, plan=plan, hvost=(out or '')[-600:])
            self.progony.append(dict(z=[z for z, _ in vlity], rc=rc, ok=ok, derevo=derevo, shagi=shagi))
            self.log(f'прогон {[z for z, _ in vlity]}: rc={rc} {"ok" if ok else "ПАДАЕТ"} {shagi}')
            return r
        finally:
            if not ubrat_kopiyu(self.repo, put):
                self.kopij_ostalos.append(put)

    def _otmetit_ok(self, r, primechanie=''):
        plan = r.get('plan')
        nechego = bool(plan) and not (plan['typecheck'] or plan['pytest'] or plan['vitest'])
        for z, sha in r['vlity']:
            if nechego:       # ничего не запускалось: это не «ok» (зелёный тест), а отдельный признак
                self._mark(z, sha, NECHEGO, primechanie or 'нечего запускать (в diff нет ни тестов, ни ts)')
            else:
                self._mark(z, sha, 'ok', primechanie)

    def _razbit(self, gruppa, glubina):
        """gruppa (список (z, sha)) УЖЕ упала целиком. Делим пополам, пока glubina < MAX_DELENIJ; дальше — по одной."""
        if len(gruppa) == 1:
            z, sha = gruppa[0]
            self._mark(z, sha, 'upala', 'тесты или проверка типов упали: ' + self._prichina)
            return
        if glubina >= MAX_DELENIJ:
            for z, sha in gruppa:
                r = self.progon([(z, sha)], f'{z[:12]}')
                if r['ok']:
                    self._otmetit_ok(r)
                elif not r.get('pusto'):
                    self._mark(z, sha, 'upala', 'по одной: ' + self._opisat(r))
        else:
            m = len(gruppa) // 2
            for polovina in (gruppa[:m], gruppa[m:]):
                r = self.progon(polovina, f'p{glubina + 1}')
                ostalis = [(z, s) for z, s in polovina if self.rez.get(z, {}).get('status') != 'konflikt']
                if r['ok']:
                    self._otmetit_ok(r)
                elif ostalis and not r.get('pusto'):
                    self._prichina = self._opisat(r)
                    self._razbit(ostalis, glubina + 1)
        if all(self.rez.get(z, {}).get('status') in ZELENYE for z, _ in gruppa):      # группа упала целиком, а все её части по отдельности зелёные — это взаимодействие задач
            for z, _ in gruppa:
                self.rez[z]['prichina'] = (self.rez[z]['prichina'] + ' ' if self.rez[z]['prichina'] else '') + 'по частям зелёная, вместе с соседями падала — взаимодействие задач'
            self.vzaimodejstvie = True

    @staticmethod
    def _opisat(r):
        upali = [k for k, v in r.get('shagi', {}).items() if v != 0]
        return (', '.join(upali) if upali else f'код {r.get("rc")}') + ' — хвост: ' + ' '.join((r.get('hvost') or '').split())[-200:]

    def proverit(self, items):
        """items — [(Z, SHA)] по порядку пачки. → dict(main_sha, itogovoe_derevo, itog_ok, rezultat, progony, kopij_ostalos, vzaimodejstvie)."""
        items = [(str(z), str(s)) for z, s in items]
        if not items:
            raise PachkaProverkaError('пачка пуста')
        if len({z for z, _ in items}) != len(items):
            raise PachkaProverkaError('одна Z дважды в пачке')
        self.main_sha = svezhij_main(self.repo, self.main_ref, self.fetch)
        self.vzaimodejstvie = False
        self._prichina = ''
        self.log(f'main {self.main_sha[:9]}, пачка {[z for z, _ in items]}')
        try:
            r = self.progon(items, 'pachka')
            derevo_polnoe = r['derevo']
            ostalis = [(z, s) for z, s in items if self.rez.get(z, {}).get('status') != 'konflikt']
            if r['ok']:
                self._otmetit_ok(r)
            elif ostalis and not r.get('pusto'):
                self._prichina = self._opisat(r)
                self._razbit(ostalis, 0)
        except Nedostupno as e:
            for z, s in items:
                if z not in self.rez or self.rez[z]['status'] not in ('konflikt', 'upala') + ZELENYE:
                    self._mark(z, s, 'ne_proveryeno', f'cpu1 недоступна: {e}; задача не виновата — повторить позже')
            return self._itog(None, False)
        oki = [(z, s) for z, s in items if self.rez.get(z, {}).get('status') in ZELENYE]
        if r['ok']:      # первый прогон зелёный: его дерево — и есть итоговое (конфликтные в него не входили)
            return self._itog(derevo_polnoe, True)
        if not oki:
            return self._itog(None, False)
        # состав пачки изменился (кого-то отделили) или её проверяли кусками — итоговое дерево из ok-задач проверяем целиком
        if self.final:
            try:
                rf = self.progon(oki, 'final')
            except Nedostupno as e:
                return self._itog(None, False, f'итоговое дерево не проверено: cpu1 недоступна ({e})')
            if rf['ok']:
                return self._itog(rf['derevo'], True)
            return self._itog(rf['derevo'], False, 'ok-задачи по отдельности зелёные, вместе — нет: ' + self._opisat(rf))
        return self._itog(None, False, 'итоговое дерево не проверялось (final выключен)')

    def _itog(self, derevo, ok, zamechanie=''):
        vse_ok = ok and all(v['status'] in ZELENYE for v in self.rez.values())
        ref = None
        if ok and derevo:      # c1 берёт дерево по SHA: держим его ссылкой, иначе после worktree remove оно недостижимо и уйдёт при gc
            ref = derzhat_derevo(self.repo, derevo)
        return dict(main_sha=self.main_sha, itogovoe_derevo=derevo, itog_ok=ok, vse_ok=vse_ok, rezultat=self.rez, progony=self.progony,
                    kopij_ostalos=self.kopij_ostalos, vzaimodejstvie=self.vzaimodejstvie, zamechanie=zamechanie, ssylka_dereva=ref,
                    nechego_zapuskat=[z for z, v in self.rez.items() if v['status'] == NECHEGO])


def kod_vozvrata(itog):
    st = {v['status'] for v in itog['rezultat'].values()}
    if st == {'ne_proveryeno'}:
        return 2
    return 0 if itog['vse_ok'] else 1


def tekst(itog):
    s = [f'main {itog["main_sha"][:9]} · итоговое дерево {itog["itogovoe_derevo"] or "—"} · ' + ('ВСЁ ЗЕЛЁНОЕ' if itog['vse_ok'] else 'ЕСТЬ ПРОБЛЕМЫ')]
    for z, v in itog['rezultat'].items():
        s.append(f'  {z}: {v["status"]}' + (f' — {v["prichina"]}' if v['prichina'] else ''))
    if itog.get('nechego_zapuskat'):
        s.append('  ❗ ничего не запускалось (в diff нет ни тестов, ни ts): ' + ', '.join(itog['nechego_zapuskat']) + ' — это не «ok», проверять глазами')
    if itog.get('ssylka_dereva'):
        s.append('  итоговое дерево держится ссылкой ' + itog['ssylka_dereva'])
    if itog.get('zamechanie'):
        s.append('  ❗ ' + itog['zamechanie'])
    if itog.get('kopij_ostalos'):
        s.append('  ❗ копии не убраны: ' + ', '.join(itog['kopij_ostalos']))
    return '\n'.join(s)


def sostav_iz_bazy(put, n):
    """Состав пачки из таблицы pachka_z. Базу открываем только на чтение (нет файла — не создаём пустой); нет таблицы/базы — понятный отказ, а не трассировка sqlite."""
    fajl = os.path.expanduser(put or os.environ.get('OCHERED_DB') or DB_PO_UMOLCHANIYU)
    if not os.path.isfile(fajl):
        raise PachkaProverkaError(f'базы {fajl} нет — состав пачки {n} взять неоткуда')
    try:
        c = sqlite3.connect('file:' + quote(fajl) + '?mode=ro', uri=True, timeout=30)
        try:
            return [(r[0], r[1]) for r in c.execute('SELECT z, sha FROM pachka_z WHERE pachka=? AND aktivna=1 ORDER BY poryadok', (int(n),))]
        finally:
            c.close()
    except sqlite3.Error as e:
        raise PachkaProverkaError(f'состав пачки {n} из {fajl} не прочитан: {e} (таблицу pachka_z создаёт часть 1 — pachka_uchet; пока её нет, пачку задают --z Z=SHA)')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('proverit')
    p.add_argument('--z', action='append', default=[], metavar='Z=SHA')
    p.add_argument('--pachka', type=int)
    p.add_argument('--db')
    p.add_argument('--main', default='origin/main')
    p.add_argument('--bez-fetch', action='store_true')
    p.add_argument('--koren', default=KOREN_KOPIJ)
    p.add_argument('--okno', default=os.environ.get('REMLAB_OKNO', 'pachka'))
    p.add_argument('--timeout', type=int, default=1200)
    p.add_argument('--bez-final', action='store_true')
    p.add_argument('--json')
    a = ap.parse_args(argv)
    try:
        if a.pachka is not None:
            items = sostav_iz_bazy(a.db, a.pachka)
        else:
            items = []
            for x in a.z:
                if '=' not in x:
                    ap.error(f'--z {x}: нужно Z=SHA')
                items.append(tuple(x.split('=', 1)))
    except PachkaProverkaError as e:
        print(f'❗ {e}', file=sys.stderr)
        return 3
    repo = subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True).stdout.strip() or os.getcwd()
    try:
        itog = Proverka(repo, a.main, not a.bez_fetch, a.koren, a.okno, a.timeout, final=not a.bez_final).proverit(items)
    except PachkaProverkaError as e:
        print(f'❗ {e}', file=sys.stderr)
        return 3
    print(tekst(itog))
    if a.json:
        with open(a.json, 'w', encoding='utf8') as f:
            json.dump(itog, f, ensure_ascii=False, indent=1)
    return kod_vozvrata(itog)


if __name__ == '__main__':
    sys.exit(main())
