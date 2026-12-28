"""Z166 этап 3 · карточки шести направлений (tools/direktor/napravleniya/napr_kartochka.py, napr_prompty.py).
Проверяем на подставных файлах (реестр, шапка, hod, факты владельца, память менеджера): раскладка по 9-му полю, «без направления» в карточке общего директора,
❗ «поручение без рабочего», ❓ и диапазоны, последние 10 строк hod (Z16 не ловит Z166), решения владельца по TG и Z, хвост памяти (код её не трогает),
предел 150 строк, атомарная запись, встроенный список при сломанной шапке, готовые промпты = шаблон.
Мутанты: проверки собраны функциями check_*(mod) → список замечаний; мутант — исходник модуля с одной подменой; каждый мутант обязан дать хотя бы одно замечание (красный).
    python3 tools/ops/tests/test_napravleniya_kartochki.py   (так — CI/prepush)   ·   python -m pytest tools/ops/tests/test_napravleniya_kartochki.py"""
import os
import sys
import types
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_napravleniya_kartochki')
NAPR = os.path.join(ROOT, 'tools', 'direktor', 'napravleniya')
sys.path.insert(0, NAPR)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))

NOW = datetime(2026, 12, 27, 11, 5, tzinfo=timezone.utc)
SHAPKA = ('# НАПРАВЛЕНИЯ сводки (владелец TG 5830): 1 ИИ директор · 2 покраска моделей · 3 ЛК (партнёров и админа сервиса) · 4 API · '
          '5 новый try (пояснение) · 6 Azure контроль расходов. Стенд — в «5 новый try».\n1 · что-то\n')
HEAD = '# Реестр\n'


def z(n, napr, pct, kto, sut='суть', tg='9001', gde='—'):
    """Строка реестра: 7 полей + пустое 8-е + направление (9)."""
    return '\t'.join([f'Z{n}', 'Раздел', sut, str(pct), kto, tg, gde, '', napr if napr is not None else '']) if napr is not None else '\t'.join([f'Z{n}', 'Раздел', sut, str(pct), kto, tg, gde])


def reestr(*rows):
    return HEAD + '\n'.join(rows) + '\n'


def zapisat(papka, imya, tekst):
    os.makedirs(os.path.dirname(os.path.join(papka, imya)), exist_ok=True)
    with open(os.path.join(papka, imya), 'w', encoding='utf-8') as f:
        f.write(tekst)


def chitat(papka, imya):
    with open(os.path.join(papka, imya), encoding='utf-8') as f:
        return f.read()


def stend(papka, rows, shapka=SHAPKA, hod='', hod_zadachi=None, fakty='', pamyat=None, vopr=''):
    baza, logs = os.path.join(papka, 'baza'), os.path.join(papka, 'logs')
    os.makedirs(baza)
    os.makedirs(logs)
    zapisat(baza, 'zadachi.tsv', reestr(*rows))
    zapisat(baza, 'glavnye-zadachi.txt', shapka)
    zapisat(baza, 'fakty-vladeltsa.tsv', fakty)
    if vopr:
        zapisat(baza, 'voprosy-otkrytye.tsv', vopr)
    zapisat(logs, 'T-20261225-proverka/hod.txt', hod)
    for im, t in (hod_zadachi or {}).items():
        zapisat(logs, f'{im}/hod.txt', t)
    if pamyat:
        zapisat(baza, 'napravleniya/2-pamyat.md', pamyat)
    return baza, logs, os.path.join(baza, 'napravleniya')


def zapusk(mod, rows, chto='vse', **kw):
    """→ (out_dir, {имя файла: текст}) — модуль mod на подставном стенде."""
    with remlab_tmp.tmpdir('kart-') as p:
        baza, logs, out = stend(p, rows, **kw)
        mod.vypolnit(chto, baza, logs, out, NOW)
        faily = {f: chitat(out, f) for f in sorted(os.listdir(out))}
        return out, faily


