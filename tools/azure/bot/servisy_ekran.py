"""Экран «🧾 Сервисы» бота @RemLab_Azure_bot по схеме дизайнера d1 (azure-bot-shema-1.md § 4а, редакция 3 от 24.12 19:30; владелец TG 5267, 5355):
крупно (жирным, первой строкой) — сколько потрачено и сколько осталось; в списке только созданные сервисы, остальные — одной строкой «Не созданы: N»
и отдельным перечнем по кнопке; на карточке — минимум, остальное по «ℹ️ Подробнее».

Здесь только сборка текста (HTML) и кнопок из уже прочитанных данных; в Azure модуль не ходит. Данные собирает бот (только чтение):
счёт Azure (Cost Management, по сервисам, опаздывает до суток, приходит в фунтах), список ресурсов группы (создан ли сервис), метрики токенов GPT
(та же цена и та же ступень, что у потолка сторожа), лимиты — из файла порогов сторожа, курс фунта — из того же файла (`kurs_gbp`).
Правила: нигде нет «0» вместо отсутствия данных; фунты под видом долларов не показываются; сумма строк списка равна «Потрачено» в первой строке (при тревоге — во второй).
"""
from __future__ import annotations

import html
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
ZNAKI_PROSHE = {'bandwidth': 'трафик', 'virtual network': 'сеть', 'storage': 'диски', 'network watcher': 'сеть', 'load balancer': 'сеть'}
VYSHE, BLIZKO = 100.0, 70.0           # проценты лимита: 🛑 и ⚠️


def e(x) -> str:
    return html.escape(str(x), quote=False)


def den(x: float | None, kopeyki: bool = True) -> str:
    """Деньги по-русски: «3,40»; от 100 в списке без копеек; нет данных — «нет данных»; не ноль под видом отсутствия."""
    if x is None:
        return 'нет данных'
    if 0 <= x < 0.005:
        return 'меньше 0,01'
    return (f'{x:,.2f}' if (x < 100 or kopeyki) else f'{x:,.0f}').replace(',', ' ').replace('.', ',')   # «1 996,60», «212»


def predel(x: float | None) -> str:
    """Лимит из файла порогов: целый — без копеек («450»), дробный — как деньги."""
    return 'нет данных' if x is None else str(int(x)) if float(x).is_integer() else den(x)


def dollary(x: float | None, kopeyki: bool = True) -> str:
    return 'нет данных' if x is None else den(x, kopeyki) + ' долл.'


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


# ── числа по сервисам ────────────────────────────────────────────────────────────────────────────────────────────────
def chisla(m: dict) -> dict:
    """{'po': {№: {'mesyac','segodnya','vchera'} в долларах или None}, 'itogo', 'segodnya', 'prichina': почему цифр нет или ''}."""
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
    segodnya = [x['segodnya'] for x in po.values() if x['segodnya'] is not None]
    return dict(po=po, itogo=v_dollary(r.get('itogo'), val, kurs), segodnya=sum(segodnya) if segodnya else None, prichina=prichina)


def sozdan(m: dict, n: int):
    """True — создан, False — нет, None — не знаем (список ресурсов не прочитался). «Прочее» есть всегда."""
    if n == 0:
        return True
    s = m.get('sozdan')
    return None if s is None else s.get(n, 0) > 0


def limit(m: dict, n: int):
    return (m.get('potolki') or {}).get(CZ.PO_NOMERU[n][4])


