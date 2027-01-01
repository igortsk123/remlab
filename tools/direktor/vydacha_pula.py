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
    Z180-f3-zamok-c1 (❓50, директор 30.12): замок ОДИН — на pakardev (там бегут шаблоны и push-chain c1); пул на router берёт его по ssh (`ZamokSsh`, адрес — `~/.local/state/remlab/zalivka-host.txt`,
    нет файла — замок на этой машине, как раньше): занят → круг пропущен строкой, ssh не ответил → круг пропущен «недоступен», сеанс оборвался → замок отпущен сам;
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
import re
import selectors
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402
import raspredelenie_okon as R  # noqa: E402

ZAMOK = '~/.local/state/remlab/zalivka.lock'
ZAMOK_HOST = '~/.local/state/remlab/zalivka-host.txt'     # Z180-f3-zamok-c1 (❓50): первая строка — ssh-адрес машины с замком (pakardev); нет файла/пусто — замок на этой машине
ZAMOK_UDAL = '$HOME/.local/state/remlab/zalivka.lock'      # путь замка на той машине (её shell раскрывает $HOME)
LIMITY_KOM = '~/.local/bin/limity-mashin'      # на pakardev; строка на машину (проценты, ОЗУ, окно 5 ч)
OKNO_NE_GOTOVO_RC = (5,)      # Z3913: код ответа окна «не готово к вводу (занято или сжимает контекст)» (obhod_rabochie.ITOG_KOD[5]) — отказ окна, не пула: в «круг без выдач» мерила не идёт
POVTOR_V_KRUGE = 2      # Z2534: сколько раз за круг пересчитать назначение окнам, у которых назначенная Z не взялась (взята другим, лимит проверяющих, запрет пары) — следующая совместимая Z в том же круге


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


def host_zamka():
    """ssh-адрес машины, на которой лежит замок заливки (Z180-f3-zamok-c1, ❓50: замок один — на pakardev). `ZALIVKA_ZAMOK_SSH`, иначе первая строка файла
    `zalivka-host.txt`; пусто/нет файла → '' (замок на этой машине, как было). Откат — `printf '' > ~/.local/state/remlab/zalivka-host.txt`."""
    v = (os.environ.get('ZALIVKA_ZAMOK_SSH') or '').strip()
    if not v:
        try:
            with open(os.path.expanduser(os.environ.get('ZALIVKA_ZAMOK_HOST') or ZAMOK_HOST), encoding='utf-8') as f:
                v = f.read().split('\n')[0].strip()
        except OSError:
            v = ''
    return v


