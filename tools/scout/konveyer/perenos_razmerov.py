"""Перенос размеров ПРОИЗВОДИТЕЛЯ из копии `products_kopiya_*` в рабочий каталог теста — `products` в `remlab-devdb` (Z142, владелец ❓392 26.12: «да, и автоматом»).

ЗАЧЕМ. Размеры торшеров с сайтов Citilux, Arte Lamp, Divinare (`razmer_izgotovitelya.py`) лежат только в копии: пока их нет в рабочем каталоге, подбор мебели /try и пачки моделей видят прежние «приорные» числа.
Прод не трогаем: контейнер один — `remlab-devdb` (дев-каталог, `K.psql`); боевой сервер этим файлом недостижим.

ПРАВИЛА (без номеров товаров).
  • Берём строки копии, где размер записан с сайта производителя (`dims_evidence.<ось>.istochnik = 'izgotovitel'` или основание «…производител…») — и только если в записи есть адрес страницы, дата и основание: размер без источника — отказ.
  • Рабочий каталог — не копия: строка пишется, только если у неё сейчас ТОТ ЖЕ размер и источник, что были в копии до записи (`bylo`); изменилась после копии — не пишем, строка в отчёт.
  • Настоящий размер каталога (`scrape`/`manual`, карточка магазина или ручной) НЕ перезаписывается никогда; если он расходится с производителем больше чем на 20 % хоть по одной оси — строка «конфликт» в отчёт (решает человек).
  • Повторный запуск ничего не меняет: у уже перенесённых размер, источник и метка совпадают — «уже перенесено».
  • В `dims_evidence` рабочей строки к осям w/d/h добавляется метка `istochnik: izgotovitel` (+ `basis`, `url`, `checked` из копии); прочие ключи остаются.
Лист (запускает директор): `proba` — только чтение, план и отчёт; `vypolnit` — pg_dump `products` (проверка по `pg_restore -l`), файл отката, одна транзакция с проверкой числа строк; `otkat` — вернуть прежние значения тем же строкам (если их с тех пор не меняли).
Запуск: python -m tools.scout.konveyer.perenos_razmerov {proba|vypolnit|otkat} <папка> [--iz products_kopiya_1223]
Чистые функции (`reshenie_perenosa`, `evidence_rabochej`, `sql_perenosa`, `sql_otkata`, `plan_md5`) не знают базы — их проверяет `tests/test_perenos_razmerov.py`."""
from __future__ import annotations

import collections
import hashlib
import json
import subprocess
import sys

from tools.scout.konveyer import kopiya_razmerov as K
from tools.scout.konveyer import razmer_izgotovitelya as R

KONTEJNER = 'remlab-devdb'
ZHIVAYA = 'products'
PORIG = 0.20                      # расхождение настоящего размера каталога с производителем: больше — «конфликт», не перезаписываем
EPS = 0.05                        # сравнение сантиметров (в базе real/numeric)
OSI = ('w', 'd', 'h')


def _x(v) -> float:
    return float(v) if v is not None else 0.0


def _tri(z: dict) -> tuple:
    return tuple(_x(z.get(o)) for o in OSI)


def ravny(a: tuple, b: tuple) -> bool:
    return all(abs(x - y) < EPS for x, y in zip(a, b))


def raskhozhdenie(a: tuple, b: tuple) -> float:
    """Наибольшая доля расхождения по осям, где у обоих число > 0 (0 — «нет оси», не размер)."""
    d = [abs(x - y) / max(x, y) for x, y in zip(a, b) if x > 0 and y > 0]
    return max(d) if d else 0.0


def est_istochnik(ev: dict | None) -> str:
    """'' — источник есть (адрес страницы, дата, основание по каждой оси), иначе причина отказа."""
    for o in OSI:
        a = (ev or {}).get(o) or {}
        if not (a.get('url') and a.get('checked') and a.get('basis')):
            return f'размер без источника (ось {o}: нет адреса, даты или основания)'
    return ''


def evidence_rabochej(ev_kopii: dict) -> dict:
    """Что дописать в `dims_evidence` рабочей строки: оси w/d/h из копии + метка `istochnik: izgotovitel` (остальное в строке остаётся)."""
    return {o: {**ev_kopii[o], 'istochnik': R.METKA} for o in OSI}


