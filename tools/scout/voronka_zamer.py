"""Z480 · Замер воронки этапов 1–6 по ЗАМОРОЖЕННОМУ списку товаров — повторяемый (свойство 6 «единая воронка», Astra; основа — Z460/Z466).

ЧТО ДЕЛАЕТ. Берёт файл-выборку (TSV: id, магазин, тип …; заморожен, не пересобирается), по каждому товару читает базу (ТОЛЬКО select, сессия read-only) и проверяет файлы
(вырезка в кэше, папка модели, файл модели), считает этапы 1–6, пишет в папку вывода `zamer.tsv`, `zamer.json`, `zamer-<время>.json`, `itog.txt` (5 строк итога + «было → стало»
к прошлому прогону). Ничего не пишет в базу, кэш вырезок и папки моделей; платного нет; сети нет.

ПРАВИЛА ЭТАПОВ (общие; знаменатель — вся выборка, не меняется между прогонами):
  1 фото-URL      — у товара есть `products.image_url`
  2 фото опознано — есть запись в `product_photo_current` (хеш фото посчитан)
  3 вырезка       — (а) в кэше `<кэш>/<хеш>.png` есть файл, оценка `photo_assessment` есть и вердикт не из `PLOHIE`; ИЛИ (б) в папке готовой модели лежит cutout.png/input.png
  4 размеры       — полные Ш×Г×В или диаметр+высота в `products`, и в `dims_source` нет `unresolved`; «единица угадана» (plaus/prior) — отдельный счёт, не отказ
  5 запускался    — настоящий след генерации (Z4421): есть поколение (`generation_key`) ИЛИ mesh_status ∈ {ready, stale, rejected, quarantine}. Строка в `mesh_jobs` (очередь Hunyuan
                    с 19.11 никто не читает) и demand_status='wanted' (только спрос) — НЕ запуск: они в отдельной колонке-пометке `E5_pometka_sprosa` («старая очередь» / «спрос»).
                    Общего реестра запусков конвейера нет (`svodka.json` лежит в папке каждого прогона, адреса разные) — надёжный источник только поколение/статус
  6 файл модели   — файл по `mesh_uri` или пути поколения существует на диске (целостность GLB не проверяется)
«Первый обрыв» — первый этап, где товар не прошёл. Этапы 7–11 не мерены.

ЗАПУСК (вручную; в крон НЕ подключён — только по слову директора):
  python tools/scout/voronka_zamer.py --vyborka ~/remlab-logs/T-20261230-z461/vyborka-1000.tsv --out <папка> [--prev <zamer.json прошлого прогона>] [--ozhidaemo 1000]
Прошлый прогон — `--prev`, иначе `<папка>/zamer.json` до перезаписи. Выборка другая (sha256 файла не совпал) — сравнение с пометкой «выборка другая».
"""
from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

VERSIYA = 'voronka-v1'
ETAPY = ('E1_foto_url', 'E2_foto_opoznano', 'E3_vyrezka', 'E4_razmery', 'E5_ocheredi_ili_obrabotan', 'E6_fajl_modeli')
PODPISI = ('1 фото-URL', '2 фото опознано', '3 вырезка', '4 размеры', '5 запускался/обработан', '6 файл модели')
PRAVILO_E5 = 'sled-generacii'      # Z4421: правило этапа 5 пишется в zamer.json; у прогона без него очередь и спрос считались запуском — сравнение с ним несравнимо
PLOHIE = frozenset({'photo_too_small', 'collage', 'tiny_object', 'bad_cutout'})     # те же, что `pool_gate.PHOTO_BAD_VERDICTS` (держит тест)
STATUSY_MESHA = ('ready', 'stale', 'rejected', 'quarantine')
SEP = '\x1f'
KESH = '~/scout-scenes/cutouts'
KONTEJNER = 'remlab-devdb'
POLYA = ('id', 'mesh_required', 'dims_source', 'mesh_status', 'mesh_uri', 'image_url', 'w_cm', 'd_cm', 'h_cm', 'dia_cm',
         'source_sha', 'verdict', 'est_ocenka', 'job', 'demand_status', 'generation_key', 'machine_verdict', 'path')
