#!/usr/bin/env python3
"""Z180-f3-naznachenie (f3c; Astra T-20261230-astra-n1-pul2): выдача задач окнам по ОБЩЕМУ ПУЛУ (расчёт — raspredelenie_okon) вместо «первая готовая своего направления».

Включение (две двери, обе нужны): файл `~/.local/state/remlab/vydacha-pul.txt`, в котором ТОЛЬКО `on` (регистр не важен, пробелы и перевод строки по краям можно; «on off», «on x», «yes», пусто — выключено) (по умолчанию выключено; возврат одной командой: `printf off > файл`) И направление
задачи в `vydacha-napr.txt` (пробная выдача на двух направлениях — как до пула). Иначе — прежняя выдача obhod_rabochie.vydacha_kruga, которая работает как раньше.
Fail-closed: нет конфига пула / нет данных о ресурсах машин / не читается ХОД → вызывающий получает None и выдаёт по-старому.

Защиты (Astra):
  • закрепление «задача ↔ окно» — ОДНА транзакция SQLite (ochered_rabochih.vzyat_z, BEGIN IMMEDIATE): взять можно только готовую/возвращённую, у окна не больше одной активной
    (уникальный индекс u_okno_aktivnaya + проверка); два обхода/вызова одновременно — одна задача уйдёт ровно одному окну, второй получит «уже не готова»;
  • единая блокировка заливки: `flock` на файле zalivka.lock (ZALIVKA_ZAMOK) на весь круг выдачи; кто-то ещё (ручной запуск, замена c1, второй обход) держит замок — круг пропускается
    строкой, а не выдаёт вторым потоком. Для ручных запусков и c1: `flock -n ~/.local/state/remlab/zalivka.lock <команда>`;
  • не дошло до окна — задача сразу обратно в готовые (как в прежней выдаче); ответ не получен (таймаут) — остаётся за окном, ведущему строка ХОД;
  • «уже взята Zn» у окна — пауза окну (pauza_vzyata), строка отказа один раз.
Красный CI и устаревший файл c1 пул НЕ читает: выдача идёт как обычно, пачки заливки пул не трогает и не пересобирает (проверено тестами — выдача при ci_krasnyj и при старом файле c1
не двоится и не теряет задачи; сигнал заливки и «очередь c1 не ведётся» — отдельный модуль signal_sbornoj).
--suho (obhod `--vydacha-suho`, suho=True): строки «сухо: выдал бы Z → окно», ничего не берётся, не шлётся и не пишется; очередь открывается ТОЛЬКО ДЛЯ ЧТЕНИЯ
(ochered_rabochih.otkryt_chtenie: ни индекса, ни схемы), замок заливки не берётся и файл замка не создаётся.
Откат: выдача — `printf off > ~/.local/state/remlab/vydacha-pul.txt` (прежняя выдача, одна команда); откат КОДА (старый sdat/zhdet без защиты индекса) — сперва снять индекс:
`python3 -c "import sqlite3; d=sqlite3.connect('/home/common/.local/share/remlab/ochered-rabochih.sqlite'); d.execute('DROP INDEX IF EXISTS u_okno_aktivnaya'); d.commit()"` (утилиты sqlite3 на машинах нет; данные не трогает; новый otkryt поставит индекс снова)."""
import fcntl
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402
import raspredelenie_okon as R  # noqa: E402

ZAMOK = '~/.local/state/remlab/zalivka.lock'
LIMITY_KOM = '~/.local/bin/limity-mashin'      # на pakardev; строка на машину (проценты, ОЗУ, окно 5 ч)


def put_zamka():
    return os.path.expanduser(os.environ.get('ZALIVKA_ZAMOK') or ZAMOK)


class Zamok:
    """Неблокирующий flock на файле: `with Zamok() as z: if z.vzyat: …`. Освобождается сам при выходе (и при гибели процесса)."""

    def __init__(self, put=None):
        self.put = put or put_zamka()
        self.vzyat = False
        self.f = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.put), exist_ok=True)
        self.f = open(self.put, 'a+')
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.vzyat = True
        except OSError:
            self.vzyat = False
        return self

    def __exit__(self, *a):
        try:
            if self.vzyat:
                fcntl.flock(self.f, fcntl.LOCK_UN)
        finally:
            self.f.close()
        return False


