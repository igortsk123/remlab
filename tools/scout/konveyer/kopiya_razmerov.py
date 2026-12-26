"""Настоящие размеры с карточек магазинов — в КОПИЮ таблицы `products` и отчёт «было → стало» (23.12, директор по ❓71; живую таблицу пишет директор после pg_dump).

Вход — таблица `nastoyashchij-razmer.tsv` (прогон карточек): строки списка на починку (207: 164 товара с осью по роли/правилу формы и 43 «серии»), где
карточка магазина дала Ш×Г×В (колонка 6, «Ш×Г×В», порядок осей карточки: ширина, глубина, высота). Что делает `main`:
  1. `create table products_kopiya_1223 as select * from products` + колонки `bylo` (json прежних значений) и `stalo_kogda`;
  2. в копии у найденных: w_cm = Ш, d_cm = Г, h_cm = В, `dims_source = 'scrape'` (не `page:3`: такое значение загрузка фида затёрла бы), в `dims_evidence` по осям источник `page` и адрес карточки (прежние ключи кроме w/h/d остаются);
  3. представление `catalog_ready_kopiya_1223` — тот же текст, что у `catalog_ready`, но на копии (чтобы сравнить пригодность);
  4. проверка: живая `products` не изменилась (md5 по затронутым строкам до и после), число строк то же;
  5. `bylo-stalo-<N>.tsv` и `itogi.txt`: оси, площадь основания, пригодность (`размеры_есть`, `готовность`, активный каталог), правдоподобие, форма до и после.
Чистые функции (`evidence`, `sql_zapisi`, `sql_vida`, `bylo_stalo`) не знают о базе — их проверяет `tests/test_kopiya_razmerov.py`; база — только в `main`.
Запуск (pakardev, только чтение живой таблицы): python -m tools.scout.konveyer.kopiya_razmerov <nastoyashchij-razmer.tsv> <папка вывода> [--tablica products_kopiya_1223]"""
from __future__ import annotations

import collections
import json
import math
import re
import subprocess
import sys
import urllib.parse

TABLICA = 'products_kopiya_1223'
VID = 'catalog_ready_kopiya_1223'
KOGDA = '2026-12-23'
SOURCE = 'page'                       # источник оси в dims_evidence: страница товара магазина
DIMS_SOURCE = 'scrape'   # то, что бережёт загрузка фида (`load3.py`: dims_source in ('scrape','manual') не затирается) и «банк готов» (`bank_ready.py`); «страница магазина» — в `dims_evidence` по осям


def q(s) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def adres_kartochki(url: str) -> str:
    """Адрес магазина из партнёрской ссылки (`goto=`); нет `goto` — как есть."""
    m = re.search(r'goto=([^&]+)', url or '')
    return (urllib.parse.unquote(m.group(1)) if m else (url or '')).replace(':443', '')


SOSEDNIJ_CVET = 'по соседнему цвету'   # основание: своя карточка снята (404), размер взят у живых карточек той же модели другого цвета; адрес в `url` — карточка-образец


def evidence(sh: float, g: float, v: float, adres: str, kogda: str = KOGDA, osnovanie: str = 'card-gabarity', istochnik: str | None = None) -> dict:
    """dims_evidence по осям: что записано и откуда (карточка, «Габариты Ш×Г×В»); `osnovanie` — `card-gabarity` (своя карточка) или «по соседнему цвету»."""
    ev = {ax: {'raw': val, 'unit': 'cm', 'source': SOURCE, 'basis': osnovanie, 'url': adres[:300], 'checked': kogda, 'semantic': 'ШхГхВ карточки'}
          for ax, val in (('w', sh), ('d', g), ('h', v))}
    if istochnik:       # Z142: метка источника по осям (`izgotovitel` — сайт производителя); читающие `source`/`basis` её не замечают
        for o in ev.values():
            o['istochnik'] = istochnik
    return ev