# порядок колонок = zamer-1000.tsv из Z466 (таблицы сравнимы)
SHAPKA = ['id', 'magazin', 'tip', 'mesh_required', 'E1_foto_url', 'E2_foto_opoznano', 'E3_vyrezka', 'E3_prichina', 'E4_razmery', 'E4_prichina', 'ed_ugadana',
          'E5_ocheredi_ili_obrabotan', 'E6_fajl_modeli', 'mesh_status', 'demand_status', 'job', 'gen_verdict', 'gotovo_po_pasportu_bez_fajla', 'pervyj_obryv', 'dims_source', 'E5_pometka_sprosa']
ID_RE = re.compile(r'^[\w.:\-]+$')


def chitat_vyborku(put: str) -> list[dict]:
    """Выборка: TSV с шапкой, колонки 0 = id, 1 = магазин, 2 = тип. Дубль id или пустая строка — ошибка (выборка заморожена)."""
    strok = [ln.rstrip('\n').split('\t') for ln in open(put, encoding='utf-8') if ln.strip()]
    rows = [{'id': s[0], 'magazin': s[1] if len(s) > 1 else '', 'tip': s[2] if len(s) > 2 else ''} for s in strok[1:]]
    ids = [r['id'] for r in rows]
    if len(set(ids)) != len(ids):
        raise ValueError('в выборке есть повторы id')
    for i in ids:
        if not ID_RE.match(i):
            raise ValueError(f'странный id в выборке: {i!r}')
    return rows


def zapros_sql(ids: list[str]) -> str:
    """Один select (ничего не пишет). Порядок и число полей — `POLYA`."""
    inl = ','.join("'" + i + "'" for i in ids)
    return f"""
select p.shop_mid||':'||p.external_id, coalesce(p.mesh_required::text,''), coalesce(p.dims_source,''), coalesce(p.mesh_status,''), coalesce(p.mesh_uri,''),
 coalesce(p.image_url,''), coalesce(p.w_cm::text,''), coalesce(p.d_cm::text,''), coalesce(p.h_cm::text,''), coalesce(p.dia_cm::text,''),
 coalesce(ppc.source_sha,''), coalesce(pa.verdict,''), (pa.source_sha is not null)::text,
 coalesce(j.status,''), coalesce(ms.demand_status,''), coalesce(g.generation_key,''), coalesce(g.machine_verdict,''), coalesce(g.path,'')
from products p
left join product_photo_current ppc on ppc.sku = p.shop_mid||':'||p.external_id
left join lateral (select verdict, source_sha from photo_assessment a where a.source_sha = ppc.source_sha order by created desc limit 1) pa on true
left join lateral (select status from mesh_jobs m where m.sku = p.shop_mid||':'||p.external_id order by updated desc limit 1) j on true
left join product_mesh_state ms on ms.sku = p.shop_mid||':'||p.external_id
left join lateral (select generation_key, machine_verdict, path from mesh_generations x where x.sku = p.shop_mid||':'||p.external_id order by generated_at desc nulls last limit 1) g on true
where p.shop_mid||':'||p.external_id in ({inl});
"""


def komanda_psql(kontejner: str = KONTEJNER) -> list[str]:
    """Сессия только на чтение: запись в базу невозможна, даже если в запрос попадёт лишнее."""
    return ['docker', 'exec', '-i', '-e', 'PGOPTIONS=-c default_transaction_read_only=on', kontejner,
            'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-t', '-A', '-F', SEP, '-f', '-']


