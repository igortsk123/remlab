#!/usr/bin/env python3
"""Z4113 · автоделение красной сборной по задачам (директор 1407, цель 5: держит вливание).

Что делает. Сборная c1 — линейная цепочка коммитов поверх базы (main). Тест на сборной красный, на базе зелёный — надо найти, ЧЬЯ задача его сломала
(01.01 c1 делила 443 вручную ~1 ч: виновные Z3560 и Z2834). Инструмент:
  1. берёт коммиты base..сборная (по порядку, без слияний) и делит их на ГРУППЫ ПО ЗАДАЧЕ: номер Z… в начале заголовка коммита
     (`Z3560: …`, `Z180-pachka-p1 (круг 4): …`, `[Z3001] …`); подряд идущие коммиты одной задачи — одна группа; коммит без Z в начале
     (например, «свод памяти») прилипает к предыдущей группе (перед первой группой — своя группа «без Z»);
  2. точка k = сборная, обрезанная после группы k (конец группы — сам коммит; база — точка 0, вся сборная — точка n);
  3. проверяет базу (красный уже на базе — отказ, делить нечего) и сборную (зелёный на сборной — отказ), затем двоичным поиском
     по точкам находит ПЕРВУЮ группу, с которой тест краснеет (≈ log2(n) прогонов);
  4. откатывает найденную группу (git revert --no-commit в копии точки) и проверяет сборную без неё: всё ещё красный — ищет следующую
     виновную среди остальных (точки — с откатом уже найденных); так находит обе (и больше) виновные;
  5. печатает виновные группы, их коммиты и команду отката `git revert --no-edit …` (новые коммиты первыми).
Каждая точка — отдельная временная копия `git worktree add --detach` в /dev/shm (--kopii); после прогона копия снимается
(`git clean` + `git worktree remove` — только своя, созданная этим запуском; не снялась — путь в выводе, удалять руками не надо).
Тесты точки — одним прогоном через na-azure (на cpu1; на pakardev тяжёлого нельзя) или `--zapusk mestno` (только для проб и тестов).
Копии и процессы c1 не трогает: из копии сборной (--sborka ПУТЬ) только читает HEAD; незакоммиченное в ней не учитывается (предупреждение).

Запуск (из любой копии репозитория; REMLAB_OKNO — имя окна для na-azure):
  python3 tools/ops/delenie_sborki.py --baza 1ffbd442d --sborka /home/pakar/remlab-wt/c1-h100 \\
      --test tools/ops/tests/test_avtopriem_s46.py --test 'tests/unit/x.test.ts'
  --suho            только группы и план точек (ничего не запускает, копий не делает)
  --test ТЕСТ       красный тест (можно несколько): путь pytest (`…py`, `…py::имя`) → pytest; `*.test.ts` → vitest; с пробелом — команда bash как есть
  --testy-fajl F    тесты списком из файла (строка — тест; # — комментарий)
  --zapusk na-azure|mestno   (по умолчанию na-azure; время точки — --t секунд, по умолчанию 1800)
  --json            итог одной строкой JSON (для кода)
Коды: 0 — виновные найдены (или --suho); 2 — красный уже на базе / зелёный на сборной (делить нечего); 3 — точка не проверена
(cpu1 недоступен 125, отказ 126, нет вывода, откат конфликтует); 4 — ошибка входа (нет коммитов, неизвестный SHA).
Тест-файла (pytest/vitest) на точке ещё нет — для этой точки он зелёный: новый тест задачи, сломанный более ранней группой, даст виновной
группу, которая его кладёт (первую, с которой он краснеет); дальше смотреть глазами, кто ломает.
Допущение: тест монотонен по точкам (сломался — дальше красный, пока не откатили причину). Флаки сначала исключить повтором."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field

NA_AZURE = os.environ.get('DELENIE_NA_AZURE', os.path.expanduser('~/remlab-logs/na-azure'))
PY_CPU1 = '/home/remlab/venvs/scout/bin/python'     # тот же python, что подставляет na-azure для pytest
SKRIPT = '.delenie-tochka.sh'                        # скрипт тестов точки — внутри временной копии (na-azure везёт копию целиком)
Z_RX = re.compile(r'^\s*\[?\s*(Z\d+(?:-[0-9A-Za-z]+)*)\b')
KOD_OTKAZ, KOD_NE_PROVERENO, KOD_VHOD = 2, 3, 4


class NeProvereno(Exception):
    """Точку не удалось проверить — итог нельзя считать ни красным, ни зелёным."""


@dataclass
class Gruppa:
    nomer: int                 # 1..n по порядку в сборной
    zadacha: str               # Z… или «без Z»
    kommity: list = field(default_factory=list)    # [(sha, заголовок)] по порядку

    @property
    def konec(self) -> str:
        return self.kommity[-1][0]


def git(repo: str, *args: str, check: bool = True) -> str:
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError('git %s: %s' % (' '.join(args), (r.stderr or r.stdout).strip()[:400]))
    return r.stdout


def zadacha_kommita(zagolovok: str) -> str | None:
    m = Z_RX.match(zagolovok)
    return m.group(1) if m else None


def gruppy(repo: str, baza: str, sborka: str) -> list[Gruppa]:
    """Коммиты base..sborka по порядку → группы по задаче. Слияния в сборной — ошибка входа (сборная c1 линейная)."""
    if git(repo, 'rev-list', '--merges', '--count', '%s..%s' % (baza, sborka)).strip() != '0':
        raise ValueError('в сборной есть слияния — делю только линейную цепочку')
    stroki = git(repo, 'log', '--reverse', '--format=%H%x09%s', '%s..%s' % (baza, sborka)).splitlines()
    out: list[Gruppa] = []
    for s in stroki:
        sha, _, zag = s.partition('\t')
        z = zadacha_kommita(zag)
        if out and (z is None or z == out[-1].zadacha):
            out[-1].kommity.append((sha, zag))
        else:
            out.append(Gruppa(len(out) + 1, z or 'без Z', [(sha, zag)]))
    return out


def komanda_testa(test: str, py: str) -> str:
    t = test.strip()
    if any(c.isspace() for c in t):
        return t
    fajl = t.split('::', 1)[0]
    if fajl.endswith('.py'):
        return '%s -m pytest -q -p no:cacheprovider %s' % (shlex.quote(py), shlex.quote(t))
    if fajl.endswith(('.test.ts', '.test.tsx', '.test.mjs')):
        return 'pnpm exec vitest run %s' % shlex.quote(t)
    return t


def skript_tochki(testy: list[str], py: str) -> str:
    stroki = ['#!/bin/bash', '# delenie_sborki: тесты одной точки; код каждого — строкой DELENIE_RC <номер> <код>', 'cd "$(dirname "$0")" || exit 9']
    for i, t in enumerate(testy):
        stroki.append('( %s ) > .delenie-log-%d 2>&1; echo "DELENIE_RC %d $?"; tail -n 8 .delenie-log-%d | sed "s/^/  [тест %d] /"' % (komanda_testa(t, py), i, i, i, i))
        fajl = t.strip().split('::', 1)[0]
        if fajl == komanda_testa(t, py) or any(c.isspace() for c in t.strip()):
            continue
        # тест-файла на этой точке ещё нет (его кладёт задача внутри сборной) — точка для него зелёная: первая красная — группа, с которой он есть и падает
        stroki[-1] = 'if [ ! -e %s ]; then echo "DELENIE_RC %d 0"; echo "  [тест %d] файла на этой точке нет — считаю зелёным"; else %s; fi' % (shlex.quote(fajl), i, i, stroki[-1])
    return '\n'.join(stroki) + '\n'


def razobrat_vyvod(vyvod: str, n: int) -> dict[int, int]:
    kody: dict[int, int] = {}
    for s in vyvod.splitlines():
        m = re.match(r'^DELENIE_RC (\d+) (\d+)\s*$', s.strip())
        if m:
            kody[int(m.group(1))] = int(m.group(2))
    if sorted(kody) != list(range(n)):
        raise NeProvereno('в выводе точки нет кодов всех тестов (%d из %d)' % (len(kody), n))
    return kody


class Delitel:
    def __init__(self, repo: str, baza: str, gr: list[Gruppa], testy: list[str], zapusk: str, kopii: str, t: int, log=None):
        self.repo, self.baza, self.gr, self.testy = repo, baza, gr, testy
        self.zapusk, self.kopii, self.t = zapusk, kopii, t
        self.kesh: dict[tuple, dict[int, bool]] = {}
        self.progony = 0
        self.ostavleny: list[str] = []
        self.log = log or (lambda s: print(s, file=sys.stderr, flush=True))

    # точка k с откатом групп otkat (номера ≤ k)
    def _sha(self, k: int) -> str:
        return self.baza if k == 0 else self.gr[k - 1].konec

    def _imya(self, k: int, otkat: frozenset) -> str:
        s = 'база' if k == 0 else 'до %d/%d (%s)' % (k, len(self.gr), self.gr[k - 1].zadacha)
        if otkat:
            s += ' без ' + ', '.join(self.gr[g - 1].zadacha for g in sorted(otkat))
        return s

    def krasnye(self, k: int, otkat: frozenset = frozenset()) -> dict[int, bool]:
        otkat = frozenset(g for g in otkat if g <= k)
        kl = (k, otkat)
        if kl not in self.kesh:
            t0 = time.time()
            kody = self._progon(k, otkat)
            self.kesh[kl] = {i: rc != 0 for i, rc in kody.items()}
            self.progony += 1
            self.log('точка %s: %s (%.0f с)' % (self._imya(k, otkat), ', '.join('тест %d %s' % (i, 'КРАСНЫЙ' if r else 'зелёный') for i, r in sorted(self.kesh[kl].items())), time.time() - t0))
        return self.kesh[kl]

    def _progon(self, k: int, otkat: frozenset) -> dict[int, int]:
        os.makedirs(self.kopii, exist_ok=True)
        d = tempfile.mkdtemp(prefix='delenie-', dir=self.kopii)
        try:
            for popytka in range(6):     # общий .git: «index.lock»/«Another git process» — подождать и повторить
                r = subprocess.run(['git', '-C', self.repo, 'worktree', 'add', '--detach', '-q', d, self._sha(k)], capture_output=True, text=True)
                if r.returncode == 0:
                    break
                if 'lock' not in r.stderr and 'Another git' not in r.stderr:
                    raise NeProvereno('копия точки не создана: ' + r.stderr.strip()[:300])
                time.sleep(5 * (popytka + 1))
            else:
                raise NeProvereno('копия точки не создана: общий .git занят')
            if otkat:                     # все коммиты откатываемых групп — одной командой, новые первыми; без коммита (подпись автора не нужна)
                shas = [sha for g in sorted(otkat, reverse=True) for sha, _ in reversed(self.gr[g - 1].kommity)]
                r = subprocess.run(['git', '-C', d, 'revert', '--no-commit', *shas], capture_output=True, text=True)
                if r.returncode:
                    raise NeProvereno('откат %s конфликтует на точке %s — делить дальше кодом нельзя' % (', '.join(self.gr[g - 1].zadacha for g in sorted(otkat)), self._imya(k, otkat)))
            py = PY_CPU1 if self.zapusk == 'na-azure' else sys.executable
            with open(os.path.join(d, SKRIPT), 'w', encoding='utf-8') as f:
                f.write(skript_tochki(self.testy, py))
            if self.zapusk == 'na-azure':
                env = dict(os.environ, NA_AZURE_T=str(self.t))
                env.setdefault('REMLAB_OKNO', 'delenie')
                cmd = ['bash', NA_AZURE, 'bash', SKRIPT]
                tmo = self.t + 3600               # na-azure ещё ждёт слот; своё время точки — NA_AZURE_T
            else:
                env, cmd, tmo = dict(os.environ), ['bash', SKRIPT], self.t
            try:
                r = subprocess.run(cmd, cwd=d, env=env, capture_output=True, text=True, timeout=tmo)
            except subprocess.TimeoutExpired:
                raise NeProvereno('точка %s: прогон не уложился в %d с' % (self._imya(k, otkat), tmo)) from None
            if self.zapusk == 'na-azure' and r.returncode in (125, 126):
                raise NeProvereno('na-azure код %d (%s) на точке %s' % (r.returncode, 'cpu1 недоступен' if r.returncode == 125 else 'отказ', self._imya(k, otkat)))
            return razobrat_vyvod(r.stdout, len(self.testy))
        finally:
            self._snyat(d)

    def _snyat(self, d: str) -> None:
        """Снять свою временную копию: очистить (клоны тестов, откаты) и `git worktree remove` без --force; не вышло — оставить и сказать."""
        if os.path.isdir(os.path.join(d, '.git')) or os.path.isfile(os.path.join(d, '.git')):
            subprocess.run(['git', '-C', d, 'revert', '--abort'], capture_output=True)      # после конфликта отката; нет отката — просто ошибка, не мешает
            subprocess.run(['git', '-C', d, 'reset', '-q', '--hard'], capture_output=True)
            subprocess.run(['git', '-C', d, 'clean', '-fdxq'], capture_output=True)
            r = subprocess.run(['git', '-C', self.repo, 'worktree', 'remove', d], capture_output=True, text=True)
            if r.returncode == 0:
                return
        elif not os.listdir(d):
            os.rmdir(d)
            return
        self.ostavleny.append(d)
        self.log('❗ временная копия не снята: %s' % d)

    # двоичный поиск: наименьшая точка k (1..n), где тест i красный при откате otkat; точка 0 зелёная, точка n красная (проверены)
    def pervaya_krasnaya(self, i: int, otkat: frozenset) -> int:
        # точка с откатанной группой g (k ≥ g) = точка без неё: уже найденная виновная не бывает первой красной второй раз
        lo, hi = 0, len(self.gr)
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.krasnye(mid, otkat)[i]:
                hi = mid
            else:
                lo = mid
        return hi

    def delit(self) -> dict:
        n = len(self.gr)
        baza = self.krasnye(0)
        if any(baza.values()):
            return {'itog': 'otkaz', 'kod': KOD_OTKAZ, 'prichina': 'красный уже на базе: ' + ', '.join(self.testy[i] for i, r in baza.items() if r) + ' — делить сборную нечего, чинить базу'}
        verh = self.krasnye(n)
        if not any(verh.values()):
            return {'itog': 'otkaz', 'kod': KOD_OTKAZ, 'prichina': 'на сборной все тесты зелёные — делить нечего (флаки? повторить прогон сборной)'}
        vinovnye: dict[int, list[int]] = {}
        for i, r in verh.items():
            if not r:
                self.log('тест %d на сборной зелёный — пропускаю: %s' % (i, self.testy[i]))
                continue
            otkat: frozenset = frozenset()
            while True:
                g = self.pervaya_krasnaya(i, otkat)
                if g in otkat:                     # откат уже найденной не подействовал — тест не монотонен или флаки: дальше кодом не делится
                    raise NeProvereno('тест %d: после отката %s первая красная — снова она (флаки или тест не монотонен)' % (i, self.gr[g - 1].zadacha))
                vinovnye.setdefault(g, []).append(i)
                otkat = otkat | {g}
                if len(otkat) >= n or not self.krasnye(n, otkat)[i]:
                    break
        proverka = None
        if vinovnye:
            vse = frozenset(vinovnye)
            proverka = self.krasnye(n, vse)
        return {'itog': 'najdeno', 'kod': 0, 'vinovnye': sorted(vinovnye), 'testy_gruppy': vinovnye, 'bez_vinovnyh': proverka}


def plan_tochek(n: int) -> list[int]:
    """Порядок первых точек двоичного поиска (база, сборная, середины), если тест каждый раз «зелёный» — для --suho."""
    out, lo, hi = [0, n], 0, n
    while hi - lo > 1:
        mid = (lo + hi) // 2
        out.append(mid)
        lo = mid
    return out


def revert_komanda(g: Gruppa) -> str:
    return 'git revert --no-edit ' + ' '.join(sha[:12] for sha, _ in reversed(g.kommity))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--baza', required=True)
    ap.add_argument('--sborka', required=True, help='SHA сборной или путь к её копии (читается только HEAD)')
    ap.add_argument('--repo', default=os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')))
    ap.add_argument('--test', action='append', default=[])
    ap.add_argument('--testy-fajl')
    ap.add_argument('--zapusk', choices=('na-azure', 'mestno'), default='na-azure')
    ap.add_argument('--kopii', default='/dev/shm')
    ap.add_argument('--t', type=int, default=1800)
    ap.add_argument('--suho', action='store_true')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    testy = list(a.test)
    if a.testy_fajl:
        with open(a.testy_fajl, encoding='utf-8') as f:
            testy += [s.strip() for s in f if s.strip() and not s.lstrip().startswith('#')]
    try:
        sborka = a.sborka
        if os.path.isdir(sborka):
            if git(sborka, 'status', '--porcelain', '--untracked-files=no').strip():
                print('❗ в копии сборной есть незакоммиченное — не учитываю, делю по HEAD', file=sys.stderr)
            sborka = git(sborka, 'rev-parse', 'HEAD').strip()
        baza = git(a.repo, 'rev-parse', '--verify', a.baza + '^{commit}').strip()
        sborka = git(a.repo, 'rev-parse', '--verify', sborka + '^{commit}').strip()
        gr = gruppy(a.repo, baza, sborka)
    except (RuntimeError, ValueError) as e:
        print('ошибка входа: %s' % e, file=sys.stderr)
        return KOD_VHOD
    if not gr:
        print('ошибка входа: в base..сборная нет коммитов', file=sys.stderr)
        return KOD_VHOD
    if not testy and not a.suho:
        print('ошибка входа: не дан ни один красный тест (--test / --testy-fajl)', file=sys.stderr)
        return KOD_VHOD
    n = len(gr)
    print('сборная %s над базой %s: коммитов %d, групп по задаче %d' % (sborka[:9], baza[:9], sum(len(g.kommity) for g in gr), n))
    if a.suho:
        for g in gr:
            print('  %3d. %-22s коммитов %d (конец %s)' % (g.nomer, g.zadacha, len(g.kommity), g.konec[:9]))
        print('план: точки %s; на одну виновную — не больше %d прогонов (база, сборная, %d точек поиска, проверка без виновной); каждая точка — все тесты одним прогоном %s'
              % (', '.join('база' if k == 0 else str(k) for k in plan_tochek(n)), 3 + math.ceil(math.log2(n)) if n > 1 else 3, math.ceil(math.log2(n)) if n > 1 else 0, a.zapusk))
        for t in testy:
            print('  тест: %s → %s' % (t, komanda_testa(t, PY_CPU1 if a.zapusk == 'na-azure' else sys.executable)))
        return 0
    d = Delitel(a.repo, baza, gr, testy, a.zapusk, a.kopii, a.t)
    try:
        itog = d.delit()
    except NeProvereno as e:
        itog = {'itog': 'ne_provereno', 'kod': KOD_NE_PROVERENO, 'prichina': str(e)}
    itog.update(progonov=d.progony, ostavleny=d.ostavleny, grupp=n)
    if itog['itog'] == 'najdeno':
        itog['gruppy'] = [{'nomer': g, 'zadacha': gr[g - 1].zadacha, 'kommity': [s for s, _ in gr[g - 1].kommity], 'revert': revert_komanda(gr[g - 1]),
                           'testy': [testy[i] for i in itog['testy_gruppy'][g]]} for g in itog['vinovnye']]
        itog['testy_gruppy'] = {str(k): v for k, v in itog['testy_gruppy'].items()}
    if a.json:
        print(json.dumps(itog, ensure_ascii=False))
        return itog['kod']
    if itog['itog'] != 'najdeno':
        print('❗ %s (прогонов точек: %d)' % (itog['prichina'], d.progony))
    else:
        print('виновные (прогонов точек: %d; групп %d, log2 ≈ %.1f):' % (d.progony, n, math.log2(n) if n > 1 else 0))
        for x in itog['gruppy']:
            g = gr[x['nomer'] - 1]
            print('  %s (группа %d из %d), краснеет: %s' % (g.zadacha, g.nomer, n, '; '.join(x['testy'])))
            for sha, zag in g.kommity:
                print('    %s %s' % (sha[:9], zag[:110]))
            print('    откат: %s' % x['revert'])
        bv = itog.get('bez_vinovnyh')
        if bv is not None:
            ost = [testy[i] for i, r in bv.items() if r]
            print('сборная без виновных: ' + ('все тесты зелёные' if not ost else '❗ ещё красные: ' + '; '.join(ost)))
    if d.ostavleny:
        print('❗ временные копии не сняты: ' + ' '.join(d.ostavleny))
    return itog['kod']


if __name__ == '__main__':
    sys.exit(main())
