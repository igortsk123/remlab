"""Экран «🧾 Сервисы» бота @RemLab_Azure_bot по схеме дизайнера d1 (azure-bot-shema-1.md § 4а, редакция 4 от 24.12 21:10 и правки кругов 1–2
`z113-servisy-1.md`, `z113-servisy-2.md`; владелец TG 5267, 5355): крупно (жирным, первой строкой) — сколько потрачено и сколько осталось;
в списке только созданные сервисы, остальные — одной строкой «Не созданы: N» и отдельным перечнем по кнопке; на карточке — минимум, остальное по «ℹ️ Подробнее».

Здесь только сборка текста (HTML) и кнопок из уже прочитанных данных; в Azure модуль не ходит. Данные собирает бот (только чтение):
счёт Azure (Cost Management, по сервисам, опаздывает до суток, приходит в фунтах), список ресурсов группы (создан ли сервис), метрики токенов GPT
(та же цена и та же ступень, что у потолка сторожа), лимиты — из файла порогов сторожа, курс фунта — из того же файла (`kurs_gbp`).
Правила: нигде нет «0» вместо отсутствия данных; фунты под видом долларов не показываются; сумма строк списка равна «Потрачено» в первой строке (при тревоге — во второй);
значок ✅/⚠️/🛑 ставится только по цифре, нет цифры — ❔; суммы от 10 — целым, меньше 10 — с копейками, если они есть (жирная строка помещается в одну на телефоне 375);
у GPT сутки — скользящие 24 часа («за 24 часа»), как считает сторож; месяц у GPT не меньше суток.
"""
from __future__ import annotations

import html
import re
from datetime import datetime

import chto_zapushcheno as CZ

DNI = ('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')
MESYACY = ('январь', 'февраль', 'март', 'апрель', 'май', 'июнь', 'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь')   # «за декабрь»
# Короткие названия кнопок и списка (до 20 знаков с значком): схема d1, постоянный порядок как в плане azure-01 § 2.
NAZVANIYA = {1: 'Видеокарты', 2: 'Процессор', 3: 'GPT', 4: 'Чтение листов', 5: 'Файлы', 6: 'Копии', 7: 'Образы', 8: 'Очередь', 9: 'Журналы',
             10: 'Сейф ключей', 11: 'Функции', 12: 'База-копия', 13: 'Проверки кода', 0: 'Прочее'}
# Во что превращается сервис в портале и что включено в лимит (для карточки).
V_PORTALE = {1: 'Virtual Machines · A100, A10', 2: 'Virtual Machines · D8as_v5', 3: 'Azure OpenAI · remlab-openai-sc', 4: 'Document Intelligence',
             5: 'Storage · Blob Hot', 6: 'Storage · Blob Cool и Archive', 7: 'Container Registry', 8: 'Service Bus', 9: 'Azure Monitor, Log Analytics',
             10: 'Key Vault', 11: 'Functions', 12: 'Azure Database for PostgreSQL', 13: 'Container Apps и машины CI', 0: 'диски, трафик, сеть'}
PROVAJDER_BUKVY = {7: 'Microsoft.ContainerRegistry', 8: 'Microsoft.ServiceBus', 9: 'Microsoft.OperationalInsights', 10: 'Microsoft.KeyVault',
                   11: 'Microsoft.Web', 12: 'Microsoft.DBforPostgreSQL', 4: 'Microsoft.CognitiveServices', 5: 'Microsoft.Storage', 6: 'Microsoft.Storage',
                   13: 'Microsoft.App', 2: 'Microsoft.Compute'}
PO_PILOTA = (4, 10, 11, 12)          # по плану — после пилота и только по замеру
RANNERY = (2, 13)
VYCHISLITELNYE = (1, 2, 13)          # у остальных «сейчас» не меряется (платят за объём) — строки «Сейчас» нет
EDINICY = {1: ('машина', 'машины', 'машин'), 2: ('машина', 'машины', 'машин'), 13: ('запуск', 'запуска', 'запусков')}   # что именно работает; иначе — «ресурс»
ZNAKI_PROSHE = {'bandwidth': 'трафик', 'virtual network': 'сеть', 'storage': 'диски', 'network watcher': 'сеть', 'load balancer': 'сеть'}
VYSHE, BLIZKO = 100.0, 70.0           # проценты лимита: 🛑 и ⚠️
KNOPKA_KLYUCH = '🔑 Вставить данные Azure'   # то же слово, что в меню бота (тест сверяет)
# «Зачем» простыми словами для «Подробнее» (d1, круг 1, пожелание): без «эмбеддингов» и «пакетов, что душат pakardev»; остальное — как в «Что запущено».
ZACHEM = {2: 'тяжёлые проверки и сжатие моделей, чтобы не грузить наш сервер',
          3: 'обогащение товаров, сверка листов этажей, поиск похожих товаров'}


