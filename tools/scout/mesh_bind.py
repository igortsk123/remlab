#!/usr/bin/env python3
"""ПОМЕТКА «ТРЕБУЕТСЯ МЕШ» И ЖЁСТКАЯ ССЫЛКА НА ГОТОВЫЙ МЕШ В КАРТОЧКЕ ТОВАРА.

Решение владельца 01.09: «в структуру как хранятся товары туда и надо пометку типа
требуется меш, и все туда смотрят. Как меш готов — там ссылка на меш и дата изготовления».

Что делает (идемпотентно, безопасно повторять):
  1. `products.mesh_required` — из канона ролей `rules/asset-strategies.json` (политика v2:
     свет и вазы требуют мешей, ковры/пледы/шторы/зеркала/картины — нет). Пишется ВСЕМ
     активным товарам, чтобы «все смотрели туда», а не пересчитывали правило у себя.
  2. `products.mesh_uri / mesh_at / mesh_revision_key / mesh_status` — по факту готовых
     моделей на диске: ссылка на модель, дата изготовления (mtime файла), ключ ревизии.
     История ревизий и брак остаются в `asset_revisions` — здесь только указатель
     на текущий рабочий меш.

Запуск:
  ~/venvs/scout/bin/python mesh_bind.py            # пометить + привязать
  ~/venvs/scout/bin/python mesh_bind.py --report   # только показать состояние
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'salad'))
sys.path.insert(0, HERE)   # корень побеждает salad/ (см. render_strategy.py)
import dimless as DL  # noqa: E402 — категория без размеров вне спроса мешей (catalog-holes-bank Н1)
import mesh_photo as MP  # noqa: E402 — ЕДИНОЕ правило выбора фото меша (ADR-0452)
# Источник привязки — реестр поколений `mesh_generations` (05.09), не обход диска: диск читает
# `salad/ingest_registry.py` шагом раньше, и «текущее поколение» решается в одном месте.
PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab',
        '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'),   # одноразовая база для --dbtest
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '|']


def sql(q: str) -> list[str]:
    r = subprocess.run(PSQL + ['-c', q], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[:300])
    return [x for x in r.stdout.strip().splitlines() if x]


def sql_stdin(script: str) -> list[str]:
    r = subprocess.run(PSQL, input=script, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[:300])
    return [x for x in r.stdout.strip().splitlines() if x]


def _lit(xs) -> str:
    return ','.join("'" + x.replace("'", "''") + "'" for x in xs) or "''"


def need_and_square() -> tuple[list, list, list]:
    """(роли, которым нужен меш; прочие роли; роли с круглым/квадратным пятном) — по канону `rules/asset-strategies.json`."""
    import asset_strategy as AS
    roles = [r for r in sql("select distinct cat_role from products where cat_role is not null")]
    need = [r for r in roles if AS.strategy(r) == 'hunyuan3d']
    skip = [r for r in roles if AS.strategy(r) != 'hunyuan3d']
    # Роли с круглым/квадратным пятном — ЕДИНЫЙ канон (`rules/asset-strategies.json`), тот же
    # список, что у ноды: им глубина не нужна отдельным полем, нода берёт `d = w`.
    try:
        from render_strategy import square_roles
        square = sorted(square_roles())
    except Exception:  # noqa: BLE001 — пустой список строже: без глубины в пул не пустим никого
        square = []
    return need, skip, square


def catalog_gates_sql(need: list, square: list) -> str:
    """КАТАЛОЖНАЯ ЧАСТЬ предиката «требуется меш» (всё, кроме обогащения) — для `mark_required` и `awaiting_enrichment`
    (T-20261023-08: сборка кандидата пускает товар, которому до мешепригодности не хватает только обогащения)."""
    lit = _lit
    return f"""p.cat_role in ({lit(need)})
   and p.in_stock and {MP.photo_sql('p')} is not null and coalesce(p.photo_alive, true) and p.h_cm is not null  -- фото есть (HD или превью, ADR-0452) и скачивается (conv-05)
   -- КРУГЛОЕ ДОПУСКАЕМ ПО ДИАМЕТРУ (11.10). Генератору нужен горизонтальный габарит, а у
   -- света/кашпо/ваз его присылают как «Диаметр», а не «Ширину»: 108 из 125 торшеров без
   -- габаритов имели высоту и диаметр. Предикат `(w или dia) и h` уже жил в mesh_pilot.py:67 —
   -- здесь он был строже и молча выбрасывал круглые предметы. Выдуманные w/d в каталог НЕ
   -- пишем: ось выводить из диаметра нельзя (у бра диаметр — лицевая часть, а не глубина).
   and (p.w_cm is not null or p.dia_cm is not null)
   -- БЕЗ ГЛУБИНЫ НЕ ГЕНЕРИМ (правило владельца 11.10): «если товар не круглый и не квадратный, а
   -- глубину достроить не можем — в меши идти не должно, мы его всё равно не расставим». Меш
   -- стоит денег, а без глубины солвер не посчитает вылет в комнату и предмет не встанет —
   -- значит это оплаченный GPU впустую. Замер на 11.10: под правило попадало 1 960 товаров,
   -- ждущих генерации (~2 200 ₽), из них 1 888 — свет, которому глубину закрывает конвенция
   -- осей того же дня. Исключение — роли с круглым/квадратным пятном: им нода честно берёт
   -- `d = w` (`salad/worker.py:227`), канон списка — `rules/asset-strategies.json`.
   and (p.d_cm is not null or p.dia_cm is not null or p.cat_role in ({lit(square)}))
   -- КАТЕГОРИЯ БЕЗ РАЗМЕРОВ — НЕ В СПРОС (catalog-holes-bank Н1, 23.10): фурнитура mdm под ролями шкафа/стеллажа
   -- (n ≥ 5, ни одного измеренного Ш и В) — меш оплатили бы за рельс и корзину. Правило — `dimless.py`
   and {DL.exclude_sql('p')}
   """


# Обогащение со стилями — последняя часть предиката «требуется меш» (alias обогащения — `e`).
ENRICHED_SQL = "e.enriched_at is not null and e.payload->'model'->'styles' is not null"


def required_where(need: list, square: list) -> str:
    """ВЕСЬ предикат «требуется меш» (каталожная часть + обогащение) — ОДИН источник для пометки (`mark_required`) и для
    ночной проверки `tests_chain.live_mesh_required` (Z1645: своя копия условия в проверке дала 627 ложных тревог 30.12)."""
    return f"{catalog_gates_sql(need, square)}\n   and {ENRICHED_SQL}"


def awaiting_enrichment() -> set:
    """SKU, прошедшие каталожную часть предиката `mesh_required`, но без обогащения со стилями: мешепригодными их сделает
    обогащение — ночная порция берёт сперва товары банков и кандидата (`enrich.py:pool_first`). Только чтение."""
    need, _, square = need_and_square()
    return set(sql(f"""select p.shop_mid||':'||p.external_id from products p
  left join product_enrichment e on e.shop_mid = p.shop_mid and e.external_id = p.external_id
 where {catalog_gates_sql(need, square)}
   and (e.enriched_at is null or e.payload->'model'->'styles' is null)"""))


def mark_required() -> tuple[int, int]:
    """Пометка «нужен ли меш» по канону ролей — одной транзакцией, без построчных вызовов."""
    import asset_strategy as AS
    need, skip, square = need_and_square()
    roles = need + skip
    lit = _lit
    ver = AS.policy_version()
    # СПОСОБ ПОПАДАНИЯ В СЦЕНУ пишем ВСЕМ (владелец 01.09: «ковры и пледы надо пометить
    # в базе, что они идут вклейкой вместо меша») — чтобы это было видно в карточке,
    # а не выводилось каждым потребителем заново.
    by_strategy = {}
    for r in roles:
        by_strategy.setdefault(AS.strategy(r), []).append(r)
    upd = '\n'.join(
        f"update products set asset_strategy = '{st}' where cat_role in ({lit(rs)}) "
        f"and asset_strategy is distinct from '{st}';"
        for st, rs in by_strategy.items())
    sql_stdin('begin;\n' + upd + '\ncommit;')
    # ГЕЙТЫ КАНОНИЧЕСКОГО ПОРЯДКА обязательны (владелец 01.09, дважды): меш нужен только
    # тому, кто в наличии, с фото, ПРОШЁЛ обогащение и стили и имеет габариты. Пометка
    # только по роли завышала число (17 379 против настоящих 12 092).
    # NB: переменная не используется (условия продублированы в SQL ниже) — держим её в
    # согласии с рабочим предикатом, иначе читатель поверит старой формулировке.
    GATES = ("p.in_stock and " + MP.photo_sql('p') + " is not null and coalesce(p.photo_alive, true) and p.h_cm is not null "
             "and (p.w_cm is not null or p.dia_cm is not null) and e.enriched_at is not null "
             "and e.payload->'model'->'styles' is not null")
    JOIN = ("from products p join product_enrichment e "
            "on e.shop_mid = p.shop_mid and e.external_id = p.external_id")
    sql_stdin(f"""begin;
