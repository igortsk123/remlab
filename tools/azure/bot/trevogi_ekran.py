"""«🔔 Тревоги» бота Azure (схема d1 § 6, 25.12): тревога — новое сообщение со значком по тяжести и кнопками; экран «за 7 дней»; «↩️ Как вернуть запуск».

Чистые функции без сети и без файлов: на входе строки журнала сторожа (`remlab_guard.py`, `azure_storozh.py`), на выходе HTML и кнопки.
Строки сторожа разбираются по их формам; не узнанное — показывается как есть с значком ⚠️ (тревогу не терять важнее красоты).
Ни ключей, ни тел ответов Azure тут нет: сторож пишет только имена ресурсов, числа и причины.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta, timezone

DNI = ('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')
ZA_DNEJ = 7
NA_STRANICE = 10
MAKS_STROK = 100
PREFIKSY = (('[проба: сделал бы] ', 'proba'), ('[чтение: сделал бы] ', 'chitat'))
KN_ZAPUSHCHENO = '🟢 Что запущено'
KN_VSE = '🔔 Все тревоги'
KN_KAK = '↩️ Как вернуть запуск'
KN_KLYUCH = '🔑 Вставить данные Azure'
KN_POROGI = '💰 Пороги денег'                              # то же слово, что KNOPKA_POROGI в боте
KN_PROVERIT = '🔄 Проверить'
KN_MENYU = '🏠 Меню'


def e(s) -> str:
    return html.escape(str(s), quote=False)


def kod(s) -> str:
    return f'<code>{e(s)}</code>'


def dni_slovom(n: int) -> str:
    n = abs(int(n))
    return f'{n} день' if n % 10 == 1 and n % 100 != 11 else f'{n} дня' if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else f'{n} дней'


def chislo(s) -> str:
    """«112.00» → «112», «0.85» → «0,85», «11.5» → «11,5» — как говорит человек."""
    try:
        v = float(str(s).replace(',', '.'))
    except ValueError:
        return str(s)
    if abs(v - round(v)) < 0.005:
        return str(int(round(v)))
    return (f'{v:.2f}'.rstrip('0') if v < 10 else f'{v:.1f}'.rstrip('0')).replace('.', ',')


def imya(res) -> str:
    return str(res).rstrip('/').rsplit('/', 1)[-1] or str(res)


def vid(res: str) -> str:
    """Что за ресурс — по пути Azure: «машину», «учётку GPT», «публичный адрес»…"""
    r = str(res).lower()
    for chast, slovo in (('/virtualmachines/', 'машину'), ('/virtualmachinescalesets/', 'набор машин'), ('/jobs/', 'задание'),
                         ('/accounts/', 'учётку GPT'), ('/publicipaddresses/', 'публичный адрес')):
        if chast in r:
            return slovo
    return 'ресурс'


def prichina(pr: str) -> str:
    """Причина срабатывания сторожа — словами (d1 § 6)."""
    s = str(pr).strip()
    m = re.fullmatch(r'живёт дольше (\d+) ч', s)
    if m:
        return f'работала дольше {m.group(1)} часов'
    if s == 'нет в заказах контроллера':
        return 'её никто не заказывал через нашу программу'
    m = re.fullmatch(r'размер (.+) не из списка', s)
    if m:
        return 'такой размер машин мы не заказывали'
    m = re.fullmatch(r'простой ≥ (\d+) мин', s)
    if m:
        return f'{m.group(1)} минут ничего не делала'
    m = re.fullmatch(r'нет цены (.+)', s)
    if m:
        return f'нет цены на {m.group(1)} в прайсе Azure'
    m = re.fullmatch(r'сервис «(.+?)» выключен владельцем', s)
    if m:
        return f'сервис «{m.group(1)}» выключен вами'
    if s == 'контроллер молчит, видеокарта работает':
        return 'наша программа пропала, а видеокарта работала'
    m = re.fullmatch(r'расход выше нормы: час ([\d.,]+), сутки ([\d.,]+)', s)
    if m:
        return f'расход выше нормы: за час {chislo(m.group(1))} долл., за сутки {chislo(m.group(2))} долл.'
    m = re.fullmatch(r'(A100|A10) больше (\d+)', s)
    if m:
        return f'одновременно больше {m.group(2)} видеокарт {m.group(1)}'
    m = re.fullmatch(r'видеокарт больше (\d+)', s)
    if m:
        return f'одновременно больше {m.group(1)} видеокарт'
    m = re.fullmatch(r'машин больше (\d+)', s)
    if m:
        return f'одновременно больше {m.group(1)} машин'
    m = re.fullmatch(r'ядер больше (\d+)', s)
    if m:
        return f'одновременно больше {m.group(1)} ядер'
    m = re.fullmatch(r'неизвестный ресурс: (.+?), тег .+', s)
    if m:
        return f'неизвестная вещь ({m.group(1)}) — не из нашего списка'
    if s.startswith('осиротевший публичный IP'):
        return 'публичный адрес остался без машины и без заказа'
    if s.startswith('срок жизни remlab-do вышел'):
        return 'срок жизни вышел, а ресурс не удалился'
    if s.startswith('метка срока remlab-do не читается'):
        return 'метка срока не читается'
    m = re.fullmatch(r'GPT по токенам: (.+)', s)
    if m:
        return '; '.join(predel(x) for x in m.group(1).split('; '))
    m = re.fullmatch(r'потолок сервиса «(.+?)»: месяц ([\d.,]+) долл\. ≥ ([\d.,]+)', s)
    if m:
        return f'расход сервиса «{m.group(1)}» за месяц {chislo(m.group(2))} долл. при потолке {chislo(m.group(3))}'
    if s.startswith('метка remlab-servis='):
        return 'метка сервиса не сходится с видом ресурса'
    return s[:160]


def predel(s: str) -> str:
    """«сутки 112.00 > 110», «месяц 90.00 долл. ≥ 80», «сутки 32.00 долл. ≥ 20» → «за сутки 112 долл. при пределе 110»."""
    m = re.fullmatch(r'(сутки|месяц) ([\d.,]+)(?: долл\.)? [>≥] ([\d.,]+)', s.strip())
    if m:
        return f'за {m.group(1) if m.group(1) == "месяц" else "сутки"} {chislo(m.group(2))} долл. при пределе {chislo(m.group(3))}'
    m = re.fullmatch(r'до конца кредита меньше (\d+) дней, продления нет', s.strip())
    if m:
        return f'кредит кончается меньше чем через {m.group(1)} дня, продления нет'
    m = re.fullmatch(r'Azure не читается > (\d+) мин при платных ресурсах', s.strip())
    if m:
        return f'Azure больше {m.group(1)} минут не отвечает, а платные машины работают'
    return s.strip()[:160]


def _bez_prefiksa(stroka: str) -> tuple[str, str]:
    for p, rezhim in PREFIKSY:
        if stroka.startswith(p):
            return stroka[len(p):], rezhim
    return stroka, 'boevoj'


SERVIS_KARTOCHKI = {                                         # слово сторожа → (что сделал, что с данными)
    'закрыть доступ': ('закрыл доступ к хранилищу', 'Данные целы, они никуда не делись. Доступ можно открыть в портале; пока расход выше потолка, сторож закроет снова.'),
    'выключить': ('остановил базу', 'Данные целы. Azure сам включит базу через 7 дней — сторож остановит снова, пока расход выше потолка.'),
    'удалить': ('удалил', 'Данные хранилищ, сейфа и базы не тронуты.'),                  # только старые строки журнала: сторож больше ничего не удаляет
    'остановить приложение': ('остановил приложение', 'Приложение и данные целы. Запустить приложение можно в портале; пока расход выше потолка, сторож остановит снова.'),
}
KNOPKI_ZAPUSHCHENO = [{'text': KN_ZAPUSHCHENO, 'callback_data': 'zapushcheno'}, {'text': KN_VSE, 'callback_data': 'tr_all'}]
KNOPKI_VOZVRAT = [{'text': KN_KAK, 'callback_data': 'tr_kak'}, {'text': KN_ZAPUSHCHENO, 'callback_data': 'zapushcheno'}]
KNOPKI_KLYUCH = [{'text': KN_KLYUCH, 'callback_data': 'klyuch'}]
KNOPKI_POROGI = [{'text': KN_POROGI, 'callback_data': 'porogi'}]

_DEISTVIE = re.compile(r'^(освободить виновника|освободить|остановить|закрыть доступ|выключить|остановить приложение|удалить|не трогать, ❗|не удалять: закрыть публичный доступ, ❗): (.+?) — (.+?) \(\+(\d)\)$')


def podpis_schetchika(chtenie: bool, n) -> str:
    """Z113 2.2: в чтении/пробе считаются пробные срабатывания — они права не снимают; настоящие («из 3») — только в боевом режиме."""
    return f'Пробных срабатываний за сутки: {n} (права не снимаются, пока сторож не боевой)' if chtenie else f'Срабатываний за сутки: {n} из 3'


def razobrat(stroka: str, schetchik: int | None = None) -> dict:
    """Строка журнала сторожа → {znak, tekst (HTML, до 5 строк), korotko (для экрана «за 7 дней», без HTML), knopki, chtenie}."""
    s0 = str(stroka).strip()
    s, rezhim = _bez_prefiksa(s0)
    cht = rezhim != 'boevoj'
    by = ' бы' if cht else ''
    primechanie = ['Пока сторож только читает: ничего не выключено.'] if cht else []

    def fakt(x):                                              # «уже сделано» — только в боевом режиме; в чтении говорит примечание
        return '' if cht else x

    def otvet(znak, zagolovok, korotko, *stroki, knopki=KNOPKI_ZAPUSHCHENO):
        return dict(znak=znak, tekst='\n'.join([f'{znak} <b>{zagolovok}</b>', *[x for x in stroki if x], *primechanie]), korotko=korotko, knopki=knopki, chtenie=cht)

    m = _DEISTVIE.match(s)
    if m:
        de, res, pr, sc = m.group(1), m.group(2), m.group(3), int(m.group(4))
        n, v = imya(res), vid(res)
        pr_ru = prichina(pr)
        sv = re.fullmatch(r'потолок сервиса «(.+?)»: .+', pr)
        if sv and de in SERVIS_KARTOCHKI:                    # потолок сервиса плана (директор 25.12, ❓57): данные и секреты сторож не стирает
            glag_s, fakt_s = SERVIS_KARTOCHKI[de]
            return otvet('⚠️', f'Сторож {glag_s}{by} {kod(n)}', f'{glag_s}{by} {n} — {pr_ru}', f'Почему: {e(pr_ru)}.', fakt(fakt_s),
                         *([podpis_schetchika(cht, schetchik)] if sc and schetchik is not None else []))
        vk = re.fullmatch(r'сервис «(.+?)» выключен владельцем', pr)
        if vk and de in SERVIS_KARTOCHKI:                    # владелец выключил сервис, а ресурс есть (переключатель): тот же ответ сторожа
            glag_s, fakt_s = SERVIS_KARTOCHKI[de]
            return otvet('⚠️', f'Сторож {glag_s}{by} {kod(n)}', f'{glag_s}{by} {n} — {pr_ru}', f'Почему: {e(pr_ru)}.', fakt(fakt_s))
        if vk and de.startswith('не трогать'):
            return otvet('❗', f'Сервис «{e(vk.group(1))}» выключен вами, но ресурс есть', f'«{vk.group(1)}» выключен вами, ресурс есть', 'Сторож секреты и данные не стирает и сам ничего не выключал: это решает человек.')
        if sv and de.startswith('не трогать'):
            return otvet('❗', f'Расход сервиса «{e(sv.group(1))}» выше потолка', f'расход «{sv.group(1)}» выше потолка — {pr_ru}', f'Почему: {e(pr_ru)}.',
                         'Сторож секреты и данные не стирает и сам ничего не выключал: это решает человек. Чинит директор.')
        if de.startswith(('не трогать', 'не удалять')):
            return otvet('❗', f'Сторож заметил {v} {kod(n)}', f'заметил {n} — {pr_ru}', f'Почему: {e(pr_ru)}.',
                         'Сам не выключал: это решает человек. Чинит директор.')
        if de == 'остановить' and pr.startswith('GPT по токенам'):
            return otvet('⚠️', f'Сторож выключил{by} GPT: учётка {kod(n)}', f'выключил{by} GPT {n} — {pr_ru}', f'Почему: {e(pr_ru)}.', fakt('Деньги за GPT больше не растут.'),
                         *([podpis_schetchika(cht, schetchik)] if sc and schetchik is not None else []))
        glag = {'освободить виновника': 'выключил виновника расхода', 'остановить': 'остановил'}.get(de, 'выключил')
        return otvet('⚠️', f'Сторож {glag}{by} {v} {kod(n)}', f'{glag}{by} {n} — {pr_ru}', f'{e(pr_ru[:1].upper() + pr_ru[1:])}.',
                     fakt('Диск сохранён, данные целы.') if v == 'машину' and de.startswith('освободить') else '',
                     *([podpis_schetchika(cht, schetchik)] if sc and schetchik is not None else []))
    if s.startswith('снять Contributor у remlab-controller СРАЗУ'):
        m2 = re.match(r'снять Contributor у remlab-controller СРАЗУ \((.*?)\); ', s)
        prs = [predel(x) for x in (m2.group(1).split('; ') if m2 else [])]
        return otvet('🛑', f'Сторож остановил{by} всё и отключил{by} запуск новых машин', 'остановил всё и отключил запуск — ' + ('; '.join(prs) or 'денежный предел'),
                     f'Почему: {e("; ".join(prs))}.' if prs else '', fakt('Машины выключены (сами машины и диски остаются, платить придётся только за диск), развёртывания GPT сняты. Данные (хранилища, базы) целы.'),
                     'Вернуть запуск можете только вы.', knopki=KNOPKI_VOZVRAT)
    if s.startswith('снять Contributor у remlab-controller (третье срабатывание'):
        return otvet('🛑', f'Сторож остановил{by} всё и отключил{by} запуск новых машин', 'остановил всё — третье срабатывание за сутки',
                     'Почему: третье срабатывание за сутки.', fakt('Все машины выключены, диски и данные целы.'), 'Вернуть запуск можете только вы.', knopki=KNOPKI_VOZVRAT)
    m = re.fullmatch(r'роль Contributor у remlab-controller снята \((\d+)\)(?:; ❗ ещё (\d+) вне группы — снять не могу)?', s)
    if m:
        return otvet('🛑', 'Право запускать машины у контроллера снято', 'право контроллера снято',
                     fakt('Новые машины создаваться не будут.'), f'❗ Ещё {m.group(2)} назначений вне группы — снять не могу, это решает владелец.' if m.group(2) else '',
                     'Вернуть запуск можете только вы.', knopki=KNOPKI_VOZVRAT)
    m = re.fullmatch(r'❗ роль не снята: (.+)', s)
    if m:
        return otvet('❗', 'Не смог снять право запуска у контроллера', 'не смог снять право контроллера', f'Причина: {e(m.group(1)[:160])}.', 'Пробую ещё раз на следующем проходе. Чинит директор.')
    m = re.fullmatch(r'❗ GPT: (.+?) — (?:снимаю|сняла бы) развёртывания учётки (.+?); вернуть: .*', s)
    if m:
        pr_ru = predel(m.group(1))
        return otvet('⚠️', f'Сторож снял{by} GPT: учётка {kod(m.group(2))}', f'снял{by} GPT {m.group(2)} — {pr_ru}', f'Почему: {e(pr_ru)}.',
                     'Вернёт директор — по вашему слову.')
    m = re.fullmatch(r'❗ потолок GPT по токенам (?:сейчас )?не работает(?: уже ([0-9]+) мин)?: (.+)', s)
    if m:
        return otvet('❗', 'Потолок GPT не работает' + (f' уже {m.group(1)} мин' if m.group(1) else ' сейчас'), 'потолок GPT не работает', f'Причина: {e(m.group(2)[:160])}.',
                     'Деньги за GPT не ограничены, пока это не починят. Чинит директор.')
    m = re.fullmatch(r'❗ потолки сервисов по счёту Azure (?:сейчас )?не работают(?: уже ([0-9]+) мин)?: (.+)', s)
    if m:
        return otvet('❗', 'Потолки сервисов не работают' + (f' уже {m.group(1)} мин' if m.group(1) else ' сейчас'), 'потолки сервисов не работают', f'Причина: {e(m.group(2)[:160])}.',
                     'Деньги по хранилищам, очереди, реестру и базе не ограничены, пока это не починят. Чинит директор.')
    m = re.fullmatch(r'❗ цены размеров машин (?:сейчас )?не известны(?: уже ([0-9]+) мин)?: (.+)', s)
    if m:
        return otvet('❗', 'Не знаю цену машины' + (f' уже {m.group(1)} мин' if m.group(1) else ' сейчас'), 'цена машины не известна', f'Размер: {e(m.group(2)[:160])}.',
                     'Сторож ничего не выключал: расход считает с запасом, по самой дорогой цене такого класса. Чинит директор.')
    m = re.fullmatch(r'цены размеров машин снова известны \(не были известны ([0-9]+) мин\)', s)
    if m:
        return otvet('✅', 'Цена машины снова известна', f'цена машины снова известна, не знал {m.group(1)} мин', f'Не знал {m.group(1)} минут.')
    m = re.fullmatch(r'❗ заказы контроллера (?:сейчас )?не читаются(?: уже ([0-9]+) мин)?: (.+)', s)
    if m:
        return otvet('❗', 'Заказы контроллера не читаются' + (f' уже {m.group(1)} мин' if m.group(1) else ' сейчас'), 'заказы контроллера не читаются', f'Причина: {e(m.group(2)[:160])}.',
                     'Сторож не отличает «свою» машину от чужой, пока это не починят. Чинит директор.')
    m = re.fullmatch(r'заказы контроллера снова читаются \(не читались ([0-9]+) мин\)', s)
    if m:
        return otvet('✅', 'Заказы контроллера снова читаются', f'заказы контроллера снова читаются, не читались {m.group(1)} мин', f'Не читались {m.group(1)} минут.')
    m = re.fullmatch(r'потолок GPT по токенам снова работает \(не работал ([0-9]+) мин\)', s)
    if m:
        return otvet('✅', 'Потолок GPT снова работает', f'потолок GPT снова работает, не работал {m.group(1)} мин', f'Не работал {m.group(1)} минут.')
    m = re.fullmatch(r'потолки сервисов по счёту Azure снова работают \(не работали ([0-9]+) мин\)', s)
    if m:
        return otvet('✅', 'Потолки сервисов снова работают', f'потолки сервисов снова работают, не работали {m.group(1)} мин', f'Не работали {m.group(1)} минут.')
    m = re.fullmatch(r'(гашу|удаляю|закрываю доступ|выключаю): (.+?) — принято (\d+)', s)
    if m:
        glag_p = {'удаляю': 'удаляет', 'гашу': 'выключает', 'выключаю': 'выключает', 'закрываю доступ': 'закрывает доступ к'}[m.group(1)]
        return otvet('⚠️', f'Сторож {glag_p} {kod(m.group(2))}', f'{glag_p} {m.group(2)}',
                     f'Azure принял команду (код {m.group(3)}).', 'Проверьте через пять минут в «Что запущено».')
    m = re.fullmatch(r'остановлено: (.+)', s)
    if m:
        return otvet('✅', f'{kod(m.group(1))} остановлена', f'{m.group(1)} остановлена', 'Больше денег не берёт.')
    m = re.fullmatch(r'❗ не гаснет после (\d+) попыток: (.+)', s)
    if m:
        return otvet('❗', f'Не смог выключить {kod(m.group(2))}', f'не смог выключить {m.group(2)} — {m.group(1)} попыток', f'Пробовал {m.group(1)} раз — не гаснет.', 'Деньги идут. Чинит директор.')
    m = re.fullmatch(r'❗ не удалось (.+?): (.+)', s)
    if m:
        return otvet('❗', f'Не смог выключить {kod(m.group(1))}', f'не смог выключить {m.group(1)}', f'Причина: {e(m.group(2)[:160])}.', 'Пробую ещё раз через минуту.')
    m = re.fullmatch(r'Azure не читается(?:: (.+))?', s)
    if m:
        return otvet('❗', 'Сторож не видит Azure', 'не видит Azure' + (f' — {m.group(1)}' if m.group(1) else ''), f'Причина: {e(m.group(1)[:160])}.' if m.group(1) else '',
                     'Пока не вижу — проверить машины не могу. Пробую каждую минуту.')
    m = re.fullmatch(r'Azure снова читается \(не читался (\d+) мин\)', s)
    if m:
        return otvet('✅', 'Сторож снова видит Azure', f'снова видит Azure, не видел {m.group(1)} мин', f'Не видел {m.group(1)} минут.')
    m = re.fullmatch(r'счётчик (\d) из 3 — осталась одна попытка', s)
    if m:
        return otvet('⚠️', f'Срабатываний за сутки: {m.group(1)} из 3', f'срабатываний за сутки {m.group(1)} из 3', 'Ещё одно — и сторож остановит всё и отключит запуск.')
    m = re.fullmatch(r'❗ Размер машины «(.+?)» сменился: (.+)', s)
    if m:                                                    # К5, Z182-n11: cpu1 сменила размер — только сообщаем, ничего не гасим
        return otvet('❗', f'Размер машины {kod(m.group(1))} сменился', f'размер {m.group(1)} сменился', e(m.group(2)[:300]), 'Машина работает как работала, ничего не выключено.')
    m = re.fullmatch(r'Сервис «(.+?)»: израсходовано 90 % месячного лимита\. (.+)', s)
    if m:                                                    # К5, ❓375: за 90 % лимита — одно сообщение на сервис в месяц, без сумм
        return otvet('⚠️', f'Сервис «{e(m.group(1))}»: 90 % месячного лимита', f'«{m.group(1)}» — 90 % месячного лимита', e(m.group(2)), knopki=KNOPKI_POROGI)
    return otvet('⚠️', 'Сторож денег Azure', s[:120], e(s[:500]))


def soobshchenie(stroka: str, schetchik: int | None = None) -> tuple[str, dict]:
    z = razobrat(stroka, schetchik)
    return z['tekst'], {'inline_keyboard': [z['knopki']]}


def napominanie_klyucha(srok: datetime, seichas: datetime) -> tuple[str, dict]:
    dni = (srok - seichas).days
    zag = (f'Ключ сторожа кончится через {dni_slovom(dni)} — {srok.strftime("%d.%m.%Y")}' if srok > seichas else f'Ключ сторожа кончился {srok.strftime("%d.%m.%Y")}')
    return (f'⏰ <b>{zag}</b>\n'
            'Без ключа сторож перестанет видеть Azure и выключать лишнее.\nВставьте данные Azure — я сделаю сторожу новый ключ.'), {'inline_keyboard': [KNOPKI_KLYUCH]}


KURS_STARYJ_DNEJ = 40   # курс фунта старше — напоминаем (Z113 ❓58/❓60: обновлять раз в месяц)


KREDIT_PORYADOK = (7,)   # К5: кредит — напоминаем за 7 дней и раньше, КАЖДЫЙ день, пока дату не продлили; после конца — один раз (порог -1)


def porog_kredita(dni: int) -> int | None:
    """Какой порог напоминания уже наступил: наименьший из (30, 14, 7, 3, 1, 0), не меньший числа оставшихся дней; кончился — -1; ещё далеко — None."""
    if dni < 0:
        return -1
    return min((x for x in KREDIT_PORYADOK if dni <= x), default=None)




def napominanie_ostatka(ostatok: str, rezerv: str, seichas: datetime) -> tuple[str, dict]:
    """⏰ остаток кредита Azure — по записи владельца, не по расчёту бота — уже не больше резерва. Только факт и что проверить."""
    return (f'⏰ <b>Кредит Azure почти кончился: {ostatok}</b>\nЭто остаток по вашей записи; резерв, ниже которого я напоминаю, — {rezerv} долл.\n'
            'Проверьте в портале Azure (Cost Management → Credits), сколько осталось на самом деле, и скажите директору новую цифру: он поправит '
            '<code>kredit_ostatok</code> в файле порогов.'), {'inline_keyboard': [[{'text': KN_MENYU, 'callback_data': 'menu'}]]}


def napominanie_kredita(konec, seichas: datetime, ostatok=None) -> tuple[str, dict]:
    """⏰ кредит Azure скоро кончится / кончился. Остаток, если владелец его записывал, — одной строкой. Куда дальше — решает владелец, поэтому только факт и что проверить."""
    dni = (konec - seichas.date()).days
    if dni > 0:
        zag = f'Кредит Azure кончится через {dni_slovom(dni)} — {konec.strftime("%d.%m.%Y")}'
    elif dni == 0:
        zag = f'Кредит Azure кончается сегодня — {konec.strftime("%d.%m.%Y")}'
    else:
        zag = f'Кредит Azure кончился {konec.strftime("%d.%m.%Y")}'
    telo = ('После этого расходы Azure пойдут по обычной оплате.' if dni >= 0 else 'Расходы Azure теперь идут по обычной оплате.')
    return (f'⏰ <b>{zag}</b>\n' + (f'Остаток, который вы записывали: {ostatok}.\n' if ostatok else '') + telo +
            '\nПроверьте в портале Azure (Cost Management → Credits), чем оплата продолжится, и скажите директору, если дата другая: он поправит '
            '<code>kredit_konec</code> в файле порогов.'), {'inline_keyboard': [[{'text': KN_MENYU, 'callback_data': 'menu'}]]}


def napominanie_kursa(kurs: float, data, seichas: datetime) -> tuple[str, dict]:
    """⏰ курс фунта в файле порогов записан давно: суммы в фунтах считаются по нему. Обновляет директор (бот курс не меняет)."""
    dni = (seichas.date() - data).days
    k = f'{kurs:g}'.replace('.', ',')
    return (f'⏰ <b>Курсу фунта {dni_slovom(dni)} — записан {data.strftime("%d.%m.%Y")}</b>\n'
            f'В файле порогов стоит {k} долл. за фунт. Суммы счёта Azure в фунтах пересчитываются по нему и могут врать, '
            'а потолки сервисов считаются по этим суммам.\nСкажите директору: пусть возьмёт курс из портала Azure и запишет в файл порогов '
            '<code>kurs_gbp</code> и <code>kurs_data</code>.'), {'inline_keyboard': [[{'text': KN_MENYU, 'callback_data': 'menu'}]]}


def kak_vernut() -> tuple[str, dict]:
    tekst = ('↩️ <b>Как вернуть запуск</b>\n'
             '1. portal.azure.com → Resource groups → RemLab\n'
             '2. Access control (IAM) → Add → Add role assignment\n'
             '3. Contributor → Next → Select members → remlab-controller\n'
             '4. Review + assign\n'
             f'После этого нажмите «{KN_PROVERIT}» — скажу, вернулось ли.')
    return tekst, {'inline_keyboard': [[{'text': KN_PROVERIT, 'callback_data': 'tr_prov'}, {'text': KN_MENYU, 'callback_data': 'menu'}]]}


def proverka_vozvrata(puls: dict | None, svezho: bool) -> tuple[str, dict]:
    """«🔄 Проверить»: по пульсу сторожа. Метку «право снято» сбрасывает директор командой сторожа — пока её нет, запуск считается остановленным."""
    knopki = {'inline_keyboard': [[{'text': KN_PROVERIT, 'callback_data': 'tr_prov'}, {'text': KN_MENYU, 'callback_data': 'menu'}]]}
    if not puls or not svezho:
        return ('❔ <b>Сторож не отвечает — проверить не могу</b>\nПульса сторожа нет или он старый. Скажите директору.'), knopki
    if puls.get('rol_snyata'):
        return ('🛑 <b>Запуск пока остановлен</b>\nСторож помнит, что право у контроллера снято. Выдали роль в портале — скажите директору «право вернул»: '
                'он сбросит метку у сторожа, и я напишу, что запуск вернулся.'), knopki
    return ('✅ <b>Запуск вернулся</b>\nСторож не держит право снятым: контроллер снова может создавать машины.'), {'inline_keyboard': [[{'text': KN_MENYU, 'callback_data': 'menu'}]]}


def zapisi_iz_zhurnala(syrye: str, seichas: datetime, usechen: bool) -> list[tuple[datetime, str]]:
    """Построчный JSON журнала → [(ts, строка)] за 7 дней, новые первыми. Битые строки пропускаются; `usechen` — первая строка среза обрезана."""
    stroki = syrye.splitlines()
    if usechen:
        stroki = stroki[1:]
    out = []
    for x in stroki:
        try:
            z = json.loads(x)
            ts, tekst = datetime.fromisoformat(str(z['ts'])), str(z['stroka'])
        except (ValueError, KeyError, TypeError):
            continue
        ts = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        if seichas - ts <= timedelta(days=ZA_DNEJ):
            out.append((ts, tekst))
    out.sort(key=lambda p: p[0], reverse=True)
    return out


def ekran(zapisi: list[tuple[datetime, str]], tz, pokazat: int = NA_STRANICE) -> tuple[str, dict]:
    """«🔔 Тревоги за 7 дней: N»: новые сверху, одинаковые подряд свёрнуты (×N), по 10 строк, «📋 Ещё» даёт следующие."""
    pokazat = max(NA_STRANICE, min(MAKS_STROK, int(pokazat)))
    gruppy: list[list] = []                                    # от новых к старым: [ts новой, ts старой, сколько, значок, коротко]
    for ts, s in zapisi:
        z = razobrat(s)
        if gruppy and gruppy[-1][4] == z['korotko'] and gruppy[-1][3] == z['znak']:
            gruppy[-1][1], gruppy[-1][2] = ts, gruppy[-1][2] + 1
        else:
            gruppy.append([ts, ts, 1, z['znak'], z['korotko']])
    if not gruppy:
        return '🔔 <b>За 7 дней тревог не было</b> ✅', {'inline_keyboard': [[{'text': KN_MENYU, 'callback_data': 'menu'}]]}
    stroki = []
    for t0, t1, n, znak, kor in gruppy[:pokazat]:
        t = t0.astimezone(tz)
        stroki.append(f'{DNI[t.weekday()]} {t.strftime("%d.%m %H:%M")} {znak} {e(kor[:90])}' + (f' (×{n})' if n > 1 else ''))
    ryad = []
    if len(gruppy) > pokazat and pokazat < MAKS_STROK:
        ryad.append({'text': '📋 Ещё', 'callback_data': f'tr:{pokazat + NA_STRANICE}'})
    ryad.append({'text': KN_MENYU, 'callback_data': 'menu'})
    return f'🔔 <b>Тревоги за 7 дней: {len(zapisi)}</b>\n' + '\n'.join(stroki), {'inline_keyboard': [ryad]}
