#!/usr/bin/env python3
"""АВТОСБОРКА ЗАЛИВКИ У c1 (Z180-f3-avtosborka-c1; план `ai-direktor-ochered-sistema-01.md` п. 5, Astra `T-20261230-astra-n1-sbornaya/otvet.md`; исполнитель — c8).

ЗАЧЕМ. Принятые пачки копятся в файле очереди c1 (`ochered-zhdut-c1.tsv`), а сборную c1 собирал вручную: merge по одной, конфликт обнаруживался поздно, CI красный на всей куче.
Здесь сборная считается КОДОМ: берёт ждущие пачки, последовательно сливает их в накопленное (`git merge-tree --write-tree`, без рабочей папки и без чужих файлов), конфликтную
отделяет и возвращает автору, остальные не страдают; статусы пишет обратно в файл c1 (`v-sborke N` / `konflikt` / `ci-krasnyj`) — их читает сигнал заливки (`signal_sbornoj.py`):
из `v-sborke` дольше SB_ZAVISLA_MIN (45) мин — ❗ директору «сборная зависла», `konflikt` — «пачка вернулась» ведущему автора. Сама НЕ пушит и в main не вливает: итог — коммит сборной
(и, по желанию, ветка `--vetka`), дальше прежний путь c1: CI → `push-direktora.sh`.

КОГДА ЗАПУСКАТЬ (пороги — из `signal_sbornoj`, один источник): ≥SB_N1 (4) ждущих ИЛИ старшая ≥SB_MIN1 (15) мин ИЛИ среди ждущих «срочная» (слово «срочн» в описании) — тогда сразу, срочные идут первыми.
В сборную — не больше MAKS_V_SBORNOJ (6); ждущие = статус `zhdet` БЕЗ номера (без приёмки/исправления/уже в main — не берём; пачка со строкой `v-main` в файле — тоже не ждущая).
УЖЕ В БАЗЕ (правка по приёмке a16, пример b34b6f55f): пачка, чей коммит — предок базы, чей патч уже в базе под другим SHA (`git cherry` — все «-»; c1 меняет SHA при ребейзе) или все коммиты которой по ТЕМЕ уже в базе,
не считается ждущей (не идёт в порог запуска), не сливается и не бывает «конфликтом» с самой собой; `zapisat` ставит ей `v-main` (по SHA или по патчу; «по теме» — признак слабее — только показывает). `zhdet-379` — c1 уже расписал пачку на сборную 379 вручную (в живом файле
такие есть): автосборка их не перехватывает, а `--po-nomeru 379` собирает ровно их (порог не проверяется — решение c1). Строка без SHA («ожидается …») — не пачка; одна пачка в двух строках — одна.

КАК СОБИРАЕТ. База — `--baza` (по умолчанию origin/main). По порядку: пачка уже в накопленном (предок) — «уже»; зависит от конфликтной (конфликтная — её предок) — «зависит» (откладываем, статус не меняем);
иначе `merge-tree acc пачка`: чисто → слитый коммит `commit-tree` (родители: acc и пачка) становится новым acc; конфликт → пачка в «конфликты» с файлами, acc не меняется, дальше идём.
Красный CI — `razdelit_krasnoe(пачки, ci)`: делит пополам по префиксу и находит ПЕРВУЮ пачку, после которой сборная краснеет (ci — функция, её даёт c1: собрать префикс и прогнать CI), пачка уходит в `ci-krasnyj`,
остальные собираются заново. Сам CI здесь не запускается.

ЧТО ПИШЕТ. `plan` — только считает и печатает (в хранилище git ложатся служебные объекты merge-tree/commit-tree без ссылок — чистятся `git gc`, ничего не меняется в ветках, файле, ХОД).
`zapisat` — пишет статусы в файл c1 (только 5-я колонка строк со своим SHA, остальное байт в байт; атомарно; даже без изменений файл перезаписывается — свежий mtime, иначе сигнал заливки через
SB_STARYJ_MIN (15) мин решит «очередь c1 не ведётся»: запускать раз в ≤15 мин, пока сборная идёт) и, с `--vetka ИМЯ`, ставит ветку на коммит сборной (нет такой ветки — иначе отказ). Строки `v-main`,
`zhdet-priemki`, `zhdet-ispravleniya` и любые чужие статусы не меняет никогда.
ОБЩАЯ ПАЧКА ДИРЕКТОРА (Z180-ochered-s56; Astra S52, владелец TG 1469). Когда сигнал заливки видит ≥6 РАЗНЫХ ждущих пачек, каждая старше 60 мин (`signal_sbornoj.avto_pachki`), обход вызывает `avto_obhoda`:
  1. РЕЗЕРВ под одним номером — `rezerv --nomer N SHA…`: под замком (flock) и атомарно меняет статус этих строк `zhdet` → `zhdet-N` (так c1 уже расписывает пачки на сборную; `gotovye` без номера их не берёт, `--po-nomeru N` собирает ровно их). Отказ (rc 5), если хоть одна уже не «zhdet без номера»,
     если в файле есть `v-sborke` (c1 уже собирает) или номер N занят; второй параллельный запуск получает отказ — двойной резерв и двойное объявление невозможны;
  2. ОБЪЯВЛЕНИЕ: строка в ХОД («Директор собирает общую пачку №N: Z…, Z…. Повторно не отправлять») и та же строка всем ведущим и окнам-авторам; не дошло — повтор в следующий обход (до SB_POPYTOK);
  3. после этого пачки идут штатным путём c1: `plan`/`zapisat --po-nomeru N` → CI → `push-direktora.sh`; сама сборка и пуш — только c1 (при его недоступности — директор).
ЗАПИСЬ СДАЧИ ПОСЛЕ PASS: `pass_obhoda` берёт вердикты PASS, которые ждут ведущего (priemka_verdikty.verdikty), достаёт полный SHA из последней сдачи («sdana») и командой `dobavit` дописывает в файл c1 строку
`sha · kto · Z · ГГГГ-ММ-ДД ЧЧ:ММ · zhdet · версия` (колонки 1–5 — как у c1; 6-я — версия = id события сдачи; номер сборной — в статусе `zhdet-N`, когда резерв сделан). Дубль (тот же SHA уже в файле), коммит не найден, коммит уже в origin/main — не пишет.
Тесты — tools/ops/tests/test_avtosborka_c1.py (настоящий git во временных репозиториях)."""
from __future__ import annotations

