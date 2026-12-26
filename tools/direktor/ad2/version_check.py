#!/usr/bin/env python3
"""AD2 · ad2-version-check (Z140, план Astra 26.12 (е)): раз в минуту — эталон выпуска = сводка = сторож = будильник.

Сравниваются ОТПЕЧАТКИ РАБОТАЮЩИХ процессов (otpechatok.py), а не git HEAD каталога: процесс, запущенный вчера из старого кода, HEAD не выдаст.
Эталон — выпуск, на который указывает current (vypusk.py); его файлы заново считаются по манифесту каждую минуту (подмена файла после сборки = тревога).
По каждому компоненту (svodka · storozh · budilnik):
  🔴 нет отпечатка · запуск не из выпуска (основная копия, чужой каталог) · файлы выпуска изменены · отпечаток просрочен (сводка — 90 мин, сторож — 5, будильник — 7;
     env AD2_SROK_<КОМПОНЕНТ>_MIN) · другой выпуск, чем эталон, и процесс ещё жив, либо время на перезапуск после переключения вышло
  ⏳ после `vypusk.sh pereklyuchit` компоненту даётся один его период (сторожу минута, обходу до полутора часов), чтобы взять новый код сам — это не тревога
Красное → (1) строка в storozh.jsonl — тот же поток, что эпизоды сторожа: директору она уходит эпизодом `storozh` вместе с прочими (новая сразу, повтор раз в 15 мин, пока красно);
(2) красная строка в сводке (vosstanovlenie.stroki_svodki → stroka_svodki); молчание самой сверки дольше 5 минут — тоже красная строка.
Состояние — version-check.json рядом с базой AD2; строка `AD2: выпуск / сводка / сторож / будильник / совпадение` — в нём же (поле stroka) и на экране.
Запуск: version_check.py [--proba] (--proba — только показать, ничего не писать и не слать)."""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]
import otpechatok as O  # noqa: E402
import vypusk as V  # noqa: E402

KOMPONENTY = ('svodka', 'storozh', 'budilnik')
IMYA = dict(svodka='сводка', storozh='сторож', budilnik='будильник')
SROK_MIN = dict(svodka=90, storozh=5, budilnik=7)
ZHIVOJ_POSLE_PEREKLYUCHENIYA_MIN = 10        # обход, начатый до переключения, ещё может идти — не красим сразу
POVTOR_MIN = 15                               # красное повторяется в поток сторожа не чаще
SVEZHO_SVERKI_MIN = 5                         # состояние старше — сама сверка молчит
OK, ZHDET, KRASNYJ = 'ok', 'zhdet', 'krasnyj'


def srok(k):
    try:
        return float(os.environ.get(f'AD2_SROK_{k.upper()}_MIN') or SROK_MIN[k])
    except ValueError:
        return SROK_MIN[k]


def put_sostoyaniya():
    return os.path.join(V.sostoyanie_papka(), 'version-check.json')


def put_zhurnala_storozha():
    return os.environ.get('AD2_STOROZH_ZHURNAL') or os.path.join(V.sostoyanie_papka(), 'storozh.jsonl')


def chitat_pereklyuchenie():
    try:
        with open(os.path.join(V.sostoyanie_papka(), 'vypusk-pereklyuchen.json'), encoding='utf-8') as f:
            return datetime.fromisoformat(json.load(f)['ts'])
    except (OSError, ValueError, KeyError):
        return None


