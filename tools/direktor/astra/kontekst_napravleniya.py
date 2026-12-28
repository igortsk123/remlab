"""Z180-n1 (TG 7616/7617/7619): контекст направления N для первого вопроса в постоянную сессию Astra «napr<N>» (N = 0 — общая сессия директора).
Собирает markdown: что за направление, правила ответа, границы направлений, задачи направления из реестра (по делению Astra delenie-*.tsv или по 9-му полю zadachi.tsv),
пути кода, карточка (❗, рабочие, решения владельца, открытые ❓), слова владельца по этим задачам из учёта слов. Сети нет, секретов не читает. Использование:
    python3 -I kontekst_napravleniya.py <N> [--delenie файл] [--kartochka N.md | ASTRA_KARTOCHKI=папка] [--obshchaya obshchij.md] [--vyhod файл]
                                         [--zadachi zadachi.tsv] [--slova slova-uchet.txt] [--shapka glavnye-zadachi.txt]
Без --vyhod печатает в stdout. Источники по умолчанию — переменные ASTRA_ZADACHI, ASTRA_SLOVA, ASTRA_SHAPKA, ASTRA_DELENIE, иначе пути pakardev."""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'ad2'))
sys.path.insert(0, HERE)
import napravleniya6 as N6  # noqa: E402  — список направлений из шапки glavnye-zadachi.txt (один источник с выпуском AD2)
import delenie as DL  # noqa: E402

ZADACHI = os.path.expanduser('~/.local/share/remlab/zadachi.tsv')
SHAPKA = os.path.expanduser('~/.local/share/remlab/glavnye-zadachi.txt')
SLOVA = os.path.expanduser('~/remlab-logs/T-20261228-napravleniya/slova-uchet-1228.txt')
SKVOZNYE = os.path.join(HERE, 'skvoznye-astra-1228.md')
MAKS_BAJT = 24000          # весь контекст; больше — старые слова владельца обрезаются первыми
MAKS_SLOV = 40             # последних строк учёта слов по задачам направления
MAKS_STROKA_SLOV = 420
MAKS_ZAKRYTYH = 25
Z = re.compile(r'\bZ(\d+)\b')

PRAVILA = """Вы — советник Astra по направлению «{nazv}» (№{n}) проекта remlab: бесплатная платформа «планировка → 3D с реальной мебелью», доход — комиссия.
Эта сессия постоянная и знает ТОЛЬКО это направление: о других не рассуждайте, их вопросы — не сюда (границы — ниже).

## Как отвечать
- По-русски, просто и коротко, без терминов; у каждого пункта — «зачем».
- Первая строка — вердикт: 🟢 можно / 🟠 можно с поправками (какими) / 🔴 нельзя (почему). Дальше — до 5 строк причин и что делать.
- Режим только чтения: читайте только файлы, названные в вопросе; секреты (.env*, ключи, ACCESS.md, токены) не открывайте и значения не печатайте.
- Решения человека (цены, юридические вопросы, дизайн экранов, партнёрки) — владельцу, не вам: так и скажите.
- Не хватает данных — скажите прямо и что именно нужно; не придумывайте.
- Помните прошлые вопросы этой сессии и свои ответы: ссылайтесь на них, не противоречьте без причины."""

PRAVILA0 = """Вы — общая сессия Astra директора проекта remlab (бесплатная платформа «планировка → 3D с реальной мебелью», доход — комиссия). Над семью направлениями; у каждого
направления своя сессия Astra и свой ведущий. Вы отвечаете директору по общим вопросам: приоритеты, распределение рабочих, машин и лимитов между направлениями,
сквозные задачи и конфликты ведущих, приёмка сквозных результатов, общая сводка владельцу.

## Как отвечать
- По-русски, просто и коротко; первая строка — вердикт 🟢/🟠/🔴, дальше до 5 строк причин и что делать.
- Режим только чтения: читайте только файлы, названные в вопросе; секреты не открывайте и значения не печатайте.
- Решения человека (цены, юридические вопросы, дизайн экранов, партнёрки, бюджет сверх потолка) — владельцу, не вам.
- Не хватает данных — скажите прямо; не придумывайте. Помните прошлые вопросы сессии."""

