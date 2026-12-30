"""Z180-ochered-s19: место на дисках ВСЕХ машин — в каждом обходе (директор 20:50, повод: algor / был 0 байт, окна стояли «Disk quota exceeded»).

Раз в ZAMER_MIN мин `df -Pk` по списку MESTO_DISKI (константа — одно место): по каждой машине один запрос, машины параллельно, таймаут TAIMAUT с.
Сбой или таймаут одной машины, нет такого пути — «нет данных» только у неё, остальные считаются. Ничего не удаляет.
• < PORIG_DIREKTOR_GB (строго) — ❗ директору в ХОД на пару «машина + путь» не чаще раза в RAZ_DIREKTOR_MIN мин, со списком окон на машине;
• < PORIG_VLADELEC_GB (строго) — то же + владельцу ботом (через napr-bot-send, как napr-otvet) не чаще раза в RAZ_VLADELEC_MIN мин на пару;
• в КАЖДЫЙ обход — строка «место: router 12.3 · common 8.1 · algor 1.6 ❗❗ · pakardev / 30.0 · /mnt/hdd 200.0 · cpu1 / 15.0 · /mnt 90.0» (ГБ, вниз до 0,1:
  то, что округлилось до 2,0, на самом деле не меньше 2,0 — граница и печать не расходятся); между замерами — прошлые значения из состояния обхода.
Сухой режим (--bez-pinkov, --snimok, --vydacha-suho, --sbornaya-suho): диски читает по-настоящему, но в состояние, ХОД и бот не пишет."""
import concurrent.futures
import shlex

MESTO_DISKI = (('router', '/'), ('common', '/'), ('algor', '/'), ('pakardev', '/'), ('pakardev', '/mnt/hdd'), ('cpu1', '/'), ('cpu1', '/mnt'))
ZAMER_MIN = 15
TAIMAUT = 4
PORIG_DIREKTOR_GB = 5
PORIG_VLADELEC_GB = 2
RAZ_DIREKTOR_MIN = 60
RAZ_VLADELEC_MIN = 120
KB_V_GB = 1024 * 1024
CPU1 = 'remlab@51.12.86.134'      # на cpu1 — только через pakardev (ключ там), как у остальных работ на cpu1
CPU1_KLYUCH = '~/.ssh/remlab_azure'
K_ZAMER = 'mesto-zamer'
K_STROKI = 'mesto-rows'


def komanda_df(puti):
    """Один запрос на машину: по каждому пути строка «@@@ путь» и строка df (пути нет — df скажет ошибкой, и это «нет данных»)."""
    return '; '.join(f'echo "@@@ {p}"; df -Pk -- {shlex.quote(p)} 2>&1 | tail -n 1' for p in puti)


def razobrat(vyvod):
    """Вывод komanda_df → {путь: свободно КБ | None}. Строка не из шести колонок или не число — None."""
    out, put = {}, None
    for ln in (vyvod or '').splitlines():
        if ln.startswith('@@@ '):
            put = ln[4:].strip()
            out[put] = None
        elif put is not None and out.get(put) is None:
            f = ln.split()
            if len(f) >= 6 and f[3].isdigit():
                out[put] = int(f[3])
    return out


def _mashina(zapusk4, m, puti):
    kom = komanda_df(puti)
    if m == 'cpu1':
        kom = f'ssh -i {CPU1_KLYUCH} -o BatchMode=yes -o ConnectTimeout=3 {CPU1} {shlex.quote(kom)}'
        cel = 'pakardev'
    else:
        cel = m
    try:
        rc, vyvod = zapusk4(cel, kom)
    except Exception:      # одна машина не должна ронять обход
        return {}
    return razobrat(vyvod) if rc == 0 else {}


def zamer(zapusk4, diski=MESTO_DISKI):
    """→ [[машина, путь, свободно КБ | None], …] в порядке diski; машины опрашиваются параллельно."""
    mashiny = list(dict.fromkeys(m for m, _ in diski))
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(mashiny) or 1) as ex:
        fut = {m: ex.submit(_mashina, zapusk4, m, [p for mm, p in diski if mm == m]) for m in mashiny}
        res = {m: f.result() for m, f in fut.items()}
    return [[m, p, res[m].get(p)] for m, p in diski]


