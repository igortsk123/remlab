#!/usr/bin/env python3
"""Z191 п.1 · проверка фото и вырезки по ВСЕМ товарам, у которых есть модель или задание на генерацию (направление №7, дыра Astra «вырезка/упаковка»).

ТОЛЬКО ЧТЕНИЕ: devdb через `docker exec … psql` с `default_transaction_read_only=on`, `nice`; платных распознаваний нет, масок новых нет, в базу и файлы товара не пишет.
Новых оценок не придумывает — берёт вердикты, которые УЖЕ вынес код (`photo_fit.verdict_from_metrics` → `photo_assessment.verdict`) и пороги из `rules/mesh-photo.json`.

КТО В ОТЧЁТЕ. Товар, у которого есть хоть одно: готовая/устаревшая/отклонённая модель (`products.mesh_status` не пусто), задание (`mesh_jobs`), ревизия модели (`asset_revisions`
accepted|generated) или спрос «wanted» (`mesh_demand`). Группа (по убыванию «ушло в генерацию»): готова / в задании / ревизия без готовности / только в спросе.

ПРИЧИНЫ (товар может иметь несколько):
  net_url        — адреса фото нет (ни `image_url_hd`, ни `image_url`);
  net_tekushchego— у товара нет строки `product_photo_current` (хеш текущего фото не посчитан);
  ne_otseneno    — для хеша текущего фото нет строки `photo_assessment` (маска не считалась — вердикта нет);
  kadr_mal       — короткая сторона КАДРА (`metrics.photo.frame_wh`) < 512 (порог владельца 19.11, TG 1894);
  predmet_mal    — вердикт `photo_too_small` (длинная сторона вырезки предмета < `min_cut_side_px`);
  predmet_mal_po_pravilu — вердикт `ok`, но по ТЕКУЩЕМУ порогу `mesh_photo.check_size(object_wh)` предмет мал (вердикт вынесен до порога/для роли без меша);
  kollazh        — вердикт маски `collage`; kollazh_photo_bg — флаг фильтра фона `products.photo_collage` (сцена; отдельное правило);
  maska_brak     — вердикт `bad_cutout` (фон не отделён);
  predmet_kroshechnyj — вердикт `tiny_object` (предмет < 25 % стороны или < 5 % площади кадра);
  maska_pusta    — покрытие маски (`metrics.coverage`) < 1 %;
  ustarelo       — есть ревизия модели, но ни одна не по ТЕКУЩЕМУ хешу фото (хеш в ключе ревизии ≠ хеш карточки) либо `mesh_status=stale`.
  chuzhoe        — ПРАВИЛА В КОДЕ НЕТ (проверка «фото не того товара» не написана) → не оцениваем; справочно считаем `odno_foto_raznye_roli` — один хеш фото у товаров РАЗНЫХ ролей
                   (признак для человека, не вердикт).

  python3 foto_proverka.py --md ФАЙЛ --tsv ФАЙЛ [--json ФАЙЛ]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import mesh_photo as MP  # noqa: E402  (без БД и сети)

MIN_FRAME_SIDE = 512
EMPTY_COVERAGE = 0.01
PSQL = ['docker', 'exec', '-i', '-e', 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=180000', 'remlab-devdb', 'psql', '-U', 'remlab',
        '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'), '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\t']

COLS = ('sku', 'shop', 'role', 'status', 'mesh_status', 'job_status', 'demand_status', 'url', 'hd', 'collage_flag', 'cur_sha', 'demand_sha', 'assessed', 'verdict',
        'coverage', 'frame_w', 'frame_h', 'obj_w', 'obj_h', 'rev_n', 'rev_fresh', 'job_n')

SQL = """
with rev as (
  select r.sku, count(*) n, coalesce(bool_or(coalesce(c.source_sha, '') <> '' and c.source_sha like split_part(r.revision_key, '|', 2) || '%'), false) fresh
    from asset_revisions r left join product_photo_current c on c.sku = r.sku
   where r.status in ('accepted', 'generated') and r.origin <> 'legacy-local' group by 1),