def vzyat_iz_bazy(ids: list[str], kontejner: str = KONTEJNER) -> dict[str, dict]:
    res = subprocess.run(komanda_psql(kontejner), input=zapros_sql(ids), capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError('psql: ' + res.stderr[:300])
    return razobrat_vyvod(res.stdout)


def razobrat_vyvod(tekst: str) -> dict[str, dict]:
    db = {}
    for ln in tekst.split('\n'):
        p = ln.split(SEP)
        if len(p) == len(POLYA):
            db[p[0]] = dict(zip(POLYA, p))
    return db


def _chislo(x: str) -> bool:
    try:
        return float(x) > 0
    except ValueError:
        return False


def _put(uri: str) -> str:
    return uri[7:] if uri.startswith('file://') else uri


def razobrat_tovar(v: dict, d: dict, kesh: str, est=os.path.exists) -> list:
    """Строка замера одного товара (порядок — `SHAPKA`). `est(путь) -> bool` подменяется в тесте. Чистая функция."""
    e1 = bool(d['image_url'])
    ssha = d['source_sha']
    e2 = bool(ssha)
    png = bool(ssha) and est(os.path.join(kesh, ssha + '.png'))
    muri, gp = d['mesh_uri'], d['path']
    mdir = os.path.dirname(_put(muri)) if muri else (os.path.dirname(gp) if gp else '')
    vpapke = bool(mdir) and (est(os.path.join(mdir, 'cutout.png')) or est(os.path.join(mdir, 'input.png')))
    kesh_ok = png and d['verdict'] not in PLOHIE and d['est_ocenka'] == 'true'
    if not e2 and not vpapke:
        e3, c3 = False, 'нет хеша фото'
    elif vpapke:
        e3, c3 = True, 'вырезка в папке модели' + ('' if kesh_ok else ' (кэш: нет/брак)')
    elif not png:
        e3, c3 = False, 'нет вырезки в кэше'
    elif d['est_ocenka'] != 'true':
        e3, c3 = False, 'нет оценки вырезки'
    elif d['verdict'] in PLOHIE:
        e3, c3 = False, 'оценка: ' + d['verdict']
    else:
        e3, c3 = True, 'вырезка в кэше, оценка годная'
    w, dd, h, dia = d['w_cm'], d['d_cm'], d['h_cm'], d['dia_cm']
    polnye = (_chislo(w) and _chislo(dd) and _chislo(h)) or (_chislo(dia) and _chislo(h))
    toks = [t.split(':')[0] for t in d['dims_source'].split() if t]
    unres = 'unresolved' in toks
    ugadana = any(t.startswith('plaus') or t.startswith('prior') for t in toks)
    if polnye:
        e4, c4 = (not unres), ('единица не определена (unresolved)' if unres else '')
    elif any(_chislo(x) for x in (w, dd, h, dia)):
        e4, c4 = False, 'часть мер'
    else:
        e4, c4 = False, 'размеров нет'
    e5 = bool(d['generation_key']) or d['mesh_status'] in STATUSY_MESHA           # Z4421: только след генерации; очередь mesh_jobs и wanted — не запуск
    staraya_ochered = d['job'] not in ('', 'superseded')
    spros = d['demand_status'] == 'wanted'
    pometka = '+'.join(x for x, ok in (('старая очередь', staraya_ochered), ('спрос', spros)) if ok) or '—'
    c5 = 'не запускался (спрос есть)' if (staraya_ochered or spros) else 'не запускался'
    fajl = (bool(muri) and est(_put(muri))) or (bool(gp) and est(gp))
    e6 = bool(fajl)
    gotovo_bez = (d['mesh_status'] == 'ready' or d['machine_verdict'] in ('web_ready', 'scene_ready')) and not fajl
    ob = ''
    for k, ok, c in (('E1', e1, 'нет URL фото'), ('E2', e2, 'нет хеша фото'), ('E3', e3, c3), ('E4', e4, c4), ('E5', e5, c5), ('E6', e6, 'нет файла модели')):
        if not ok:
            ob = k + ': ' + c
            break
    return [v['id'], v['magazin'], v['tip'], d['mesh_required'], int(e1), int(e2), int(e3), c3, int(e4), c4, int(ugadana), int(e5), int(e6),
            d['mesh_status'] or '—', d['demand_status'] or '—', d['job'] or '—', d['machine_verdict'] or '—', int(gotovo_bez), ob or 'прошёл 1–6', d['dims_source'] or '—', pometka]


def _voronka_podborki(sub: list[list]) -> dict:
    ix = [SHAPKA.index(k) for k in ETAPY]
    otdelno = [sum(1 for o in sub if o[i] == 1) for i in ix]
    cur, nakop = sub, []
    for i in ix:
        cur = [o for o in cur if o[i] == 1]
        nakop.append(len(cur))
    return {'n': len(sub), 'otdelno': otdelno, 'nakopitelno': nakop, 'proshli_1_6': nakop[-1]}


def voronka(rows: list[list]) -> dict:
    """Все счётчики замера одним словарём (его пишем в zamer.json и сравниваем между прогонами)."""
    ix = {h: n for n, h in enumerate(SHAPKA)}
    itog = _voronka_podborki(rows)
    itog['pervyj_obryv'] = dict(collections.Counter(o[ix['pervyj_obryv']] for o in rows).most_common())
    itog['gotovo_bez_fajla'] = sum(o[ix['gotovo_po_pasportu_bez_fajla']] for o in rows)
    itog['e5_ne_zapuskalsya_so_sprosom'] = sum(1 for o in rows if o[ix['E5_ocheredi_ili_obrabotan']] == 0 and o[ix['E5_pometka_sprosa']] != '—')
    itog['ed_ugadana'] = sum(o[ix['ed_ugadana']] for o in rows)
    itog['ed_ugadana_sredi_E4'] = sum(1 for o in rows if o[ix['E4_razmery']] == 1 and o[ix['ed_ugadana']] == 1)
    itog['ozhidayut_zapuska'] = sum(1 for o in rows if all(o[ix[k]] == 1 for k in ETAPY[:4]) and o[ix['E6_fajl_modeli']] == 0)
    itog['model_stoit_pri_obryve_E3_E4'] = sum(1 for o in rows if o[ix['E6_fajl_modeli']] == 1 and not (o[ix['E3_vyrezka']] == 1 and o[ix['E4_razmery']] == 1))
    itog['mesh_required'] = dict(collections.Counter(o[ix['mesh_required']] for o in rows))
    for imya, k in (('po_magazinam', 'magazin'), ('po_tipam', 'tip')):
        itog[imya] = {s: _voronka_podborki([o for o in rows if o[ix[k]] == s]) for s, _ in collections.Counter(o[ix[k]] for o in rows).most_common()}
    return itog


def sravnit(bylo: dict | None, stalo: dict) -> dict | None:
    """«Было → стало»: по этапам (отдельно и накопительно), «прошли 1–6», обрывам. None — прошлого прогона нет."""
    if not bylo:
        return None
    return {
        'otdelno': [(a, b) for a, b in zip(bylo['otdelno'], stalo['otdelno'])],
        'nakopitelno': [(a, b) for a, b in zip(bylo['nakopitelno'], stalo['nakopitelno'])],
        'proshli_1_6': (bylo['proshli_1_6'], stalo['proshli_1_6']),
        'pervyj_obryv': {k: (bylo['pervyj_obryv'].get(k, 0), stalo['pervyj_obryv'].get(k, 0))
                         for k in sorted(set(bylo['pervyj_obryv']) | set(stalo['pervyj_obryv']))},
        'ed_ugadana_sredi_E4': (bylo.get('ed_ugadana_sredi_E4', 0), stalo['ed_ugadana_sredi_E4']),
        'ozhidayut_zapuska': (bylo.get('ozhidayut_zapuska', 0), stalo['ozhidayut_zapuska']),
    }


def _bs(par: tuple[int, int]) -> str:
    a, b = par
    return f'{a}→{b}' + ('' if a == b else f' ({b - a:+d})')


def stroki_itoga(v: dict, sr: dict | None, vyborka_ta_zhe: bool = True, pravilo_to_zhe: bool = True) -> list[str]:
    n = v['n']
    pr = v['proshli_1_6']
    L = []
    L.append(f'1. Прошли ВСЕ этапы 1–6: {pr} из {n} ({100 * pr / max(n, 1):.1f} %)' + (f'; было→стало {_bs(sr["proshli_1_6"])}' if sr else '; прошлого прогона нет') + ('' if vyborka_ta_zhe else ' · ВЫБОРКА ДРУГАЯ — сравнение неточное')
             + ('' if pravilo_to_zhe else ' · ПРАВИЛО ЭТАПА 5 ДРУГОЕ (раньше очередь и спрос считались запуском) — этап 5 и «прошли» несравнимы'))
    L.append('2. По этапам, отдельно: ' + ' · '.join(f'{PODPISI[k][0]}={_bs(sr["otdelno"][k]) if sr else v["otdelno"][k]}' for k in range(6)))
    L.append('3. Накопительно: ' + ' → '.join(str(x) for x in v['nakopitelno']))
    top = [(k, c) for k, c in v['pervyj_obryv'].items() if k != 'прошёл 1–6'][:3]
    L.append('4. Главные обрывы: ' + '; '.join(f'{k} — {_bs(sr["pervyj_obryv"][k]) if sr else c}' for k, c in top))
    L.append(f'5. Единица угадана у {v["ed_ugadana"]} (среди прошедших этап 4: {_bs(sr["ed_ugadana_sredi_E4"]) if sr else v["ed_ugadana_sredi_E4"]}) · '
             f'ждут запуска (прошли 1–4, модели нет): {_bs(sr["ozhidayut_zapuska"]) if sr else v["ozhidayut_zapuska"]} · готово без файла: {v["gotovo_bez_fajla"]} · не запускались, но со спросом или старой очередью: {v.get("e5_ne_zapuskalsya_so_sprosom", 0)}')
    return L


def podrobno(v: dict, sr: dict | None) -> list[str]:
    L = ['', 'Было → стало по этапам (отдельно / накопительно):']
    for k in range(6):
        if sr:
            L.append(f'  {PODPISI[k]:22} {_bs(sr["otdelno"][k]):18} / {_bs(sr["nakopitelno"][k])}')
        else:
            L.append(f'  {PODPISI[k]:22} {v["otdelno"][k]:5} / {v["nakopitelno"][k]}')
    L.append('Первый обрыв:')
    for k, c in v['pervyj_obryv'].items():
        L.append(f'  {_bs(sr["pervyj_obryv"][k]) if sr else c:>14}  {k}')
    L.append('По магазинам (n · по отдельности 1..6 · прошли 1–6):')
    for s, x in v['po_magazinam'].items():
        L.append(f'  {s}: n={x["n"]} {x["otdelno"]} · {x["proshli_1_6"]}')
    return L


def prochitat_proshloe(put: str | None) -> dict | None:
    if not put or not os.path.exists(put):
        return None
    try:
        d = json.load(open(put, encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return d if d.get('versiya') == VERSIYA else None


def sha_fajla(put: str) -> str:
    return hashlib.sha256(open(put, 'rb').read()).hexdigest()


def zapisat(out: str, rows: list[list], v: dict, stamp: str, vyb_sha: str, itog: list[str]) -> None:
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'zamer.tsv'), 'w', encoding='utf-8') as f:
        f.write('\t'.join(SHAPKA) + '\n')
        for o in rows:
            f.write('\t'.join(str(x) for x in o) + '\n')
    doc = {'versiya': VERSIYA, 'pravilo_e5': PRAVILO_E5, 'vremya': stamp, 'vyborka_sha256': vyb_sha, 'itog': v}
    for imya in ('zamer.json', f'zamer-{stamp}.json'):
        with open(os.path.join(out, imya), 'w', encoding='utf-8') as f:
            json.dump(doc, f, ensure_ascii=False, indent=1, sort_keys=True)
    with open(os.path.join(out, 'itog.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(itog) + '\n')


def main(argv: list[str] | None = None, vzyat=None, seychas: datetime.datetime | None = None, est=os.path.exists) -> int:
    ap = argparse.ArgumentParser(description='Z480: замер воронки 1–6 по замороженной выборке (только чтение)')
    ap.add_argument('--vyborka', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--prev', help='zamer.json прошлого прогона (по умолчанию <out>/zamer.json до перезаписи)')
    ap.add_argument('--kesh', default=KESH)
    ap.add_argument('--kontejner', default=KONTEJNER)
    ap.add_argument('--ozhidaemo', type=int, help='сколько товаров должно быть в выборке (иначе ошибка)')
    a = ap.parse_args(argv)
    vyb = chitat_vyborku(a.vyborka)
    if a.ozhidaemo is not None and len(vyb) != a.ozhidaemo:
        print(f'ОШИБКА: в выборке {len(vyb)} товаров, ожидалось {a.ozhidaemo}', file=sys.stderr)
        return 2
    ids = [r['id'] for r in vyb]
    db = (vzyat or (lambda i: vzyat_iz_bazy(i, a.kontejner)))(ids)
    if len(db) != len(ids):
        print(f'ОШИБКА: база вернула {len(db)} из {len(ids)} товаров (нет: {[i for i in ids if i not in db][:5]})', file=sys.stderr)
        return 2
    kesh = os.path.expanduser(a.kesh)
    rows = [razobrat_tovar(r, db[r['id']], kesh, est) for r in vyb]
    v = voronka(rows)
    proshloe = prochitat_proshloe(a.prev or os.path.join(a.out, 'zamer.json'))
    vyb_sha = sha_fajla(a.vyborka)
    ta_zhe = bool(proshloe) and proshloe.get('vyborka_sha256') == vyb_sha
    sr = sravnit(proshloe['itog'], v) if proshloe else None
    pravilo_to_zhe = not proshloe or proshloe.get('pravilo_e5') == PRAVILO_E5
    itog = stroki_itoga(v, sr, ta_zhe or not proshloe, pravilo_to_zhe) + podrobno(v, sr)
    stamp = (seychas or datetime.datetime.now(datetime.timezone.utc)).strftime('%Y%m%d-%H%M%S')
    zapisat(a.out, rows, v, stamp, vyb_sha, itog)
    print('\n'.join(itog[:5]))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