def sverit(now=None, koren=None, papka=None, perekl='chitat'):
    """Один проход сверки. → dict(itog, etalon, komponenty={k: dict(status, pochemu, vypusk, pid, start)}, stroka, krasnye=[(k, почему)])."""
    now = now or datetime.now(timezone.utc)
    koren = koren or V.koren_vypuskov()
    perekl = chitat_pereklyuchenie() if perekl == 'chitat' else perekl
    imya, put = V.tekushchij(koren)
    etalon = dict(imya=imya, put=put, id=None, kommit=None, celo=None, problemy=[])
    krasnye = []
    if not imya:
        etalon['problemy'] = ['current не задан']
    else:
        ok, bad, m, _ = V.proverit(put)
        etalon.update(id=(m or {}).get('id'), kommit=(m or {}).get('kommit'), celo=ok, problemy=bad)
        if not ok:
            krasnye.append(('vypusk', 'файлы выпуска не сходятся с манифестом: ' + '; '.join(bad[:3])))
    if not etalon['id'] and imya:
        krasnye.append(('vypusk', 'эталон выпуска не читается'))
    if not imya:
        krasnye.append(('vypusk', 'current не задан — эталона нет'))
    komp = {}
    for k in KOMPONENTY:
        o = O.prochitat(k, papka)
        r = dict(status=OK, pochemu='', vypusk=(o or {}).get('vypusk'), pid=(o or {}).get('pid'), start=(o or {}).get('start'))
        komp[k] = r
        if not etalon['id']:
            r.update(status=KRASNYJ, pochemu='эталона нет — сверять не с чем')
            continue
        if not o:
            r.update(_zhdat_ili_krasnyj(now, perekl, srok(k), 'нет отпечатка: компонент ещё не стартовал из выпуска', 'нет отпечатка (не писал с запуска)'))
            continue
        vozrast = now.timestamp() - o.get('ts', 0)
        zhiv = O.zhiv(o.get('pid'), o.get('start_ticks'))
        posle = perekl is not None and o.get('ts', 0) >= perekl.timestamp()      # стартовал после переключения — должен быть уже на новом коде
        if not o.get('iz_vypuska'):
            r.update(status=KRASNYJ, pochemu=f'запущен не из выпуска ({o.get("kod")})')
        elif o.get('celost') != 'ok' or (o.get('fakt') and o.get('fakt') != o.get('vypusk')):
            r.update(status=KRASNYJ, pochemu='стартовал на файлах, не совпадающих с манифестом выпуска')
        elif o.get('vypusk') != etalon['id']:
            kakoj = (o.get('kommit') or '?')[:9]
            if zhiv and not (perekl and (now - perekl) < timedelta(minutes=ZHIVOJ_POSLE_PEREKLYUCHENIYA_MIN) and not posle):
                r.update(status=KRASNYJ, pochemu=f'старый процесс ещё работает на выпуске {kakoj}')
            elif perekl and not posle and (now - perekl) < timedelta(minutes=srok(k)):
                r.update(status=ZHDET, pochemu=f'ждёт перезапуска после переключения (выпуск {kakoj})')
            else:
                r.update(status=KRASNYJ, pochemu=f'работает на выпуске {kakoj}, эталон — {(etalon["kommit"] or "?")[:9]}')
        elif vozrast > srok(k) * 60:
            r.update(status=KRASNYJ, pochemu=f'отпечаток просрочен (последний старт {int(vozrast // 60)} мин назад, предел {int(srok(k))})')
    for k in KOMPONENTY:
        if komp[k]['status'] == KRASNYJ:
            krasnye.append((k, komp[k]['pochemu']))
    itog = KRASNYJ if krasnye else (ZHDET if any(v['status'] == ZHDET for v in komp.values()) else OK)

    def kratko(v):
        return (v or '—')[:8]
    znak = {OK: '✅ да', ZHDET: '⏳ ждём перезапуска', KRASNYJ: '🔴 НЕТ'}[itog]
    stroka = (f'AD2: выпуск {kratko(etalon["id"])} / сводка {kratko(komp["svodka"]["vypusk"])} / сторож {kratko(komp["storozh"]["vypusk"])} / '
              f'будильник {kratko(komp["budilnik"]["vypusk"])} / совпадение {znak}')
    return dict(itog=itog, etalon=etalon, komponenty=komp, krasnye=krasnye, stroka=stroka, ts=now.isoformat(timespec='seconds'))


def _zhdat_ili_krasnyj(now, perekl, okno_min, pochemu_zhdet, pochemu_krasnyj):
    if perekl and (now - perekl) < timedelta(minutes=okno_min):
        return dict(status=ZHDET, pochemu=pochemu_zhdet)
    return dict(status=KRASNYJ, pochemu=pochemu_krasnyj)


def tekst_trevogi(r):
    """Одна строка директору: без PID и минут (эпизод сторожа узнаёт «ту же тревогу» по тексту без чисел времени)."""
    e = r['etalon']
    chasti = [f'{IMYA.get(k, "выпуск")} — {p}' for k, p in r['krasnye']]
    return f'🔴 AD2 расходится. Эталон — выпуск {(e["kommit"] or "не задан")[:9]}. ' + '; '.join(chasti) + '. Нужно: сверить по листу Z140 (перезапуск/откат), пока красно — сводка не считается исправной'