def sql_zapisi(nov: dict, adresa: dict, tablica: str = TABLICA, kogda: str = KOGDA, osnovaniya: dict | None = None, kto: str = 'директор ❓71', istochnik: str | None = None) -> list[str]:
    """UPDATE по строке на товар — только в таблицу-копию. `nov` — msid → (Ш, Г, В); msid = «магазин_внешнийid». Прежние значения — в `bylo`
    (пишется один раз: `and bylo is null` — повторная запись не затирает исходное). `osnovaniya` — msid → основание, если не своя карточка."""
    out = []
    for msid, (sh, g, v) in nov.items():
        ev = json.dumps(evidence(sh, g, v, adres_kartochki(adresa.get(msid, '')), kogda, (osnovaniya or {}).get(msid, 'card-gabarity'), istochnik), ensure_ascii=False)
        out.append(f"update public.{tablica} set bylo = jsonb_build_object('w_cm', w_cm, 'h_cm', h_cm, 'd_cm', d_cm, 'dims_source', dims_source, 'dims_evidence', dims_evidence), "
                   f"w_cm = {sh:g}, d_cm = {g:g}, h_cm = {v:g}, dims_source = {q(DIMS_SOURCE)}, "
                   f"dims_evidence = coalesce(dims_evidence, '{{}}'::jsonb) || {q(ev)}::jsonb, stalo_kogda = {q(kogda + ' ' + kto)} "
                   f"where shop_mid||'_'||external_id = {q(msid)} and bylo is null;")
    return out


def sql_kopii(tablica: str = TABLICA) -> list[str]:
    return [f'create table public.{tablica} as select * from public.products;', f'alter table public.{tablica} add column bylo jsonb, add column stalo_kogda text;']


def sql_vida(viewdef: str, tablica: str = TABLICA, vid: str = VID) -> str:
    """Представление-двойник `catalog_ready` на копии: в тексте определения `FROM products p` → `FROM <копия> p`."""
    body = viewdef[viewdef.index('SELECT'):].strip().rstrip(';')
    if 'FROM products p' not in body:
        raise ValueError('в определении catalog_ready нет «FROM products p»')
    return f'create view public.{vid} as {body.replace("FROM products p", f"FROM {tablica} p")};'


def pravdopodobno(rol: str, sh: float, g: float, v: float) -> bool:
    """Новая тройка в пределах правдоподобия РОЛИ — из таблиц `dim_resolver` (`role_min`/`role_max`: ROLE_MAX_CM, ROLE_MAX_H_CM, ROLE_MIN_H_CM, ROLE_MIN_D_CM, MIN_CM),
    своих чисел здесь нет (приёмка r4/r5: стенка 420 см годна, ваза 300 см нет, зеркало глубиной 2 см годно). Ось — число конечное: NaN/inf не правдоподобны."""
    from tools.scout import dim_resolver as DR
    r = (rol or '').strip()
    return all(math.isfinite(x) and DR.role_min(r, d) <= x <= DR.role_max(r, d) for d, x in (('w', sh), ('d', g), ('h', v)))


def aktiven(flags: list[str]) -> bool:
    """flags — [размеры_есть, готовность, in_stock, top_style] из представления: в активном каталоге, если размеры есть, меш готов, в наличии, стиль есть."""
    return flags[0] == 't' and flags[1] == 'меш готов' and flags[2] == 't' and flags[3] != ''