def reshenie_perenosa(k: dict, z: dict | None, bylo: dict | None) -> tuple:
    """→ (статус, причина). `k` — строка копии {w,d,h,ds,ev}, `z` — рабочая строка того же вида (None — нет), `bylo` — значения копии до записи.
    Статусы: perenesti | uzhe | konflikt | otkaz."""
    if z is None:
        return 'otkaz', 'нет такого товара в рабочем каталоге'
    kt = _tri(k)
    if not all(v > 0 for v in kt):
        return 'otkaz', 'в копии нет полного размера'
    pr = est_istochnik(k.get('ev'))
    if pr:
        return 'otkaz', pr
    zt = _tri(z)
    metka = all(((z.get('ev') or {}).get(o) or {}).get('istochnik') == R.METKA for o in OSI)
    if ravny(zt, kt) and (z.get('ds') or '') == (k.get('ds') or '') and metka:
        return 'uzhe', 'уже перенесено'
    if any(s in (z.get('ds') or '') for s in R.NASTOYASHCHIE):
        r = raskhozhdenie(zt, kt)
        if r > PORIG:
            return 'konflikt', 'настоящий размер каталога (%s) %s×%s×%s расходится с производителем %s×%s×%s на %d %%' % ((z.get('ds'),) + zt + kt + (round(r * 100),))
        return 'otkaz', 'у каталога уже настоящий размер (' + (z.get('ds') or '') + '), не перезаписываем'
    if not bylo:
        return 'otkaz', 'в копии нет «было» — не знаем, что стояло до записи'
    if not (ravny(zt, tuple(_x(bylo.get(o + '_cm')) for o in OSI)) and (z.get('ds') or '') == (bylo.get('dims_source') or '')):
        return 'otkaz', 'каталог изменился после копии (было в копии ≠ сейчас)'
    return 'perenesti', 'размер производителя'


def plan_md5(plan: list) -> str:
    """Отпечаток плана: то, что видели в `proba`, должно совпасть с тем, что пишет `vypolnit`."""
    s = '\n'.join(f"{p['msid']}|{p['k']['w']:g}|{p['k']['d']:g}|{p['k']['h']:g}" for p in sorted(plan, key=lambda p: p['msid']))
    return hashlib.md5(s.encode()).hexdigest()


def _val(p: dict) -> str:
    k, z = p['k'], p['z']
    ev = json.dumps(evidence_rabochej(k['ev']), ensure_ascii=False)
    return (f"({K.q(p['msid'])}, {_x(k['w']):g}, {_x(k['d']):g}, {_x(k['h']):g}, {K.q(k['ds'] or 'scrape')}, {K.q(ev)}::jsonb, "
            f"{_x(z['w']):g}, {_x(z['d']):g}, {_x(z['h']):g}, {K.q(z.get('ds') or '')})")


def sql_perenosa(plan: list) -> str:
    """Одна транзакция: UPDATE по списку, только строки с тем же прежним размером и источником; число изменённых строк = число плана, иначе откат."""
    n = len(plan)
    return ("do $$ declare n int; begin\n"
            f"with u as (update public.{ZHIVAYA} p set w_cm = v.w, d_cm = v.d, h_cm = v.h, dims_source = v.ds, "
            "dims_evidence = coalesce(p.dims_evidence, '{}'::jsonb) || v.ev\n"
            "from (values " + ',\n'.join(_val(p) for p in plan) + ") as v(msid, w, d, h, ds, ev, ow, od, oh, ods)\n"
            "where p.shop_mid||'_'||p.external_id = v.msid and abs(coalesce(p.w_cm,0) - v.ow) < 0.05 and abs(coalesce(p.d_cm,0) - v.od) < 0.05 and abs(coalesce(p.h_cm,0) - v.oh) < 0.05 "   # real в базе: равенство с числом — по допуску
            "and coalesce(p.dims_source,'') = v.ods returning 1)\n"
            "select count(*) into n from u;\n"
            f"if n <> {n} then raise exception 'ожидали {n} строк, изменилось %', n; end if;\nend $$;")