class BezZamka:
    """Сухая проба замка не берёт и файл замка не создаёт (замечание c7 1: проба не должна «съедать» круг настоящего обхода)."""
    vzyat = True

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def otkrytye(c):
    """Открытые задачи очереди как словари (для raspredelit): готовые, возвращённые, взятые."""
    rows = [dict(r) for r in c.execute("SELECT * FROM zadachi WHERE sost IN ('gotova','vozvrashchena','vzyata') ORDER BY id")]
    for r in rows:      # Z180-ochered-s3: приёмка задачи не уходит окну, которое её сдало
        r['ne_okno'] = Q_avtor(c, r['z'])
    return rows


def Q_avtor(c, z):
    import ochered_rabochih as Q
    return Q.avtor_priemki(c, z)


def resursy_mashin(zapusk_vyvod):
    """→ {машина: ресурсы} из `limity-mashin` на pakardev; не ответил/не разобрал — {} (пул не включается, выдача прежняя)."""
    try:
        rc, out = zapusk_vyvod('pakardev', LIMITY_KOM, '')
    except Exception:      # noqa: BLE001
        return {}
    return R.razobrat_limity(out) if rc == 0 else {}


def okna_pula(stroki, ved, hod, hod_tekst, sost, teper, c, Q, propusk, konf):
    """Строки окон для расчёта: простой ≥ порога, окно не «на отдыхе» после выдачи, про него нет ВЗЯЛ/ВЫДАЧА/ЖДУ в ХОД (окно с взятой задачей расчёт отсеивает сам); направление — только надёжное (шапка в панели или своя история окна),
    остальные окна в пул не входят (слабый/спорный адрес — как в прежней выдаче: нужна шапка «[рабочий … №K от aM]»). → (строки, [(окно, причина)])."""
    gody, otsev = [], []
    okna_ved = {(m, ok) for m, ok in ved.values()}
    for s in stroki:
        nm = f'{s["mashina"]} {s["okno"]}'
        if s.get('vid') != 'prostoj' or s.get('minuty') is None or s['minuty'] < O.VYDACHA_MIN or (s['mashina'], s['okno']) in okna_ved or s['mashina'] in propusk:
            continue      # не кандидат вообще (отсев с причиной ведёт raspredelit)
        kto = O.korotkoe(s['okno'])
        if O.vydacha_derzhit(sost, f'vyd {s["mashina"]} {s["okno"]}', kto, hod_tekst, teper, c) or O.zhdu_do(hod_tekst, kto, teper):      # Z180-ochered-s8: после быстрой сдачи замок 15 мин не действует
            continue
        napr, src, pochemu = O.napravlenie_vydachi(s, ved, hod, hod_tekst, kto, c, teper, Q)
        if napr is None or src not in ('sil', 'история'):      # шапка в панели или собственная история окна; слабый/спорный адрес — как в прежней выдаче, не выдаём
            otsev.append((nm, f'направление окна не определено надёжно ({src}: {pochemu})'))
            continue
        gody.append(dict(s, napravlenie=str(napr)))
    return gody, otsev