job as (select sku, count(*) n, (array_agg(status order by updated desc))[1] st from mesh_jobs group by 1)
select p.shop_mid || ':' || p.external_id, p.shop, coalesce(p.cat_role, ''), coalesce(p.status, ''), coalesce(p.mesh_status, 'none'), coalesce(j.st, ''), coalesce(d.status, ''),
       (nullif(p.image_url, '') is not null)::int, (nullif(p.image_url_hd, '') is not null)::int, coalesce(p.photo_collage, false)::int,
       coalesce(c.source_sha, ''), coalesce(d.source_sha, ''), (a.source_sha is not null)::int, coalesce(a.verdict, ''), coalesce(a.metrics->>'coverage', ''),
       coalesce(a.metrics->'photo'->'frame_wh'->>0, ''), coalesce(a.metrics->'photo'->'frame_wh'->>1, ''),
       coalesce(a.metrics->'photo'->'object_wh'->>0, ''), coalesce(a.metrics->'photo'->'object_wh'->>1, ''),
       coalesce(rv.n, 0), coalesce(rv.fresh, false)::int, coalesce(j.n, 0)
  from products p
  left join product_photo_current c on c.sku = p.shop_mid || ':' || p.external_id
  left join photo_assessment a on a.source_sha = c.source_sha and a.assessor_version = 'a1'
  left join mesh_demand d on d.sku = p.shop_mid || ':' || p.external_id
  left join rev rv on rv.sku = p.shop_mid || ':' || p.external_id
  left join job j on j.sku = p.shop_mid || ':' || p.external_id
 where coalesce(p.mesh_status, 'none') <> 'none' or j.sku is not null or d.status = 'wanted' or rv.sku is not null
 order by 1
