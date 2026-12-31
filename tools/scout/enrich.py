#!/usr/bin/env python3
"""Каскад обогащения: правила → дешёвая текстовая модель → (при нужде) картинка → эскалация.

Порядок продиктован деньгами и качеством:
  0. Правила (`rules0.py`) — бесплатно; цвет, материал, форма, размеры, флаги трудности.
  1. `gpt-5.6-luna` по тексту — суждение: роль, функция, стиль, визуальная масса (выбрана по
     числам на золотой выборке, [[golden-sample]]: роль 92.6%, функция 89.8%).
  2. Картинка — только карточкам без описания И с общим названием. Замер: таких 36 из 26 147
     (0.1%), поэтому уровень 2 включаем точечно, а не пакетом.
  3. Эскалация на `gpt-5.6-terra` — позициям с низким системным качеством.

Качество считает СИСТЕМА, а не модель о себе: сходится ли роль с правилами, полны ли размеры,
согласны ли цвет и материал, есть ли флаги. Вербализованная уверенность модели завышена всегда.

Дельта: товар, у которого не менялись текст и размеры, а обогащение сделано теми же версиями,
пропускается — за него уже заплачено (ADR-0068).

  ~/venvs/scout/bin/python enrich.py --sample 200        # синхронно, с записью в БД
  ~/venvs/scout/bin/python enrich.py --pool --batch      # весь пул пакетом (−50%)
  ~/venvs/scout/bin/python enrich.py --fetch <batch_id>  # забрать результат пакета
  ~/venvs/scout/bin/python enrich.py --stats             # что уже обогащено
  python3 enrich.py --selftest                           # дневная порция: банки комплектов первыми

Ночная порция (`--pool --limit N`, refresh_daily) берёт сначала товары банков комплектов без обогащения — живого
`sets3.json`, кандидатов `sets3.next*.json` рядом и путей из `ENRICH_BANKS`, — остаток лимита поровну по категориям
(`daily_pick`, T-20261021-09/5). За рубильником `rules/enrich-order.json` (ВЫКЛ) после банков — «ближе к готовой модели» (`pick_ahead`, Z490).
"""
import concurrent.futures as cf
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from golden_label import SCHEMA, SYS, prompt, schema_for, _key, _image_b64  # noqa: E402
import pool_gate as PG  # noqa: E402 — граница качества 0.65 включительно (план mesh-14)
from rules0 import extract, flags, pool  # noqa: E402
import azure_channel as AZ  # noqa: E402 — канал Azure для обогащения (Z1646): код ВЫКЛ, рубильник rules/enrich-azure.json

MODEL = 'gpt-5.6-luna'
MODEL_STRONG = 'gpt-5.6-terra'    # уровень 3: только спорным, и только если сильной модели есть
                                  # с чем работать — размеры она восстановить не может
ENRICH_VERSION = 'furniture-v1'
PROMPT_VERSION = 'p3'
SCHEMA_VERSION = 's6'          # s6 = s5 + pack_qty (штук в одной покупке), 01.09
PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab',
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']
API = 'https://api.openai.com/v1'


def sql(q: str, inp: str | None = None) -> str:
    r = subprocess.run(PSQL, input=inp if inp is not None else q, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[:500])
        sys.exit(1)
    return r.stdout


# Родственные роли: расхождение внутри семьи — не ошибка, а уточнение. Категория магазина зовёт
# «люстрой» и потолочный светильник, и бра; модель разбирает их точнее нас, и штрафовать её за это
# значит гнать в эскалацию половину светильников (замер 2026-08-05: было 37% эскалаций).
FAMILIES = [{'лампа', 'люстра', 'бра', 'торшер'}, {'стеллаж', 'полка', 'витрина', 'стенка'},
            {'комод', 'тв-тумба', 'шкаф'}, {'столик', 'стол обеденный'}, {'пуф', 'кресло'},
            {'плед', 'подушка'}, {'ваза', 'кашпо', 'статуэтка', 'растение'}]


def _same_family(a: str, b: str) -> bool:
    return any(a in f and b in f for f in FAMILIES)


def quality(r0: dict, m: dict) -> float:
    """Системная оценка: сходится ли сказанное моделью с тем, что видно в тексте."""
    q = 0.35
    role_m, role_f = m.get('role'), r0.get('role_feed')
    if role_m == role_f:
        q += 0.30                       # модель согласна с категорией магазина
    elif _same_family(role_m or '', role_f or ''):
        q += 0.22                       # уточнение внутри семьи светильников или хранения
    elif role_m == 'другое':
        q += 0.05                       # честное «не для гостиной» — не ошибка
    if r0['dims_quality'] == 'полные':
        q += 0.15
    elif r0['dims_quality'] == 'частичные':
        q += 0.05
    if r0.get('primary_color') and m.get('primary_color') == r0['primary_color']:
        q += 0.10
    if r0.get('materials') and set(m.get('materials') or []) & set(r0['materials']):
        q += 0.10
    if r0.get('has_desc'):
        q += 0.05
    if not r0.get('dims_sane'):
        q -= 0.30                       # мусорные размеры отравляют подбор сильнее всего
    if m.get('functional_subtype') == 'не_определён':
        q -= 0.10
    return max(0.0, min(1.0, round(q, 2)))


def body_for(it: dict, model: str = MODEL, vision: bool = False) -> dict:
    # Уровень 2 включается ПО ПОЛЮ, а не по «нет описания». Замер 2026-08-05: роль и функция по
    # тексту надёжны (88% и 91% совпадения с разметкой по фото), а главный стиль меняется у 47%
    # товаров, когда модель видит вещь; на декоре — у 60-80%. Значит стиль, материал и цвет
    # считаем по фотографии, роль и функцию оставляем тексту (вопрос владельца «это реально?»).
    content = prompt(it)
    if vision and it.get('img'):
        # Картинку кладём БАЙТАМИ. Со ссылкой магазина OpenAI не успевает её скачать: в первом
        # пакетном прогоне 2 972 запроса из 19 752 (15%) упали с «Timeout while downloading»
        # (2026-08-05). Байты дороже по объёму файла, поэтому пакеты режем мельче.
        b64 = _image_b64(it['img'])
        if b64:
            content = [{'type': 'text', 'text': content},
                       {'type': 'image_url',
                        'image_url': {'url': f'data:image/jpeg;base64,{b64}', 'detail': 'low'}}]
    return {
        'model': model,
        'messages': [{'role': 'system', 'content': SYS},
                     {'role': 'user', 'content': content}],
        'response_format': {'type': 'json_schema',
                            'json_schema': {'name': 'furniture', 'strict': True,
                                            'schema': schema_for(it)}},
        'reasoning_effort': 'low',
    }