def sostoyanie(m: dict, n: int, ch: dict) -> dict:
    """Значок и проценты сервиса: {'znak','pct_m','pct_s','hudshij': 'месячного'|'суточного'|''}."""
    sz = sozdan(m, n)
    st = ch['po'].get(n) or {}
    lim = limit(m, n)
    pct_m = st.get('mesyac') / lim * 100 if st.get('mesyac') is not None and lim else None
    pct_s = None
    g = m.get('gpt') or {}
    if n == 3 and g.get('ok') and m.get('gpt_sutki'):
        pct_s = g['sutki'] / m['gpt_sutki'] * 100
    if sz is False:
        return dict(znak='⚪', pct_m=None, pct_s=None, hudshij='')
    vse = [(p, nm) for p, nm in ((pct_m, 'месячного'), (pct_s, 'суточного')) if p is not None]
    if sz is None or not vse:
        return dict(znak='❔', pct_m=pct_m, pct_s=pct_s, hudshij='')
    p, nm = max(vse)
    return dict(znak='🛑' if p >= VYSHE else '⚠️' if p >= BLIZKO else '✅', pct_m=pct_m, pct_s=pct_s, hudshij=nm if p >= BLIZKO else '')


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
    """Первая подходящая сверху (схема d1): не читается → 🛑 → нет курса → ⚠️ → «потрачено · осталось»."""
    if not m.get('rashod'):
        return '❗ <b>Расход не читается — цифр нет</b>'
    if m.get('sozdan') is None:
        return '❗ <b>Список ресурсов Azure не читается — что включено, не знаю</b>'
    ish = [n for n in sost if sost[n]['znak'] == '🛑']
    blizko = [n for n in sost if sost[n]['znak'] == '⚠️']
    if ish:
        if len(ish) > 1:
            return f'🛑 <b>{sklon(len(ish), ("сервис исчерпал", "сервиса исчерпали", "сервисов исчерпали"))} лимит</b>'
        n = ish[0]
        return ('🛑 <b>GPT — лимит исчерпан, развёртывания удалены</b>' if n == 3 and (m.get('gpt') or {}).get('razvernuto') == 0
                else f'🛑 <b>{e(NAZVANIYA[n])} — лимит исчерпан, новые запуски не разрешаю</b>')
    if ch['prichina']:
        return f'❗ <b>{e(ch["prichina"])}</b>'
    if blizko:
        if len(blizko) > 1:
            return f'⚠️ <b>{sklon(len(blizko), ("сервис близко", "сервиса близко", "сервисов близко"))} к лимиту</b>'
        n = blizko[0]
        s = sost[n]
        if s['hudshij'] == 'суточного':
            return f'⚠️ <b>GPT сегодня: осталось {den(ostalos(m["gpt_sutki"], (m.get("gpt") or {}).get("sutki")), False)} из {predel(m["gpt_sutki"])}</b>'
        return f'⚠️ <b>{e(NAZVANIYA[n])}: осталось {den(ostalos(limit(m, n), (ch["po"].get(n) or {}).get("mesyac")), False)} из {predel(limit(m, n))}</b>'
    return itog_stroka(m, ch) or '🧾 <b>Потрачено: нет данных</b>'


def itog_stroka(m: dict, ch: dict) -> str | None:
    """«🧾 Потрачено X · осталось Y долл.» — владелец (TG 5355, ❓50): при любой тревоге строка остаётся второй; нет цифр — None."""
    mes, lim = ch['itogo'], m.get('mesyac_potolok')
    if mes is None or not m.get('rashod') or ch['prichina']:
        return None
    ost = ostalos(lim, mes)
    return f'🧾 <b>Потрачено {den(mes)}' + (f' · осталось {den(ost)}' if ost is not None else '') + ' долл.</b>'


def stroka_spiska(m: dict, n: int, s: dict, ch: dict) -> str:
    imya = NAZVANIYA[n]
    mes = (ch['po'].get(n) or {}).get('mesyac')
    lim = limit(m, n)
    if s['znak'] == '⚪':     # не создан, но в этом месяце по нему были деньги (создавали и удалили)
        return f'⚪ {e(imya)} — <b>{den(mes, False)}</b> · сейчас не создан'
    znak = '❗' if n == 0 and neznakomoe(m, ch) else s['znak']
    if mes is None:
        return f'{znak} {e(imya)} — ' + ('не знаю, создан ли' if sozdan(m, n) is None else 'нет данных')
    if n == 0 and znak == '❗':
        tail = ' · есть незнакомое'
    elif s['znak'] == '🛑':
        tail = ' · лимит исчерпан'
    else:
        ost = ostalos(lim, mes)
        tail = f' · осталось {den(ost, False)}' if ost is not None else ''
    return f'{znak} {e(imya)} — <b>{den(mes, False)}</b>{tail}'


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
    stroki = [pervaya_stroka(m, sost, ch)]
    itog = itog_stroka(m, ch)
    if itog and not stroki[0].startswith('🧾'):
        stroki.append(itog)
    lim = m.get('mesyac_potolok')
    seg = f' · сегодня {den(ch["segodnya"])}' if ch['segodnya'] is not None else ''
    if m.get('rashod'):
        stroki.append(f'за {mesyac_nazvanie(m)}' + (f', из {predel(lim)}' if lim else '') + seg)
    else:
        stroki.append(f'<i>{e(ch["prichina"])}</i>')
    stroki.append('')
    stroki += [stroka_spiska(m, n, sost[n], ch) for n in nomera]
    ne = ne_sozdany(m, ch) if m.get('sozdan') is not None else []
    if ne:
        stroki.append(f'⚪ Не созданы: {len(ne)} — денег не тратят')
    stroki += [''] + podval(m, ch)
    ryady, ryad = [], []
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
    """«⚪ Не созданы · N» → перечень одной колонкой с хвостом: нужна заявка / нужна кнопка в портале / можно создать по «да»."""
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
    for n in ne:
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
    s = [f'⚪ <b>{e(NAZVANIYA[n])} — не создан</b>', f'{e(V_PORTALE[n])}' + (f' · лимит {predel(lim)} долл./мес' if lim else ''), 'Денег не тратит.', '']
    if n == 1:
        s.append('Microsoft пока не даёт видеокарты: квота 0. Нужна заявка в Microsoft.')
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