def otkat_zapis(p: dict) -> dict:
    z = p['z']
    return dict(msid=p['msid'], bylo=dict(w=z['w'], d=z['d'], h=z['h'], ds=z.get('ds'), ev=z.get('ev')), stalo=dict(w=p['k']['w'], d=p['k']['d'], h=p['k']['h'], ds=p['k']['ds'] or 'scrape'))


def sql_otkata(zapisi: list) -> str:
    """Вернуть прежнее значение тем же строкам, только если они сейчас такие, как мы записали (после нас никто не менял). Число изменённых строк сверяется, но не обязано равняться (часть могли поменять — их не трогаем)."""
    vals = ',\n'.join(
        f"({K.q(r['msid'])}, {_x(r['stalo']['w']):g}, {_x(r['stalo']['d']):g}, {_x(r['stalo']['h']):g}, {K.q(r['stalo']['ds'])}, "
        f"{_x(r['bylo']['w']):g}, {_x(r['bylo']['d']):g}, {_x(r['bylo']['h']):g}, {K.q(r['bylo']['ds'] or '')}, {K.q(json.dumps(r['bylo']['ev']))}::jsonb)" for r in zapisi)
    return (f"update public.{ZHIVAYA} p set w_cm = nullif(v.bw,0), d_cm = nullif(v.bd,0), h_cm = nullif(v.bh,0), dims_source = nullif(v.bds,''), dims_evidence = case when v.bev = 'null'::jsonb then null else v.bev end\n"
            f"from (values {vals}) as v(msid, w, d, h, ds, bw, bd, bh, bds, bev)\n"
            "where p.shop_mid||'_'||p.external_id = v.msid and abs(coalesce(p.w_cm,0) - v.w) < 0.05 and abs(coalesce(p.d_cm,0) - v.d) < 0.05 and abs(coalesce(p.h_cm,0) - v.h) < 0.05 and coalesce(p.dims_source,'') = v.ds;")


def sql_vybora(iz: str) -> str:
    return ("select json_build_object('msid', k.shop_mid||'_'||k.external_id, 'name', regexp_replace(k.name,'[[:space:]]+',' ','g'), 'rol', k.cat_role, "
            "'k', json_build_object('w',k.w_cm,'d',k.d_cm,'h',k.h_cm,'ds',k.dims_source,'ev',k.dims_evidence), 'bylo', k.bylo, "
            "'z', case when p.shop_mid is null then null else json_build_object('w',p.w_cm,'d',p.d_cm,'h',p.h_cm,'ds',p.dims_source,'ev',p.dims_evidence) end)::text "
            f"from {iz} k left join public.{ZHIVAYA} p on p.shop_mid = k.shop_mid and p.external_id = k.external_id "
            "where k.bylo is not null and (k.dims_evidence->'w'->>'istochnik' = 'izgotovitel' or k.dims_evidence->'w'->>'basis' ilike '%производител%') order by 1")


def razobrat(vyvod: str) -> list:
    """Строки выбора → [{msid, name, rol, k, z, bylo, status, prichina}]."""
    out = []
    for ln in vyvod.splitlines():
        if not ln.strip():
            continue
        r = json.loads(ln)
        r['status'], r['prichina'] = reshenie_perenosa(r['k'], r['z'], r.get('bylo'))
        out.append(r)
    return out


def svodka(rows: list) -> collections.Counter:
    return collections.Counter(r['status'] for r in rows)


def _proverka_iz(iz: str) -> None:
    if not iz.startswith('products_kopiya_'):
        raise SystemExit('источник — только копия products_kopiya_*, а не «' + iz + '»')


