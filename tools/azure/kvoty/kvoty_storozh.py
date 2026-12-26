#!/usr/bin/env python3
"""Z113: ежедневная проверка квот видеокарт Azure и наших заявок — только чтение, без модели.

Что смотрит (GET в Azure Resource Manager):
  • квоты по 13 регионам (Microsoft.Compute usages): обычные GPU-семейства NC/ND/NV и общая Spot-строка lowPriorityCores;
  • заявки в Microsoft.Quota (quotaRequests) по регионам: время, состояние;
  • обращения в поддержку подписки (Microsoft.Support/supportTickets): статус и причина из ответа Microsoft («State: …»).
Сравнивает с прошлым снимком (в `--state`) и пишет владельцу ТОЛЬКО при изменении: квота стала больше нуля / изменилась, заявка или обращение
получили новый статус или ответ. Первый запуск — снимок без сообщения. Не прочиталось — не «ноль», старое значение остаётся; 3 сбоя подряд — одно сообщение.
Снимок обновляется только после доставки (не доставилось — на следующем запуске то же сообщение).

Ключ Azure — из окружения (AZURE_TENANT_ID, AZURE_CLIENT_ID, AZURE_CLIENT_SECRET, AZURE_SUBSCRIPTION_ID); не печатается.
Отправка — `--tg-token-file` (тот же бот и тот же чат владельца, что у утренней сводки); без него текст идёт в stdout, код возврата 10.
Коды возврата: 0 — без изменений (или доставлено), 10 — изменения, текст в stdout, 2 — не доставлено, 3 — Azure не прочитался совсем.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'svodka'))

REGIONY = ('uksouth', 'swedencentral', 'northeurope', 'westeurope', 'francecentral', 'germanywestcentral', 'polandcentral',
           'italynorth', 'eastus', 'southcentralus', 'centralus', 'eastus2', 'westus3')
API_USAGES, API_QUOTA, API_SUPPORT = '2024-07-01', '2023-06-01-preview', '2020-04-01'
IMENA = {'standardncadsa100v4family': 'A100 80 ГБ (NCADS_A100_v4)', 'standardnvadsa10v5family': 'A10 (NVadsA10_v5)',
         'standardncdsrtxpro6000bsev6xlfamily': 'RTX PRO 6000 (NC144 RTXPRO6000)'}
SBOEV_PODRYAD = 3
STATUS_RU = {'succeeded': 'одобрена', 'failed': 'не принята', 'accepted': 'принята, ждёт', 'inprogress': 'в работе', 'invalidrequest': 'отклонена'}


class OshibkaChteniya(Exception):
    pass


def _vid(g: str) -> bool:
    n = g.lower()
    return n.startswith(('standardnc', 'standardnd', 'standardnv'))


def ochistit(t: str, dlina: int = 300) -> str:
    t = re.sub(r'<[^>]+>', ' ', t or '')
    t = re.sub(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}', '<id>', t)
    t = re.sub(r'[\w.+-]+@[\w-]+\.[\w.]+', '<email>', t)
    return re.sub(r'\s+', ' ', t).strip()[:dlina]


def _chitat(get, put, api):
    st, d = get(put, api)
    if st != 200 or not isinstance(d, dict):
        raise OshibkaChteniya(f'HTTP {st}')
    return d


def sobrat(get, sub: str, regiony=REGIONY, staryj: dict | None = None) -> dict:
    """Новый снимок. Источник, который не прочитался, берётся из прошлого снимка (не «ноль»), причина — в `oshibki`."""
    staryj = staryj or {}
    snimok = dict(kvoty={}, zayavki={}, obrasheniya=[], oshibki={})
    for reg in regiony:
        try:
            u = _chitat(get, f'/subscriptions/{sub}/providers/Microsoft.Compute/locations/{reg}/usages', API_USAGES)
            ob, spot = {}, None
            for x in u.get('value') or []:
                nm = str((x.get('name') or {}).get('value') or '')
                if nm == 'lowPriorityCores':
                    spot = int(x.get('limit') or 0)
                elif _vid(nm):
                    ob[nm.lower()] = int(x.get('limit') or 0)
            snimok['kvoty'][reg] = dict(obychnye=ob, spot=spot)
        except (OshibkaChteniya, ValueError, TypeError) as e:
            snimok['oshibki']['kvoty:' + reg] = str(e)[:80]
            if reg in (staryj.get('kvoty') or {}):
                snimok['kvoty'][reg] = staryj['kvoty'][reg]
        try:
            q = _chitat(get, f'/subscriptions/{sub}/providers/Microsoft.Compute/locations/{reg}/providers/Microsoft.Quota/quotaRequests', API_QUOTA)
            zs = []
            for z in q.get('value') or []:
                p = z.get('properties') or {}
                zs.append(dict(id=str(p.get('requestSubmitTime') or z.get('name') or ''), sost=str(p.get('provisioningState') or ''),
                               imena=sorted({str(v.get('resourceName') or (v.get('name') or {}).get('value') or '') for v in p.get('value') or []}),
                               soobshchenie=ochistit(str(p.get('message') or ''), 120)))
            snimok['zayavki'][reg] = sorted(zs, key=lambda a: a['id'])
        except (OshibkaChteniya, ValueError, TypeError) as e:
            snimok['oshibki']['zayavki:' + reg] = str(e)[:80]
            if reg in (staryj.get('zayavki') or {}):
                snimok['zayavki'][reg] = staryj['zayavki'][reg]
    try:
        t = _chitat(get, f'/subscriptions/{sub}/providers/Microsoft.Support/supportTickets', API_SUPPORT)
        starye = {o['id']: o for o in staryj.get('obrasheniya') or []}
        for z in t.get('value') or []:
            p = z.get('properties') or {}
            zid = str(z.get('name') or '')
            o = dict(id=zid, nomer=str(p.get('supportTicketId') or ''), sozdano=str(p.get('createdDate') or ''), status=str(p.get('status') or ''), tema=ochistit(str(p.get('title') or ''), 80), otvet='')
            prev = starye.get(zid)
            if prev and prev.get('status') == o['status'] and prev.get('otvet'):
                o['otvet'] = prev['otvet']                      # статус не менялся и ответ уже читали — лишний запрос не нужен
            else:
                o['otvet'] = _otvet_microsoft(get, sub, zid)
            snimok['obrasheniya'].append(o)
        snimok['obrasheniya'].sort(key=lambda a: a['sozdano'])
    except (OshibkaChteniya, ValueError, TypeError) as e:
        snimok['oshibki']['obrasheniya'] = str(e)[:80]
        snimok['obrasheniya'] = staryj.get('obrasheniya') or []
    return snimok


def _otvet_microsoft(get, sub: str, zid: str) -> str:
    """Последний ответ Microsoft: «State: <код>; <описание>». Нет ответа или не прочитался — пусто (повторим на следующем запуске)."""
    try:
        c = _chitat(get, f'/subscriptions/{sub}/providers/Microsoft.Support/supportTickets/{zid}/communications', API_SUPPORT)
    except OshibkaChteniya:
        return ''
    itog = ''
    for x in sorted(c.get('value') or [], key=lambda a: str((a.get('properties') or {}).get('createdDate') or '')):
        p = x.get('properties') or {}
        if str(p.get('communicationDirection') or '').lower() != 'inbound':
            continue
        tx = ochistit(str(p.get('body') or ''), 4000)
        m = re.search(r'Status Description:\s*(.*?)\s*State:\s*(\w+)', tx)
        itog = f'{m.group(2)}; {m.group(1)[:160]}' if m else tx[:200]
    return itog


def _imya(sem: str) -> str:
    return IMENA.get(sem, sem)


def sravnit(staryj: dict, novyj: dict) -> list[str]:
    """Сообщения владельцу об изменениях между снимками (пусто — молчим)."""
    m = []
    for reg, k in sorted((novyj.get('kvoty') or {}).items()):
        o = (staryj.get('kvoty') or {}).get(reg)
        if o is None:
            continue
        for sem, lim in sorted(k['obychnye'].items()):
            b = o['obychnye'].get(sem, 0)
            if lim != b and (lim > 0 or b > 0):
                m.append(f'✅ Видеокарты: {reg}, {_imya(sem)} — квота {b} → {lim} ядер' + (' (одобрили; можно создавать машину)' if lim > b else ' (уменьшили)'))
        if o.get('spot') is not None and k.get('spot') is not None and k['spot'] != o['spot']:
            m.append(f'ℹ️ Spot: {reg} — квота {o["spot"]} → {k["spot"]} ядер')
    for reg, zs in sorted((novyj.get('zayavki') or {}).items()):
        prev = {z['id']: z for z in (staryj.get('zayavki') or {}).get(reg) or []}
        for z in zs:
            p = prev.get(z['id'])
            sost = STATUS_RU.get(z['sost'].lower(), z['sost'] or 'без статуса')
            ime = ', '.join(_imya(i.lower()) for i in z['imena']) or 'квота'
            if p is None and reg in (staryj.get('zayavki') or {}):
                m.append(f'ℹ️ Заявка по квоте ({reg}, {ime}): {sost}' + (f' — {z["soobshchenie"]}' if z['soobshchenie'] else ''))
            elif p is not None and p['sost'] != z['sost']:
                m.append(f'ℹ️ Заявка по квоте ({reg}, {ime}): {STATUS_RU.get(p["sost"].lower(), p["sost"])} → {sost}' + (f' — {z["soobshchenie"]}' if z['soobshchenie'] else ''))
    prev_o = {o['id']: o for o in staryj.get('obrasheniya') or []}
    for o in novyj.get('obrasheniya') or []:
        p = prev_o.get(o['id'])
        data = f"{o['sozdano'][8:10]}.{o['sozdano'][5:7]}" + (f" (№{o['nomer']})" if o.get('nomer') else '')
        if p is None:
            m.append(f'ℹ️ Новое обращение в поддержку от {data} ({o["status"]}): {o["tema"]}' + (f'. Ответ: {o["otvet"]}' if o['otvet'] else ''))
        elif p['status'] != o['status'] or (o['otvet'] and p.get('otvet') != o['otvet']):
            m.append(f'ℹ️ Обращение от {data}: {p["status"]} → {o["status"]}' + (f'. Ответ Microsoft: {o["otvet"]}' if o['otvet'] else ''))
    return m


def uchest_sboi(staryj: dict, novyj: dict) -> list[str]:
    """Счётчик сбоев чтения подряд: 3-й сбой подряд — одно сообщение; чтение восстановилось — счётчик сбрасывается молча."""
    schet = {k: int(v) for k, v in (staryj.get('sboi') or {}).items()}
    novyj['sboi'] = {k: schet.get(k, 0) + 1 for k in novyj.get('oshibki') or {}}
    return [f'❗ Проверка квот Azure: «{k}» не читается {n} дня подряд ({novyj["oshibki"][k]}). Данные по нему — прошлые.'
            for k, n in sorted(novyj['sboi'].items()) if n == SBOEV_PODRYAD]


def _direktoru(fajl: str | None, soobshcheniya: list[str], sejchas: datetime) -> None:
    """Одобрение (строка с ✅: квота стала больше нуля) — одной строкой в журнал директора (`--direktoru`), отдельно от сообщения владельцу (Z158)."""
    if not fajl:
        return
    for s in soobshcheniya:
        if s.startswith('✅'):
            os.makedirs(os.path.dirname(os.path.abspath(fajl)), exist_ok=True)
            with open(fajl, 'a', encoding='utf-8') as f:
                f.write(f'[{sejchas.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")} UTC] Azure: {s[1:].strip()}\n')


def rabota(get, sub: str, papka: str, sejchas: datetime, otpravit_fn=None, proba: bool = False, pechat=print, ochered: str | None = None, direktoru: str | None = None) -> int:
    fajl = os.path.join(papka, 'snimok.json')
    staryj = None
    if os.path.exists(fajl):
        try:
            staryj = json.load(open(fajl, encoding='utf-8'))
        except (OSError, ValueError):
            staryj = None
    novyj = sobrat(get, sub, REGIONY, staryj)
    novyj['vremya'] = sejchas.astimezone(timezone.utc).isoformat()
    if len(novyj['oshibki']) >= len(REGIONY) * 2 + 1:
        pechat('Azure не прочитался совсем: ' + '; '.join(sorted(set(novyj['oshibki'].values()))))
        return 3
    if staryj is None:
        pechat('первый снимок: сообщений нет')
        if not proba:
            _zapisat(fajl, novyj)
        return 0
    soobshcheniya = sravnit(staryj, novyj) + uchest_sboi(staryj, novyj)
    if not soobshcheniya:
        if not proba:
            _zapisat(fajl, novyj)
        return 0
    tekst = 'Azure — видеокарты и заявки\n' + '\n'.join('• ' + s for s in soobshcheniya)
    if ochered and not proba and otpravit_fn is None:
        _zapisat_tekst(ochered, tekst + '\n' + sejchas.astimezone(timezone.utc).strftime('%d.%m %H:%M UTC'))      # шлёт отдельный процесс (токен бота у него)
        _zapisat(fajl, novyj)
        _direktoru(direktoru, soobshcheniya, sejchas)
        return 0
    if proba or otpravit_fn is None:
        pechat(tekst)
        if not proba:
            _direktoru(direktoru, soobshcheniya, sejchas)
            _zapisat(fajl, novyj)              # печать = «доставлено» для ручного режима; в боевом режиме идёт ветка отправки
        return 10
    if otpravit_fn(tekst):
        _zapisat(fajl, novyj)
        _direktoru(direktoru, soobshcheniya, sejchas)
        return 0
    return 2                                    # не доставлено: снимок прежний — завтра то же сообщение


def _zapisat(fajl: str, snimok: dict) -> None:
    os.makedirs(os.path.dirname(fajl), exist_ok=True)
    tmp = fajl + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(snimok, f, ensure_ascii=False, sort_keys=True, indent=1)
    os.replace(tmp, fajl)


def _zapisat_tekst(fajl: str, tekst: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(fajl)), exist_ok=True)
    tmp = fajl + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(tekst)
    os.replace(tmp, fajl)


def otpravit_ochered(ochered: str, metka: str, otpravit_fn) -> int:
    """Второй процесс (под учёткой с токеном бота; Azure не трогает): шлёт текст из файла очереди, если он новее последней отправки (по хешу в файле metka)."""
    import hashlib
    try:
        tekst = open(ochered, encoding='utf-8').read()
    except OSError:
        return 0                                          # очереди нет — писать нечего
    h = hashlib.sha256(tekst.encode('utf-8')).hexdigest()
    try:
        if open(metka, encoding='utf-8').read().strip() == h:
            return 0                                      # это сообщение уже ушло
    except OSError:
        pass
    if not tekst.strip():
        return 0
    if not otpravit_fn(tekst):
        return 2
    _zapisat_tekst(metka, h)
    return 0


def get_azure(env=os.environ):
    """(get, подписка): get(путь, api) → (HTTP-код, JSON). Только GET; ключ не печатается."""
    try:
        b = urllib.parse.urlencode(dict(grant_type='client_credentials', client_id=env['AZURE_CLIENT_ID'], client_secret=env['AZURE_CLIENT_SECRET'],
                                        scope='https://management.azure.com/.default')).encode()
        tok = json.load(urllib.request.urlopen(f"https://login.microsoftonline.com/{env['AZURE_TENANT_ID']}/oauth2/v2.0/token", b, timeout=30))['access_token']
    except (KeyError, urllib.error.URLError, ValueError, OSError) as e:
        raise SystemExit(f'ключ Azure не получен: {type(e).__name__}')

    def get(put, api):
        url = 'https://management.azure.com' + put + ('&' if '?' in put else '?') + 'api-version=' + api
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers={'Authorization': 'Bearer ' + tok}), timeout=60)
            return r.status, json.loads(r.read() or b'{}')
        except urllib.error.HTTPError as x:
            return x.code, {}
        except (urllib.error.URLError, OSError, ValueError):
            return 0, {}
    return get, env['AZURE_SUBSCRIPTION_ID']


def main(argv=None, get=None, sub=None, otpravit_fn=None, sejchas=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--state', default=os.path.expanduser('~/.local/state/remlab-kvoty'))
    ap.add_argument('--tg-token-file', default=None, help='файл токена бота; без него текст — в stdout, код 10')
    ap.add_argument('--ochered', default=None, help='файл очереди: сообщение кладётся сюда, отправляет другой процесс (--otpravit-ochered)')
    ap.add_argument('--otpravit-ochered', default=None, help='только отправить файл очереди (Azure не читается); нужен --tg-token-file и --metka')
    ap.add_argument('--metka', default=None, help='файл с хешем последнего отправленного (для --otpravit-ochered)')
    ap.add_argument('--direktoru', default=None, help='журнал директора: при одобрении (квота стала больше нуля) туда добавляется строка (Z158)')
    ap.add_argument('--proba', action='store_true', help='прочитать и показать, ничего не записывать и не отправлять')
    a = ap.parse_args(argv)
    if a.otpravit_ochered and not (a.tg_token_file and a.metka):
        print('--otpravit-ochered требует --tg-token-file и --metka')
        return 2
    if get is None and not a.otpravit_ochered:
        get, sub = get_azure()
    if otpravit_fn is None and a.tg_token_file and not a.proba:
        import svodka_otpravit as O
        import svodka_sutki as S
        try:
            token = open(a.tg_token_file, encoding='utf-8').read().strip()
        except OSError:
            print('токен бота не прочитан')
            return 2

        def otpravit_fn(t):
            return O.otpravit(O.net_urllib, token, S._ekr(t), t)
    if a.otpravit_ochered:
        return otpravit_ochered(a.otpravit_ochered, a.metka, otpravit_fn)
    return rabota(get, sub, a.state, sejchas or datetime.now(timezone.utc), None if a.ochered else otpravit_fn, a.proba, ochered=a.ochered, direktoru=a.direktoru)


if __name__ == '__main__':
    sys.exit(main())
