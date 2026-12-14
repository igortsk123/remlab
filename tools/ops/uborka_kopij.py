#!/usr/bin/env python3
"""Уборка копий кода закрытых задач и старых pytest-of-* (T-20261214-uborka, владелец TG 3324 «почему не удаляется автоматически»).

По умолчанию СУХО — только список; `--primenit` — удалять. Пороги — `tools/scout/rules/dev-disk.json` → `uborka`.

Копия (git worktree, кроме основной) снимается `git worktree remove` БЕЗ `--force`, только если всё сразу:
  • HEAD уже в origin/main (ветка влита); ветка при этом остаётся;
  • `git status` чист (нет изменённых и неотслеживаемых, кроме node_modules/__pycache__);
  • последняя запись и последний коммит старше `starshe_h` часов;
  • ни один процесс не сидит внутри (cwd, командная строка, открытый файл, PYTHONPATH, держатель heavy-slot — `logs_archive.proc_snapshot`);
  • путь не назван в службах systemd и кроне;
  • среди ИГНОРИРУЕМЫХ файлов (их `git worktree remove` стирает молча) нет моделей, архивов, дампов, файлов владельца и помеченных «хранить».
Копия, перенесённая на второй диск (на старом месте ссылка), проверяется по настоящей папке — часовая `worktree_prune.py` такие пропускает.
pytest-of-*: удаляются вложенные папки прогонов старше `pytest_starshe_h` часов, которые никто не держит.
НИКОГДА: Hunyuan, файлы владельца, папки с меткой «хранить», бэкапы, tamara, копия с живым процессом.
Итог одной строкой — в журнал (`uborka.zhurnal`)."""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import blok1            # noqa: E402  (файлы владельца, метки «хранить»)
import logs_archive as LA   # noqa: E402  (кто держит папку, Hunyuan, «хранить всегда»)
import worktree_prune as WP  # noqa: E402  (список копий, время последней записи, размер)

PRAVILA = os.path.join(ROOT, 'tools', 'scout', 'rules', 'dev-disk.json')
NIKOGDA = re.compile(r'tamara|hunyuan|backup|bekap|бэкап|vladel|владел|hranit|хранить|remlab-inputs', re.I)   # по любой части пути
VOSSTANOVIMOE = re.compile(r'^(node_modules|__pycache__|\.next|\.venv|venv.*|\.pytest_cache|\.mypy_cache|\.ruff_cache|\.turbo)$')   # пересоздаётся само
CENNOE = ('.glb', '.zip', '.tar', '.tgz', '.gz', '.zst', '.xz', '.7z', '.sql', '.dump', '.npz', '.pt', '.pth', '.safetensors')   # результаты прогонов и бэкапы


def pravila(path: str) -> dict:
    with open(path, encoding='utf-8') as f:
        r = json.load(f)['uborka']                  # нет раздела — ошибка: пороги не выдумываем
    return {'starshe_h': float(r['starshe_h']), 'pytest_starshe_h': float(r['pytest_starshe_h']), 'pytest_korni': list(r['pytest_korni']),
            'zhurnal': os.path.expanduser(r['zhurnal']), 'base': r.get('base') or 'origin/main',
            'ne_trogat': list(r['ne_trogat']), 'skripty_progonov': list(r['skripty_progonov']), 'korni_zadach': list(r['korni_zadach'])}


def sluzhby() -> str:
    """Тексты служб, таймеров и крона: копию, названную там, не трогаем, даже если сейчас в ней никого нет."""
    teksty = []
    koren = os.path.expanduser('~/.config/systemd/user')
    for p in glob.glob(koren + '/*') + glob.glob(koren + '/*.d/*'):
        if os.path.isfile(p):
            try:
                with open(p, encoding='utf-8', errors='ignore') as f:
                    teksty.append(f.read())
            except OSError:
                teksty.append('')
    try:
        teksty.append(subprocess.run(['crontab', '-l'], capture_output=True, text=True, timeout=20).stdout)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return '\n'.join(teksty).replace('%h', os.path.expanduser('~'))


def skripty(p: dict) -> str:
    """Тексты скриптов живых прогонов (два уровня): копия, названная там, нужна прогону, даже если сейчас он стоит."""
    teksty = []
    for k in p.get('skripty_progonov', []):
        k = os.path.expanduser(k)
        for f in glob.glob(k + '/*') + glob.glob(k + '/*/*'):
            if f.endswith(('.sh', '.py')) and os.path.isfile(f) and os.path.getsize(f) < 1 << 20:
                with open(f, encoding='utf-8', errors='ignore') as h:
                    teksty.append(h.read())
    return '\n'.join(teksty).replace('$HOME', os.path.expanduser('~')).replace('~/', os.path.expanduser('~') + '/')