# p2 остаётся годной там, где промпт p3 ничего не поменял: разница между ними одна — p3 не шлёт
# негодное описание. Если описания не было или оно было годным, ответ p2 идентичен p3, и платить
# за перегон незачем (2026-08-05).
ACCEPT_PROMPTS = ("'p2'", "'p3'")
# ДОБАВЛЕНИЕ ПОЛЯ НЕ ДОЛЖНО ГНАТЬ ВЕСЬ КАТАЛОГ ЗАНОВО (01.09). `todo()` считает необогащённым
# всё, что не совпало по версии схемы, — поэтому s5→s6 отправил бы на перегон все 20 452
# карточки ради одного числа. Схема s5 остаётся годной: у её товаров нет `pack_qty`, и он
# добирается разовой разметкой (`pack_qty.py`), а новые карточки получают его сразу, в том же
# ответе и без отдельной оплаты. Тот же приём, что уже применён к версиям промпта выше.
ACCEPT_SCHEMAS = ("'s5'", "'s6'")


def todo(items: list[dict]) -> list[dict]:
    """Кому обогащение реально нужно: новым и тем, у кого поменялся смысл или версия."""
    # П2 (catalog-load-hardening): смена смысла товара больше не обнуляет enrichment_version —
    # load3 ставит enrichment_status='stale' (payload остаётся читаемым для capabilities), и
    # именно stale/pending здесь считаются «не сделано».
    rows = sql(f"""select shop_mid, external_id from product_enrichment
                 where payload is not null and enrichment_version='{ENRICH_VERSION}'
                   and coalesce(enrichment_status,'current')='current'
                   and prompt_version in ({','.join(ACCEPT_PROMPTS)})
                   and schema_version in ({','.join(ACCEPT_SCHEMAS)})""")
    done = {tuple(l.split('\x1f')) for l in rows.strip().split('\n') if l}
    out = [it for it in items if (str(it['mid']), it['eid']) not in done]
    if len(out) < len(items):
        print(f'пропускаю {len(items) - len(out)} — уже обогащены этой версией')
    return out


def _bank_sets(d) -> list[dict] | None:
    """Комплекты из содержимого файла банка: список комплектов или обёртка `{"sets": [...]}`; иначе None — не банк."""
    if isinstance(d, dict) and isinstance(d.get('sets'), list):
        d = d['sets']
    return [s for s in d if isinstance(s, dict)] if isinstance(d, list) else None


def bank_skus(paths: list[str] | None = None, globbed: set[str] | None = None) -> set[str]:
    """SKU товаров живого банка `sets3.json`, банков-кандидатов рядом (`sets3.next*.json`) и банков из `ENRICH_BANKS`
    (пути через «:»). Файла нет, он битый или не банк — WARN, его товары просто без приоритета. Под маску попадают и
    служебные файлы кандидата не в формате банка — с 24.10 `sets3.next.keep.json` (удержание ячеек `bank_keep`, словарь
    `{cells, stats, …}`): шаг падал каждую ночь на `str.get` (T-20261104-10). Такой файл из маски — строка без WARN."""
    import glob
    if paths is None:
        found = sorted(glob.glob(os.path.join(HERE, 'sets3.next*.json')))
        globbed = set(found)
        paths = ([os.path.join(HERE, 'sets3.json')] + found + [p for p in os.environ.get('ENRICH_BANKS', '').split(':') if p])
    out: set[str] = set()
    for p in paths:
        try:
            sets = _bank_sets(json.load(open(p, encoding='utf-8')))
        except (OSError, ValueError) as e:
            print(f'WARN:enrich: банк {p} не прочитан ({e}) — его товары идут без приоритета', flush=True)
            continue
        if sets is None:
            if p in (globbed or set()):
                print(f'enrich: {os.path.basename(p)} — не банк комплектов (служебный файл рядом), пропущен', flush=True)
            else:
                print(f'WARN:enrich: {p} — не банк комплектов (не список) — его товары идут без приоритета', flush=True)
            continue
        out |= {f"{it['mid']}:{it['eid']}" for s in sets for it in (s.get('items') or {}).values()
                if isinstance(it, dict) and it.get('mid')}
    return out


def bank_unenriched() -> set[str]:
    """SKU банков комплектов без обогащения вовсе. Только они идут вперёд: у «устаревших» (stale) данные читаемы, стили
    есть, в очередь мешей они встают и так; замер 22.10 — таких в банках ~280, вперёд они съели бы лимит на полторы ночи."""
    have = {tuple(ln.split('\x1f')) for ln in sql('select shop_mid, external_id from product_enrichment '
                                                  'where payload is not null').strip().split('\n') if ln}
    return {k for k in bank_skus() if tuple(k.split(':', 1)) not in have}