def zagruzit(imya, patch=None):
    """Модуль из исходника с одной подменой (мутант) или без неё. Имя файла — настоящее: пути HERE/sys.path берутся от него."""
    p = os.path.join(NAPR, imya + '.py')
    with open(p, encoding='utf-8') as f:
        src = f.read()
    if patch:
        staroe, novoe = patch
        assert src.count(staroe) == 1, f'мутант не применился ({staroe[:40]!r}: {src.count(staroe)} раз)'
        src = src.replace(staroe, novoe)
    m = types.ModuleType(f'm_{imya}')
    m.__file__ = p
    sys.modules[f'm_{imya}'] = m
    exec(compile(src, p, 'exec'), m.__dict__)
    return m


# ── проверки: mod → список замечаний ────────────────────────────────────────────────────────────────────────
def check_raskladka(mod):
    rows = [z(1, '2', 50, 'r8 (pakardev)', sut='покраска-одна'), z(2, '3', 40, 'c6', sut='кабинет-одна'),
            z(3, None, 30, 'r1', sut='без-номера'), z(4, '9', 30, 'r2', sut='номер-9-нет-в-шапке'), z(5, None, 100, 'закрыто', sut='закрыта-без-номера'),
            z(6, '2', 100, 'закрыто', sut='покраска-закрытая')]
    _, f = zapusk(mod, rows)
    bad = []
    if 'покраска-одна' not in f['2.md'] or 'кабинет-одна' in f['2.md']:
        bad.append('в карточку 2 попало чужое или не попало своё')
    if 'покраска-закрытая' in f['2.md'] or 'Открытые задачи (1)' not in f['2.md'] or 'закрыто 1' not in f['2.md']:
        bad.append('закрытая задача в списке открытых или не посчитана как закрытая')
    razd = f['obshchij.md'].split('## Без направления')[-1]
    if 'без-номера' not in razd or 'номер-9-нет-в-шапке' not in razd or 'закрыта-без-номера' in razd:
        bad.append('«Без направления» общего директора: нет открытых без номера/с неизвестным номером или есть закрытая')
    if 'без-номера' in ''.join(f[f'{n}.md'] for n in range(1, 7)) or 'номер-9-нет-в-шапке' in ''.join(f[f'{n}.md'] for n in range(1, 7)):
        bad.append('задача без направления попала в карточку направления')
    return bad


def check_bez_rabochego(mod):
    rows = [z(1, '2', 0, '27.12 назначена, срок 14:00', sut='А-назначена-без-рабочего'),
            z(2, '2', 0, 'назначена r8 (pakardev)', sut='Б-с-рабочим'),
            z(3, '2', 40, 'очередь', sut='В-очередь'),
            z(4, '2', 40, 'работает какой-то', sut='Г-начата-без-рабочего'),
            z(5, '2', 20, 'ждёт ❓12 владельца', sut='Д-ждёт-владельца'),
            z(6, '2', 0, 'в работе a1–a3, algor', sut='Е-диапазон'),
            z(7, '2', 0, '—', sut='Ж-не-назначена')]
    _, f = zapusk(mod, rows)
    k, bad = f['2.md'], []
    plohie = [x for x in k.split('\n') if x.startswith('❗ Z')]
    nomera = sorted(x.split()[1] for x in plohie)
    if nomera != ['Z1', 'Z4']:
        bad.append(f'❗ «поручение без рабочего» должно быть у Z1 и Z4, а есть {nomera}')
    if '❓12' not in k or 'ждёт ответа владельца' not in k:
        bad.append('Д: ждущая ответа владельца задача не показана как таковая / ❓ нет')
    if 'a1, a2, a3' not in k:
        bad.append('диапазон a1–a3 не развёрнут в трёх рабочих')
    if 'r8 (pakardev)' not in k:
        bad.append('рабочий r8 с машиной не показан в «Рабочие сейчас»')
    if '❗ 2' not in k.split('\n')[1] or 'Z1, Z4' not in f['obshchij.md'].replace('Z1, Z4', 'Z1, Z4'):
        bad.append('счёт ❗ в шапке карточки / в карточке общего директора не сходится')
    if 'Без направления (0)' not in f['obshchij.md']:
        bad.append('«Без направления (0)» не показано при пустом списке')
    return bad


