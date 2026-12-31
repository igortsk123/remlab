#!/usr/bin/env python3
"""Удалить проверенный дубль на cpu1 (Z2455, директор 15:06): папка уже лежит в Azure Blob (Cold) и сверена — локальная копия дубль.
Запускается на cpu1. Без `--apply` — СУХОЙ прогон (по умолчанию): ничего не удаляется, журнал пишется с пометкой «сухо».

Вход: файл со списком папок (по одной на строку; пустые и `#…` пропускаются) и `sverka-blob.tsv` (вывод `azure_z165_blob.py`:
колонки 0 источник · 4 md5 · 5 md5 в Blob · 6 совпало · 7 уровень · 10 сек заливки · 12 время UTC ЧЧ:ММ; первая строка — шапка).

Папка обрабатывается, только если ВСЁ:
  1. путь СТРОГО под одним из корней КОРНИ (список в коде, остальное — отказ; сам корень не трогаем; ссылка вместо папки — отказ);
     явно ЗАПРЕЩЕНЫ (абсолютные пути, даже если попадут под корень): /home/remlab/a2/n41k, a2/blender, z116n8, repo, venvs, jobs;
  2. файл покрыт строкой сверки: `совпало=да`, уровень `Cold`, источник — этот файл или папка над ним (путь с заменой `--zamena А=Б`,
     по умолчанию /home/remlab/arhiv-pakardev → /mnt/arhiv-pakardev). Для ВРЕМЕННЫХ корней (tp, tmp-n2-c4, sborka-c5e/c5g) сверка не нужна —
     только с флагом `--vremennoe`, по слову директора;
  3. в папке нет процесса с рабочей папкой (/proc/*/cwd) и открытых файлов (/proc/*/fd); не прочитанные процессы считаются в журнал;
  4. ФАЙЛ за файлом; остаётся на месте файл, в пути которого есть hunyuan, salad, vladelec (любой регистр), симлинк, файл не на том же
     диске (точка монтирования), файл НОВЕЕ времени заливки по mtime ИЛИ ctime (ctime не вернуть назад: скопированный/изменённый после заливки
     файл остаётся, даже если mtime старая; начало заливки = время в строке − секунды − 120 с запас; дата — только
     `--data-zalivki` (в TSV даты нет): все строки считаются в этот день, полночь не угадывается — ошибка в сторону «оставить»).
     Пустые папки убираются (только пустые).
  5. каждый шаг — в журнал (по умолчанию /home/remlab/udalit-cpu1.log): папка, файлов, МБ, что оставлено и почему.
  6. `--apply` — только явным флагом, лимит за запуск 20 ГБ (ниже — `--limit-gb`, выше нельзя). Без `--data-zalivki` `--apply` отказывает
     (для файлов без `--vremennoe` без даты свежесть не проверить).
Раздел В таблицы Z2567 (Z2762): папки вне корней — только по --spisok ФАЙЛ (можно несколько): ПОЛНЫЕ имена прямо под /home/remlab или /mnt, без масок и «..»;
для них нужен --vremennoe (в Blob их нет). ЗАПРЕТ при любых флагах и списках: /mnt/d1-3x (9 веток только в нём) и /mnt/d1-3y6 (правка в тесте) — ошибка
при чтении списка и отказ в obrabotat. «Условные» (d1-n91z, d1-prk-wt3, d1-3y5, d1-3y7: коммиты живут только в /mnt/d1-3x) — отказ, пока нет --uslovnye.
Списки раздела В: tools/ops/udalit_cpu1_razdel_v_bezopasnye.txt (28) и udalit_cpu1_razdel_v_uslovnye.txt (4).
НЕ запускать на pakardev. Только стандартная библиотека."""
from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime, timezone

