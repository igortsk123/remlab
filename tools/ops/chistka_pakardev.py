#!/usr/bin/env python3
"""АВТООЧИСТКА pakardev (T-20261212-chistka-pakardev). Рядом лежит blok1.py (его шаги A2–A6, A8 используются как уровни). ПО УМОЛЧАНИЮ — СУХО.
  --dry (по умолчанию) | --apply     --all — все уровни независимо от свободного места (для сухого списка)     --level N — до уровня N
  --budget-min M — потолок минут на медленный обход старого диска (по умолчанию 15; недообойдённое пишется строкой)   --fresh-days D — «задача в работе», если свежий файл моложе D суток (по умолчанию 2)
Уровни по свободному месту на `/` (ГБ): L1 всегда · L2 < 40 · L3 < 30 · L4 < 20 (heavy-slot стоит при < 15):
  L1  A3 remlab-scratch (pytest-root, tmp старше 2 сут) · A4 .next старше 2 сут, __pycache__ проекта · A5 /tmp (пустые playwright-artifacts-*, старые каталоги)
  L2  A1 «старые прогоны» — ТОЛЬКО БЕЛЫЙ СПИСОК (владелец TG 2658): папки прогонов ~/remlab-logs/T-ГГГГММДД-* и konveyer-*, а в них — промежуточные
      файлы стадий (.pt .pth .npz .npy .png .glb) и окружения (venv*, .venv, node_modules, .next). ВСЁ ОСТАЛЬНОЕ не трогается: другие папки, jpg/zip и любые
      прочие файлы, входы и итоги (vhod*, input*, raw, *_raw, *sample*, listy, obzor*, itog*, final*, gotov*, sheet.*, list*), папки товаров с pasport.json.
      Копии git не берутся — их ведёт A2. Папка прогона берётся, если есть пометка `.prinyato` старше суток (ставит chistka-zadachi.sh при PASS) ИЛИ в ней
      нет свежих файлов (моложе --fresh-days) и она не названа в действующих планах.
  HDD по свободному на ВТОРОМ диске (< 50 ГБ), а не на `/`: тот же белый список для /mnt/hdd/remlab-logs-arhiv/* и /mnt/hdd/remlab-logs/*;
      в конце строка «удалено из архива N ГБ, папки: …»
  L3  A8 отчёт о лишних бэкапах (не удаляет). Docker (A6) из автоочистки убран: образы — не промежуточные файлы прогонов.
  L4  A2 рабочие копии git: tools/ops/worktree_prune.py --apply (его условия; он же идёт в часовом переносе логов)
НЕ ТРОГАЕТ (всегда): Hunyuan и весь ~/scout-scenes, ~/remlab-inputs, эталоны/*zamoroz*/*razmetk*/сырьё листов/gdeslon_raw, .env*/_secrets/~/.config/remlab, модели 75 (в пути «75», к1–к4), задачи в работе (см. выше),
всё, что держит живой процесс (cwd, открытый файл, командная строка с этим путём), тома docker. VS Code (A7) — убран владельцем отдельно, в списке нет.
Журнал применения: ~/.local/state/blok1.log. Код выхода 0."""
from __future__ import annotations
import argparse, concurrent.futures as cf, fcntl, fnmatch, glob, os, re, shutil, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blok1 as B
import glb_kopii as GK   # noqa: E402

HOME = B.HOME
LOGS = os.path.join(HOME, 'remlab-logs')
HDD_DIRS = ('/mnt/hdd/remlab-logs-arhiv', '/mnt/hdd/remlab-logs')
RUN_DIR_RE = re.compile(r'^(T-\d{8}-|konveyer-)')          # белый список папок: только прогоны задач и конвейера
HEAVY_EXT = {'pt', 'pth', 'npz', 'npy', 'png', 'glb'}      # промежуточные файлы стадий; jpg, zip и прочее не трогаем
HEAVY_DIRS = ('venv*', '.venv', 'node_modules', '.next')
KEEP_DIRS = ('vhod*', 'input*', 'raw', '*_raw', '*sample*', 'listy', 'obzor*', 'itog*', 'final*', 'gotov*')   # входы и итоги
KEEP_FILES = ('vhod*', 'input*', 'sheet.*', 'list*', 'obzor*', 'itog*', 'final*', '*sample*')
PASPORT = 'pasport.json'                                       # папка товара конвейера: модели в ней — оплаченный результат
DAY = 86400
HDD_CLEAN_BELOW_GB = 50


