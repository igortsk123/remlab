"""Экран «🧾 Сервисы» бота @RemLab_Azure_bot по схеме дизайнера d1 (azure-bot-shema-1.md § 4а, 24.12; владелец TG 5267): список из 13 сервисов и «Прочее» → карточка.

Здесь только сборка текста (HTML) и кнопок из уже прочитанных данных; в Azure модуль не ходит. Данные собирает бот (только чтение):
счёт Azure (Cost Management, по сервисам, опаздывает до суток, приходит в фунтах), список ресурсов группы (создан ли сервис), метрики токенов GPT
(та же цена и та же ступень, что у потолка сторожа), лимиты — из файла порогов сторожа, курс фунта — из того же файла (`kurs_gbp`).
Правила: нигде нет «0» вместо отсутствия данных; фунты под видом долларов не показываются; сумма строк списка равна «Месяц» в шапке.
"""
from __future__ import annotations

import html
from datetime import datetime

import chto_zapushcheno as CZ

DNI = ('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')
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
    return (f'{x:.2f}' if (x < 100 or kopeyki) else f'{x:.0f}').replace('.', ',')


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


# ── список ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def podval(m: dict, ch: dict) -> list[str]:
    r = m.get('rashod') or {}
    out = []
    if ch['prichina'] and m.get('rashod'):
        out.append(f'❗ {e(ch["prichina"])}')
    if r.get('nepolno'):
        out.append('⚠️ Счёт Azure отдал не всё — суммы могут быть занижены')
    val = (r.get('valyuta') or '').upper()
    if val == 'GBP' and m.get('kurs'):
        out.append(f'Счёт Azure в фунтах, пересчитал по {str(m["kurs"]).replace(".", ",")} · опаздывает до суток')
    elif r:
        out.append('Счёт Azure опаздывает до суток')
    if m.get('obnovlenie_scheta'):
        out.append(f'Счёт Azure обновлю в {e(m["obnovlenie_scheta"])}')
    out.append(f'Проверено: {kogda(m["vremya"])}')
    return out


def pervaya_stroka(m: dict, sost: dict, ch: dict) -> str:
    sozd = [n for n in sost if sozdan(m, n) and n]
    nesk = lambda znak: [n for n in sost if sost[n]['znak'] == znak]   # noqa: E731
    if not m.get('rashod'):
        return '❗ <b>Счёт Azure не читается — часть цифр недоступна</b>'
    if m.get('sozdan') is None:
        return '❗ <b>Список ресурсов Azure не читается — что включено, не знаю</b>'
    ish, blizko = nesk('🛑'), nesk('⚠️')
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
        p = s['pct_s'] if s['hudshij'] == 'суточного' else s['pct_m']
        return f'⚠️ <b>{e(NAZVANIYA[n])} — {p:.0f} % {s["hudshij"]} лимита</b>'
    return f'🧾 <b>Сервисы — включено {len(sozd)} из 13, в пределах лимитов</b>'


def stroka_spiska(m: dict, n: int, s: dict, ch: dict) -> str:
    imya = NAZVANIYA[n]
    st = ch['po'].get(n) or {}
    if s['znak'] == '⚪':   # не создан, но в счёте за месяц есть строки (создавали и удалили) — показываем, иначе сумма строк не сойдётся с «Месяц»
        bylo = st.get('mesyac')
        return f'⚪ {e(imya)} — не создан' + (f' · в месяце было {den(bylo, False)} долл.' if bylo else '') + hvost(m, n)
    lim = limit(m, n)
    chasti = []
    mes = st.get('mesyac')
    g = m.get('gpt') or {}
    if mes is not None:
        chasti.append(f'{den(mes, False)}' + (f' из {predel(lim)}' if lim else ''))
    elif sozdan(m, n) is None:
        chasti.append('не знаю, создан ли')
    else:
        chasti.append('нет данных')
    if n == 3:
        chasti.append(f'сутки {den(g["sutki"])} из {predel(m["gpt_sutki"])}' if g.get('ok') and m.get('gpt_sutki') else 'сутки нет данных')
    return f'{s["znak"]} {e(imya)} — ' + ' · '.join(chasti)