class ZamokSsh:
    """Замок заливки на ДРУГОЙ машине (router → pakardev, ❓50): `ssh host flock -n -E 75 <замок> sh -c 'echo OK; exec cat'` — замок держит удалённый `cat`, пока открыт stdin
    ssh-сеанса, но не дольше `derzhat` (900 с) — `timeout 900 cat`: вышли из `with` / умер наш процесс / оборвалась сеть → stdin закрыт, `cat` и flock отпущены сами (замок не залипает). Тот же файл берёт `zalivka-zamok` у c1 на pakardev.
    Не удалось (ssh не ответил, код не 75 и не 0, плохой адрес) — vzyat=False и `prichina`: круг выдачи пропускается строкой (fail-closed), второй замок не заводим."""
    vzyat = False

    def __init__(self, host, ssh=None, tmo=20, udal=None, derzhat=900):
        self.host = host
        self.derzhat = int(derzhat)      # предел жизни удалённого cat, с: тихий обрыв сети (stdin не закрылся) не держит замок дольше (приёмка a12, r13)
        self.ssh = list(ssh) if ssh else ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8']
        self.tmo = tmo
        self.udal = udal or os.environ.get('ZALIVKA_ZAMOK_UDAL') or ZAMOK_UDAL
        self.p = None
        self.prichina = None

    def __enter__(self):
        self.vzyat = False
        if not re.fullmatch(r'[A-Za-z0-9_.@-]+', self.host or '') or not re.fullmatch(r'[A-Za-z0-9_./$-]+', self.udal):
            self.prichina = f'адрес замка не разобран ({self.host!r}) — файл zalivka-host.txt'
            return self
        cmd = f'mkdir -p "$(dirname {self.udal})" && exec flock -n -E 75 {self.udal} sh -c "echo OK; exec timeout {self.derzhat} cat"'
        try:
            self.p = subprocess.Popen([*self.ssh, self.host, cmd], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        except OSError as e:
            self.prichina = f'ssh не запустился ({e})'
            return self
        # select.select() не принимает дескриптор >= 1024 (FD_SETSIZE): в воркере pytest-xdist с поднятым ulimit -n номер канала бывает больше (Z1998) —
        # DefaultSelector (epoll/poll) предела номера не имеет; ожидание и таймаут те же
        with selectors.DefaultSelector() as sel:
            sel.register(self.p.stdout, selectors.EVENT_READ)
            r = sel.select(self.tmo)
        line = self.p.stdout.readline().strip() if r else None
        if line == 'OK':
            self.vzyat = True
            return self
        if line is None:                       # молчит дольше tmo — не ждём
            self._otpustit()
            self.prichina = f'{self.host}: нет ответа за {self.tmo} с'
            return self
        try:
            rc = self.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._otpustit()
            self.prichina = f'{self.host}: ssh завис'
            return self
        if rc != 75:                            # 75 — замок занят (штатно, prichina пусто)
            err = (self.p.stderr.read() or '').strip().split('\n')[0][:120]
            self.prichina = f'{self.host}: ssh/flock код {rc}' + (f' ({err})' if err else '')
        self.p = None
        return self

    def _otpustit(self):
        p, self.p = self.p, None
        if p is None:
            return
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()

    def __exit__(self, *a):
        self._otpustit()
        self.vzyat = False
        return False


def zamok_kruga():
    """Замок круга выдачи: удалённый (host_zamka()), если задан, иначе локальный (как раньше)."""
    h = host_zamka()
    return ZamokSsh(h) if h else Zamok()


def otkrytye(c, pvkl=None, teper=None, zhivye=None):
    """Открытые задачи очереди как словари (для raspredelit): готовые, возвращённые, взятые.
    Z180-ochered-s11: там, где включена приёмка (priemka-napr) и в базе есть таблица проверок s5, ГОТОВЫЕ s3-задачи «<Z>-priemka» из пула уходят, а их место занимают СДАЧИ на проверку
    (строка s5 в словаре: приёмка получит окно через vzyat_priemku, не через vzyat_z) — одна версия сдачи ровно одному проверяющему; идущие проверки s5 числятся «взятыми» проверяющим
    (окно занято, направление считает его). Взятые s3-приёмки остаются как были. Нет таблицы / приёмка не включена — как раньше (только s3)."""
    import ochered_rabochih as Q
    import priemka_zadachami as PZ
    rows = [dict(r) for r in c.execute("SELECT * FROM zadachi WHERE sost IN ('gotova','vozvrashchena','vzyata') ORDER BY id")]
    for r in rows:      # Z180-ochered-s3: приёмка задачи не уходит окну, которое её сдало
        r['ne_okno'] = Q_avtor(c, r['z'], teper)
        ad =Q.adresat_zadachi(r.get('tekst')) if r['sost'] != 'vzyata' else None      # Z180-ochered-s25: «для aN» — отдаётся только окну aN (пока адрес действует)
        r['tolko_okno'] = ad if ad and not Q._adres_snyat(c, r['z'], ad) else None
        r['vmesto'] = None
        if r['tolko_okno'] and Q.zadacha_priemki(c, r['z']) and (Q.adresat_zanyat(c, r['tolko_okno']) or (zhivye is not None and r['tolko_okno'] not in zhivye)):
            r['vmesto'], r['tolko_okno'] = r['tolko_okno'], None      # Z180-ochered-s31: приёмка «для aN», aN занят/не жив/не свободен — любому не автору, в ХОД «вместо aN»
        if r['sost'] == 'vozvrashchena' and not r['tolko_okno']:      # Z180-ochered-s32: возвращённую сперва автору (расчёт отдаёт её только ему, пока не истёк срок)
            r['tolko_okno'] = Q.vozvrat_chuzhomu(c, r, '-', teper)
    zh = None if zhivye is None else {Q.kto_norm(x) for x in zhivye}
    for r in rows:      # Z180-ochered-s54: R пула — ТО ЖЕ правило «можно выдать», что у наполнителя (Q.prichina_nedostupna): помечаем, расчёт порога считает только не помеченные
        r['nedostupna'] = Q.prichina_nedostupna(c, r, teper, zh) if r['sost'] != 'vzyata' else None
    rows = [r for r in rows if r['sost'] == 'vzyata' or not Q.zhdet_srok(c, r, teper)]      # Z180-ochered-s29: готовая с внешним сроком в будущем — не в расчёт (ни выдача, ни «нужно окно»)
    pvkl = PZ.vkl_priemki() if pvkl is None else pvkl
    if not pvkl or not Q._tablica_est(c):
        return rows
    vkl = lambda n: PZ._vklyucheno(pvkl, n)      # noqa: E731
    rows = [r for r in rows if not (r['sost'] != 'vzyata' and vkl(r['napr']) and Q.eto_priemka(c, r['z']))]
    for x in Q.priemka_ochered(c, tolko_zanyatye=True):
        if not vkl(x['napr']):
            continue
        ev = c.execute("SELECT kto FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (x['z'],)).fetchone()
        ne = set(x.get('ispolniteli') or ()) | ({Q.kto_norm(ev['kto'])} if ev and ev['kto'] else set())      # Z2534: как у vzyat_priemku — ВСЕ, кто брал задачу, а не только последний сдавший
        rows.append(dict(id=10 ** 9 + int(x['versiya']), z=x['z'] + '-priemka', napr=x['napr'], prioritet=x['prioritet'], sost='vzyata' if x['proveryayushchij'] else 'gotova', ispolnitel=x['proveryayushchij'] or '',
                         sozd_t=x['sdana_t'], tekst='', ne_okno=odno_ili_mnozhestvo(ne | Q.okna_ne_vydavat_s5(c, x, teper)), s5=x, nedostupna='приёмка'))
    return rows


def tekst_priemki(s, x, teper):
    """Строка окну: проверить СДАЧУ x (s5). Первая часть — как требует бриф рабочему («[рабочий W машина] <Z>-priemka · …»); вердикт — не sdat, а priemka-verdikt (14 пунктов, SHA)."""
    kto = O.korotkoe(s['okno'])
    minut = max(0, int((teper - int(x['sdana_t'] or teper)) // 60))
    ochered = 'ssh -o BatchMode=yes common@192.168.0.195 /home/common/.local/bin/ochered-rabochih'
    return (f'[рабочий {kto} {s["mashina"]}] {x["z"]}-priemka · [приёмка] {x["z"]} (направление {x["napr"]}, сдана {minut} мин назад): проверить по .claude/rules/review-checklist.md — SHA и отчёт в сдаче '
            f'({ochered} spisok), проверки на итоговом дереве, живое смотреть самой · выдано обходом из очереди приёмки (vzyat-priemku). '
            f'Признак работы: {ochered} priemka-priznak --kto {kto} (без признаков 15 мин — проверка уйдёт другому окну). '
            f'Вердикт: {ochered} priemka-verdikt {x["z"]} --kto {kto} --itog PASS|CHANGES --sha <проверенный SHA> --punkty "1=ok;2=ok;…;14=ok" [--prichina "что именно"] (пункт без применения — N/A: причина). '
            f'prinyat/vernut делает ведущий направления, ты — только вердикт; свою сдачу не проверяешь. Строка в ХОД «ВЗЯЛ {kto} {x["z"]}-priemka …».')


def Q_avtor(c, z, teper=None):
    import ochered_rabochih as Q
    s = set(Q.avtory_priemki(c, z)) | Q.proverivshie_okna(c, z, teper)      # Z180-ochered-s38: авторы по имени и названной в тексте Z; один — строкой, как прежде (vybrat понимает оба); Z2715 — и пары после вердикта/освобождения/карантина
    return odno_ili_mnozhestvo(s)


def odno_ili_mnozhestvo(s):
    """Z2715: окна, которым задачу нельзя: одно — строкой (как прежде), несколько — множеством, нет — None (raspredelenie_okon.vybrat понимает оба)."""
    return next(iter(s)) if len(s) == 1 else (s or None)


def resursy_mashin(zapusk_vyvod):
    """→ {машина: ресурсы} из `limity-mashin` на pakardev; не ответил/не разобрал — {} (пул не включается, выдача прежняя)."""
    try:
        rc, out = zapusk_vyvod('pakardev', LIMITY_KOM, '')
    except Exception:      # noqa: BLE001
        return {}
    return R.razobrat_limity(out) if rc == 0 else {}


def okna_pula(stroki, ved, hod, hod_tekst, sost, teper, c, Q, propusk, konf, mesto_gb=None, karta=None):
    """Строки окон для расчёта (Z180-ochered-s21: те же причины, что у vydacha_kruga, — O.vydacha_prichina): простой ≥ порога, занятость по SQLite, «ЖДУ … до» в ХОД; направление — okna.yaml (главнее всего),
    иначе только надёжное (шапка в панели или своя история окна); слабый/спорный адрес — не выдаём. Окно, не ставшее кандидатом, получает причину — молча не пропадает. → (строки, [(окно, текст строки с причиной)])."""
    gody, otsev = [], []
    okna_ved = {(m, ok) for m, ok in ved.values()}
    karta_f = O.okna_yaml() if karta is None else karta
    karta_d = karta_f or {}
    nomera = {str(x) for x in ved}
    try:      # Z180-ochered-s45: порог простоя ОДИН — тот же, что у расчёта (запас готовых → prostoj_min_pri_zapase, иначе prostoj_min); очередь не прочиталась — прежние 10
        zh_ = {Q.kto_norm(O.korotkoe(s['okno'])) for s in stroki if s.get('vid') != 'zakryt'}      # Z180-ochered-s54: живые окна — адресат вне их = недоступен (общее правило R)
        porog = R.porog_prostoya(stroki, otkrytye(c, teper=int(teper), zhivye=zh_), ved, konf, propusk)
    except Exception:      # noqa: BLE001
        porog = O.VYDACHA_MIN
    for s in stroki:
        nm = f'{s["mashina"]} {s["okno"]}'
        pr, blok = O.vydacha_prichina(s, okna_ved, hod_tekst, sost, teper, propusk, Q, c, mesto_gb, karta_d, porog=porog, vpered=konf.get('krug_vpered_min', 0))
        if pr:
            otsev.append((nm, 'не выдаю: ' + pr + (' · блокирует ' + ', '.join(blok) if blok else '')))
            continue
        kto = O.korotkoe(s['okno'])
        nk = (karta_d.get((s['mashina'], kto)) or {}).get('napr') or ''
        if nk in nomera:
            gody.append(dict(s, napravlenie=nk))
            continue
        napr, src, pochemu = O.napravlenie_vydachi(s, ved, hod, hod_tekst, kto, c, teper, Q)
        if napr is None or src not in ('sil', 'история'):      # шапка в панели или собственная история окна; слабый/спорный адрес — как в прежней выдаче, не выдаём
            otsev.append((nm, f'не выдаю: направление окна не определено надёжно ({src}: {pochemu}); окна нет в okna.yaml'))
            continue
        gody.append(dict(s, napravlenie=str(napr)))
    return gody, otsev


def _ozhidayut_figmu(s, figma_zhdut):
    """Z2414 (CR c7): хвост причины для окна БЕЗ Фигмы — готовые «НУЖНА ФИГМА»-задачи ему не отданы: «нужна Фигма (окну router/common нельзя): Z1, Z2». Окну с Фигмой — пусто."""
    if not figma_zhdut or R.okno_figma(O.korotkoe(s['okno'])):
        return ''
    return ' · ' + R.FIGMA_PRICHINA + ': ' + ', '.join(figma_zhdut[:4]) + (' …' if len(figma_zhdut) > 4 else '')


def _ozhidayut_adresata(Q, s, adr_zhdut):
    """Z180-ochered-s25: хвост причины для окна без назначения — готовые задачи «для aN» чужому окну не отданы, ждут адресата: «для a14, ждёт адресата: Z1, Z2»."""
    kto = Q.kto_norm(O.korotkoe(s['okno']))
    chuzhie = [(z, a) for z, a in adr_zhdut if Q.kto_norm(a) != kto]
    if not chuzhie:
        return ''
    return ' · ' + '; '.join(f'для {a}, ждёт адресата: {z}' for z, a in chuzhie[:4]) + (' …' if len(chuzhie) > 4 else '')


def _ozhidayut_srok(Q, s, srok_zhdut):
    """Z180-ochered-s29: хвост причины для окна без назначения — готовые задачи его направления с внешним сроком в будущем: «ждёт срок 05:15: Z1; ждёт срок 05:20: Z2»."""
    svoi = [(z, sr) for z, n, sr in srok_zhdut if str(n) == str(s.get('napravlenie') or '')]
    if not svoi:
        return ''
    return ' · ' + '; '.join(f'{Q.ozhidanie_tekst(sr)}: {z}' for z, sr in svoi[:4]) + (' …' if len(svoi) > 4 else '')


def vydacha_pula(stroki, ved, hod, hod_tekst, zapusk, sost, teper, propusk=(), suho=False, vkl=None, Q=None, c=None, konf=None, resursy=None, zamok=None, mesto_gb=None, karta=None, svodka=None):
    """Один круг выдачи по пулу. → [dict(okno, napr, z, itog, hod, pusta)] как у vydacha_kruga, или None — пул не включён/нет данных: вызывающий выдаёт по-старому.
    Окно получает ровно ту Z, которую назначил расчёт; несколько окон за круг — по очереди назначений.
    Z180-ochered-s23: svodka — словарь, который круг заполняет для мерила (pul_merilo): kandidatov (окон в расчёте), gotovyh (готовых задач), nazn (назначений расчёта), vkl (выдача направлений
    включена и круг не сухой — выдача по-настоящему идёт); строки назначений помечены nazn=True."""
    svodka = {} if svodka is None else svodka
    svodka.update(kandidatov=0, gotovyh=0, nazn=0, vkl=False)
    if Q is None or c is None or not R.pul_vkluchen():
        return None
    if konf is None or not resursy:
        return None
    if not hod_tekst:      # ХОД не прочитан — не трогаем, но каждое окно — строка с причиной
        return [dict(okno=f'{s["mashina"]} {s["okno"]}', napr=s.get('napravlenie') or '?', z=None, itog='не выдаю: ХОД не прочитан (пусто) — выдачу не веду', hod=None, pusta=False, molch=True) for s in stroki]
    razresheno = vkl if vkl is not None else O.vydacha_vkl()
    zam = zamok if zamok is not None else (BezZamka() if suho else zamok_kruga())
    with zam as zm:
        if not zm.vzyat:
            pr = getattr(zm, 'prichina', None)      # замок на другой машине не взялся не потому, что занят (ssh/flock) — причина строкой
            kto = f'замок заливки недоступен ({pr})' if pr else 'замок заливки занят (zalivka.lock)'
            return [dict(okno='пул окон', napr='?', z=None, itog=f'{kto} — круг выдачи пропущен', hod=None, pusta=False)] + \
                [dict(okno=f'{s["mashina"]} {s["okno"]}', napr=s.get('napravlenie') or '?', z=None, itog=f'не выдаю: {kto} — круг пропущен', hod=None, pusta=False, molch=True) for s in stroki]
        if not suho:
            try:      # Z3560: карточки «<Z>-priemka[N]» сдач, чью проверку уже взяли/закрыли старым путём, — снять до расчёта (готовые) или закрыть (выданные тому же окну)
                Q.snyat_karty_starogo_puti(c, int(teper))
            except Exception:      # noqa: BLE001 — очистка не должна ронять круг
                pass
        gody, otsev_ad = okna_pula(stroki, ved, hod, hod_tekst, sost, teper, c, Q, propusk, konf, mesto_gb=mesto_gb, karta=karta)
        by_okno = {f'{s["mashina"]} {s["okno"]}': s for s in gody}
        zhivye_kruga = {Q.kto_norm(O.korotkoe(s['okno'])) for s in gody}      # s31: «жив и свободен» = окно в списке кандидатов круга
        sama_okno = {}      # Z3365: {(окно, Z): минут назад} — Z, которую окно само освободило < osvob_zapret_min мин назад: другому окну (причина — в строках журнала круга)
        isklyucheno = set()      # Z2534: пары (окно, Z), не удавшиеся В ЭТОМ КРУГЕ (взята другим, лимит проверяющих…): расчёт повторяется без них — окно получает следующую совместимую Z в том же круге

        def raschet(kand):
            """Z2534: один расчёт по свежему состоянию очереди для окон kand → (zad, vmesto_z, s5_po_imeni, plan). Допуск окна к задаче — единая Q.dopusk_okna (та же, что у vzyat/vzyat_z/vzyat_priemku)."""
            zad_ = otkrytye(c, teper=int(teper), zhivye=zhivye_kruga)
            vmesto_ = {r['z']: r['vmesto'] for r in zad_ if r.get('vmesto')}
            s5_ = {r['z']: r['s5'] for r in zad_ if r.get('s5') and r['sost'] == 'gotova'}      # Z180-ochered-s11: назначенная «<Z>-priemka» из этого словаря — сдача s5, берётся vzyat_priemku
            Q.pometit_figma(c, zad_)      # Z2414: «нужна Фигма» / «для c5|c6» / приёмка такой основы — круг выдачи отдаёт только окнам с Фигмой (pakardev, c5, c6; логика — raspredelenie_okon.razreshennye_okna)
            kesh = {}

            def dopusk(zz, kto_, naznacheno=()):
                return Q.dopusk_okna(c, zz, kto_, dict(teper=int(teper), rezhim='pul', naznacheno=naznacheno, isklyucheno=isklyucheno, kesh=kesh, predel=True, osvob_min=konf.get('osvob_zapret_min'), prichiny=sama_okno))      # Z3913: предел взятых s17 — отсев в расчёте (тот же счёт, что в отказе «у окна уже N взятых» у vzyat_z); Z3365: срок запрета своей освобождённой — из конфига, причины — в строки круга
            return zad_, vmesto_, s5_, R.raspredelit(zad_, kand, ved, resursy, konf, propusk=propusk, dopusk=dopusk)
        zad, vmesto_z, s5_po_imeni, plan = raschet(gody)
        svodka.update(kandidatov=len(gody), gotovyh=sum(1 for r in zad if r['sost'] in R.GOTOVYE), nazn=len(plan['naznacheniya']),
                      vkl=bool(razresheno) and not suho)
        rows = []
        def obrabotat(a, vmesto_z, s5_po_imeni):
            """Z2534: одно назначение расчёта → строка в rows и закрепление задачи/проверки. → True, если не удалось не по вине окна (запрет пары, взята другим, лимит проверяющих, отказ допуска) — окну можно дать следующую Z в этом же круге;
            False — выдано, сухо, недоставка в окно (_otpravit: занятый интерфейс — без повтора в круге) или окно занято (UzheVzyataError)."""
            s = by_okno[a['okno']]
            par = (R.kto_norm(s['okno']), a['z'])      # пара для isklyucheno (так же, как dopusk видит окно: R.svobodnye берёт kto_norm(s['okno']))
            kto = O.korotkoe(s['okno'])
            napr = a['napr']
            row = dict(okno=a['okno'], napr=napr, z=a['z'], z_nazn=a['z'], itog='', hod=None, pusta=False, nazn=True)      # Z180-ochered-s33: z_nazn — назначенная Z; z потом обнуляется при отказе, а журналу нужна задача отказа
            rows.append(row)
            if a['z'] in zapret_pary_okna(sost, s, teper, c):      # Z180-ochered-s21: недоставка < 15 мин назад — эту пару не повторяем (Z3953: кроме новой попытки после vernut)
                row['itog'] = f'не выдаю: пара окно+{a["z"]} в запрете {O.PARA_ZAPRET_MIN} мин (недоставка)'
                row['z'] = None
                row['molch'] = True
                isklyucheno.add(par)
                return True
            vkl_n = bool(razresheno) and not suho and ('all' in razresheno or napr in razresheno)
            if not vkl_n:
                row['itog'] = f'сухо: выдал бы {a["z"]} (пул: {a["istochnik"]}, круг {a["raund"]})' + ('' if suho or razresheno else ' — выдача направлений не включена (vydacha-napr)') + ('' if suho or not razresheno or napr in razresheno or 'all' in razresheno else f' — направление {napr} не включено')
                return False
            x5 = s5_po_imeni.get(a['z'])
            if x5 is not None:      # сдача на проверку (s5): закрепляем проверяющего vzyat_priemku, а не задачу «Z-priemka» (s3)
                try:
                    got = Q.vzyat_priemku(c, kto, z=x5['z'], teper=int(teper))
                except Q.OcheredError as e:
                    row['itog'] = f'не выдана: {e}'
                    row['z'] = None
                    if okno_ne_svobodno(Q, e):
                        row['okno_ne_gotovo'] = 'okno'      # Z3953: окно занято/в паузе — нет свободного окна, а не сбой пула
                    if isinstance(e, Q.UzheVzyataError):
                        sost[f'vzy {s["mashina"]} {s["okno"]}'] = teper
                        return False
                    isklyucheno.add(par)
                    return True
                if not got:
                    row['itog'] = f'{a["z"]} уже не доступна для проверки (взята другим, лимит проверяющих или своя сдача) — пропущено'
                    row['z'] = None
                    isklyucheno.add(par)
                    return True
                zp = dict(z=a['z'], napr=napr, tekst='')
                _otpravit(s, zp, kto, napr, zapusk, sost, teper, Q, c, row, tekst=tekst_priemki(s, got, teper),
                          otpustit=lambda prich, _z=got['z'], _k=kto: Q.priemka_otpustit(c, _z, _k, prich, teper=int(teper)))
                if row.get('hod'):      # Z180-ochered-s35: проверка дошла до окна (строка «выдана» пишется) — старая s3-приёмка этой сдачи закрывается; сбой закрытия выдачу не рушит
                    try:
                        import priemka_zadachami as PZ
                        row['s3_snyato'] = PZ.zakryt_s3_pri_s5(c, Q, got['z'], kto, teper)
                    except Exception as e:      # noqa: BLE001
                        row['s3_oshibka'] = f'{type(e).__name__}: {e}'[:200]
                return False
            try:
                z = Q.vzyat_z(c, kto, a['z'], teper=int(teper), metka=Q.METKA_VYDACHA, vmesto=vmesto_z.get(a['z']), kopii=True)
            except Q.OcheredError as e:
                row['itog'] = f'не выдана: {e}'
                row['z'] = None
                if isinstance(e, Q.PredelVzyatyhError):
                    row['okno_ne_gotovo'] = 'predel'      # Z3913: состояние окна (взятых ≥ предела, гонка между расчётом и vzyat_z), не сбой пула; проверка приёмки предел не считает (_predel_vzyatyh)
                elif okno_ne_svobodno(Q, e):
                    row['okno_ne_gotovo'] = 'okno'      # Z3953: окно само заняло активную задачу / пауза окна / окно в пропуске — нет свободного окна = ожидание, круг без выдач не считается
                if isinstance(e, Q.UzheVzyataError):
                    sost[f'vzy {s["mashina"]} {s["okno"]}'] = teper
                    return False
                isklyucheno.add(par)
                return True
            if not z:
                row['itog'] = f'{a["z"]} уже не готова (взята другим) — пропущено'
                row['z'] = None
                isklyucheno.add(par)
                return True
            _otpravit(s, z, kto, napr, zapusk, sost, teper, Q, c, row)
            if vmesto_z.get(a['z']) and row.get('hod'):
                row['hod'] += f' · вместо {vmesto_z[a["z"]]}'      # Z180-ochered-s31
            return False
        naznacheniya = plan['naznacheniya']
        for _krug in range(POVTOR_V_KRUGE + 1):
            povtor = [by_okno[a['okno']] for a in naznacheniya if obrabotat(a, vmesto_z, s5_po_imeni)]
            if not povtor or _krug >= POVTOR_V_KRUGE:
                break
            zad, vmesto_z, s5_po_imeni, plan2 = raschet(povtor)      # свежая очередь: задача, которую взяли другие, в расчёт уже не входит; пары из isklyucheno — тоже
            naznacheniya = plan2['naznacheniya']
            svodka['nazn'] += len(naznacheniya)
            if not naznacheniya:
                break
        gotovye_z = {r['z'] for r in zad if r['sost'] in R.GOTOVYE}
        for (kto_s, z_s), nazad in sorted(sama_okno.items()):      # Z3365: окно-кандидат круга и Z, которую оно само освободило: строка с причиной (один раз), задача остаётся готовой — её возьмёт другое окно
            s_ = next((s for s in gody if R.kto_norm(s['okno']) == kto_s), None)
            if s_ is not None and z_s in gotovye_z:
                rows.append(dict(okno=f'{s_["mashina"]} {s_["okno"]}', napr=s_.get('napravlenie') or '?', z=None, itog=f'не выдаю: {z_s} освобождена этим окном {nazad} мин назад — другому окну', hod=None, pusta=False, molch=True))
        for nm, pr in plan['otsev']:
            rows.append(dict(okno=nm, napr='?', z=None, itog=f'вне пула: {pr}', hod=None, pusta=False, molch=True))
        for nm, pr in otsev_ad:
            rows.append(dict(okno=nm, napr='?', z=None, itog=pr, hod=None, pusta=False, molch=True))
        videli = {r['okno'] for r in rows}
        srok_zhdut = Q.zadachi_zhdut_srok(c, int(teper))      # Z180-ochered-s29
        adr_zhdut = sorted({(r['z'], r['tolko_okno']) for r in zad if r['sost'] in R.GOTOVYE and r.get('tolko_okno')})      # Z180-ochered-s25: готовые «для aN», ждущие адресата
        figma_zhdut = sorted(r['z'] for r in zad if r['sost'] in R.GOTOVYE and r.get('figma'))      # Z2414: готовые «нужна Фигма» — окну без Фигмы в причину отсева
        for s in stroki:      # Z180-ochered-s21: каждому окну — строка; кандидат, которому расчёт ничего не назначил и причины не дал, — тоже
            nm = f'{s["mashina"]} {s["okno"]}'
            if nm not in videli:
                videli.add(nm)
                rows.append(dict(okno=nm, napr=s.get('napravlenie') or '?', z=None, itog='не выдаю: пул не назначил задачу (нет подходящей готовой работы или не хватает ресурсов машины)' + _ozhidayut_adresata(Q, s, adr_zhdut) + _ozhidayut_figmu(s, figma_zhdut) + _ozhidayut_srok(Q, s, srok_zhdut), hod=None, pusta=False, molch=True))
        for n, k in plan['prosba']:
            rows.append(dict(okno='пул окон', napr=n, z=None, itog=f'нужно новое окно: направление {n} · {k} (код окон не запускает)', hod=None, pusta=False))
        if plan.get('zhdet_limit'):      # Z4324: окна были, отсеял только предел проверяющих — просьбу нового окна не пишем, пишем «ждёт: лимит проверяющих A/L»
            akt, lim = Q.priemka_aktivno_limit(c)
            for n in plan['zhdet_limit']:
                rows.append(dict(okno='пул окон', napr=n, z=None, itog=f'ждёт: лимит проверяющих {akt}/{lim} · направление {n}', hod=None, pusta=False))
        return rows


def okno_ne_svobodno(Q, e):
    """Z3953: отказ очереди — состояние ОКНА, а не сбой пула: у окна уже взята активная (в т.ч. предел взятых, гонка между расчётом и vzyat_z), пауза окна (петля) или окно в пропуске.
    Нет свободных окон — ожидание: назначение с таким отказом в «круг без выдач» мерила не идёт (см. pul_merilo.zapis_kruga, поле nevina), пул не выключается."""
    return isinstance(e, (Q.UzheVzyataError, Q.PetlyaError, Q.PropuskError))


def zapret_pary_okna(sost, s, teper, c=None):
    """Z окна, у которых недавно не дошла выдача (O.zapret_pary). Z3953: если после недоставки задачу вернули приёмщиком (vernut) — это НОВАЯ попытка, запрет прошлой на неё не действует
    (c — очередь; без неё, как раньше, запрет по времени)."""
    bany = O.zapret_pary(sost, s['mashina'], s['okno'], teper)
    if c is None or not bany:
        return bany
    pref = f'par {s["mashina"]} {s["okno"]} '
    try:
        novye = {z for z in bany if c.execute("SELECT 1 FROM sobytiya WHERE z=? AND dejstvie='vozvrashchena' AND t>=?", (z, int(float(sost.get(pref + z) or 0)))).fetchone()}
    except Exception:      # noqa: BLE001 — очередь не прочиталась: запрет остаётся (безопаснее не выдавать)
        return bany
    for z in novye:
        sost.pop(pref + z, None)
    return bany - novye


def _otpravit(s, z, kto, napr, zapusk, sost, teper, Q, c, row, tekst=None, otpustit=None):
    """Строка в окно и разбор ответа — как в прежней выдаче: оборвало исключением → задача обратно; таймаут → остаётся за окном; не дошло → обратно в готовые.
    s11: tekst — готовая строка (проверка s5 вместо «sdat»), otpustit(причина) — вернуть проверку (вместо osvobodit задачи)."""
    k = f'vyd {s["mashina"]} {s["okno"]}'
    vernut = otpustit or (lambda prich: Q.osvobodit(c, z['z'], 'obhod', prich, teper=int(teper)))
    try:
        rc = zapusk(s['mashina'], O.komanda_pinka(s['okno'], tekst or O.tekst_vydachi(s, z)), '')
    except BaseException:
        try:
            vernut('выдача по пулу оборвалась исключением')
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
        row['hod'] = f'ВЫДАЧА {kto}: {z["z"]} (из пула окон, направление {napr}, обход) — {" ".join(str(z.get("tekst") or "").split())[:140]}' + (f' · {z["kopii_stroka"]}' if z.get('kopii_stroka') else '')      # Z4368
    else:
        if rc in OKNO_NE_GOTOVO_RC:
            row['okno_ne_gotovo'] = 'ne_gotovo_k_vvodu'      # Z3913: окно не приняло ввод — не «круг без выдач» для мерила
        try:
            vernut(f'выдача по пулу не дошла: {O.ITOG_KOD.get(rc, f"код {rc}")}')
        except Q.OcheredError as e:
            row['itog'] = f'не дошла и не освобождена: {e}'
            return
        sost[f'par {s["mashina"]} {s["okno"]} {z["z"]}'] = teper      # Z180-ochered-s21: пара окно+Z — в запрет на 15 мин
        row['itog'] = f'не дошла: {O.ITOG_KOD.get(rc, f"код {rc}")} — задача снова готова (пара окно+{z["z"]} в запрете {O.PARA_ZAPRET_MIN} мин)'


def vydacha_pula_obhoda(stroki, ved, hod, hod_tekst, zapusk, zapusk_vyvod, sost, teper, propusk=(), suho=False, mesto_gb=None):
    """Обёртка для vydacha_obhoda: подтягивает очередь, конфиг пула и ресурсы машин. → (строки | None, ошибка | None); None — пул не включён/нет данных, выдавать по-старому."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna() or not R.pul_vkluchen():
            return None, None
        konf, _pochemu = R.chitat_konfig()
        resursy = resursy_mashin(zapusk_vyvod) if zapusk_vyvod else {}
        c = Q.otkryt_chtenie() if suho else Q.otkryt()
        svodka = {}
        rows = vydacha_pula(stroki, ved, hod, hod_tekst, zapusk, sost, teper, propusk=propusk, suho=suho, Q=Q, c=c, konf=konf, resursy=resursy, mesto_gb=mesto_gb, svodka=svodka)
        if rows is not None:
            rows += merilo_kruga(rows, stroki, ved, svodka, c, teper, suho)
        return rows, None
    except Exception as e:      # noqa: BLE001
        return None, f'пул: {type(e).__name__}: {e}'[:200]


def merilo_kruga(rows, stroki, ved, svodka, c, teper, suho):
    """Z180-ochered-s23 (Astra п.5): мерило пула — после каждого круга запись в журнал, строка «мерило» за 30 мин / 6 кругов и ОТКАТ (pul_merilo): при первом дубле, назначении ведущему, второй активной,
    петле, двух кругах подряд без выдач при свободных окнах и задачах пул выключается сам (`off` в vydacha-pul.txt; журнал и закрепления SQLite остаются). Сбой мерила круг не роняет — строка с причиной."""
    try:
        import pul_merilo as PM
        return PM.krug(rows, stroki, ved, svodka, c, teper, suho)
    except Exception as e:      # noqa: BLE001
        return [dict(okno='пул: мерило', napr='?', z=None, itog=f'мерило не посчитано: {type(e).__name__}: {e}'[:200], hod=None, pusta=False)]