def pervaya_kartochki(m: dict, n: int, znak: str, mes, lim, sost: dict) -> str:
    imya = e(NAZVANIYA[n])
    if znak == '🛑':
        return '🛑 <b>GPT — лимит исчерпан, развёртывания удалены</b>' if n == 3 and (m.get('gpt') or {}).get('ok') and not (m.get('gpt') or {}).get('razv') \
            else f'🛑 <b>{imya} — лимит исчерпан</b>'
    if mes is None:
        return f'❔ <b>{imya}: нет данных</b>'
    ost = ostalos(lim, mes)
    return f'{znak} <b>{imya}: потрачено {den(mes)}' + (f' · осталось {den(ost)}' if ost is not None else ' долл.') + '</b>'


def vtoraya_i_shkala(m: dict, n: int, mes, lim, ch: dict) -> list[str]:
    """«из 1000 долл. за декабрь» и шкала. Нет суммы — «нет данных» с объяснением, шкалы нет."""
    if mes is None:
        out = [f'нет данных' + (f' · лимит {predel(lim)} долл.' if lim else '')]
        if m.get('rashod') and not ch['prichina']:
            out.append('Счёт Azure ещё не прислал строк: сервисом не пользовались или строки опаздывают (до суток)')
        return out
    return ([f'из {predel(lim)} долл. за {mesyac_nazvanie(m)}', shkala(mes / lim * 100)] if lim else [f'за {mesyac_nazvanie(m)}'])