def e(x) -> str:
    return html.escape(str(x), quote=False)


def den(x: float | None, kopeyki: bool = True) -> str:
    """Деньги по-русски с копейками: «3,40»; нет данных — «нет данных»; не ноль под видом отсутствия. Только в «Подробнее»: на экране и карточке — `kr`."""
    if x is None:
        return 'нет данных'
    if 0 <= x < 0.005:
        return 'меньше 0,01'
    return (f'{x:,.2f}' if (x < 100 or kopeyki) else f'{x:,.0f}').replace(',', ' ').replace('.', ',')   # «1 996,60», «212»


def kr(x: float | None) -> str:
    """Сумма на экране и карточке (d1, круг 1 п. 2): от 10 — целым («179», «1 821»), меньше 10 — с копейками, только если они есть («0,80», «3»)."""
    if x is None:
        return 'нет данных'
    if 0 <= x < 0.005:
        return 'меньше 0,01'
    r = round(x + 1e-9, 2)
    if r >= 10:
        return f'{int(r + 0.5):,}'.replace(',', ' ')
    return (f'{r:.0f}' if r == int(r) else f'{r:.2f}').replace('.', ',')


def predel(x: float | None) -> str:
    """Лимит из файла порогов: целый — без копеек («450»), дробный — как деньги."""
    return 'нет данных' if x is None else str(int(x)) if float(x).is_integer() else den(x)


def dollary(x: float | None) -> str:
    return 'нет данных' if x is None else kr(x) + ' долл.'


def v_dollary(x, valyuta, kurs):
    """Сумма из счёта Azure в долларах: USD — как есть; GBP — по курсу из файла порогов; нет курса или иная валюта — None («нет данных»)."""
    if x is None:
        return None
    v = (valyuta or '').upper()
    if v == 'USD':
        return x
    if v == 'GBP' and kurs:
        return x * kurs
    return None


