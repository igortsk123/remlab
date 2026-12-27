#!/usr/bin/env python3
"""Z113/Z171 — таблица «день × сервис Azure» и серия дней для ступени Microsoft for Startups (25 000 — 5 видов, 50 000 — 7, 150 000 — 10 и ~3000 долл./мес). Только чтение.

Условие Microsoft: минимум N разных сервисов (у нас N = 10 с запасом над ступенью 50 000), каждый ≥ 1 долл. в КАЖДЫЙ из 60 дней подряд; у нас порог с запасом 30 % — 1,3 долл. в сутки (владелец TG 6987, Z171). Скрипт раз в сутки читает расход Cost Management
по подписке (по дням и сервисам, доллары `CostUSD`), дописывает таблицу `den_servis.json` / `den_servis.csv` и считает:
  • по каждому сервису — сколько дней подряд (до вчера) он тратит ≥ порога;
  • серию «ступени»: сколько последних дней подряд ≥ N сервисов (каждый) были ≥ порога = N-я по величине серия сервисов (нужно 60);
  • тревогу ❗ (`trevoga`): вид, бывший ≥ порога в последние 7 дней, а вчера упавший ниже; либо вчера ≥ порога меньше N видов.
Сегодняшний день не считается (счёт опаздывает); день без строки сервиса = 0 долл. (серия рвётся). Не прочиталось — код 3, таблица не меняется.
Ничего не шлёт и не создаёт в Azure; ключ читается из окружения и не печатается. Запуск: `set -a; . ~/.config/remlab-azure/azure.env; set +a; python3 -I -B den_servis.py`.
Коды возврата: 0 — готово, 3 — Azure не прочитался (таблица прежняя), 4 — тревога ❗ (текст тревоги — в выводе, строки с «❗»).
"""
import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

NACHALO = date(2026, 12, 21)          # старт кредита (владелец, TG 5929/5930)
PORYADOK = 1.3                        # долл. в день на сервис: 1 долл. Microsoft + запас 30 % (Z171)
NUZHNO_SERVISOV = 10                   # Z171-n3: 10 видов (владелец TG 7013/7017); ступень 50 000 — 7, 150 000 — 10 и ~3000 долл./мес
NUZHNO_DNEJ = 60
OKNO_PEREZAPISI = 10                  # последние дни читаем заново: счёт Azure дописывается задним числом
COST_API = '2024-08-01'


class AzureNeProchitalsya(Exception):
    pass


def _dni_iz_otveta(d: dict) -> dict:
    """{ГГГГ-ММ-ДД: {сервис: долл.}} из ответа Cost Management; CostUSD нет — ошибка (деньги не выдумываем)."""
    sv = d.get('properties') or {}
    cols = [str(c.get('name')) for c in sv.get('columns') or []]
    if 'CostUSD' not in cols or 'ServiceName' not in cols or 'UsageDate' not in cols:
        raise AzureNeProchitalsya('в ответе нет CostUSD/ServiceName/UsageDate')
    itog: dict = {}
    for row in sv.get('rows') or []:
        z = dict(zip(cols, row))
        try:
            den = datetime.strptime(str(int(z['UsageDate'])), '%Y%m%d').date().isoformat()
            usd = float(z['CostUSD'])
        except (TypeError, ValueError, KeyError):
            raise AzureNeProchitalsya('строка расхода не разобралась') from None
        sluzhba = str(z['ServiceName'] or '').strip() or '(без названия)'
        itog.setdefault(den, {})
        itog[den][sluzhba] = round(itog[den].get(sluzhba, 0.0) + usd, 4)
    return itog