def bylo_stalo(nov: dict, rows: dict, fl0: dict, fl1: dict, forma=None) -> tuple[list[str], collections.Counter]:
    """Таблица «было → стало» и счётчики. `rows` — msid → {w, h, d, ds, name, rol} из живой `products`; `fl0`/`fl1` — flagi пригодности из catalog_ready
    и из его двойника на копии; `forma(msid, rol, (w,h,d)_было, (Ш,Г,В)_стало)` → («было», «стало») словами или None (меша нет под рукой)."""
    st: collections.Counter = collections.Counter()
    lines = ['msid\tроль\tназвание\tбыло Ш×В×Г\tбыло источник\tстало Ш×В×Г\tоси: Ш/В/Г изменились\tплощадь основания было→стало, дм²\tразмеры_есть было→стало\tготовность было→стало'
             '\tв активном каталоге было→стало\tправдоподобие новых размеров\tформа было\tформа стало']
    for msid, (sh, g, v) in sorted(nov.items()):
        r = rows[msid]
        ch = [abs(a - b) > 2 for a, b in ((sh, r['w']), (v, r['h']), (g, r['d']))]
        for k, f in zip('ШВГ', ch):
            st['ось ' + k + ' изменилась >2 см'] += f
        st['хотя бы одна ось изменилась'] += any(ch)
        ok = pravdopodobno(r['rol'], sh, g, v)
        st['правдоподобие: ' + ('ок' if ok else 'ВНЕ предела')] += 1
        a0, a1 = fl0[msid], fl1[msid]
        st['размеры_есть изменилось'] += a0[0] != a1[0]
        st['готовность изменилась'] += a0[1] != a1[1]
        st['активный каталог: изменилось'] += aktiven(a0) != aktiven(a1)
        fb, fn = forma(msid, r['rol'], (r['w'], r['h'], r['d']), (sh, v, g)) if forma else ('—', '—')
        st['форма стало: ' + fn.split(' ')[0]] += 1
        lines.append('\t'.join([msid, r['rol'], r['name'], f"{r['w']:g}×{r['h']:g}×{r['d']:g}", r['ds'], f'{sh:g}×{v:g}×{g:g}', '/'.join('да' if f else 'нет' for f in ch),
                                f"{r['w'] * r['d'] / 100:.0f}→{sh * g / 100:.0f}", f'{a0[0]}→{a1[0]}', f'{a0[1]}→{a1[1]}',
                                f'{"да" if aktiven(a0) else "нет"}→{"да" if aktiven(a1) else "нет"}', 'ок' if ok else 'ВНЕ предела', fb, fn]))
    return lines, st


def nashli(path: str) -> dict:
    """Из таблицы прогона карточек: msid → (Ш, Г, В) там, где карточка дала размер; контрольные строки не берём."""
    nov = {}
    for ln in open(path, encoding='utf-8').read().splitlines()[1:]:
        c = ln.split('\t')
        if c[1] == 'список' and c[6] == 'нашёл':
            nov[c[0]] = tuple(float(x) for x in c[5].split('×'))
    return nov


def psql(sql: str, tuples: bool = True) -> str:
    a = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-v', 'ON_ERROR_STOP=1'] + (['-A', '-t', '-F', '\t'] if tuples else [])
    p = subprocess.run(a, input=sql, capture_output=True, text=True)
    if p.returncode:
        raise SystemExit('psql: ' + p.stderr[:800])
    return p.stdout


def dopisat(nov: dict, adresa: dict, osnovaniya: dict, kto: str, tab: str = TABLICA, kogda: str = KOGDA, istochnik: str | None = None) -> int:
    """Дописать ещё размеры в УЖЕ СДЕЛАННУЮ копию (директор ❓76): копия есть, у этих строк `bylo` пуст (ещё не писали), живая `products` по этим строкам не меняется. → число записанных строк."""
    if not psql(f"select to_regclass('public.{tab}')").strip():
        raise SystemExit('копии нет: ' + tab)
    ids = ','.join(q(i) for i in nov)
    sql_ch = ("select md5(string_agg(shop_mid||external_id||coalesce(w_cm::text,'')||coalesce(h_cm::text,'')||coalesce(d_cm::text,'')||coalesce(dims_source,'')"
              f"||coalesce(dims_evidence::text,''), ',' order by shop_mid, external_id)) from products where shop_mid||'_'||external_id in ({ids})")
    if int(psql(f"select count(*) from {tab} where shop_mid||'_'||external_id in ({ids}) and bylo is null").strip()) != len(nov):
        raise SystemExit('не у всех строк bylo пуст или строк нет в копии')
    do = psql(sql_ch).strip()
    psql('begin;\n' + '\n'.join(sql_zapisi(nov, adresa, tab, kogda, osnovaniya, kto, istochnik)) + '\ncommit;', tuples=False)
    if psql(sql_ch).strip() != do:
        raise SystemExit('ЖИВАЯ products изменилась!')
    return int(psql(f"select count(*) from {tab} where shop_mid||'_'||external_id in ({ids}) and bylo is not null and stalo_kogda like {q('%' + kto)}").strip())