def daily_pick(items: list[dict], n: int, first: set[str]) -> tuple[list[dict], int, int, int]:
    """Дневная порция ночного обогащения → (порция, из банков, категорий, по сколько).

    СНАЧАЛА — `first`: необогащённые товары банков комплектов (живого и кандидата). Сборщик берёт и необогащённые товары
    (`enrich_bridge.quality_ok`: нет данных — не отвергаем), а без обогащения товар не встаёт в очередь мешей
    (`mesh_bind`: нужны `enriched_at` и стили) — демо остаётся без модели. До 22.10 порция была только
    поровну по категориям: ~12 товаров категории за ночь против очереди 5 021 (диванов 1 360), и 80 товаров
    кандидата conv-13 ждали по 5–8 ночей без шанса (T-20261021-09/5).
    ОСТАТОК лимита — ПОРОВНУ ИЗ ВСЕХ КАТЕГОРИЙ, а не первые N подряд: пул отсортирован по магазину, и «первая
    тысяча» — это один поставщик и две-три категории, то есть проверка ни о чём (замечание владельца, 2026-08-06).
    Лимит общий: приоритет меняет только порядок, не деньги. Чистая функция (селфтест)."""
    head = [it for it in items if f"{it['mid']}:{it['eid']}" in first][:n]
    taken = {id(it) for it in head}
    by: dict = {}
    for it in items:
        if id(it) not in taken:
            by.setdefault(it['role_feed'], []).append(it)
    left = n - len(head)
    per = max(left // max(len(by), 1), 1)
    picked: list[dict] = []
    if left > 0:
        for _role, lst in sorted(by.items()):
            step = max(len(lst) // per, 1)
            picked += lst[::step][:per]
    return head + picked[:left], len(head), len(by), per


ORDER = os.path.join(HERE, 'rules', 'enrich-order.json')


def ahead_tiers() -> list[set[str]]:
    """Z490: ступени «ближе к готовой модели» после банков: [ждут только обогащения И есть хеш фото с вырезкой ok, ждут только обогащения]. Рубильник ВЫКЛ — [] и БД не читается.
    Только чтение, платного нет. `awaiting_enrichment` — мешевые роли, фото живое, габариты есть (каталожная часть предиката `mesh_required`)."""
    try:
        if not json.load(open(ORDER, encoding='utf-8')).get('enabled'):
            return []
    except (OSError, ValueError):
        return []
    import mesh_bind as MB
    aw = set(MB.awaiting_enrichment())
    cut = {k.strip() for k in sql("select c.sku from product_photo_current c join photo_assessment a on a.source_sha = c.source_sha and a.verdict = 'ok'").split('\n')}
    return [aw & cut, aw]


def pick_ahead(items: list[dict], n: int, first: set[str], tiers: list[set[str]]) -> list[dict]:
    """Порция: банки `first`, затем каждая ступень по очереди (внутри — поровну по категориям, как `daily_pick`), остаток — как раньше. Лимит n общий."""
    out = [it for it in items if f"{it['mid']}:{it['eid']}" in first][:n]
    seen = {id(it) for it in out}
    for tier in (*tiers, None):
        if len(out) >= n:
            break
        rest = [it for it in items if id(it) not in seen and (tier is None or f"{it['mid']}:{it['eid']}" in tier)]
        got = daily_pick(rest, n - len(out), set())[0]
        out += got
        seen |= {id(it) for it in got}
    return out[:n]


VISION_FIELDS = ('styles', 'style_strength', 'materials', 'primary_color', 'shape',
                 'visual_mass', 'warmth', 'decorativeness', 'base_type', 'image_type', 'photo',
                 'specific', 'pack_qty')       # число предметов видно на фото, а не в тексте


import role_guard as RG  # noqa: E402  (Z1730)


def slit(base: dict, mv: dict) -> dict:
    """Боевое слияние двух вызовов на товар (Z1661: одно место для `save` и пробы Azure): ответ ТЕКСТА (роль, функция и всё прочее) + поля из ответа по ФОТО (`VISION_FIELDS`) поверх."""
    merged = dict(base)
    for fld in VISION_FIELDS:
        if fld in mv:
            merged[fld] = mv[fld]
    return merged


def save(rows: list[tuple[dict, dict, dict]], model: str = MODEL, vision: bool = False, meta: dict | None = None) -> None:
    """Запись обогащения одной пачкой: payload + качество + версии. meta (Z1646) — метка канала в `payload.meta` (Azure: канал, развёртывание, версия модели); None — как раньше, поля нет.
    `model_name` остаётся именем модели; `enrichment_version` не меняется (иначе todo() погнал бы весь каталог заново).

    В режиме с картинкой ответ НЕ затирает текстовый: роль и функцию оставляем от текста (они
    надёжнее и дешевле), а внешние признаки берём от фотографии. Обе версии остаются в payload,
    чтобы было видно, чем именно они разошлись.
    """
    if not rows:
        return
    old = {}
    legacy = [r for r in rows if len(r) == 3]
    if vision and legacy:
        keys = ','.join(f"({it['mid']},'{it['eid']}')" for it, _, _ in legacy)
        for line in sql(f"""select shop_mid, external_id, payload->'model'
                            from product_enrichment
                           where (shop_mid, external_id) in ({keys})""").strip().split('\n'):
            f = line.split('\x1f')
            if len(f) >= 3 and f[2]:
                old[f'{f[0]}:{f[1]}'] = json.loads(f[2])
    vals = []

    def _dump(d: dict) -> str:
        return json.dumps({**d, 'meta': meta} if meta else d, ensure_ascii=False)

    for row in rows:
        if len(row) == 4:
            # T2: явная пара (текст-ответ + vision-ответ из ОДНОГО пакета) — слияние не
            # зависит от того, был ли товар обогащён текстом когда-то раньше
            it, r0, base, mv = row
            base = RG.guard(r0, base, name=it.get('name'))   # Z1730/Z1760: роль каталога против ответа модели; название — для условия «систем» (rules/role-feed-guard.json)
            merged = slit(base, mv)
            payload = _dump({'rules': r0, 'model': merged, 'model_text': base,
                             'model_vision': mv, 'flags': flags(r0)})
            m = merged
        elif vision:
            it, r0, m = row
            base = RG.guard(r0, dict(old.get(f'{it["mid"]}:{it["eid"]}') or m), name=it.get('name'))
            merged = slit(base, m)
            payload = _dump({'rules': r0, 'model': merged, 'model_text': base,
                             'model_vision': m, 'flags': flags(r0)})
            m = merged
        else:
            it, r0, m = row
            m = RG.guard(r0, m, name=it.get('name'))
            payload = _dump({'rules': r0, 'model': m, 'flags': flags(r0)})
        payload = payload.replace("'", "''")
        vals.append(f"({it['mid']},'{it['eid']}','{payload}'::jsonb,{quality(r0, m)})")
    sql(f"""
      update product_enrichment e set payload=v.payload, quality=v.q,
             enrichment_version='{ENRICH_VERSION}', model_name='{model}',
             prompt_version='{PROMPT_VERSION}', schema_version='{SCHEMA_VERSION}',
             enrichment_status='current',
             enriched_at=now(), updated_at=now()
        from (values {','.join(vals)}) as v(mid, eid, payload, q)
       where e.shop_mid=v.mid and e.external_id=v.eid;
    """)


from openai_budget import log_spend as _log_spend, log_otpravka as _log_otpravka, allow as _budget_allow, report as spend_report  # noqa: E402
import paid_control as _PC  # noqa: E402 — ключ партии против повторной платной отправки (Z475, рубильник duplicate_key)


def log_spend(model, usage, n_req=1, note='', batch=False, channel=None, povtor=None):
    if channel and povtor is not None:
        _log_spend(model, usage, n_req, note, batch, channel=channel, povtor=povtor)      # Z2786: журнал отправок включён — в строке номер попытки
    elif channel:
        _log_spend(model, usage, n_req, note, batch, channel=channel)      # канал Azure — свой счёт (openai_budget, Z1646)
    else:
        _log_spend(model, usage, n_req, note, batch)


FOTO_PROPUSK: dict[str, str] = {}      # Z1685: «mid:eid» → причина, товары, пропущенные без вызова из-за фото (см. ask_azure)


def ask_azure(it: dict, model: str = MODEL, vision: bool = False, usage_out: list | None = None, body: dict | None = None) -> dict | None:
    """Z1646: тот же запрос, что `ask`, но через канал Azure (azure_channel). Запасного канала НЕТ: сбой канала целиком (нет развёртывания, другая модель, нет ключа) — `AzureFatal` наружу,
    прогон останавливается с понятной строкой; сбой одной карточки (повторы кончились, мусор в ответе) — строка в stderr и None, как отказ модели.
    Z1667 (проба, обе добавки необязательные — боевой вызов `ask(...)` их не передаёт и работает как раньше): `body` — уже собранное тело запроса (проба проверяет, что фото легло, и шлёт ровно его, без второго
    скачивания фото); `usage_out` — список, в который кладётся `usage` ответа (проба считает токены и цену; учёт расхода в журнал — здесь же, как всегда)."""
    if body is None:
        body = body_for(it, model, vision)
        if vision and not isinstance(body['messages'][-1]['content'], list):
            # Z1685: «по фото» без фото не спрашиваем (и не платим): нет адреса или фото не скачалось — это ПРОПУСК товара, а не ошибка канала; run_sync печатает «ПРОПУСК ФОТО», запускатель не считает его в % ошибок
            FOTO_PROPUSK[f'{it.get("mid")}:{it.get("eid")}'] = 'нет адреса фото' if not it.get('img') else 'фото не скачалось (битая ссылка)'
            return None
    # Z2786: журнал КАЖДОЙ отправки (рубильник `zhurnal_otpravok`, по умолчанию ВЫКЛ → zh=None, всё как раньше): таймаут/обрыв/429 пишутся строкой с номером попытки, успех — с числом неудавшихся до него
    zh, nevyshlo = None, []
    if AZ.zhurnal_vkl():
        def zh(povtor, ishod, ushlo):
            nevyshlo.append(ishod)
            _log_otpravka(model, povtor, ishod, ushlo, 'azure')
    try:
        kw = {k: v for k, v in body.items() if k not in ('model', 'messages')}
        if zh:
            kw['zhurnal'] = zh
        r = AZ.chat(body['messages'], **kw)
    except AZ.AzureFatal:
        raise
    except AZ.AzureError as e:
        print(f'enrich: {it.get("mid")}:{it.get("eid")} — {e}', file=sys.stderr, flush=True)
        return None
    log_spend(model, r.get('usage'), 1, 'ask' + ('+vision' if vision else ''), channel='azure', povtor=len(nevyshlo) if zh else None)
    if usage_out is not None:
        usage_out.append(r.get('usage'))
    msg = r['choices'][0]['message']
    if msg.get('refusal'):
        # Z1685: отказ модели больше не молчит — запускатель считает причины по строкам stderr (раньше отказник был неотличим от сбоя канала)
        print(f'enrich: {it.get("mid")}:{it.get("eid")} — модель отказалась (refusal): {str(msg["refusal"])[:80]}', file=sys.stderr, flush=True)
        return None
    try:
        return json.loads(msg['content'])
    except (TypeError, ValueError):
        print(f'enrich: {it.get("mid")}:{it.get("eid")} — Azure вернул не JSON', file=sys.stderr, flush=True)
        return None


def ask(it: dict, key: str, model: str = MODEL, vision: bool = False) -> dict | None:
    if AZ.enabled(model):      # Z1646: рубильник включён и это luna — только Azure, без отката на шлюз/OpenAI (подмену канала молча не делаем)
        return ask_azure(it, model, vision)
    # Синхронный путь — через канал по умолчанию (Vercel, ADR-0181): прямые кредиты OpenAI
    # кончились молча, и дельта новинок встала бы вместе с ними. Batch-путь остаётся на прямом
    # OpenAI: /v1/batches на шлюзе нет, а с живыми кредитами он вдвое дешевле.
    try:
        from llm_gateway import chat as _gw_chat
        body = body_for(it, model, vision)
        r = _gw_chat(body['model'], body['messages'],
                     **{k: v for k, v in body.items() if k not in ('model', 'messages')})
        log_spend(model, r.get('usage'), 1, 'ask' + ('+vision' if vision else ''))
        msg = r['choices'][0]['message']
        if msg.get('refusal'):
            return None
        return json.loads(msg['content'])
    except Exception:  # noqa: BLE001 — шлюз недоступен: старый прямой путь ниже
        pass
    req = urllib.request.Request(f'{API}/chat/completions',
                                 data=json.dumps(body_for(it, model, vision)).encode(),
                                 headers={'Authorization': f'Bearer {key}',
                                          'Content-Type': 'application/json'})
    for attempt in range(3):
        try:
            r = json.load(urllib.request.urlopen(req, timeout=180))
            log_spend(model, r.get('usage'), 1, 'ask' + ('+vision' if vision else ''))   # учёт: openai_budget
            msg = r['choices'][0]['message']
            if msg.get('refusal'):
                return None
            return json.loads(msg['content'])
        except Exception:  # noqa: BLE001 — 429/5xx: подождать и повторить
            if attempt == 2:
                return None
            time.sleep(2 + 3 * attempt)
    return None


def _opt_int(name: str) -> int:
    """Целое после флага в командной строке; нет флага или не число — 0."""
    a = sys.argv
    try:
        return max(int(a[a.index(name) + 1]), 0) if name in a else 0
    except (ValueError, IndexError):
        return 0


def _bez_propuskov(items: list[dict]) -> list[dict]:
    """Z1671: `--skip-file путь` — файл строк «mid:eid» (по одной), которые в этот прогон не берём (товары, на которые пачка уже ответа не получила: иначе одни и те же отказники попадали бы в каждую следующую пачку).
    Нет флага или файла — список как есть."""
    a = sys.argv
    if '--skip-file' not in a or len(a) <= a.index('--skip-file') + 1:
        return items
    try:
        with open(a[a.index('--skip-file') + 1], encoding='utf-8') as f:
            skip = {ln.strip() for ln in f if ln.strip()}
    except OSError:
        return items
    out = [it for it in items if f"{it['mid']}:{it['eid']}" not in skip]
    if len(out) < len(items):
        print(f'пропуски запускателя: не беру {len(items) - len(out)}')
    return out


def _tolko_iz_fajla(items: list[dict]) -> list[dict]:
    """Z1685: `--only-file путь` — ТОЛЬКО товары из файла строк «mid:eid» (повтор отказников пачки: запускатель `--propuski-povtor`). Обратная сторона `--skip-file`, но безопаснее: флаг есть, а файл не читается или флаг без
    значения — берём НИЧЕГО (а не весь список: иначе «повтор 33 товаров» молча стал бы платным прогоном всего остатка). Нет флага — список как есть."""
    a = sys.argv
    if '--only-file' not in a:
        return items
    if len(a) <= a.index('--only-file') + 1:
        print('--only-file без пути — не беру ничего')
        return []
    try:
        with open(a[a.index('--only-file') + 1], encoding='utf-8') as f:
            only = {ln.strip() for ln in f if ln.strip()}
    except OSError as e:
        print(f'--only-file: файл не прочитан ({type(e).__name__}) — не беру ничего')
        return []
    out = [it for it in items if f"{it['mid']}:{it['eid']}" in only]
    print(f'только из списка: беру {len(out)} из {len(only)} (остальные уже обогащены или вне пула)')
    return out


def run_sync(items: list[dict], model: str = MODEL) -> None:
    pkey = _PC.partiya_key('enrich', model, [f'{it["mid"]}:{it["eid"]}' for it in items], 'sync' + ('+vision' if '--vision' in sys.argv else ''))
    azure = AZ.enabled(model)      # Z1646: канал Azure — свой тариф и потолок дня, ключ OpenAI не нужен
    if not _budget_allow(model, len(items) * (2 if '--vision' in sys.argv else 1), batch=False, note='enrich sync', key=pkey, **({'channel': 'azure'} if azure else {})):
        return
    key = None if azure else _key()
    got: list[tuple[dict, dict, dict]] = []
    t0 = time.time()
    kw = {'meta': AZ.payload_meta(model)} if azure else {}
    # Z1671 (запуск пакета): `--save-every N` — писать в базу каждые N ответов, а не одним разом в конце пачки (обрыв теряет ≤N ответов), и печатать «НЕТ ОТВЕТА: mid:eid» по каждому
    # отказу (запускатель кладёт их в список пропусков `--skip-file`). Без флага — как раньше: одна запись в конце, без лишних строк.
    every = _opt_int('--save-every')
    zapisano = 0
    try:
        with cf.ThreadPoolExecutor(8) as ex:
            vision = '--vision' in sys.argv
            futs = {ex.submit(ask, it, key, model, vision): it for it in items}
            for i, f in enumerate(cf.as_completed(futs), 1):
                it = futs[f]
                m = f.result()
                if m:
                    got.append((it, extract(it), m))
                elif every:
                    kk = f'{it["mid"]}:{it["eid"]}'
                    if kk in FOTO_PROPUSK:      # Z1685: без фото — пропуск, не отказ (запускатель не считает его в % ошибок)
                        print(f'ПРОПУСК ФОТО: {kk} — {FOTO_PROPUSK[kk]}', flush=True)
                    else:
                        print(f'НЕТ ОТВЕТА: {kk}', flush=True)
                if every and len(got) - zapisano >= every:
                    save(got[zapisano:], model, '--vision' in sys.argv, **kw)
                    zapisano = len(got)
                if i % 50 == 0:
                    print(f'  {i}/{len(items)}', flush=True)
    except BaseException:
        if every and got[zapisano:]:      # сбой канала целиком (AzureFatal) или стоп: уже полученное не теряем
            save(got[zapisano:], model, '--vision' in sys.argv, **kw)
        if not got:
            _PC.forget(pkey)   # ни одного ответа модели до обрыва — ключ снять
        raise
    if not got:
        _PC.forget(pkey)   # ни одного ответа модели (все запросы отказали) — повтор того же входа не блокируем
    save(got[zapisano:], model, '--vision' in sys.argv, **kw)
    qs = [quality(r0, m) for _, r0, m in got]
    low = sum(1 for q in qs if q < 0.65)
    print(f'обогащено {len(got)}/{len(items)} за {time.time() - t0:.0f} с; '
          f'среднее качество {sum(qs) / max(len(qs), 1):.2f}; '
          f'на эскалацию (<0.65): {low} ({low / max(len(qs), 1) * 100:.0f}%)')


CHUNK = 7000     # ~50 МБ на файл при лимите 200 МБ и 50 000 запросов
CHUNK_VISION = 2000   # с картинкой в теле запроса файл растёт вчетверо — режем мельче


def _submit(lines: list[str], key: str, tag: str) -> str:
    path = os.path.join(HERE, f'enrich-batch-{tag}.jsonl')
    open(path, 'w').write('\n'.join(lines))
    size = os.path.getsize(path) / 1e6
    # multipart вручную: тянуть requests ради одной загрузки незачем
    boundary = '----remlabbatch'
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nbatch\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="enrich-batch-{tag}.jsonl"\r\nContent-Type: application/jsonl\r\n\r\n').encode()
    body += open(path, 'rb').read() + f'\r\n--{boundary}--\r\n'.encode()
    up = json.load(urllib.request.urlopen(urllib.request.Request(
        f'{API}/files', data=body,
        headers={'Authorization': f'Bearer {key}',
                 'Content-Type': f'multipart/form-data; boundary={boundary}'}), timeout=600))
    b = json.load(urllib.request.urlopen(urllib.request.Request(
        f'{API}/batches', data=json.dumps({'input_file_id': up['id'],
                                           'endpoint': '/v1/chat/completions',
                                           'completion_window': '24h'}).encode(),
        headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}),
        timeout=120))
    print(f'  часть {tag}: {len(lines)} запросов, {size:.0f} МБ → {b["id"]} ({b["status"]})')
    return b['id']


def run_batch(items: list[dict]) -> None:
    """Пакетом: вдвое дешевле, окно до 24 часов, результат забираем командой --fetch.

    Режем на части по 7 000 запросов: один файл каталога целиком упирается в лимит 200 МБ
    (схема с перечислениями повторяется в каждой строке).
    """
    idpath = os.path.join(HERE, 'enrich-batch-id.txt')
    # ДНЕВНОЙ ЛИМИТ $ (владелец 17.08): партия = 2 запроса на товар (текст+фото) через Batch (×0.5)
    pkey = _PC.partiya_key('enrich', MODEL, [f'{it["mid"]}:{it["eid"]}' for it in items], 'batch' + ('+vision' if '--vision' in sys.argv else ''))
    if not _budget_allow(MODEL, 2 * len(items) if '--vision' in sys.argv else len(items), batch=True, note='enrich batch', key=pkey):
        sys.exit(3)
    if os.path.exists(idpath) and open(idpath).read().strip():
        # Иначе id незабранного пакета затираются и оплаченный результат теряется:
        # так 06.08 весь свет (2 000 карточек) остался лежать у OpenAI
        print('СТОП: предыдущий пакет не забран (enrich-batch-id.txt не пуст) — сначала --fetch')
        _PC.forget(pkey)   # не отправляли — ключ снять
        sys.exit(1)
    ids: list = []   # id отправленных частей: пока пусто — платного запроса не было
    try:
        _batch_send(items, pkey, ids)
    except BaseException:
        if not ids:
            _PC.forget(pkey)   # ни одна часть не ушла (обрыв, нет картинок, пакет не забран) — ключ снять
        raise


def _batch_send(items: list[dict], pkey: str | None, ids: list) -> None:
    """Остаток `run_batch` после допуска: картинки, строки, загрузка частей. `ids` пополняется по мере ухода частей."""
    key = _key()
    vision = '--vision' in sys.argv
    if vision:
        # Картинки качаем ПАРАЛЛЕЛЬНО и с отчётом. Последовательная скачка 25 тысяч фото — это
        # 3-7 часов полного молчания: прогон был запущен и семь минут не подавал признаков жизни
        # (поймано владельцем, 2026-08-06). Прогресс печатается, чтобы падение было видно сразу.
        from golden_label import _image_b64, IMG_STATS
        t0 = time.time()
        done = [0]

        def _warm(it):
            _image_b64(it.get('img') or '')
            done[0] += 1
            if done[0] % 1000 == 0:
                el = time.time() - t0
                left = el / max(done[0], 1) * (len(items) - done[0])
                print(f"  картинки: {done[0]}/{len(items)} (отказов {IMG_STATS['fail']}), "
                      f'прошло {el/60:.0f} мин, осталось ~{left/60:.0f} мин', flush=True)

        # 6 потоков, не 24: CDN магазина отдаёт 403 при высокой параллельности и прогон уходит
        # в модель вслепую (2026-08-06)
        with cf.ThreadPoolExecutor(6) as ex:
            list(ex.map(_warm, items))
        got = IMG_STATS['ok'] + IMG_STATS['from_disk']
        print(f"  картинки: получено {got}, не скачалось {IMG_STATS['fail']}, "
              f"за {(time.time() - t0)/60:.1f} мин", flush=True)
        if got < len(items) * 0.9:
            print('  СТОП: картинок меньше 90% — прогон вслепую не отправляю', flush=True)
            sys.exit(1)
    # T2 truth-first (фикс слияния): в vision-режиме шлём ПАРУ запросов на товар — текстовый
    # (#t) и с фото (#v). Раньше слияние опиралось на УЖЕ лежащий в БД текстовый payload,
    # а ежедневный конвейер шлёт новинкам только vision → base оказывался vision-ответом и
    # model_text == model_vision (дефект пойман на полном прогоне, признан в аудите рефери §6).
    # Пары держим соседними строками; чанк чётный — пара не рвётся между частями пакета.
    if vision:
        lines = []
        for it in items:
            cid = f'{it["mid"]}:{it["eid"]}'
            lines.append(json.dumps({'custom_id': cid + '#t', 'method': 'POST',
                                     'url': '/v1/chat/completions',
                                     'body': body_for(it, MODEL, False)}, ensure_ascii=False))
            lines.append(json.dumps({'custom_id': cid + '#v', 'method': 'POST',
                                     'url': '/v1/chat/completions',
                                     'body': body_for(it, MODEL, True)}, ensure_ascii=False))
        step = CHUNK_VISION if CHUNK_VISION % 2 == 0 else CHUNK_VISION - 1
    else:
        lines = [json.dumps({'custom_id': f'{it["mid"]}:{it["eid"]}', 'method': 'POST',
                             'url': '/v1/chat/completions', 'body': body_for(it, MODEL, vision)},
                            ensure_ascii=False) for it in items]
        step = CHUNK
    for i in range(0, len(lines), step):
        ids.append(_submit(lines[i:i + step], key, str(i // step + 1)))
    open(os.path.join(HERE, 'enrich-batch-id.txt'), 'w').write('\n'.join(ids))
    # Режим пишем рядом: забор результата запускается отдельно (из enrich_wait.sh) и командной
    # строки уже не видит. Без этого слияние не срабатывало, и ответ по фото затирал текстовый
    # целиком — поймано на первых 5 420 карточках (2026-08-05).
    open(os.path.join(HERE, 'enrich-batch-mode.txt'), 'w').write('vision' if vision else 'text')
    print(f'отправлено частей: {len(ids)}. Забрать: --fetch (id читаются из enrich-batch-id.txt)')


def fetch(batch_id: str, items: dict | None = None) -> None:
    key = _key()
    mode_path = os.path.join(HERE, 'enrich-batch-mode.txt')
    mode_vision = os.path.exists(mode_path) and open(mode_path).read().strip() == 'vision'
    b = json.load(urllib.request.urlopen(urllib.request.Request(
        f'{API}/batches/{batch_id}', headers={'Authorization': f'Bearer {key}'}), timeout=120))
    print(f'{batch_id}: статус {b["status"]}, готово {b["request_counts"]["completed"]}'
          f'/{b["request_counts"]["total"]}, ошибок {b["request_counts"]["failed"]}')
    if b['status'] != 'completed':
        return b['status']
    # Терминальность — по РЕЗУЛЬТАТУ, не по статусу (урок 203): у «completed» с 0 готовых нет
    # output_file_id, и забор падал 404 по .../files/None/content, а сторож молчал сутки.
    if not b['request_counts']['completed'] or not b.get('output_file_id'):
        print(f'СБОЙ-РЕЗУЛЬТАТА {batch_id}: статус completed, но готово '
              f'{b["request_counts"]["completed"]}/{b["request_counts"]["total"]} — '
              f'все запросы провалены (проверь биллинг/error_file), пакет забирать нечего')
        return 'failed_empty'
    out = urllib.request.urlopen(urllib.request.Request(
        f'{API}/files/{b["output_file_id"]}/content',
        headers={'Authorization': f'Bearer {key}'}), timeout=900).read().decode()
    items = items or {f'{it["mid"]}:{it["eid"]}': it for it in pool()}
    # Счётчик потерь обязателен (правило владельца, урок 189/190): каждая строка ответа либо
    # записана, либо посчитана в конкретной графе потерь — молчаливых continue нет.
    n = {'lines': 0, 'saved': 0, 'err': 0, 'refusal': 0, 'parse': 0, 'not_in_pool': 0}
    got = []
    pairs: dict[str, dict] = {}   # T2: парный режим — custom_id вида mid:eid#t / mid:eid#v
    for line in out.strip().split('\n'):
        r = json.loads(line)
        n['lines'] += 1
        cid = r['custom_id']
        base_id, _, ptype = cid.partition('#')
        it = items.get(base_id)
        if not it:
            n['not_in_pool'] += 1
            continue
        if r.get('error'):
            n['err'] += 1
            continue
        try:
            _resp = (r.get('response') or {}).get('body') or {}
            log_spend(_resp.get('model') or MODEL, _resp.get('usage'), 1, 'batch:' + batch_id[:14], batch=True)
        except Exception:
            pass
        msg = r['response']['body']['choices'][0]['message']
        if msg.get('refusal'):
            n['refusal'] += 1
            continue
        try:
            parsed = json.loads(msg['content'])
        except json.JSONDecodeError:
            n['parse'] += 1
            continue
        n['saved'] += 1
        if ptype:                      # парный режим: копим до полной пары
            pairs.setdefault(base_id, {'it': it})[ptype] = parsed
        else:
            got.append((it, extract(it), parsed))
        if len(got) >= 2000:
            save(got, MODEL, mode_vision)
            got = []
    save(got, MODEL, mode_vision)
    if pairs:
        full, half = [], []
        for d in pairs.values():
            it = d['it']
            if 't' in d and 'v' in d:
                full.append((it, extract(it), d['t'], d['v']))
            elif 'v' in d:             # текстовая половина потерялась — старый путь (base из БД)
                half.append((it, extract(it), d['v']))
            elif 't' in d:
                half.append((it, extract(it), d['t']))
        for i in range(0, len(full), 2000):
            save(full[i:i + 2000], MODEL, True)
        if half:
            print(f'  неполных пар: {len(half)} — сохранены одиночным путём')
            save(half, MODEL, mode_vision)
    lost = n['lines'] - n['saved']
    print(f"записано {n['saved']} из {n['lines']} (ошибок {n['err']}, отказов {n['refusal']}, "
          f"не разобрано {n['parse']}, вне пула {n['not_in_pool']})")
    if n['lines'] and n['saved'] < n['lines'] * 0.9:
        print(f'АЛЯРМ: потеряно {lost} из {n["lines"]} (>10%) — разобраться, прежде чем платить дальше')
    stats()
    return b['status']


def stats() -> None:
    print(sql(f"""select 'обогащено: '||count(*) filter (where payload is not null)
                     ||' из '||count(*)||'; среднее качество '
                     ||coalesce(round(avg(quality)::numeric,2)::text,'—')
                     ||'; ниже 0.65: '||count(*) filter (where not {PG.quality_ok('quality')})
                 from product_enrichment e
                 join lr_roles l using (shop_mid, external_id) where l.role is not null;""").strip())


def main() -> None:
    a = sys.argv
    if '--stats' in a:
        stats()
    elif '--spend' in a:
        spend_report(int(a[a.index('--spend') + 1]) if len(a) > a.index('--spend') + 1 and a[a.index('--spend') + 1].isdigit() else 7)
    elif '--fetch' in a:
        i = a.index('--fetch')
        idpath = os.path.join(HERE, 'enrich-batch-id.txt')
        if len(a) > i + 1 and a[i + 1].startswith('batch_'):
            fetch(a[i + 1])
            return
        if not os.path.exists(idpath) or not open(idpath).read().strip():
            print('активного пакета нет (enrich-batch-id.txt пуст) — забирать нечего')
            return
        ids = open(idpath).read().split()
        cache = {f'{it["mid"]}:{it["eid"]}': it for it in pool()}   # один разбор пула на все части
        statuses = {bid: fetch(bid, cache) for bid in ids}
        bad = {b: s for b, s in statuses.items() if s != 'completed'}
        if not bad:
            # Пакет забран целиком: id — в журнал, активный файл убираем, гейт отправки открыт.
            # Пока файл существует, run_batch не отправит новый пакет и не затрёт эти id.
            mode_path = os.path.join(HERE, 'enrich-batch-mode.txt')
            mode = open(mode_path).read().strip() if os.path.exists(mode_path) else '?'
            with open(os.path.join(HERE, 'enrich-batch-log.txt'), 'a') as f:
                f.write(f'{time.strftime("%Y-%m-%d %H:%M")} {mode} {" ".join(ids)}\n')
            os.remove(idpath)
            print('пакет забран целиком — id в enrich-batch-log.txt, гейт отправки открыт')
        else:
            print(f'НЕ забрано {len(bad)} из {len(ids)}: '
                  + ', '.join(f'{b} ({s})' for b, s in bad.items()))
    elif '--download' in a:
        # Этап 1: скачать все картинки в дисковый кэш и НИЧЕГО не отправлять. Так проверка
        # «дошли ли фото» отделена от траты денег (предложение владельца, 2026-08-06).
        from golden_label import _image_b64, IMG_STATS
        items = pool()
        t0 = time.time()
        done = [0]

        def _warm(it):
            _image_b64(it.get('img') or '')
            done[0] += 1
            if done[0] % 1000 == 0:
                el = time.time() - t0
                print(f"  {done[0]}/{len(items)} (отказов {IMG_STATS['fail']}), "
                      f'прошло {el/60:.0f} мин, осталось ~{el/done[0]*(len(items)-done[0])/60:.0f} мин',
                      flush=True)

        with cf.ThreadPoolExecutor(6) as ex:
            list(ex.map(_warm, items))
        got = IMG_STATS['ok'] + IMG_STATS['from_disk']
        print(f"скачано {got} из {len(items)}, отказов {IMG_STATS['fail']} "
              f"({IMG_STATS['fail']/max(len(items),1)*100:.1f}%), за {(time.time()-t0)/60:.0f} мин")
    elif '--ostatok' in a:
        # Z1671: сколько товаров боевой отбор ещё считает «нужно обогатить» (то же `todo(pool())` минус `--skip-file`). Только чтение: ни картинок, ни платного, ничего не пишет.
        print(f'ОСТАТОК: {len(_tolko_iz_fajla(_bez_propuskov(todo(pool()))))}')
    elif '--pool' in a:
        items = _tolko_iz_fajla(_bez_propuskov(todo(pool())))
        # W5 (аудит 10.08): переобогащение = свежая картинка. Кэш imgcache ключуется
        # URL'ом, и при подмене фото магазином по тому же URL модель вечно видела бы
        # старый снимок — сбрасываем кэш всем, кто идёт на переобогащение.
        import re as _re
        from golden_label import IMG_DIR as _IMGD
        _busted = 0
        for it in items:
            if it.get('img'):
                _p = os.path.join(_IMGD, _re.sub(r'[^A-Za-z0-9]', '_',
                                                 it['img'])[-90:] + '.jpg')
                if os.path.exists(_p):
                    os.remove(_p); _busted += 1
        if _busted:
            print(f'imgcache: сброшено {_busted} картинок переобогащаемых')
        if '--limit' in a and '--only-file' not in a:      # Z1685: список назван явно — «порции» по категориям его не режут
            n = int(a[a.index('--limit') + 1])
            tiers = ahead_tiers()   # Z490, рубильник ВЫКЛ → []
            if tiers:
                items = pick_ahead(items, n, bank_unenriched(), tiers)
                print(f'порция {len(items)}: банки, затем ближе к готовой модели (хеш+вырезка {len(tiers[0])}, ждут обогащения {len(tiers[1])})')
            else:
                items, nb, ncat, per = daily_pick(items, n, bank_unenriched())
                print(f'пилот: {len(items)} товаров — необогащённых из банков комплектов {nb}, '
                      f'остальные из {ncat} категорий, примерно по {per}')
        if '--sets-roles' in a:
            # Роли, которые сборщик комплектов реально использует. Шкафы-купе и «другое» в
            # гостиную не идут — платить за их фотографии незачем (6 423 товара, 4.4 $).
            keep = {'диван', 'кресло', 'пуф', 'столик', 'тв-тумба', 'комод', 'стеллаж', 'витрина',
                    'стенка', 'стол обеденный', 'стул', 'камин', 'кашпо', 'торшер', 'ковёр',
                    'лампа', 'люстра', 'ваза', 'статуэтка', 'плед', 'подушка', 'растение',
                    'зеркало', 'полка', 'часы', 'шторы', 'бра'}
            rows = sql("select shop_mid, external_id, payload->'model'->>'role' "
                       "from product_enrichment where payload is not null")
            role_of = {}
            for line in rows.strip().split('\n'):
                f = line.split('\x1f')
                if len(f) >= 3:
                    role_of[(f[0], f[1])] = f[2]
            before = len(items)
            items = [it for it in items
                     if role_of.get((str(it['mid']), it['eid']), 'диван') in keep]
            print(f'по ролям комплектов: {len(items)} из {before}')
        print(f'к обогащению: {len(items)}')
        if not items:
            return
        run_batch(items) if '--batch' in a else run_sync(items)
    elif '--redo-desc' in a:
        # Перегон карточек, где в промпт уходил негодный текст (шаблон магазина, инструкция,
        # обрывок). Замер на 150 таких карточек: подтип меняется у 9%, роль у 2%, стиль на две
        # ступени у 5%. Подтип задаёт жёсткие правила размеров, поэтому перегон оправдан
        # (замечание владельца, 2026-08-05).
        from desc_quality import classify as _dc
        items = [it for it in pool() if _dc(it.get('desc')) in ('duplicate', 'boilerplate', 'short')]
        print(f'перегон по негодным описаниям: {len(items)}')
        if items:
            run_batch(items) if '--batch' in a else run_sync(items)
    elif '--escalate' in a:
        # Уровень 3 только тем, кому сильная модель реально поможет: текст есть, размеры полные,
        # а роль или подтип спорны. Позициям с дырами в размерах эскалация бесполезна — модель
        # не восстанавливает сантиметры (замер 2026-08-05: из 2 284 слабых таких 2 143).
        ids = sql(f"""select shop_mid, external_id from product_enrichment
                     where not {PG.quality_ok('quality')} and payload is not null
                       and payload->'rules'->>'has_desc'='true'
                       and payload->'rules'->>'dims_quality'='полные'""")
        keys = {tuple(l.split('\x1f')) for l in ids.strip().split('\n') if l}
        items = [it for it in pool() if (str(it['mid']), it['eid']) in keys]
        # W5: дневной кап для крона — разовая добивка новичков (~3.2k), дальше капли
        if '--limit' in a:
            items = items[:int(a[a.index('--limit') + 1])]
        print(f'на эскалацию: {len(items)} товаров, модель {MODEL_STRONG}')
        if items:
            run_sync(items, MODEL_STRONG)
    elif '--sample' in a:
        n = int(a[a.index('--sample') + 1])
        all_items = todo(pool())
        # РОВНЫМ шагом по всему пулу, а не первые N: пул отсортирован по магазину, и «первые 60»
        # оказались светильниками одного магазина — замер по ним ничего не говорит о каталоге
        step = max(len(all_items) // max(n, 1), 1)
        items = all_items[::step][:n]
        print(f'к обогащению: {len(items)} (ровным шагом по пулу из {len(all_items)})')
        run_sync(items)
    else:
        print(__doc__)


def _selftest() -> int:
    import remlab_tmp  # временное селфтеста — на диске, не в /tmp; папка убирается при выходе (T-20261107-13)
    remlab_tmp.use('enrich-selftest')
    import tempfile
    bad = []

    def ok(name, cond):
        print(('  ok  ' if cond else '  FAIL ') + name)
        if not cond:
            bad.append(name)

    def mk(role, k):
        return {'mid': 1, 'eid': f'{role}{k}', 'role_feed': role}
    items = [mk('диван', k) for k in range(100)] + [mk('стул', k) for k in range(10)] + [mk('пуф', k) for k in range(5)]

    # старое правило (до 22.10) — для сверки «без банка ничего не меняется»
    def old(items, n):
        by: dict = {}
        for it in items:
            by.setdefault(it['role_feed'], []).append(it)
        per = max(n // max(len(by), 1), 1)
        picked = []
        for _r, lst in sorted(by.items()):
            picked += lst[::max(len(lst) // per, 1)][:per]
        return picked[:n]
    got, nb, _c, _p = daily_pick(items, 9, set())
    ok('без банка — та же порция, что раньше', got == old(items, 9) and nb == 0)
    bank = {'1:диван7', '1:диван55', '1:пуф4'}
    got, nb, _c, _p = daily_pick(items, 9, bank)
    keys = [f"{it['mid']}:{it['eid']}" for it in got]
    ok('товары банка взяты первыми, даже те, мимо которых шёл шаг по категории',
       keys[:3] == ['1:диван7', '1:диван55', '1:пуф4'] and nb == 3)
    ok('общий лимит не превышен, повторов нет', len(got) == 9 and len(set(keys)) == 9)
    ok('остаток лимита — по категориям', {it['role_feed'] for it in got[3:]} == {'диван', 'стул', 'пуф'})
    got, nb, _c, _p = daily_pick(items, 2, bank)
    ok('банк больше лимита — только банк, в пределах лимита', len(got) == 2 and nb == 2)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'b.json')
        json.dump([{'items': {'sofa': {'mid': 5, 'eid': 'x'}, 'rug': None}}, {'items': {'pouf': {'mid': '6', 'eid': 'y'}}}],
                  open(p, 'w'))
        ok('SKU банка читаются, пустые слоты пропускаются', bank_skus([p]) == {'5:x', '6:y'})
        ok('нет файла банка — WARN, не падение', bank_skus([os.path.join(d, 'nope.json'), p]) == {'5:x', '6:y'})
        # T-20261104-10: `sets3.next.keep.json` (словарь удержания bank_keep) под маской `sets3.next*.json` ронял шаг 11 ночей
        kp = os.path.join(d, 'sets3.next.keep.json')
        json.dump({'cells': {'s1/sofa': {'selection_hash': 'h'}}, 'stats': {}, 'updated_at': 'x', 'version': 1}, open(kp, 'w'))
        ok('служебный словарь рядом с кандидатом (keep) — пропущен, не падение', bank_skus([p, kp], globbed={kp}) == {'5:x', '6:y'})
        ok('явный путь не в формате банка — тоже не падение (WARN)', bank_skus([kp, p]) == {'5:x', '6:y'})
        wp = os.path.join(d, 'wrapped.json')
        json.dump({'sets': [{'items': {'tv': {'mid': 7, 'eid': 'z'}, 'x': 'строка'}}, 'мусор']}, open(wp, 'w'))
        ok('обёртка {"sets": [...]} читается; строки вместо комплекта/слота пропускаются', bank_skus([wp]) == {'7:z'})
        sd = os.path.join(d, 'scan')
        os.makedirs(sd)
        for f, v in (('sets3.json', [{'items': {'a': {'mid': 1, 'eid': 'l'}}}]), ('sets3.next.json', [{'items': {'b': {'mid': 2, 'eid': 'n'}}}]),
                     ('sets3.next.keep.json', {'cells': {}, 'stats': {}})):
            json.dump(v, open(os.path.join(sd, f), 'w'))
        global HERE
        here0, HERE = HERE, sd
        try:
            ok('маска по папке: живой + кандидат, keep рядом не роняет', bank_skus() == {'1:l', '2:n'})
        finally:
            HERE = here0
    print('FAIL' if bad else 'OK')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(_selftest()) if '--selftest' in sys.argv else main()
