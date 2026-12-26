#!/usr/bin/env python3
"""Z141 — расчётный расход Azure за сутки по НАШИМ записям вызовов (не по счёту Azure: он опаздывает) и утренняя сводка владельцу.

Что считает: журнал расхода `rashod-azure.tsv` (одна строка на вызов/аренду: время по Лондону, сервис, модель, вход, из кэша, выход, долл., вопрос, ответ) —
его пишут `astra_rashod.py` (GPT-советник: токены × цена из таблицы сторожа) и записи аренды (вычислительные машины: минуты × цена). Цены здесь НЕ считаются заново:
доллары берутся из строки журнала, как их посчитал писавший (одна формула со сторожем — `azure_storozh.cena_zaprosa`). Где в строке нет цифры — это «нет цены», а не ноль.
Сутки — календарные по Лондону (в день перехода на летнее время их 23 или 25 часов). Месяц — календарный по Лондону.
Правила честности: у сервиса нет записей — «нет учёта» с причиной, не 0; у GPT-вызова нет токенов — он считается «без цифр» и не прибавляет ноль к сумме;
итог помечается неполным, если у какого-то сервиса нет учёта или цены. Строка «Azure сам показывает» берётся отдельно (её читает бот-сторож) и всегда с пометкой «запаздывает».
Модуль только читает журнал и файл порогов; в Azure и в сеть не ходит.
"""
import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

LONDON = ZoneInfo('Europe/London')
ZHURNAL = '/home/pakar/remlab-logs/T-20261222-azure/rashod-azure.tsv'
POROGI = '/etc/remlab-guard.d/porogi.json'
KAK_DLYA_ZHURNALA = {'gpt': 3, 'vm-cpu': 2, 'storage': 5}      # сервис журнала → номер сервиса плана (как в боте «Сервисы»)
NAZVANIYA = {1: 'Видеокарты', 2: 'Процессор', 3: 'GPT', 4: 'Чтение листов', 5: 'Файлы', 6: 'Копии', 7: 'Образы', 8: 'Очередь', 9: 'Журналы',
             10: 'Сейф ключей', 11: 'Функции', 12: 'База-копия', 13: 'Проверки кода', 0: 'Прочее'}
PORYADOK = (2, 3, 5, 1, 6, 4, 7, 8, 9, 10, 11, 12, 13, 0)      # порядок бота «Сервисы»
POTOLOK_KLYUCH = {1: 'gpu', 2: 'cpu', 3: 'gpt', 4: 'docint', 5: 'blob', 6: 'kopii', 7: 'acr', 8: 'ochered', 9: 'monitor', 10: 'sejf', 11: 'funkcii',
                  12: 'postgres', 13: 'ci', 0: 'diski'}
NET_UCHETA = 'нет учёта вызовов: в журнале расхода записей этого сервиса нет'
SROK_HRANENIYA_DNEJ = 60