def gb(kb):
    return None if kb is None else int(kb * 10 // KB_V_GB) / 10      # вниз до 0,1


def _gb_text(kb):
    g = gb(kb)
    return 'нет данных' if g is None else f'{g:.1f}'


def mala(kb, porog):
    return kb is not None and kb < porog * KB_V_GB


def stroka(rows):
    """«место: router 12.3 · … algor 1.6 ❗❗ · pakardev / 30 · /mnt/hdd 200 · cpu1 / 15 · /mnt 90» — метка ❗ < 5 ГБ, ❗❗ < 2 ГБ."""
    chasti, videl = [], {}
    chislo = {}
    for m, _, _ in rows:
        chislo[m] = chislo.get(m, 0) + 1
    for m, p, kb in rows:
        videl[m] = videl.get(m, 0) + 1
        imya = m if chislo[m] == 1 else (f'{m} {p}' if videl[m] == 1 else p)
        met = ' ❗❗' if mala(kb, PORIG_VLADELEC_GB) else ' ❗' if mala(kb, PORIG_DIREKTOR_GB) else ''
        chasti.append(f'{imya} {_gb_text(kb)}{met}')
    return 'место: ' + ' · '.join(chasti)


def _okna(stroki, m):
    return sorted(s['okno'].split(':', 1)[-1] for s in (stroki or []) if s.get('mashina') == m)


def tekst_direktoru(m, p, kb, okna):
    return (f'❗ МЕСТО {m} {p}: свободно {_gb_text(kb)} ГБ (меньше {PORIG_DIREKTOR_GB} ГБ); окна на машине: ' + (', '.join(okna) if okna else 'нет')
            + ' — при нуле они встают с «Disk quota exceeded», выдача их пропускает; нужна уборка')


def tekst_vladelcu(m, p, kb, okna):
    return (f'Место на диске: {m} {p} — свободно {_gb_text(kb)} ГБ (меньше {PORIG_VLADELEC_GB} ГБ). '
            + (f'Окна рабочих на машине ({len(okna)}) могут встать с «Disk quota exceeded». ' if okna else '')
            + 'Нужна уборка.')


def _pora(sost, kl, teper, raz_min):
    return teper - float(sost.get(kl, 0) or 0) >= raz_min * 60


def obhod(zapusk4, stroki, sost, teper, suho, pisat_dir, bot):
    """Один проход обхода → [строки для печати]. pisat_dir([(ключ, текст)], raz_min) → [(текст, итог)] — запись в ХОД (она сама ведёт ключи в sost);
    bot(текст) → True, если ушло владельцу. В сухом режиме sost не меняется, pisat_dir и bot не зовутся."""
    prosh = sost.get(K_STROKI)
    svezhee = suho or not isinstance(prosh, list) or teper - float(sost.get(K_ZAMER, 0) or 0) >= ZAMER_MIN * 60
    rows = zamer(zapusk4) if svezhee else [list(r) for r in prosh]
    if svezhee and not suho:
        sost[K_ZAMER] = teper
        sost[K_STROKI] = rows
    out = [stroka(rows)]
    if suho:
        return out
    for m, p, kb in rows:
        if not mala(kb, PORIG_DIREKTOR_GB):
            continue
        okna = _okna(stroki, m)
        for _, itog in pisat_dir([(f'mesto-dir {m} {p}', tekst_direktoru(m, p, kb, okna))], RAZ_DIREKTOR_MIN):
            if itog != 'недавно писали':
                out.append(f'место {m} {p}: директору — {itog}')
        kl = f'mesto-vlad {m} {p}'
        if mala(kb, PORIG_VLADELEC_GB) and _pora(sost, kl, teper, RAZ_VLADELEC_MIN):
            ok = False
            try:
                ok = bool(bot(tekst_vladelcu(m, p, kb, okna)))
            except Exception:
                ok = False
            if ok:
                sost[kl] = teper
            out.append(f'место {m} {p}: владельцу ботом — ' + ('отправлено' if ok else 'не отправлено (повтор в следующий обход)'))
    return out
