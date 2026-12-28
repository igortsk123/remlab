#!/usr/bin/env python3
"""AD2 · ВОПРОСЫ ВЛАДЕЛЬЦУ (Z110 п. 6, аудит 17 раздел 2; владелец TG 4037 «❓ N. вопрос — советую …» без номера задачи, TG 6231 сквозная нумерация).

Вопрос = «❓ N · что решить — советую что». Один постоянный номер N на вопрос; номера задачи («Z32 ·») владельцу нет: старая запись «❓ N · Z32 · …» принимается, номер задачи из
текста убирается; номер задачи в самом тексте вопроса или совета — вопрос не по формату (владельцу не уходит, в /plan и директору). Номер можно не давать — тогда он следующий за
всеми известными (и закрытыми владельцем тоже), а тот же вопрос по тексту получает прежний номер.

Реестр открытых вопросов — события истории (новых таблиц нет, ключ — номер):
  `ad2.vopros` (subject `vopros-N`; nomer, vopros, sovet, sha) — вопрос принят при выпуске; повторная подача того же вопроса события не создаёт (повторная доставка после сбоя транспорта —
  тот же номер, тот же текст); тот же номер с другим текстом — событие с `izmenen=True`, номер прежний;
  `ad2.vopros_snyat` (nomer, osnovanie) — директор снял вопрос (dostavka.py vopros-snyat); снятый больше не возвращается, номер не переиспользуется.
Открыт = принят, не снят директором и не закрыт владельцем (отмена «vopros-N», `vladelec.voprosy_zakrytye`). Открытые идут в КАЖДЫЙ выпуск, пока не отвечены, даже если директор
в этот раз их не передал; в сообщение — не больше `MAKS_VOPROSOV` с БОЛЬШИМИ номерами (новые первыми; старые неотвеченные владелец уже видел — слово директора 28.12), остальные в /plan. Запись событий — только когда выпуск создан (нет выпуска — реестр не меняется)."""
import json
import re

import store as s

RAZBOR = re.compile(r'^❓\s*(?:(\d+)\s*[·.:]\s*)?(?:Z\d+[а-я]?\s*·\s*)?(\S.*?)\s+—\s+советую\s+(\S.*)$')
ZADACHA = re.compile(r'\bZ\d+', re.I)
KOSYE = re.compile(r'\\+(?=[_*\[\]()~`>#+\-=|{}.!])')      # Z110 д1: обратная косая перед знаком markdownv2 — след экранирования директора; сводка экранирует сама (sv.esc), второй раз нельзя
POHOZHE_NA_NOMER = re.compile(r'^(\d+)\s*[.)·:,;\-–—]')


def snyat_kosye(t):
    """«232\\. текст» и «232\\\\. текст» → «232. текст»: косые, стоящие перед знаками markdownv2, убираются до экранирования (иначе владельцу «232\\\\\\. …»)."""
    return KOSYE.sub('', t or '')


def razobrat(stroka):
    """→ (nomer|None, vopros, sovet) или None, если не «❓ [N ·] вопрос — советую …» или в тексте номер задачи. Экранированная точка («❓ 232\\. …») — тоже номер."""
    m = RAZBOR.match(snyat_kosye(stroka).strip())
    if not m or ZADACHA.search(m[2]) or ZADACHA.search(m[3]):
        return None
    return (int(m[1]) if m[1] else None), ' '.join(m[2].split()), ' '.join(m[3].split())


def pohozhe_na_nomer(vopros):
    """Текст вопроса начинается с числа и разделителя («232. …», «232) …», «232 — …») — вероятно, это номер, поданный не по форме → N или None."""
    m = POHOZHE_NA_NOMER.match(vopros or '')
    return int(m[1]) if m else None


def stroka(nomer, vopros, sovet):
    return f'❓ {nomer} · {vopros} — советую {sovet}'


def otpechatok(vopros, sovet):
    return s.sha(s.encode([vopros.casefold(), sovet.casefold()]))[:12]


def sostoyanie(c):
    """{N: dict(vopros, sovet, sha, snyat)} по истории."""
    reg = {}
    for kind, subj, det in c.execute("SELECT kind, subject, details FROM history WHERE kind IN ('ad2.vopros','ad2.vopros_snyat') ORDER BY seq"):
        d = json.loads(det)
        n = d['nomer']
        if kind == 'ad2.vopros':
            reg[n] = dict(vopros=d['vopros'], sovet=d['sovet'], sha=d['sha'], snyat=reg.get(n, {}).get('snyat', False))
        elif n in reg:
            reg[n]['snyat'] = True
    return reg