def check_hod(mod):
    hod = '\n'.join([f'Sun 27.12 {i // 6 + 1:02d}:{i % 6 * 10:02d} Z1-n{i} ХОД — запись {i:02d}' for i in range(12)] + ['Sun 27.12 09:00 Z10 ХОД — чужая Z10', 'Sun 27.12 09:01 Z16 ХОД — чужая Z16', 'Z166-n3 без времени'])
    zad = {'T-20261226-svoya': 'Sun 27.12 10:30 Z1-n20 ХОД — из папки задачи\nSun 27.12 10:31 Z2 ХОД — другая задача\n'}
    _, f = zapusk(mod, [z(1, '2', 50, 'r8', gde='~/remlab-logs/T-20261226-svoya/brief.md')], hod=hod, hod_zadachi=zad)
    k = f['2.md']
    stroki = [x for x in k.split('\n') if 'ХОД —' in x or 'без времени' in x]
    bad = []
    if len(stroki) != 10:
        bad.append(f'строк hod {len(stroki)}, нужно ровно 10')
    if any('Z10' in x or 'Z16' in x for x in stroki):
        bad.append('Z1 поймала строки Z10/Z16/Z166 — номер задачи без границы')
    if 'из папки задачи' not in k:
        bad.append('hod.txt из папки задачи («где») не прочитан')
    if 'запись 11' not in k or any(f'запись {i:02d}' in k for i in (0, 1, 2)):
        bad.append('не последние 10: нет записи 11 или есть три самые старые')
    if 'Z2 ХОД' in k:
        bad.append('чужая задача из hod папки попала в карточку')
    return bad


def check_fakty(mod):
    fk = ('27.12 09:17\tTG 6625\tсвоё по номеру TG\n27.12 10:13\tTG 7777\tтут про Z1 и покраску\n27.12 10:14\tTG 8888\tчужое решение\n')
    _, f = zapusk(mod, [z(1, '2', 50, 'r8', tg='6625,6626')], fakty=fk)
    k = f['2.md']
    bad = []
    if 'своё по номеру TG' not in k or 'тут про Z1' not in k:
        bad.append('решение по TG задачи или по её номеру Z не попало в карточку')
    if 'чужое решение' in k:
        bad.append('чужое решение владельца попало в карточку')
    return bad


def check_predel(mod):
    rows = [z(i, '1', 10 + i % 80, f'r{i % 90}' if i % 2 else 'назначена', sut=f'длинная суть задачи номер {i} ' + 'я' * 150, tg=str(7000 + i)) for i in range(100, 300)]
    hod = '\n'.join(f'Sun 27.12 10:{i % 60:02d} Z{i} ХОД — ' + 'ю' * 300 for i in range(100, 300))
    pam = '\n'.join(f'строка памяти {i}' for i in range(300)) + '\n'
    with remlab_tmp.tmpdir('kart-') as p:
        baza, logs, out = stend(p, rows, hod=hod, pamyat=pam)
        mod.vypolnit(1, baza, logs, out, NOW)
        k = chitat(out, '1.md')
    bad = []
    if len(k.splitlines()) > 150:
        bad.append(f'карточка {len(k.splitlines())} строк (> 150)')
    if 'карточка обрезана' in k:
        bad.append('сработала аварийная обрезка: разделы сами не уложились в 150 строк')
    if max(len(x) for x in k.splitlines()) > 240:
        bad.append('строка длиннее 240 символов')
    return bad


