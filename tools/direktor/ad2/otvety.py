#!/usr/bin/env python3
"""AD2 · ОТВЕТЫ ВЛАДЕЛЬЦА НА ❓ (Z165-n3, 28.12: сводка 10:39 показывала ❓460/❓461, на которые владелец уже ответил — TG 7430 «461 ок», 7426 «сначала покажи на 2»).

Раньше вопрос закрывался только отменой «vopros-N» из журнала владельца (`vladelec.voprosy_zakrytye`) или командой директора vopros-snyat; на router журнала владельца нет
(«журнала владельца нет»), поэтому ответ вопроса не закрывал. ОДНО правило: источник — файл слов владельца, который реально пишется на машине директора:
`~/.local/state/remlab/slova-uchet.txt` (строки «ДД.ММ ЧЧ:ММ<TAB>TG N владелец<TAB>«слова владельца» (❓N)»); срез `srez.sh` кладёт его копию на машину AD2
(`~/.local/state/remlab/ad2/slova-uchet-direktora.txt`). Переменная AD2_SLOVA_UCHET — список файлов через «:» вместо этих двух (тесты: путь во временной папке).

Ответ с номером ❓ закрывает вопрос, если:
  • слова владельца начинаются с номера (или номеров) и слова-ответа: «461 ок», «❓465 да», «465 да», «460 и 461 ок», «461 ок всегда все через тест …»;
    «461 разве не должно…», «461 о чем речь» — вопрос владельца, не ответ — не закрывает (слово после номера — не из ОТВЕТЫ);
  • или строка учёта помечает слова владельца номером вопроса — ««подними до 50» (❓464)», ««сначала покажи на 2» (❓466)» (так директор записывает ответ без номера);
    но если этот номер назван в самих словах явно («454 сначала я жду результат…»), решают слова после него: не слово-ответ — вопрос остаётся открытым, пометка не закрывает.
Закрыть можно только ОТКРЫТЫЙ вопрос реестра (`voprosy.sostoyanie`): число в «подними до 50» или «2 да» без такого вопроса ничего не делает. Закрытый так вопрос снимается событием
`ad2.vopros_snyat` (основание — TG и слова владельца) при выпуске, как командой директора; номер не переиспользуется."""
import os
import re

PUTI = ('~/.local/state/remlab/slova-uchet.txt', '~/.local/state/remlab/ad2/slova-uchet-direktora.txt')
OTVETY = frozenset({'да', 'нет', 'ок', 'окей', 'ok', 'okay', '+', 'согласен', 'согласна', 'принято', 'делай', 'делаем', 'хорошо', 'ладно', 'добро', 'подходит',
                    'верно', 'угу', 'ага', 'не', 'отмена', 'отменяй', 'пойдёт', 'пойдет'})
KAVYCHKI = re.compile(r'«([^»]*)»')
POMETKA = re.compile(r'❓\s*№?\s*(\d{1,5})')
NACHALO = re.compile(r'(?:^|[;,])[^\w❓№+]{0,3}((?:❓?\s*№?\s*\d{1,5}\s*(?:(?:[,/]|\bи\b)\s*)?)+)[.:)\-–—]?\s*([^\W\d_]+|\+)', re.I | re.M)   # «461 ок» · «460, 461 да» · «461 ок, 462 нет»


def puti():
    env = os.environ.get('AD2_SLOVA_UCHET')
    return [os.path.expanduser(x) for x in (env.split(':') if env is not None else PUTI) if x]


def prochitat(spisok=None):
    """→ [(tg, kogda, tekst)] — только строки владельца из всех файлов; нет файла — пропуск (источник необязателен)."""
    out = []
    for p in spisok if spisok is not None else puti():
        try:
            f = open(p, encoding='utf-8', errors='replace')
        except OSError:
            continue
        with f:
            for st in f:
                ch = st.rstrip('\n').split('\t', 2)
                if len(ch) == 3 and 'владелец' in ch[1] and ch[1].lstrip().startswith('TG'):
                    out.append((ch[1].replace('владелец', '').replace('(голос)', '').strip(), ch[0].strip(), ch[2].strip()))
    return out


def nomera_v_slovah(tekst):
    """→ (по номеру в начале слов, по пометке ❓N учёта): множества номеров вопросов, на которые это ответ."""
    kv = KAVYCHKI.findall(tekst)
    slova = ' '.join(kv) if kv else tekst
    pometka = {int(x) for x in POMETKA.findall(KAVYCHKI.sub(' ', tekst))} if kv else set()
    pryamo, yavnye = set(), set()
    for m in NACHALO.finditer(slova):
        nomera = {int(x) for x in re.findall(r'\d+', m[1])}
        yavnye |= nomera
        if m[2].lower() in OTVETY:
            pryamo |= nomera
    # Z180-n2 (28.12, TG 7484): номер, названный в словах явно, решают сами слова после него: «454 сначала я жду результат…» — не ответ, хотя директор приписал (❓454);
    # пометка учёта (❓N) закрывает только те вопросы, чьих номеров в словах нет («подними до 50» (❓464))
    return pryamo, pometka - yavnye


def zakryvayut(slova, otkrytye):
    """slova — prochitat(); otkrytye — номера открытых вопросов → {N: «TG … «слова»»} (последний по времени ответ). Номер не из открытых — не закрывается."""
    otkrytye = set(otkrytye)
    itog = {}
    for tg, kogda, tekst in slova:
        pryamo, pometka = nomera_v_slovah(tekst)
        for n in (pryamo | pometka) & otkrytye:
            itog[n] = f'ответ владельца {tg} ({kogda}): {tekst[:120]}'
    return itog
