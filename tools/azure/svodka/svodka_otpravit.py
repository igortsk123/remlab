#!/usr/bin/env python3
"""Z141 — утренняя сводка владельцу: отправка в бот @RemLab_Azure_bot (запускать от пользователя remlab-guard, раз в сутки, 08:00 по Лондону).

Работа в две части (из-за доступов: ключ Azure и токен бота есть только у remlab-guard, журнал расхода — только у pakar):
  1. от pakar: `svodka_sutki.py --out /var/lib/remlab-svodka` кладёт за вчера `ГГГГ-ММ-ДД.json` (расчёт по нашим записям вызовов);
  2. от remlab-guard: этот скрипт читает файл, спрашивает у Azure, что показывает ОН (счёт Cost Management, запаздывает), и шлёт владельцу.
Нет файла за вчера — владельцу уходит короткое «сводка не собрана» (молча не пропускаем). Азур не прочитался — строка «не прочитано — причина», сумма не выдумывается.
Токен бота и ключ Azure читаются из файлов служб и никуда не печатаются. Повторный запуск за тот же день не шлёт второй раз (метка в состоянии сторожа), `--povtor` — шлёт.
`--proba`: только напечатать текст, ничего не слать и не читать у Azure (если не указан `--azure`).
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import svodka_sutki as S  # noqa: E402

VLADELEC = 95903801
PAPKA = '/var/lib/remlab-svodka'
TOKEN_FILE = '/etc/remlab-guard/bot.token'
GUARD_ENV = '/etc/remlab-guard/guard.env'
POROGI = '/etc/remlab-guard.d/porogi.json'
STATE = '/var/lib/remlab-guard'
GRUPPA = 'RemLab'


def chitat_env(path):
    """KEY=VALUE из файла службы; значения наружу не выводим."""
    d = {}
    try:
        for ln in open(path, encoding='utf-8'):
            ln = ln.strip()
            if ln and not ln.startswith('#') and '=' in ln:
                k, v = ln.split('=', 1)
                d[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return d


def azure_za_den(den, env, porogi, az_mod=None):
    """Что показывает сам Azure (Cost Management) за календарный день `den` по UTC, долл. → dict(summa=число|None, prichina=текст). Любая ошибка — причина, не ноль."""
    try:
        AZ = az_mod or __import__('azure_storozh')
        az, sub = AZ.iz_okruzheniya(env, 'chitat')
        oblast = f'/subscriptions/{sub}/resourceGroups/{GRUPPA}'
        s, e = den.strftime('%Y-%m-%dT00:00:00Z'), den.strftime('%Y-%m-%dT23:59:59Z')
        d = AZ._zapros_stoimosti(az, f"{oblast}/providers/Microsoft.CostManagement/query?api-version={AZ.API['cost']}",
                                 {'type': 'ActualCost', 'timeframe': 'Custom', 'timePeriod': {'from': s, 'to': e},
                                  'dataset': {'granularity': 'Daily', 'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}},
                                              'grouping': [{'type': 'Dimension', 'name': 'ServiceName'}]}})
        sv = d.get('properties') or {}
        if sv.get('nextLink'):
            return dict(summa=None, prichina='расход не помещается в один ответ')
        cols = [str(c.get('name')) for c in sv.get('columns') or []]
        ryady, valyuty = [], set()
        for row in sv.get('rows') or []:
            z = dict(zip(cols, row))
            try:
                cena = float(z.get('Cost') if z.get('Cost') is not None else z.get('PreTaxCost') or 0)
                dd = datetime.strptime(str(int(z.get('UsageDate') or 0)), '%Y%m%d').date()
            except (TypeError, ValueError):
                continue
            if dd == den:
                valyuty.add(str(z.get('Currency') or 'USD').strip().upper())
                ryady.append(('x', cena, AZ._chislo(z.get('CostUSD'))))
        if not ryady:
            return dict(summa=None, prichina='Azure пока не показал строк за этот день (счёт опаздывает)')
        kurs = (porogi or {}).get('kurs_gbp')
        return dict(summa=round(sum(u for _, u in AZ._dollary_ryadov(ryady, valyuty, kurs)), 2), prichina='')
    except Exception as ex:  # noqa: BLE001 — любая причина идёт в строку, сумма не выдумывается
        return dict(summa=None, prichina=_kratko(ex))


def _kratko(ex):
    t = str(ex) or type(ex).__name__
    for sekret in ('bearer', 'secret', 'token', 'password', 'eyj'):
        if sekret in t.lower():
            return type(ex).__name__
    return t[:120]


def sobrat_tekst(den, papka, azure):
    """Текст для владельца: (markdownv2, обычный) или None, если файла за этот день нет."""
    p = os.path.join(papka, f'{den.isoformat()}.json')
    try:
        sv = json.load(open(p, encoding='utf-8'))
        sv['servisy'] and sv['itogo'] and sv['den']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return S.tekst(sv, azure, md2=True), S.tekst(sv, azure, md2=False)


def otpravit(net, token, tekst_md, tekst_plain, chat=VLADELEC, popytok=3, spat=time.sleep):
    """sendMessage: сперва markdownv2, при ошибке разметки — тот же текст простым (telegram-style). True — доставлено (ok=true).
    Отказ Telegram (429, 5xx, сеть) — до popytok кругов с паузой 5, 15, 45 с (или retry_after от Telegram, не больше 120 с); после последнего — False."""
    for krug in range(popytok):
        pauza = None
        for parse, tx in (('MarkdownV2', tekst_md), (None, tekst_plain)):
            telo = {'chat_id': chat, 'text': tx}
            if parse:
                telo['parse_mode'] = parse
            try:
                st, d = net(f'https://api.telegram.org/bot{token}/sendMessage', telo)
            except Exception:  # noqa: BLE001
                continue
            if st == 200 and isinstance(d, dict) and d.get('ok') is True:
                return True
            ra = ((d or {}).get('parameters') or {}).get('retry_after') if isinstance(d, dict) else None
            if isinstance(ra, (int, float)) and not isinstance(ra, bool) and ra > 0:
                pauza = min(float(ra), 120.0)
        if krug < popytok - 1:
            spat(pauza if pauza is not None else 5 * 3 ** krug)
    return False


def net_urllib(url, telo):
    r = urllib.request.Request(url, data=json.dumps(telo, ensure_ascii=False).encode(), headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(r, timeout=20) as o:
            return o.status, json.loads(o.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except (ValueError, OSError):
            return e.code, {}


def main(argv=None, net=net_urllib, az_mod=None, spat=time.sleep):
    ap = argparse.ArgumentParser(description='Утренняя сводка Azure владельцу (Z141)')
    ap.add_argument('--den', help='ГГГГ-ММ-ДД по Лондону; по умолчанию вчера')
    ap.add_argument('--papka', default=PAPKA)
    ap.add_argument('--proba', action='store_true', help='только напечатать')
    ap.add_argument('--povtor', action='store_true', help='слать, даже если за этот день уже отправлено')
    ap.add_argument('--azure', action='store_true', help='в пробе тоже спросить Azure')
    ap.add_argument('--state', default=STATE)
    a = ap.parse_args(argv)
    den = date.fromisoformat(a.den) if a.den else S.vchera()
    metka = os.path.join(a.state, f'svodka-otpravleno-{den.isoformat()}')
    if not a.proba and not a.povtor and os.path.exists(metka):
        print(f'за {den} уже отправлено')
        return 0
    porogi = S.pro_porogi(POROGI)
    azure = azure_za_den(den, chitat_env(GUARD_ENV), porogi, az_mod) if (not a.proba or a.azure) else dict(summa=None, prichina='в пробе не спрашивал')
    t = sobrat_tekst(den, a.papka, azure)
    if t is None:
        t = (f'*Сводка расхода Azure за {den.day}\\.{den.month:02d} не собрана*\nФайла расчёта нет — проверьте таймер расчёта у pakar\\.',
             f'Сводка расхода Azure за {den.day}.{den.month:02d} не собрана: файла расчёта нет, проверьте таймер расчёта у pakar.')
        rc = 1
    else:
        rc = 0
    if a.proba:
        print(t[1])
        return rc
    token = open(TOKEN_FILE, encoding='utf-8').read().strip()
    ok = otpravit(net, token, t[0], t[1], spat=spat)
    if not ok:
        print('не доставлено', file=sys.stderr)
        return 2
    if rc == 0:
        try:
            open(metka, 'w').write(datetime.now(timezone.utc).isoformat())
        except OSError:
            pass
    return rc


if __name__ == '__main__':
    sys.exit(main())