def papka_zadachi(put: str, p: dict) -> str | None:
    """Папка задачи или прогона — первый уровень под корнем рабочих папок (`uborka.korni_zadach`)."""
    for k in p.get('korni_zadach', []):
        k = os.path.realpath(os.path.expanduser(k))
        if put.startswith(k + '/'):
            return os.path.join(k, put[len(k) + 1:].split('/')[0])
    return None


def zhivoj_progon(put: str, vetka: str, p: dict, snap: list) -> tuple[str, str]:
    """Живые прогоны и сегодняшние задачи (`uborka.ne_trogat`, {segodnya} — сегодняшняя дата) и папки задач, где кто-то сейчас работает."""
    real = os.path.realpath(put)
    gde = f'{put} {real} {vetka}'.casefold()
    for shablon in p.get('ne_trogat', []):
        if shablon.replace('{segodnya}', time.strftime('%Y%m%d')).casefold() in gde:
            return 'живой прогон или задача сегодняшнего дня', shablon
    for z in {papka_zadachi(os.path.abspath(put), p), papka_zadachi(real, p)} - {None, put, real}:
        kto = LA.held_in(z, snap)
        if kto:
            return 'живой процесс в папке задачи', kto
    return '', ''


def status_z(cwd: str) -> list | None:
    """[(код, путь)] из `git status --porcelain -z --ignored`; None — git не ответил. Только с -z: без него кириллица приходит экранированной,
    такой путь «не находится», и игнорируемый файл (хоть .glb) стёрся бы вместе с копией."""
    r = subprocess.run(['git', 'status', '--porcelain', '-z', '--ignored', '--untracked-files=normal'], cwd=cwd, capture_output=True,
                       encoding='utf-8', errors='surrogateescape')
    if r.returncode != 0:
        return None
    zapisi, chasti = [], iter(r.stdout.split('\0'))
    for s in chasti:
        if not s:
            continue
        if 'R' in s[:2] or 'C' in s[:2]:
            next(chasti, None)              # у переименования следом идёт прежнее имя
        zapisi.append((s[:2], s[3:].rstrip('/')))
    return zapisi


def cennoe_vnutri(put: str, big_mb: float = 200) -> str:
    """Что ценного в этом игнорируемом файле или папке (пусто — можно стирать вместе с копией). Ссылки не раскрываем: стирается только сама ссылка."""
    if os.path.islink(put):
        return ''
    if not os.path.lexists(put):
        return f'путь из git status не найден: {put}'       # не смогли посмотреть — не стираем
    if os.path.isfile(put):
        fajly = [put]
    else:
        fajly = []
        for dp, dn, fn in os.walk(put):
            dn[:] = [x for x in dn if not VOSSTANOVIMOE.match(x)]
            fajly += [os.path.join(dp, x) for x in fn + [y for y in dn if blok1.metka(os.path.join(dp, y))]]
    for f in fajly:
        if os.path.islink(f):
            continue
        if os.path.isdir(f):
            return f'метка «хранить»: {f}'
        if f.lower().endswith(CENNOE):
            return f'результат прогона или бэкап: {f}'
        if os.path.isfile(f) and os.path.getsize(f) > big_mb * 1048576:
            return f'крупный файл (> {big_mb:g} МБ): {f}'
        prichina = blok1.vladelca(f)
        if prichina:
            return f'{prichina}: {f}'
        reestr = blok1.reestr_vladelca()
        if reestr is None or os.path.basename(f) in reestr[1]:
            return f'файл из реестра владельца: {f}'
    return ''