"""

PRICHINY = ('net_url', 'net_tekushchego', 'ne_otseneno', 'kadr_mal', 'predmet_mal', 'predmet_mal_po_pravilu', 'kollazh', 'kollazh_photo_bg', 'maska_brak', 'predmet_kroshechnyj', 'maska_pusta', 'ustarelo')
# что считаем «плохим фото» (мешает), а что — пробелом в данных (мы не знаем): ne_otseneno / net_tekushchego — отдельной строкой, не в «плохое»
PLOHIE = ('net_url', 'kadr_mal', 'predmet_mal', 'predmet_mal_po_pravilu', 'kollazh', 'kollazh_photo_bg', 'maska_brak', 'predmet_kroshechnyj', 'maska_pusta', 'ustarelo')
GRUPPY = ('gotova', 'v_zadanii', 'revizii', 'v_sprose')
GRUPPY_RU = {'gotova': 'готовая модель (ready)', 'v_zadanii': 'в задании на генерацию', 'revizii': 'модель была (ревизия, устарела, отклонена), не готова, задания нет', 'v_sprose': 'только в спросе (wanted)'}


def psql(sql: str) -> list[list[str]]:
    r = subprocess.run(['nice', '-n', '10', *PSQL], input=sql, capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise RuntimeError('psql: ' + r.stderr.strip()[:300])
    return [ln.split('\t') for ln in r.stdout.splitlines() if ln.strip()]


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def rol_s_modelyu(role: str) -> bool:
    """Роль, которой генерируется меш (`hunyuan3d`): только им размер вырезки судит `photo_fit` — тот же фильтр, что в коде."""
    try:
        import asset_strategy as AS
        return bool(role) and AS.strategy(role) == 'hunyuan3d'
    except Exception:  # noqa: BLE001
        return False


def gruppa(r: dict) -> str:
    if r['mesh_status'] == 'ready':
        return 'gotova'
    if _int(r['job_n']):
        return 'v_zadanii'
    if _int(r['rev_n']) or r['mesh_status'] in ('stale', 'rejected', 'quarantine'):
        return 'revizii'                                     # модель БЫЛА (ревизия / устарела / отклонена / карантин), но не готова и задания нет
    return 'v_sprose'


def prichiny(r: dict, mp_rules: dict | None = None) -> list[str]:
    """Причины по ОДНОЙ строке (словарь COLS). Чистая функция: тот же вход — тот же ответ, базы и файлов не касается."""
    mp_rules = mp_rules if mp_rules is not None else MP.load_rules()
    out = []
    if not (_int(r['url']) or _int(r['hd'])):
        out.append('net_url')
    if not r['cur_sha']:
        out.append('net_tekushchego')
    elif not _int(r['assessed']):
        out.append('ne_otseneno')
    fw, fh = _int(r['frame_w']), _int(r['frame_h'])
    if fw and fh and min(fw, fh) < MIN_FRAME_SIDE:
        out.append('kadr_mal')
    v = r['verdict']
    if v == MP.STATUS:
        out.append('predmet_mal')
    elif v == 'ok':
        ow, oh = _int(r['obj_w']), _int(r['obj_h'])
        if ow and oh and rol_s_modelyu(r['role']) and not MP.check_size([ow, oh], mp_rules)[0]:
            out.append('predmet_mal_po_pravilu')
    if v == 'collage':
        out.append('kollazh')                                # вердикт маски (`photo_fit`) — то же считает ведомость a3
    if _int(r['collage_flag']):
        out.append('kollazh_photo_bg')                       # флаг фильтра фона `products.photo_collage` (сцена/интерьерное фото) — отдельное правило, вердикт маски его не знает
    if v == 'bad_cutout':
        out.append('maska_brak')
    if v == 'tiny_object':
        out.append('predmet_kroshechnyj')
    cov = _float(r['coverage'])
    if cov is not None and cov < EMPTY_COVERAGE:
        out.append('maska_pusta')
    if r['mesh_status'] == 'stale' or (_int(r['rev_n']) and not _int(r['rev_fresh'])):
        out.append('ustarelo')
    return out


def razobrat(rows: list[list[str]], mp_rules: dict | None = None) -> list[dict]:
    res = []
    roli_po_hesham: dict[str, set[str]] = {}
    for ln in rows:
        if len(ln) != len(COLS):
            continue
        r = dict(zip(COLS, ln))
        r['gruppa'] = gruppa(r)
        r['prichiny'] = prichiny(r, mp_rules)
        r['maska'] = 'есть' if _int(r['assessed']) else 'нет'
        if r['cur_sha'] and r['role']:
            roli_po_hesham.setdefault(r['cur_sha'], set()).add(r['role'])
        res.append(r)
    for r in res:
        r['odno_foto_raznye_roli'] = bool(r['cur_sha']) and len(roli_po_hesham.get(r['cur_sha'], ())) > 1
        r['plohoe'] = [p for p in r['prichiny'] if p in PLOHIE]
    return res


def schet(res: list[dict]) -> dict:
    """Числа: по причинам × группам; сколько товаров с плохим фото по группам."""
    t: dict = {'vsego': len(res), 'gruppy': {g: 0 for g in GRUPPY}, 'plohoe_po_gruppam': {g: 0 for g in GRUPPY}, 'prichiny': {p: {g: 0 for g in GRUPPY} for p in PRICHINY},
               'odno_foto_raznye_roli': {g: 0 for g in GRUPPY}}
    for r in res:
        g = r['gruppa']
        t['gruppy'][g] += 1
        if r['plohoe']:
            t['plohoe_po_gruppam'][g] += 1
        for p in r['prichiny']:
            t['prichiny'][p][g] += 1
        if r['odno_foto_raznye_roli']:
            t['odno_foto_raznye_roli'][g] += 1
    return t


def razrez(res: list[dict], po: str, tolko_plohoe: bool = True) -> list[tuple[str, int, int]]:
    """[(ключ, всего в группе «ушло в генерацию», из них с плохим фото)] по магазину/роли — только где плохое > 0."""
    agg: dict[str, list[int]] = {}
    for r in res:
        a = agg.setdefault(r[po] or '—', [0, 0])
        a[0] += 1
        a[1] += 1 if r['plohoe'] else 0
    out = [(k, v[0], v[1]) for k, v in agg.items() if v[1] or not tolko_plohoe]
    return sorted(out, key=lambda x: (-x[2], x[0]))


def otchet(res: list[dict]) -> str:
    t = schet(res)
    ushlo = [r for r in res if r['gruppa'] in ('gotova', 'v_zadanii', 'revizii')]
    gotovye = [r for r in res if r['gruppa'] == 'gotova']
    L = ['# Z191 п.1 · проверка фото и вырезки — отчёт (только чтение devdb; платных распознаваний 0, новых масок 0, записей 0)', '',
         '## Кого считали',
         f"Товары, у которых есть модель, задание, ревизия или спрос «wanted»: **{t['vsego']}**. " + ' · '.join(f"{GRUPPY_RU[g]} {t['gruppy'][g]}" for g in GRUPPY),
         '«Ушли в генерацию» = готова + в задании + ревизия: **%d**.' % len(ushlo), '',
         '## Откуда вердикты (нового не придумывали)',
         '- вердикт по маске — `photo_assessment.verdict` (его выносит `photo_fit.verdict_from_metrics`: collage / bad_cutout / tiny_object / photo_too_small / ok), версия оценщика a1;',
         '- «мелкое»: кадр — короткая сторона `frame_wh` < 512; предмет — вердикт `photo_too_small` (порог `rules/mesh-photo.json`: 512 по ДЛИННОЙ стороне вырезки);',
         '- «устаревшее»: хеш фото в ключе ревизии модели ≠ хеш фото в карточке (`product_photo_current`) либо `mesh_status=stale`;',
         '- «чужое фото»: **правила в коде нет** — не оцениваем; справочно ниже «один хеш у товаров разных ролей» (признак для человека, не вердикт);',
         '- «пробел в данных» (не плохое фото): нет строки текущего хеша / нет оценки маски — считаем отдельно.', '',
         '## Причины × группы (штук товаров; у товара может быть несколько причин)',
         '| причина | ' + ' | '.join(GRUPPY_RU[g] for g in GRUPPY) + ' | всего |', '|---|' + '---|' * (len(GRUPPY) + 1)]
    for p in PRICHINY:
        row = t['prichiny'][p]
        L.append(f"| {p}{' (пробел данных)' if p not in PLOHIE else ''} | " + ' | '.join(str(row[g]) for g in GRUPPY) + f' | {sum(row.values())} |')
    L.append('| odno_foto_raznye_roli (справочно) | ' + ' | '.join(str(t['odno_foto_raznye_roli'][g]) for g in GRUPPY) + f" | {sum(t['odno_foto_raznye_roli'].values())} |")
    L += ['', '| с плохим фото (любая из причин кроме пробелов) | ' + ' | '.join(str(t['plohoe_po_gruppam'][g]) for g in GRUPPY) + f" | {sum(t['plohoe_po_gruppam'].values())} |", '|---|---|---|---|---|---|', '']
    bad_ushlo = [r for r in ushlo if r['plohoe']]
    L += ['## Как пройдёт по обработанному (список — в tsv; перегенерации и удаления нет, решают №2 и владелец)',
          f"- моделей собрано из плохого фото: **{len(bad_ushlo)}** из {len(ushlo)} ушедших в генерацию (готовых из них {sum(1 for r in bad_ushlo if r['gruppa'] == 'gotova')} из {len(gotovye)})",
          f"- из них само фото плохое (без «устарело»: мелкое/коллаж/сцена/брак маски): **{sum(1 for r in ushlo if [p for p in r['plohoe'] if p != 'ustarelo'])}**; "
          f"«устарело» (модель собрана по другому фото, чем в карточке сейчас, либо mesh_status=stale): **{sum(1 for r in ushlo if 'ustarelo' in r['prichiny'])}**",
          f"- из готовых моделей: без оценки маски (не проверялись вообще) **{sum(1 for r in gotovye if 'ne_otseneno' in r['prichiny'])}**, без строки текущего хеша {sum(1 for r in gotovye if 'net_tekushchego' in r['prichiny'])}",
          '- что с ними: ничего не менялось; для каждой причины путь повторной подготовки — см. таблицу ниже (ключ `put` в tsv).', '']
    L += ['| причина | путь повторной подготовки (предложение, решает №2 и владелец) |', '|---|---|']
    for p, put in PUT.items():
        L.append(f'| {p} | {put} |')
    for po, name in (('shop', 'магазинам'), ('role', 'типам (роли)')):
        L += ['', f'## По {name}: ушли в генерацию / из них с плохим фото']
        L += [f'- {k}: {n} / **{b}**' for k, n, b in razrez(ushlo, po)[:25]]
    L += ['', '## Из готовых моделей — по причинам и магазинам (топ)']
    for p in ('predmet_mal', 'kadr_mal', 'kollazh', 'kollazh_photo_bg', 'predmet_mal_po_pravilu', 'ustarelo', 'predmet_kroshechnyj', 'maska_brak'):
        sel = [r for r in gotovye if p in r['prichiny']]
        if sel:
            shops: dict[str, int] = {}
            for r in sel:
                shops[r['shop']] = shops.get(r['shop'], 0) + 1
            L.append(f"- {p}: {len(sel)} (" + ', '.join(f'{k} {v}' for k, v in sorted(shops.items(), key=lambda x: -x[1])[:5]) + ')')
    return '\n'.join(L) + '\n'


PUT = {
    'net_url': 'взять фото на странице магазина (обновить фид/карточку), затем обычная подготовка',
    'kadr_mal': 'взять HD-оригинал (`image_url_hd`) — в 450 px превью меш не собирают; нет HD → товар ждёт фото',
    'predmet_mal': 'взять фото крупнее (HD/другой ракурс); пока нет — в генерацию не пускать (вердикт уже стоит)',
    'predmet_mal_po_pravilu': 'пересчитать вердикт по текущему порогу (без новых масок: размер уже измерен) — решение №2',
    'kollazh': 'взять другое фото (одиночный предмет на фоне); коллаж в меш не пускать',
    'kollazh_photo_bg': 'фото-сцена по фильтру фона (`photo_bg`): проверить глазом, нужен ли предмет с этой сцены (вердикт маски коллажа не ставит) — решение №2',
    'maska_brak': 'другое фото либо ручная вырезка; маска «на всю карточку» непригодна',
    'predmet_kroshechnyj': 'взять фото, где предмет занимает кадр (≥ 25 % стороны и ≥ 5 % площади)',
    'maska_pusta': 'пересчёт маски (платный, ~0,0008 долл./фото) — только по слову владельца',
    'ustarelo': 'пересборка модели по текущему фото — №2 (генерация), только по слову владельца',
    'ne_otseneno': 'посчитать маску (платно/по слову владельца) — пока проверить фото нечем',
    'net_tekushchego': 'пересчитать хеш текущего фото (`mesh_queue.ingest`, бесплатно)',
}


def tsv(res: list[dict]) -> str:
    cols = ('sku', 'shop', 'role', 'gruppa', 'mesh_status', 'job_status', 'maska', 'verdict', 'frame', 'predmet', 'prichiny', 'plohoe', 'put')
    out = ['\t'.join(cols)]
    for r in res:
        if not r['prichiny'] and not r['odno_foto_raznye_roli']:
            continue
        put = '; '.join(PUT[p] for p in r['plohoe'][:2])
        out.append('\t'.join((r['sku'], r['shop'], r['role'], r['gruppa'], r['mesh_status'], r['job_status'], r['maska'], r['verdict'],
                              f"{r['frame_w']}x{r['frame_h']}" if r['frame_w'] else '', f"{r['obj_w']}x{r['obj_h']}" if r['obj_w'] else '',
                              ','.join(r['prichiny']), ','.join(r['plohoe']), put)))
    return '\n'.join(out) + '\n'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--md')
    ap.add_argument('--tsv')
    ap.add_argument('--json')
    a = ap.parse_args(argv)
    res = razobrat(psql(SQL))
    md = otchet(res)
    for path, text in ((a.md, md), (a.tsv, tsv(res)), (a.json, json.dumps(schet(res), ensure_ascii=False, indent=1))):
        if path:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
    if not a.md:
        sys.stdout.write(md)
    return 0


if __name__ == '__main__':
    sys.exit(main())