-- сначала снимаем пометку со всех, потом ставим прошедшим цепочку: так снятие товара с
-- продажи или пропавшие габариты сами гасят требование
update products set mesh_required = false, mesh_policy_version = {ver}
 where mesh_required is distinct from false;
update products p set mesh_required = true, mesh_policy_version = {ver}
  from product_enrichment e
 where e.shop_mid = p.shop_mid and e.external_id = p.external_id
   and {required_where(need, square)};
commit;""")
    return len(need), len(skip)


BY_PICK_ENV = 'MESH_BIND_BY_PICK'   # Z205 G1: «1» — у товаров с файлом конвейера (origin konveyer-*) поколение по правилу привязки; по умолчанию выкл.


def by_pick_enabled(env=None) -> bool:
    """Строго «1» (как у остальных выключателей); пусто/иное — прежнее правило «самое новое поколение»."""
    return (os.environ if env is None else env).get(BY_PICK_ENV) == '1'


def pick_generation(cands: list) -> tuple | None:
    """Z205 G1. Поколение товара по ПРАВИЛУ ПРИВЯЗКИ, а не «самое новое по всем конвейерам»: сперва ревизия, которую выберет
    `room_bindings.pick_revision` (текущее фото → годный статус → боевая (Hunyuan) раньше конвейерной `konveyer-*` → старшая версия),
    внутри ревизии — самое новое поколение (время, при равенстве — больший ключ, как у реестра).
    cands — словари {gen, revision_key, status, origin, pipeline, photo_ok, at}; gen — кортеж строки `current_generations`.
    Нет ни одной ревизии с текущим фото — берём все (инвариант `enforce_ready_invariant` сам пометит stale, как раньше). → gen | None."""
    if not cands:
        return None
    import room_bindings as RB
    revs = {}
    for c in cands:
        r = revs.setdefault(c['revision_key'], {'revision_key': c['revision_key'], 'status': c['status'], 'origin': c['origin'],
                                                'pipeline': c['pipeline'], 'photo_ok': c['photo_ok'], 'gens': []})
        r['gens'].append(c)
    allr = list(revs.values())
    rev, _ = RB.pick_revision(allr, lambda r: r['photo_ok'])
    if rev is None:
        rev, _ = RB.pick_revision(allr, lambda r: True)
    return max(rev['gens'], key=lambda c: (c['at'], c['gen'][1]))['gen']


def konveyer_generations() -> dict:
    """{sku: gen} по правилу `pick_generation` — только для товаров, у которых есть ревизия конвейера (origin `konveyer-*`);
    остальные остаются на прежнем правиле (их поведение не меняется)."""
    r = subprocess.run(PSQL[:-1] + ['\x1f', '-c',
                       "select g.sku, g.generation_key, g.job_id, g.generated_at, coalesce(g.owner_verdict,''), g.path, "
                       "       coalesce(r.revision_key, g.sku||'|'||g.source_sha||'|'||g.pipeline_version), coalesce(r.status,''), "
                       "       coalesce(r.origin,''), g.pipeline_version, "
                       "       exists (select 1 from product_photo_current c where c.sku = g.sku and c.source_sha like g.source_sha||'%') "
                       "  from mesh_generations g left join asset_revisions r "
                       "    on r.revision_key = g.sku||'|'||g.source_sha||'|'||g.pipeline_version "
                       " where g.sku in (select sku from asset_revisions where origin like 'konveyer-%')"],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[:300])
    by_sku: dict[str, list] = {}
    for ln in r.stdout.splitlines():
        p = ln.split('\x1f')
        if len(p) == 11 and p[0]:
            by_sku.setdefault(p[0], []).append({'gen': tuple(p[:6]), 'revision_key': p[6], 'status': p[7], 'origin': p[8],
                                                'pipeline': p[9], 'photo_ok': p[10] in ('t', 'true'), 'at': p[3]})
    return {sku: g for sku, c in by_sku.items() if (g := pick_generation(c))}


def current_generations() -> list[tuple[str, str, str, str, str]]:
    """(sku, generation_key, job_id, generated_at, owner_verdict) — ТЕКУЩЕЕ поколение каждого
    товара из реестра `mesh_generations` (его заполняет `salad/ingest_registry.py` шагом раньше).
    «Текущее» — то же правило, что у реестра: позднее по времени, при равенстве — большее по ключу."""
    # Разделитель — \x1f, а не «|»: ключ поколения сам состоит из «|».
    r = subprocess.run(PSQL[:-1] + ['\x1f', '-c',
                       "select sku, generation_key, job_id, generated_at, coalesce(owner_verdict,''), path "
                       "from (select distinct on (sku) sku, generation_key, job_id, generated_at, owner_verdict, path "
                       "        from mesh_generations order by sku, generated_at desc, generation_key desc) t"],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[:300])
    out = []
    for ln in r.stdout.splitlines():
        parts = ln.split('\x1f')
        if len(parts) == 6 and parts[0]:
            out.append(tuple(parts))
    if by_pick_enabled():                  # Z205 G1: файл конвейера не перебивает боевую модель только потому, что новее
        pick = konveyer_generations()
        out = [pick.get(row[0], row) for row in out]
    return out


def bind_ready() -> tuple[int, int]:
    """Привязка ТЕКУЩЕГО поколения к карточке товара; отвергнутое владельцем — явная отвязка.

    Раньше бралась «самая свежая model.glb на диске» без оглядки на решение человека, а
    отвязки не было вовсе: отсутствие строки ничего не снимало (разбор Codex 05.09). Теперь
    источник — реестр поколений, и правило одно: текущее поколение отвергнуто → товар БЕЗ меша
    (`mesh_status='rejected'`, ссылка пуста) до следующего перегона. Старые попытки НЕ
    воскрешаются — от них система уже отказалась (приёмка завернула, был перегон).
    Возвращает (привязано, отвязано)."""
    rows = current_generations()
    if not rows:
        print('реестр поколений пуст — привязку не трогаю (сначала ingest_registry.py)', flush=True)
        return 0, 0
    # ССЫЛКА НА МЕШ — ДОЛГОВЕЧНАЯ (владелец 05.09: «в каждый товар ссылку на меш, чтобы не
    # потеряли»): путь к файлу поколения на DEV, а не URL галереи, которую перестали публиковать
    # (в `/test/mesh-pilot10/` лежали 332 модели из 1490 — у большинства ссылка была мёртвой).
    # Плюс `mesh_generation_key` — ключ в реестре `mesh_generations`, по нему путь найдётся всегда.
    vals = ','.join(
        "(" + ','.join(("'" + str(x).replace("'", "''") + "'") for x in
                       (sku, f'file://{path}/model.glb', at, f'{sku}|{job}', gk))
        + f", {'true' if verdict else 'false'})"
        for sku, gk, job, at, verdict, path in rows)
    out = sql_stdin(f"""begin;
