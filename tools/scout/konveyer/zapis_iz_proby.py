"""Запись размеров дивана (и любого типа с адресом карточки по ссылке товара) В КОПИЮ `products_kopiya_*` ПО УЖЕ ПРОГНАННОЙ ПРОБЕ — без новых запросов к сайту (Z142, директор ❓77, 26.12).

ЗАЧЕМ. Полная проба по 1434 диванам divan.ru (`razmer_izgotovitelya --sam`, без `--zapisat`) шла 1 час 40 минут и прочитала 1,4 ГБ публичных страниц. Её таблица `izgotovitel-resheniya.tsv` — готовый план: msid, что было, что стало,
основание строкой с карточки. Чтобы не ходить на сайт второй раз (страницы за это время могут измениться, а нагрузка на чужой сайт — та же), запись берёт числа из таблицы пробы, а не из сети.

ПРАВИЛА (без номеров товаров).
  • В план входят строки пробы с решением «явный» и полным размером «стало». Остальные (отказы, «конфликт») не пишутся.
  • Перед записью каждая строка сверяется с базой СЕЙЧАС: товар в копии есть, `bylo` пуст (ещё не писали), размер в копии не настоящий (`scrape`/`manual`); в рабочем каталоге то же название, тот же размер и источник, что были при пробе
    (изменились — «после пробы изменилось», строка в отчёт, не пишем); бренд — с адресом карточки по ссылке товара (`adres_iz_url`; сейчас divan.ru), ссылка товара даёт адрес карточки;
    размер правдоподобен для роли; расхождение с размером каталога не больше 20 % по каждой оси (как в шаге-источнике).
  • Пишем ТОЛЬКО в копию `products_kopiya_*` (`kopiya_razmerov.dopisat`: `bylo` один раз, md5 живой `products` до/после). Метка `istochnik: izgotovitel`, `url` карточки, `checked` — день пробы (дата файла таблицы), `basis` — строка из пробы.
  • `vypolnit`: пересчитывает план и сверяет отпечаток с пробой (план изменился — стоп); pg_dump таблицы-копии с проверкой `pg_restore -l` (не вышло — запись не начинается); одна запись; число записанных строк ≠ плану — ошибка.
  • `otkat`: вернуть прежние значения из `bylo` тем же строкам (только записанные этим шагом: `stalo_kogda` с нашей подписью); полный возврат — дамп через `pg_restore`.
Запуск: python -m tools.scout.konveyer.zapis_iz_proby {proba|vypolnit|otkat} <папка с izgotovitel-resheniya.tsv> [--tablica products_kopiya_1223]
Чистые функции (`razobrat_tsv`, `reshenie_zapisi`, `plan_md5`, `sql_otkata`) не знают базы — их проверяет `tests/test_zapis_iz_proby.py`."""
from __future__ import annotations

import collections
import datetime
import hashlib
import json
import os
import subprocess
import sys

from tools.scout.konveyer import kopiya_razmerov as K
from tools.scout.konveyer import razmer_izgotovitelya as R

KONTEJNER = 'remlab-devdb'
TSV = 'izgotovitel-resheniya.tsv'
EPS = 0.05


def _tri(s: str):
    """'162×87×78' → (162.0, 87.0, 78.0); '—' и мусор → None."""
    try:
        t = tuple(float(x.replace(',', '.')) for x in (s or '').split('×'))
    except ValueError:
        return None
    return t if len(t) == 3 else None


def razobrat_tsv(tekst: str) -> list:
    """Таблица пробы → [{msid, name, bylo, ds, stalo, reshenie, osn}]; заголовок и пустые строки пропускаются."""
    out = []
    for ln in (tekst or '').splitlines()[1:]:
        c = ln.split('\t')
        if len(c) < 6 or not c[0].strip():
            continue
        out.append(dict(msid=c[0], name=c[1], bylo=_tri(c[2]), ds=c[3], stalo=_tri(c[4]), reshenie=c[5], osn=c[6] if len(c) > 6 else ''))
    return out


def ravny(a, b) -> bool:
    return a is not None and b is not None and all(abs(x - y) <= EPS for x, y in zip(a, b))