import argparse
import contextlib
import datetime
import fcntl
import glob
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402
import signal_sbornoj as SS  # noqa: E402

MAKS_V_SBORNOJ = 6
SROCHNO = re.compile(r'(?i)срочн')
RE_SHA = re.compile(r'^[0-9a-f]{7,40}$', re.I)
STATUS_SBORKA, STATUS_KONFLIKT, STATUS_CI = 'v-sborke', 'konflikt', 'ci-krasnyj'
STATUS_VMAIN = 'v-main'      # Z180-f3-avtosborka-c1 (правка по приёмке a16): пачка, чей патч уже в базе, помечается влитой
TEMA_GLUBINA = 20000      # сколько последних коммитов базы смотрим при поиске «та же тема» (патч после ребейза c1 с разбором конфликта не совпадает по patch-id)
MENYAT_MOZHNO = ('zhdet', 'v_sborke', 'konflikt', 'ci_krasnyj')      # из этих статусов можно перейти в другой; v_main и «ждёт приёмки/исправления» — нельзя
IDENT = {'GIT_AUTHOR_NAME': 'avtosborka-c1', 'GIT_AUTHOR_EMAIL': 'avtosborka-c1@remlab.invalid', 'GIT_COMMITTER_NAME': 'avtosborka-c1', 'GIT_COMMITTER_EMAIL': 'avtosborka-c1@remlab.invalid'}
PROEKT = os.environ.get('OBHOD_PROEKT') or '/home/pakar/igor/remlab'
PUTI_TSV = ('~/remlab-logs/ochered-zhdut-c1.tsv', '~/remlab-logs/T-*/ochered-zhdut-c1.tsv')      # те же, что SB_FAJLY в signal_sbornoj


def git(repo, *args, vhod=None):
    """→ (код, stdout, stderr). Без вывода в консоль, таймаут 120 с; личность коммита — через окружение (git config не трогаем)."""
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, input=vhod, timeout=120, env=dict(os.environ, **IDENT))
    return r.returncode, r.stdout, r.stderr


def naiti_tsv():
    """Самый свежий по mtime файл очереди c1 из PUTI_TSV или None."""
    fs = [f for p in PUTI_TSV for f in glob.glob(os.path.expanduser(p))]
    return max(fs, key=os.path.getmtime) if fs else None


def razobrat(tekst):
    """Текст файла c1 → [dict(sha, kto, zadacha, t, status, baza, nomer, i)] (i — индекс строки в файле); заголовок, комментарии, пустые и строки короче 5 колонок пропускаются.
    baza — статус без номера сборной и с «_» вместо «-» (как в signal_sbornoj.razbor_tsv); t — минуты суток по Лондону или None."""
    out = []
    for i, ln in enumerate((tekst or '').split('\n')):
        if not ln.strip() or ln.lstrip().startswith('#'):
            continue
        p = [x.strip() for x in ln.rstrip('\r').split('\t')]
        if p[0].lower() in ('sha', '') or len(p) < 5 or not RE_SHA.match(p[0]):      # «ожидается» вместо SHA (пачки ещё нет) — не пачка
            continue
        st = p[4].lower()
        mn = re.search(r'(\d+)\s*$', st)
        baza = re.sub(r'[\s:_-]*\d+\s*$', '', st).strip().replace('-', '_').replace(' ', '_')
        m = SS.RE_VREMYA.search(p[3])
        out.append(dict(sha=p[0], kto=p[1], zadacha=p[2], t=(int(m.group(1)) * 60 + int(m.group(2))) if m else None, status=p[4], baza=baza, nomer=(mn.group(1) if mn else ''), i=i))
    return out


def vozrast(seichas_min, r):
    return SS.vozrast_pachki(seichas_min, r['t']) if r['t'] is not None else None


