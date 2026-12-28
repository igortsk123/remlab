"""Z180-n1 (TG 7616/7617): контекст направления N для первого вопроса в постоянную сессию Astra «napr<N>».
Собирает markdown: что за направление, правила ответа, задачи направления из реестра (zadachi.tsv, 9-е поле), слова владельца по этим задачам из учёта слов.
Ничего не вызывает по сети и не читает секреты. Использование:
    python3 -I kontekst_napravleniya.py <N> [--vyhod файл] [--zadachi zadachi.tsv] [--slova slova-uchet.txt] [--shapka glavnye-zadachi.txt]
Без --vyhod печатает в stdout. Источники по умолчанию — переменные ASTRA_ZADACHI, ASTRA_SLOVA, ASTRA_SHAPKA, иначе пути pakardev."""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'ad2'))
import napravleniya6 as N6  # noqa: E402  — список направлений из шапки glavnye-zadachi.txt (один источник с выпуском AD2)

ZADACHI = os.path.expanduser('~/.local/share/remlab/zadachi.tsv')
SHAPKA = os.path.expanduser('~/.local/share/remlab/glavnye-zadachi.txt')
SLOVA = os.path.expanduser('~/remlab-logs/T-20261228-napravleniya/slova-uchet-1228.txt')
MAKS_BAJT = 24000          # весь контекст; больше — старые слова владельца обрезаются первыми
MAKS_SLOV = 40             # последних строк учёта слов по задачам направления
MAKS_STROKA_SLOV = 420
MAKS_ZAKRYTYH = 25
Z = re.compile(r'\bZ(\d+)\b')

PRAVILA = """Вы — советник Astra по направлению «{nazv}» (№{n}) проекта remlab: бесплатная платформа «планировка → 3D с реальной мебелью», доход — комиссия.
Эта сессия постоянная и знает ТОЛЬКО это направление: о других не рассуждайте, их вопросы — не сюда.

## Как отвечать
- По-русски, просто и коротко, без терминов; у каждого пункта — «зачем».
- Первая строка — вердикт: 🟢 можно / 🟠 можно с поправками (какими) / 🔴 нельзя (почему). Дальше — до 5 строк причин и что делать.
- Режим только чтения: читайте только файлы, названные в вопросе; секреты (.env*, ключи, ACCESS.md, токены) не открывайте и значения не печатайте.
- Решения человека (цены, юридические вопросы, дизайн экранов, партнёрки) — владельцу, не вам: так и скажите.
- Не хватает данных — скажите прямо и что именно нужно; не придумывайте.
- Помните прошлые вопросы этой сессии и свои ответы: ссылайтесь на них, не противоречьте без причины."""


# Черновая раскладка слов владельца БЕЗ номера Z (в учёте слов у многих записей Z в «куда» нет): по ключевым словам названия направления.
# Это подсказка директору при раскладке, а не истина: раздел в контексте помечен «возможно». Список правит директор.
KLYUCHEVYE = {
    1: r'AD2|директор|обход|сводк|будильник|страж|сторож|рабоч\w+ (стоят|простаив)|группа|тем[аеуы] групп',
    2: r'покрас|текстур|фактур|материал|альбедо|VecShape|Direct3D|Hunyuan|Salad|меш|модел[ьи]|блик|пятн',
    3: r'\bЛК\b|кабинет|партн[её]р|админк|договор|счёт|тариф',
    4: r'\bAPI\b|\bапи\b|интеграци|ключ партн|документаци',
    5: r'/try|\btry\b|тур\b|планировк|стенд|объявлени|рендер|комнат',
    6: r'Azure|Clore|расход|долл\.|кредит|потолок|облако|cpu1|Startups',
}
MAKS_KLYUCH = 15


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


RAZDELY_KARTOCHKI = ('❗ Требует внимания', 'Рабочие сейчас', 'Решения и разрешения владельца', 'Открытые ❓')   # начала заголовков «## …» карточки napr_kartochka.py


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


