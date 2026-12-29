#!/usr/bin/env python3
"""Z182-n2 · снимок расхода: ОДИН читатель Azure раз в час, бот читает только файл (владелец, тема №6, 28.12: «синхронизация раз в час,
по состоянию на такое-то время, без ошибок частых запросов»; план ~/remlab-logs/T-20261228-z182/plan-bot.md).

ЧТО ДЕЛАЕТ. Раз в час (таймер `remlab-snimok-raskhoda.timer`, пользователь `remlab-guard`, ключ сторожа — только чтение) делает ДВА запроса к Azure:
Resource Graph (что запущено) и Cost Management (счёт по дням и сервисам за 8 суток), плюс по одному чтению времени старта работающей машины.
Складывает всё в `raskhod-snimok.json` (рядом с состоянием бота) атомарно. Бот при нажатии кнопок в Azure НЕ ходит — берёт файл и пишет «по состоянию на ЧЧ:ММ».

РАСЧЁТНЫЙ расход (не счёт Azure, который опаздывает до суток):
  • GPT («Foundry Models») — наш журнал вызовов (токены × цены), как у сторожа: точно;
  • машины — часы работы (от 00:00 UTC или от старта) × цена часа из таблицы сторожа; не меньше того, что уже виден в счёте;
  • остальные сервисы — СТАВКА последнего закрытого дня из счёта × доля суток, не меньше уже виденного в счёте (фиксированные по времени сервисы стоят каждый
    день одинаково; по объёму — приближённо, это помечено в файле как `stavka`);
  • прошлые дни — наш расчёт на конец того дня, если он у нас записан (`dni_raschet`), иначе строка счёта Azure (`schet`).
Каждое число в файле несёт `metod` — экран его показывает, ничего не выдаётся за точное, чем не является.
Ошибка Azure (429 и др.) — прежние данные остаются, `sobrano` не меняется, пишутся `popytka`, `oshibka` и счётчики запросов.

  python3 snimok_raskhoda.py --once      # один обход (таймер); печатает одну строку итога, секретов не печатает
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'storozh'))
import chto_zapushcheno as CZ  # noqa: E402
import nagruzka_mashin as NM  # noqa: E402

SNIMOK_FAJL = os.environ.get('GUARD_SNIMOK') or os.path.join(os.environ.get('GUARD_STATE') or '/var/lib/remlab-guard', 'raskhod-snimok.json')
VERSIYA = 1
DNEJ = 7                    # сегодня + 6 прошлых — «7 дней» на экране
DNEJ_ZAPROSA = 8            # счёт читаем за 8 суток: запас на смену дня
HRANIM_DNEJ = 21            # наш расчёт прошлых дней храним столько суток
STAROST_DANNYH_S = 2 * 3600 + 600   # старше — экран пишет «данные устарели»
ARM = CZ.ARM
NACHALO_PERIODA = date(2026, 12, 21)          # старт кредита (владелец TG 5929/5930): «весь период» считаем отсюда

# Владелец 29.12 (TG 844/846): расход считаем САМИ — потребление × тарифы, а не по счёту Azure (он опаздывает). Службы с постоянной ценой часа — по тарифу,
# часы с 00:00 UTC. Тарифы — розничный прайс Azure (Швеция, Linux), СВЕРЕНЫ со счётом закрытых суток 28.12 до цента:
# API Management Developer 0,0658 × 24 = 1,58 · AI Search Basic 0,101 × 24 = 2,42 · App Service B3 Linux 0,071 × 24 = 1,70 ·
# Container Registry Premium 1,6666/сут + Basic 0,1666/сут = 0,0763 в час (1,83 + хранение) · Front Door Standard 35/мес ÷ (24 × 31) = 0,04704 ·
# PostgreSQL Flexible Server 2 vCore (D2ds_v5) 0,187 + диск 0,0059 (остаток до счёта 28.12) = 0,193 · Managed Redis Balanced B3 0,068 × 2 узла (высокая доступность) = 0,136.
# Службы с платой по использованию (GPT, хранилище, чтение листов, функции) — не здесь: GPT — по журналу токенов, остальные — по ставке закрытого дня.
TARIF_SLUZHB = {'API Management': 0.0658, 'Azure Cognitive Search': 0.101, 'Azure App Service': 0.071,
                'Container Registry': round(1.6666 / 24 + 0.1666 / 24, 4), 'Azure Front Door Service': round(35.0 / (24 * 31), 5),
                'Azure Database for PostgreSQL': 0.193, 'Redis Cache': 0.136}

# цена часа машины, долл.; размеры CPU — один источник со сторожем (remlab_guard.CPU_RAZMERY); прочие размеры — не считаем сами (ставка по счёту)
try:
    import remlab_guard as _RG
    CENA_CHASA = dict(_RG.CPU_RAZMERY)
except Exception:  # noqa: BLE001 — без сторожа рядом (тест вне /opt) — свой короткий список
    CENA_CHASA = {'Standard_D8as_v5': 0.368, 'Standard_D16as_v5': 0.736, 'Standard_D32as_v5': 1.472}
CENA_CHASA.setdefault('Standard_D2as_v5', 0.092)      # z155-stend: прайс Azure 0,092 в час (1/8 от D16as_v5)

METOD_PODPISI = {'zhurnal': 'по нашему журналу', 'chasy': 'часы × цена', 'tarif': 'тариф × часы', 'stavka': 'по ставке последнего дня', 'raschet': 'наш расчёт',
                 'schet': 'по счёту Azure', 'net': 'нет данных'}


def utc_iz(s: str) -> datetime:
    return datetime.strptime(s, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)


def utc_stroka(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


# ── чтение Azure: Cost Management по дням ───────────────────────────────────────────────────────────────────────────
def schet_po_dnyam(az, oblast: str, now: datetime) -> dict:
    """{ГГГГ-ММ-ДД: {служба Azure: долл. CostUSD}} за последние 8 суток (UTC). Один запрос, при 429 — повторы CZ.povtor (3 попытки, ≤20 с).
    Не 200 → CZ.NeChitaetsya с кодом."""
    spat = getattr(az, 'spat', None) or __import__('time').sleep
    dnej_zaprosa = max(DNEJ_ZAPROSA, (now.astimezone(timezone.utc).date() - NACHALO_PERIODA).days + 1)     # весь период с 21.12, не только 8 суток
    nachalo = (now.astimezone(timezone.utc) - timedelta(days=dnej_zaprosa - 1)).strftime('%Y-%m-%dT00:00:00Z')
    konec = now.astimezone(timezone.utc).strftime('%Y-%m-%dT23:59:59Z')
    telo = {'type': 'ActualCost', 'timeframe': 'Custom', 'timePeriod': {'from': nachalo, 'to': konec},
            'dataset': {'granularity': 'Daily',
                        'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}, 'usd': {'name': 'CostUSD', 'function': 'Sum'}},
                        'grouping': [{'type': 'Dimension', 'name': 'ServiceName'}]}}
    st, d = CZ.povtor(lambda: az.zapros('POST', ARM, f'{oblast}/providers/Microsoft.CostManagement/query?api-version=2024-08-01', telo), spat)
    if st != 200:
        raise CZ.NeChitaetsya(f'счёт Azure не ответил (код {st})')
    cols = [c['name'] for c in (d.get('properties') or {}).get('columns') or []]
    out: dict = {}
    for row in (d.get('properties') or {}).get('rows') or []:
        z = dict(zip(cols, row))
        usd = z.get('CostUSD')
        cena = float(usd if usd is not None else (z.get('Cost') or z.get('PreTaxCost') or 0))
        u = str(int(z.get('UsageDate') or 0))
        if len(u) != 8:
            continue
        den = f'{u[:4]}-{u[4:6]}-{u[6:]}'
        sl = out.setdefault(den, {})
        sl[z.get('ServiceName') or '?'] = sl.get(z.get('ServiceName') or '?', 0.0) + cena
    return out


# ── расчёт ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def chasy_mashiny(r: dict, now: datetime) -> float:
    """Часов работы машины СЕГОДНЯ (UTC): от 00:00 или от старта, если он позже. Старт неизвестен — с 00:00 (в сторону «не меньше»)."""
    nach = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    s = r.get('s') or r.get('start')
    if s:
        try:
            t = datetime.fromisoformat(str(s).replace('Z', '+00:00')).astimezone(timezone.utc)
            nach = max(nach, t)
        except ValueError:
            pass
    return max((now.astimezone(timezone.utc) - nach).total_seconds() / 3600.0, 0.0)


def raschet_mashin(resursy: list[dict], now: datetime) -> tuple[float | None, list[str]]:
    """(сумма за сегодня по РАБОТАЮЩИМ сейчас машинам с известной ценой часа, названия машин без известной цены). Нет ни одной — (None, [...])."""
    summa, est, bez = 0.0, False, []
    for r in resursy:
        if r.get('type') != 'microsoft.compute/virtualmachines' or CZ.razryad(r) != 'rabotaet':
            continue
        cena = CENA_CHASA.get(r.get('razmer') or '')
        if cena is None:
            bez.append(r.get('name') or '?')
            continue
        est = True
        summa += cena * chasy_mashiny(r, now)
    return (summa if est else None), bez


def stavka_mashin_sejchas(resursy: list[dict]) -> float:
    """Сумма цен часа РАБОТАЮЩИХ сейчас машин с известной ценой, долл./ч."""
    return sum(CENA_CHASA[r.get('razmer') or ''] for r in resursy
               if r.get('type') == 'microsoft.compute/virtualmachines' and CZ.razryad(r) == 'rabotaet' and (r.get('razmer') or '') in CENA_CHASA)


def nakopit_mashiny(prev: dict | None, resursy: list[dict], now: datetime, mash_chasy: float | None) -> dict:
    """Накопленный расход машин за сегодня: к прежнему итогу прибавляем (средняя ставка прошлого и этого обхода) × прошедшее время. Так смена размера посреди дня
    (cpu1 D16 → D32 в 18:40) не обнуляет часы: после перезапуска «старт» новый, а деньги за часы до него уже записаны. Нет записи за сегодня — берём «часы × цена»."""
    segodnya = now.astimezone(timezone.utc).strftime('%Y-%m-%d')
    stavka = stavka_mashin_sejchas(resursy)
    p = (prev or {}).get('mash_nakopl') or {}
    if p.get('den') == segodnya and p.get('ts'):
        try:
            dt = (now.astimezone(timezone.utc) - datetime.fromisoformat(str(p['ts']).replace('Z', '+00:00'))).total_seconds() / 3600.0
        except ValueError:
            dt = 0.0
        dt = min(max(dt, 0.0), 2.5)
        usd = float(p.get('usd') or 0) + (float(p.get('stavka_chas') or 0) + stavka) / 2.0 * dt
    else:
        usd = float(mash_chasy or 0)
    return {'den': segodnya, 'ts': utc_stroka(now), 'usd': round(max(usd, float(mash_chasy or 0)), 4), 'stavka_chas': round(stavka, 4)}


def stavka_poslednego_dnya(schet: dict, imya: str, segodnya: str) -> float | None:
    """Ставка = счёт Azure за ближайший к сегодняшнему закрытый день, где сервис есть (и день не нулевой). Нет такого — None."""
    for d in sorted((x for x in schet if x < segodnya), reverse=True):
        v = (schet[d] or {}).get(imya)
        if v is not None and v > 0.005:
            return float(v)
    return None


def period_itogo(schet: dict, prev_raschet: dict, servisy: dict, segodnya: str) -> dict:
    """Весь период с 21.12: по каждому дню — наш расчёт (сегодня — из servisy; прошлые — запись прежних снимков), нет записи — закрытый день по счёту.
    {'ot': ДАТА, 'itogo': долл., 'dnej_nash': сколько дней нашим расчётом, 'dnej_schet': сколько по счёту}."""
    itog, nash, po_schetu = 0.0, 0, 0
    d = NACHALO_PERIODA
    konec = date.fromisoformat(segodnya)
    while d <= konec:
        k = d.isoformat()
        if k == segodnya:
            itog += sum(float((v['dni'].get(k) or {}).get('usd') or 0) for v in servisy.values())
            nash += 1
        elif prev_raschet.get(k):
            itog += sum(float(x) for x in prev_raschet[k].values())
            nash += 1
        else:
            itog += sum(float(x) for x in (schet.get(k) or {}).values())
            po_schetu += 1
        d += timedelta(days=1)
    return {'ot': NACHALO_PERIODA.isoformat(), 'itogo': round(itog, 4), 'dnej_nash': nash, 'dnej_schet': po_schetu}


def sobrat(prev: dict | None, schet: dict, resursy: list[dict], gpt_po_dnyam: dict, now: datetime) -> dict:
    """Чистая сборка снимка. `gpt_po_dnyam` — {ГГГГ-ММ-ДД: долл. или None} по нашему журналу; `prev` — прошлый снимок (для нашего расчёта прошлых дней)."""
    segodnya = now.astimezone(timezone.utc).strftime('%Y-%m-%d')
    dni = [(now.astimezone(timezone.utc).date() - timedelta(days=i)).isoformat() for i in range(DNEJ - 1, -1, -1)]
    dolya = (now.astimezone(timezone.utc).hour + now.astimezone(timezone.utc).minute / 60.0) / 24.0
    prev_raschet = dict((prev or {}).get('dni_raschet') or {})
    mash, mash_bez = raschet_mashin(resursy, now)
    mash_nakopl = nakopit_mashiny(prev, resursy, now, mash)
    if mash is not None:
        mash = mash_nakopl['usd']
    imena = sorted({k for d in schet.values() for k in d} | {CZ.GPT_SLUZHBA}, key=lambda x: x)
    servisy: dict = {}
    for imya in imena:
        po_dnyam: dict = {}
        for d in dni:
            sch = (schet.get(d) or {}).get(imya)
            if d == segodnya:
                if imya == CZ.GPT_SLUZHBA and gpt_po_dnyam.get(d) is not None:
                    po_dnyam[d] = {'usd': round(float(gpt_po_dnyam[d]), 4), 'metod': 'zhurnal'}
                    continue
                if imya == 'Virtual Machines' and mash is not None:
                    po_dnyam[d] = {'usd': round(max(mash, float(sch or 0)), 4), 'metod': 'chasy'}
                    continue
                tarif = TARIF_SLUZHB.get(imya)
                if tarif is not None:
                    chasy = now.astimezone(timezone.utc).hour + now.astimezone(timezone.utc).minute / 60.0
                    po_dnyam[d] = {'usd': round(tarif * chasy, 4), 'metod': 'tarif'}
                    continue
                st = stavka_poslednego_dnya(schet, imya, segodnya)
                if st is not None:
                    po_dnyam[d] = {'usd': round(max(st * dolya, float(sch or 0)), 4), 'metod': 'stavka'}
                elif sch is not None:
                    po_dnyam[d] = {'usd': round(float(sch), 4), 'metod': 'schet'}
                continue
            if imya == CZ.GPT_SLUZHBA and gpt_po_dnyam.get(d):
                po_dnyam[d] = {'usd': round(float(gpt_po_dnyam[d]), 4), 'metod': 'zhurnal'}
                continue
            moj = (prev_raschet.get(d) or {}).get(imya)
            if moj is not None:
                po_dnyam[d] = {'usd': round(float(moj), 4), 'metod': 'raschet'}
            elif sch is not None:
                po_dnyam[d] = {'usd': round(float(sch), 4), 'metod': 'schet'}
        if po_dnyam:
            servisy[imya] = {'nazvanie': CZ.imya_servisa(imya), 'dni': po_dnyam}
    # наш расчёт сегодняшнего дня — в историю (последняя запись дня остаётся итогом дня)
    prev_raschet[segodnya] = {k: v['dni'][segodnya]['usd'] for k, v in servisy.items() if segodnya in v['dni']}
    for d in sorted(prev_raschet)[:-HRANIM_DNEJ]:
        prev_raschet.pop(d, None)
    rabotaet = []
    for r in resursy:
        if CZ.razryad(r) != 'rabotaet':
            continue
        t = r.get('type', '')
        rabotaet.append({'imya': r.get('name') or '?', 'tip': t, 'podpis': (CZ.RABOTAET.get(t) or ('', ()))[0] or t,
                         'razmer': r.get('razmer') or '', 'kolvo': r.get('kolvo') or 1, 'usd_chas': CENA_CHASA.get(r.get('razmer') or '')})
    period = period_itogo(schet, prev_raschet, servisy, segodnya)
    return {'v': VERSIYA, 'sobrano': utc_stroka(now), 'dni': dni, 'segodnya': segodnya, 'servisy': servisy, 'rabotaet': rabotaet, 'period': period,
            'mashiny_bez_ceny': mash_bez, 'dni_raschet': prev_raschet, 'mash_nakopl': mash_nakopl,
            'schet_azure_segodnya': round(sum(float(v) for v in (schet.get(segodnya) or {}).values()), 4),
            'popytka': utc_stroka(now), 'oshibka': None}


def obnovit(az, sub: str, oblast: str, now: datetime, prev: dict | None, zhurnal_gpt: str | None, chitat_resursy=None) -> dict:
    """Один обход: Resource Graph + время старта работающих машин + счёт по дням. При сбое — прежний снимок с отметкой ошибки (данные не стираем)."""
    schetchik = {'zaprosov': 0, 'r429': 0, 'oshibok': 0}
    obernut = _SchetchikAzure(az, schetchik)
    try:
        rs = (chitat_resursy or CZ.resursy)(obernut, sub)
        CZ.dochitat(obernut, rs, sub, now)           # время старта работающих машин (чтение журнала действий); остальное — как в «Что запущено»
        schet = schet_po_dnyam(obernut, oblast, now)
        gpt = {}
        if zhurnal_gpt:
            for i in range(DNEJ):
                d = now.astimezone(timezone.utc).date() - timedelta(days=i)
                gpt[d.isoformat()] = CZ.gpt_za_den(zhurnal_gpt, d)
        sn = sobrat(prev, schet, rs, gpt, now)
        sn['nagruzka'] = NM.sobrat(obernut, ARM, rs, now, CENA_CHASA, lambda r: CZ.razryad(r) == 'rabotaet')   # Z182-n4: процессор машин за сутки; размер не меняем
        sn['nagruzka_sobrano'] = utc_stroka(now)
        sn['azure'] = schetchik
        return sn
    except (CZ.NeChitaetsya, OSError, ValueError, KeyError) as e:
        sn = dict(prev or {'v': VERSIYA, 'sobrano': None, 'servisy': {}, 'rabotaet': [], 'dni': [], 'dni_raschet': {}})
        sn['popytka'] = utc_stroka(now)
        sn['oshibka'] = str(e)[:200]
        sn['azure'] = schetchik
        return sn


class _SchetchikAzure:
    """Обёртка клиента: считает запросы и ответы 429 (для файла и экрана), остальное пробрасывает как есть."""

    def __init__(self, az, schetchik: dict):
        self._az, self._s = az, schetchik
        self.spat = getattr(az, 'spat', None)

    def zapros(self, method, base, path, body=None):
        st, d = self._az.zapros(method, base, path, body)
        self._s['zaprosov'] += 1
        if st == 429:
            self._s['r429'] += 1
        elif st >= 400:
            self._s['oshibok'] += 1
        return st, d

    def __getattr__(self, name):
        return getattr(self._az, name)


# ── файл ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def chitat(put: str = SNIMOK_FAJL) -> dict | None:
    try:
        with open(put, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get('v') == VERSIYA else None


def zapisat(put: str, sn: dict) -> None:
    papka = os.path.dirname(put) or '.'
    fd, tmp = tempfile.mkstemp(prefix='.raskhod-', suffix='.tmp', dir=papka)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(sn, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, put)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def zasev(prev: dict | None, usd: float, stavka_chas: float, now: datetime) -> dict:
    """Разовая запись накопленного расхода машин за сегодня (когда бот ставят посреди дня и машина меняла размер: журнал не отдаёт время перезапуска).
    `usd` — сколько машины потратили с 00:00 UTC до `now` (часы × цена по каждому размеру), `stavka_chas` — цена часа сейчас."""
    sn = dict(prev or {'v': VERSIYA, 'sobrano': None, 'servisy': {}, 'rabotaet': [], 'dni': [], 'dni_raschet': {}})
    sn['mash_nakopl'] = {'den': now.astimezone(timezone.utc).strftime('%Y-%m-%d'), 'ts': utc_stroka(now), 'usd': round(float(usd), 4), 'stavka_chas': round(float(stavka_chas), 4)}
    return sn


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if '--zasev' in argv:                 # --zasev <долл. за сегодня> <цена часа сейчас>: только запись в файл снимка, в Azure не ходит
        i = argv.index('--zasev')
        sn = zasev(chitat(SNIMOK_FAJL), float(argv[i + 1].replace(',', '.')), float(argv[i + 2].replace(',', '.')), datetime.now(timezone.utc))
        zapisat(SNIMOK_FAJL, sn)
        print('zasev: mash_nakopl=%s' % sn['mash_nakopl'])
        return 0
    if '--once' not in argv:
        print(__doc__)
        return 0
    import klyuch_bot as B       # ключ и клиент Azure — те же, что у бота: чтение узким ключом сторожа
    uz = B.uzkij_iz_fajla(B.KLYUCH_FILE)
    if not uz:
        print('ключа у сторожа нет — снимок не обновлён')
        return 2
    az = B.Azure(uz['tenant'], uz['client'], uz['secret'], B.http, __import__('time').sleep)
    sub = uz['sub']
    oblast = f'/subscriptions/{sub}' if uz['cost'] == 'subscription' else f'/subscriptions/{sub}/resourceGroups/{B.os.environ.get("GUARD_GROUPS", "RemLab").split(",")[0]}'
    now = datetime.now(timezone.utc)
    sn = obnovit(az, sub, oblast, now, chitat(SNIMOK_FAJL), B.ZHURNAL_RASHODA)
    zapisat(SNIMOK_FAJL, sn)
    print('snimok: sobrano=%s popytka=%s zaprosov=%s r429=%s oshibka=%s' % (sn.get('sobrano'), sn.get('popytka'), (sn.get('azure') or {}).get('zaprosov'),
                                                                        (sn.get('azure') or {}).get('r429'), sn.get('oshibka') or '-'))
    return 0 if not sn.get('oshibka') else 1


if __name__ == '__main__':
    sys.exit(main())
