"""Z182-n2 · экран «📊 Статистика» нового бота расходов: только чтение файла `raskhod-snimok.json` (его раз в час пишет snimok_raskhoda.py).
Бот при нажатии в Azure НЕ ходит (владелец, тема №6, 28.12, TG 19:28 «489–491 ок»). Макет — ~/remlab-logs/T-20261228-z182/plan-bot.md § 2.1.

Правила экрана: первая строка всегда «по состоянию на ДД.ММ ЧЧ:ММ» (Лондон); число с «≈» — наш расчёт (журнал, часы×цена, ставка дня), без «≈» — счёт Azure;
данные старше 2 ч 10 мин — красная строка «устарели» с причиной; файла нет — честное «данных ещё нет», не нули."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chtenie_raskhod as CHR  # noqa: E402
import chto_zapushcheno as CZ  # noqa: E402
import snimok_raskhoda as SN  # noqa: E402

try:
    from zoneinfo import ZoneInfo
    LONDON = ZoneInfo('Europe/London')
except Exception:  # noqa: BLE001
    LONDON = timezone.utc

DNI = ('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')
KNOPKA_SERVISOV_V_RYADU = 2
MAKS_KNOPOK_SERVISOV = 8
CB_SERVIS = 'st:'          # callback_data карточки сервиса: «st:<служба Azure>»


def london(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return SN.utc_iz(s).astimezone(LONDON)
    except ValueError:
        return None


def kogda(t: datetime | None) -> str:
    return t.strftime('%d.%m %H:%M') if t else '—'


def chislo(x: float | None, metod: str | None) -> str:
    """Деньги: «≈31» (наш расчёт) или «31,2» (счёт); меньше цента — «0»."""
    if x is None:
        return '—'
    if x < 0.005:
        return '0'
    sheta = (metod or '') == 'schet'
    if sheta:
        return f'{x:.2f}'.replace('.', ',')
    return '≈' + (f'{x:.0f}' if x >= 10 else f'{x:.1f}'.replace('.', ','))


def summa_dnej(sv: dict, dni: list[str]) -> float:
    return sum(float((sv['dni'].get(d) or {}).get('usd') or 0) for d in dni)


def porjadok(sn: dict) -> list[tuple[str, dict]]:
    """Сервисы по убыванию расхода за 7 дней; нулевые за 7 дней — в конце."""
    dni = sn.get('dni') or []
    return sorted((sn.get('servisy') or {}).items(), key=lambda kv: -summa_dnej(kv[1], dni))


def ustarel(sn: dict, sejchas: datetime) -> bool:
    t = SN.utc_iz(sn['sobrano']) if sn.get('sobrano') else None
    return t is None or (sejchas.astimezone(timezone.utc) - t).total_seconds() > SN.STAROST_DANNYH_S


def shapka(sn: dict, sejchas: datetime) -> list[str]:
    t = london(sn.get('sobrano'))
    s = [f'📊 Статистика расхода', f'по состоянию на {kogda(t)} (Лондон) · обновляется раз в час']
    if ustarel(sn, sejchas):
        pr = london(sn.get('popytka'))
        s.append(f'❗ Данные устарели: последний успешный сбор {kogda(t)}; последняя попытка {kogda(pr)}'
                 + (f' — {sn["oshibka"]}' if sn.get('oshibka') else ' — молчит') + '. Скажите директору.')
    elif sn.get('oshibka'):
        s.append(f'ℹ️ Последняя попытка обновить ({kogda(london(sn.get("popytka")))}) не удалась: {sn["oshibka"]}. Показываю прежние данные.')
    return s


SEM_NUZHNO = 7             # Z182-n4 п.3: ступень Microsoft 50 000 — 7 разных сервисов, каждый ≥ 1 долл. КАЖДЫЙ день 60 дней подряд (владелец TG 6634/6987)
SEM_POROG_USD = 1.0
ETAP_VYVODA = {'prostoj': '→ простаивает: можно меньше', 'ne_spravlyaetsya': '→ не справляется: нужно больше', 'norma': '→ в норме'}


def yadra_slovo(n: int) -> str:
    return 'ядро' if n % 10 == 1 and n % 100 != 11 else ('ядра' if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else 'ядер')


def korotko_razmer(r: str | None) -> str:
    return (r or '?').replace('Standard_', '')


def sem_servisov_stroki(sn: dict) -> list[str]:
    """«N из 7 ≥ 1 долл. за вчера»; меньше 7 — ❗ (память: feedback-azure-7-servisov). Вчера — наш расчёт на конец дня или счёт Azure (он опаздывает), по числу из снимка."""
    dni = sn.get('dni') or []
    if len(dni) < 2:
        return []
    vch = dni[-2]
    est, nizhe = [], []
    for _imya, sv in porjadok(sn):
        z = sv['dni'].get(vch) or {}
        if z.get('usd') is None:
            continue
        (est if float(z['usd']) >= SEM_POROG_USD else nizhe).append((sv['nazvanie'], float(z['usd'])))
    n = len(est)
    s = ['', f'{"✅" if n >= SEM_NUZHNO else "❗"} Сервисов Azure ≥ 1 долл. за вчера ({vch[8:10]}.{vch[5:7]}): {n} из {SEM_NUZHNO} (нужно {SEM_NUZHNO} каждый день — ступень 50 000)']
    if est:
        s.append('Есть: ' + ' · '.join(f'{nm} {d2(v)}' for nm, v in est))
    if n < SEM_NUZHNO and nizhe:
        s.append('Не дотянули (ближайшие): ' + ' · '.join(f'{nm} {d2(v)}' for nm, v in sorted(nizhe, key=lambda x: -x[1])[:3]))
    return s


def nagruzka_stroki(sn: dict) -> list[str]:
    """Z182-n4 п.2: машины по нагрузке за сутки (процессор), «можно меньше / нужно больше» с ценой; размер сам не меняется. Старого снимка без поля — блока нет."""
    nl = sn.get('nagruzka')
    if nl is None:
        return []
    s = ['', '⚙️ Машины по нагрузке (процессор за сутки)']
    if not nl:
        s.append('• работающих машин сейчас нет — оценивать нечего')
    for z in nl:
        nm = f'{z.get("imya")} ({korotko_razmer(z.get("razmer"))}' + (f', {z["yadra"]} {yadra_slovo(z["yadra"])}' if z.get('yadra') else '') + ')'
        v = z.get('vyvod')
        if v in ('net', 'malo', 'ne_smotrel') or 'p95' not in z:
            prich = {'ne_smotrel': 'не смотрел (много машин)', 'net': 'метрик нет' + (f' ({z["oshibka"]})' if z.get('oshibka') else '')}.get(v, f'данных мало ({z.get("n", 0)} из 96 точек за сутки)')
            s.append(f'• {nm}: {prich} — вывода нет')
            continue
        s.append(f'• {nm}: в среднем {z["sred"]:.0f} %, 95 % времени не выше {z["p95"]:.0f} %, пик {z["pik"]:.0f} %')
        t = '  ' + ETAP_VYVODA.get(v, '→ ?')
        if z.get('cel') and z.get('usd_chas') is not None and z.get('usd_chas_cel') is not None:
            r = z.get('raznica_usd_sutki') or 0.0
            t += (f' — {korotko_razmer(z["cel"])}: {d2(z["usd_chas_cel"])} долл./ч вместо {d2(z["usd_chas"])}'
                  f' (≈ {"−" if r < 0 else "+"}{d2(abs(r))} долл. в сутки при работе круглые сутки)')
        elif v in ('prostoj', 'ne_spravlyaetsya'):
            t += (' — этого размера нет в таблице цен, цену и ступень не считаю' if z.get('usd_chas') is None else ' — ступени ' + ('ниже' if v == 'prostoj' else 'выше') + ' в таблице цен нет')
        s.append(t)
    s.append('Смотрю только процессор (память, диск, сеть — нет); размер сам не меняю, решает владелец.')
    return s


def ekran(sn: dict | None, sejchas: datetime, vnesh: dict | None = None, mesyac: list[str] | None = None) -> str:
    if not sn or not sn.get('sobrano'):
        return '\n'.join(vorota_stroki(vnesh, sejchas) + ['📊 Статистика расхода',
                'Данных ещё нет: снимок расхода сторож собирает раз в час, первого пока не было. Подождите до следующего часа или скажите директору.']
                         + ([''] + ['Salad — ' + salad_stroka(vnesh, sejchas), 'Clore — ' + clore_stroka(vnesh, sejchas), 'API чтения — ' + CHR.stroka(vnesh, sejchas)] if vnesh else []))
    dni = sn.get('dni') or []
    seg, vch = (dni[-1] if dni else None), (dni[-2] if len(dni) > 1 else None)
    strok = vorota_stroki(vnesh, sejchas) + shapka(sn, sejchas) + ['']
    rab = sn.get('rabotaet') or []
    strok.append('Сейчас работает:')
    if rab:
        for r in rab[:8]:
            strok.append(f'• {r.get("podpis") or r.get("tip")}: {r.get("imya")}' + (f' ({r["razmer"]})' if r.get('razmer') else ''))
        if len(rab) > 8:
            strok.append(f'• и ещё {len(rab) - 8}')
    else:
        strok.append('• ничего платного по часам не идёт')
    # Владелец TG 608/708 (29.12): у КАЖДОГО периода общая сумма жирной первой строкой, расшифровка ниже. ≈ — наш расчёт, без ≈ — счёт Azure.
    vs = {'seg': 0.0, 'vch': 0.0, 'ned': 0.0}
    sp: dict = {'seg': [], 'vch': [], 'ned': []}
    nuli = 0
    for imya, sv in porjadok(sn):
        z, v, n = sv['dni'].get(seg) or {}, sv['dni'].get(vch) or {}, summa_dnej(sv, dni)
        zz, vv = float(z.get('usd') or 0), float(v.get('usd') or 0)
        vs['seg'] += zz
        vs['vch'] += vv
        vs['ned'] += n
        if n < 0.005:
            nuli += 1
            continue
        for k, x, metod in (('seg', zz, z.get('metod')), ('vch', vv, v.get('metod')), ('ned', n, 'raschet')):
            if x >= 0.005:
                sp[k].append((x, f'• {sv["nazvanie"]} — {chislo(x, metod)}'))
    for k, nazv in (('seg', f'Сегодня ({seg[8:10]}.{seg[5:7]}, пока не весь день)' if seg else 'Сегодня'),
                    ('vch', f'Вчера ({vch[8:10]}.{vch[5:7]})' if vch else 'Вчера'), ('ned', f'За {len(dni)} дн.')):
        strok += ['', f'**{nazv} — всего ≈{vs[k]:.0f} долл.**'] + [t for _x, t in sorted(sp[k], key=lambda p: -p[0])]
    if nuli:
        strok.append(f'(без расхода за {len(dni)} дн.: {nuli} сервисов)')
    pr = sn.get('period') or {}
    if pr.get('itogo') is not None:
        strok += ['', f'**Весь период с {pr["ot"][8:10]}.{pr["ot"][5:7]} — всего ≈{float(pr["itogo"]):.0f} долл.**']
    strok.append('≈ — наш расчёт: часы работы × тариф, GPT по журналу токенов; без ≈ — счёт Azure (он опаздывает до суток).')
    strok += mesyac or []
    strok += sem_servisov_stroki(sn) + nagruzka_stroki(sn)
    strok += ['', 'Salad — ' + salad_stroka(vnesh, sejchas), 'Clore — ' + clore_stroka(vnesh, sejchas), 'API чтения — ' + CHR.stroka(vnesh, sejchas), '(Salad и Clore считает отдельный счётчик раз в 10 минут; в суммах выше они не входят)']
    a = sn.get('azure') or {}
    nash, schet_s = float(vs['seg']), float(sn.get('schet_azure_segodnya') or 0)
    rash = (f'; расхождение {abs(nash - schet_s) / nash * 100:.0f} %' if nash > 0.005 else '')
    strok += ['', 'Сверка со счётом Azure за сегодня (он опаздывает до суток): ' + f'{schet_s:.2f}'.replace('.', ',') + rash + ' — только проверка, главное число — наш расчёт.']
    if a:
        strok.append(f'Запросов к Azure в последнем обходе: {a.get("zaprosov", 0)}, ответов «слишком часто»: {a.get("r429", 0)}.')
    if sn.get('mashiny_bez_ceny'):
        strok.append('Цены часа нет у машин: ' + ', '.join(sn['mashiny_bez_ceny'][:4]) + ' — их считаю по счёту.')
    return '\n'.join(strok)


PREDEL_SUTOK_VLADELCU = 80.0       # ❗ владельцу, когда расход за сегодня по всем службам дошёл до этого (TG 870, ❓536); остановки платного — только по его слову


def segodnya_po_tarifam(sn: dict | None, sejchas: datetime) -> tuple[float, list[tuple[float, str]], str] | None:
    """(расход за сегодня по нашему расчёту, три самых дорогих сервиса, день снимка) — или None: снимка нет, он устарел или не за сегодняшний день (UTC)."""
    if not sn or not sn.get('sobrano') or ustarel(sn, sejchas):
        return None
    dni = sn.get('dni') or []
    sejchas_den = sejchas.astimezone(timezone.utc).strftime('%Y-%m-%d')
    if not dni or dni[-1] != sejchas_den:
        return None
    sp = [(float(((sv.get('dni') or {}).get(sejchas_den) or {}).get('usd') or 0), str(sv.get('nazvanie') or imya)) for imya, sv in (sn.get('servisy') or {}).items()]
    return sum(x for x, _ in sp), sorted([t for t in sp if t[0] >= 0.005], key=lambda t: -t[0])[:3], sejchas_den


def predel_sutok_tekst(summa: float, top: list[tuple[float, str]], predel: float = PREDEL_SUTOK_VLADELCU) -> str:
    """Сообщение владельцу: сумма за сегодня, из чего она, что бот сам ничего не останавливает."""
    strok = [f'❗ **Расход Azure за сегодня уже ≈{summa:.0f} долл. — выше {predel:.0f}**', 'Наш расчёт по всем службам: часы работы × тариф, GPT по журналу токенов.']
    if top:
        strok += ['Больше всего: ' + ', '.join(f'{n} ≈{x:.0f}' for x, n in top) + ' долл.']
    strok.append('Платное я сам не останавливаю — только по вашему слову (кнопки «Что запущено» и «Пороги денег»).')
    return '\n'.join(strok)


VNESH_STAROST_S = 40 * 60          # файл счётчика Salad/Clore старше 40 минут (тик раз в 10) — «устарели»


def d2(x) -> str:
    return f'{float(x):.2f}'.replace('.', ',')


def vnesh_vozrast(vnesh: dict | None, sejchas: datetime) -> tuple[datetime | None, bool]:
    """(когда записан файл счётчика, устарел ли он)."""
    try:
        t = datetime.fromtimestamp(float(vnesh['at']), timezone.utc)
    except (TypeError, ValueError, KeyError, OSError, OverflowError):
        return None, True
    return t.astimezone(LONDON), (sejchas.astimezone(timezone.utc) - t).total_seconds() > VNESH_STAROST_S


def salad_stroka(vnesh: dict | None, sejchas: datetime) -> str:
    """Salad из файла счётчика: за 24 часа и сейчас — по нашему журналу тиков (оценка, «≈»); нет файла — честное «нет данных», не ноль."""
    s = (vnesh or {}).get('salad')
    if not isinstance(s, dict):
        return 'нет данных (счётчик Salad не писал файл)'
    t, staryj = vnesh_vozrast(vnesh, sejchas)
    if staryj:
        return f'❗ данные устарели (последний тик {kogda(t)}) — счётчик молчит'
    if not s.get('ok'):
        return f'❗ API Salad не прочитан (на {kogda(t)}) — сколько машин и денег, неизвестно'
    return (f'за 24 ч ≈{d2(s.get("za_sutki") or 0)} · сейчас ≈{d2(s.get("usd_h") or 0)} $/ч · машин {s.get("machines", 0)} (работают {s.get("running", 0)})'
            + (f' · остаток ≈{d2(s["ostatok"])} (оценка)' if s.get('ostatok') is not None else '') + f' (на {kogda(t)})')


def clore_stroka(vnesh: dict | None, sejchas: datetime) -> str:
    c = (vnesh or {}).get('clore')
    if not isinstance(c, dict):
        return 'нет данных (счётчик не писал файл)'
    t, staryj = vnesh_vozrast(vnesh, sejchas)
    if staryj:
        return f'данные устарели (последний тик {kogda(t)})'
    if not c.get('ok'):
        return f'нет данных ({c.get("prichina") or "Clore не прочитан"}) (на {kogda(t)})'
    tekst = f'заказов {c.get("zakazov", 0)}'
    if c.get('usd_sutki') is not None:
        tekst += f' · по цене заказов ≈{d2(c["usd_sutki"])} $/сутки'
    elif c.get('zakazov') and not c.get('cena_chitaetsya'):
        tekst += ' · цену заказов Clore не отдаёт — деньги не считаю'
    if c.get('balans_usd') is not None:
        tekst += f' · баланс {d2(c["balans_usd"])} $'
    return tekst + f' (на {kogda(t)})'


def porogi_stroki(vnesh: dict | None, sejchas: datetime) -> list[str]:
    """Строки Salad и Clore для экрана «💰 Пороги денег» (Z182-n10, celi-napr6 п.1): пороги ворот Salad берём из файла счётчика (их там ставит директор в rules, бот их НЕ правит),
    что сейчас — оттуда же; Clore порога не имеет — только смотрим. Файла нет — строк нет (там и «Статистика» честно пишет «нет данных»)."""
    if not isinstance(vnesh, dict):
        return []
    p = vnesh.get('porogi') if isinstance(vnesh.get('porogi'), dict) else {}
    m, u = p.get('mashin'), p.get('usd_sutki')
    tekst = ('Salad: больше ' + (f'{m} живой машины' if m == 1 else f'{m} живых машин') + f' или больше {d2(u)} долл. за сутки — тревога сразу сюда'
             if isinstance(m, int) and isinstance(u, (int, float)) and not isinstance(u, bool) else 'Salad: пороги тревоги счётчик в файл не записал — вижу только «Статистику»')
    return [tekst + ' (меняет директор, не кнопка); сейчас — ' + salad_stroka(vnesh, sejchas), 'Clore: порога нет, только смотрю — ' + clore_stroka(vnesh, sejchas)]


def vorota_stroki(vnesh: dict | None, sejchas: datetime) -> list[str]:
    """❗ ворот Salad в начало «Статистики», пока они в силе (вторая живая машина, расход за сутки выше порога, остаток, слепота); пусто — строк нет."""
    if not isinstance(vnesh, dict) or not isinstance(vnesh.get('vorota'), dict) or not vnesh['vorota']:
        return []
    _t, staryj = vnesh_vozrast(vnesh, sejchas)
    return [t for t in vnesh['vorota'].values() if isinstance(t, str)] + ([] if not staryj else ['(данные ворот устарели — счётчик молчит)']) + ['']


def chitat_vnesh(path: str) -> dict | None:
    """Файл счётчика Salad/Clore (копия в /var/lib/remlab-dannye); нет или не читается — None."""
    try:
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def kartochka(sn: dict, imya: str, sejchas: datetime) -> str:
    sv = (sn.get('servisy') or {}).get(imya)
    if not sv:
        return '📊 Сервис не найден в последнем снимке. Нажмите «📊 Статистика» ещё раз.'
    t = london(sn.get('sobrano'))
    s = [f'📊 {sv["nazvanie"]}', f'по состоянию на {kogda(t)} (Лондон)']
    if ustarel(sn, sejchas):
        s.append('❗ Данные устарели — см. «📊 Статистика».')
    s.append('')
    dni = sn.get('dni') or []
    for d in reversed(dni):
        z = sv['dni'].get(d)
        den = datetime.strptime(d, '%Y-%m-%d')
        zn = f'{DNI[den.weekday()]} {den.strftime("%d.%m")}'
        if z:
            s.append(f'{zn} — {chislo(z["usd"], z["metod"])} ({SN.METOD_PODPISI.get(z["metod"], z["metod"])})')
        else:
            s.append(f'{zn} — нет данных')
    s.append('')
    s.append(f'Итого за 7 дней: ≈{summa_dnej(sv, dni):.1f}'.replace('.', ',', 1))
    return '\n'.join(s)


def knopki(sn: dict | None) -> dict:
    ryady, ryad = [], []
    for imya, sv in porjadok(sn or {})[:MAKS_KNOPOK_SERVISOV]:
        if summa_dnej(sv, (sn or {}).get('dni') or []) < 0.005:
            continue
        ryad.append({'text': sv['nazvanie'][:28], 'callback_data': (CB_SERVIS + imya)[:60]})
        if len(ryad) == KNOPKA_SERVISOV_V_RYADU:
            ryady.append(ryad)
            ryad = []
    if ryad:
        ryady.append(ryad)
    ryady.append([{'text': '🏠 Меню', 'callback_data': 'menu'}])
    return {'inline_keyboard': ryady}


def knopki_kartochki() -> dict:
    return {'inline_keyboard': [[{'text': '← Статистика', 'callback_data': 'statistika'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}