create temp table _bind(sku text, uri text, at timestamptz, rk text, gk text, rejected boolean) on commit drop;
insert into _bind values {vals};
-- ТОЛЬКО роли, которым меш положен по канону (`asset_strategy` ставит mark_required шагом раньше):
-- пилотные меши ковров (30.08) привязывались к карточкам, хотя ковёр идёт вклейкой (владелец 05.09)
update products p set mesh_uri = b.uri, mesh_at = b.at, mesh_revision_key = b.rk,
                      mesh_generation_key = b.gk, mesh_status = 'ready'
  from _bind b
 where p.shop_mid || ':' || p.external_id = b.sku and not b.rejected
   and p.asset_strategy = 'hunyuan3d'
   and (p.mesh_uri is distinct from b.uri or p.mesh_at is distinct from b.at
        or p.mesh_generation_key is distinct from b.gk);
select 'bound '||count(*) from _bind b join products p on p.shop_mid || ':' || p.external_id = b.sku
 where not b.rejected and p.asset_strategy = 'hunyuan3d';
update products p set mesh_uri = null, mesh_at = null, mesh_revision_key = null,
                      mesh_generation_key = null, mesh_status = null
 where p.asset_strategy is distinct from 'hunyuan3d' and p.mesh_uri is not null;
select 'unbound_nonmesh '||count(*) from products where asset_strategy is distinct from 'hunyuan3d' and mesh_uri is not null;
update products p set mesh_uri = null, mesh_at = null, mesh_revision_key = null,
                      mesh_generation_key = null, mesh_status = 'rejected'
  from _bind b
 where p.shop_mid || ':' || p.external_id = b.sku and b.rejected
   and (p.mesh_uri is not null or p.mesh_status is distinct from 'rejected');