def hdd_free_gb(path='/mnt/hdd'):
    """Свободно на втором диске, ГБ; не смонтирован — None."""
    return shutil.disk_usage(path).free / 1024 ** 3 if os.path.ismount(path) else None


def shagi(lvl, hdd_free, vse=False, only=()):
    """Порядок шагов: уровни — по свободному на `/`, архив на втором диске — по свободному на нём самом."""
    steps = [('L1', ['A3', 'A4', 'A5'])]
    if lvl >= 2:
        steps.append(('L2', ['A1']))
    if vse or 'HDD' in only or (hdd_free is not None and hdd_free < HDD_CLEAN_BELOW_GB):
        steps.append(('HDD', ['HDD']))
    if lvl >= 3:
        steps.append(('L3', ['A8']))
    if lvl >= 4:
        steps.append(('L4', ['A2']))
    return steps


def arhiv_itog(vzjato, apply_):
    """Строка отчёта: сколько и из каких папок архива удалено (старые кадры и модели уходят — владелец должен это видеть)."""
    slovo = 'удалено' if apply_ else 'удалил бы'
    papki = ', '.join(f'{os.path.basename(os.path.dirname(f))}/{os.path.basename(f)} {m / 1024:.2f}' for f, m in sorted(vzjato, key=lambda x: -x[1]))
    return f'{slovo} из архива {sum(m for _, m in vzjato) / 1024:.1f} ГБ, папки ({len(vzjato)}): {papki or "нет"}'