# Черновая раскладка слов владельца БЕЗ номера Z (в учёте слов у многих записей Z в «куда» нет): по ключевым словам направления (деление Astra 28.12).
# Это подсказка директору при раскладке, а не истина: раздел в контексте помечен «возможно». Список правит директор.
KLYUCHEVYE = {
    1: r'AD2|директор|обход|сводк|будильник|страж|сторож|рабоч\w+ (стоят|простаив)|тем[аеуы] групп|ведущ',
    2: r'покрас|текстур|фактур|материал|альбедо|VecShape|Direct3D|Hunyuan|меш|модел[ьи]|блик|пятн|каталог|размер',
    3: r'\bЛК\b|кабинет|партн[её]р|админк|договор|счёт|тариф|\bAPI\b|\bапи\b|пакет|списани',
    4: r'\bCI\b|выкладк|стенд|деплой|прод\b|сервер|диск|резервн|бэкап|бекап|prepush|очередь пуша|Caddy',
    5: r'/try|\btry\b|тур\b|планировк|квартир|объявлени|рендер|редактор',
    6: r'Azure|Salad|Clore|расход|долл\.|кредит|потолок|cpu1|Startups|машин',
}
MAKS_KLYUCH = 15
RAZDELY_KARTOCHKI = ('❗ Требует внимания', 'Рабочие сейчас', 'Решения и разрешения владельца', 'Открытые ❓')   # начала заголовков «## …» карточки napr_kartochka.py


def razbor_zadach(tekst):
    """Строки реестра → список dict(id, razdel, sut, pr, chto, tg, gde, napr). Заголовки «#» и короткие строки пропускаются."""
    out = []
    for ln in tekst.splitlines():
        if not ln.strip() or ln.startswith('#'):
            continue
        c = ln.split('\t')
        if len(c) < 5 or not re.fullmatch(r'Z\d+', c[0].strip()):
            continue
        try:
            pr = int(c[3].strip())
        except ValueError:
            pr = 0
        g = lambda i: c[i].strip() if len(c) > i else ''  # noqa: E731
        out.append(dict(id=c[0].strip(), razdel=g(1), sut=g(2), pr=pr, chto=g(4), tg=g(5), gde=g(6), napr=g(8)))
    return out


def _obr(t, n):
    t = ' '.join((t or '').split())
    return t if len(t) <= n else t[:n - 1].rstrip() + '…'


def slova_po_zadacham(tekst, nomera, maks=MAKS_SLOV):
    """Строки учёта слов, где упомянута хоть одна Z направления; последние maks по порядку файла (файл идёт по времени)."""
    est = set(nomera)
    out = []
    for ln in tekst.splitlines():
        if ln.startswith('#') or not ln.strip():
            continue
        if est & set(Z.findall(ln)):
            out.append(_obr(ln, MAKS_STROKA_SLOV))
    return out[-maks:]


def slova_po_klyuchevym(tekst, n, uzhe):
    """Строки учёта слов от ВЛАДЕЛЬЦА, подходящие по ключевым словам направления n и не попавшие в «по Z» (uzhe); последние MAKS_KLYUCH."""
    rx = KLYUCHEVYE.get(n)
    if not rx:
        return []
    r = re.compile(rx, re.I)
    est = set(uzhe)
    out = []
    for ln in tekst.splitlines():
        if ln.startswith('#') or not ln.strip() or 'владел' not in ln.lower():
            continue
        s = _obr(ln, MAKS_STROKA_SLOV)
        if s not in est and r.search(ln):
            out.append(s)
    return out[-MAKS_KLYUCH:]


def iz_kartochki(tekst):
    """Из карточки направления (napr_kartochka.py N → N.md) берём разделы RAZDELY_KARTOCHKI как есть: ❗, рабочие, решения владельца, открытые ❓.
    Задачи и ход не берём (задачи уже в контексте полнее, ход — не для постоянной памяти). → список строк (пустой, если карточки нет)."""
    out, brat = [], False
    for ln in (tekst or '').splitlines():
        if ln.startswith('## '):
            brat = ln[3:].startswith(RAZDELY_KARTOCHKI)
        if brat:
            out.append(ln)
    return out