def main(argv: list[str]) -> int:
    from tools.scout.konveyer import forma_zamechanie as FZ
    tsv, out = argv[0], argv[1]
    tab = argv[argv.index('--tablica') + 1] if '--tablica' in argv else TABLICA
    vid = 'catalog_ready_' + tab[len('products_'):] if tab.startswith('products_') else tab + '_vid'
    nov = nashli(tsv)
    ids = ','.join(q(i) for i in nov)
    if psql(f"select to_regclass('public.{tab}')").strip():
        raise SystemExit('копия уже есть: ' + tab)
    sql_ch = ("select md5(string_agg(shop_mid||external_id||coalesce(w_cm::text,'')||coalesce(h_cm::text,'')||coalesce(d_cm::text,'')||coalesce(dims_source,'')"
              f"||coalesce(dims_evidence::text,''), ',' order by shop_mid, external_id)) from products where shop_mid||'_'||external_id in ({ids})")
    do, live_n = psql(sql_ch).strip(), psql('select count(*) from products').strip()
    rows, adresa = {}, {}
    for ln in psql("select shop_mid||'_'||external_id, coalesce(w_cm,0), coalesce(h_cm,0), coalesce(d_cm,0), coalesce(dims_source,''), coalesce(url,''), "
                   "regexp_replace(name,'[[:space:]]+',' ','g'), coalesce(cat_role,'') from products "
                   f"where shop_mid||'_'||external_id in ({ids})").splitlines():
        c = ln.split('\t')
        rows[c[0]] = dict(w=float(c[1]), h=float(c[2]), d=float(c[3]), ds=c[4], name=c[6], rol=c[7])
        adresa[c[0]] = c[5]
    if set(rows) != set(nov):
        raise SystemExit(f'в базе нет {len(set(nov) - set(rows))} товаров из таблицы')
    vd = psql("select pg_get_viewdef('catalog_ready'::regclass, true)")
    psql('begin;\n' + '\n'.join(sql_kopii(tab) + sql_zapisi(nov, adresa, tab) + [sql_vida(vd, tab, vid)]) + '\ncommit;', tuples=False)
    if psql(sql_ch).strip() != do or psql('select count(*) from products').strip() != live_n or psql(f'select count(*) from {tab}').strip() != live_n:
        raise SystemExit('ЖИВАЯ products изменилась или копия неполная!')

    def flagi(view: str) -> dict:
        return {ln.split('\t')[0]: ln.split('\t')[1:] for ln in psql(
            f"select shop_mid||'_'||external_id, \"размеры_есть\", \"готовность\", in_stock, coalesce(top_style,''), coalesce(mesh_uri,'') from {view} "
            f"where shop_mid||'_'||external_id in ({ids})").splitlines()}
    fl0, fl1 = flagi('catalog_ready'), flagi(vid)
    R = FZ.pravila()

    def forma(msid, rol, bylo, stalo):
        m = fl1[msid][4]
        try:
            gab = FZ.gabarit_glb(m[len('file://'):])
        except (OSError, ValueError, KeyError):
            return '—', 'нет меша'
        b = FZ.proverit(gab, list(bylo), rol, R, 'w:param h:param d:role_prior')           # было: ось по роли — форму не судили
        s = FZ.proverit(gab, list(stalo), rol, R, 'w:page h:page d:page')
        fb = 'под вопросом' if not b['primenimo'] else ('замечание' if not b['ok'] else 'норма')
        return fb, ('замечание %.2f×' % s['chisla'].get('neravnomernost', 0) if s['primenimo'] and not s['ok'] else ('норма' if s['primenimo'] else 'не судим'))
    lines, st = bylo_stalo(nov, rows, fl0, fl1, forma)
    open(f'{out}/bylo-stalo-{len(nov)}.tsv', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    itog = [f'записано в копию {tab}: {len(nov)}; живая products не менялась (md5 до/после совпал, строк {live_n})',
            'список на починку каталога — 207 товаров: 164 с осью по роли или правилу формы и 43 «серии» (не 658: признак `prior` у значений магазина — только единицы)', 'сводка:']
    itog += [f'  {k}: {v}' for k, v in sorted(st.items())]
    open(f'{out}/itogi.txt', 'w', encoding='utf-8').write('\n'.join(itog) + '\n')
    print('\n'.join(itog))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