def spisok(m: dict) -> tuple[str, dict]:
    ch = chisla(m)
    nomera = poryadok(m)
    sost = {n: sostoyanie(m, n, ch) for n in nomera}
    stroki = [pervaya_stroka(m, sost, ch)]
    mes, lim = ch['itogo'], m.get('mesyac_potolok')
    seg = f' · сегодня {den(ch["segodnya"])}' if ch['segodnya'] is not None else ''
    stroki.append('Месяц: ' + (f'{den(mes)} из {predel(lim)} долл.' if mes is not None and lim else 'нет данных') + seg)
    if not m.get('rashod'):
        stroki.append(f'<i>{e(ch["prichina"])}</i>')
    stroki.append('')
    stroki += [stroka_spiska(m, n, sost[n], ch) for n in nomera]
    stroki += ['', 'Нажмите сервис — покажу расход и что нужно, чтобы включить.'] + podval(m, ch)
    ryady, ryad = [], []
    for n in nomera:
        ryad.append({'text': f'{sost[n]["znak"]} {NAZVANIYA[n]}', 'callback_data': f'sv:{n}'})
        if len(ryad) == 2:
            ryady.append(ryad)
            ryad = []
    if ryad:
        ryady.append(ryad)
    ryady.append([{'text': '🔄 Обновить', 'callback_data': 'sv_obn'}, {'text': '🏠 Меню', 'callback_data': 'menu'}])
    return '\n'.join(stroki), {'inline_keyboard': ryady}