def gotovye(rows, seichas_min, po_nomeru=''):
    """Ждущие пачки по порядку сборки: срочные первыми, потом старшие; без возраста (время не разобрано) — в конец.
    По умолчанию — только `zhdet` БЕЗ номера: `zhdet-379` c1 уже расписал на сборную 379 вручную, автосборка их не перехватывает.
    po_nomeru='379' — наоборот, ровно те, что c1 расписал на эту сборную (`zhdet-379`). Одна пачка (SHA) — один раз, даже если строк в файле несколько; пачка, у которой есть строка `v-main` (по первым 9 знакам SHA), — не ждущая."""
    zhd, vidnye = [], set()
    vmain = {r['sha'][:9] for r in rows if r['baza'] == 'v_main'}      # в файле c1 пачка бывает двумя строками (zhdet и v-main, пример b34b6f55f) — раз есть v-main, она влита и не ждёт
    for r in rows:
        if r['baza'] != 'zhdet' or r['nomer'] != po_nomeru or r['sha'][:9] in vidnye or r['sha'][:9] in vmain:
            continue
        vidnye.add(r['sha'][:9])
        zhd.append(r)
    return sorted(zhd, key=lambda r: (not SROCHNO.search(r['zadacha']), -(vozrast(seichas_min, r) if vozrast(seichas_min, r) is not None else -1)))


def reshit_zapusk(zhd, seichas_min, n_min=SS.SB_N1, t_min=SS.SB_MIN1):
    """Пора ли собирать: срочная ИЛИ ≥n_min ждущих ИЛИ старшая ≥t_min мин. → dict(zapusk, prichina, n, starshaya)."""
    vozr = [v for v in (vozrast(seichas_min, r) for r in zhd) if v is not None]
    st = max(vozr) if vozr else None
    if any(SROCHNO.search(r['zadacha']) for r in zhd):
        prichina = 'есть срочная пачка'
    elif len(zhd) >= n_min:
        prichina = f'ждущих {len(zhd)} ≥ {n_min}'
    elif st is not None and st >= t_min:
        prichina = f'старшая ждёт {st} мин ≥ {t_min}'
    else:
        prichina = f'рано: ждущих {len(zhd)}' + (f', старшая {st} мин' if st is not None else '')
        return dict(zapusk=False, prichina=prichina, n=len(zhd), starshaya=st)
    return dict(zapusk=True, prichina=prichina, n=len(zhd), starshaya=st)


def vlita(repo, baza, polnyj):
    """Пачка уже в базе? → '' (нет) | 'predok' (коммит — предок базы) | 'patch' (те же патчи уже в базе под другими SHA: `git cherry baza пачка` — все «-»; c1 меняет SHA при ребейзе, урок 1226/1247) |
    'tema' (все коммиты пачки, которых нет в базе по SHA, имеют ту же ТЕМУ, что коммит в базе, — патч не совпал, например c1 разобрал конфликт; признак слабее, в файле c1 не пишем — только не берём и показываем)."""
    if git(repo, 'merge-base', '--is-ancestor', polnyj, baza)[0] == 0:
        return 'predok'
    rc, out, _ = git(repo, 'cherry', baza, polnyj)
    znaki = [ln[:1] for ln in out.split('\n') if ln.strip()] if rc == 0 else []
    if znaki and all(z == '-' for z in znaki):
        return 'patch'
    rc, out, _ = git(repo, 'log', '--no-merges', '--format=%s', f'{baza}..{polnyj}')
    temy = [ln for ln in out.split('\n') if ln.strip()] if rc == 0 else []
    if temy:
        rc, out, _ = git(repo, 'log', '--no-merges', '--format=%s', f'-n{TEMA_GLUBINA}', baza)
        v_baze = set(out.split('\n')) if rc == 0 else set()
        if all(t in v_baze for t in temy):
            return 'tema'
    return ''


def sobrat(repo, baza, rows):
    """Последовательная сборка без рабочей папки. → dict(baza, itog (SHA коммита сборной), vklyucheno [r], uzhe [r], konflikty [(r, [файлы])], zavisyat [(r, от sha)], oshibki [(r, текст)])."""
    rc, out, err = git(repo, 'rev-parse', '--verify', baza + '^{commit}')
    if rc != 0:
        raise RuntimeError(f'база {baza} не найдена: {err.strip()[:200]}')
    acc = out.strip()
    res = dict(baza=acc, itog=acc, vklyucheno=[], uzhe=[], konflikty=[], zavisyat=[], oshibki=[])      # uzhe — строки с ключом vlita: predok | patch | tema
    konfl = []      # полные SHA конфликтных пачек
    for r in rows:
        rc, out, err = git(repo, 'rev-parse', '--verify', r['sha'] + '^{commit}')
        if rc != 0:
            res['oshibki'].append((r, f'коммита {r["sha"]} нет в репозитории'))
            continue
        polnyj = out.strip()
        ot = next((k for k in konfl if git(repo, 'merge-base', '--is-ancestor', k, polnyj)[0] == 0), None)
        if ot:
            res['zavisyat'].append((r, ot[:9]))
            continue
        kak = vlita(repo, acc, polnyj)      # уже в накопленном: предок, тот же патч под другим SHA или та же тема — не берём и не считаем конфликтом
        if kak:
            res['uzhe'].append(dict(r, vlita=kak))
            continue
        rc, out, err = git(repo, 'merge-tree', '--write-tree', '--name-only', '--no-messages', acc, polnyj)
        strok = out.split('\n')
        if rc == 0:
            tree = strok[0].strip()
            rc2, out2, err2 = git(repo, 'commit-tree', tree, '-p', acc, '-p', polnyj, '-m', f'сборная: {r["zadacha"][:60]} ({polnyj[:9]})')
            if rc2 != 0:
                res['oshibki'].append((r, f'commit-tree: {err2.strip()[:150]}'))
                continue
            acc = out2.strip()
            res['vklyucheno'].append(r)
        elif rc == 1:
            fajly = [x.strip() for x in strok[1:] if x.strip()]
            res['konflikty'].append((r, fajly))
            konfl.append(polnyj)
        else:
            res['oshibki'].append((r, f'merge-tree код {rc}: {err.strip()[:150]}'))
    res['itog'] = acc
    return res