select 'unbound '||count(*) from _bind where rejected;
commit;""")
    nums = {x.split()[0]: int(x.split()[1]) for x in out if x.startswith(('bound ', 'unbound ', 'unbound_nonmesh '))}
    return nums.get('bound', 0), nums.get('unbound', 0)


def enforce_ready_invariant() -> tuple[int, int]:
    """Инвариант (Codex 03.09, план catalog-load-hardening П2): `mesh_status='ready'` допустим ТОЛЬКО
    когда у товара есть не-legacy ревизия (accepted|generated) по ТЕКУЩЕМУ фото — хеш фото в ключе
    ревизии (16 знаков) совпадает с `product_photo_current.source_sha`. Иначе — `stale`: модель есть,
    но сделана по старой картинке (или фото ещё не захешировано). Раньше `bind_ready()` ставил ready
    по «самому свежему model.glb на диске», и `mesh_ready()` с `products.mesh_status` спорили.
    Z4615: условие «ревизия годна для текущего фото» — одно место `mesh_ready.photo_match_sql` (рубильник `mesh-ready.json:photo_same_verdict.on`, выкл — текст как был).
    → (стало stale, вернулось в ready)."""
    out = sql(ready_invariant_sql())
    nums = [int(x.split()[1]) for x in out if x.startswith(('stale ', 'ready '))]
    return (nums + [0, 0])[:2]


_INV_SQL = """begin;
create temp table _inv on commit drop as
select p.shop_mid, p.external_id,
       exists (select 1 from asset_revisions r
                 join product_photo_current c on c.sku = r.sku
                where r.sku = p.shop_mid||':'||p.external_id
                  and r.status in ('accepted','generated') and r.origin <> 'legacy-local'
                  and @ФОТО_ТО_ЖЕ@) as ok
  from products p where p.mesh_uri is not null
   and coalesce(p.mesh_family_rep, p.shop_mid||':'||p.external_id) = p.shop_mid||':'||p.external_id;