# корни, под которыми разрешено удалять (владелец/директор 31.12.2026, Z2455)
KORNI = ['/mnt/perenos-c3', '/mnt/arhiv-pakardev/remlab-logs', '/mnt/arhiv-cpu1']
VREMENNYE = ['/home/remlab/tp', '/home/remlab/tmp-n2-c4', '/home/remlab/sborka-c5e', '/home/remlab/sborka-c5g']
ZAPRESHCHENO = ['/home/remlab/a2/n41k', '/home/remlab/a2/blender', '/home/remlab/z116n8', '/home/remlab/repo', '/home/remlab/venvs', '/home/remlab/jobs',
               '/mnt/d1-3x', '/mnt/d1-3y6',
               '/mnt/a2', '/mnt/a2/n41k', '/mnt/a2/blender', '/home/remlab/a2']      # Z2805: настоящие живые папки a2 лежат в /mnt/a2 (в /home/remlab/a2 — скрипты, это отдельная папка)      # Z2762: главный репозиторий копий d1 (9 веток только в нём) и копия с незакоммиченной правкой — отказ при любых флагах и списках
# Z2762, раздел В таблицы Z2567: явный список ПОЛНЫХ имён папок (флаг --spisok, не корни целиком); пока пуст — наполняется из файла в main().
RAZDEL_V: list[str] = []
RODITELI_V = ('/home/remlab', '/mnt')    # раздел В лежит только прямо под этими папками
# условные папки раздела В: их коммиты живут только в /mnt/d1-3x — удаляются лишь с флагом --uslovnye
USLOVNYE = ['/home/remlab/d1-n91z', '/home/remlab/d1-prk-wt3', '/mnt/d1-3y5', '/mnt/d1-3y7']
ZAMENY_PO_UMOLCHANIYU = [('/home/remlab/arhiv-pakardev', '/mnt/arhiv-pakardev')]
STOP_SLOVA = ('hunyuan', 'salad', 'vladelec')
LIMIT_GB_MAX = 20.0
ZAPAS_S = 120
ZHURNAL = '/home/remlab/udalit-cpu1.log'


def pod(put: str, koren: str) -> bool:
    """put строго внутри koren (не сам koren)."""
    return put.startswith(koren.rstrip('/') + '/')


def korni_vse() -> list[str]:
    return list(KORNI) + list(VREMENNYE)


def razreshenie(papka: str) -> tuple[str | None, str | None]:
    """(настоящий путь, причина отказа); причина None — путь допустим по корням."""
    if not papka.startswith('/'):
        return None, 'путь не абсолютный'
    real = os.path.realpath(papka)
    # запрет — по настоящему пути (realpath) и по записанному: симлинк внутрь запрещённой папки отказывается именно запретом (Z2805)
    for z in ZAPRESHCHENO:
        for x in (real, os.path.normpath(papka)):
            if x == z or pod(x, z):
                return None, f'запрещённый путь {z}'
    if os.path.islink(papka):
        return None, 'папка — симлинк'
    if real != os.path.normpath(papka):
        return None, f'путь не равен настоящему ({real}): ссылка в пути'
    if not any(pod(real, k) for k in korni_vse()) and real not in RAZDEL_V:
        return None, 'вне списка корней (удаление запрещено)'
    if not os.path.isdir(real):
        return None, 'не папка или нет такой'
    return real, None


def vremya_izmeneniya(st: os.stat_result, ctime_do: float | None = None) -> float:
    """Когда файл последний раз менялся: позже из mtime и ctime. mtime можно вернуть назад (cp -p, tar, touch) — ctime нет: файл, скопированный
    на диск или изменённый уже ПОСЛЕ заливки с сохранённой старой mtime, не считается «тем, что лежит в Blob» (замечание приёмки Z2505, p18).
    `ctime_do` (флаг `--ctime-do`, по умолчанию нет): момент, когда папку целиком ПЕРЕНЕСЛИ на этот диск (mv между дисками ставит ctime всем файлам заново).
    ctime не позже него — это перенос, а не правка: считаем по mtime; ctime позже — правка после переноса, файл остаётся."""
    if ctime_do is not None and st.st_ctime <= ctime_do:
        return st.st_mtime
    return max(st.st_mtime, st.st_ctime)


