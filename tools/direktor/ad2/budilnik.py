#!/usr/bin/env python3
"""AD2 · СТОРОЖ БУДИЛЬНИКА (Z76, план советника «простой и проблемы суток» п. 2; директор 23.12).

ЗАЧЕМ. Сторож рабочих (`rabochie.py storozh`) ходит по таймеру `ad2-storozh.timer` раз в минуту. 22→23.12 таймер не был поставлен совсем (установщик вышел с кодом 1),
и до 06:46 никто не заметил: сторож, который молчит, неотличим от «всё тихо». Этот скрипт — отдельный таймер (`ad2-budilnik.timer`, раз в 2 мин), который смотрит
на САМ сторож и пишет директору, если он не ходит. Он не читает рабочих и не зовёт `rabochie.obhod` — только состояние таймера и след прохода.

ТРЕВОГИ (каждая — одна строка директору в окно по kto.py, как у sbor-storozh; повтор раз в REPEAT_MIN, пока не починено; «починено» — одной строкой):
  net_taymera   — ad2-storozh.timer не найден / не active (не поставлен, остановлен, упал);
  ne_hodil      — последний запуск ad2-storozh.service старше 5 мин или запусков не было вообще;
  ne_pishet     — запускается, но в rabochie.sqlite не появляется новый опрос машин (mashiny.ts) дольше 5 мин (замок занят, исключение до записи, пустая база);
  sboj_prohoda  — последний запуск закончился не успехом (Result ≠ success / код ≠ 0);
  kod_ne_gruzitsya — рабочая копия rabochie.py не импортируется (синтаксис, нет файла): таймер будет падать каждую минуту.
Режим workers_v2 = off (rezhimy.json) — сторож намеренно молчит: тревог нет.
Запуск без отправки: budilnik.py --proba (печатает, что сказал бы; состояние не пишет)."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.realpath(__file__))     # Z140: настоящий каталог выпуска, не указатель current
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
REPO = os.environ.get('REMLAB_REPO') or os.path.expanduser('~/igor/remlab')           # данные (план, память), не код
KOD = os.path.dirname(HERE)                                                           # Z140: код tools/direktor (puls, most_hod, vladelcu…) — из того же выпуска, что этот файл, а не из REPO
PORYADOK_MIN = 5                      # не ходил / не пишет дольше — тревога (директор 23.12)
REPEAT_MIN = 30                       # пока не починено — напоминание раз в 30 мин
TAYMER, SLUZHBA = 'ad2-storozh.timer', 'ad2-storozh.service'
STATE = os.path.expanduser('~/.local/state/remlab/ad2/budilnik.json')
BAZA = os.path.expanduser('~/.local/state/remlab/ad2/ad2.sqlite')
IMENA = dict(net_taymera='таймер сторожа не стоит или не активен', ne_hodil='таймер сторожа не ходил', ne_pishet='сторож ходит, но новых опросов в базе нет',
             sboj_prohoda='последний проход сторожа упал', kod_ne_gruzitsya='код сторожа не загружается')


def pokazat(unit, svojstva, run=subprocess.run):
    """systemctl --user show → dict; нет юнита — LoadState=not-found; нет systemctl — {}."""
    try:
        r = run(['systemctl', '--user', 'show', unit, '--timestamp=unix', '-p', ','.join(svojstva)], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return {}
    return dict(x.split('=', 1) for x in (r.stdout or '').splitlines() if '=' in x)


def vremya(s):
    """«@1766476280» (--timestamp=unix) или «Wed 2026-12-23 07:51:20 UTC» → datetime UTC | None."""
    s = (s or '').strip()
    if not s or s == 'n/a' or s == '0':
        return None
    try:
        if s.startswith('@'):
            return datetime.fromtimestamp(int(s[1:].split('.')[0]), timezone.utc)
        return datetime.strptime(' '.join(s.split()[1:3]), '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
    except (ValueError, IndexError):
        return None


def posledniy_opros(baza_rabochih):
    """Время последнего опроса машин (mashiny.ts), UTC | None. Файл не открылся — None (это тоже «не пишет»)."""
    try:
        c = sqlite3.connect(f'file:{baza_rabochih}?mode=ro', uri=True, timeout=5)
        try:
            t = c.execute('SELECT max(ts) FROM mashiny').fetchone()[0]
        finally:
            c.close()
        d = datetime.fromisoformat(t) if t else None
        return d.astimezone(timezone.utc) if d and d.tzinfo else d.replace(tzinfo=timezone.utc) if d else None
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return None


def sostoyanie(now, run=subprocess.run, baza=BAZA, rezhim=None):
    """→ dict(vid → пояснение) только по тому, что не в порядке. Всё внешнее (systemctl, база, режим, загрузка кода) — подставляемое: тест без боевых файлов."""
    try:
        if rezhim is None:
            import rabochie as R
            rezhim, put = R.rezhim(), R.put(baza)
        else:
            put = os.path.join(os.path.dirname(baza), 'rabochie.sqlite')
    except Exception as e:  # noqa: BLE001 — сломанный import и есть тревога
        return dict(kod_ne_gruzitsya=f'{type(e).__name__}: {e}'[:160])
    if rezhim == 'off':
        return {}
    bad = {}
    t = pokazat(TAYMER, ('LoadState', 'ActiveState', 'UnitFileState'), run)
    if t.get('LoadState', 'not-found') != 'loaded':
        bad['net_taymera'] = 'юнита нет в systemd --user (не установлен: cp в ~/.config/systemd/user/, daemon-reload, enable --now)'
    elif t.get('ActiveState') != 'active':
        bad['net_taymera'] = f"состояние {t.get('ActiveState') or '?'} — таймер {TAYMER} не работает, включает директор"
    s = pokazat(SLUZHBA, ('Result', 'ExecMainStatus', 'ExecMainStartTimestamp'), run)
    nach = vremya(s.get('ExecMainStartTimestamp'))
    if 'net_taymera' not in bad:
        if nach is None:
            bad['ne_hodil'] = 'ни одного запуска'
        elif (now - nach).total_seconds() > PORYADOK_MIN * 60:
            bad['ne_hodil'] = f'последний запуск {int((now - nach).total_seconds() // 60)} мин назад'
    if s.get('Result') not in (None, '', 'success') or s.get('ExecMainStatus') not in (None, '', '0'):
        bad['sboj_prohoda'] = f"Result={s.get('Result')}, код {s.get('ExecMainStatus')} (журнал: journalctl --user -u {SLUZHBA} -n 20)"
    op = posledniy_opros(put)
    if 'net_taymera' not in bad and 'ne_hodil' not in bad:
        if op is None:
            bad['ne_pishet'] = 'в базе рабочих нет ни одного опроса'
        elif (now - op).total_seconds() > PORYADOK_MIN * 60:
            bad['ne_pishet'] = f'последний опрос машин {int((now - op).total_seconds() // 60)} мин назад'
    return bad


def reshit(bad, st, now):
    """Что сказать: [(вид, строка)] — новые и повторы по сроку; [(вид, «починено»)] — тем, кто был и пропал. st меняется (последняя отправка по виду)."""
    ts = now.timestamp()
    out = []
    for vid, pochemu in sorted(bad.items()):
        pos = st.get(vid)
        if pos is None or ts - pos >= REPEAT_MIN * 60:
            out.append((vid, f'❗ {IMENA[vid]}: {pochemu}' + (' · напоминание' if pos is not None else '')))
            st[vid] = ts
    for vid in [v for v in st if v not in bad and v in IMENA]:
        out.append((vid, f'✅ {IMENA[vid]} — исправлено'))
        del st[vid]
    return out


def otpravit(msg, plan=None, run=subprocess.run):
    """Строка в окно директора по kto.py (как у sbor-storozh). → '' — вставлена, иначе причина."""
    sys.path.insert(0, KOD)
    import puls
    return puls.stroka_direktoru(msg, plan or puls.KTO.PLAN, run=run, shapka='')


MOST_MIN = 10                                                                   # мост hod.txt → журнал: не чаще раза в 10 мин (таймер сторожа ходит раз в 2 мин) — директор 24.12
KLYUCH_DIREKTORA = os.environ.get('AD2_KLYUCH_DIREKTORA') or os.path.expanduser('~/.local/state/remlab/direktor.klyuch')
HOD_KORNI = os.path.expanduser('~/remlab-logs')


DOSTAVKA_MIN = 10                                                               # сторож доставки: не чаще раза в 10 мин, СВОЙ отсчёт (не от моста: нет ключа директора/мост упал — сторож всё равно идёт; Z172-n5, шаг 5 плана Astra)
DOSTAVKA_METKA = os.environ.get('AD2_DOSTAVKA_METKA') or os.path.expanduser('~/.local/state/remlab/ad2/dostavka.metka')


def most_hoda(now, klyuch=None, korni=None, d=None):
    """Мост hod.txt (`_most_hoda`) + сторож доставки (`dostavka_prohod`): сторож идёт ВСЕГДА, даже если моста нет (нет ключа директора) или он упал. Только боевой вход (korni=None)."""
    try:
        return _most_hoda(now, klyuch, korni, d)
    finally:
        if korni is None:                                                            # подставные папки тестов — своя копия мира, живой журнал и окно директора не трогаем
            dostavka_prohod(now, otpravit)


def dostavka_prohod(now, otpr, metka=None, **kw):
    """Сторож доставки (Z150-n5) раз в DOSTAVKA_MIN мин по своей метке (файл; время — по `now`). Сбой сторожа наружу не идёт (печать ❗), отсчёт ставится ДО прохода:
    падающий сторож не долбит каждые 2 мин. → число отправленных строк | -1 (рано) | -2 (сбой)."""
    metka = metka or DOSTAVKA_METKA
    try:
        posl = os.path.getmtime(metka)
    except OSError:
        posl = None
    if posl is not None and 0 <= now.timestamp() - posl < DOSTAVKA_MIN * 60:
        return -1
    try:
        os.makedirs(os.path.dirname(metka), exist_ok=True)
        with open(metka, 'w') as f:
            f.write(now.isoformat())
        os.utime(metka, (now.timestamp(), now.timestamp()))
        return dostavka_shag(now, otpr, **kw)
    except Exception as e:  # noqa: BLE001
        print(f'❗ сторож доставки упал: {type(e).__name__}: {e}'[:300], file=sys.stderr)
        return -2


def _most_hoda(now, klyuch=None, korni=None, d=None):
    """Проход моста hod.txt → ХОД/ПРИНЯЛ (tools/direktor/most_hod.py), когда с прошлого прохода прошло MOST_MIN мин. Ключ директора — из файла (не из аргументов).
    → строка итога | '' (рано/нет ключа) ; ошибка наружу не идёт — её видит вызывающий как текст «❗ …»."""
    sys.path.insert(0, KOD)
    import most_hod
    import zhurnal_zadach as ZZ
    d = d or ZZ.DIR
    posl = most_hod.poslednij_progon(d)
    if posl and now - posl < timedelta(minutes=MOST_MIN):
        return ''
    try:
        dt = open(klyuch or KLYUCH_DIREKTORA, encoding='utf-8').read().strip()
    except OSError:
        return ''                                                                    # журнал ещё без ключа директора — моста нет, тревога «не принял» скажет «не проверено»
    if not dt:
        return ''
    itog = most_hod.projti(korni or [HOD_KORNI], dt, d, now)
    return f"мост hod.txt: ХОД {itog['hod']}, ПРИНЯЛ {itog['prinyal']}, повторов {itog['povtor']}, отказов {len(itog['otkazy'])}"


def dostavka_shag(now, otpr, zh=None, **kw):
    """Сторож доставки (tools/direktor/dostavka_storozh.py, Z150-n5): READY без очереди/без main/без стенда → строка директору тем же путём, что другие тревоги.
    Журнал постоянный (файл), повтор той же тревоги — не чаще раза в 3 ч; сбой сторожа не гасит остальное. → число отправленных строк."""
    if KOD not in sys.path:
        sys.path.append(KOD)
    import dostavka_storozh as DS
    zh = zh or DS.Zhurnal()
    stend = kw.pop('stend', None) or DS.stend_tekushchij()                           # версия стенда читается один раз на проход: и для тревог, и для блока сводки
    svodka_put = kw.pop('svodka_put', None)
    n = len(DS.obnovit(zh, now=now, otpr=otpr, stend=stend, **kw))
    try:                                                                           # Z150-n7: «дорога сдач» — блок сводки владельцу (svodka_iz_bazy.stroki_dostavki его читает); сбой блока тревоги не гасит
        import dostavka_svodka as DSV
        DSV.zapisat(zh, now, put=svodka_put, stend=stend, repo=kw.get('repo', DS.REPO))
    except Exception as e:  # noqa: BLE001
        print(f'❗ блок «дорога сдач» не записан: {type(e).__name__}: {e}'[:300], file=sys.stderr)
    return n


def shag_zhurnala(now, run=subprocess.run, otpr=None, shag=None, most=False):
    """Эпизоды журнала задач (epizody.py, режим budilnik_v1: off · ten · vkl): тот же таймер раз в 2 мин, но отдельно от проверки самого сторожа — сбой одного не гасит другого.
    → 0 | 1 (шаг упал или директору не вставлено — повтор через 2 мин возьмёт нескоро доставленное)."""
    if most:                                                   # мост hod.txt — ДО эпизодов: свежие ПРИНЯЛ/ХОД гасят «не принял»/«нет хода» в этом же проходе; сбой моста не гасит шаг
        try:
            itog = most(now)
            if itog and 'отказов 0' not in itog:
                print(itog, file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            print(f'❗ мост hod.txt упал: {type(e).__name__}: {e}'[:300], file=sys.stderr)
    try:
        import epizody
        dop = {}
        if shag is None:                                       # «оплата» — владельцу ботом машины, мимо директора (24.12); подменные шаги тестов этого параметра не знают
            sys.path.insert(0, KOD)                   # отправка вне ad2/ (как puls.py): AD2 по живому пути сам не действует — это проверяет test_ad2_g_otkat
            import vladelcu
            dop['vladelcu'] = lambda mashina, tekst: vladelcu.soobshchit(mashina, tekst, run=run)
        r = (shag or epizody.shag_zhivoj)(now, otpravit=otpr or (lambda m: otpravit(m, run=run)), run=run,
                                          vhod_chitat=lambda: epizody.vhod_chitat_zhivoj(None, now, run), ten_log=epizody.ten_put(), **dop)
    except Exception as e:  # noqa: BLE001 — журнал не готов/сломан: сторож сторожа всё равно работает
        print(f'❗ шаг журнала задач упал: {type(e).__name__}: {e}'[:300], file=sys.stderr)
        return 1
    if r.get('stroka'):
        print(r['stroka'] if r.get('rezhim') == 'vkl' else '[тень] ' + r['stroka'])
    return 1 if r.get('nedostavleno') else 0


def main(argv=None, now=None, run=subprocess.run, otpr=None, state=STATE, zhurnal_shag=None, **kw):
    ap = argparse.ArgumentParser(description='сторож будильника AD2')
    ap.add_argument('--proba', action='store_true')
    a = ap.parse_args(argv)
    now = now or datetime.now(timezone.utc)
    try:
        st = json.load(open(state))
    except (OSError, ValueError):
        st = {}
    bad = sostoyanie(now, run=run, **kw)
    chto = reshit(bad, st, now)
    kod = 0
    if not a.proba and zhurnal_shag:                       # эпизоды журнала задач — только когда вызвано боем (True) или подставлено тестом; иначе проверка сторожа сама по себе
        kod |= shag_zhurnala(now, run, otpr, None if zhurnal_shag is True else zhurnal_shag, most=most_hoda if zhurnal_shag is True else False)       # мост hod.txt — только боевой вход (`__main__`), тесты с подставным шагом живых папок не трогают
    if chto:
        msg = '[сторож будильника → директор] ' + time.strftime('%H:%M', now.timetuple()) + ' UTC · ' + ' | '.join(x for _, x in chto)
        print(msg)
        if not a.proba:
            prichina = (otpr or otpravit)(msg)
            if prichina:
                print(f'❗ директору не вставлено: {prichina}', file=sys.stderr)
                for vid, _ in chto:
                    st.pop(vid, None)                 # не дошло — в следующий раз скажем снова, не ждём REPEAT_MIN
                kod = 1
    if not a.proba:
        os.makedirs(os.path.dirname(state), exist_ok=True)
        json.dump(st, open(state + '.tmp', 'w'))
        os.replace(state + '.tmp', state)
    return kod


if __name__ == '__main__':
    try:                                                    # Z140: отпечаток выпуска, на котором идёт будильник (сверка ad2-version-check); не записался — будильник работает, пропажу увидит сверка
        import otpechatok
        otpechatok.zapisat('budilnik')
    except Exception as e:  # noqa: BLE001
        print(f'otpechatok: {type(e).__name__}: {e}'[:200], file=sys.stderr)
    sys.exit(main(zhurnal_shag=True))