def razdelit_krasnoe(rows, ci):
    """Красный CI: ci(список пачек) → True (зелёный). Пустой список считаем зелёным. Делением пополам по префиксу находим первую пачку, после которой сборная краснеет, убираем её и повторяем.
    → (зелёный список, [красные пачки по порядку нахождения])."""
    ostalos, krasnye = list(rows), []
    while ostalos and not ci(ostalos):
        lo, hi = 0, len(ostalos)      # префикс lo — зелёный, префикс hi — красный
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if ci(ostalos[:mid]):
                lo = mid
            else:
                hi = mid
        krasnye.append(ostalos.pop(hi - 1))
    return ostalos, krasnye


def obnovit_tsv(put, statusy, suho=False):
    """statusy: {sha-префикс: новый статус}. Меняется только 5-я колонка строк с этим SHA и только если их статус из MENYAT_MOZHNO. Остальные байты файла те же, права те же.
    Запись атомарная (tmp рядом + os.replace); без изменений тоже перезаписываем — свежий mtime. suho — ничего не пишет. → (изменено [(sha, было, стало)], пропущено [(sha, причина)])."""
    with open(put, encoding='utf-8', newline='') as f:
        tekst = f.read()
    strok = tekst.split('\n')
    izm, propusk = [], []
    ostalos = dict(statusy)
    for r in razobrat(tekst):
        kluch = next((k for k in statusy if r['sha'].startswith(k) or k.startswith(r['sha'])), None)
        if kluch is None:
            continue
        novyj = statusy[kluch]
        ostalos.pop(kluch, None)      # строк с одним SHA в файле бывает несколько — меняем все
        if r['baza'] not in MENYAT_MOZHNO:
            propusk.append((r['sha'], f'статус «{r["status"]}» не меняем'))
            continue
        ln = strok[r['i']]
        konec = '\r' if ln.endswith('\r') else ''
        p = ln.rstrip('\r').split('\t')
        izm.append((r['sha'], p[4], novyj))
        p[4] = novyj
        strok[r['i']] = '\t'.join(p) + konec
    propusk += [(k, 'нет такой строки в файле') for k in ostalos]
    if not suho:
        d = os.path.dirname(os.path.abspath(put))
        fd, tmp = tempfile.mkstemp(prefix='.avtosborka-', dir=d)      # при сбое записи tmp остаётся рядом (не удаляем: «.avtosborka-*» — мусор после сбоя, исходный файл цел)
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
            f.write('\n'.join(strok))
        os.chmod(tmp, os.stat(put).st_mode & 0o7777)
        os.replace(tmp, put)
    return izm, propusk


def postavit_vetku(repo, imya, sha):
    """Ветка imya на коммит сборной; уже есть — отказ (чужую ветку не двигаем)."""
    rc, _, _ = git(repo, 'show-ref', '--verify', '--quiet', f'refs/heads/{imya}')
    if rc == 0:
        raise RuntimeError(f'ветка {imya} уже есть — другое имя')
    rc, _, err = git(repo, 'update-ref', f'refs/heads/{imya}', sha)
    if rc != 0:
        raise RuntimeError(f'update-ref: {err.strip()[:150]}')


# ---------- общая пачка директора и запись сдачи после PASS (Z180-ochered-s56) ----------

class Otkaz(RuntimeError):
    """Резерв/запись отказаны по правилам (не сбой): текст — причина."""


@contextlib.contextmanager
def zamok(put):
    """Один писатель на файл очереди: flock на соседнем «<файл>.lock» (не входит в маску ochered-zhdut-c1.tsv). Держится до выхода из блока; c1, правящий файл руками, замок не берёт — но запись у нас атомарная (tmp + replace)."""
    with open(put + '.lock', 'a') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


def rezervirovat(put, shas, nomer, suho=False):
    """Резерв пачек под один номер сборной: статус `zhdet` → `zhdet-<nomer>` у строк с этими SHA (префикс ≥7 знаков). Всё или ничего, под замком.
    Отказ (Otkaz): нет SHA в файле; пачка уже не «zhdet без номера» (взята c1, другой сборной, влита); в файле есть `v-sborke` (c1 уже собирает); номер уже встречается в файле; пустой список. → список полных SHA строк, которые изменены."""
    nomer = str(nomer).strip()
    if not nomer.isdigit() or not shas:
        raise Otkaz('нужны номер сборной (число) и хотя бы один SHA')
    with zamok(put):
        with open(put, encoding='utf-8', newline='') as f:
            rows = razobrat(f.read())
        sborki = sorted({r['nomer'] or '?' for r in rows if r['baza'] == 'v_sborke'})
        if sborki:
            raise Otkaz('c1 уже собирает сборную ' + ', '.join(sborki) + ' — общую пачку не стартую')
        if any(r['nomer'] == nomer for r in rows):
            raise Otkaz(f'номер {nomer} уже есть в файле')
        izm = []
        for k in shas:
            sovp = [r for r in rows if r['sha'].startswith(k) or k.startswith(r['sha'])]
            if not sovp:
                raise Otkaz(f'{k[:9]}: нет такой строки в файле')
            plohie = [r for r in sovp if r['baza'] != 'zhdet' or r['nomer']]
            if plohie:
                raise Otkaz(f'{k[:9]}: статус «{plohie[0]["status"]}» — уже не «zhdet» без номера')
            izm.append(sovp[0]['sha'])
        obnovit_tsv(put, {k: f'zhdet-{nomer}' for k in shas}, suho=suho)
        return izm