def kartochka_gpt(m: dict, ch: dict, sost: dict) -> tuple[str, dict]:
    g = m.get('gpt') or {}
    lim, sut_lim = limit(m, 3), m.get('gpt_sutki')
    mes = (ch['po'].get(3) or {}).get('mesyac')
    razv = list(g.get('razv') or [])
    s = [pervaya_kartochki(m, 3, sost['znak'], mes, lim, sost)] + vtoraya_i_shkala(m, 3, mes, lim, ch) + ['']
    if g.get('ok'):
        ost = ostalos(sut_lim, g['sutki'])
        if sut_lim and g['sutki'] >= sut_lim:
            s.append(f'Сегодня: {den(g["sutki"])} из {predel(sut_lim)} — лимит исчерпан')
        else:
            s.append(f'Сегодня: {den(g["sutki"])}' + (f' · осталось {den(ost)} из {predel(sut_lim)}' if ost is not None else ' долл.'))
        po = g.get('po_razv_sutki') or {}
        for x in sorted(razv, key=lambda x: -po.get(x['imya'], 0.0)):
            sut = po.get(x['imya'])
            s.append(f'• {e(krasivo(x["imya"], x.get("model", "")))} — ' + (f'{den(sut)} сегодня' if sut is not None else 'нет данных'))
        if not razv and g.get('uchetka'):
            if sost['znak'] == '🛑':
                mesyachnyj = (sost['pct_m'] or 0) >= VYSHE
                kto = 'вернёт владелец' if mesyachnyj else 'вернёт директор после смены суток'
                prichina = f'месяц {den(mes)} из {predel(lim)}' if mesyachnyj else f'сутки {den(g["sutki"])} из {predel(sut_lim)}'
                s.append('⛔ Astra и luna — удалено сторожем' + (f' в {e(g["snyato_v"])}' if g.get('snyato_v') else '') + f': {prichina}. {kto[0].upper() + kto[1:]}')
            else:
                s.append('Развёрнуто: ничего — GPT сейчас денег не тратит')
    elif g.get('osh'):
        s.append(f'❗ GPT по токенам не прочитан: {e(g["osh"])}')
        s.append('Сегодня: нет данных')
    if g.get('bez_ceny'):
        s.append('⚠️ Для ' + e(', '.join(g['bez_ceny'])) + ' нет цены — считаю по самой дорогой модели')
    s += ['', podval(m, ch)[-1].split(' · ')[0]]
    return '\n'.join(s), knopki_kartochki(3, False, True)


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
    s = [pervaya_kartochki(m, n, znak, mes, lim, sost)] + vtoraya_i_shkala(m, n, mes, lim, ch)
    if sozdan(m, n) is False:
        s.append('Сейчас не создан — это деньги за месяц, уже потраченные')
    if n == 1:
        p = m.get('potolki') or {}
        s.append(f'A100: лимит {predel(p.get("gpu_a100"))} · A10: лимит {predel(p.get("gpu_a10"))} долл.')
    if n == 0:
        r = (m.get('rashod') or {}).get('drugie') or {}
        kurs, val = m.get('kurs'), ((m.get('rashod') or {}).get('valyuta') or '')
        znakomye = {}
        for imya, x in r.items():
            nazv = ZNAKI_PROSHE.get(imya.strip().lower())
            if nazv:
                znakomye[nazv] = znakomye.get(nazv, 0.0) + (v_dollary(x, val, kurs) or 0.0)
        if znakomye:
            s.append(' · '.join(f'{k} {den(v)}' for k, v in znakomye.items()))
        nz = neznakomoe(m, ch)
        if nz:
            s.append('❗ незнакомое: ' + e(', '.join(f'{i} — {dollary(v)}' for i, v in nz[:5])) + ', проверьте')
        elif r:
            s.append('незнакомого нет')
    rabotayut = (m.get('rabotaet') or {}).get(n)
    if (n in VYCHISLITELNYE and rabotayut is None) or rabotayut or st.get('segodnya') is not None:
        s.append('')
    if rabotayut is None and n in VYCHISLITELNYE:
        s.append('Сейчас: нет данных')
    elif rabotayut:
        s.append(f'Сейчас работает: {rabotayut}')
    if st.get('segodnya') is not None:
        s.append(f'Сегодня: {den(st["segodnya"])} долл.')
    s += ['', podval(m, ch)[-1].split(' · ')[0]]
    return '\n'.join(s), knopki_kartochki(n, bool(rabotayut), False)


def podrobnee(m: dict, n: int) -> tuple[str, dict]:
    """«ℹ️ Подробнее»: зачем сервис, имя в портале, откуда цифры, фунты и курс — то, чего нет на карточке. Правит то же сообщение; «Назад» — на карточку."""
    ch = chisla(m)
    g = m.get('gpt') or {}
    s = [f'ℹ️ <b>{e(NAZVANIYA[n])} — подробнее</b>', e(V_PORTALE[n]) + (f' · {e(g["region"])}' if n == 3 and g.get('region') else ''), '', f'Зачем: {e(CZ.PO_NOMERU[n][3])}']
    if n == 3 and g.get('ok'):
        s.append(f'Сейчас: около {den(g["chas"])} долл./ч (за последний час)')
        for x in g.get('razv') or []:
            s.append(f'• {e(krasivo(x["imya"], x.get("model", "")))} · <code>{e(x.get("model") or x["imya"])}</code>')
    elif n != 3:
        rabotayut = (m.get('rabotaet') or {}).get(n)
        if rabotayut is not None:
            s.append('Сейчас: ' + ('ничего не работает' if not rabotayut else f'работает {rabotayut} (цена в час отдельно не видна)'))
    s.append('Сутки и «сейчас» — по токенам Azure (опоздание около минуты), по верхней цене, скользящие 24 часа; месяц — по счёту Azure (до суток)' if n == 3
             else 'Расход за месяц — по счёту Azure (опаздывает до суток)')
    r = m.get('rashod') or {}
    if (r.get('valyuta') or '').upper() == 'GBP':
        s.append(f'Счёт Azure в фунтах, пересчитал по {str(m["kurs"]).replace(".", ",")} долл. за фунт' if m.get('kurs') else 'Счёт в фунтах, а курса нет — суммы не показываю')
    s.append(f'Проверено: {kogda(m["vremya"])}')
    return '\n'.join(s), {'inline_keyboard': [[{'text': '◀️ Назад', 'callback_data': f'sv:{n}'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}