def vremennoe_li(real: str) -> bool:
    return any(pod(real, k) for k in VREMENNYE) or real in RAZDEL_V     # раздел В — тоже без сверки Blob (их там нет), поэтому нужен --vremennoe


def zagruzit_spisok_v(put: str) -> list[str]:
    """Файл --spisok: полные имена папок раздела В, по одной на строку (пустые и #… пропускаются). Только полные пути: без масок, без «..», без хвостового /,
    прямо под /home/remlab или /mnt; запрещённые (ZAPRESHCHENO) в списке — ошибка ValueError (отказ при любом флаге, не молчаливый пропуск)."""
    res: list[str] = []
    with open(put, encoding='utf-8') as f:
        for n, st in enumerate(f, 1):
            t = st.strip()
            if not t or t.startswith('#'):
                continue
            if any(c in t for c in ('*', '?', '[', ']', '{', '}', '~', '$')):
                raise ValueError(f'{put}:{n}: маски и подстановки в именах запрещены: {t!r}')
            if not t.startswith('/') or t != os.path.normpath(t) or '..' in t.split('/'):
                raise ValueError(f'{put}:{n}: нужно полное нормальное имя без «..» и хвостового /: {t!r}')
            if os.path.dirname(t) not in RODITELI_V:
                raise ValueError(f'{put}:{n}: папка раздела В — прямо под /home/remlab или /mnt: {t!r}')
            for z in ZAPRESHCHENO:
                if t == z or pod(t, z):
                    raise ValueError(f'{put}:{n}: запрещённая папка {z} в списке: {t!r}')
            res.append(t)
    return res


def razobrat_sverku(tsv: str, data: str | None, zameny: list[tuple[str, str]]) -> dict[str, float]:
    """путь (с заменой) → начало заливки (epoch, UTC) для строк «совпало=да, Cold». Дата одна на все строки (`data` YYYY-MM-DD)."""
    res: dict[str, float] = {}
    if not data:
        return res
    d0 = datetime.strptime(data, '%Y-%m-%d').replace(tzinfo=timezone.utc)
    with open(tsv, encoding='utf-8') as f:
        for stroka in f:
            k = stroka.rstrip('\n').split('\t')
            if len(k) < 13 or k[6] != 'да' or k[7] != 'Cold':
                continue
            try:
                hh, mm = k[12].split(':')
                konec = d0.replace(hour=int(hh), minute=int(mm)).timestamp()
                sek = float(k[10])
            except ValueError:
                continue
            put = k[0]
            for a, b in zameny:
                if put == a or put.startswith(a + '/'):
                    put = b + put[len(a):]
                    break
            nachalo = konec - sek - ZAPAS_S
            res[put] = min(res.get(put, nachalo), nachalo)   # две строки на один путь — берём раннюю: строже
    return res


def nachalo_dlya(fail: str, sverka: dict[str, float]) -> float | None:
    """Самое раннее начало заливки среди строк, покрывающих файл (сам файл или папка над ним); None — не покрыт."""
    p, best = fail, None
    while len(p) > 1:
        if p in sverka and (best is None or sverka[p] < best):
            best = sverka[p]
        p = os.path.dirname(p)
    return best


def zanyato(real: str) -> tuple[list[str], int]:
    """(что держит папку: «pid cwd|fd», сколько процессов не прочитано)."""
    pref, derzhat, neprochit = real.rstrip('/') + '/', [], 0
    me = str(os.getpid())
    try:
        pids = [p for p in os.listdir('/proc') if p.isdigit()]
    except OSError:
        return ['/proc не читается'], 1
    for pid in pids:
        ok = False
        try:
            c = os.readlink(f'/proc/{pid}/cwd')
            ok = True
            if c == real or c.startswith(pref):
                derzhat.append(f'{pid} cwd')
        except OSError:
            pass
        try:
            for fd in os.listdir(f'/proc/{pid}/fd'):
                try:
                    t = os.readlink(f'/proc/{pid}/fd/{fd}')
                except OSError:
                    continue
                if t == real or t.startswith(pref):
                    derzhat.append(f'{pid} fd')
                    break
            ok = True
        except OSError:
            pass
        if not ok and pid != me:
            neprochit += 1
    return derzhat, neprochit