def check_pamyat(mod):
    pam = ''.join(f'27.12 10:{i:02d} · РЕШЕНИЕ · запись {i:02d}\n' for i in range(40))
    with remlab_tmp.tmpdir('kart-') as p:
        baza, logs, out = stend(p, [z(1, '2', 50, 'r8')], pamyat=pam)
        mod.vypolnit('vse', baza, logs, out, NOW)
        k, posle = chitat(out, '2.md'), chitat(out, '2-pamyat.md')
        ostalos = [x for x in os.listdir(out) if x.startswith('.')]
    bad = []
    if 'запись 39' not in k or 'запись 20' not in k or 'запись 19' in k or 'запись 00' in k:
        bad.append('в карточке не хвост памяти из последних 20 строк')
    if posle != pam:
        bad.append('код изменил файл памяти менеджера')
    if ostalos:
        bad.append(f'после записи остались временные файлы {ostalos}')
    return bad


def check_shapka(mod):
    _, f = zapusk(mod, [z(1, '2', 50, 'r8')], shapka='# нет строки направлений\n')
    bad = []
    if 'взят встроенный' not in f['2.md'] or 'взят встроенный' not in f['obshchij.md']:
        bad.append('сломанная шапка: нет предупреждения в карточке/у общего директора')
    if sorted(x for x in f if x.endswith('.md')) != ['1.md', '2.md', '3.md', '4.md', '5.md', '6.md', '7.md', 'obshchij.md']:
        bad.append('с встроенным списком собраны не все семь карточек и obshchij.md')
    return bad


def check_voprosy(mod):
    rows = [z(1, '3', 20, 'ждёт ❓318–320 владельца', sut='❓99 уже отвечен'), z(2, '3', 20, 'r5')]
    _, f = zapusk(mod, rows, vopr='7\t3\tвопрос из файла\n8\t4\tчужой вопрос\n')
    k = f['3.md']
    bad = []
    if not all(f'❓ {n} —' in k for n in (318, 319, 320, 7)):
        bad.append('открытые ❓ (диапазон 318–320 и из файла) не показаны')
    if '❓ 99' in k or 'чужой вопрос' in k:
        bad.append('❓ из «сути» или чужого направления попали в карточку')
    return bad


PROVERKI = [check_raskladka, check_bez_rabochego, check_hod, check_fakty, check_predel, check_pamyat, check_shapka, check_voprosy]


def vse_proverki(mod):
    out = []
    for c in PROVERKI:
        try:
            out += [f'{c.__name__}: {x}' for x in c(mod)]
        except Exception as e:  # noqa: BLE001 — падение проверки на мутанте = красный
            out.append(f'{c.__name__}: исключение {e.__class__.__name__}: {str(e)[:80]}')
    return out


def check_prompty():
    import napr_prompty as pr
    bad = []
    gotovye = pr.vse()
    if sorted(gotovye) != [f'menedzher-{n}.txt' for n in range(1, 8)]:
        bad.append('промптов не семь')
    for imya, t in gotovye.items():
        n = imya.split('-')[1].split('.')[0]
        for marker in pr.MARKERY:
            if marker in t:
                bad.append(f'{imya}: остался маркер {marker}')
        if f'{n}-pamyat.md' not in t or f'napravleniya/{n}.md' not in t:
            bad.append(f'{imya}: нет путей карточки/памяти направления {n}')
        if len(t.splitlines()) > 60:
            bad.append(f'{imya}: длиннее 60 строк')
        for obyazat in ('пушить в main', 'ЗАЯВКА', 'ДОПИСЫВАТЬ', 'napr-nanyat'):
            if obyazat.lower() not in t.lower():
                bad.append(f'{imya}: нет «{obyazat}»')
    if f'{pr.nk.METKI[2]}:' not in gotovye['menedzher-2.txt'] or f'{pr.nk.METKI[7]}:' not in gotovye['menedzher-7.txt']:
        bad.append('метки направлений в промптах не те')
    for imya, t in gotovye.items():
        try:
            with open(os.path.join(NAPR, imya), encoding='utf-8') as f:
                if f.read() != t:
                    bad.append(f'{imya}: файл в репо разошёлся с шаблоном (napr_prompty.py)')
        except OSError:
            bad.append(f'{imya}: файла нет')
    return bad