def pochemu_ostavit(repo: str, w: dict, p: dict, snap: list, v_sluzhbah: str, now: float) -> tuple[str, str]:
    """(причина, подробность) или ('', '') — можно снимать. Дешёвые проверки впереди дорогих."""
    put = w['worktree']
    real = os.path.realpath(put)
    if not os.path.isdir(real):
        return 'папки нет', ''
    if 'locked' in w:
        return 'заперта', ''
    if NIKOGDA.search(put) or NIKOGDA.search(real):
        return 'защита: имя пути', ''
    if blok1.hranit(real):
        return 'защита: метка «хранить»', ''
    svoi = [os.path.realpath(os.getcwd()), os.path.realpath(ROOT)]
    if any(s == real or s.startswith(real + '/') for s in svoi):
        return 'из неё запущен скрипт', ''
    if any(x + k in v_sluzhbah for x in {put, real} for k in ('/', ' ', '\n', '"', "'")) or v_sluzhbah.endswith((put, real)):
        return 'названа в службе, кроне или скрипте прогона', ''
    kto = LA.held_in(put, snap)
    if kto:
        return 'процесс внутри', kto
    prichina, podrobno = zhivoj_progon(put, w.get('branch', ''), p, snap)
    if prichina:
        return prichina, podrobno
    head = w.get('HEAD', '')
    if WP.git(repo, 'merge-base', '--is-ancestor', head, p['base']).returncode != 0:
        return 'коммиты ещё не в main', ''
    porog = now - p['starshe_h'] * 3600
    ct = int(WP.git(repo, 'log', '-1', '--format=%ct', head).stdout.strip() or now)
    if ct >= porog or WP.newest_write(real, floor=porog) >= porog:
        return f"моложе {p['starshe_h']:g} ч", ''
    zapisi = status_z(real)
    if zapisi is None:
        return 'git status не отвечает', ''
    ignor = []
    for kod, rel in zapisi:
        if any(VOSSTANOVIMOE.match(x) for x in rel.split('/')) and not kod.strip().startswith(('M', 'T', 'D', 'A', 'R')):
            continue
        if kod == '!!':
            ignor.append(rel)
        elif kod == '??':
            return 'есть неотслеживаемые файлы', rel
        else:
            return 'есть изменённые файлы', f'{kod.strip()} {rel}'
    for rel in ignor:
        chto = cennoe_vnutri(os.path.join(real, rel))
        if chto:
            return 'ценное среди игнорируемых', chto
    return '', ''


def pytest_papki(p: dict, snap: list, now: float) -> list[str]:
    """Папки прогонов внутри pytest-of-* старше порога, которые никто не держит."""
    porog = now - p['pytest_starshe_h'] * 3600
    verh = set()
    for k in p['pytest_korni']:
        k = os.path.expanduser(k)
        verh.update(glob.glob(os.path.join(k, 'pytest-of-*')) + glob.glob(os.path.join(k, '*', 'pytest-of-*')))
    out, vidennye = [], set()
    for v in sorted(verh):
        real = os.path.realpath(v)
        if real in vidennye or not os.path.isdir(real) or NIKOGDA.search(real) or blok1.hranit(real):
            continue
        vidennye.add(real)
        try:
            vnutri = sorted(os.scandir(real), key=lambda e: e.path)
        except FileNotFoundError:
            continue
        for e in vnutri:
            try:
                if not e.is_dir(follow_symlinks=False) or LA.held_in(e.path, snap) or zhivoj_progon(e.path, '', p, snap)[0]:
                    continue
                if WP.newest_write(e.path, floor=porog) < porog and not LA.hunyuan_in(e.path):
                    out.append(e.path)
            except FileNotFoundError:      # pytest сам прореживает старые прогоны: папка исчезла, пока смотрели
                continue
    return out