def log(zh: str, stroka: str) -> None:
    os.makedirs(os.path.dirname(zh) or '.', exist_ok=True)
    with open(zh, 'a', encoding='utf-8') as f:
        f.write(stroka + '\n')


def obrabotat(papka: str, *, primenit: bool, vremennoe: bool, sverka: dict[str, float], zh: str, ostalos_b: float, ctime_do: float | None = None, uslovnye: bool = False) -> dict:
    """Одна папка. Возвращает итог. В сухом режиме ничего не удаляет."""
    rezhim = 'удаление' if primenit else 'сухо'
    t0 = time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())
    it = {'papka': papka, 'udaleno': 0, 'udaleno_b': 0, 'ostalos': {}, 'ostalos_b': 0, 'itog': ''}
    real, otkaz = razreshenie(papka)
    if otkaz:
        it['itog'] = 'ОТКАЗ: ' + otkaz
        log(zh, f'{t0} UTC\t{rezhim}\t{papka}\tОТКАЗ\t{otkaz}')
        return it
    if any(real == u or pod(real, u) for u in USLOVNYE) and not uslovnye:
        it['itog'] = 'ОТКАЗ: условная папка раздела В (коммиты только в /mnt/d1-3x) — нужен флаг --uslovnye'
        log(zh, f'{t0} UTC\t{rezhim}\t{papka}\tОТКАЗ\t{it["itog"]}')
        return it
    if vremennoe_li(real) and not vremennoe:
        it['itog'] = 'ОТКАЗ: временная папка — нужен флаг --vremennoe (слово директора)'
        log(zh, f'{t0} UTC\t{rezhim}\t{papka}\tОТКАЗ\t{it["itog"]}')
        return it
    bez_sverki = vremennoe_li(real) and vremennoe
    derzhat, neprochit = zanyato(real)
    if derzhat:
        it['itog'] = 'ОТКАЗ: папку держит процесс: ' + ', '.join(derzhat[:5])
        log(zh, f'{t0} UTC\t{rezhim}\t{papka}\tОТКАЗ\t{it["itog"]}')
        return it
    dev = os.lstat(real).st_dev
    primery: dict[str, list[str]] = {}

    def ostavit(prichina: str, put: str, razmer: int) -> None:
        it['ostalos'][prichina] = it['ostalos'].get(prichina, 0) + 1
        it['ostalos_b'] += razmer
        primery.setdefault(prichina, [])
        if len(primery[prichina]) < 3:
            primery[prichina].append(os.path.relpath(put, real))

    lim_ischerpan = False
    for kat, podkat, fayly in os.walk(real, topdown=True, followlinks=False):
        # другой диск / симлинки-папки не заходим
        keep = []
        for d in podkat:
            p = os.path.join(kat, d)
            if os.path.islink(p):
                ostavit('симлинк', p, 0)
            elif os.lstat(p).st_dev != dev:
                ostavit('другой диск', p, 0)
            else:
                keep.append(d)
        podkat[:] = keep
        for fn in fayly:
            p = os.path.join(kat, fn)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if os.path.islink(p) or not os.path.isfile(p):
                ostavit('симлинк/не файл', p, st.st_size)
                continue
            if any(s in p.lower() for s in STOP_SLOVA):
                ostavit('имя hunyuan/salad/vladelec', p, st.st_size)
                continue
            if not bez_sverki:
                nach = nachalo_dlya(p, sverka)
                if nach is None:
                    ostavit('нет строки сверки (да, Cold)', p, st.st_size)
                    continue
                if vremya_izmeneniya(st, ctime_do) > nach:
                    ostavit('новее заливки по ' + ('mtime' if st.st_mtime > nach else 'ctime'), p, st.st_size)
                    continue
            if it['udaleno_b'] + st.st_size > ostalos_b:
                lim_ischerpan = True
                ostavit('лимит за запуск', p, st.st_size)
                continue
            if primenit:
                try:
                    st2 = os.lstat(p)
                    if st2.st_mtime != st.st_mtime or st2.st_size != st.st_size:
                        ostavit('изменился при проходе', p, st.st_size)
                        continue
                    os.unlink(p)
                except OSError as e:
                    ostavit(f'ошибка удаления ({e.__class__.__name__})', p, st.st_size)
                    continue
            it['udaleno'] += 1
            it['udaleno_b'] += st.st_size
    # пустые папки (только при удалении; сверху не сам корень папки задания: она тоже, если пуста)
    if primenit:
        for kat, podkat, fayly in os.walk(real, topdown=False, followlinks=False):
            try:
                if not os.listdir(kat) and not os.path.islink(kat):
                    os.rmdir(kat)
            except OSError:
                pass
    ost = '; '.join(f'{k} {v}' + (f' (напр. {", ".join(primery[k])})' if primery.get(k) else '') for k, v in it['ostalos'].items()) or 'ничего'
    it['itog'] = ('ЛИМИТ ЗА ЗАПУСК; ' if lim_ischerpan else '') + f'{"удалено" if primenit else "удалил бы"} {it["udaleno"]} файлов, {it["udaleno_b"] / 1048576:.1f} МБ; оставлено {sum(it["ostalos"].values())} файлов {it["ostalos_b"] / 1048576:.1f} МБ: {ost}'
    log(zh, f'{t0} UTC\t{rezhim}\t{papka}\t{it["udaleno"]}\t{it["udaleno_b"] / 1048576:.1f} МБ\t{sum(it["ostalos"].values())}\t{it["ostalos_b"] / 1048576:.1f} МБ\t'
            f'{ost}\tпроцессов не прочитано {neprochit}')
    return it


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('spisok', help='файл: папка на строку')
    ap.add_argument('--sverka', default='sverka-blob.tsv')
    ap.add_argument('--data-zalivki', default=None, help='YYYY-MM-DD (UTC) — день заливки, нужен для проверки «новее заливки»')
    ap.add_argument('--zamena', action='append', default=[], help='А=Б: заменить префикс пути источника в TSV (можно несколько)')
    ap.add_argument('--ctime-do', default=None, help='«YYYY-MM-DD HH:MM» (UTC): когда папку перенесли на этот диск; ctime не позже — перенос, не правка (по умолчанию ctime строгий, только по слову директора)')
    ap.add_argument('--vremennoe', action='store_true', help='временные папки (tp, tmp-n2-c4, sborka-*) без сверки — только по слову директора')
    ap.add_argument('--spisok', action='append', default=[], dest='spisok_v', help='файл с полными именами папок раздела В (можно несколько): только они разрешены сверх корней; нужен ещё --vremennoe')
    ap.add_argument('--uslovnye', action='store_true', help='разрешить условные папки раздела В (d1-n91z, d1-prk-wt3, d1-3y5, d1-3y7 — коммиты только в /mnt/d1-3x); по умолчанию отказ')
    ap.add_argument('--apply', action='store_true', help='удалять (по умолчанию сухо)')
    ap.add_argument('--limit-gb', type=float, default=LIMIT_GB_MAX, help='лимит за запуск, ГБ (не больше 20)')
    ap.add_argument('--zhurnal', default=ZHURNAL)
    a = ap.parse_args(argv)
    if a.limit_gb > LIMIT_GB_MAX or a.limit_gb <= 0:
        print(f'udalit_cpu1: --limit-gb от 0 до {LIMIT_GB_MAX:g}', file=sys.stderr)
        return 2
    if a.apply and not a.data_zalivki and not a.vremennoe:
        print('udalit_cpu1: --apply без --data-zalivki отказывает (свежесть файлов не проверить)', file=sys.stderr)
        return 2
    ctime_do = None
    if a.ctime_do:
        try:
            ctime_do = datetime.strptime(a.ctime_do, '%Y-%m-%d %H:%M').replace(tzinfo=timezone.utc).timestamp()
        except ValueError as e:
            print(f'udalit_cpu1: --ctime-do "YYYY-MM-DD HH:MM": {e}', file=sys.stderr)
            return 2
    razdel_v: list[str] = []
    for fv in a.spisok_v:
        try:
            razdel_v += zagruzit_spisok_v(fv)
        except (OSError, ValueError) as e:
            print(f'udalit_cpu1: --spisok: {e}', file=sys.stderr)
            return 2
    RAZDEL_V[:] = razdel_v
    zameny = list(ZAMENY_PO_UMOLCHANIYU)
    for z in a.zamena:
        if '=' not in z:
            print(f'udalit_cpu1: --zamena А=Б, получено {z!r}', file=sys.stderr)
            return 2
        x, y = z.split('=', 1)
        zameny.insert(0, (x.rstrip('/'), y.rstrip('/')))
    try:
        sverka = razobrat_sverku(a.sverka, a.data_zalivki, zameny) if os.path.exists(a.sverka) else {}
    except ValueError as e:
        print(f'udalit_cpu1: --data-zalivki YYYY-MM-DD: {e}', file=sys.stderr)
        return 2
    if not sverka and not a.vremennoe:
        print('udalit_cpu1: нет ни одной строки сверки (совпало=да, Cold) или не задана --data-zalivki — только --vremennoe может идти без сверки', file=sys.stderr)
    with open(a.spisok, encoding='utf-8') as f:
        papki = [s.strip() for s in f if s.strip() and not s.lstrip().startswith('#')]
    limit_b = a.limit_gb * 1024 ** 3
    ostalos = limit_b if a.apply else float('inf')   # лимит действует при удалении; сухой прогон показывает всё, что удалилось бы
    log(a.zhurnal, f'{time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())} UTC\t{"УДАЛЕНИЕ" if a.apply else "сухо"}\tстарт\tпапок {len(papki)}\tстрок сверки {len(sverka)}\tлимит {a.limit_gb:g} ГБ')
    vsego_b = 0
    oshibok = 0
    for p in papki:
        it = obrabotat(p, primenit=a.apply, vremennoe=a.vremennoe, sverka=sverka, zh=a.zhurnal, ostalos_b=ostalos, ctime_do=ctime_do, uslovnye=a.uslovnye)
        print(f'{p}: {it["itog"]}')
        vsego_b += it['udaleno_b']
        ostalos -= it['udaleno_b']
        if it['itog'].startswith('ОТКАЗ'):
            oshibok += 1
        if a.apply and ostalos <= 0:
            print('лимит за запуск исчерпан — остальные папки в этот раз не трогаю')
            break
    print(f'ИТОГ {"удалено" if a.apply else "удалил бы"} {vsego_b / 1048576:.1f} МБ ({vsego_b / 1024 ** 3:.2f} ГБ); отказов по папкам {oshibok}')
    if not a.apply and vsego_b > limit_b:
        print(f'внимание: при --apply за один запуск удалится не больше {a.limit_gb:g} ГБ, остальное — со следующим запуском')
    log(a.zhurnal, f'{time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())} UTC\t{"УДАЛЕНИЕ" if a.apply else "сухо"}\tитог\t{vsego_b / 1048576:.1f} МБ\tотказов {oshibok}')
    return 1 if oshibok and a.apply else 0


if __name__ == '__main__':
    sys.exit(main())