def dobavit_v_tsv(put, sha, kto, z, versiya, vremya, opis='PASS', suho=False):
    """Дописать строку сдачи после PASS: `sha · kto · Z (opis) · ГГГГ-ММ-ДД ЧЧ:ММ · zhdet · версия`. Файла нет — Otkaz (его создаёт c1: новый файл «очередь не ведётся» не лечит). Тот же SHA (по префиксу 9 знаков) уже есть в любой строке — 'uzhe', файл не меняем.
    Под замком, атомарно (tmp + replace), права и прежние байты файла сохраняются. → 'zapisano' | 'uzhe'."""
    if not RE_SHA.match(sha or '') or len(sha) < 40:
        raise Otkaz('нужен полный SHA (40 знаков)')
    if not os.path.isfile(put):
        raise Otkaz(f'файла очереди c1 нет: {put}')
    for x in (kto, z, versiya, opis):
        if '\t' in str(x) or '\n' in str(x):
            raise Otkaz('в полях строки не должно быть табуляций и переводов строки')
    with zamok(put):
        with open(put, encoding='utf-8', newline='') as f:
            tekst = f.read()
        if any(r['sha'][:9] == sha[:9] for r in razobrat(tekst)):
            return 'uzhe'
        stroka = '\t'.join([sha, kto, f'{z} ({opis})', vremya, 'zhdet', str(versiya)])
        novyj = tekst + ('' if tekst.endswith('\n') or not tekst else '\n') + stroka + '\n'
        if not suho:
            d = os.path.dirname(os.path.abspath(put))
            fd, tmp = tempfile.mkstemp(prefix='.avtosborka-', dir=d)
            with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
                f.write(novyj)
            os.chmod(tmp, os.stat(put).st_mode & 0o7777)
            os.replace(tmp, put)
    return 'zapisano'


AVTOSBORKA_PAKARDEV = '/home/pakar/igor/remlab/tools/direktor/avtosborka_c1.py'      # обход идёт на router, а файл c1 и репозиторий — на pakardev: команды резерва и записи выполняются там (как HOD_ZAPIS)


def proverit_kommit(repo, baza, sha):
    """Перед записью сдачи: коммит есть в репозитории и ещё не в базе (origin/main). Иначе Otkaz."""
    if not RE_SHA.match(sha or '') or len(sha) < 40:
        raise Otkaz('нужен полный SHA (40 знаков)')
    if git(repo, 'cat-file', '-e', sha + '^{commit}')[0] != 0:
        raise Otkaz(f'коммита {sha[:9]} нет в репозитории')
    rc, out, _ = git(repo, 'rev-parse', '--verify', baza + '^{commit}')
    if rc == 0 and git(repo, 'merge-base', '--is-ancestor', sha, out.strip())[0] == 0:
        raise Otkaz(f'коммит {sha[:9]} уже в {baza} — в очередь не пишу')


RE_SHA40 = re.compile(r'\b[0-9a-f]{40}\b')
RE_PRI_SHA = re.compile(r'(?i)(?:коммит|commit|sha)\W{0,12}$')


def sha_iz_sdachi(tekst):
    """Полный SHA из текста сдачи: предпочитаем стоящий сразу после слов «коммит/commit/SHA», иначе последний 40-значный; нет — ''."""
    vse = list(RE_SHA40.finditer(tekst or ''))
    for m in vse:
        if RE_PRI_SHA.search((tekst or '')[max(0, m.start() - 24):m.start()]):
            return m.group(0)
    return vse[-1].group(0) if vse else ''


def vremya_s_datoj(teper):
    """«ГГГГ-ММ-ДД ЧЧ:ММ» по Лондону."""
    from zoneinfo import ZoneInfo
    return datetime.datetime.fromtimestamp(teper, ZoneInfo('Europe/London')).strftime('%Y-%m-%d %H:%M')


def zapisat_passy(sdachi, zapusk_vyvod, sost, teper, suho=False):
    """Каждая сдача dict(z, sha, kto, versiya, t) → `dobavit` на pakardev (там репозиторий и файл c1). Отметка в состоянии «sb-pass <Z>:<версия>» — один раз; не дошло (rc≠0 не из-за отказа) — повтор в следующий обход.
    → [dict(z, itog)]."""
    out = []
    for d in sdachi:
        kl = f'sb-pass {d["z"]}:{d["versiya"]}'
        if sost.get(kl):
            continue
        if suho:
            out.append(dict(z=d['z'], itog=f'сухо: записал бы {d["sha"][:9]} ({d["kto"]}) в очередь c1'))
            continue
        kom = ' '.join(['python3', AVTOSBORKA_PAKARDEV, 'dobavit', '--z', shlex.quote(d['z']), '--kto', shlex.quote(d['kto'] or '?'),
                        '--versiya', shlex.quote(str(d['versiya'])), '--vremya', shlex.quote(vremya_s_datoj(d['t'])), d['sha']])
        rc, vyvod = zapusk_vyvod('pakardev', kom, '')
        posl = (vyvod or '').strip().split('\n')[-1][:160] if (vyvod or '').strip() else ''
        if rc in (0, 5):      # 0 — записано или уже было; 5 — отказ по правилам (коммита нет, уже в main): повторять незачем
            sost[kl] = teper
        out.append(dict(z=d['z'], itog=('записано в очередь c1' if rc == 0 else f'не записано: {posl}' if rc == 5 else f'не дошло (код {rc})') + (f' — {posl}' if rc == 0 and posl else '')))
    return out