def ubrat(repo: str, primenit: bool, p: dict, fetch: bool, out=None, snap: list | None = None, v_sluzhbah: str | None = None,
          tolko: set | None = None) -> int:
    def say(*a):     # имя не в UTF-8 не должно ронять прогон
        print(*(str(x).encode('utf-8', 'replace').decode('utf-8') for x in a), file=out or sys.stdout, flush=True)

    if fetch and WP.git(repo, 'fetch', '-q', 'origin').returncode != 0:
        say('⚠ fetch не удался — влитым считается меньше (это только осторожнее)')
    if WP.git(repo, 'rev-parse', '--verify', '-q', p['base']).returncode != 0:
        say(f"нет ссылки {p['base']} — ничего не делаю")
        return 2
    now = time.time()
    snap = LA.proc_snapshot('/proc', None, holders=True) if snap is None else snap
    v_sluzhbah = (sluzhby() if v_sluzhbah is None else v_sluzhbah) + '\n' + skripty(p)
    ostavleny, chto_menyali, snyato, mb, otkazy = {}, {}, 0, 0, 0
    kopii = WP.list_worktrees(repo)[1:]
    for w in kopii:
        put = w['worktree']
        if tolko is not None and put not in tolko:
            ostavleny['не из списка'] = ostavleny.get('не из списка', 0) + 1
            continue
        try:
            prichina, podrobno = pochemu_ostavit(repo, w, p, snap, v_sluzhbah, now)
        except FileNotFoundError as e:     # копию или файл в ней убрали, пока смотрели: в этот раз не трогаем
            prichina, podrobno = 'изменилась по ходу проверки', str(e)
        if prichina:
            ostavleny[prichina] = ostavleny.get(prichina, 0) + 1
            if prichina == 'есть изменённые файлы':
                chto_menyali[podrobno] = chto_menyali.get(podrobno, 0) + 1
            if prichina == 'ценное среди игнорируемых':
                say(f'  не трогаю {put}: {podrobno}')
            continue
        real = os.path.realpath(put)
        razmer = WP.size_mb(real)
        if not primenit:
            say(f'  снял бы {put} ({razmer} МБ)' + (f' → {real}' if real != os.path.abspath(put) else ''))
        else:
            cel = put
            if os.path.islink(put):      # копия живёт на втором диске: по ссылке git не удаляет — сперва записываем ему настоящий путь
                WP.git(repo, 'worktree', 'repair', real)
                cel = real
            r = WP.git(repo, 'worktree', 'remove', cel)
            if r.returncode != 0:
                otkazy += 1
                say(f'  ОТКАЗ {put}: {r.stderr.strip()[:160]}')
                continue
            if os.path.islink(put) and not os.path.exists(put):     # от перенесённой копии осталась пустая ссылка
                os.unlink(put)
            say(f'  снял {put} ({razmer} МБ)')
        snyato += 1
        mb += razmer
    papki, pmb = [d for d in pytest_papki(p, snap, now) if tolko is None or d in tolko], 0
    for d in list(papki):
        if not os.path.isdir(d):
            papki.remove(d)
            continue
        razmer = WP.size_mb(d)
        if primenit:
            shutil.rmtree(d, ignore_errors=True)
            if os.path.exists(d):
                otkazy += 1
                say(f'  ОТКАЗ {d}: удалилась не вся')
                continue
        say(f"  {'удалил' if primenit else 'удалил бы'} {d} ({razmer} МБ)")
        pmb += razmer
    slovo = 'снято' if primenit else 'сняли бы'
    itog = (f"{time.strftime('%Y-%m-%d %H:%M')} {'уборка' if primenit else 'уборка (сухо)'}: копий {len(kopii)}, {slovo} {snyato} ≈{mb / 1024:.1f} ГБ; "
            f"pytest-папок {len(papki)} ≈{pmb / 1024:.1f} ГБ; отказов {otkazy}; оставлены: "
            + (', '.join(f'{k} {v}' for k, v in sorted(ostavleny.items(), key=lambda x: -x[1])) or 'нет'))
    for chto, n in sorted(chto_menyali.items(), key=lambda x: -x[1])[:5]:
        say(f'  изменено в {n} копиях: {chto}')
    say('ИТОГ ' + itog)
    os.makedirs(os.path.dirname(p['zhurnal']), exist_ok=True)
    with open(p['zhurnal'], 'a', encoding='utf-8') as f:
        f.write(itog + '\n')
    return 1 if otkazy else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--primenit', action='store_true', help='удалять (по умолчанию сухо)')
    ap.add_argument('--repo', default=None, help='основная копия (по умолчанию — репозиторий этого скрипта)')
    ap.add_argument('--config', default=PRAVILA)
    ap.add_argument('--starshe-h', type=float, default=None, help='перекрыть uborka.starshe_h (для сухой оценки)')
    ap.add_argument('--spisok', default=None, help='удалять только пути из проверенного списка (путь в строке или вторая колонка TSV); все защиты проверяются заново')
    ap.add_argument('--no-fetch', action='store_true')
    a = ap.parse_args(argv)
    p = pravila(a.config)
    if a.starshe_h is not None:
        p['starshe_h'] = a.starshe_h
    repo = a.repo
    if repo is None:
        r = WP.git(ROOT, 'rev-parse', '--path-format=absolute', '--git-common-dir')
        repo = os.path.dirname(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else ROOT
    tolko = None
    if a.spisok:
        with open(a.spisok, encoding='utf-8') as f:
            tolko = {(s.split('\t') + [s])[1] for s in (ln.rstrip('\n') for ln in f) if s}
    return ubrat(os.path.abspath(repo), a.primenit, p, not a.no_fetch, tolko=tolko)


if __name__ == '__main__':
    sys.exit(main())