def _zapis_sostoyaniya(r, prev, poslano):
    s = dict(r, krasnye=[list(x) for x in r['krasnye']], posl_trevoga=poslano or (prev or {}).get('posl_trevoga'), podpis=(prev or {}).get('podpis'))
    return s


def prochitat_sostoyanie():
    try:
        with open(put_sostoyaniya(), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def vypolnit(now=None, proba=False, koren=None, papka=None, perekl='chitat'):
    """Проход: сверка → состояние → при красном строка в поток сторожа. → результат сверки (с полем 'otpravleno')."""
    now = now or datetime.now(timezone.utc)
    r = sverit(now, koren, papka, perekl)
    r['otpravleno'] = False
    if proba:
        return r
    prev = prochitat_sostoyanie()
    poslano = None
    if r['itog'] == KRASNYJ:
        tekst = tekst_trevogi(r)
        podpis = tekst
        posl = (prev or {}).get('posl_trevoga')
        davno = not posl or (now - datetime.fromisoformat(posl)) >= timedelta(minutes=POVTOR_MIN)
        if podpis != (prev or {}).get('podpis') or davno:
            p = put_zhurnala_storozha()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'a', encoding='utf-8') as f:
                f.write(json.dumps(dict(ts=now.isoformat(timespec='seconds'), stroki=[tekst]), ensure_ascii=False) + '\n')
            poslano = now.isoformat(timespec='seconds')
            r['otpravleno'] = True
        r['podpis'] = podpis
    else:
        r['podpis'] = None
    s = _zapis_sostoyaniya(r, prev, poslano)
    s['podpis'] = r['podpis']
    os.makedirs(os.path.dirname(put_sostoyaniya()), exist_ok=True)
    with open(put_sostoyaniya() + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False)
    os.replace(put_sostoyaniya() + '.tmp', put_sostoyaniya())
    return r


def stroka_svodki(now=None):
    """Красная строка в сводку (vosstanovlenie.stroki_svodki): расхождение выпусков или молчание самой сверки. Всё в порядке или сверка не заведена — ''."""
    now = now or datetime.now(timezone.utc)
    s = prochitat_sostoyanie()
    if not s:
        return ''
    try:
        vozrast = now - datetime.fromisoformat(s['ts'])
    except (KeyError, ValueError):
        return '🔴 AD2: сверка выпусков не читается'
    if vozrast > timedelta(minutes=SVEZHO_SVERKI_MIN):
        return f'🔴 AD2: сверка выпусков молчит с {s["ts"][11:16]} UTC — расхождение кода не проверяется'
    if s.get('itog') == KRASNYJ:
        kto = ', '.join(IMYA.get(k, 'выпуск') for k, _ in s.get('krasnye', []))
        return f'🔴 AD2: сводка, сторож и будильник работают не одним кодом ({kto}) — директор сверяет и перезапускает'
    return ''


def main(argv=None):
    ap = argparse.ArgumentParser(description='сверка выпуска AD2')
    ap.add_argument('--proba', action='store_true', help='только показать: ничего не писать и не слать')
    ap.add_argument('--json', action='store_true')
    x = ap.parse_args(argv)
    if not x.proba:
        O.zapisat('version_check')
    r = vypolnit(proba=x.proba)
    if not x.proba:
        koren_sebya = O.koren_vypuska(HERE)
        if koren_sebya != r['etalon']['put'] and r['etalon']['put']:
            print(f'❗ сверка запущена не из current ({HERE}), а эталон — {r["etalon"]["put"]}', file=sys.stderr)
    print(json.dumps(r, ensure_ascii=False, default=str) if x.json else r['stroka'])
    for k, p in r['krasnye']:
        print(f'  🔴 {IMYA.get(k, "выпуск")}: {p}')
    for k, v in r['komponenty'].items():
        if v['status'] == ZHDET:
            print(f'  ⏳ {IMYA[k]}: {v["pochemu"]}')
    return 1 if r['itog'] == KRASNYJ else 0


if __name__ == '__main__':
    sys.exit(main())