def sdachi_pass(c, Q, PV, teper):
    """Вердикты PASS, которые ждут ведущего → сдачи для записи: dict(z, sha, kto, versiya, t). Чтение очереди — только SELECT. Сдача без 40-значного SHA в тексте (отчёт без коммита) — пропуск."""
    out = []
    for v in PV.verdikty(c, Q, teper):
        if v['itog'] != 'PASS':
            continue
        ev = c.execute("SELECT id, kto, tekst FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (v['z'],)).fetchone()
        sha = sha_iz_sdachi(ev['tekst']) if ev else ''
        if sha:
            out.append(dict(z=v['z'], sha=sha, kto=Q.kto_norm(ev['kto'] or ''), versiya=int(ev['id']), t=v['t']))
    return out


def pass_obhoda(zapusk_vyvod, sost, teper, suho=False):
    """Для main: очередь — только чтение (router); любой сбой — строка ошибки, обход идёт дальше. → (строки, ошибка | None)."""
    try:
        import ochered_rabochih as Q
        import priemka_verdikty as PV
        if not Q.dostupna():
            return [], None
        return zapisat_passy(sdachi_pass(Q.otkryt_chtenie(), Q, PV, teper), zapusk_vyvod, sost, teper, suho=suho), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]


def avto_obhoda(res, zapusk, zapusk_vyvod, stroki, ved, hod, sost, teper, suho=False):
    """Общая пачка директора за один обход. res — результат signal_sbornoj.sbornaya (res['avto'], res['put']); sost — состояние пинков (sost['sbornaya']['auto'] — действующий резерв).
    Порядок: недорассказанное объявление прежнего резерва → новый резерв (если условие и c1 не собирает) → объявление. → ([dict(tekst, itog)], ошибка | None). Сбой — строка ошибки, обход идёт дальше."""
    try:
        return _avto(res, zapusk, zapusk_vyvod, stroki, ved, hod, sost, teper, suho), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]


def _avto(res, zapusk, zapusk_vyvod, stroki, ved, hod, sost, teper, suho):
    out = []
    av = (res or {}).get('avto')
    if not av:
        return out
    st = sost.setdefault('sbornaya', {})
    au = st.get('auto')
    if au and not au.get('gotovo'):
        out += _obyavit(au, zapusk, stroki, ved, st, teper, sost, suho)      # резерв уже сделан, объявление не дошло — досылаем, нового резерва не делаем
        return out
    if not av['uslovie']:
        return out
    if av['zanyato']:
        out.append(dict(tekst=f'общая пачка: условие есть (старше {SS.SB_AUTO_MIN} мин: {av["vse_starye"]}), но {av["zanyato"]} — не стартую', itog='ждём c1'))
        return out
    pachki = av['starye']
    nomer = av['nomer']
    z_spisok = [r['z'] or r['pachka'] for r in pachki]
    if suho:
        out.append(dict(tekst=f'общая пачка №{nomer}: {", ".join(z_spisok)}', itog='сухо: зарезервировал бы и объявил'))
        return out
    kom = ' '.join(['python3', AVTOSBORKA_PAKARDEV, 'rezerv', '--nomer', str(nomer)] + (['--tsv', shlex.quote(res['put'])] if res.get('put') else []) + [r['polnyj'] for r in pachki])
    rc, vyvod = zapusk_vyvod('pakardev', kom, '')
    if rc != 0:
        posl = (vyvod or '').strip().split('\n')[-1][:160]
        out.append(dict(tekst=f'общая пачка №{nomer}: резерв не сделан', itog=(f'отказ: {posl}' if rc == 5 else f'не дошло (код {rc})') + ' — повтор в следующий обход'))
        return out
    au = dict(nomer=nomer, z=z_spisok, sha=[r['polnyj'] for r in pachki], okna=sorted({r['okno'] for r in pachki if r.get('okno')}), t=teper, hod=False, dost=[], popytki={}, gotovo=False)
    st['auto'] = au
    st['auto_posl'] = nomer
    out.append(dict(tekst=f'общая пачка №{nomer}: {", ".join(z_spisok)}', itog='зарезервировано под одним номером'))
    out += _obyavit(au, zapusk, stroki, ved, st, teper, sost, suho)
    return out


def _obyavit(au, zapusk, stroki, ved, st, teper, sost, suho):
    """ХОД (один раз) + все ведущие + окна-авторы (каждому доставлено один раз; до SS.SB_POPYTOK попыток). Когда всё доставлено или попытки исчерпаны — au['gotovo']."""
    out = []
    tx = SS.tekst_obshchej(au['nomer'], au['z'])
    if not au['hod']:
        it = O.pisat_direktoru([(f'sb-avto {au["nomer"]}', tx)], zapusk, sost, teper, raz_min=0)
        au['hod'] = it[0][1] == 'записано в ХОД'
        out.append(dict(tekst=tx, itog='ХОД: ' + it[0][1]))
    pachki = [dict(okno=o) for o in au['okna']]
    ostalos = 0
    for kl, m, ok, podpis in SS.adresaty_obshchej(stroki, ved, pachki):
        if kl in au['dost'] or au['popytki'].get(kl, 0) >= SS.SB_POPYTOK:
            continue
        au['popytki'][kl] = au['popytki'].get(kl, 0) + 1
        dost, itog = SS._otpravit(zapusk, m, ok, '[общая пачка] ' + tx, True, suho)
        if dost:
            au['dost'].append(kl)
        else:
            ostalos += 1
        out.append(dict(tekst=f'→ {podpis}', itog=itog))
    au['gotovo'] = au['hod'] and ostalos == 0
    return out