def london(now=None):
    """Текущее время по Лондону (aware)."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(LONDON)


def vchera(now=None):
    """Вчерашний календарный день по Лондону (не по UTC: летом после 23:00 UTC в Лондоне уже следующий день)."""
    return london(now).date() - timedelta(days=1)


def okno_sutok(den):
    """(начало UTC, конец UTC, часов) календарных суток по Лондону; в день перехода на летнее время — 23 или 25 часов."""
    s = datetime(den.year, den.month, den.day, tzinfo=LONDON)
    e = datetime((den + timedelta(days=1)).year, (den + timedelta(days=1)).month, (den + timedelta(days=1)).day, tzinfo=LONDON)
    su, eu = s.astimezone(timezone.utc), e.astimezone(timezone.utc)
    return su, eu, round((eu - su).total_seconds() / 3600, 2)


def _chislo(x):
    try:
        v = float(str(x).strip().replace(',', '.'))
        return v if v == v and v not in (float('inf'), float('-inf')) else None
    except (TypeError, ValueError):
        return None


def prochitat_zhurnal(put=ZHURNAL):
    """Строки журнала: dict(den: date по Лондону, servis, vhod, kesh, vyhod, usd (None — нет цифры), podpis). Битые строки пропускаются, но считаются."""
    stroki, bitye = [], 0
    try:
        f = open(put, encoding='utf-8')
    except FileNotFoundError:
        return stroki, bitye, False
    with f:
        for ln in f:
            c = ln.rstrip('\n').split('\t')
            if len(c) < 7:
                bitye += 1 if ln.strip() else 0
                continue
            m = re.match(r'(\d{4})-(\d{2})-(\d{2})\b', c[0])
            if not m:
                bitye += 1
                continue
            try:
                den = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                bitye += 1
                continue
            stroki.append(dict(den=den, vremya=c[0], servis=c[1].strip(), vhod=_chislo(c[3]), kesh=_chislo(c[4]), vyhod=_chislo(c[5]),
                               usd=_chislo(c[6]), podpis=' '.join(c[7:])[:200]))
    return stroki, bitye, True


def nomer(servis):
    return KAK_DLYA_ZHURNALA.get(servis, 0)


def bez_cifr(r):
    """Вызов без цифр: у GPT нет токенов (записано «токены не записаны» или ответа не было) — считать его нулём нельзя."""
    if r['servis'] == 'gpt':
        return not (r['vhod'] or 0) and not (r['vyhod'] or 0)
    return False


def _svertka(rows):
    """Сумма и счётчики по набору строк одного сервиса: учтённые (есть доллары и цифры), без цены, без цифр."""
    summa, n, bc, bz = 0.0, 0, 0, 0
    for r in rows:
        if bez_cifr(r):
            bc += 1
        elif r['usd'] is None:
            bz += 1
        else:
            summa += r['usd']; n += 1
    return dict(summa=round(summa, 4), n=n, bez_ceny=bz, bez_cifr=bc)


def pro_porogi(put=POROGI):
    try:
        with open(put, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def raschet(den, stroki, porogi, zhurnal_est=True):
    """Сводка за календарный день `den` (по Лондону). Возвращает dict без дат-объектов — готово к json."""
    potolki = porogi.get('potolki') or {}
    gpt_sutki = porogi.get('gpt_sutki')
    spisok = []
    for n in PORYADOK:
        rows_all = [r for r in stroki if nomer(r['servis']) == n]
        est_uchet = bool(rows_all)
        v = _svertka([r for r in rows_all if r['den'] == den])
        mes = _svertka([r for r in rows_all if (r['den'].year, r['den'].month) == (den.year, den.month) and r['den'] <= den])
        pot = potolki.get(POTOLOK_KLYUCH[n])
        pot = pot if isinstance(pot, (int, float)) and not isinstance(pot, bool) and pot > 0 else None
        sut = gpt_sutki if n == 3 and isinstance(gpt_sutki, (int, float)) and not isinstance(gpt_sutki, bool) and gpt_sutki > 0 else None
        if not est_uchet:
            sost = 'net_ucheta'
        elif v['n'] == 0 and (v['bez_ceny'] or v['bez_cifr']):
            sost = 'net_ceny'                      # вызовы были, а цифры нет — не ноль
        elif v['n'] == 0:
            sost = 'zapisej_net'                   # учёт есть, за эти сутки вызовов не было — это настоящий ноль
        else:
            sost = 'est'
        spisok.append(dict(nomer=n, nazvanie=NAZVANIYA[n], sostoyanie=sost, vchera=v['summa'] if sost in ('est', 'zapisej_net') else None,
                           vyzovov=v['n'], bez_ceny=v['bez_ceny'], bez_cifr=v['bez_cifr'], mesyac=mes['summa'] if est_uchet else None,
                           potolok_mesyac=pot, pct_mesyac=round(100 * mes['summa'] / pot, 1) if est_uchet and pot else None,
                           potolok_sutki=sut, pct_sutki=round(100 * v['summa'] / sut, 1) if sost in ('est', 'zapisej_net') and sut else None,
                           prichina=NET_UCHETA if sost == 'net_ucheta' else ''))
    izv = [s['vchera'] for s in spisok if s['vchera'] is not None]
    neizv = [s['nazvanie'] for s in spisok if s['sostoyanie'] in ('net_ucheta', 'net_ceny')]
    itogo = dict(summa=round(sum(izv), 4), polnyj=not neizv, bez_cifr=[s['nazvanie'] for s in spisok if s['sostoyanie'] == 'net_ceny'] + [],
                 neuchtennyh_servisov=len(neizv))
    su, eu, chasov = okno_sutok(den)
    return dict(den=den.isoformat(), chasov_v_sutkah=chasov, okno_utc=[su.isoformat(), eu.isoformat()], zhurnal_est=zhurnal_est, servisy=spisok, itogo=itogo)


def _ekr(t):
    return re.sub(r'([_*\[\]()~`>#+\-=|{}.!\\])', r'\\\1', str(t))


def _usd(x):
    return f'{x:.0f}' if x >= 10 and x == int(x) else f'{x:.2f}'


def tekst(sv, azure=None, md2=False):
    """Текст сводки владельцу. azure — dict(summa=число или None, prichina=строка) от бота-сторожа (счёт Azure, запаздывает). md2=True — markdownv2 для Telegram."""
    e = _ekr if md2 else (lambda t: str(t))
    b = (lambda t: f'*{e(t)}*') if md2 else (lambda t: str(t))
    d = date.fromisoformat(sv['den'])
    L = [b(f'Расход Azure за {d.day}.{d.month:02d} (расчёт по нашим записям)')]
    p = sv['itogo']
    L.append(b(f'Итого: {_usd(p["summa"])} долл.' + ('' if p['polnyj'] else ' (неполно — есть сервисы без учёта)')))
    for s in sv['servisy']:
        n = s['nazvanie']
        if s['sostoyanie'] == 'net_ucheta':
            continue
        if s['sostoyanie'] == 'net_ceny':
            ch = f'вызовов без цены/токенов: {s["bez_ceny"] + s["bez_cifr"]} — сумму назвать нельзя'
            L.append('• ' + e(f'{n}: ') + e(ch))
            continue
        x = f'{n}: {_usd(s["vchera"])} долл.'
        if s['pct_sutki'] is not None:
            x += f' · {s["pct_sutki"]:.0f}% от суточного предела {_usd(s["potolok_sutki"])} долл.'
        if s['potolok_mesyac'] is not None and s['mesyac'] is not None:
            x += f' · месяц {_usd(s["mesyac"])} из {_usd(s["potolok_mesyac"])} долл. ({s["pct_mesyac"]:.0f}%)'
        if s['bez_cifr'] or s['bez_ceny']:
            x += f' · ещё {s["bez_cifr"] + s["bez_ceny"]} вызов(ов) без цифр, в сумму не входят'
        L.append('• ' + e(x))
    net = [s['nazvanie'] for s in sv['servisy'] if s['sostoyanie'] == 'net_ucheta']
    if net:
        L.append('• ' + e('Нет учёта вызовов (не ноль, а «не считаем»): ' + ', '.join(net)))
    if azure is not None:
        if azure.get('summa') is not None:
            L.append(e(f'Azure сам показывает: {_usd(azure["summa"])} долл. (запаздывает)'))
        else:
            L.append(e(f'Azure сам показывает: не прочитано — {azure.get("prichina") or "нет ответа"} (запаздывает)'))
    if sv['chasov_v_sutkah'] != 24:
        L.append(e(f'В этих сутках {sv["chasov_v_sutkah"]:g} ч (переход на летнее/зимнее время).'))
    if not sv['zhurnal_est']:
        L.append(e('Журнал расхода не найден — цифр нет.'))
    return '\n'.join(L)


def ochistit_starye(papka, nynche, dnej=SROK_HRANENIYA_DNEJ):
    """Файлы сводок `ГГГГ-ММ-ДД.md|.json` старше `dnej` суток убрать; чужие имена не трогать. Возвращает число убранных."""
    n = 0
    try:
        imena = os.listdir(papka)
    except OSError:
        return 0
    for im in imena:
        m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})\.(md|json)', im)
        if not m:
            continue
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        if (nynche - d).days > dnej:
            try:
                os.remove(os.path.join(papka, im)); n += 1
            except OSError:
                pass
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description='Расчётный расход Azure за сутки по нашим записям (Z141)')
    ap.add_argument('--den', help='ГГГГ-ММ-ДД по Лондону; по умолчанию — вчера')
    ap.add_argument('--zhurnal', default=ZHURNAL)
    ap.add_argument('--porogi', default=POROGI)
    ap.add_argument('--out', help='папка для ГГГГ-ММ-ДД.md и .json (по умолчанию — только печать)')
    ap.add_argument('--md2', action='store_true', help='печатать/писать markdownv2 (для Telegram)')
    ap.add_argument('--azure-summa', type=float, help='что сам показывает Azure (долл.), если уже прочитано')
    ap.add_argument('--azure-prichina', help='почему Azure не прочитан')
    a = ap.parse_args(argv)
    den = date.fromisoformat(a.den) if a.den else vchera()
    stroki, bitye, est = prochitat_zhurnal(a.zhurnal)
    sv = raschet(den, stroki, pro_porogi(a.porogi), est)
    sv['bityh_strok'] = bitye
    az = dict(summa=a.azure_summa, prichina=a.azure_prichina) if (a.azure_summa is not None or a.azure_prichina) else None
    tx = tekst(sv, az, md2=a.md2)
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, f'{den.isoformat()}.md'), 'w', encoding='utf-8') as f:
            f.write(tx + '\n')
        with open(os.path.join(a.out, f'{den.isoformat()}.json'), 'w', encoding='utf-8') as f:
            json.dump(dict(sv, azure=az), f, ensure_ascii=False, indent=1)
        ochistit_starye(a.out, london().date())
    print(tx)
    return 0


if __name__ == '__main__':
    sys.exit(main())