def shkala(pct: float | None) -> str:
    k = 0 if pct is None else max(0, min(10, int(pct // 10)))
    return '▓' * k + '░' * (10 - k)


def procent(x: float | None) -> str:
    if x is None:
        return ''
    return 'меньше 1 %' if x < 1 else f'{x:.0f} %'


def sklon(n: int, formy: tuple[str, str, str]) -> str:
    n10, n100 = n % 10, n % 100
    f = formy[0] if n10 == 1 and n100 != 11 else formy[1] if 2 <= n10 <= 4 and not 12 <= n100 <= 14 else formy[2]
    return f'{n} {f}'


def kogda(vremya: datetime) -> str:
    return f'{DNI[vremya.weekday()]} {vremya.strftime("%d.%m %H:%M")}'


def krasivo(imya: str, model: str = '') -> str:
    s = (imya + ' ' + model).lower()
    return 'Astra' if 'astra' in s else 'luna' if 'luna' in s else imya


def net_klyucha(m: dict) -> bool:
    """У сторожа нет ключа Azure: бот пишет это причиной, когда счёт не читали вовсе."""
    return not m.get('rashod') and (m.get('rashod_osh') or '').startswith('ключа у сторожа нет')


def prichina_prosto(osh: str | None) -> str:
    """Что случилось со счётом Azure — простыми словами и кто чинит; номер ошибки на экран не выносим (d1, круг 2 п. 12): он — в «Подробнее» и в журнале."""
    s = (osh or '').lower()
    kod = re.search(r'код (\d{3})', s)
    k = int(kod.group(1)) if kod else 0
    if k in (401, 403) or 'не пустил' in s:
        return 'У сторожа нет прав на счёт. Чинит директор.'
    if k == 429:
        return 'Azure просит подождать — счёт прочитаю позже.'
    if k >= 500 or 'сет' in s or 'связи' in s:
        return 'Azure сейчас не отвечает — счёт прочитаю позже.'
    return ''


# ── числа по сервисам ────────────────────────────────────────────────────────────────────────────────────────────────
def chisla(m: dict) -> dict:
    """{'po': {№: {'mesyac','segodnya','vchera'} в долларах или None}, 'itogo', 'segodnya', 'prichina': почему цифр нет или ''}.
    Месяц у GPT не меньше суток (d1, круг 1 п. 5): счёт Azure опаздывает до суток, а счётчик токенов идёт сразу — берём большее из «счёта за месяц»
    и «счёта до сегодняшнего дня + счётчика за 24 часа»; на ту же разницу растёт итог, чтобы сумма строк оставалась равной «Потрачено»."""
    r = m.get('rashod')
    if not r:
        return dict(po={}, itogo=None, segodnya=None, prichina=m.get('rashod_osh') or 'расходы не прочитаны')
    kurs = m.get('kurs')
    val = (r.get('valyuta') or '').upper()
    prichina = ''
    if val == 'GBP' and not kurs:
        prichina = 'Нет курса фунта — суммы не показываю'
    elif val not in ('USD', 'GBP'):
        prichina = f'Валюта счёта Azure — {val or "не определена"}: суммы не показываю'
    po = {n: {k: v_dollary(a.get(k), val, kurs) for k in ('mesyac', 'segodnya', 'vchera')} for n, a in (r.get('servisy') or {}).items()}
    itogo = v_dollary(r.get('itogo'), val, kurs)
    g = m.get('gpt') or {}
    gp = po.get(3)
    if gp and gp.get('mesyac') is not None and g.get('ok') and g.get('sutki') is not None:
        do_vchera = gp['mesyac'] - (gp.get('segodnya') or 0.0) - (gp.get('vchera') or 0.0)   # что счёт уже знает до вчерашнего дня
        dobavka = max(0.0, do_vchera + g['sutki'] - gp['mesyac'])
        gp['mesyac'] += dobavka
        if itogo is not None:
            itogo += dobavka
    segodnya = [x['segodnya'] for x in po.values() if x['segodnya'] is not None]
    return dict(po=po, itogo=itogo, segodnya=sum(segodnya) if segodnya else None, prichina=prichina)


def sozdan(m: dict, n: int):
    """True — создан, False — нет, None — не знаем (список ресурсов не прочитался). «Прочее» есть всегда."""
    if n == 0:
        return True
    s = m.get('sozdan')
    return None if s is None else s.get(n, 0) > 0


def limit(m: dict, n: int):
    return (m.get('potolki') or {}).get(CZ.PO_NOMERU[n][4])


def sostoyanie(m: dict, n: int, ch: dict) -> dict:
    """Значок и проценты сервиса: {'znak','pct_m','pct_s','hudshij': 'месячного'|'суточного'|'','schetchik_net'}.
    ✅/⚠️/🛑 — только по цифре; нет месячной цифры (или у GPT не читается суточный счётчик) — ❔, если тревоги по другой цифре нет."""
    sz = sozdan(m, n)
    st = ch['po'].get(n) or {}
    lim = limit(m, n)
    mes = st.get('mesyac')
    pct_m = mes / lim * 100 if mes is not None and lim else None
    pct_s = None
    g = m.get('gpt') or {}
    schetchik = n == 3 and bool(g.get('ok')) and bool(m.get('gpt_sutki'))
    schetchik_net = n == 3 and sz is not False and not schetchik
    if schetchik:
        pct_s = g['sutki'] / m['gpt_sutki'] * 100
    if sz is False:
        return dict(znak='⚪', pct_m=None, pct_s=None, hudshij='', schetchik_net=False)
    vse = [(p, nm) for p, nm in ((pct_m, 'месячного'), (pct_s, 'суточного')) if p is not None]
    if sz is None or not vse:
        return dict(znak='❔', pct_m=pct_m, pct_s=pct_s, hudshij='', schetchik_net=schetchik_net)
    p, nm = max(vse)
    znak = '🛑' if p >= VYSHE else '⚠️' if p >= BLIZKO else '✅'
    if znak == '✅' and (mes is None or schetchik_net):
        znak = '❔'
    return dict(znak=znak, pct_m=pct_m, pct_s=pct_s, hudshij=nm if p >= BLIZKO else '', schetchik_net=schetchik_net)


def hvost(m: dict, n: int) -> str:
    """Хвост строки «не создан»: «нужна заявка» (видеокарты: квота 0) или «нужна кнопка» (провайдер в портале не включён)."""
    if n == 1:
        return ' · нужна заявка'
    pr = m.get('provajdery')
    if pr is not None and CZ.PROVAJDERY.get(n) and pr.get(CZ.PROVAJDERY[n], 'NotRegistered') not in ('Registered', 'Registering'):
        return ' · нужна кнопка'
    return ''


def poryadok(m: dict) -> list[int]:
    """Созданные — сверху в порядке таблицы, ниже не созданные; «Прочее» последним."""
    nomera = [s[0] for s in CZ.SERVISY if s[0]]
    sz = [n for n in nomera if sozdan(m, n) is not False]
    return sz + [n for n in nomera if sozdan(m, n) is False] + [0]


# ── общие куски ──────────────────────────────────────────────────────────────────────────────────────────────────────
NAZAD_MENYU = [{'text': '◀️ Назад', 'callback_data': 'servisy'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]


def ostalos(lim, mes):
    """Сколько осталось до лимита; нет лимита или суммы — None; перерасход — 0 (сервис при этом 🛑)."""
    return None if lim is None or mes is None else max(0.0, lim - mes)


def mesyac_nazvanie(m: dict) -> str:
    return MESYACY[m['vremya'].month - 1]


def neznakomoe(m: dict, ch: dict) -> list[tuple[str, float | None]]:
    """В «Прочем»: строки счёта, которые не удалось назвать (не диски/трафик/сеть) — их надо показать владельцу, а не прятать."""
    r = (m.get('rashod') or {}).get('drugie') or {}
    kurs, val = m.get('kurs'), ((m.get('rashod') or {}).get('valyuta') or '')
    return [(imya, v_dollary(x, val, kurs)) for imya, x in sorted(r.items(), key=lambda kv: -kv[1]) if imya.strip().lower() not in ZNAKI_PROSHE]


def v_spiske(m: dict, n: int, ch: dict) -> bool:
    """Попадает ли сервис в список: созданный — всегда; не созданный — только если в этом месяце по нему были деньги (иначе сумма строк не сойдётся с месяцем)."""
    mes = (ch['po'].get(n) or {}).get('mesyac')
    sz = sozdan(m, n)
    if n == 0:
        return mes is not None and mes > 0
    if sz is False:
        return bool(mes)
    return True if sz else mes is not None


def ne_sozdany(m: dict, ch: dict) -> list[int]:
    return [n for n in poryadok(m) if n and sozdan(m, n) is False and not v_spiske(m, n, ch)]


# ── первая строка и список ───────────────────────────────────────────────────────────────────────────────────────────
def pervaya_stroka(m: dict, sost: dict, ch: dict) -> str:
    """Первая подходящая сверху (схема d1): нет ключа → не читается → 🛑 → суточный счётчик GPT слеп → нет курса → ⚠️ → «потрачено · осталось»."""
    if net_klyucha(m):
        return '❗ <b>У сторожа нет ключа Azure — цифр нет</b>'
    if not m.get('rashod'):
        return '❗ <b>Счёт Azure не читается — цифр нет</b>'
    if m.get('sozdan') is None:
        return '❗ <b>Не вижу, что включено в Azure — цифры из счёта</b>'
    ish = [n for n in sost if sost[n]['znak'] == '🛑']
    blizko = [n for n in sost if sost[n]['znak'] == '⚠️']
    if ish:
        if len(ish) > 1:
            return f'🛑 <b>{sklon(len(ish), ("сервис исчерпал", "сервиса исчерпали", "сервисов исчерпали"))} лимит</b>'
        n = ish[0]
        return ('🛑 <b>GPT — лимит исчерпан, развёртывания удалены</b>' if n == 3 and (m.get('gpt') or {}).get('razvernuto') == 0
                else f'🛑 <b>{e(NAZVANIYA[n])} — лимит исчерпан, новые запуски не разрешаю</b>')
    if (sost.get(3) or {}).get('schetchik_net'):
        return '❗ <b>GPT: суточный лимит сейчас не проверяю</b>'
    if ch['prichina']:
        return f'❗ <b>{e(ch["prichina"])}</b>'
    if blizko:
        if len(blizko) > 1:
            return f'⚠️ <b>{sklon(len(blizko), ("сервис близко", "сервиса близко", "сервисов близко"))} к лимиту</b>'
        n = blizko[0]
        s = sost[n]
        if s['hudshij'] == 'суточного':
            return f'⚠️ <b>GPT за 24 часа: осталось {kr(ostalos(m["gpt_sutki"], (m.get("gpt") or {}).get("sutki")))} из {predel(m["gpt_sutki"])}</b>'
        return f'⚠️ <b>{e(NAZVANIYA[n])}: осталось {kr(ostalos(limit(m, n), (ch["po"].get(n) or {}).get("mesyac")))} из {predel(limit(m, n))}</b>'
    return itog_stroka(m, ch) or '🧾 <b>Потрачено: нет данных</b>'


def itog_stroka(m: dict, ch: dict) -> str | None:
    """«🧾 Потрачено X · осталось Y долл.» — владелец (TG 5355, ❓50): при любой тревоге строка остаётся второй; нет цифр — None."""
    mes, lim = ch['itogo'], m.get('mesyac_potolok')
    if mes is None or not m.get('rashod') or ch['prichina']:
        return None
    ost = ostalos(lim, mes)
    return f'🧾 <b>Потрачено {kr(mes)}' + (f' · осталось {kr(ost)}' if ost is not None else '') + ' долл.</b>'


def prichina_znaka(m: dict, n: int, s: dict, mes, lim) -> str:
    """Хвост строки списка: у ⚠️ и 🛑 — причина значка (d1, круг 1 п. 4), у GPT без суточного счётчика — «за 24 часа нет данных», у ✅ — сколько осталось."""
    g = m.get('gpt') or {}
    znak, hud = s['znak'], s['hudshij']
    if n == 3 and s.get('schetchik_net'):
        return ' · за 24 часа нет данных' if mes is not None else ''
    if n == 3 and znak in ('🛑', '⚠️') and hud == 'суточного':
        sl = m['gpt_sutki']
        return (f' · за 24 часа {kr(g["sutki"])} из {predel(sl)}' if znak == '🛑'
                else f' · за 24 часа осталось {kr(ostalos(sl, g["sutki"]))} из {predel(sl)}')
    if mes is None:
        return ''
    if znak == '🛑':
        return f' · лимит месяца {predel(lim)} исчерпан'
    ost = ostalos(lim, mes)
    if ost is None:
        return ''
    return f' · осталось {kr(ost)}' + (f' из {predel(lim)}' if znak == '⚠️' else '')


def stroka_spiska(m: dict, n: int, s: dict, ch: dict) -> str:
    imya = NAZVANIYA[n]
    mes = (ch['po'].get(n) or {}).get('mesyac')
    lim = limit(m, n)
    if s['znak'] == '⚪':     # не создан, но в этом месяце по нему были деньги (создавали и удалили)
        return f'⚪ {e(imya)} — <b>{kr(mes)}</b> · удалены'
    znak = '❗' if n == 0 and neznakomoe(m, ch) else s['znak']
    if mes is None:
        return f'{znak} {e(imya)} — ' + ('не знаю, создан ли' if sozdan(m, n) is None else 'нет данных') + prichina_znaka(m, n, s, mes, lim)
    tail = ' · есть незнакомое' if n == 0 and znak == '❗' else prichina_znaka(m, n, s, mes, lim)
    return f'{znak} {e(imya)} — <b>{kr(mes)}</b>{tail}'


def podval(m: dict, ch: dict) -> list[str]:
    r = m.get('rashod') or {}
    out = []
    if r.get('nepolno'):
        out.append('⚠️ Счёт Azure отдал не всё — суммы могут быть занижены')
    if m.get('obnovlenie_scheta'):
        out.append(f'Счёт Azure обновлю в {e(m["obnovlenie_scheta"])}')
    out.append(f'{kogda(m["vremya"])}' + (' · счёт Azure опаздывает до суток' if r else ''))
    return out


def spisok(m: dict) -> tuple[str, dict]:
    ch = chisla(m)
    nomera = [n for n in poryadok(m) if v_spiske(m, n, ch)]
    sost = {n: sostoyanie(m, n, ch) for n in nomera}
    verh = [pervaya_stroka(m, sost, ch)]
    itog = itog_stroka(m, ch)
    if itog and not verh[0].startswith('🧾'):
        verh.append(itog)
    lim = m.get('mesyac_potolok')
    if net_klyucha(m):
        pass                                      # причина названа первой строкой; вторую строку не повторяем (d1, круг 2 п. 11)
    elif m.get('rashod'):
        if ch['itogo'] is not None and not ch['prichina']:
            seg = f' · сегодня {kr(ch["segodnya"])}' if ch['segodnya'] is not None else ''
            verh.append(f'за {mesyac_nazvanie(m)}' + (f', из {predel(lim)}' if lim else '') + seg)
        elif lim:
            verh.append(f'Лимит на {mesyac_nazvanie(m)} — {predel(lim)} долл.')   # итога нет — без «из 2000» без опоры (d1, круг 2, пожелание)
    else:
        pr = prichina_prosto(m.get('rashod_osh'))
        if pr:
            verh.append(e(pr))
    telo = [stroka_spiska(m, n, sost[n], ch) for n in nomera]
    ne = ne_sozdany(m, ch) if m.get('sozdan') is not None else []
    if ne:
        telo.append(f'⚪ Не созданы: {len(ne)} — денег не тратят')
    stroki = verh + ([''] + telo if telo else []) + [''] + podval(m, ch)
    ryady, ryad = [], []
    if net_klyucha(m):
        ryady.append([{'text': KNOPKA_KLYUCH, 'callback_data': 'klyuch'}])
    knopki = [{'text': f'{sost[n]["znak"] if not (n == 0 and neznakomoe(m, ch)) else "❗"} {NAZVANIYA[n]}', 'callback_data': f'sv:{n}'} for n in nomera]
    if ne:
        knopki.append({'text': f'⚪ Не созданы · {len(ne)}', 'callback_data': 'sv_ne'})
    for k in knopki:
        ryad.append(k)
        if len(ryad) == 2:
            ryady.append(ryad)
            ryad = []
    if ryad:
        ryady.append(ryad)
    ryady.append([{'text': '🔄 Обновить', 'callback_data': 'sv_obn'}, {'text': '🏠 Меню', 'callback_data': 'menu'}])
    return '\n'.join(stroki), {'inline_keyboard': ryady}


def spisok_ne_sozdannyh(m: dict) -> tuple[str, dict]:
    """«⚪ Не созданы · N» → перечень одной колонкой с хвостом: нужна заявка / нужна кнопка в портале / можно создать по «да». Кнопки — в порядке текста."""
    ch = chisla(m)
    ne = ne_sozdany(m, ch)
    zayavka = [n for n in ne if n == 1]
    knopka = [n for n in ne if n != 1 and hvost(m, n)]
    da = [n for n in ne if n != 1 and not hvost(m, n)]
    s = [f'⚪ <b>Не созданы: {len(ne)} — денег не тратят</b>', '']
    if zayavka:
        s.append(f'{e(", ".join(NAZVANIYA[n] for n in zayavka))} — нужна заявка')
    if knopka:
        s.append(f'{e(", ".join(NAZVANIYA[n] for n in knopka))} — нужна кнопка в портале')
    if da:
        s.append(f'{e(", ".join(NAZVANIYA[n] for n in da))} — можно создать по вашему «да»')
    ryady, ryad = [], []
    for n in zayavka + knopka + da:
        ryad.append({'text': f'⚪ {NAZVANIYA[n]}', 'callback_data': f'sv:{n}'})
        if len(ryad) == 2:
            ryady.append(ryad)
            ryad = []
    if ryad:
        ryady.append(ryad)
    ryady.append(NAZAD_MENYU)
    return '\n'.join(s), {'inline_keyboard': ryady}


# ── карточки ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def knopki_kartochki(n: int, zapushcheno: bool, gpt: bool) -> dict:
    ryad1 = [{'text': '🔄 Обновить', 'callback_data': f'sv_obn:{n}'}, {'text': 'ℹ️ Подробнее', 'callback_data': f'sv_inf:{n}'}]
    nazad = {'text': '◀️ Назад', 'callback_data': 'servisy'}
    menyu = {'text': '🏠 Меню', 'callback_data': 'menu'}
    if gpt:
        return {'inline_keyboard': [ryad1, [{'text': '💰 Пороги денег', 'callback_data': 'porogi'}, nazad], [menyu]]}
    if zapushcheno:
        return {'inline_keyboard': [ryad1, [{'text': '🟢 Что запущено', 'callback_data': 'zapushcheno'}, nazad], [menyu]]}
    return {'inline_keyboard': [ryad1, [nazad, menyu]]}


def kartochka_ne_sozdan(m: dict, n: int) -> tuple[str, dict]:
    lim = limit(m, n)
    s = [f'⚪ <b>{e(NAZVANIYA[n])} — пока нет</b>', 'Денег не тратят', f'{e(V_PORTALE[n])}' + (f' · лимит {predel(lim)} долл./мес' if lim else ''), '']
    if n == 1:
        s.append('Microsoft пока не даёт видеокарты: квота 0. Заявку подаёт директор — нужно ваше «да».')
    elif hvost(m, n):
        prov = PROVAJDER_BUKVY.get(n, CZ.PROVAJDERY.get(n, ''))
        s += [f'Чтобы включить: в портале Azure включить «{e(prov)}»', '(Subscriptions → наша подписка → Resource providers → Register).',
              'Это бесплатно. После этого создадим по вашему «да».']
    else:
        s.append('Можно создать сразу — нужно ваше «да».')
        if n in RANNERY:
            s.append('Раннеры: около 150–220 долл./мес вместо около 610 на GitHub.')
    if n in PO_PILOTA:
        s.append('По плану — после пилота и только по замеру.')
    return '\n'.join(s), {'inline_keyboard': [[{'text': '◀️ Назад', 'callback_data': 'sv_ne'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}


def pervaya_kartochki(m: dict, n: int, znak: str, mes, lim, sost: dict, ch: dict) -> list[str]:
    """Первые строки карточки: тревога (если есть) отдельной жирной строкой и под ней всегда «потрачено · осталось» (d1, круг 1 п. 1)."""
    imya = e(NAZVANIYA[n])
    g = m.get('gpt') or {}
    ost = ostalos(lim, mes)
    itog = (f'<b>потрачено {kr(mes)}' + (f' · осталось {kr(ost)}' if ost is not None else ' долл.') + '</b>') if mes is not None else None
    udaleny = n == 3 and g.get('ok') and not g.get('razv')
    if n == 3 and znak in ('🛑', '⚠️') and sost.get('hudshij') == 'суточного' and g.get('ok') and m.get('gpt_sutki'):
        sl = m['gpt_sutki']
        if znak == '🛑':
            head = '🛑 <b>GPT — лимит исчерпан, развёртывания удалены</b>' if udaleny else f'🛑 <b>GPT за 24 часа: {kr(g["sutki"])} из {predel(sl)} — стоп</b>'
        else:
            head = f'⚠️ <b>GPT за 24 часа: осталось {kr(ostalos(sl, g["sutki"]))} из {predel(sl)}</b>'
        return [head] + ([itog] if itog else [])
    if znak == '🛑':
        head = '🛑 <b>GPT — лимит исчерпан, развёртывания удалены</b>' if udaleny else f'🛑 <b>{imya} — лимит исчерпан</b>'
        return [head] + ([itog] if itog else [])
    if mes is None:
        if m.get('rashod') and not ch['prichina']:
            return [f'❔ <b>{imya}: расход ещё не пришёл</b>']
        return [f'{znak} <b>{imya}: нет данных</b>']
    return [f'{znak} <b>{imya}: потрачено {kr(mes)}' + (f' · осталось {kr(ost)}' if ost is not None else ' долл.') + '</b>']


def vtoraya_i_shkala(m: dict, n: int, mes, lim, ch: dict) -> list[str]:
    """«из 1000 долл. за декабрь» и шкала. Нет суммы — «лимит N долл. за декабрь · счёт Azure опаздывает до суток», шкалы нет."""
    if mes is None:
        if not lim:
            return []
        return [f'лимит {predel(lim)} долл. за {mesyac_nazvanie(m)}' + (' · счёт Azure опаздывает до суток' if m.get('rashod') and not ch['prichina'] else '')]
    return ([f'из {predel(lim)} долл. за {mesyac_nazvanie(m)}', shkala(mes / lim * 100)] if lim else [f'за {mesyac_nazvanie(m)}'])


def skleit_kartochku(verh: list[str], telo: list[str], m: dict, ch: dict) -> str:
    """Пустые строки по одному правилу (d1, пожелание): одна после шкалы и одна перед временем."""
    s = list(verh)
    if telo:
        s += [''] + telo
    s += ['', podval(m, ch)[-1].split(' · ')[0]]
    return '\n'.join(s)


def kartochka_gpt(m: dict, ch: dict, sost: dict) -> tuple[str, dict]:
    g = m.get('gpt') or {}
    lim, sut_lim = limit(m, 3), m.get('gpt_sutki')
    mes = (ch['po'].get(3) or {}).get('mesyac')
    razv = list(g.get('razv') or [])
    verh = pervaya_kartochki(m, 3, sost['znak'], mes, lim, sost, ch) + vtoraya_i_shkala(m, 3, mes, lim, ch)
    telo = []
    if g.get('ok'):
        tr_sut = sost['znak'] in ('🛑', '⚠️') and sost['hudshij'] == 'суточного'
        if sut_lim and sut_lim and g['sutki'] >= sut_lim:
            if not tr_sut:
                telo.append(f'За 24 часа: {kr(g["sutki"])} из {predel(sut_lim)} — лимит исчерпан')
        elif sut_lim and not tr_sut:
            telo.append(f'За 24 часа: {kr(g["sutki"])} · осталось {kr(ostalos(sut_lim, g["sutki"]))} из {predel(sut_lim)}')
        elif not sut_lim:
            telo.append(f'За 24 часа: {kr(g["sutki"])} долл.')
        po = g.get('po_razv_sutki') or {}
        for x in sorted(razv, key=lambda x: -po.get(x['imya'], 0.0)):
            sut = po.get(x['imya'])
            telo.append(f'• {e(krasivo(x["imya"], x.get("model", "")))} — ' + (f'{kr(sut)} за 24 часа' if sut is not None else 'нет данных'))
        if not razv and g.get('uchetka'):
            if sost['znak'] == '🛑':
                mesyachnyj = (sost['pct_m'] or 0) >= VYSHE
                kto = 'вернёт владелец' if mesyachnyj else 'вернёт директор, когда расход за 24 часа упадёт'
                prichina = f'месяц {kr(mes)} из {predel(lim)}' if mesyachnyj else f'за 24 часа {kr(g["sutki"])} из {predel(sut_lim)}'
                telo.append('⛔ Astra и luna — удалено сторожем' + (f' в {e(g["snyato_v"])}' if g.get('snyato_v') else '') + f': {prichina}. {kto[0].upper() + kto[1:]}')
            else:
                telo.append('Развёрнуто: ничего — GPT сейчас денег не тратит')
    else:
        telo.append('❗ Счётчик GPT не читается — суточный лимит не проверяю. Чинит директор.')
    if g.get('bez_ceny'):
        telo.append('⚠️ Для ' + e(', '.join(g['bez_ceny'])) + ' нет цены — считаю по самой дорогой модели')
    return skleit_kartochku(verh, telo, m, ch), knopki_kartochki(3, False, True)


def kartochka(m: dict, n: int) -> tuple[str, dict]:
    ch = chisla(m)
    if sozdan(m, n) is False and not v_spiske(m, n, ch):
        return kartochka_ne_sozdan(m, n)
    sost = sostoyanie(m, n, ch)
    if n == 3:
        return kartochka_gpt(m, ch, sost)
    st = ch['po'].get(n) or {}
    lim = limit(m, n)
    mes = st.get('mesyac')
    znak = '❗' if n == 0 and neznakomoe(m, ch) else sost['znak']
    verh = pervaya_kartochki(m, n, znak, mes, lim, sost, ch) + vtoraya_i_shkala(m, n, mes, lim, ch)
    telo = []
    if sozdan(m, n) is False:
        telo.append('Удалены — больше не тратят')
    if n == 0:
        r = (m.get('rashod') or {}).get('drugie') or {}
        kurs, val = m.get('kurs'), ((m.get('rashod') or {}).get('valyuta') or '')
        znakomye = {}
        for imya, x in r.items():
            nazv = ZNAKI_PROSHE.get(imya.strip().lower())
            if nazv:
                znakomye[nazv] = znakomye.get(nazv, 0.0) + (v_dollary(x, val, kurs) or 0.0)
        if znakomye:
            telo.append(' · '.join(f'{k} {kr(v)}' for k, v in znakomye.items()))
        nz = neznakomoe(m, ch)
        if nz:
            telo.append('❗ незнакомое: ' + e(', '.join(f'{i} — {dollary(v)}' for i, v in nz[:5])) + ' — директор разберёт, что это')
        elif r:
            telo.append('незнакомого нет')
    rabotayut = (m.get('rabotaet') or {}).get(n)
    if rabotayut:
        telo.append('Сейчас работает ' + sklon(rabotayut, EDINICY.get(n, ('ресурс', 'ресурса', 'ресурсов'))))
    elif n in VYCHISLITELNYE and m.get('rabotaet') is None and sozdan(m, n) is not False:
        telo.append('Сейчас: нет данных')
    if st.get('segodnya') is not None:
        telo.append(f'Сегодня: {kr(st["segodnya"])} долл.')
    return skleit_kartochku(verh, telo, m, ch), knopki_kartochki(n, bool(rabotayut), False)


def podrobnee(m: dict, n: int) -> tuple[str, dict]:
    """«ℹ️ Подробнее»: зачем сервис, имя в портале, откуда цифры, фунты и курс — то, чего нет на карточке. Правит то же сообщение; «Назад» — на карточку."""
    ch = chisla(m)
    g = m.get('gpt') or {}
    s = [f'ℹ️ <b>{e(NAZVANIYA[n])} — подробнее</b>', e(V_PORTALE[n]) + (f' · {e(g["region"])}' if n == 3 and g.get('region') else ''), '', f'Зачем: {e(ZACHEM.get(n) or CZ.PO_NOMERU[n][3])}']
    if n == 3 and g.get('ok'):
        s.append(f'Сейчас: около {den(g["chas"])} долл./ч (за последний час)')
        for x in g.get('razv') or []:
            s.append(f'• {e(krasivo(x["imya"], x.get("model", "")))} · <code>{e(x.get("model") or x["imya"])}</code>')
    elif n == 3 and g.get('osh'):
        s.append(f'Счётчик GPT не прочитан: {e(g["osh"])}')
    elif n != 3:
        rabotayut = (m.get('rabotaet') or {}).get(n)
        if rabotayut is not None:
            s.append('Сейчас: ' + ('ничего не работает' if not rabotayut else f'работает {rabotayut} (цена в час отдельно не видна)'))
    if n == 3:
        s.append('Цифры: за 24 часа — счётчик Azure, месяц — счёт Azure (до суток)')
    else:
        s.append('Расход за месяц — по счёту Azure (опаздывает до суток)')
    r = m.get('rashod') or {}
    if not r and m.get('rashod_osh') and not net_klyucha(m):
        s.append(f'Счёт Azure не прочитан: {e(m["rashod_osh"])}')
    if (r.get('valyuta') or '').upper() == 'GBP':
        s.append(f'Счёт Azure в фунтах, пересчитал по {str(m["kurs"]).replace(".", ",")} долл. за фунт' if m.get('kurs') else 'Счёт в фунтах, а курса нет — суммы не показываю')
    s.append(f'Проверено: {kogda(m["vremya"])}')
    return '\n'.join(s), {'inline_keyboard': [[{'text': '◀️ Назад', 'callback_data': f'sv:{n}'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}