def itog_tekstom(plan):
    s = [f'сборная: база {plan["baza"][:9]} → итог {plan["itog"][:9]}; {plan["reshenie"]["prichina"]}']
    for r in plan['vklyucheno']:
        s.append(f'  ✔ в сборную: {r["sha"][:9]} {r["kto"]} — {r["zadacha"][:70]}')
    for r in plan['uzhe']:
        kak = {'patch': ' (патч уже в базе под другим SHA)', 'tema': ' (та же тема коммита в базе — проверь, статус не пишу)'}.get(r.get('vlita'), '')
        s.append(f'  = уже в {"базе" if r.get("v_baze") else "базе или в сборной"}: {r["sha"][:9]} {r["kto"]}{kak}')
    for r, f in plan['konflikty']:
        s.append(f'  ✖ КОНФЛИКТ → ведущему автора {r["kto"]}: {r["sha"][:9]} — файлы: {", ".join(f[:6]) or "?"}')
    for r, ot in plan['zavisyat']:
        s.append(f'  ⏸ зависит от конфликтной {ot}: {r["sha"][:9]} {r["kto"]} — отложена, статус не меняю')
    for r, tx in plan['oshibki']:
        s.append(f'  ❗ {r["sha"][:9]} {r["kto"]}: {tx}')
    for r in plan['otlozheny']:
        s.append(f'  … сверх {MAKS_V_SBORNOJ}: {r["sha"][:9]} {r["kto"]} — в следующую')
    return '\n'.join(s)


def plan_sborki(tekst, repo, baza, seichas_min, maks=MAKS_V_SBORNOJ, vse=False, po_nomeru=''):
    """Всё, что делает `plan`, без записи. → dict(reshenie, baza, itog, vklyucheno, uzhe, konflikty, zavisyat, oshibki, otlozheny).
    po_nomeru — собрать то, что c1 сам расписал на сборную N (`zhdet-N`): решение о запуске уже принято c1, порог не проверяем."""
    rows = razobrat(tekst)
    zhd = gotovye(rows, seichas_min, po_nomeru)
    uzhe0 = []      # уже в базе — не ждущие: не считаются в пороге запуска и не попадают в сборку (ложный «конфликт» с самой собой — пример b34b6f55f)
    rc, out, err = git(repo, 'rev-parse', '--verify', baza + '^{commit}')
    if rc != 0:
        raise RuntimeError(f'база {baza} не найдена: {err.strip()[:200]}')
    baza_sha = out.strip()
    ostalis = []
    for r in zhd:
        rc, out, _ = git(repo, 'rev-parse', '--verify', r['sha'] + '^{commit}')
        kak = vlita(repo, baza_sha, out.strip()) if rc == 0 else ''
        if kak:
            uzhe0.append(dict(r, vlita=kak, v_baze=True))      # v_baze: проверено именно против БАЗЫ (а не накопленного в сборной) — только таким пишем v-main
        else:
            ostalis.append(r)
    zhd = ostalis
    resh = reshit_zapusk(zhd, seichas_min)
    if po_nomeru and zhd:
        resh = dict(resh, zapusk=True, prichina=f'по плану c1: пачек на сборную {po_nomeru} — {len(zhd)}')
    elif vse and not resh['zapusk']:
        resh = dict(resh, zapusk=True, prichina=resh['prichina'] + ' — собираю принудительно (--vse)')
    if not resh['zapusk']:
        return dict(reshenie=resh, baza='', itog='', vklyucheno=[], uzhe=uzhe0, konflikty=[], zavisyat=[], oshibki=[], otlozheny=[])
    p = sobrat(repo, baza, zhd[:maks])
    p.update(reshenie=resh, otlozheny=zhd[maks:], uzhe=uzhe0 + p['uzhe'])
    return p