def _otchet(rows: list, papka: str, fajly: bool = True) -> str:
    st = svodka(rows)
    pl = [r for r in rows if r['status'] == 'perenesti']
    lines = ['msid\tназвание\tсейчас в каталоге Ш×Г×В\tпроизводитель Ш×Г×В\tрешение\tпричина\tадрес'] + [
        '\t'.join([r['msid'], r['name'], ('%g×%g×%g' % _tri(r['z'])) if r['z'] else '—', '%g×%g×%g' % _tri(r['k']), r['status'], r['prichina'], (r['k']['ev'] or {}).get('h', {}).get('url', '')]) for r in rows]
    if fajly:       # файлы пишет ТОЛЬКО proba: отпечаток плана, который видел человек, `vypolnit` не переписывает
        open(f'{papka}/perenos-proba.tsv', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    itog = [f'строк с размером производителя в копии: {len(rows)}', f'  перенести = {st["perenesti"]}', f'  уже перенесено = {st["uzhe"]}', f'  конфликт (не перезаписываем) = {st["konflikt"]}', f'  отказ = {st["otkaz"]}']
    itog += ['  [отказ] ' + r['msid'] + ': ' + r['prichina'] for r in rows if r['status'] == 'otkaz'][:20]
    itog += ['  [конфликт] ' + r['msid'] + ': ' + r['prichina'] for r in rows if r['status'] == 'konflikt']
    itog.append('отпечаток плана: ' + plan_md5(pl))
    if fajly:
        open(f'{papka}/perenos-proba.txt', 'w', encoding='utf-8').write('\n'.join(itog) + '\n')
        open(f'{papka}/perenos-plan.md5', 'w', encoding='utf-8').write(plan_md5(pl) + '\n')
    return '\n'.join(itog)


def dump_products(papka: str) -> str:
    """pg_dump таблицы `products` в файл (формат custom), проверка `pg_restore -l`; → путь. Пусто/не читается — SystemExit (запись не начинаем)."""
    put = f'{papka}/products-do-perenosa.dump'
    with open(put, 'wb') as f:
        p = subprocess.run(['docker', 'exec', KONTEJNER, 'pg_dump', '-U', 'remlab', '-d', 'remlab', '-Fc', '-t', f'public.{ZHIVAYA}'], stdout=f, stderr=subprocess.PIPE)
    if p.returncode:
        raise SystemExit('pg_dump: ' + p.stderr.decode()[:500])
    with open(put, 'rb') as f:
        t = subprocess.run(['docker', 'exec', '-i', KONTEJNER, 'pg_restore', '-l'], stdin=f, capture_output=True)
    if t.returncode or ZHIVAYA not in t.stdout.decode():
        raise SystemExit('дамп не читается (pg_restore -l): ' + t.stderr.decode()[:300])
    return put


def main(argv: list) -> int:
    if len(argv) < 2 or argv[0] not in ('proba', 'vypolnit', 'otkat'):
        raise SystemExit(__doc__.split('Запуск:')[1].split('\n')[0].strip())
    komanda, papka = argv[0], argv[1]
    iz = argv[argv.index('--iz') + 1] if '--iz' in argv else K.TABLICA
    _proverka_iz(iz)
    if komanda == 'otkat':
        zapisi = json.load(open(f'{papka}/perenos-otkat.json', encoding='utf-8'))
        K.psql('begin;\n' + sql_otkata(zapisi) + '\ncommit;', tuples=False)
        kolvo = int(K.psql(f"select count(*) from public.{ZHIVAYA} where dims_evidence->'w'->>'istochnik' = 'izgotovitel'").strip())
        print(f'откат выполнен по {len(zapisi)} записям; с меткой izgotovitel в каталоге осталось {kolvo} (метка со строк, которые не откатывали)')
        return 0
    rows = razobrat(K.psql(sql_vybora(iz)))
    pl = [r for r in rows if r['status'] == 'perenesti']
    print(_otchet(rows, papka, komanda == 'proba'))
    if komanda == 'proba':
        return 0
    try:
        videli = open(f'{papka}/perenos-plan.md5', encoding='utf-8').read().strip()
    except OSError:
        raise SystemExit('сначала proba: нет perenos-plan.md5')
    if not pl:
        print('переносить нечего (повторный запуск ничего не меняет)')
        return 0
    if plan_md5(pl) != videli:
        raise SystemExit('план изменился с момента proba — запусти proba и посмотри заново')
    put = dump_products(papka)
    json.dump([otkat_zapis(p) for p in pl], open(f'{papka}/perenos-otkat.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    K.psql(sql_perenosa(pl), tuples=False)
    print(f'перенесено {len(pl)} строк в {ZHIVAYA} ({KONTEJNER}); дамп до записи: {put}; откат: perenos-otkat.json')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
