#!/usr/bin/env python3
"""Индекс кандидатов: сборщик комплекта не должен читать весь каталог.

Сейчас `compose2` тянет 26 тысяч строк и фильтрует их в памяти на каждый комплект. При 126
комплектах это 126 полных проходов. Индекс раскладывает пул один раз по ключу
«роль × подтип × размерная полка × ценовая ступень × цветовая группа», и подбор роли начинается
с десятков кандидатов, а не с десятков тысяч.

Источник истины — обогащение (`product_enrichment.payload`), а не регексы категории: роль там
проверена моделью, подтип отличает банкетку от пуфа, цвет и материал сверены с текстом.
Товары с качеством ниже порога в индекс не попадают — плохая карточка не должна попасть
в комплект только потому, что подошла по размеру.

  ~/venvs/scout/bin/python candidates.py --build     # собрать и сохранить индекс
  CANDIDATES_CITY=moskva ~/venvs/scout/bin/python candidates.py --build   # индекс ТОЛЬКО по подтверждённому в городе наличию (Z189), файл candidates-index-moskva.json;
                                                     # без города — всё как прежде. Таблицы наличия по городам нет → СТОП, а не «всё в наличии»
  ~/venvs/scout/bin/python candidates.py --funnel столик    # воронка отбора по роли
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bank_tiers as PT  # noqa: E402 — ОДИН resolver ступеней цены банка (T-20261118-61/6)
import mesh_photo as MP  # noqa: E402 — ОДНО выражение показываемого адреса фото (HD, иначе image_url)
import pool_gate as PG  # noqa: E402 — граница качества 0.65 включительно (план mesh-14)
INDEX = os.path.join(HERE, 'candidates-index.json')
PSQL = ['docker', 'exec', '-i', os.environ.get('SCOUT_PSQL_CONTAINER') or 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab',
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']
MIN_QUALITY = PG.MIN_QUALITY   # граница — pool_gate (0.65 включительно, план mesh-14)

# размерные полки по длинной стороне, см: комплект подбирается под метраж, и полка отсекает
# заведомо чужое до всякого скоринга
BANDS = [(0, 60, 'мини'), (60, 100, 'малый'), (100, 160, 'средний'),
         (160, 230, 'крупный'), (230, 10 ** 4, 'очень крупный')]


def band_of(long_cm: float | None) -> str:
    if not long_cm:
        return 'без размера'
    for lo, hi, name in BANDS:
        if lo <= long_cm < hi:
            return name
    return 'очень крупный'


def rows(q: str) -> list[list[str]]:
    r = subprocess.run(PSQL, input=q, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[:400])
        sys.exit(1)
    return [l.split('\x1f') for l in r.stdout.strip().split('\n') if l]


def _photo_ok(url) -> bool:
    try:
        from img_alive import alive as _a
        return _a(url, unknown=True)
    except Exception:
        return True


def build(city: str | None = None) -> dict:
    city = (city or os.environ.get('CANDIDATES_CITY', '')).strip() or None
    ok_skus = None
    if city:
        import city_availability as CA   # Z189: решение «подтверждено в городе» — одно, там
        city = CA.known_city(city)
        ok_skus, why = CA.confirmed_skus(city)
        print(f'город {city}: подтверждено наличие у {len(ok_skus)} товаров; строки города по причинам: {why}')
    data = rows(f"""
      select e.shop_mid, e.external_id, p.name, p.price_rub, p.shop,
             coalesce(p.w_cm,0), coalesce(p.d_cm,0), coalesce(p.h_cm,0), coalesce(p.dia_cm,0),
             {MP.photo_sql('p')}, coalesce(p.direct_url, p.url),
             e.payload->'model'->>'role', e.payload->'model'->>'functional_subtype',
             e.payload->'model'->>'primary_color', e.payload->'model'->>'materials',
             e.payload->'model'->>'styles', e.payload->'model'->>'style_strength',
             e.payload->'model'->>'visual_mass', e.payload->'model'->>'warmth', e.quality,
             p.url
        from product_enrichment e join products p using (shop_mid, external_id)
       where e.payload is not null and e.status='active' and {PG.quality_ok('e.quality')}
         and p.price_rub is not null and {MP.photo_sql('p')} is not null and coalesce(p.photo_alive, true)  -- conv-05
         and p.in_stock  -- мёртвые карточки (health.py) не должны попадать в комплекты (А2)
         and p.cat_role is not null  -- роль снята каталогом (детское по названию или картинке, demo-05 17.10) — не кандидат
    """)
    if ok_skus is not None:
        n0 = len(data)
        data = [r for r in data if f'{r[0]}:{r[1]}' in ok_skus]
        print(f'отбор по городу {city}: из {n0} кандидатов осталось {len(data)} (остальные: город неизвестен, нет данных, просрочено или нет в наличии)')
    idx: dict[str, list] = {}
    items: dict[str, dict] = {}
    dead_photo = 0
    for r in data:
        w, d, h, dia = (float(x) for x in r[5:9])
        long_cm = max(w, d, dia) or None
        img, purl = r[9], r[10]                     # 26.08: фото и ПРЯМАЯ ссылка — она СЛУЖЕБНАЯ:
                                                    # по ней ходит скрейп фото и проверка карточки.
                                                    # Человеку показываем `aff_url` (партнёрскую):
                                                    # прямая ссылка = клик мимо партнёрки (ADR-0144).
        role, sub = r[11], r[12]                    # без них лечение не может проверить контракт
        # ФОТО, КОТОРОЕ УЖЕ ПРИЗНАНО МЁРТВЫМ, ВЫБРАСЫВАЕТ ТОВАР ИЗ ПУЛА (владелец 26.08: «товар
        # без фото не должен участвовать в выборке»). Непроверенное пропускаем: обход всего пула
        # идёт ежедневно с бюджетом времени (`img_alive.py --pool`), и решение уточняется само.
        if not _photo_ok(img):
            dead_photo += 1
            continue
        key = f'{role}|{sub}|{band_of(long_cm)}'
        pid = f'{r[0]}:{r[1]}'
        items[pid] = dict(mid=int(r[0]), eid=r[1], name=r[2], price=int(r[3]), shop=r[4],
                          w=w or None, d=d or None, h=h or None, dia=dia or None,
                          role=role, subtype=sub, colour=r[13],
                          img=img, url=purl, aff_url=r[20] or purl,
                          materials=json.loads(r[14]) if r[14] else [],
                          styles=json.loads(r[15]) if r[15] else {},
                          strength=r[16], mass=r[17], warmth=r[18], quality=float(r[19]))
        idx.setdefault(key, []).append(pid)
    if dead_photo:
        print(f'выброшено из пула по мёртвому фото: {dead_photo}')
    # ценовые ступени — ВНУТРИ роли («комфортный» торшер и «комфортный» диван — разные деньги): диапазон отдаёт `price_tiers.tier_band`
    # при выборе (`candidates`), в индексе его не храним — иначе правило границ читалось бы устаревшей копией
    out = {'items': items, 'index': idx, 'min_quality': MIN_QUALITY}
    json.dump(out, open(INDEX if not city else INDEX.replace('.json', f'-{city}.json'), 'w'), ensure_ascii=False)   # свой файл на город: общий индекс не подменяем
    print(f'товаров в индексе: {len(items)}; ключей: {len(idx)}')
    print(f'самые населённые ключи:')
    for k, v in sorted(idx.items(), key=lambda kv: -len(kv[1]))[:8]:
        print(f'  {k:52s} {len(v)}')
    return out


def load() -> dict:
    if not os.path.exists(INDEX):
        return build()
    return json.load(open(INDEX))


def candidates(role: str, tier: str | None = None, bands: list[str] | None = None,
               subtypes: list[str] | None = None, colours: list[str] | None = None,
               style: str | None = None, idx: dict | None = None) -> list[dict]:
    """Кандидаты роли после всех дешёвых отсечений. Порядок фильтров — от самого узкого."""
    idx = idx or load()
    keys = [k for k in idx['index'] if k.split('|')[0] == role
            and (not subtypes or k.split('|')[1] in subtypes)
            and (not bands or k.split('|')[2] in bands)]
    out = [idx['items'][pid] for k in keys for pid in idx['index'][k]]
    if tier:
        lo, hi = PT.tier_band(role, tier, [it['price'] for it in idx['items'].values() if it['role'] == role])
        out = [it for it in out if lo <= it['price'] <= hi]
    if colours:
        out = [it for it in out if it['colour'] in colours]
    if style:
        out = [it for it in out if (it['styles'] or {}).get(style) in ('средняя', 'высокая')]
    return out


def funnel(role: str) -> None:
    """Воронка: сколько остаётся после каждого шага. Так видно, где отбор реально сужает."""
    idx = load()
    total = len(idx['items'])
    step1 = candidates(role, idx=idx)
    step2 = candidates(role, tier='комфорт', idx=idx)
    step3 = candidates(role, tier='комфорт', bands=['средний', 'крупный'], idx=idx)
    step4 = candidates(role, tier='комфорт', bands=['средний', 'крупный'], style='сканди', idx=idx)
    print(f'воронка для роли «{role}» (ступень комфорт, стиль сканди):')
    print(f'  весь индекс                 {total:>7}')
    print(f'  → роль                      {len(step1):>7}')
    print(f'  → ценовая ступень           {len(step2):>7}')
    print(f'  → размерная полка           {len(step3):>7}')
    print(f'  → стиль                     {len(step4):>7}')
    if step4:
        best = sorted(step4, key=lambda x: -x['quality'])[:3]
        print('  примеры:')
        for b in best:
            print(f'    {b["name"][:56]:58s} {b["price"]:>7} ₽  {b["subtype"]}')


def main() -> None:
    if '--build' in sys.argv:
        build()
    elif '--funnel' in sys.argv:
        funnel(sys.argv[sys.argv.index('--funnel') + 1])
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
