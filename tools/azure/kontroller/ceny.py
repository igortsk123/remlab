"""Цены Azure из открытого Retail Prices API (без ключа, только чтение) — разбор, история в базе, свежая цена.

Нет цены размера или она старше порога — заявка отказана (§3 п. 1). Берём только Linux и Consumption: строки Windows, Cloud Services,
Low Priority, DevTest и резервирования — мимо. Названия продуктов разные («Virtual Machines Dasv5 Series», «NCads A100 v4 Series Linux»),
поэтому отсекаем лишнее, а не ищем приставку; две подходящие строки на один размер — берём большую цену.
"""
import json
import urllib.parse
import urllib.request

API = 'https://prices.azure.com/api/retail/prices'
REGION = 'uksouth'
# Container Apps (раннер А): цена за секунду активного ядра и ГиБ памяти.
CA_METRY = {'Standard vCPU Active Usage': 'ca_vcpu_s', 'Standard Memory Active Usage': 'ca_gib_s'}

SHEMA = '''CREATE TABLE IF NOT EXISTS ceny(ts TEXT NOT NULL, region TEXT NOT NULL, sku TEXT NOT NULL, spot INTEGER NOT NULL,
  cena REAL NOT NULL, edinica TEXT NOT NULL, PRIMARY KEY(ts, region, sku, spot))'''


def razobrat(items, region=REGION):
    """Строки API → [(sku, spot, цена, единица)]. Неподходящее (Windows, Low Priority, Cloud Services, резервирование) — мимо."""
    out = {}
    for i in items:
        if i.get('armRegionName') != region or i.get('type') != 'Consumption':
            continue
        if i.get('serviceName') == 'Virtual Machines':
            pn, sn = i.get('productName', ''), i.get('skuName', '')
            if 'Windows' in pn or 'Cloud Services' in pn or 'Low Priority' in sn:
                continue
            klyuch = (i['armSkuName'], int(sn.endswith(' Spot')))
            if klyuch not in out or float(i['retailPrice']) > out[klyuch][0]:
                out[klyuch] = (float(i['retailPrice']), i['unitOfMeasure'])
        elif i.get('serviceName') == 'Azure Container Apps' and i.get('meterName') in CA_METRY:
            out[(CA_METRY[i['meterName']], 0)] = (float(i['retailPrice']), i['unitOfMeasure'])
    return [(k[0], k[1], v[0], v[1]) for k, v in sorted(out.items())]


def zapisat(c, ts, stroki, region=REGION):
    c.execute(SHEMA)
    c.executemany('INSERT OR REPLACE INTO ceny VALUES (?,?,?,?,?,?)', [(ts, region, s, sp, p, e) for s, sp, p, e in stroki])


def svezhaya(c, sku, spot, now_iso, maks_ch, region=REGION):
    """(цена, время) последней записи не старше maks_ch часов, иначе None."""
    c.execute(SHEMA)
    r = c.execute("SELECT cena, ts FROM ceny WHERE region=? AND sku=? AND spot=? AND ts <= ? ORDER BY ts DESC LIMIT 1",
                  (region, sku, int(spot), now_iso)).fetchone()
    if not r:
        return None
    from datetime import datetime
    if (datetime.fromisoformat(now_iso) - datetime.fromisoformat(r[1])).total_seconds() > maks_ch * 3600:
        return None
    return r


def filtr(skus, region=REGION):
    vm = ' or '.join(f"armSkuName eq '{s}'" for s in sorted(skus))
    return [f"armRegionName eq '{region}' and serviceName eq 'Virtual Machines' and ({vm})",
            f"armRegionName eq '{region}' and serviceName eq 'Azure Container Apps'"]


def skachat(filtry, timeout=60):  # pragma: no cover — сеть; в тестах строки из файла
    items = []
    for f in filtry:
        url = API + '?' + urllib.parse.urlencode({'$filter': f})
        while url:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                d = json.load(r)
            items += d.get('Items', [])
            url = d.get('NextPageLink')
    return items