update products p set mesh_status = 'stale' from _inv i
 where p.shop_mid = i.shop_mid and p.external_id = i.external_id and not i.ok and p.mesh_status = 'ready';
select 'stale '||count(*) from _inv where not ok;
-- КАРАНТИН (conv-04, ADR-0276): ревизия выведена по осям — честная метка вместо «stale» (фото тут ни при чём)
update products p set mesh_status = 'quarantine' from _inv i
 where p.shop_mid = i.shop_mid and p.external_id = i.external_id and not i.ok and p.mesh_status in ('stale','ready')
   and exists (select 1 from asset_revisions r where r.sku = p.shop_mid||':'||p.external_id and r.status = 'quarantine');
update products p set mesh_status = 'ready' from _inv i
 where p.shop_mid = i.shop_mid and p.external_id = i.external_id and i.ok and p.mesh_status is distinct from 'ready';
select 'ready '||count(*) from _inv where ok;
commit;"""


def ready_invariant_sql(same: bool | None = None) -> str:
    """Текст SQL инварианта `mesh_status='ready'` (Z4615): условие «ревизия годна для текущего фото» берётся из `mesh_ready.photo_match_sql`;
    рубильник ВЫКЛ (или `same=False`) — текст побайтно прежний (тест golden). `same=None` — по рубильнику."""
    from mesh_ready import photo_match_sql  # noqa: PLC0415 — лениво: mesh_ready тянет mesh_queue (свой db), а mesh_bind живёт со своим sql
    return _INV_SQL.replace('@ФОТО_ТО_ЖЕ@', photo_match_sql("c.source_sha like split_part(r.revision_key,'|',2)||'%'", 'c.source_sha', same))


def report() -> None:
    r = sql("""select
      count(*) filter (where mesh_required) as нужен,
      count(*) filter (where mesh_required and mesh_status='ready') as готов,
      count(*) filter (where mesh_required and coalesce(mesh_status,'none')='none') as ждут,
      count(*) filter (where mesh_required is false) as не_нужен
      from products where in_stock""")
    need, ready, wait, no = (r[0].split('|') + ['0'] * 4)[:4]
    print(f'требуется меш ....... {need}')
    print(f'  готов (есть ссылка) {ready}')
    print(f'  ждут генерации .... {wait}')
    print(f'меш не требуется .... {no}')
    ex = sql("""select mesh_uri, to_char(mesh_at,'YYYY-MM-DD HH24:MI')
                from products where mesh_status='ready' order by mesh_at desc limit 2""")
    for e in ex:
        u, a = e.rsplit('|', 1)
        print(f'  пример: {a}  {u}')


def propagate_family() -> int:
    """Варианты семейства получают меш представителя целиком: ссылка, дата, поколение, статус
    (ready/stale/rejected/null — как у него). Один меш на модель (владелец 05.09, `mesh_family.py`);
    у варианта с собственным старым мешом тот остаётся в реестре историей, но не в карточке."""
    out = sql_stdin("""begin;
