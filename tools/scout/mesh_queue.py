#!/usr/bin/env python3
"""Автоочередь мешей: «что отдавать на генерацию» считается само (ADR-0131).

Методика отбора зафиксирована владельцем 28.08: роли слотов сетов × ворота пригодности
подбора (in_stock + живое фото + enrichment quality ≥ 0.65). Спрос (demand) шире, чем
«кто стоит в сетах», иначе жёсткое правило «сеты только с мешами» голодает — новые
кандидаты замены никогда не получат меш:
  1) товары, СТОЯЩИЕ в сетах (sets3.json) — приоритет 1;
  2) top-K кандидатов каждой корзины candidates-index (после ВСЕХ немешевых ворот
     compose2: конверт, подтип, качество) — приоритет 2;
  3) резерв направленных ролей из БД по тем же воротам — приоритет 3.

Истина состояния — dev-Postgres (control plane, Codex q25), а не файл: файл очереди —
только ЭКСПОРТ батча в формате заданий mesh_pilot (совместим с salad/submit.py).
Идентичность входа — SHA-256 БАЙТОВ фото (source ingest), не URL и не phash: URL живёт
дольше содержимого и наоборот (TOCTOU). Байты не храним (диск DEV-VM мал) — воркер Salad
скачивает сам и сверяет хеш; разошёлся → вход устарел, задание не выполняется.

  ~/venvs/scout/bin/python mesh_queue.py --run              # пересчёт demand + ingest + постановка
  ~/venvs/scout/bin/python mesh_queue.py --export batch.json  # экспорт queued-заданий
  ~/venvs/scout/bin/python mesh_queue.py --report           # состояние конвейера
  ~/venvs/scout/bin/python mesh_queue.py --jobs-vne-sprosa  # сухой счёт: сколько заданий queued вне спроса снимет правило (Z496)
Повторный --run без изменений каталога обязан дать 0 новых заданий (гейт плана).
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import photo_hash as PH  # noqa: E402 — хеш фото считает только он (план mesh-14)
import pool_gate as PG  # noqa: E402 — граница качества 0.65 включительно (план mesh-14)
import catalog_rules as CR  # noqa: E402 — ЕДИНОЕ условие «живой товар» (Z4591)
import mesh_photo as MP  # noqa: E402 — ЕДИНОЕ правило выбора фото меша: HD, иначе превью (ADR-0452)
import mesh_card_dims as MD  # noqa: E402 — ЕДИНОЕ правило «размеры задания = размеры карточки» (Z188)

HERE = os.path.dirname(os.path.abspath(__file__))
SETS = os.path.join(HERE, 'sets3.json')
CAND = os.path.join(HERE, 'candidates-index.json')
SCENE_DIR = os.environ.get('SCENE_DIR', os.path.expanduser('~/scout-scenes'))

# Имя базы — из окружения: `--dbtest` модулей учёта мешей гоняет те же функции на одноразовой
# базе внутри того же контейнера (план mesh-owner-audit); по умолчанию — боевая дев-база.
PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab',
        '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'),
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']

# ИСКЛЮЧЕНИЯ БЕРУТСЯ ИЗ КАНОНА, а не из локального списка (владелец 01.09; разбор Codex):
# свой MESH_EXCLUDE был третьей истиной и расходился с `rules/asset-strategies.json`.
def _mesh_needed(role: str | None) -> bool:
    try:
        import asset_strategy as _AS
        return not _AS.is_no_3d(role) and _AS.strategy(role) == 'hunyuan3d'      # ковёр/картина — «никогда не 3D» (`no_3d_roles`), до стратегии
    except Exception:  # noqa: BLE001 — канон недоступен: не выдумываем, считаем что нужен
        return True
# НАПРАВЛЕННЫЕ РОЛИ (фронт обязателен, ADR-0131) — ИЗ ДАННЫХ, не списком в коде (T-20261106-78): карта `front` канона
# `rules/asset-strategies.json` + роли всех профилей комнат `rules/profiles/*.json`. Прежний литерал не знал прихожей —
# обувницам и вешалкам ставилась «symmetric_by_role» без проверки (как спальне до T-36/2). Роль комнаты без записи в
# `front` — направленная. Резерв спроса (`demand_reserve`) — отдельный список `reserve_roles` того же файла: новая
# направленная роль платный спрос сама не заводит.
def _room_roles() -> set:
    try:
        import room_profile as _RP
        return {r for t in _RP.types() for r in (_RP.raw(t).get('roles') or {})}
    except Exception as e:  # noqa: BLE001 — профили не прочитались: остаётся карта `front` (роль без записи — directed)
        print(f'[mesh_queue] роли профилей не прочитаны ({type(e).__name__}) — направленность только по карте front',
              file=sys.stderr, flush=True)
        return set()


def _directed_from_data() -> set:
    import asset_strategy as _AS
    return _AS.directed_roles(_room_roles())


def _reserve_from_data() -> set:
    import asset_strategy as _AS
    return _AS.reserve_roles()


DIRECTED = _directed_from_data()
RESERVE_ROLES = _reserve_from_data()
TOP_K_PER_BUCKET = int(os.environ.get('MESH_TOPK', '5'))
RESERVE_PER_ROLE = int(os.environ.get('MESH_RESERVE', '30'))
INGEST_MAX = int(os.environ.get('MESH_INGEST_MAX', '200'))   # скачиваний фото за прогон
PIPELINE_VERSION = os.environ.get('PIPELINE_VERSION', 'v1')
# Z203 ч.10 (Z212 п.2, ❓Z212-1): принятая человеком ревизия к1 ТЕКУЩЕГО фото гасит спрос на Hunyuan (новое задание не ставится, queued не выдаётся).
# По умолчанию ВЫКЛ. (как до ч.10: «Hunyuan главнее, пока к1 не принят владельцем» — принятие = статус accepted у ревизии с origin `konveyer-*`).
K1_HOLD = 'k1_prinyat'


def k1_blocks_hunyuan() -> bool:
    return os.environ.get('MESH_K1_BLOCKS_HUNYUAN', '') == '1'


# Z496 (Z494 ❓7): задание `queued` у товара, который выпал из спроса (`mesh_demand.status` ≠ wanted), больше никому не нужно, но строка живёт
# вечно (в базе таких 808, старейшее с 29.08) и считается «в очереди». Включено (`rules/mesh-jobs-vne-sprosa.json`) — такое задание, которое
# ещё не отправляли (попыток 0, пакета нет), помечается `superseded`; вернулся в спрос — `mesh_scheduler` ставит его снова (см. on conflict там).
# ВЫКЛ по умолчанию: как раньше, строки не трогаются. Платных вызовов нет, в базе меняется только статус задания.
JOBS_VNE_SPROSA_RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'mesh-jobs-vne-sprosa.json')
JOBS_VNE_SPROSA_WHERE = ("j.status = 'queued' and j.attempts = 0 and j.batch_id is null "
                         "and not exists (select 1 from mesh_demand d where d.sku = j.sku and d.status = 'wanted')")


def jobs_vne_sprosa_on(cfg: dict | None = None) -> bool:
    """Рубильник: файл правила `enabled: true`; `MESH_JOBS_VNE_SPROSA=0` гасит и включённый. Нет файла / битый JSON — ВЫКЛ."""
    if os.environ.get('MESH_JOBS_VNE_SPROSA') == '0':
        return False
    if cfg is None:
        try:
            cfg = json.load(open(JOBS_VNE_SPROSA_RULES, encoding='utf-8'))
        except (OSError, ValueError):
            return False
    return isinstance(cfg, dict) and cfg.get('enabled') is True


def snyat_zadaniya_vne_sprosa() -> int:
    """Пометить `superseded` не отправленные задания `queued` у товаров вне спроса; вернуть, сколько снято. Выключено — 0 и в базу не ходит."""
    if not jobs_vne_sprosa_on():
        return 0
    rows = db(f"update mesh_jobs j set status = 'superseded', updated = now() where {JOBS_VNE_SPROSA_WHERE} returning j.job_key")
    return len([r for r in rows if r and r[0]])


def jobs_vne_sprosa_count() -> None:
    """Сухой счёт (только select): сколько заданий снимет правило, по магазинам и самое старое."""
    rows = db(f"select split_part(j.sku, ':', 1), count(*), min(j.created)::date from mesh_jobs j where {JOBS_VNE_SPROSA_WHERE} group by 1 order by 2 desc")
    print(f'[mesh_queue] снимется заданий вне спроса: {sum(int(r[1]) for r in rows if len(r) >= 3)} '
          f'(рубильник {"ВКЛ" if jobs_vne_sprosa_on() else "ВЫКЛ"}); по магазинам: '
          + (', '.join(f'{r[0]} {r[1]} (с {r[2]})' for r in rows if len(r) >= 3) or '—'), flush=True)


def k1_accepted_sql(skus_sql: str) -> str:
    """SELECT sku: у товара есть ПРИНЯТАЯ ревизия конвейера к1 (origin `konveyer-%`, status accepted) ТЕКУЩЕГО фото — хеш фото в ключе ревизии
    (16 знаков) — префикс текущего `product_photo_current.source_sha`. Только чтение."""
    return ("select distinct r.sku from asset_revisions r join product_photo_current c on c.sku = r.sku "
            f"where r.sku in ({skus_sql}) and r.status = 'accepted' and r.origin like 'konveyer-%' "
            "and coalesce(c.source_sha,'') <> '' and c.source_sha like split_part(r.revision_key,'|',2) || '%'")
# Версия цепочки вырезки — держим рядом, чтобы спрос не читал чужие вердикты (критика Codex 29.08)
try:
    sys.path.insert(0, os.path.join(HERE, 'salad'))
    from preprocess import ASSESSOR_VERSION           # noqa: E402
except Exception:                                     # noqa: BLE001 — вне образа зависимостей нет
    ASSESSOR_VERSION = os.environ.get('ASSESSOR_VERSION', 'a1')

SCHEMA = """
create table if not exists mesh_demand (
  sku text primary key,
  role text not null,
  priority int not null,            -- 1 в сете, 2 кандидат слота, 3 резерв
  status text not null default 'wanted',   -- wanted|not_required|superseded
  image_url text,
  source_sha text,                  -- SHA-256 байтов фото; null = ingest ещё не был
  sha_at timestamptz,               -- когда хеш посчитан (для периодической перепроверки)
  dims jsonb,
  name text,
  first_seen timestamptz default now(),
  last_seen timestamptz default now()
);
create table if not exists mesh_jobs (
  job_key text primary key,         -- sku|source_sha|pipeline_version
  sku text not null,
  status text not null default 'queued',   -- queued|submitted|running|retry_wait|failed_terminal|completed
  batch_id text,
  attempts int not null default 0,
  created timestamptz default now(),
  updated timestamptz default now()
);
create table if not exists asset_revisions (
  revision_key text primary key,    -- sku|source_sha|pipeline_version (ключ генерации)
  sku text not null,
  glb_sha text,
  status text not null default 'generated',  -- generated|acceptance_pending|accepted|rejected|superseded
  origin text,                      -- salad|legacy-local
  manifest jsonb,
  created timestamptz default now(),
  updated timestamptz default now()
);
create table if not exists orientation_state (
  revision_key text primary key,
  sku text not null,
  status text not null default 'pending',
  -- not_required|pending|auto_resolved|vlm_pending|review_pending|human_resolved
  resolution jsonb,                 -- raw_to_canonical quaternion + версии + evidence
  updated timestamptz default now()
);
create table if not exists product_photo_current (
  sku text primary key,
  image_url text,
  source_sha text,
  observed_at timestamptz default now()
);
-- Измерения фото кэшируются по БАЙТАМ, а не по SKU: одна и та же картинка может стоять у
-- нескольких товаров, а у неизменных байтов срока годности нет. Версия оценщика в ключе —
-- смена алгоритма не переписывает историю, а заводит новый замер рядом.
create table if not exists photo_assessment (
  source_sha text not null,
  assessor_version text not null,
  metrics jsonb,                    -- ВСЕ измерения, не только вердикт: пороги ещё калибруются
  verdict text,                     -- ok|collage|tiny_object|bad_cutout|unknown
  created timestamptz default now(),
  primary key (source_sha, assessor_version)
);
-- Догоняющие правки: таблицы создаются через `if not exists`, поэтому новые колонки на живой
-- базе появляются только так. Каждая строка идемпотентна — блок гоняется каждым запуском.
alter table mesh_demand add column if not exists sha_at timestamptz;
"""


def db(sql: str, quiet: bool = True) -> list[list[str]]:
    r = subprocess.run(PSQL, capture_output=True, text=True, input=sql)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:400])
    return [ln.split('\x1f') for ln in r.stdout.strip().split('\n') if ln]


def q(s: str | None) -> str:
    return "'" + str(s or '').replace("'", "''") + "'"


def base_role(slot: str) -> str:
    """Слот «кресло 3» → роль «кресло»; «стол обеденный» НЕ резать (грабля q25)."""
    parts = slot.split(' ')
    return slot if not parts[-1].isdigit() else ' '.join(parts[:-1])


def directed(role: str, name: str, subtype: str | None) -> bool:
    """Направлен ли предмет — одно правило с ориентацией (`asset_strategy.is_directed`: банкетка/пуф — по спинке, q25)."""
    if role in DIRECTED:
        return True
    import asset_strategy as _AS
    return _AS.is_directed(role, name, subtype or '')


# ---------------------------------------------------------------- источники спроса

def demand_from_sets() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for s in json.load(open(SETS)):
        for slot, it in (s.get('items') or {}).items():
            role = base_role(slot)
            if not it or not _mesh_needed(role):
                continue
            sku = f"{it.get('mid')}:{it.get('eid')}"
            if ':' not in sku or sku.startswith('None'):
                continue
            out.setdefault(sku, {
                'role': role, 'priority': 1, 'image_url': it.get('img'),
                'name': it.get('name'),
                'dims': {'w': it.get('w'), 'd': it.get('d'), 'h': it.get('h'),
                         'dia': it.get('dia')}})
    return out


def demand_from_candidates() -> dict[str, dict]:
    """top-K каждой корзины индекса кандидатов: это уже «после немешевых ворот»."""
    ci = json.load(open(CAND))
    items, out = ci.get('items', {}), {}
    for bucket, skus in (ci.get('index') or {}).items():
        role = bucket.split('|')[0]
        if not _mesh_needed(role):
            continue
        for sku in skus[:TOP_K_PER_BUCKET]:
            it = items.get(sku)
            if not it or not it.get('img'):
                continue
            out.setdefault(sku, {
                'role': role, 'priority': 2, 'image_url': it['img'], 'name': it.get('name'),
                'dims': {'w': it.get('w'), 'd': it.get('d'), 'h': it.get('h'),
                         'dia': it.get('dia')}})
    return out


def demand_reserve() -> dict[str, dict]:
    """Резерв ролей `reserve_roles` (только направленные) прямо из БД — ворота методики (ADR-0131)."""
    roles = ','.join(q(r) for r in sorted(RESERVE_ROLES & DIRECTED)) or "''"
    rows = db(f"""
      select p.shop_mid||':'||p.external_id, p.cat_role, {MP.photo_sql('p')},
             regexp_replace(coalesce(p.name,''), E'[\\n\\r\\x1f]', ' ', 'g')
        from products p
        join product_enrichment e using (shop_mid, external_id)
       where p.cat_role in ({roles}) and {CR.alive_sql()} and {MP.photo_sql('p')} is not null
         and e.status='active' and e.payload is not null and {PG.quality_ok('e.quality')}
       order by p.cat_role, e.quality desc, p.shop_mid, p.external_id
    """)
    out, per_role = {}, {}
    for row in rows:
        if len(row) != 4:
            continue                  # имя с переводом строки порвало строку вывода psql
        sku, role, img, name = row
        if per_role.get(role, 0) >= RESERVE_PER_ROLE:
            continue
        per_role[role] = per_role.get(role, 0) + 1
        out[sku] = {'role': role, 'priority': 3, 'image_url': img, 'name': name, 'dims': None}
    return out


def demand_from_cut_pool() -> dict[str, dict]:
    """Товары, ПРОШЕДШИЕ ОТБОР И ОБРЕЗКУ, — основной источник спроса (порядок владельца 29.08).

    Прежде спрос считался от готовых сетов, и получалась петля: сеты ждут меши, а меши
    считаются от сетов. Правильный порядок другой и петли не имеет:
        отбор → обрезка фото → очередь мешей → (меши) → сборка сетов по стилям.
    То есть на меши встаёт всё, что мы уже признали годным и чью маску посчитали. Кто из
    очереди реально пойдёт в генерацию — решает отдельный джоб по приоритету и бюджету.

    Мягкий декор сюда не попадает: плед и штора рисуются плоско по фото, меш им ничего не
    добавит. Вырезка им при этом нужна — она делается на шаге раньше.
    """
    # Исключения — ТОЛЬКО из канона `rules/asset-strategies.json` (владелец 01.09: свет и
    # вазы входят в сеты, им меши нужны; прежде их держали в cutout два локальных списка).
    ex_roles = set()
    for r in db("select distinct coalesce(cat_role,'') from products where cat_role is not null"):
        role = r[0] if isinstance(r, (list, tuple)) else r
        if role and not _mesh_needed(role):
            ex_roles.add(role)
    ex = ','.join(q(r) for r in sorted(ex_roles)) or "''"
    rows = db(
        "select c.sku, p.cat_role, coalesce(" + MP.photo_sql('p') + ", c.image_url), c.source_sha, "
        "       regexp_replace(coalesce(p.name,''), E'[\n\r\x1f]', ' ', 'g') "
        "  from product_photo_current c "
        "  join products p on p.shop_mid||':'||p.external_id = c.sku "
        "  join photo_assessment a on a.source_sha = c.source_sha "
        # Версия оценщика ОБЯЗАТЕЛЬНА в ключе: без неё сюда попадают вердикты, вынесенные
        # прежней цепочкой вырезки, и мы отправляем на меш то, что сегодня забраковали бы.
        f"   and a.assessor_version = {q(ASSESSOR_VERSION)} "
        f" where a.verdict = 'ok' and p.cat_role not in ({ex}) "
        f"   and {CR.alive_sql()}")
    out = {}
    for r in rows:
        if len(r) != 5:
            continue
        sku, role, img, sha, name = r
        out[sku] = {'role': role, 'priority': 2, 'image_url': img, 'name': name, 'dims': None}
    return out


def demand_from_reserve_deficit() -> dict[str, dict]:
    """Запасные ОПУБЛИКОВАННЫХ слотов, которым не хватает меша до норматива резерва.

    Это точнее, чем top-K корзин: `alternates` уже прошли те же ворота, что и основной товар
    слота, то есть их совместимость доказана сборкой. Приоритет 2 — сразу после товаров,
    стоящих в сетах: пока у слота нет годной подмены, автозамена по нему невозможна.
    """
    try:
        import reserve
        need = set(reserve.deficit())
    except Exception as e:  # noqa: BLE001 — резерв не должен ронять расчёт спроса
        print(f'резерв не посчитан: {type(e).__name__}: {str(e)[:80]}')
        return {}
    # В `alternates` компоновщик кладёт только опознание и скоринг (mid/eid/name/price/score) —
    # ссылки на фото там нет. Берём её из индекса кандидатов, а чего нет и там — из БД.
    try:
        cand_items = json.load(open(CAND)).get('items', {})
    except Exception:  # noqa: BLE001
        cand_items = {}
    out, no_img = {}, []
    for s in json.load(open(SETS)):
        for slot, alts in (s.get('alternates') or {}).items():
            role = base_role(slot)
            if not _mesh_needed(role):
                continue
            for a in alts:
                sku = f"{a.get('mid')}:{a.get('eid')}"
                if sku not in need or sku in out:
                    continue
                img = (cand_items.get(sku) or {}).get('img')
                out[sku] = {'role': role, 'priority': 2, 'image_url': img,
                            'name': a.get('name'), 'dims': None}
                if not img:
                    no_img.append(sku)
    if no_img:
        rows = db("select p.shop_mid||':'||p.external_id, " + MP.photo_sql('p') + " from products p "
                  "where p.shop_mid||':'||p.external_id in ("
                  + ','.join(q(x) for x in no_img) + ") and " + MP.photo_sql('p') + " is not null")
        for r in rows:
            if len(r) == 2 and r[0] in out:
                out[r[0]]['image_url'] = r[1]
    return {k: v for k, v in out.items() if v['image_url']}


# ---------------------------------------------------------------- ingest и постановка

SHA_MAX_AGE_DAYS = int(os.environ.get('MESH_SHA_MAX_AGE_DAYS', '30'))


def ingest(limit: int) -> int:
    """Хеш фото для demand-строк без него — СЧИТАЕТ `photo_hash` (единственный писатель `product_photo_current`,
    план mesh-14), здесь только копия. Раньше хеш считался тут же по фидовому адресу, а `product_photo_current` — по HD:
    у одного товара жили два sha, и готовый меш не узнавал своё фото.

    Перехешируем не только новые строки, но и те, чей хеш старше `SHA_MAX_AGE_DAYS`: магазин
    может подменить картинку под ТЕМ ЖЕ адресом, и тогда смену не поймать ни по URL, ни по
    расписанию фида. Без этого меш от старого фото молча числится свежим.
    """
    rows = db("select sku from mesh_demand "
              "where status='wanted' and image_url is not null "
              "  and (source_sha is null "
              f"       or sha_at is null or sha_at < now() - interval '{SHA_MAX_AGE_DAYS} days') "
              f"order by (source_sha is not null), priority, sku limit {limit}")
    n = PH.hash_skus([r[0] for r in rows])['hashed']
    copy_photo_current()
    return n


def copy_photo_current() -> None:
    """ЕДИНАЯ ИСТИНА ФОТО (Codex P1-5): спрос из сетов несёт фидовый url, а хеши считаются по
    HD — без нормализации в задании могли разъехаться url, вердикт и sha (три разных снимка)."""
    db("""update mesh_demand d set image_url = c.image_url, source_sha = c.source_sha,
              sha_at = c.observed_at
         from product_photo_current c where c.sku = d.sku
          and (d.source_sha is distinct from c.source_sha
               or d.image_url is distinct from c.image_url)""")


def reconcile_legacy() -> int:
    """Bootstrap: старые локальные меши → asset_revisions, чтобы дифф «сделано» их видел.
    Канонический кэш по товарам — ~/scout-scenes/meshes/<mid>_<eid>[-generator].manifest.json."""
    import glob
    import re
    n = 0
    for man in glob.glob(os.path.join(SCENE_DIR, 'meshes', '*.manifest.json')):
        base = os.path.basename(man)[:-len('.manifest.json')]
        m = re.match(r'(\d+)_(\d+)(?:-(.+))?$', base)
        if not m:
            continue
        sku, gen = f'{m.group(1)}:{m.group(2)}', m.group(3) or 'trellis'
        try:
            v = json.load(open(man))
        except Exception:  # noqa: BLE001 — битый манифест не валит прогон
            continue
        rk = f'{sku}|legacy|{gen}'
        # Legacy (fal/Trellis) НЕ закрывает спрос: владелец 28.08 — генерация только
        # Hunyuan 2.1 на Salad. Ревизия фиксируется для истории как superseded.
        st = 'superseded'
        _ = v.get('status')
        db(f"""insert into asset_revisions (revision_key, sku, glb_sha, status, origin, manifest)
               values ({q(rk)}, {q(sku)}, {q(v.get('glb_sha'))}, {q(st)}, 'legacy-local',
                       {q(json.dumps(v, ensure_ascii=False))}::jsonb)
               on conflict (revision_key) do nothing""")
        n += 1
    return n


def passport_observe(items: dict) -> None:
    """Гейт паспорта типа в `observe` (план mesh-type-passports-01, фаза 1) на платных входах очереди: SKU→роль → счётчик «заблокировал бы», РЕШЕНИЕ ИГНОРИРУЕТСЯ.
    Спрос, ключи заданий, экспорт и манифест Salad не меняются (полей в манифест не добавляем). Всё в своём try: сбой реестра/таблицы очередь не трогает."""
    try:
        import passport_shadow as PS
        PS.observe_gate(items)      # чтение вердиктов — своим psql с потолком SHADOW_OBSERVE_TIMEOUT_S, не `db` очереди (у него таймаута нет)
    except Exception as e:  # noqa: BLE001
        print(f'WARN:passport_registry: гейт очереди не вызван ({type(e).__name__}) — очередь не меняется', flush=True)


def passport_report() -> None:
    """Строка гейтов паспортов в итог шага (сколько пропущено, «заблокировал бы», роли без паспорта). Не бросает."""
    try:
        import mesh_type_passports as MTP
        print(MTP.report_line(), flush=True)
    except Exception as e:  # noqa: BLE001
        print(f'гейты паспортов: отчёт не собран ({type(e).__name__})', flush=True)


def size_guard() -> int:
    """Сторож размера (ADR-0452): привести хранимые вердикты к порогу `rules/mesh-photo.json` и вернуть, сколько спроса сейчас отсечено
    (`photo_too_small`) — это число идёт в строку итога ночи. Сбой не роняет шаг, но виден в журнале."""
    try:
        import photo_fit as PF
        PF.reverdict()
        r = db("select count(distinct d.sku) from mesh_demand d "
               "join product_photo_current c on c.sku = d.sku "
               "join photo_assessment a on a.source_sha = c.source_sha "
               f"where d.status = 'wanted' and a.assessor_version = {q(ASSESSOR_VERSION)} and a.verdict = {q(MP.STATUS)}")
        return int(r[0][0]) if r else 0
    except Exception as e:  # noqa: BLE001 — счётчик не получен ≠ «ноль»: пишем причину
        print(f'[mesh_queue] ПРЕДУПРЕЖДЕНИЕ: сторож размера не отработал ({type(e).__name__}: {str(e)[:80]})', flush=True)
        return -1


def prefer_hd(want: dict) -> dict:
    """Единое правило фото меша (ADR-0452) для спроса из ВСЕХ источников: сеты и кандидаты несут фидовое превью (`img`, 450 px) —
    заменяем на `image_url_hd` (`MP.pick`: HD, иначе превью). Без этого спрос из сетов шёл бы с превью, а `copy_photo_current` чинил
    бы это лишь задним числом и только там, где уже есть хеш."""
    if not want:
        return want
    lit = ','.join(q(s) for s in want)
    rows = db("select p.shop_mid||':'||p.external_id, coalesce(p.image_url_hd, ''), coalesce(p.image_url, '') "
              f"from products p where p.shop_mid||':'||p.external_id in ({lit})")
    got = {r[0]: MP.pick(r[1], r[2])[0] for r in rows if len(r) == 3}
    for sku, v in want.items():
        url = got.get(sku)
        if url:
            v['image_url'] = url
    return want


def photo_gate(want: dict) -> dict:
    """Фильтр «вырежется ли товар чисто» (`photo_bg.cut_gate`, T-20261208-28). Выключатель — в настройках фильтра (`photo_bg.CUT_RULES`),
    по умолчанию ВЫКЛ: тогда спрос тот же, фото не качаются и OpenCV не импортируется. Включён — «брак» выпадает из спроса (`wanted` → `not_required`; выключили —
    следующий прогон вернёт), готовые меши и каталог не трогаются. Сбой фильтра не роняет шаг и не режет спрос."""
    try:
        import photo_bg as PB
        kept, st = PB.cut_gate(want)
        if not st['enabled']:
            return want
        print(f"[mesh_queue] фильтр фото: проверено {st['checked']}, брак (не берём) {st['rejected']}, "
              f"с обрезкой (берём) {st['crop']}, сомнительных (берём) {st['doubt']}, не проверено из-за сбоя {st['errors']}", flush=True)
        return kept
    except Exception as e:  # noqa: BLE001
        print(f'[mesh_queue] ПРЕДУПРЕЖДЕНИЕ: фильтр фото не отработал ({type(e).__name__}: {str(e)[:80]}) — спрос не меняется', flush=True)
        return want


def enrichment_gate(want: dict) -> dict:
    """Z186: в НОВЫЙ спрос не идёт товар с устаревшим (stale), ещё не сделанным (pending) или отсутствующим обогащением — за 3D по старому описанию
    не платим. Выпавший отсюда уходит в not_required (как и прочие выпавшие), а когда обогащение станет current — вернётся в `wanted` сам;
    готовые меши и ревизии не трогаем. Не смогли спросить базу — спрос не меняем, строка в лог (как у `photo_gate`)."""
    if not want:
        return want
    try:
        lst = ','.join(q(s) for s in want)
        cur = {r[0] for r in db("select e.shop_mid||':'||e.external_id from product_enrichment e "
                                f"where {PG.enrichment_current()} and e.shop_mid||':'||e.external_id in ({lst})") if r}
    except Exception as e:  # noqa: BLE001 — сбой запроса не должен обнулить спрос; без фильтра хуже не стало, чем было
        print(f'[mesh_queue] ПРЕДУПРЕЖДЕНИЕ: фильтр обогащения не отработал ({type(e).__name__}: {str(e)[:80]}) — спрос не меняется', flush=True)
        return want
    keep, held = PG.current_skus(want, cur)
    if held:
        print(f'[mesh_queue] обогащение не актуально (stale/pending/нет) — в новый спрос не идут: {len(held)} (примеры: {sorted(held)[:5]})', flush=True)
    return keep


def photo_hold(items: dict, chunk: int = 400) -> dict:
    """Z191 п.2: {sku: хеш фото в ключе} → {sku: причина} для тех, кого в НОВУЮ генерацию пускать нельзя (`pool_gate.photo_hold_reason`).
    Только чтение. БЕЗ «сбой → пускаем»: упал запрос — исключение, задания не ставятся и не выдаются (деньги важнее простоя)."""
    if not items:
        return {}
    min_frame = MP.load_rules().get('min_cut_side_px')
    import photo_same as PSM          # Z450: байты ≠ ещё не «фото сменилось» — спрашиваем «та же картинка?» по хешам кэша (нет хеша → как раньше, держим)
    cache = PSM.load_cache()
    same_pic = lambda a, b: PSM.same_by_sha(cache, a, b)   # noqa: E731
    held, skus = {}, sorted(items)
    for i in range(0, len(skus), chunk):
        part = skus[i:i + chunk]
        lst = ','.join(q(s) for s in part)
        got = {}
        for r in db("select d.sku, coalesce(c.source_sha,''), (a.source_sha is not null)::int, coalesce(a.verdict,''), "
                    "coalesce(a.metrics->'photo'->'frame_wh'->>0,''), coalesce(a.metrics->'photo'->'frame_wh'->>1,''), coalesce(d.source_sha,'') "
                    "from mesh_demand d left join product_photo_current c on c.sku = d.sku "
                    "left join photo_assessment a on a.source_sha = c.source_sha and a.assessor_version = "
                    + q(ASSESSOR_VERSION) + f" where d.sku in ({lst})"):
            if len(r) == 7:
                got[r[0]] = r
        for s in part:
            r = got.get(s)
            key = items[s] if items[s] is not None else (r[6] if r else '')    # None — хеш из спроса (планировщик), строка — хеш из ключа задания (выдача)
            why = PG.photo_hold_reason(key, r[1] if r else '', bool(r and r[2] == '1'), r[3] if r else '', (r[4], r[5]) if r else None, min_frame, same_pic)
            if why:
                held[s] = why
        if k1_blocks_hunyuan():       # Z203 ч.10: сбой запроса — исключение (как у ворот фото): деньги важнее простоя
            for r in db(k1_accepted_sql(lst)):
                if r and r[0] in part and r[0] not in held:
                    held[r[0]] = K1_HOLD
    return held


def photo_hold_say(held: dict, total: int, who: str) -> None:
    """Причина блока — кодом в лог: строка на товар + итог по причинам; «ждёт маску» — отдельной строкой."""
    for s in sorted(held)[:50]:
        print(f'[photo-vorota] {who}: {s} не идёт в генерацию — {held[s]}', flush=True)
    if len(held) > 50:
        print(f'[photo-vorota] {who}: … и ещё {len(held) - 50} (строки по каждому — в `--photo-sukho`)', flush=True)
    if held:
        by = {}
        for w in held.values():
            by[w] = by.get(w, 0) + 1
        wait = sum(v for k, v in by.items() if k in PG.PHOTO_WAIT_MASK)
        print(f'[photo-vorota] {who}: задержано {len(held)} из {total} — ' + ', '.join(f'{k} {v}' for k, v in sorted(by.items(), key=lambda x: (-x[1], x[0])))
              + f'; ждёт маску {wait} (маски не считаем, платного нет)', flush=True)


def run() -> None:
    db(SCHEMA)
    # Приоритет 1 — то, что уже стоит в комплектах: их видно на витрине сегодня.
    want = demand_from_sets()
    # Дефицит резерва идёт ПЕРЕД общим пулом: пока у занятого слота нет годной подмены,
    # автозамена по нему невозможна — а это ровно то, ради чего резерв и заводится.
    for sku, v in demand_from_reserve_deficit().items():
        want.setdefault(sku, v)
    # Основной источник — прошедшие отбор и обрезку. Именно он делает порядок «отбор →
    # обрезка → меши → сеты» настоящим, а не декларативным.
    for sku, v in demand_from_cut_pool().items():
        want.setdefault(sku, v)
    # Хвосты прежних источников: пока обрезка не догнала весь пул, они держат очередь
    # непустой. Когда `photo_assessment` покроет пул, они перестанут что-либо добавлять.
    for sku, v in demand_from_candidates().items():
        want.setdefault(sku, v)
    for sku, v in demand_reserve().items():
        want.setdefault(sku, v)

    # товар без роли (кровать, секция дивана, топпер — T-53) в спрос не идёт: колонка role NOT NULL, а выпавший из `want`
    # уходит в not_required ниже; готовый меш при этом не трогаем
    want = {k: v for k, v in want.items() if v.get('role')}
    # ПОСЛЕДНИЙ СТОРОЖ «ковёр — не 3D» (слово владельца TG 4964/4611): источники спроса уже отсекают роли по канону (`_mesh_needed`), здесь — страховка на любой новый источник спроса;
    # прошедшего быть не должно — тогда строка в лог на каждого и счётчик в итоговой строке прогона
    import asset_strategy as _AS
    _kept, no_3d = _AS.drop_no_3d(list(want.items()), lambda kv: kv[1].get('role'), key_of=lambda kv: kv[0], say=lambda m: print(f'[mesh_queue] {m}', flush=True))
    want = dict(_kept)
    import views_gate as _VG      # ворота «несколько фото» (TG 5377, приёмка 79): спрос берёт ОДНО фото из БД — ≥2 ракурсов или нет данных → в спрос не ставим, строка на каждого
    want = dict(_VG.gate_jobs(list(want.items()), lambda kv: kv[0], say=lambda m: print(f'[mesh_queue] {m}', flush=True), who=' (mesh_queue)'))
    want = prefer_hd(want)
    want = photo_gate(want)
    want = enrichment_gate(want)
    # Z188: размеры задания = размеры карточки у ВСЕХ источников спроса (раньше отбор после вырезки, альтернативы и резерв клали None)
    want = MD.apply_card_dims(want, db)
    passport_observe({sku: v['role'] for sku, v in want.items()})     # фаза 1 «тень»: гейт спроса в observe, только счётчик
    for sku, v in want.items():
        db(f"""insert into mesh_demand (sku, role, priority, image_url, dims, name)
               values ({q(sku)}, {q(v['role'])}, {v['priority']}, {q(v['image_url'])},
                       {q(json.dumps(v['dims'], ensure_ascii=False))}::jsonb, {q(v['name'])})
               on conflict (sku) do update set
                 -- Приоритет ПЕРЕСЧИТЫВАЕТСЯ, а не берётся минимумом: least() делал его липким,
                 -- и товар, однажды побывавший в сете, навсегда оставался приоритетом 1 даже
                 -- уйдя в резерв — очередь генерации выстраивалась по прошлому, а не по спросу.
                 priority=excluded.priority,
                 -- роль — ТЕКУЩАЯ (T-20261105-53/2): каталог сменил «Босс пуф» с кресла на пуф, а спрос держал
                 -- первую роль навсегда; по ней экспорт задания включает правки предобработки и ориентации
                 -- (`export`). Ключей заданий и ревизий роль не задаёт — готовый меш не перегенерируется
                 role=excluded.role,
                 image_url=excluded.image_url, last_seen=now(),
                 -- Z188: размеры обновляются осями (пришедшее число главнее, пустое старое не затирает; прежде не обновлялись вовсе)
                 {MD.UPSERT_DIMS_SQL},
                 -- Смена картинки под тем же URL обязана сбросить хеш: `ingest()` считает его
                 -- только там, где он null, поэтому без сброса новые байты остаются незамеченными
                 -- и меш от старого фото продолжает числиться свежим.
                 source_sha=case when mesh_demand.image_url is distinct from excluded.image_url
                                 then null else mesh_demand.source_sha end,
                 status=case when mesh_demand.status='not_required' then 'wanted'
                             else mesh_demand.status end""")
    # выпавшие из спроса (нет в сетах/кандидатах/резерве) — не гоняем, но и не трогаем сделанное
    skus = ','.join(q(s) for s in want) or "''"
    db(f"update mesh_demand set status='not_required' "
       f"where status='wanted' and sku not in ({skus})")
    snyato = snyat_zadaniya_vne_sprosa()       # Z496: ВЫКЛ → 0 и без обращения к базе
    if snyato:
        print(f'[mesh_queue] снято заданий вне спроса (superseded): {snyato}', flush=True)

    copy_photo_current()
    got = ingest(INGEST_MAX)
    legacy = reconcile_legacy()
    small = size_guard()

    # ЗАДАНИЯ ЗДЕСЬ БОЛЬШЕ НЕ СОЗДАЮТСЯ. Раньше `run()` ставил их на весь спрос, и при
    # десятке генераций в день очередь превращалась в список на годы, где порядок задавался
    # алфавитом SKU. Кого генерить сегодня — решает `mesh_scheduler.py` по приросту ГОТОВЫХ
    # СЕТОВ (критика Codex 29.08). Здесь остаётся только учёт спроса и хешей.
    new = []
    print(f'[mesh_queue] спрос {len(want)} | ingest +{got} | legacy-ревизий {legacy} | '
          f'новых заданий {len(new)} | отсечено сторожем размера (photo_too_small) {small} | '
          f'не 3D (ковёр, слово владельца): прорвалось в спрос и отсечено {no_3d["no_3d_skipped"]}', flush=True)
    passport_report()


def export(path: str) -> None:
    """Батч заданий для Salad.

    ВЕРДИКТ ВЫРЕЗКИ ЕДЕТ В ЗАДАНИИ (критика Codex 29.08). Раньше уходил один `image_url`, и нода
    резала исходник заново — то есть наша вырезка была справкой рядом с конвейером, а не его
    входом. Теперь в задании: `assessor_version` (какой цепочкой считали), `photo_verdict`
    (что решили) и `role` (по ней включаются точечные правки — ковёр, ваза/кашпо/статуэтка).
    Нода прогоняет ТУ ЖЕ цепочку `preprocess.prepare`, поэтому маска воспроизводима; расхождение
    вердикта с нашим — сигнал, что версии разъехались, и его видно в манифесте.
    """
    size_guard()          # вердикты по ТЕКУЩЕМУ порогу: экспорт может идти отдельно от ночного учёта спроса
    rows = db("""select j.job_key, d.sku, d.role, d.image_url, d.dims, d.name,
                        coalesce(a.verdict, 'unknown'), coalesce(a.assessor_version, '')
                   from mesh_jobs j
                   join mesh_demand d using (sku)
                   join product_enrichment e on e.shop_mid||':'||e.external_id = j.sku and """ + PG.enrichment_current('e.enrichment_status') + """
                   left join product_photo_current c on c.sku = d.sku
                   left join photo_assessment a on a.source_sha = c.source_sha
                        and a.assessor_version = """ + q(ASSESSOR_VERSION) + """
                  where j.status='queued' order by d.priority, d.sku""")
    # ЗАКРЕПЛЁННЫЕ ВЛАДЕЛЬЦЕМ — ПЕРВЫМИ (12.10). Список `rules/mesh-pinned.json` читал только
    # `mesh_priority.py`, который строит отчёты о порядке, а карта получает батч ОТСЮДА и шла по
    # `priority, sku` — то есть закрепление владельцем на реальный прогон не влияло вовсе.
    # Цена ошибки измерима: 12 мешей, которыми закрываются все шесть сцен демо, стоят в очереди
    # с 5–21 сентября вперемешку с 193 прочими заданиями.
    try:
        from mesh_priority import pinned_skus
        pin = {s: i for i, s in enumerate(pinned_skus())}
    except Exception as e:  # noqa: BLE001 — нет списка/битый JSON: порядок прежний, прогон не рушим
        print(f'[mesh_queue] закреплённые не прочитаны ({type(e).__name__}) — порядок прежний', flush=True)
        pin = {}
    if pin:
        rows = sorted(rows, key=lambda r: (pin.get(r[1], len(pin)),))
    jobs, waiting = [], []      # waiting — Z188: «ждёт размер»; задержанные по фото (held) сюда не попадают: порядок ворот — фото-задержка → размер
    rows = [r for r in rows if len(r) == 8]
    held = photo_hold({r[1]: (r[0].split('|') + [''])[1] for r in rows})      # Z191 п.2: плохое/устаревшее фото в новую выдачу не идёт; задание остаётся queued
    photo_hold_say(held, len(rows), 'export')
    # Z188: размеры карточки главнее записанных в спросе (спрос мог устареть); читаем только не задержанных по фото
    card = MD.load_card([r[1] for r in rows if r[1] not in held], db)
    review = MD.load_review()     # Z187 ч.2: «ждёт проверки человеком» — после фото и размера, тем же списком ожидания; нет файла/битый — исключение, выдачи нет
    for r in rows:
        jk, sku, role, img, dims, name, verdict, av = r
        if sku in held:
            continue
        if verdict != 'ok':
            continue          # на карту — ТОЛЬКО прошедшее обрезку (Codex P2-11): «unknown»
            # в задании обходил бы весь этап; неоценённое остаётся спросом и ждёт маску
        dims_cm = MD.merge(json.loads(dims) if dims and dims != '\\N' else None, card.get(sku))
        why = MD.block_reason(dims_cm, role)
        if why:           # Z188: нет обязательных осей («w,d,h» или «dia,h») — в генерацию не идёт, ждёт размер (в отчёт, не в Salad)
            waiting.append({'sku': sku, 'role': role, 'reason': why, 'missing': MD.missing_axes(dims_cm), 'dims': dims_cm})
            print(f'[mesh_queue] ждёт размер: {sku} ({role}) — {why}, нет осей {",".join(MD.missing_axes(dims_cm)) or "всех"}', flush=True)
            continue
        rev = MD.review_reason(sku, review)
        if rev:           # Z187 ч.2: размеры карточки нарушают правило «магазин × тип» — решает человек; размеры не меняем и не угадываем
            waiting.append({'sku': sku, 'role': role, 'reason': rev, 'missing': [], 'dims': dims_cm,
                            'review': {k: review[sku].get(k) for k in ('reshenie', 'kod', 'osnovanie', 'kandidat') if review[sku].get(k)}})
            print(f'[mesh_queue] ждёт проверки человеком: {sku} ({role}) — {review[sku].get("reshenie")} {review[sku].get("kod")}', flush=True)
            continue
        jobs.append({'sku': sku, 'mid': int(sku.split(':')[0]), 'eid': sku.split(':')[1],
                     'role': role, 'name': name, 'image_url': img,
                     'dims_cm': dims_cm,
                     'source_sha': jk.split('|')[1],
                     'photo_verdict': verdict, 'assessor_version': av or ASSESSOR_VERSION,
                     'seeds': [0]})
    json.dump({'source': 'mesh_queue', 'pipeline': PIPELINE_VERSION,
               'skus': len(jobs), 'jobs': jobs},
              open(path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if waiting:
        by_reason: dict = {}
        for w in waiting:
            by_reason[w['reason']] = by_reason.get(w['reason'], 0) + 1
        json.dump({'source': 'mesh_queue', 'waiting_size': len(waiting), 'by_reason': by_reason, 'items': waiting}, open(path + '.waiting-size.json', 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
        print(f'[mesh_queue] ждут размер или проверки человеком (не ушли в генерацию): {len(waiting)} {by_reason} → {path}.waiting-size.json', flush=True)
    npin = sum(1 for jb in jobs if jb['sku'] in pin)
    print(f'[mesh_queue] экспорт {len(jobs)} заданий → {path}'
          + (f'; из них закреплённых владельцем первыми: {npin}' if npin else ''), flush=True)
    # ПОСЛЕ записи манифеста и вне него: гейт паспорта (observe) — только счётчик, в задания Salad ничего не добавляется, список не фильтруется
    passport_observe({jb['sku']: jb['role'] for jb in jobs})
    passport_report()


def report() -> None:
    db(SCHEMA)
    for t, sql in (('спрос', 'select status, count(*) from mesh_demand group by 1'),
                   ('задания', 'select status, count(*) from mesh_jobs group by 1'),
                   ('ревизии', 'select status, count(*) from asset_revisions group by 1'),
                   ('ориентация', 'select status, count(*) from orientation_state group by 1')):
        rows = db(sql)
        print(f'{t}: ' + (', '.join(f'{a}={b}' for a, b in rows) or 'пусто'), flush=True)


if __name__ == '__main__':
    if '--run' in sys.argv:
        run()
    elif '--export' in sys.argv:
        export(sys.argv[sys.argv.index('--export') + 1])
    elif '--report' in sys.argv:
        report()
    elif '--jobs-vne-sprosa' in sys.argv:        # Z496: сухой счёт, только select
        jobs_vne_sprosa_count()
    else:
        print(__doc__)
