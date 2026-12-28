"""Z180-n1 (TG 7630–7632): раскладка ВСЕГО контекста по направлениям — kontekst-napr1…6.md и kontekst-obshchij.md.
Источник слов — учёт слов slova-uchet-1228.txt («ДД.ММ ЧЧ:ММ · TG N [метка] · текст»); берутся ВСЕ записи не директора с 26.12 00:00, дословно (как записаны в учёте), с временем и TG N.
Запись директора — та, где во втором поле стоит «мой»/«мои». Запись попадает в направление с наибольшим счётом (номер Z из деления Astra — 3 очка, ключевое слово — по 1 за каждое разное);
если у второго направления счёт ≥ 2 и ≥ 60 % лучшего — запись и во второй файл с пометкой. Без очков — только в общий файл («без направления»).
Каждый файл кончается счётом «слов владельца: N»; в общем файле — проверка суммы: Σ по файлам направлений = всего − без направления + в двух файлах. Сети и секретов нет.
Использование: python3 -I razlozhit_kontekst.py --slova F --zadachi F --delenie F --kartochki ПАПКА --vyhod ПАПКА [--resheniya F …] [--pamyat ПАПКА]"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import delenie as DL  # noqa: E402
import kontekst_napravleniya as K  # noqa: E402

DATA = re.compile(r'^(\d{2})\.(\d{2}) (\d{2}):(\d{2})$')
TG = re.compile(r'TG\s*[–-]?\s*(\d{4})')
DIREKTOR = re.compile(r'(?<!\w)мо(й|и)(?!\w)')
VOPROS = re.compile(r'❓\s?(\d{3})')
Z = re.compile(r'\bZ(\d+)\b')
# ключевые слова направлений (деление Astra 28.12); правит директор — это подсказка раскладки, не истина
KLYUCH = {
    1: r'AD2|директор|ведущ|обход|сводк|будильник|стражи?\b|сторож|простаив|простой|группа|группе|темы|темах|тема\b|бот[ау]?\b|астр\w+ сесси|сессию|отчёт по 6|направлени|рабочи[хе]\b|работник|нумер|❓|память|контекст|журнал',
    2: r'покрас|красит|красить|текстур|фактур|материал|альбедо|VecShape|Direct3D|Hunyuan|меш\b|мешей|модел[ьиейя]|блик|пятн|ΔE|nvdiffrast|DINO|Tencent|Trellis|Pixal|ковёр|ковр|шерман|велюр|рогож|форм[аыуе]\b|камер|Palette|UltraTex|шов|шва|свет\b|металлич|№\d+|брак',
    7: r'фид[ыаов]?\b|обогащ|исходник|обрезк|вырезк|размер|длин\w+/ширин|длина|ширина|высота|шкаф|приплюсн|расплюсн|налич|город|регион|каталог|стил[ьяеи]|divan|магазин|производител|предотбор|товар[аоы]?\b|картонк|crop',
    3: r'\bЛК\b|кабинет|партн[её]р|админк|договор|счёт|тариф|\bAPI\b|\bапи\b|пакет|списани|агент|ключ|дизайн-систем|компонент|баланс|подписк|пополн|оплат|документаци',
    4: r'\bCI\b|выкладк|стенд|деплой|\bпрод\b|сервер|диск|резервн|бэкап|бекап|prepush|очеред\w+ пуша|\bпуш|Caddy|тест\b|тестов|репо|репозитор|закрыт\w+ реп|ghcr|runner|раннер|github',
    5: r'/try|\btry\b|\bтур\b|тура|тур[еу]\b|планировк|квартир|объявлени|рендер|редактор|комнат|этаж|расстановк|фото кнопк',
    6: r'Azure|Salad|Clore|расход|долл|кредит|потолок|cpu1|Startups|машин|GPU|облак|бюджет|\$|центов|ядер|ОЗУ|памят[ьи]\b|лимит',
}
PAMYAT = {
    7: 'feedback-konveyer-razmery-iz-mcp feedback-nastrojki-iz-grafa feedback-scalable-decisions feedback-test-on-real-plans feedback-one-owner-per-item feedback-never-delete-hunyuan',
    1: 'feedback-6-napravlenij-ne-stoyat feedback-napravleniya-6 feedback-svodka-tolko-konkretnye-voprosy feedback-questions-running-numbers hub-svodka '
       'feedback-zhurnal-uluchshenij-astra feedback-director-does-not-work feedback-workers-router-pakardev feedback-parallel-no-overlap feedback-limit-burn-until-empty '
       'feedback-ne-pechatat-klyuchi-nz feedback-zhurnal-zakryvat-srazu feedback-pisat-kak-chelovek feedback-instrukcii-vladelcu-vsegda hub-sovetnik '
       'feedback-codex-api-only-by-permission feedback-zabyl-obrabotat feedback-no-access-codes feedback-not-a-relay feedback-owner-telegram-midturn',
    2: 'feedback-noch-1227-tolko-67 feedback-material-makro-ryadom-s-foto feedback-obshchie-mery-tolko-posle-pokaza feedback-vizualno-vse-rakursy feedback-sotnya-vid-ne-menyat '
       'feedback-kovry-ploskostyu feedback-dekor-s-foto-ne-brak hub-pokraska feedback-max-3-peredelki feedback-brak-tolko-chelovek feedback-modeli-pokaz-shablon '
       'feedback-hunyuan-ne-po-imeni feedback-no-hunyuan-in-conveyor feedback-never-delete-hunyuan feedback-no-cpu-render feedback-gen-version-never-bump '
       'feedback-konveyer-razmery-iz-mcp feedback-nastrojki-iz-grafa feedback-door-side-neural-first feedback-mebel-ot-nejroseti feedback-model-frames-part-check feedback-front-no-breaks',
    3: 'feedback-licenses-not-ours feedback-design-first feedback-organic-design feedback-reuse-demo-no-redesign feedback-keys-check-bank feedback-db-migrations-pilot',
    4: 'feedback-prod-tolko-knopkoj feedback-push-only-via-script feedback-worker-no-push feedback-ci-green feedback-ne-zakrytyj-repo-ne-chernyj-ekran '
       'feedback-memory-conflicts-pered-kommitom-pamyati feedback-always-commit-version feedback-disk-dubli-udalyat-sam feedback-udalenie-po-spisku-tolko-razreshennoe '
       'feedback-prepush-jobs-kak-u-kryuka feedback-new-rules-json-switch-settings feedback-pravit-tolko-svoyu-kopiyu feedback-worktree-outside-project',
    5: 'feedback-paket-kak-try feedback-live-tour-frame feedback-restart-try-worker-only-idle feedback-scalable-decisions feedback-test-on-real-plans '
       'feedback-room-templates-first hub-etazhi-pokaz hub-etazhi-rabota feedback-skorost-tolko-po-zameru feedback-sistema-ne-nejroset',
    6: 'feedback-pakardev-bez-tyazhelogo feedback-azure-7-servisov feedback-azure-zayavki-tolko-vladelec feedback-clore-perebirat feedback-clore-zakazy-ne-otmenyat '
       'project-cpu-mashina-azure-nedelya project-clore-ghcr-ne-startuet-dockerhub-da feedback-salad-odna-mashina feedback-astra-zapusk-proverit-log hub-platnoe '
       'feedback-potolok-tolko-probam feedback-no-slot-while-waiting-salad feedback-heavy-runs-memory-cap',
}


def razobrat_slova(tekst):
    """→ (список записей с 26.12 00:00 по времени, число дублей). Запись: dict(k, vremya, pole2, tekst, tg, direktor, pomecheno)."""
    out, videl, dubli = [], set(), 0
    for i, ln in enumerate(tekst.splitlines()):
        if ln.startswith('#') or not ln.strip():
            continue
        c = ln.split('\t')
        m = DATA.match(c[0].strip()) if c else None
        if not m or len(c) < 3:
            continue
        den, mes = int(m[1]), int(m[2])
        if mes != 12 or den < 26:
            continue
        kl = (c[0].strip(), c[1].strip(), c[2].strip())
        if kl in videl:
            dubli += 1
            continue
        videl.add(kl)
        t = TG.search(c[1])
        out.append(dict(k=(den, int(m[3]), int(m[4]), i), vremya=c[0].strip(), pole2=c[1].strip(), tekst=c[2].strip(), tg=t[1] if t else '—',
                        direktor=bool(DIREKTOR.search(c[1]) or 'владельцу' in c[1]), pomecheno='владел' in c[1].lower()))
    out.sort(key=lambda r: r['k'])
    return out, dubli


def schet(tekst, po_z, rx):
    """Очки направлений для записи: {n: очки}; Z из деления — 3, каждое разное ключевое слово — 1."""
    s = {}
    for z in set(Z.findall(tekst)):
        n = po_z.get('Z' + z)
        if n:
            s[n] = s.get(n, 0) + 3
    for n, r in rx.items():
        k = {m.group(0).lower() for m in r.finditer(tekst)}
        if k:
            s[n] = s.get(n, 0) + len(k)
    return s


def napravleniya_zapisi(tekst, po_z, rx):
    """→ [главное] или [главное, второе] или [] (без направления)."""
    s = schet(tekst, po_z, rx)
    if not s:
        return []
    lst = sorted(s.items(), key=lambda x: (-x[1], x[0]))
    out = [lst[0][0]]
    if len(lst) > 1 and lst[1][1] >= 2 and lst[1][1] >= 0.6 * lst[0][1]:
        out.append(lst[1][0])
    return out


def stroka(r, metka=''):
    return f'[{r["vremya"]}] {r["pole2"]}: {r["tekst"]}{metka}'


def otkrytye_voprosy(zapisi, po_z, rx):
    """❓ директора, на номер которых владелец после вопроса не ответил (номер не встречается в его словах позже): {n: [строки]}. Эвристика."""
    out = {}
    own = [r for r in zapisi if not r['direktor']]
    uzhe = set()
    for r in zapisi:
        if not r['direktor']:
            continue
        for m in VOPROS.finditer(r['tekst'] + ' ' + r['pole2']):
            nom = m[1]
            if nom in uzhe:
                continue
            uzhe.add(nom)
            if any(re.search(r'(?<!\d)' + nom + r'(?!\d)', o['tekst']) for o in own if o['k'] > r['k']):
                continue
            nn = napravleniya_zapisi(r['tekst'], po_z, rx)[:1] or [0]
            out.setdefault(nn[0], []).append(f'❓{nom} — {r["tekst"][:300]} (спрошено {r["vremya"]})')
    return out


def pamyat_stroki(papka, slugs):
    out = []
    for s in slugs.split():
        p = os.path.join(papka, s + '.md')
        try:
            txt = open(p, encoding='utf-8').read()
        except OSError:
            continue
        m = re.search(r'^description:\s*(.+)$', txt, re.M)
        out.append(f'- `{s}.md` — {m[1].strip()[:300] if m else "(без описания)"}')
    return out


def sobrat_vse(a):
    zadachi = open(a.zadachi, encoding='utf-8').read()
    delenie = DL.chitat(open(a.delenie, encoding='utf-8').read())
    po_z = DL.po_zadache(delenie)
    est = {d['n'] for d in delenie}
    rx = {n: re.compile(p, re.I) for n, p in KLYUCH.items() if n in est}          # ключевые слова только тех направлений, что есть в делении
    skv = open(K.SKVOZNYE, encoding='utf-8').read()
    zapisi, dubli = razobrat_slova(open(a.slova, encoding='utf-8').read())
    owner = [r for r in zapisi if not r['direktor']]
    po_n = {d['n']: [] for d in delenie}
    bez = []
    dvoe = 0
    teg = {}
    # направление по соседним записям (ответы директора рядом по времени и Z): слово без своих признаков наследует направление ближайшей
    # размеченной записи в пределах 10 минут — сперва следующей (ответ директора на это слово), потом предыдущей; помечается в тексте.
    klass = {id(r): napravleniya_zapisi(r['tekst'], po_z, rx) for r in zapisi}
    minuty = lambda r: r['k'][0] * 1440 + r['k'][1] * 60 + r['k'][2]  # noqa: E731
    sosed = {}
    for i, r in enumerate(zapisi):
        if r['direktor'] or klass[id(r)]:
            continue
        for rng in (range(i + 1, len(zapisi)), range(i - 1, -1, -1)):
            for j in rng:
                q = zapisi[j]
                if abs(minuty(q) - minuty(r)) > 10:
                    break
                if klass[id(q)]:
                    sosed[id(r)] = klass[id(q)][:1]
                    break
            if id(r) in sosed:
                break
    for r in owner:
        nn = klass[id(r)] or sosed.get(id(r), [])
        teg[id(r)] = nn
        if not nn:
            bez.append(r)
            continue
        dvoe += len(nn) > 1
        for n in nn:
            po_n[n].append(r)
    # слова без всяких признаков (короткие «ок», «да», вопросы без темы) — в №1 (директор разбирает общее) с пометкой, чтобы ничего не потерялось
    neopr = {id(r) for r in bez}
    n_bez = len(bez)
    for r in bez:
        po_n[1].append(r)
        teg[id(r)] = [1]
    bez = []
    voprosy = otkrytye_voprosy(zapisi, po_z, rx)
    os.makedirs(a.vyhod, exist_ok=True)
    resh = []
    for p in a.resheniya or []:
        try:
            resh.append((os.path.basename(p), open(p, encoding='utf-8').read()))
        except OSError:
            pass
    itog = {}
    for d in delenie:
        n = d['n']
        kart = ''
        try:
            kart = open(os.path.join(a.kartochki, f'{n}.md'), encoding='utf-8').read()
        except OSError:
            pass
        verh = K.sobrat(n, zadachi, '', '', kart, delenie, skv, bez_slov=True)
        ch = [verh.rstrip(), '']
        ps = pamyat_stroki(a.pamyat, PAMYAT.get(n, '')) if a.pamyat else []
        if ps:
            ch += [f'## Постоянные правила владельца по направлению (из памяти проекта; файл — описание)'] + ps + ['']
        ch.append('## Открытые ❓ владельца по направлению (по учёту слов: номер ❓ задан директором, в словах владельца после этого не встречается; эвристика, сверяй с карточкой выше)')
        ch += [f'- {x}' for x in voprosy.get(n, [])] or ['Таких нет.']
        ch.append('')
        if n == 3 and resh:
            ch.append('## Ключевые решения по партнёрской платформе (resheniya-volna1*.md, Z177)')
            for im, tx in resh:
                ch += [f'### {im}', tx.strip()[:14000], '']
        mine = po_n[n]
        ch.append(f'## Слова владельца с 26.12 00:00 по этому направлению — все, дословно как записано в учёте слов (время · TG · текст)')
        for r in mine:
            drug = [x for x in teg[id(r)] if x != n]
            m_ = (f'  [касается также направления №{drug[0]}]' if drug else '') + ('  [тема не определена по тексту — отнесено к №1, директор разберёт]' if id(r) in neopr else '') + \
                 ('  [направление — по соседней записи]' if id(r) in sosed else '')
            ch.append(stroka(r, m_))
        pom = sum(r['pomecheno'] for r in mine)
        ch += ['', f'**слов владельца: {len(mine)}** (с пометкой «владелец» в учёте: {pom}; голосовые и записи без пометки: {len(mine) - pom}; в двух направлениях сразу: '
                   f'{sum(1 for r in mine if len(teg[id(r)]) > 1)})']
        itog[n] = len(mine)
        open(os.path.join(a.vyhod, f'kontekst-napr{n}.md'), 'w', encoding='utf-8').write('\n'.join(ch) + '\n')
    # общий файл
    try:
        obsh = open(os.path.join(a.kartochki, 'obshchij.md'), encoding='utf-8').read()
    except OSError:
        obsh = ''
    verh0 = K.sobrat(0, zadachi, '', '', '', delenie, skv, obsh, bez_slov=True)
    ch = [verh0.rstrip(), '']
    ps = pamyat_stroki(a.pamyat, ' '.join(PAMYAT.values())) if a.pamyat else []
    if ps:
        ch += ['## Постоянные правила владельца (из памяти проекта, все направления)'] + ps + ['']
    ch.append('## Открытые ❓ владельца — все (эвристика, как в файлах направлений)')
    for n in sorted(voprosy):
        ch += [f'- №{n or "без направления"}: {x}' for x in voprosy[n]]
    ch.append('')
    suma = sum(itog.values())
    vsego = len(owner)
    ch += [f'## Проверка счёта слов владельца с 26.12 00:00',
           f'- всего записей не директора: {vsego} (из них с пометкой «владелец»: {sum(r["pomecheno"] for r in owner)}; остальные — голосовые и записи без пометки; дублей убрано: {dubli})',
           '- по файлам направлений: ' + ', '.join(f'№{n}: {itog[n]}' for n in sorted(itog)) + f'; сумма {suma}',
           f'- без признаков темы (отнесены к №1 с пометкой): {n_bez}; по соседней записи (в пределах 10 мин): {len(sosed)}; в двух направлениях сразу: {dvoe}',
           f'- проверка: сумма по файлам {suma} = всего {vsego} + в двух файлах {dvoe} = {vsego + dvoe} → ' + ('сходится: ни одно слово не потеряно' if suma == vsego + dvoe else 'НЕ СХОДИТСЯ'),
           '']
    ch.append('## Все слова владельца с 26.12 00:00 — по времени, дословно как в учёте слов; в конце — куда отнесено')
    for r in owner:
        nn = teg[id(r)]
        ch.append(stroka(r, '  → ' + (', '.join(f'№{x}' for x in nn) if nn else 'без направления') + (' (тема не определена)' if id(r) in neopr else '')))
    ch += ['', f'**слов владельца: {vsego}**']
    open(os.path.join(a.vyhod, 'kontekst-obshchij.md'), 'w', encoding='utf-8').write('\n'.join(ch) + '\n')
    return itog, vsego, n_bez, dvoe, dubli, suma


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--slova', required=True)
    ap.add_argument('--zadachi', required=True)
    ap.add_argument('--delenie', required=True)
    ap.add_argument('--kartochki', required=True)
    ap.add_argument('--vyhod', required=True)
    ap.add_argument('--resheniya', nargs='*')
    ap.add_argument('--pamyat')
    a = ap.parse_args(argv)
    itog, vsego, bez, dvoe, dubli, suma = sobrat_vse(a)
    print('слов владельца всего', vsego, '| по направлениям', itog, '| без направления', bez, '| в двух', dvoe, '| дублей убрано', dubli, '| сумма', suma)
    return 0 if suma == vsego + dvoe else 3


if __name__ == '__main__':
    sys.exit(main())