def schitat(post, sub: str, s: date, po: date) -> dict:
    """Расход по дням и сервисам с `s` по `po` включительно. `post(путь, api, тело)` → (HTTP-код, JSON). Идём по nextLink; ошибка/429 — исключение."""
    put = f'/subscriptions/{sub}/providers/Microsoft.CostManagement/query'
    telo = {'type': 'ActualCost', 'timeframe': 'Custom',
            'timePeriod': {'from': s.isoformat() + 'T00:00:00Z', 'to': po.isoformat() + 'T23:59:59Z'},
            'dataset': {'granularity': 'Daily', 'aggregation': {'u': {'name': 'CostUSD', 'function': 'Sum'}},
                        'grouping': [{'type': 'Dimension', 'name': 'ServiceName'}]}}
    itog: dict = {}
    adres, krugov = None, 0
    while True:
        kod, d = post(adres or put, None if adres else COST_API, telo)
        if kod != 200:
            raise AzureNeProchitalsya(f'Azure ответил HTTP {kod}')
        for den, sl in _dni_iz_otveta(d).items():
            for k, v in sl.items():
                itog.setdefault(den, {})
                itog[den][k] = round(itog[den].get(k, 0.0) + v, 4)
        adres = (d.get('properties') or {}).get('nextLink')
        krugov += 1
        if not adres:
            return itog
        if krugov >= 20:
            raise AzureNeProchitalsya('слишком много страниц ответа')


def obnovit(tablica: dict, novoe: dict, s: date, po: date) -> dict:
    """Дни `s..po` в таблице заменяются прочитанным (день без строк = пустой словарь — расхода не было); остальные дни не трогаем."""
    t = {k: dict(v) for k, v in tablica.items()}
    d = s
    while d <= po:
        t[d.isoformat()] = dict(novoe.get(d.isoformat(), {}))
        d += timedelta(days=1)
    return t


def serii(tablica: dict, vchera: date, porog: float = PORYADOK, nachalo: date = NACHALO) -> dict:
    """{сервис: дней подряд ≥ порога до вчера включительно}; день без записи сервиса = ниже порога."""
    sluzhby = {k for v in tablica.values() for k in v}
    itog = {}
    for sl in sorted(sluzhby):
        n, d = 0, vchera
        while d >= nachalo and tablica.get(d.isoformat(), {}).get(sl, 0.0) >= porog:
            n += 1
            d -= timedelta(days=1)
        itog[sl] = n
    return itog


def stupen(serii_sluzhb: dict, nuzhno_servisov: int = NUZHNO_SERVISOV) -> int:
    """Сколько последних дней подряд ≥ `nuzhno_servisov` сервисов каждый были ≥ порога = N-я по величине серия."""
    ryad = sorted(serii_sluzhb.values(), reverse=True)
    return ryad[nuzhno_servisov - 1] if len(ryad) >= nuzhno_servisov else 0


def tekst(tablica: dict, vchera: date, porog: float = PORYADOK) -> str:
    sr = serii(tablica, vchera, porog)
    n = stupen(sr)
    st = [f'Ступень ({NUZHNO_SERVISOV} видов): серия {n} из {NUZHNO_DNEJ} дней (нужно ≥ {NUZHNO_SERVISOV} сервисов по ≥ {porog:g} долл. каждый день подряд), до {vchera.strftime("%d.%m")} включительно.']
    rabot = sorted(((k, v) for k, v in sr.items() if v > 0), key=lambda kv: -kv[1])
    st.append('Сейчас ≥ порога: ' + ('; '.join(f'{k} — {v} дн.' for k, v in rabot) if rabot else 'нет ни одного сервиса'))
    nedost = NUZHNO_SERVISOV - len(rabot)
    if nedost > 0:
        st.append(f'Не хватает сервисов: {nedost} (работает {len(rabot)} из {NUZHNO_SERVISOV}).')
    pod = sorted(((k, round(tablica.get(vchera.isoformat(), {}).get(k, 0.0), 2)) for k in sr if sr[k] == 0 and tablica.get(vchera.isoformat(), {}).get(k, 0.0) > 0), key=lambda kv: -kv[1])
    if pod:
        st.append('Вчера ниже порога: ' + '; '.join(f'{k} {v}' for k, v in pod))
    return '\n'.join(st)