def _zadachi_napravleniya(n, reestr, delenie):
    """→ (список задач реестра направления, номера Z для поиска слов, Z из деления, которых нет в реестре)."""
    if delenie:
        d = next(x for x in delenie if x['n'] == n)
        est = set(d['z'])
        zz = [z for z in reestr if z['id'] in est]
        net = [z for z in d['z'] if z not in {x['id'] for x in zz}]
        return zz, {z[1:] for z in d['z']}, net
    zz = [z for z in reestr if z['napr'] == str(n)]
    return zz, {z['id'][1:] for z in zz}, []


def _hvost(sl, pk, obrezano):
    s = [f'## Слова владельца по задачам направления (учёт слов «N · что · куда», последние {len(sl)}; это записи директора, не стенограмма'
         + ('; остальное обрезано по размеру)' if obrezano else ')')]
    s.extend(sl if sl else ['Записей по задачам направления в учёте слов не найдено.'])
    if pk:
        s += ['', f'## Возможно по теме направления (отобрано по ключевым словам, не по номеру Z: могут быть лишние; последние {len(pk)})'] + pk
    return '\n'.join(s) + '\n'


def _obrezat(nachalo, sl, pk):
    tekst = nachalo + _hvost(sl, pk, False)
    obr_ = False
    while len(tekst.encode('utf-8')) > MAKS_BAJT and (sl or pk):
        obr_ = True
        if pk:
            pk = pk[1:]                                                    # сперва уходят «возможно по теме», старые — первыми
        else:
            sl = sl[1:]
        tekst = nachalo + _hvost(sl, pk, obr_)
    return tekst


def sobrat(n, zadachi_tekst, shapka_tekst, slova_tekst, kartochka_tekst='', delenie=None, skvoznye='', obshchaya='', bez_slov=False):
    """→ текст контекста. bez_slov=True — без разделов слов владельца (их кладёт razlozhit_kontekst.py целиком, дословно). Номер не из шапки/деления — ValueError (по-русски). delenie — список из delenie.chitat (иначе берётся 9-е поле реестра и шапка).
    kartochka_tekst — карточка направления (необязательно). n = 0 — общая сессия директора (нужно delenie)."""
    reestr = razbor_zadach(zadachi_tekst)
    if n == 0:
        if not delenie:
            raise ValueError('для общей сессии директора нужно деление направлений (--delenie)')
        chasti = ['# Общая сессия Astra директора — контекст сессии «napr0»\n', PRAVILA0, '', '## Направления (деление Astra 28.12)']
        for d in delenie:
            zz, _, net = _zadachi_napravleniya(d['n'], reestr, delenie)
            otkr = [z for z in zz if z['pr'] < 100]
            chasti.append(f'- №{d["n"]} {d["nazv"]} — открытых {len(otkr)} из {len(zz)} в реестре; задачи: {", ".join(d["z"])}; пути: {d["puti"] or "не заданы"}'
                          + (f'; нет в реестре: {", ".join(net)}' if net else ''))
        if skvoznye:
            chasti += ['', skvoznye.rstrip()]
        if obshchaya:
            chasti += ['', '## Карточка общего директора (состояние на момент сборки)', obshchaya.rstrip()]
        if bez_slov:
            return '\n'.join(chasti) + '\n'
        nom = {z[1:] for d in delenie for z in d['z']}
        sl = slova_po_zadacham(slova_tekst, nom, 30) if slova_tekst else []
        return _obrezat('\n'.join(chasti) + '\n\n', sl, [])
    if delenie:
        d = next((x for x in delenie if x['n'] == n), None)
        if d is None:
            raise ValueError(f'направления {n} нет в делении (есть: {", ".join(str(x["n"]) for x in delenie)})')
        nazv = d['nazv']
    else:
        spisok = N6.spisok_iz_shapki(shapka_tekst)
        nazv = dict(spisok).get(n)
        if nazv is None:
            raise ValueError(f'направления {n} нет в шапке (есть: {", ".join(str(a) for a, _ in spisok)})')
        d = None
    zz, nomera, net = _zadachi_napravleniya(n, reestr, delenie)
    otkr = sorted((z for z in zz if z['pr'] < 100), key=lambda z: (-z['pr'], z['id']))
    zakr = [z for z in zz if z['pr'] >= 100][-MAKS_ZAKRYTYH:]
    chasti = [f'# Направление {n} · {nazv} — контекст сессии Astra «napr{n}»\n', PRAVILA.format(n=n, nazv=nazv), '']
    if skvoznye:
        chasti += [skvoznye.rstrip(), '']
    if d and d['puti']:
        chasti += [f'## Основные пути кода направления\n{d["puti"]}', '']
    chasti.append(f'## Задачи направления (из реестра задач; открытых {len(otkr)}, закрытых {len([z for z in zz if z["pr"] >= 100])})')
    if not zz:
        chasti.append('Задач в реестре у направления пока нет.')
    for z in otkr:
        chasti.append(f'- {z["id"]} · {z["pr"]}% · {_obr(z["sut"] or z["chto"], 260)}' + (f' — {_obr(z["chto"], 220)}' if z['chto'] and z['sut'] else '') +
                      (f' · где: {_obr(z["gde"], 100)}' if z['gde'] else ''))
    if zakr:
        chasti.append(f'Закрытые (последние {len(zakr)}): ' + '; '.join(f'{z["id"]} {_obr(z["sut"] or z["chto"], 70)}' for z in zakr))
    if net:
        chasti.append(f'В делении есть, в реестре не найдены: {", ".join(net)}')
    chasti.append('')
    kk = iz_kartochki(kartochka_tekst)
    if kk:
        chasti.append('## Из карточки направления (состояние на момент сборки: ❗, кто работает, решения владельца, открытые ❓)')
        chasti.extend(x.replace('## ', '### ', 1) if x.startswith('## ') else x for x in kk)
        chasti.append('')
    if bez_slov:
        return '\n'.join(chasti) + '\n'
    sl = slova_po_zadacham(slova_tekst, nomera) if slova_tekst else []
    pk = slova_po_klyuchevym(slova_tekst, n, sl) if slova_tekst else []
    return _obrezat('\n'.join(chasti) + '\n', sl, pk)