update products v set mesh_uri = r.mesh_uri, mesh_at = r.mesh_at, mesh_revision_key = r.mesh_revision_key,
                      mesh_generation_key = r.mesh_generation_key, mesh_status = r.mesh_status
  from products r
 where v.mesh_family_rep is not null and v.mesh_family_rep <> v.shop_mid||':'||v.external_id
   and r.shop_mid||':'||r.external_id = v.mesh_family_rep
   and (v.mesh_uri is distinct from r.mesh_uri or v.mesh_status is distinct from r.mesh_status
        or v.mesh_generation_key is distinct from r.mesh_generation_key or v.mesh_at is distinct from r.mesh_at);
select 'variants '||count(*) from products v join products r on r.shop_mid||':'||r.external_id = v.mesh_family_rep
 where v.mesh_family_rep <> v.shop_mid||':'||v.external_id and r.mesh_uri is not null;
commit;""")
    return next((int(x.split()[1]) for x in out if x.startswith('variants ')), 0)


KNOWN_ARGS = ('--report',)


def main() -> None:
    # НЕИЗВЕСТНЫЙ КЛЮЧ — ОТКАЗ ДО БАЗЫ (T-20261023-10): `mesh_bind.py --selftest` (самопроверки здесь нет) молча шёл полной
    # привязкой по рабочей базе, как запуск без ключей. Опечатка в ключе не должна писать в базу.
    bad = [a for a in sys.argv[1:] if a not in KNOWN_ARGS]
    if bad:
        print(f'ERROR:mesh_bind: неизвестный ключ {" ".join(bad)} — базу не трогаю. Ключи: без ключей — пометка и привязка, '
              f'{", ".join(KNOWN_ARGS)} — только показать состояние', file=sys.stderr)
        sys.exit(2)
    if '--report' not in sys.argv:
        n_need, n_skip = mark_required()
        n_bind, n_unbind = bind_ready()
        n_stale, n_ready = enforce_ready_invariant()
        n_var = propagate_family()
        print(f'пометка по канону: ролей требующих меша {n_need}, не требующих {n_skip}')
        print(f'привязано моделей: {n_bind}, отвязано по отказу владельца: {n_unbind}; '
              f'инвариант «ready = ревизия по текущему фото»: ready {n_ready}, stale {n_stale}; '
              f'вариантов с мешом представителя: {n_var}')
    report()


if __name__ == '__main__':
    main()