def trevoga(tablica: dict, vchera: date, porog: float = PORYADOK, nuzhno: int = NUZHNO_SERVISOV, okno: int = 7) -> list:
    """Строки ❗ (пустой список — всё хорошо). Вид «упал»: за последние `okno` дней до вчера был ≥ порога, вчера ниже. Видов ≥ порога вчера меньше `nuzhno` — отдельная строка."""
    vch = tablica.get(vchera.isoformat(), {})
    itog = []
    ranshe = {}
    for i in range(1, okno + 1):
        for k, v in tablica.get((vchera - timedelta(days=i)).isoformat(), {}).items():
            ranshe[k] = max(ranshe.get(k, 0.0), v)
    for k in sorted(ranshe):
        if ranshe[k] >= porog and vch.get(k, 0.0) < porog:
            itog.append(f'❗ «{k}» за {vchera.strftime("%d.%m")}: {vch.get(k, 0.0):.2f} долл. < {porog:g} (до этого было {ranshe[k]:.2f}) — серия 60 дней рвётся')
    rabot = sum(1 for v in vch.values() if v >= porog)
    if rabot < nuzhno:
        itog.append(f'❗ за {vchera.strftime("%d.%m")} видов ≥ {porog:g} долл. только {rabot} из {nuzhno}')
    return itog


def zapisat(papka: str, tablica: dict) -> None:
    os.makedirs(papka, exist_ok=True)
    for imya, pishem in (('den_servis.json', lambda f: json.dump(tablica, f, ensure_ascii=False, indent=1, sort_keys=True)),
                         ('den_servis.csv', lambda f: _csv(f, tablica))):
        p = os.path.join(papka, imya)
        with open(p + '.tmp', 'w', encoding='utf-8', newline='') as f:
            pishem(f)
        os.replace(p + '.tmp', p)


def _csv(f, tablica: dict) -> None:
    sluzhby = sorted({k for v in tablica.values() for k in v})
    w = csv.writer(f)
    w.writerow(['den'] + sluzhby)
    for den in sorted(tablica):
        w.writerow([den] + [tablica[den].get(k, 0) for k in sluzhby])


def prochitat(papka: str) -> dict:
    try:
        d = json.load(open(os.path.join(papka, 'den_servis.json'), encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def get_post(env=os.environ):
    """(post, подписка): post(путь, api, тело) → (код, JSON). Единственный POST — запрос чтения Cost Management; ключ не печатается."""
    try:
        b = urllib.parse.urlencode(dict(grant_type='client_credentials', client_id=env['AZURE_CLIENT_ID'], client_secret=env['AZURE_CLIENT_SECRET'],
                                        scope='https://management.azure.com/.default')).encode()
        tok = json.load(urllib.request.urlopen(f"https://login.microsoftonline.com/{env['AZURE_TENANT_ID']}/oauth2/v2.0/token", b, timeout=30))['access_token']
    except (KeyError, urllib.error.URLError, ValueError, OSError) as e:
        raise SystemExit(f'ключ Azure не получен: {type(e).__name__}')

    def post(put, api, telo):
        url = put if put.startswith('https://management.azure.com/') else 'https://management.azure.com' + put + '?api-version=' + (api or COST_API)
        r = urllib.request.Request(url, data=json.dumps(telo).encode(), method='POST', headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'})
        try:
            x = urllib.request.urlopen(r, timeout=90)
            return x.status, json.loads(x.read() or b'{}')
        except urllib.error.HTTPError as x:
            return x.code, {}
        except (urllib.error.URLError, OSError, ValueError):
            return 0, {}
    return post, env['AZURE_SUBSCRIPTION_ID']


def main(argv=None, post=None, sub=None, segodnya=None, pechat=print) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--state', default=os.path.expanduser('~/.local/state/remlab-stupen'))
    ap.add_argument('--proba', action='store_true', help='прочитать и показать, таблицу не писать')
    a = ap.parse_args(argv)
    if post is None:
        post, sub = get_post()
    segodnya = segodnya or datetime.now(timezone.utc).date()
    vchera = segodnya - timedelta(days=1)
    tablica = prochitat(a.state)
    s = max(NACHALO, vchera - timedelta(days=OKNO_PEREZAPISI - 1)) if tablica else NACHALO
    try:
        novoe = schitat(post, sub, s, vchera)
    except AzureNeProchitalsya as e:
        pechat(f'Azure не прочитался: {e}')
        return 3
    tablica = obnovit(tablica, novoe, s, vchera)
    if not a.proba:
        zapisat(a.state, tablica)
    pechat(tekst(tablica, vchera))
    tr = trevoga(tablica, vchera)
    for x in tr:
        pechat(x)
    return 4 if tr else 0


if __name__ == '__main__':
    sys.exit(main())