def _chitat(put, obyazatelno):
    try:
        return open(put, encoding='utf-8', errors='replace').read()
    except OSError as e:
        if obyazatelno:
            raise SystemExit(f'не прочитан {put}: {e.strerror}')
        return ''


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('n', type=int)
    ap.add_argument('--vyhod')
    ap.add_argument('--zadachi', default=os.environ.get('ASTRA_ZADACHI', ZADACHI))
    ap.add_argument('--slova', default=os.environ.get('ASTRA_SLOVA', SLOVA))
    ap.add_argument('--shapka', default=os.environ.get('ASTRA_SHAPKA', SHAPKA))
    ap.add_argument('--delenie', default=os.environ.get('ASTRA_DELENIE'), help='delenie-*.tsv (деление Astra); нет — 9-е поле реестра и шапка')
    ap.add_argument('--kartochka', help='карточка направления N.md (napr_kartochka.py); по умолчанию — ASTRA_KARTOCHKI/N.md, если такая есть')
    ap.add_argument('--obshchaya', help='карточка общего директора obshchij.md (для N = 0)')
    a = ap.parse_args(argv)
    kart = a.kartochka
    if not kart and os.environ.get('ASTRA_KARTOCHKI'):
        kart = os.path.join(os.environ['ASTRA_KARTOCHKI'], f'{a.n}.md')
    try:
        delenie = DL.chitat(_chitat(a.delenie, True)) if a.delenie else None
        t = sobrat(a.n, _chitat(a.zadachi, True), _chitat(a.shapka, not delenie), _chitat(a.slova, False), _chitat(kart, False) if kart else '',
                   delenie, _chitat(SKVOZNYE, False) if delenie else '', _chitat(a.obshchaya, False) if a.obshchaya else '')
    except (ValueError, N6.Oshibka, DL.Oshibka) as e:
        raise SystemExit(f'контекст не собран: {e}')
    if a.vyhod:
        os.makedirs(os.path.dirname(os.path.abspath(a.vyhod)), exist_ok=True)
        tmp = a.vyhod + '.tmp'
        open(tmp, 'w', encoding='utf-8').write(t)
        os.replace(tmp, a.vyhod)
        print(f'контекст направления {a.n}: {a.vyhod} ({len(t.encode("utf-8"))} байт)')
    else:
        sys.stdout.write(t)
    return 0


if __name__ == '__main__':
    sys.exit(main())