def reshenie_zapisi(t: dict, z, k) -> tuple:
    """→ (статус, причина, адрес карточки). `t` — строка пробы, `z` — рабочая строка {name, ds, rol, bylo, url} или None, `k` — строка копии {ds, pusto (bylo пуст)} или None.
    Статусы: zapisat | uzhe | otkaz."""
    if t['reshenie'] != 'явный' or not t['stalo'] or not all(v > 0 for v in t['stalo']):
        return 'otkaz', 'в пробе размера не было: ' + t['reshenie'], ''
    if k is None:
        return 'otkaz', 'нет в копии', ''
    if not k['pusto']:
        return 'uzhe', 'в копии уже записано (bylo не пусто)', ''
    if any(s in (k['ds'] or '') for s in R.NASTOYASHCHIE):
        return 'otkaz', 'в копии уже настоящий размер (' + k['ds'] + ')', ''
    if z is None:
        return 'otkaz', 'нет в рабочем каталоге', ''
    if z['name'] != t['name'] or not ravny(z['bylo'], t['bylo']) or (z['ds'] or '') != t['ds']:
        return 'otkaz', 'после пробы изменилось (название, размер или источник каталога)', ''
    kl, ist = R.istochnik(z['name'])
    if not ist or 'adres_iz_url' not in ist:
        return 'otkaz', 'бренд без адреса карточки по ссылке товара', ''
    if z['rol'] not in ist['tipy'] or z['rol'] not in R.TIPY:
        return 'otkaz', f'роль «{z["rol"]}» не подключена для бренда', ''
    adres = ist['adres_iz_url'](z['url'])
    if not adres:
        return 'otkaz', 'ссылка товара не даёт карточку производителя', ''
    if not K.pravdopodobno(z['rol'], *t['stalo']):
        return 'otkaz', 'вне правдоподобия роли ' + z['rol'], ''
    if ist.get('sverka') and R.raskhozhdenie(z['bylo'], t['stalo']) > R.PORIG_SVERKI:
        return 'otkaz', 'конфликт: расхождение с каталогом больше 20 %', ''
    return 'zapisat', 'ok', adres


def plan_md5(plan: list) -> str:
    """Отпечаток плана: msid, стало, адрес карточки, основание — по порядку msid."""
    s = '\n'.join(f'{m}|{"%g×%g×%g" % tro}|{a}|{o}' for m, tro, a, o in sorted(plan))
    return hashlib.md5(s.encode('utf-8')).hexdigest()


def sql_otkata(msids: list, tab: str, kto: str = R.KTO) -> str:
    """Вернуть из `bylo` прежние значения строкам, записанным этим шагом; `bylo` и подпись очищаются (строка снова «не записана»)."""
    ids = ','.join(K.q(i) for i in msids)
    return (f"update public.{tab} set w_cm = (bylo->>'w_cm')::real, d_cm = (bylo->>'d_cm')::real, h_cm = (bylo->>'h_cm')::real, dims_source = bylo->>'dims_source', "
            f"dims_evidence = nullif(bylo->'dims_evidence', 'null'::jsonb), bylo = null, stalo_kogda = null "
            f"where shop_mid||'_'||external_id in ({ids}) and bylo is not null and stalo_kogda like {K.q('%' + kto)};")


# ---------- база ----------

def _proverka_tab(tab: str):
    if not tab.startswith('products_kopiya_'):
        raise SystemExit('пишем только в копию products_kopiya_*, а не в «' + tab + '»')


def _tablica(papka: str) -> tuple:
    put = f'{papka}/{TSV}'
    if not os.path.isfile(put):
        raise SystemExit('нет таблицы пробы: ' + put)
    kogda = datetime.date.fromtimestamp(os.path.getmtime(put)).isoformat()
    return razobrat_tsv(open(put, encoding='utf-8').read()), kogda


def sostavit_plan(tab: str, strochki: list) -> tuple:
    """→ (rows решений, plan [(msid, стало, адрес, основание)]); читает базу (только чтение)."""
    ids = ','.join(K.q(t['msid']) for t in strochki)
    kop, zh = {}, {}
    for ln in K.psql("select shop_mid||'_'||external_id, coalesce(dims_source,''), (bylo is null)::int "
                     f"from {tab} where shop_mid||'_'||external_id in ({ids})").splitlines():
        c = ln.split('\t')
        kop[c[0]] = dict(ds=c[1], pusto=c[2] == '1')
    for ln in K.psql("select shop_mid||'_'||external_id, coalesce(dims_source,''), coalesce(cat_role,''), regexp_replace(name,'[[:space:]]+',' ','g'), "
                     "coalesce(w_cm,0), coalesce(d_cm,0), coalesce(h_cm,0), coalesce(url,'') "
                     f"from products where shop_mid||'_'||external_id in ({ids})").splitlines():
        c = ln.split('\t')
        zh[c[0]] = dict(ds=c[1], rol=c[2], name=c[3], bylo=(float(c[4]), float(c[5]), float(c[6])), url=c[7] if len(c) > 7 else '')
    rows, plan = [], []
    for t in strochki:
        st, pr, adres = reshenie_zapisi(t, zh.get(t['msid']), kop.get(t['msid']))
        rows.append(dict(t, status=st, prichina=pr, adres=adres))
        if st == 'zapisat':
            plan.append((t['msid'], t['stalo'], adres, t['osn']))
    return rows, plan