def vydacha_pula(stroki, ved, hod, hod_tekst, zapusk, sost, teper, propusk=(), suho=False, vkl=None, Q=None, c=None, konf=None, resursy=None, zamok=None):
    """Один круг выдачи по пулу. → [dict(okno, napr, z, itog, hod, pusta)] как у vydacha_kruga, или None — пул не включён/нет данных: вызывающий выдаёт по-старому.
    Окно получает ровно ту Z, которую назначил расчёт; несколько окон за круг — по очереди назначений."""
    if Q is None or c is None or not R.pul_vkluchen():
        return None
    if konf is None or not resursy:
        return None
    if not hod_tekst:
        return []      # ХОД не прочитан — не трогаем (как прежняя выдача)
    razresheno = vkl if vkl is not None else O.vydacha_vkl()
    zam = zamok if zamok is not None else (BezZamka() if suho else Zamok())
    with zam as zm:
        if not zm.vzyat:
            return [dict(okno='пул окон', napr='?', z=None, itog='замок заливки занят (zalivka.lock) — круг выдачи пропущен', hod=None, pusta=False)]
        gody, otsev_ad = okna_pula(stroki, ved, hod, hod_tekst, sost, teper, c, Q, propusk, konf)
        by_okno = {f'{s["mashina"]} {s["okno"]}': s for s in gody}
        plan = R.raspredelit(otkrytye(c), gody, ved, resursy, konf, propusk=propusk)
        rows = []
        for a in plan['naznacheniya']:
            s = by_okno[a['okno']]
            kto = O.korotkoe(s['okno'])
            napr = a['napr']
            row = dict(okno=a['okno'], napr=napr, z=a['z'], itog='', hod=None, pusta=False)
            rows.append(row)
            vkl_n = bool(razresheno) and not suho and ('all' in razresheno or napr in razresheno)
            if not vkl_n:
                row['itog'] = f'сухо: выдал бы {a["z"]} (пул: {a["istochnik"]}, круг {a["raund"]})' + ('' if suho or razresheno else ' — выдача направлений не включена (vydacha-napr)') + ('' if suho or not razresheno or napr in razresheno or 'all' in razresheno else f' — направление {napr} не включено')
                continue
            try:
                z = Q.vzyat_z(c, kto, a['z'], teper=int(teper), metka=Q.METKA_VYDACHA)
            except Q.OcheredError as e:
                row['itog'] = f'не выдана: {e}'
                row['z'] = None
                if isinstance(e, Q.UzheVzyataError):
                    sost[f'vzy {s["mashina"]} {s["okno"]}'] = teper
                continue
            if not z:
                row['itog'] = f'{a["z"]} уже не готова (взята другим) — пропущено'
                row['z'] = None
                continue
            _otpravit(s, z, kto, napr, zapusk, sost, teper, Q, c, row)
        for nm, pr in plan['otsev']:
            rows.append(dict(okno=nm, napr='?', z=None, itog=f'вне пула: {pr}', hod=None, pusta=False))
        for nm, pr in otsev_ad:
            rows.append(dict(okno=nm, napr='?', z=None, itog=f'вне пула: {pr}', hod=None, pusta=False))
        for n, k in plan['prosba']:
            rows.append(dict(okno='пул окон', napr=n, z=None, itog=f'нужно новое окно: направление {n} · {k} (код окон не запускает)', hod=None, pusta=False))
        return rows


def _otpravit(s, z, kto, napr, zapusk, sost, teper, Q, c, row):
    """Строка в окно и разбор ответа — как в прежней выдаче: оборвало исключением → задача обратно; таймаут → остаётся за окном; не дошло → обратно в готовые."""
    k = f'vyd {s["mashina"]} {s["okno"]}'
    try:
        rc = zapusk(s['mashina'], O.komanda_pinka(s['okno'], O.tekst_vydachi(s, z)), '')
    except BaseException:
        try:
            Q.osvobodit(c, z['z'], 'obhod', 'выдача по пулу оборвалась исключением', teper=int(teper))
        except Exception:      # noqa: BLE001
            pass
        raise
    if rc == 20:
        sost[k] = teper
        row['itog'] = 'ответ не получен (таймаут или ssh) — задача осталась взятой за окном, проверь окно'
        row['hod'] = f'ВЫДАЧА {kto}: {z["z"]} (из пула, направление {napr}, обход; ответ не получен — проверьте окно, не взяло — освободите: ochered-rabochih osvobodit)'
    elif rc == 0:
        sost[k] = teper
        row['itog'] = 'выдана'
        row['hod'] = f'ВЫДАЧА {kto}: {z["z"]} (из пула окон, направление {napr}, обход) — {" ".join(str(z.get("tekst") or "").split())[:140]}'
    else:
        try:
            Q.osvobodit(c, z['z'], 'obhod', f'выдача по пулу не дошла: {O.ITOG_KOD.get(rc, f"код {rc}")}', teper=int(teper))
        except Q.OcheredError as e:
            row['itog'] = f'не дошла и не освобождена: {e}'
            return
        sost[k] = teper - (O.VYDACHA_OKNU_MIN - 5) * 60
        row['itog'] = f'не дошла: {O.ITOG_KOD.get(rc, f"код {rc}")} — задача снова готова'


def vydacha_pula_obhoda(stroki, ved, hod, hod_tekst, zapusk, zapusk_vyvod, sost, teper, propusk=(), suho=False):
    """Обёртка для vydacha_obhoda: подтягивает очередь, конфиг пула и ресурсы машин. → (строки | None, ошибка | None); None — пул не включён/нет данных, выдавать по-старому."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna() or not R.pul_vkluchen():
            return None, None
        konf, _pochemu = R.chitat_konfig()
        resursy = resursy_mashin(zapusk_vyvod) if zapusk_vyvod else {}
        return vydacha_pula(stroki, ved, hod, hod_tekst, zapusk, sost, teper, propusk=propusk, suho=suho, Q=Q, c=(Q.otkryt_chtenie() if suho else Q.otkryt()), konf=konf, resursy=resursy), None
    except Exception as e:      # noqa: BLE001
        return None, f'пул: {type(e).__name__}: {e}'[:200]