def rasschitat(c, voprosy, now=None, slova=None):
    """→ (строки к выпуску: открытые по номерам + не по формату как есть, что записать при выпуске, заметки директору). Ничего не пишет.
    slova — слова владельца (otvety.prochitat): ответ с номером ❓ («461 ок», «❓465 да», пометка учёта «(❓464)») закрывает открытый вопрос — он не идёт в выпуск, а при выпуске
    снимается событием ad2.vopros_snyat (Z165-n3: ответ на ❓460/❓461 не закрывал вопрос, сводка 28.12 10:39 показывала их снова)."""
    import vladelec
    reg = sostoyanie(c)
    zakryto = vladelec.voprosy_zakrytye(c, now.isoformat() if getattr(now, 'tzinfo', None) else None)
    otvety = {}
    if slova:
        import otvety as ot
        otvety = ot.zakryvayut(slova, [n for n, x in reg.items() if not x['snyat'] and n not in zakryto])
        zakryto = set(zakryto) | set(otvety)
    po_sha = {x['sha']: n for n, x in reg.items()}
    dannye = [razobrat(x) for x in voprosy if x.strip()]
    sleduyushchij = max([0, *reg, *zakryto, *(r[0] for r in dannye if r and r[0] is not None)]) + 1       # и номера, названные директором в этом же вызове
    zapisat, zametki, plohie = [], [], []
    novye = {}                                                     # то, что принято в этом вызове (до записи): N → dict
    for st in voprosy:
        if not st.strip():
            continue
        r = razobrat(st)
        if not r:
            plohie.append(snyat_kosye(st))
            continue
        n, vopros, sovet = r
        pohozhe = pohozhe_na_nomer(vopros) if n is None else None
        if pohozhe is not None:                                    # «❓ · 232. текст»: молча новый номер не даём — вопрос в выпуск не берём, директору строка
            zametki.append(f'вопрос «{vopros[:50]}» похож на номер {pohozhe} — подай как «❓ {pohozhe} · …»; в выпуск не взят')
            continue
        sha = otpechatok(vopros, sovet)
        vse = {**reg, **novye}
        po_sha_vse = {**po_sha, **{x['sha']: k for k, x in novye.items()}}
        if n is None:
            if sha in po_sha_vse:
                n = po_sha_vse[sha]                                # тот же вопрос — прежний номер
            else:
                n = sleduyushchij
                sleduyushchij += 1
                zametki.append(f'вопросу «{vopros[:50]}» присвоен номер {n}')
        elif n in zakryto or vse.get(n, {}).get('snyat'):
            zametki.append(f'вопрос {n} уже закрыт владельцем или снят — не отправляю, номер не переиспользуется')
            continue
        elif n not in vse and sha in po_sha_vse:
            zametki.append(f'вопрос «{vopros[:50]}» уже открыт под номером {po_sha_vse[sha]} — новый номер {n} не создан')
            n = po_sha_vse[sha]
        if n in zakryto or vse.get(n, {}).get('snyat'):
            zametki.append(f'вопрос {n} уже закрыт владельцем или снят — не отправляю')
            continue
        if n in vse and vse[n]['sha'] == sha:
            continue                                               # повторная подача — нового вопроса нет
        if n in vse:
            zametki.append(f'вопрос {n}: текст изменён, номер прежний')
        novye[n] = dict(vopros=vopros, sovet=sovet, sha=sha, snyat=False)
        zapisat.append(dict(nomer=n, vopros=vopros, sovet=sovet, sha=sha, izmenen=n in vse))
    for n, osn in sorted(otvety.items()):
        zapisat.append(dict(nomer=n, snyat=True, osnovanie=osn))
        zametki.append(f'вопрос {n} закрыт: {osn[:110]}')
    itog = {**{n: x for n, x in reg.items()}, **novye}
    otkrytye = [stroka(n, x['vopros'], x['sovet']) for n, x in sorted(itog.items()) if not x['snyat'] and n not in zakryto]
    return otkrytye + plohie, zapisat, zametki


def zapisat(c, sobytiya):
    for e in sobytiya:
        if e.get('snyat'):                                         # ответ владельца закрыл вопрос (otvety.py) — как команда директора vopros-snyat
            s.audit(c, 'ad2.vopros_snyat', f"vopros-{e['nomer']}", nomer=e['nomer'], osnovanie=e['osnovanie'][:300])
        else:
            s.audit(c, 'ad2.vopros', f"vopros-{e['nomer']}", **e)