def dump_kopii(papka: str, tab: str) -> str:
    """pg_dump таблицы-копии (custom), проверка `pg_restore -l`; → путь. Не вышло — SystemExit (запись не начинаем)."""
    put = f'{papka}/{tab}-do-zapisi.dump'
    with open(put, 'wb') as f:
        p = subprocess.run(['docker', 'exec', KONTEJNER, 'pg_dump', '-U', 'remlab', '-d', 'remlab', '-Fc', '-t', f'public.{tab}'], stdout=f, stderr=subprocess.PIPE)
    if p.returncode:
        raise SystemExit('pg_dump: ' + p.stderr.decode()[:500])
    with open(put, 'rb') as f:
        t = subprocess.run(['docker', 'exec', '-i', KONTEJNER, 'pg_restore', '-l'], stdin=f, capture_output=True)
    if t.returncode or tab not in t.stdout.decode():
        raise SystemExit('дамп не читается (pg_restore -l): ' + t.stderr.decode()[:300])
    return put


def main(argv: list) -> int:
    if len(argv) < 2 or argv[0] not in ('proba', 'vypolnit', 'otkat'):
        raise SystemExit(__doc__.split('Запуск:')[1].split('\n')[0].strip())
    komanda, papka = argv[0], argv[1]
    tab = argv[argv.index('--tablica') + 1] if '--tablica' in argv else K.TABLICA
    _proverka_tab(tab)
    strochki, kogda = _tablica(papka)
    if komanda == 'otkat':
        msids = [t['msid'] for t in strochki if t['reshenie'] == 'явный']
        K.psql('begin;\n' + sql_otkata(msids, tab) + '\ncommit;', tuples=False)
        ostalos = int(K.psql(f"select count(*) from {tab} where stalo_kogda like {K.q('%' + R.KTO)} and shop_mid||'_'||external_id in ({','.join(K.q(m) for m in msids)})").strip())
        print(f'откат выполнен; с нашей подписью в копии по этому списку осталось {ostalos}')
        return 0
    rows, plan = sostavit_plan(tab, strochki)
    st = collections.Counter(r['status'] for r in rows)
    prichiny = collections.Counter(r['prichina'] for r in rows if r['status'] == 'otkaz')
    md5 = plan_md5(plan)
    itog = [f'таблица пробы: {len(strochki)} строк, день пробы {kogda}; в копию {tab}: записать {len(plan)}, уже записано {st["uzhe"]}, отказ {st["otkaz"]}; отпечаток плана {md5}']
    itog += [f'  отказ: {p} = {n}' for p, n in sorted(prichiny.items())]
    open(f'{papka}/zapis-plan.tsv', 'w', encoding='utf-8').write('\n'.join(
        ['msid\tстатус\tпричина\tстало Ш×Г×В\tадрес карточки'] + ['\t'.join([r['msid'], r['status'], r['prichina'], ('%g×%g×%g' % r['stalo']) if r['stalo'] else '—', r['adres']]) for r in rows]) + '\n')
    if komanda == 'proba':
        open(f'{papka}/zapis-plan.md5', 'w').write(md5 + '\n')
        itog.append('проба: в базу ничего не писали')
    else:
        put = f'{papka}/zapis-plan.md5'
        if not os.path.isfile(put) or open(put).read().strip() != md5:
            raise SystemExit('план изменился после пробы (или пробы не было): сначала `proba`, посмотреть, потом `vypolnit`; сейчас отпечаток ' + md5)
        if not plan:
            raise SystemExit('писать нечего')
        dump = dump_kopii(papka, tab)
        nov = {m: tro for m, tro, a, o in plan}
        n = K.dopisat(nov, {m: a for m, tro, a, o in plan}, {m: o for m, tro, a, o in plan}, R.KTO, tab, kogda, R.METKA)
        if n != len(plan):
            raise SystemExit(f'записано {n}, по плану {len(plan)}: проверить (дамп {dump})')
        itog.append(f'записано в копию {tab}: {n}; дамп до записи {dump}; живая products не менялась (md5 до/после совпал)')
    open(f'{papka}/zapis-itogi.txt', 'w', encoding='utf-8').write('\n'.join(itog) + '\n')
    print('\n'.join(itog))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
