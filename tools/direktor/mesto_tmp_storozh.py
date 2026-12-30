#!/usr/bin/env python3
"""Z180-ochered-s12 (a16; грабля 30.12 18:10): сторож места в /tmp pakardev — копии приёмки/«глаза» (c6-glaz-*, ~1 ГБ каждая) уронили /tmp (tmpfs 1,7 ГБ) и голос владельца
«Disk quota exceeded». Копии для приёмки живут в ~/remlab-wt/<окно>-<Z> (git worktree add), не в /tmp — это строка шаблонов брифа; здесь — страховка кодом.

Что делает: обход (obhod_rabochie) раз в круг спрашивает pakardev, сколько занято в /tmp. Больше PORIG_PCT % → ОДНА строка директору в ХОД со списком «чьё» (владелец каталога,
имя, МБ, возраст, есть ли процесс с рабочей папкой внутри); каталог старше STARSHE_MIN мин и без процессов помечен «можно убрать». Не чаще раза в RAZ_MIN мин (повтор — по ключу
в состоянии обхода). Ничего не удаляет и не двигает: убрать может владелец каталога (свою копию — `git worktree remove`) или c2. Нет ответа df/ls, битый вывод — молчим (не роняем обход).
Чистые функции: razobrat, stroka; ввод-вывод — через переданный zapusk_vyvod(машина, команда, вход) → (код, вывод), как у остальных проб обхода (--suho ничего не пишет: сюда пишущего нет)."""
import re

MASHINA = 'pakardev'
PORIG_PCT = 75
STARSHE_MIN = 60
RAZ_MIN = 30
KLYUCH = 'dir tmp pakardev'
POKAZAT = 6        # сколько каталогов перечислить в строке (остальные — суммой)
MIN_MB = 5         # мельче — в список не идёт

SNIPPET_DF = '''df -Pk /tmp 2>/dev/null | awk 'NR==2{print "@@@DF", $2, $3, $5}'\n'''
SNIPPET_DIRS = '''now=$(date +%s)
for p in /proc/[0-9]*; do readlink "$p/cwd" 2>/dev/null; done | sort -u | sed 's/^/@@@CWD /'
find /tmp -mindepth 1 -maxdepth 1 -printf '%u %T@ %p\\n' 2>/dev/null | head -300 | while read -r u t p; do
  mb=$(timeout 10 du -sm "$p" 2>/dev/null | cut -f1)
  echo "@@@DIR $u $(( (now - ${t%.*}) / 60 )) ${mb:-0} $p"
done
'''


def razobrat(out):
    """Вывод проб → dict(vsego_kb, zanyato_kb, pct, dirs=[dict(kto, min, mb, put, zanyat)]) | None, если df не разобрался. Строки каталогов с мусором пропускаются."""
    m = re.search(r'^@@@DF\s+(\d+)\s+(\d+)\s+(\d+)%', out or '', re.M)
    if not m:
        return None
    vsego, zan, pct = int(m.group(1)), int(m.group(2)), int(m.group(3))
    cwd = [ln[len('@@@CWD '):].strip() for ln in (out or '').splitlines() if ln.startswith('@@@CWD ')]
    dirs = []
    for ln in (out or '').splitlines():
        d = re.match(r'^@@@DIR (\S+) (-?\d+) (\d+) (/tmp/.+)$', ln)
        if not d:
            continue
        put = d.group(4).rstrip()
        zanyat = any(c == put or c.startswith(put + '/') for c in cwd)
        dirs.append(dict(kto=d.group(1), min=max(0, int(d.group(2))), mb=int(d.group(3)), put=put, zanyat=zanyat))
    return dict(vsego_kb=vsego, zanyato_kb=zan, pct=pct, dirs=dirs)


def _gb(kb):
    return f'{kb / 1048576:.1f}'.replace('.', ',')


def _vozrast(minuty):
    return f'{minuty} мин' if minuty < 120 else f'{minuty // 60} ч'


def stroka(r, porog=PORIG_PCT, starshe=STARSHE_MIN):
    """Строка директору или None (занято не больше порога / нет данных)."""
    if not r or r['pct'] <= porog:
        return None
    krupnye = sorted((d for d in r['dirs'] if d['mb'] >= MIN_MB), key=lambda d: -d['mb'])
    chast = []
    for d in krupnye[:POKAZAT]:
        imya = d['put'].rsplit('/', 1)[-1]
        imya = imya if len(imya) <= 40 else imya[:37] + '…'
        if d['zanyat']:
            pometka = 'есть процесс'
        elif d['min'] >= starshe:
            pometka = 'процессов нет — можно убрать'
        else:
            pometka = 'свежий, не трогать'
        chast.append(f'{d["kto"]}: {imya} {d["mb"]} МБ ({_vozrast(d["min"])}, {pometka})')
    ostalnye = krupnye[POKAZAT:]
    if ostalnye:
        chast.append(f'… и ещё {len(ostalnye)} каталогов, {sum(d["mb"] for d in ostalnye)} МБ')
    spisok = '; '.join(chast) if chast else 'крупных каталогов в /tmp не видно (занято чем-то вне списка)'
    moy = sum(d['mb'] for d in krupnye if not d['zanyat'] and d['min'] >= starshe)
    return (f'❗ ПОМЕХА {MASHINA}: /tmp занят {r["pct"]} % ({_gb(r["zanyato_kb"])} из {_gb(r["vsego_kb"])} ГБ) — при 100 % у всех «Disk quota exceeded». Чьё: {spisok}. '
            f'Можно убрать сразу ≈{moy} МБ. Сторож сам не удаляет: убирает владелец каталога (свою копию git — `git worktree remove`) или c2. '
            f'Копии для приёмки/глаза — только в ~/remlab-wt/<окно>-<Z>, не в /tmp')


def stroki_direktoru(zapusk_vyvod, porog=PORIG_PCT):
    """→ [(ключ, строка)] — пусто, если занято не больше порога или pakardev не ответил. Исключений наружу не бросает."""
    try:
        rc, out = zapusk_vyvod(MASHINA, 'bash -s', SNIPPET_DF)
        r = razobrat(out) if rc == 0 else None
        if not r or r['pct'] <= porog:
            return []
        rc2, out2 = zapusk_vyvod(MASHINA, 'bash -s', SNIPPET_DIRS)
        if rc2 == 0 and out2:
            r = razobrat(out + '\n' + out2) or r
        s = stroka(r, porog)
        return [(KLYUCH, s)] if s else []
    except Exception:  # noqa: BLE001 — сторож не должен ронять обход
        return []