def scan_folder(folder, plan, live, svezhee_s=None):
    """Один обход: (newest_mtime, [(path, bytes, 'файл'|'каталог')], skipped_notes). Не заходит в копии git, защищённые каталоги, символьные ссылки.
    `svezhee_s`: встретили изменение новее этого времени — дальше не обходим (папка в работе, из неё ничего не берём)."""
    newest = os.lstat(folder).st_mtime
    heavy, notes = [], []
    zakryto = set()                     # входы, итоги, папки товаров: обходим только ради даты, ничего не берём
    if svezhee_s is not None and newest > svezhee_s:
        return newest, [], []
    for r, dirs, files in os.walk(folder, topdown=True, followlinks=False):
        if r not in zakryto and PASPORT in files:
            zakryto.add(r)
            notes.append(f'результат товара (есть паспорт) {r}')
        zdes_zakryto = r in zakryto
        staty = []                      # сперва даты файлов этой папки: свежий — уходим, не тратя обход
        for n in files:
            p = os.path.join(r, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not os.path.islink(p):
                newest = max(newest, st.st_mtime)
            staty.append((n, p, st))
        if svezhee_s is not None and newest > svezhee_s:
            return newest, [], []
        keep = []
        for d in dirs:
            p = os.path.join(r, d)
            if os.path.islink(p):
                continue
            if os.path.exists(os.path.join(p, '.git')):
                notes.append(f'копия кода {p} (ведёт A2)'); continue
            if B.PROTECT_RE.search(d + '/') or any(s.strip('/') in d for s in B.PROTECT_SUBSTR) or B.vladelca(p):
                notes.append(f'защита {p}'); continue
            if any(fnmatch.fnmatch(d, h) for h in HEAVY_DIRS):
                if zdes_zakryto:
                    continue
                if B.vnutri_vladelca(p) or any(PASPORT in ff or '.git' in ff + dd for _, dd, ff in os.walk(p)):
                    notes.append(f'внутри файл владельца, паспорт или копия кода {p}'); continue
                sz = 0
                for rr, _, ff in os.walk(p):
                    for n in ff:
                        try:
                            st = os.lstat(os.path.join(rr, n))
                            if st.st_nlink == 1:
                                sz += st.st_size
                        except OSError:
                            pass
                heavy.append((p, sz, 'каталог'))
                continue
            if zdes_zakryto or any(fnmatch.fnmatch(d.lower(), h) for h in KEEP_DIRS):
                zakryto.add(p)
            keep.append(d)
        dirs[:] = keep
        for n, p, st in staty:
            ext = n.rsplit('.', 1)[-1].lower() if '.' in n else ''
            if zdes_zakryto or any(fnmatch.fnmatch(n.lower(), h) for h in KEEP_FILES):
                continue
            if ext in HEAVY_EXT and not os.path.islink(p) and st.st_nlink == 1:
                why = B.protected(p, set())   # защита и по имени файла: эталоны, разметка, файлы владельца, Hunyuan, «75», к1–к4
                if why:
                    notes.append(f'{why} {p}'); continue
                heavy.append((p, st.st_size, 'файл'))
    return newest, heavy, notes

def decide(folder, plan, live, fresh_days):
    """(ok, причина). Решение о том, берём ли папку-задачу."""
    name = os.path.basename(folder)
    if os.path.islink(folder):
        return False, 'ссылка (уже переехала)'
    if os.path.exists(os.path.join(folder, '.git')):   # копия целиком: незакоммиченные картинки и модели рабочего — незапушенная работа
        return False, 'копия кода (ведёт A2)'
    if not RUN_DIR_RE.match(name):
        return False, 'не папка прогона (белый список) — не трогаю'
    pr = os.path.join(folder, '.prinyato')
    accepted = os.path.exists(pr) and time.time() - os.stat(pr).st_mtime > DAY
    why = B.protected(folder, set() if accepted else plan)
    if why:
        return False, why
    if live.holds(folder):
        return False, 'держит живой процесс'
    return True, ('принята (.prinyato > суток)' if accepted else None)

_TABLICY = set()      # таблицу по файлам первый шаг прогона начинает заново, следующие дописывают


def old_runs(label, roots, live, plan, apply_, fresh_days, deadline):
    folders = []
    for root in roots:
        if os.path.isdir(root):
            folders += [os.path.join(root, d) for d in sorted(os.listdir(root)) if not d.startswith('.')]
    vzjato = []
    kopii, tablica, ostalos_itog = GK.obshchie(), [], {}
    ushlo = kopii.ushlo
    def work(folder):
        if time.time() > deadline:
            return folder, None
        try:
            ok, why = decide(folder, plan, live, fresh_days)
            if not ok:
                return folder, ('skip', why)
            if not os.path.isdir(folder):
                return folder, ('skip', 'не папка')
            newest, heavy, notes = scan_folder(folder, plan, live, None if why is not None else time.time() - fresh_days * DAY)
        except FileNotFoundError:
            return folder, ('skip', 'исчезла во время прогона')
        accepted = why is not None
        if not accepted and time.time() - newest < fresh_days * DAY:
            return folder, ('skip', f'в работе: свежий файл < {fresh_days} сут')
        return folder, ('ok', (accepted, newest, heavy, notes))
    with cf.ThreadPoolExecutor(4) as ex:
        results = list(ex.map(work, folders))
    unvisited = [f for f, r in results if r is None]
    for folder, r in results:
        if r is None:
            continue
        kind, data = r
        if kind == 'skip':
            B.skip(label, folder, data)
            continue
        accepted, newest, heavy, notes = data
        berem, keeper, glb = [], {}, {}             # .glb и .png — только с копией и без ссылок на путь (glb_kopii)
        for p, s, k in heavy:
            if k == 'файл' and p.lower().endswith(GK.EXT):
                da, vid, gde = kopii.reshenie(p, ushlo)
                n, b, primer = glb.get(vid, (0, 0, ''))
                glb[vid] = (n + 1, b + s, primer or (os.path.dirname(gde) if da else gde))
                tablica.append(f'{p}\t{s / 1e9:.4f}\t{"удалить" if da else "оставить"}: {vid}\t{gde}')
                if not da:
                    b0, n0 = ostalos_itog.get(vid, (0, 0))
                    ostalos_itog[vid] = (b0 + s, n0 + 1)
                    continue
                ushlo.add(os.path.realpath(p))
                keeper[p] = gde
            berem.append((p, s, k))
        heavy = berem
        kolonka = ''.join(f' | glb/png {"уходят, копия в" if v == "копия" else "остаются: " + v} {primer}: {n} шт {b / 1e9:.2f} ГБ' for v, (n, b, primer) in sorted(glb.items()))
        if not heavy:
            if sum(b for _, b, _ in glb.values()) > 5e8:
                B.say(label, f'{folder}{kolonka}')
            B.skip(label, folder, 'нет тяжёлого')
            continue
        total = sum(s for _, s, _ in heavy) // 1048576
        by = {}
        for p, s, k in heavy:
            e = p.rsplit('.', 1)[-1].lower() if k == 'файл' else os.path.basename(p) + '/'
            by[e] = by.get(e, 0) + s
        top = ', '.join(f"{e} {v / 1073741824:.1f}" for e, v in sorted(by.items(), key=lambda x: -x[1])[:4])
        why = ('принята, ' if accepted else 'без свежих файлов, ') + f"{len(heavy)} объектов ({top} ГБ); только промежуточные файлы, остальное остаётся" + kolonka
        def do(folder=folder, heavy=heavy, accepted=accepted, keeper=keeper):
            for p, s, k in heavy:
                if B.Live().holds(p) or not os.path.lexists(p) or (p in keeper and not os.path.isfile(keeper[p])):
                    continue
                if k == 'каталог':
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.unlink(p)
        B.act(label, folder, why, total, do)
        vzjato.append((folder, total))
    kopii.sohranit()
    if kopii.slepoj:
        B.say(label, f'❗ модели и кадры не трогал вовсе: {kopii.slepoj}')
    if tablica:
        f = os.path.join(os.path.dirname(B.LOG), 'blok1-glb.tsv')
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, 'a' if f in _TABLICY else 'w', encoding='utf-8') as h:
            h.write(''.join(x + '\n' for x in tablica))
        _TABLICY.add(f)
        B.say(label, 'glb/png оставлены: ' + (', '.join(f'{v} — {n} шт {b / 1e9:.2f} ГБ' for v, (b, n) in sorted(ostalos_itog.items())) or 'нет') + f'; по файлам: {f}')
    if unvisited:
        B.say(label, f"❗ не успел обойти за потолок времени: {len(unvisited)} папок из {len(folders)} (первые: {', '.join(os.path.basename(f) for f in unvisited[:5])}) — размеры занижены")
    return vzjato