def main(argv=None):
    ap = argparse.ArgumentParser(description='автосборка заливки c1 (Z180-f3-avtosborka-c1)')
    ap.add_argument('komanda', choices=('plan', 'zapisat', 'krasnyj', 'rezerv', 'dobavit'), help='plan — посчитать и показать; zapisat — записать статусы (и ветку); krasnyj SHA… — пометить ci-krasnyj; '
                    'rezerv --nomer N SHA… — зарезервировать пачки под сборную N (zhdet → zhdet-N); dobavit — дописать сдачу после PASS')
    ap.add_argument('sha', nargs='*', help='для krasnyj и rezerv: SHA пачек')
    ap.add_argument('--z', default='', help='dobavit: ключ задачи (Z…)')
    ap.add_argument('--kto', default='', help='dobavit: автор (окно)')
    ap.add_argument('--versiya', default='', help='dobavit: версия сдачи (id события)')
    ap.add_argument('--vremya', default='', help='dobavit: «ГГГГ-ММ-ДД ЧЧ:ММ» по Лондону (по умолчанию — сейчас)')
    ap.add_argument('--tsv', help='файл очереди c1 (по умолчанию — самый свежий из ~/remlab-logs)')
    ap.add_argument('--repo', default=PROEKT)
    ap.add_argument('--baza', default='origin/main')
    ap.add_argument('--maks', type=int, default=MAKS_V_SBORNOJ)
    ap.add_argument('--nomer', default='', help='номер сборной для статуса «v-sborke N»')
    ap.add_argument('--po-nomeru', default='', dest='po_nomeru', help='собрать пачки, которые c1 расписал на сборную N (статус zhdet-N); по умолчанию — только zhdet без номера')
    ap.add_argument('--vetka', default='', help='поставить ветку на коммит сборной (zapisat)')
    ap.add_argument('--seichas', default='', help='ЧЧ:ММ по Лондону (проба; по умолчанию — сейчас)')
    ap.add_argument('--vse', action='store_true', help='собирать, даже если порог запуска не достигнут (проба на реальном файле)')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    put = a.tsv or naiti_tsv()
    if not put or not os.path.isfile(put):
        print('❗ файла очереди c1 нет (ochered-zhdut-c1.tsv) — собирать нечего', file=sys.stderr)
        return 2
    if a.seichas:
        h, m = a.seichas.split(':')
        seichas = int(h) * 60 + int(m)
    else:
        seichas = O.minuta_londona(time.time())
    if a.komanda == 'rezerv':
        try:
            izm = rezervirovat(put, a.sha, a.nomer)
        except Otkaz as e:
            print(f'❗ отказ: {e}', file=sys.stderr)
            print(f'❗ отказ: {e}')
            return 5
        print(json.dumps(dict(nomer=a.nomer, sha=[x[:9] for x in izm]), ensure_ascii=False))
        return 0
    if a.komanda == 'dobavit':
        try:
            sha = a.sha[0] if a.sha else ''
            proverit_kommit(a.repo, a.baza, sha)
            kak = dobavit_v_tsv(put, sha, a.kto, a.z, a.versiya, a.vremya or vremya_s_datoj(time.time()))
        except Otkaz as e:
            print(f'❗ отказ: {e}')
            return 5
        print(f'{kak}: {a.z}')
        return 0
    if a.komanda == 'krasnyj':
        if not a.sha:
            print('krasnyj SHA…', file=sys.stderr)
            return 2
        izm, prop = obnovit_tsv(put, {s: STATUS_CI for s in a.sha})
        for x in izm:
            print(f'{x[0][:9]}: {x[1]} → {x[2]}')
        for x in prop:
            print(f'❗ {x[0][:9]}: {x[1]}')
        return 0 if not prop else 4
    with open(put, encoding='utf-8') as f:
        tekst = f.read()
    try:
        plan = plan_sborki(tekst, a.repo, a.baza, seichas, maks=a.maks, vse=a.vse, po_nomeru=a.po_nomeru)
    except RuntimeError as e:
        print(f'❗ {e}', file=sys.stderr)
        return 3
    if a.json:
        slim = lambda rs: [r['sha'][:9] for r in rs]      # noqa: E731
        print(json.dumps(dict(reshenie=plan['reshenie'], baza=plan['baza'], itog=plan['itog'], vklyucheno=slim(plan['vklyucheno']), uzhe=slim(plan['uzhe']),
                              konflikty=[(r['sha'][:9], f) for r, f in plan['konflikty']], zavisyat=[(r['sha'][:9], ot) for r, ot in plan['zavisyat']],
                              oshibki=[(r['sha'][:9], t) for r, t in plan['oshibki']], otlozheny=slim(plan['otlozheny'])), ensure_ascii=False))
    elif not plan['reshenie']['zapusk']:
        print(f'сборную не запускаю: {plan["reshenie"]["prichina"]}')
        for r in plan['uzhe']:
            print(f'  = уже в базе: {r["sha"][:9]} {r["kto"]} ({r.get("vlita")})')
    else:
        print(itog_tekstom(plan))
    vm = {r['sha']: STATUS_VMAIN for r in plan['uzhe'] if r.get('v_baze') and r.get('vlita') in ('predok', 'patch')}      # влита в БАЗУ по SHA или по патчу — помечаем; «по теме» — признак слабее — только показываем;
    # то, что «уже» лишь в накопленной сборной (дубль другой пачки), в main не лежит — не помечаем
    if a.komanda == 'plan' or (not plan['reshenie']['zapusk'] and not vm):
        return 0
    nom = ' ' + str(a.nomer or a.po_nomeru) if (a.nomer or a.po_nomeru) else ''
    st = dict(vm)
    if plan['reshenie']['zapusk']:
        st.update({r['sha']: STATUS_SBORKA + nom for r in plan['vklyucheno']})
        st.update({r['sha']: STATUS_KONFLIKT for r, _ in plan['konflikty']})
    izm, prop = obnovit_tsv(put, st)
    print(f'записано в {put}: {len(izm)} строк' + (f'; пропущено {len(prop)}: ' + '; '.join(f'{s[:9]} {t}' for s, t in prop) if prop else ''))
    if a.vetka and plan['vklyucheno']:
        try:
            postavit_vetku(a.repo, a.vetka, plan['itog'])
            print(f'ветка {a.vetka} → {plan["itog"][:9]}')
        except RuntimeError as e:
            print(f'❗ {e}', file=sys.stderr)
            return 4
    return 0


if __name__ == '__main__':
    sys.exit(main())