# ── мутанты: (имя, модуль, (что, на что)) ───────────────────────────────────────────────────────────────────
MUTANTY = [
    ('закрытая считается открытой', 'napr_kartochka', ("return [z for z in zz if int(z['pct']) < 100]", "return [z for z in zz if int(z['pct']) <= 100]")),
    ('без направления не собираются', 'napr_kartochka', ("        elif int(z['pct']) < 100:\n            bez.append(z)", "        elif False:\n            bez.append(z)")),
    ('неизвестный номер направления — в направление', 'napr_kartochka', ("if s.isdigit() and int(s) in est:", "if s.isdigit():")),
    ('❗ без рабочего не ставится', 'napr_kartochka', ("return 'bez', 'поручение без рабочего'", "return 'ochered', 'в очереди'")),
    ('ждущий ❓ считается ❗', 'napr_kartochka', ("if VOPROS.search(kto):", "if False:")),
    ('диапазон рабочих не разворачивается', 'napr_kartochka', ("if b1 == b2 and 0 < b - a < 20:", "if False:")),
    ('hod: не последние, а первые 10', 'napr_kartochka', ("sorted(((k, i, s) for s, (k, i) in uniq.items()))[-MAKS_HOD:]", "sorted(((k, i, s) for s, (k, i) in uniq.items()))[:MAKS_HOD]")),
    ('hod: Z1 ловит Z10/Z166', 'napr_kartochka', ("{re.escape(z_nomer)}(?![0-9])", "{re.escape(z_nomer)}")),
    ('hod из папки задачи не читается', 'napr_kartochka', ("for m in re.finditer(r'T-\\d{8}-[\\w-]+', z.get('gde') or ''):", "for m in []:")),
    ('факты только по TG, без номера Z', 'napr_kartochka', ("if tg & tgs or zt & zs:", "if tg & tgs:")),
    ('факты чужого направления', 'napr_kartochka', ("if tg & tgs or zt & zs:", "if True:")),
    ('предел задач раздела снят', 'napr_kartochka', ("MAKS_ZADACH = 28", "MAKS_ZADACH = 100")),
    ('хвост памяти — начало, не конец', 'napr_kartochka', ("pam[-MAKS_PAMYATI:], MAKS_PAMYATI", "pam[:MAKS_PAMYATI], MAKS_PAMYATI")),
    ('❓ из «сути» тоже берутся', 'napr_kartochka', ("for v in voprosy_iz(z['kto']):", "for v in voprosy_iz(z['kto'] + z['sut']):")),
    ('диапазон ❓ — только первый номер', 'napr_kartochka', ("out += list(range(a, b + 1)) if 0 <= b - a < 10 else [a, b]", "out += [a]")),
    ('без предупреждения о встроенном списке', 'napr_kartochka', ("spisok, preduprezhdenie = list(VSTROENNYJ_SPISOK), f'", "spisok, preduprezhdenie = list(VSTROENNYJ_SPISOK), None and f'")),
    ('запись не атомарная: временный файл остаётся', 'napr_kartochka', ("    os.replace(tmp, os.path.join(out_dir, imya))", "    open(os.path.join(out_dir, imya), 'w', encoding='utf-8').write(tekst)")),
    ('закрытые не считаются', 'napr_kartochka', ("int(z['pct']) >= 100) for n, _ in spisok}", "int(z['pct']) > 100) for n, _ in spisok}")),
]
MUTANTY_PROMPTOV = [('метка не подставляется', 'napr_prompty', (".replace('{METKA}', metka)", ".replace('{METKA}', '')"))]


def test_kartochki_zelenye():
    plohie = vse_proverki(zagruzit('napr_kartochka'))
    assert not plohie, '\n'.join(plohie)


def test_prompty():
    plohie = check_prompty()
    assert not plohie, '\n'.join(plohie)


def test_mutanty_krasnye():
    zelenye = []
    for imya, modul, patch in MUTANTY:
        if not vse_proverki(zagruzit(modul, patch)):
            zelenye.append(imya)
    assert not zelenye, 'мутанты остались зелёными: ' + '; '.join(zelenye)