def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--dry', action='store_true')
    g.add_argument('--apply', action='store_true')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--level', type=int)
    ap.add_argument('--only', default='', help='только эти шаги, напр. HDD или A1,HDD')
    ap.add_argument('--budget-min', type=float, default=15)
    ap.add_argument('--fresh-days', type=float, default=2)
    a = ap.parse_args()
    B.APPLY = a.apply
    lock = None
    if a.apply:   # замок берёт ТОЛЬКО --apply; сухой прогон (--dry) замка не берёт и чистку не блокирует
        lock = open('/tmp/chistka-pakardev.lock', 'w')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print('уже идёт другой --apply'); return
    fr = shutil.disk_usage('/').free / 1024 ** 3
    lvl = 4 if a.all else (a.level or (4 if fr < 20 else 3 if fr < 30 else 2 if fr < 40 else 1))
    print(f"== chistka {'APPLY' if a.apply else 'DRY'} {time.strftime('%F %T')}; свободно на /: {fr:.1f} ГБ; уровень {lvl} {'(все)' if a.all else ''} ==", flush=True)
    live, plan = B.Live(), B.active_plan_names()
    print(f"защита: процессов с путями {len(live.cmds)}, действующих задач в планах {len(plan)}", flush=True)
    only = [x for x in a.only.split(',') if x]
    steps = shagi(lvl, hdd_free_gb(), a.all, only)
    arhiv = None
    done = []
    for lv, ss in steps:
        for s in ss:
            if only and s not in only:
                continue
            print(f"\n--- {lv} / {s} ---", flush=True)
            try:
                if s == 'A1':
                    old_runs('A1', [LOGS], live, plan, a.apply, a.fresh_days, time.time() + 3600 * 3)
                elif s == 'HDD':
                    arhiv = arhiv_itog(old_runs('HDD', list(HDD_DIRS), live, plan, a.apply, a.fresh_days, time.time() + a.budget_min * 60), a.apply)
                    B.say('HDD', arhiv)
                else:
                    B.STEPS[s](live, plan)
            except Exception as e:
                B.say(s, f"❗ шаг упал: {e}")
            done.append(s)
    print("\n=== ПРОПУЩЕНО (причина: число; примеры) ===")
    for s, d in sorted(B.SKIPS.items()):
        for why, items in sorted(d.items(), key=lambda x: -len(x[1])):
            print(f"[{s}] {why}: {len(items)}   напр. {', '.join(os.path.basename(i) or i for i in items[:3])}")
    print("\n=== ИТОГО ===")
    tot = 0
    for s in done:
        m = B.TOTAL.get(s, 0)
        tot += m
        print(f"{s}: {B.gb(m)}")
    print(f"ВСЕГО {'убрано' if a.apply else 'убрал бы'}: {tot / 1024:.1f} ГБ")
    if arhiv:
        print(arhiv)
    print(f"ГБ={tot / 1024:.1f}")

if __name__ == '__main__':
    main()