# ── карточки ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def knopki_kartochki(n: int, zapushcheno: bool, gpt: bool) -> dict:
    pervyj = [{'text': '🔄 Обновить', 'callback_data': f'sv_obn:{n}'}]
    if gpt:
        pervyj.append({'text': '💰 Пороги денег', 'callback_data': 'porogi'})
    elif zapushcheno:
        pervyj.append({'text': '🟢 Что запущено', 'callback_data': 'zapushcheno'})
    return {'inline_keyboard': [pervyj, [{'text': '◀️ Назад', 'callback_data': 'servisy'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}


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
    return '\n'.join(s), {'inline_keyboard': [[{'text': '◀️ Назад', 'callback_data': 'servisy'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}


def stroka_mesyac(m: dict, n: int, ch: dict, lim) -> list[str]:
    st = ch['po'].get(n) or {}
    mes = st.get('mesyac')
    if mes is None:
        if m.get('rashod') and not ch['prichina']:
            return [f'Месяц: нет данных' + (f' · лимит {predel(lim)} долл.' if lim else ''), '<i>Счёт Azure ещё не прислал строк: сервисом не пользовались или строки опаздывают (до суток)</i>']
        return ['Месяц: нет данных' + (f' · лимит {predel(lim)} долл.' if lim else '')]
    pct = mes / lim * 100 if lim else None
    return [f'Месяц: {den(mes)} из {predel(lim)} долл. · {procent(pct)}' if lim else f'Месяц: {dollary(mes)}', shkala(pct)]


def kartochka_gpt(m: dict, ch: dict, sost: dict) -> tuple[str, dict]:
    g = m.get('gpt') or {}
    lim = limit(m, 3)
    sut_lim = m.get('gpt_sutki')
    razv = list(g.get('razv') or [])
    ishli = sost['znak'] == '🛑'
    if ishli and g.get('ok') and not razv:
        pervaya = '🛑 <b>GPT — лимит исчерпан, развёртывания удалены</b>'
    else:
        pervaya = {'🛑': '🛑 <b>GPT — лимит исчерпан</b>', '⚠️': '⚠️ <b>GPT — близко к лимиту</b>', '❔': '❔ <b>GPT — нет данных</b>'}.get(sost['znak'], '🧾 <b>GPT — в пределах лимита</b>')
    s = [pervaya, f'Azure OpenAI · {e(g.get("uchetka") or "remlab-openai-sc")}' + (f' · {e(g["region"])}' if g.get('region') else ''), '']
    if g.get('ok'):
        s.append(f'Сейчас: около {den(g["chas"])} долл./ч (за последний час)')
        s.append(f'Сутки: {den(g["sutki"])}' + (f' из {predel(sut_lim)} долл. · {procent(sost["pct_s"])}' if sut_lim else ' долл.'))
    else:
        s += ['Сейчас: нет данных', 'Сутки: нет данных']
    s += stroka_mesyac(m, 3, ch, lim)
    s.append('')
    if g.get('ok') or razv:
        if razv:
            s.append('Развёрнуто:')
            for x in sorted(razv, key=lambda x: -(g.get('po_razv_sutki') or {}).get(x['imya'], 0.0)):
                sut = (g.get('po_razv_sutki') or {}).get(x['imya'])
                s.append(f'• {e(krasivo(x["imya"], x.get("model", "")))} · <code>{e(x["model"] or x["imya"])}</code>' + (f' · сутки {den(sut)}' if g.get('ok') and sut is not None else ''))
        elif g.get('uchetka'):
            if ishli:
                prichina = 'месячный лимит — вернёт владелец' if sost['hudshij'] == 'месячного' or (sost['pct_m'] or 0) >= VYSHE else 'суточный лимит — вернёт директор после смены суток'
                s.append('⛔ Развёртывания удалены сторожем' + (f' в {e(g["snyato_v"])}' if g.get('snyato_v') else '') + f': {prichina}')
            else:
                s.append('Развёрнуто: ничего — GPT сейчас денег не тратит')
    elif g.get('osh'):
        s.append(f'❗ Развёртывания не прочитаны: {e(g["osh"])}')
    if razv and not g.get('ok') and g.get('osh'):
        s.append(f'❗ Токены GPT не прочитаны — {e(g["osh"])}')
    if g.get('bez_ceny'):
        s.append('⚠️ Для ' + e(', '.join(g['bez_ceny'])) + ' нет цены — считаю по самой дорогой модели')
    s += ['', f'Зачем: {e(CZ.PO_NOMERU[3][3])}',
          'Сутки и «сейчас» — по токенам Azure (опоздание около минуты), по верхней цене, скользящие 24 часа; месяц — по счёту Azure (до суток)']
    s += podval(m, ch)[-3:]
    return '\n'.join(s), knopki_kartochki(3, False, True)


def kartochka(m: dict, n: int) -> tuple[str, dict]:
    ch = chisla(m)
    if sozdan(m, n) is False:
        return kartochka_ne_sozdan(m, n)
    sost = sostoyanie(m, n, ch)
    if n == 3:
        return kartochka_gpt(m, ch, sost)
    st = ch['po'].get(n) or {}
    lim = limit(m, n)
    pervaya = {'🛑': f'🛑 <b>{e(NAZVANIYA[n])} — лимит исчерпан</b>', '⚠️': f'⚠️ <b>{e(NAZVANIYA[n])} — близко к лимиту</b>',
               '❔': f'❔ <b>{e(NAZVANIYA[n])} — нет данных</b>'}.get(sost['znak'], f'🧾 <b>{e(NAZVANIYA[n])} — в пределах лимита</b>')
    s = [pervaya, e(V_PORTALE[n]), '']
    rabotayut = (m.get('rabotaet') or {}).get(n)
    s.append('Сейчас: ' + ('нет данных' if rabotayut is None else 'ничего не работает' if not rabotayut else f'работает {rabotayut} (цена в час отдельно не видна)'))
    s.append(f'Сутки: {dollary(st.get("segodnya"))}' + ('' if st.get('segodnya') is not None else ''))
    s += stroka_mesyac(m, n, ch, lim)
    if n == 1:
        p = m.get('potolki') or {}
        s.append(f'  A100: лимит {predel(p.get("gpu_a100"))} · A10: лимит {predel(p.get("gpu_a10"))} долл.')
    if n == 0:
        r = (m.get('rashod') or {}).get('drugie') or {}
        kurs, val = m.get('kurs'), ((m.get('rashod') or {}).get('valyuta') or '')
        znakomye, neznakomye = {}, []
        for imya, x in sorted(r.items(), key=lambda kv: -kv[1]):
            v = v_dollary(x, val, kurs)
            nazv = ZNAKI_PROSHE.get(imya.strip().lower())
            if nazv:
                znakomye[nazv] = znakomye.get(nazv, 0.0) + (v or 0.0)
            else:
                neznakomye.append((imya, v))
        if znakomye:
            s.append('  ' + ' · '.join(f'{k} {den(v)}' for k, v in znakomye.items()))
        if neznakomye:
            s.append('❗ незнакомое: ' + e(', '.join(f'{i} — {dollary(v)}' for i, v in neznakomye[:5])) + ', проверьте')
        elif r:
            s.append('  незнакомого нет')
    s += ['', f'Зачем: {e(CZ.PO_NOMERU[n][3])}'] + podval(m, ch)[-3:]
    return '\n'.join(s), knopki_kartochki(n, bool(rabotayut), False)