def test_mutant_prompta_krasnyj():
    import napr_prompty
    imya, modul, patch = MUTANTY_PROMPTOV[0]
    # check_prompty смотрит на napr_prompty из sys.path: подменяем модуль на мутанта на время проверки
    nastoyashchij = sys.modules['napr_prompty']
    sys.modules['napr_prompty'] = zagruzit(modul, patch)
    try:
        assert check_prompty(), 'мутант промптов остался зелёным: ' + imya
    finally:
        sys.modules['napr_prompty'] = nastoyashchij
        assert napr_prompty is nastoyashchij


def proverit_celi(t, n):
    """Z180-n12: промпт ведущего — цели читаются ПЕРВЫМ и при каждом старте/после сжатия; слово «цели» и «цели: …» в теме; правит только ведущий по слову владельца."""
    bad = []
    put = f'celi-napr{n}.md'
    i_celi, i_kont = t.find(put), t.find(f'kontekst-napr{n}.md')
    if i_celi < 0:
        bad.append('нет файла целей celi-napr' + str(n) + '.md')
    elif not 0 <= i_celi < i_kont:
        bad.append('цели должны стоять раньше kontekst')
    for chto in ('при КАЖДОМ старте', 'после каждого сжатия', '/T-20261228-napravleniya/celi/', 'ТОЛЬКО ты и ТОЛЬКО по слову владельца',
                 '«цели»', '«цели: <поправка>»', 'версия K+1', f'napr-otvet {n}', 'celi-napr' + str(n) + ' vK+1', 'цели правит только владелец'):
        if chto not in t:
            bad.append(f'нет «{chto}»')
    if 'kanal-otveta' in t:
        bad.append('остался мёртвый канал kanal-otveta.txt: ведущий отвечает через napr-otvet')
    return bad


def test_celi_v_promptah():
    import napr_prompty as pr
    for imya, t in pr.vse().items():
        n = imya.split('-')[1].split('.')[0]
        assert not proverit_celi(t, n), imya + ': ' + '; '.join(proverit_celi(t, n))


def test_celi_mutanty_krasnye():
    import napr_prompty as pr
    t = pr.vse()['menedzher-3.txt']
    assert not proverit_celi(t, '3')
    mutanty = [
        ('цели убраны', t.replace('celi-napr3.md', 'drugoj.md')),
        ('цели после контекста', t.replace('celi-napr3.md', 'XX').replace('kontekst-napr3.md', 'kontekst-napr3.md celi-napr3.md', 1)),
        ('не при каждом старте', t.replace('при КАЖДОМ старте', 'при первом старте')),
        ('правка не только владельцем', t.replace('ТОЛЬКО ты и ТОЛЬКО по слову владельца', 'по любому слову')),
        ('нет разбора «цели: …»', t.replace('«цели: <поправка>»', '«цели»')),
        ('нет строки ХОД', t.replace('celi-napr3 vK+1', 'celi')),
        ('вернулся мёртвый канал', t + '\nКанал: kanal-otveta.txt'),
        ('нет ответа в тему', t.replace('napr-otvet 3', 'отвечай')),
    ]
    zelenye = [imya for imya, tt in mutanty if not proverit_celi(tt, '3')]
    assert not zelenye, 'мутанты остались зелёными: ' + ', '.join(zelenye)


def main():
    tests = [test_kartochki_zelenye, test_prompty, test_mutanty_krasnye, test_mutant_prompta_krasnyj, test_celi_v_promptah, test_celi_mutanty_krasnye]
    kr = 0
    for t in tests:
        try:
            t()
            print('ok  ', t.__name__)
        except AssertionError as e:
            kr += 1
            print('FAIL', t.__name__, '\n  ', str(e).replace('\n', '\n   '))
    print(f'{len(tests) - kr} из {len(tests)} прошли; мутантов {len(MUTANTY) + len(MUTANTY_PROMPTOV)}')
    return 1 if kr else 0


if __name__ == '__main__':
    sys.exit(main())