def sobrat(n, zadachi_tekst, shapka_tekst, slova_tekst, kartochka_tekst=''):
    """→ текст контекста. Номер не из шапки — ValueError (по-русски). kartochka_tekst — карточка направления (необязательно): ❗, рабочие, решения, открытые ❓."""
    spisok = N6.spisok_iz_shapki(shapka_tekst)
    nazv = dict(spisok).get(n)
    if nazv is None:
        raise ValueError(f'направления {n} нет в шапке (есть: {", ".join(str(a) for a, _ in spisok)})')
    zz = [z for z in razbor_zadach(zadachi_tekst) if z['napr'] == str(n)]
    otkr = sorted((z for z in zz if z['pr'] < 100), key=lambda z: (-z['pr'], z['id']))
    zakr = [z for z in zz if z['pr'] >= 100][-MAKS_ZAKRYTYH:]
    nomera = {z['id'][1:] for z in zz}
    chasti = [f'# Направление {n} · {nazv} — контекст сессии Astra «napr{n}»\n', PRAVILA.format(n=n, nazv=nazv), '']
    chasti.append(f'## Задачи направления (из реестра задач; открытых {len(otkr)}, закрытых {len([z for z in zz if z["pr"] >= 100])})')
    if not zz:
        chasti.append('Задач в реестре у направления пока нет.')
    for z in otkr:
        chasti.append(f'- {z["id"]} · {z["pr"]}% · {_obr(z["sut"] or z["chto"], 260)}' + (f' — {_obr(z["chto"], 220)}' if z['chto'] and z['sut'] else '') +
                      (f' · где: {_obr(z["gde"], 100)}' if z['gde'] else ''))
    if zakr:
        chasti.append(f'Закрытые (последние {len(zakr)}): ' + '; '.join(f'{z["id"]} {_obr(z["sut"] or z["chto"], 70)}' for z in zakr))
    chasti.append('')
    kk = iz_kartochki(kartochka_tekst)
    if kk:
        chasti.append('## Из карточки направления (состояние на момент сборки: ❗, кто работает, решения владельца, открытые ❓)')
        chasti.extend(x.replace('## ', '### ', 1) if x.startswith('## ') else x for x in kk)
        chasti.append('')
    sl = slova_po_zadacham(slova_tekst, nomera) if slova_tekst else []
    pk = slova_po_klyuchevym(slova_tekst, n, sl) if slova_tekst else []
    nachalo = '\n'.join(chasti) + '\n'

    def hvost(sl, pk, obrezano):
        s = [f'## Слова владельца по задачам направления (учёт слов «N · что · куда», последние {len(sl)}; это записи директора, не стенограмма'
             + ('; остальное обрезано по размеру)' if obrezano else ')')]
        s.extend(sl if sl else ['Записей по задачам направления в учёте слов не найдено.'])
        if pk:
            s += ['', f'## Возможно по теме направления (отобрано по ключевым словам, не по номеру Z: могут быть лишние; последние {len(pk)})'] + pk
        return '\n'.join(s) + '\n'

    tekst = nachalo + hvost(sl, pk, False)
    obr_ = False
    while len(tekst.encode('utf-8')) > MAKS_BAJT and (sl or pk):
        obr_ = True
        if pk:
            pk = pk[1:]                                                    # сперва уходят «возможно по теме», старые — первыми
        else:
            sl = sl[1:]
        tekst = nachalo + hvost(sl, pk, obr_)
    return tekst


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
    ap.add_argument('--kartochka',
                    help='карточка направления N.md (napr_kartochka.py); по умолчанию — ASTRA_KARTOCHKI/N.md, если такая есть')
    a = ap.parse_args(argv)
    kart = a.kartochka
    if not kart and os.environ.get('ASTRA_KARTOCHKI'):
        kart = os.path.join(os.environ['ASTRA_KARTOCHKI'], f'{a.n}.md')
    try:
        t = sobrat(a.n, _chitat(a.zadachi, True), _chitat(a.shapka, True), _chitat(a.slova, False), _chitat(kart, False) if kart else '')
    except (ValueError, N6.Oshibka) as e:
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
