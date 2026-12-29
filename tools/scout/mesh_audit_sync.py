#!/usr/bin/env python3
"""Мост DEV ↔ /lab/mesh-audit (ручная приёмка мешей владельцем): минутный тик.

Что делает один тик (под `flock`, лёгкий — заливка партии живёт в ОТДЕЛЬНОМ процессе):
  1. pull — решения владельца курсором `after_id`. Каждое применяется ОДНОЙ транзакцией на DEV:
     ledger (`mesh_rework_requests.prod_decision_id` unique) → вердикт поколению → ревизия в
     `owner_reject`/`replace_needed` только при CAS «текущее поколение = отвергнутое» → отвязка
     от карточки товара (меш выходит из сетов сразу) → sidecar `owner_reject.json` для старых
     читателей. Курсор двигается ТОЛЬКО после успешной транзакции; неизвестное поколение —
     повтор, а через полчаса — `blocked` с текстом, но не молчаливый пропуск. Комментарий
     владельца («что не так», необязательный) — в sidecar и в журнал решений `mesh_decisions`
     (поле `note`); отмена клика дописывает туда `cleared` того же поколения.
  2. push — текущие поколения (одна карточка на товар) и ACK статусов переделок
     (`applied → queued → done | blocked`). Отправляется только то, что изменилось с прошлого тика.
  3. партии — запрошенную партию отдаём публикатору (свой процесс, свой замок); отслужившую
     он же удаляет после grace (`--cleanup`).

Секреты: MESH_REVIEW_MACHINE_TOKEN / MESH_REVIEW_URL из окружения или ~/.config/remlab/env
(как у mesh_review_sync.py; значения — только в _secrets/ACCESS.md и на сервере).

  ~/venvs/scout/bin/python mesh_audit_sync.py --tick     # крон раз в минуту под flock
  ~/venvs/scout/bin/python mesh_audit_sync.py --push     # только список
  ~/venvs/scout/bin/python mesh_audit_sync.py --pull     # только решения
  MESH_REVIEW_PULL=1 ... --marks                          # «Проверен»/«Не брак» (по умолчанию выкл.); --marks --proba — проба без записи
  python3 mesh_audit_sync.py --selftest                  # комментарий: sidecar, журнал, отмена — без сети и базы
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mesh_photo as MP  # noqa: E402 — ЕДИНОЕ правило выбора фото меша (ADR-0452)
STATE_DIR = os.path.expanduser('~/scout-scenes/mesh-audit')
CURSOR = os.path.join(STATE_DIR, 'decisions.cursor')
PUSH_STATE = os.path.join(STATE_DIR, 'push-state.json')
STUCK = os.path.join(STATE_DIR, 'decision-stuck.json')
POSTERS = os.path.join(STATE_DIR, 'posters')
POSTERS_HD = os.path.join(STATE_DIR, 'posters-hd')   # снимки 1024 для увеличения на /lab/mesh-check (T-20261112-118)
STUCK_S = 1800
PIPELINE_VERSION = os.environ.get('PIPELINE_VERSION', 'v1')
KNOWN_VERDICTS = ('redo', 'replace_needed')   # то, что умеет `apply_decision`; «Проверен»/«Не брак» идут отдельным путём `pull_marks`
MARKS_CURSOR = os.path.join(STATE_DIR, 'marks.cursor')

from mesh_queue import db, q  # noqa: E402


# ---------------------------------------------------------------- прод API

def _env() -> tuple[str, str]:
    cfg = os.path.expanduser('~/.config/remlab/env')
    if os.path.exists(cfg):
        for ln in open(cfg):
            if '=' in ln and not ln.strip().startswith('#'):
                k, v = ln.strip().split('=', 1)
                os.environ.setdefault(k, v)
    url = os.environ.get('MESH_REVIEW_URL', 'https://remont-lab.online')
    tok = os.environ.get('MESH_REVIEW_MACHINE_TOKEN', '')
    if not tok:
        raise SystemExit('нет MESH_REVIEW_MACHINE_TOKEN (см. _secrets/ACCESS.md)')
    return url.rstrip('/'), tok


def api(method: str, path: str, body: dict | None = None) -> dict:
    url, tok = _env()
    req = urllib.request.Request(url + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': f'Bearer {tok}', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def _atomic_write(path: str, text: str) -> None:
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _load_json(path: str, default):
    try:
        return json.load(open(path, encoding='utf-8'))
    except (OSError, ValueError):
        return default


# ---------------------------------------------------------------- pull: решения владельца

def apply_decision(d: dict) -> str:
    """Применить решение одной транзакцией. Возвращает статус для ACK: applied | blocked.
    Бросает, если поколение неизвестно — вызывающий решает, ждать или блокировать."""
    gk, sku, verdict, did = d['generationKey'], d['sku'], d['verdict'], int(d['id'])
    if verdict not in KNOWN_VERDICTS:      # раньше любой вердикт кроме redo считался «нужна замена» и ОТВЯЗЫВАЛ модель (проект a5w2 Z259 §0 п.2)
        raise ValueError(f'неизвестный вердикт {verdict!r}: решение не применено (известны {", ".join(KNOWN_VERDICTS)})')
    rows = db(f"select path, source_sha, pipeline_version from mesh_generations where generation_key={q(gk)}")
    if not rows or len(rows[0]) not in (2, 3):
        raise LookupError(f'поколение {gk} неизвестно на DEV')
    path, sha16 = rows[0][:2]
    # Z251 П1: версия конвейера — из СТРОКИ поколения (Hunyuan `v1`, конвейер к1 `k1v1`), не из константы: иначе вердикт по к1 ищет
    # ревизию `…|v1` и не находит свою. Пустая — как раньше (`PIPELINE_VERSION`).
    pl = (rows[0][2] if len(rows[0]) > 2 else '') or PIPELINE_VERSION
    rk = f'{sku}|{sha16}|{pl}'
    rev_status = 'owner_reject' if verdict == 'redo' else 'replace_needed'
    sql = ['begin;']
    # Z251 П2: заявка на переделку (платная Salad-генерация Hunyuan) — только для поколения Hunyuan; переделку к1 решает дорога к1
    if verdict == 'redo' and pl == PIPELINE_VERSION:
        sql.append(f"insert into mesh_rework_requests (prod_decision_id, sku, source_sha, pipeline_version, "
                   f"rejected_generation_key, manual_attempt_no) values ({did}, {q(sku)}, {q(sha16)}, "
                   f"{q(pl)}, {q(gk)}, {int(d['manualAttemptNo'])}) "
                   f"on conflict (prod_decision_id) do nothing;")
    sql.append(f"update mesh_generations set owner_verdict={q(verdict)}, owner_decision_id={did}, "
               f"owner_verdict_at=now(), owner_review=null, owner_review_at=null, owner_review_mark_id=null, "   # «ок» → «брак»: прежняя отметка не остаётся (Z177-n99в 2б-1)
               f"updated=now() where generation_key={q(gk)} "
               f"and (owner_verdict is null or owner_decision_id={did});")
    sql.append(f"update asset_revisions set status={q(rev_status)}, rejected_reason='owner', updated=now() "
               f"where revision_key={q(rk)} and current_generation_key={q(gk)};")
    sql.append(f"update products set mesh_uri=null, mesh_at=null, mesh_revision_key=null, "
               f"mesh_generation_key=null, mesh_status='rejected' "
               f"where shop_mid||':'||external_id={q(sku)} "
               f"and (mesh_generation_key={q(gk)} or mesh_generation_key is null);")
    sql.append('commit;')
    db('\n'.join(sql))
    note = (d.get('comment') or '').strip()
    try:      # sidecar для gallery_build/topview_render — атомарно, маленький файл, без удалений
        _atomic_write(os.path.join(path, 'owner_reject.json'),
                      json.dumps({'decision_id': did, 'verdict': verdict, 'at': time.strftime('%Y-%m-%dT%H:%M:%S'),
                                  **({'comment': note} if note else {})}, ensure_ascii=False))
    except OSError as e:
        print(f'  sidecar не записан для {gk}: {e}', flush=True)
    journal(sku, verdict, f'решение {did}' + (f'; {pl}: ревизия отвергнута, заявка на переделку Hunyuan не поставлена'
                                              if verdict == 'redo' and pl != PIPELINE_VERSION else ''), gk, note)
    return 'applied'


def journal(sku: str, decision: str, what: str, gk: str, note: str = '') -> None:
    """Решение владельца — в журнал `mesh_decisions` (там его читает разбор `--comments`). Повтор после сбоя тика даёт
    одинаковую строку — безвредно: последнее решение побеждает. Сбой записи не валит тик — WARN в лог крона."""
    import mesh_decisions as MD
    try:
        MD.record(sku, decision, f'{MD.AUDIT_SOURCE}, {what}', generation_key=gk, note=note)
    except (OSError, ValueError) as e:
        print(f'WARN:mesh_audit_sync: журнал решений не дописан ({sku}, {what}): {e}', flush=True)


def pull() -> int:
    after = _cursor()
    r = api('GET', f'/api/lab/mesh-audit/decisions?after_id={after}')
    n, acks = 0, []
    stuck = _load_json(STUCK, {})
    for d in r.get('decisions', []):
        try:
            st = apply_decision(d)
        except LookupError as e:
            key = str(d['id'])
            first = stuck.setdefault(key, time.time())
            _atomic_write(STUCK, json.dumps(stuck))
            if time.time() - first < STUCK_S:
                print(f'  решение {key}: {e} — жду (повторю следующим тиком)', flush=True)
                break                    # курсор не двигаем: следующие решения подождут
            st = 'blocked'
            acks.append({'sku': d['sku'], 'reworkStatus': 'blocked', 'error': str(e)[:160]})
            print(f'  решение {key}: {e} — полчаса без поколения, blocked', flush=True)
        except ValueError as e:          # неизвестный вердикт: не применяем и не вешаем очередь — blocked с текстом, курсор идёт дальше
            acks.append({'sku': d['sku'], 'reworkStatus': 'blocked', 'error': str(e)[:160]})
            print(f'  решение {d["id"]}: {e}', flush=True)
        else:
            acks.append({'sku': d['sku'], 'reworkStatus': st})
        _atomic_write(CURSOR, str(d['id']))     # курсор — после применения
        stuck.pop(str(d['id']), None)
        n += 1
    if acks:
        api('POST', '/api/lab/mesh-audit/items', {'acks': acks})
    if n:
        print(f'[audit] применено решений: {n}', flush=True)
    return n


def _cursor(path: str = CURSOR) -> int:
    try:
        return int(open(path).read().strip() or 0)
    except (OSError, ValueError):
        return 0


CANCEL_CURSOR = os.path.join(STATE_DIR, 'cancellations.cursor')


def revert_decision(c: dict) -> None:
    """Откат случайного клика одной транзакцией: инбокс, вердикт поколения, статус ревизии,
    привязка товара (переделает `mesh_bind`), sidecar. Ничего не удаляется, кроме нашей же
    строки инбокса и нашего же sidecar-файла."""
    gk, sku, did = c['generationKey'], c['sku'], int(c['decisionId'])
    rows = db(f"select path from mesh_generations where generation_key={q(gk)}")
    db('\n'.join([
        'begin;',
        f"delete from mesh_rework_requests where prod_decision_id={did} and status in ('requested','blocked');",
        f"update mesh_rework_requests set status='cancelled', updated=now() where prod_decision_id={did} and status<>'done';",
        f"update mesh_generations set owner_verdict=null, owner_decision_id=null, owner_verdict_at=null, "
        f"owner_review=null, owner_review_at=null, owner_review_mark_id=null, updated=now() "
        f"where generation_key={q(gk)} and owner_decision_id={did};",
        f"update asset_revisions set status='generated', rejected_reason=null, updated=now() "
        f"where sku={q(sku)} and current_generation_key={q(gk)} and status in ('owner_reject','replace_needed');",
        'commit;']))
    if rows and rows[0]:
        try:
            os.remove(os.path.join(rows[0][0], 'owner_reject.json'))
        except OSError:
            pass
    journal(sku, 'cleared', f'отмена решения {did}', gk)


def pull_cancellations() -> int:
    r = api('GET', f'/api/lab/mesh-audit/cancellations?after_id={_cursor(CANCEL_CURSOR)}')
    n = 0
    for c in r.get('cancellations', []):
        revert_decision(c)
        _atomic_write(CANCEL_CURSOR, str(c['id']))
        n += 1
    if n:
        import mesh_bind
        mesh_bind.bind_ready()          # товар снова привязан к своему мешу
        print(f'[audit] отменено решений: {n}', flush=True)
    return n


# ---------------------------------------------------------------- pull: «Проверен» / «Не брак» (Z177-n59и, проект a5w2 Z259)

def review_enabled() -> bool:
    """Выключатель: по умолчанию ВЫКЛ — пока директор не посмотрит `--marks --proba` на живом курсоре."""
    return os.environ.get('MESH_REVIEW_PULL', '0') == '1'


def release_queued(gk: str, sku: str) -> str:
    """Владелец снял брак, пока переделка стояла в очереди: откатываем её тем же `revert_decision`, что отмену клика, но только пока она не началась
    (`requested`/`queued`) и нового поколения у товара ещё нет. Иначе — `too_late`: модель уже заменена или волна взяла задание, старую не воскрешаем.
    Возвращает ACK для прода: cancelled | too_late. Повтор после сбоя безвреден (уже `cancelled` — снова `cancelled`)."""
    rows = db(f"select prod_decision_id, status from mesh_rework_requests where rejected_generation_key={q(gk)} order by id desc limit 1")
    if not rows or len(rows[0]) != 2:
        return 'too_late'
    did, status = rows[0]
    if status == 'cancelled':
        return 'cancelled'
    newer = db(f"select count(*) from mesh_generations n join mesh_generations o on o.generation_key={q(gk)} "
               f"where n.sku=o.sku and n.generated_at > o.generated_at")
    if status not in ('requested', 'queued') or (newer and newer[0] and int(newer[0][0]) > 0):
        return 'too_late'
    revert_decision({'generationKey': gk, 'sku': sku, 'decisionId': int(did)})
    return 'cancelled'


def apply_review(m: dict) -> str | None:
    """Отметка «ок» из журнала проверки → `mesh_generations.owner_review` (accepted | not_defect). НЕ трогает вердикт, ревизию и привязку модели:
    «принял» — не отказ. На отвергнутое поколение (есть `owner_verdict`) отметка не пишется. Отметки «брак»/«снять» идут прежним путём
    (/decisions, /cancellations) — здесь None. Возвращает ACK для прода (при снятии брака в очереди) или None."""
    if m.get('mark') != 'ok':
        return None
    gk, sku, mid = m['generationKey'], m['sku'], int(m['id'])
    ack = release_queued(gk, sku) if m.get('reason') == 'release_requested' else None
    review = 'not_defect' if m.get('wasBad') else 'accepted'
    db(f"update mesh_generations set owner_review={q(review)}, owner_review_at=now(), owner_review_mark_id={mid}, updated=now() "
       f"where generation_key={q(gk)} and owner_verdict is null and (owner_review_mark_id is null or owner_review_mark_id < {mid});")
    return ack


def pull_marks(proba: bool = False) -> int:
    """Курсор `marks.cursor`, под выключателем MESH_REVIEW_PULL=1. `proba` — только печать «применил бы», ни базы, ни курсора, ни ACK."""
    if not (review_enabled() or proba):
        return 0
    r = api('GET', f'/api/lab/mesh-audit/marks?after_id={_cursor(MARKS_CURSOR)}')
    n, released = 0, 0
    for m in r.get('marks', []):
        if proba:
            kind = ('не брак' if m.get('wasBad') else 'проверен') if m.get('mark') == 'ok' else f"({m.get('mark')} — прежний путь)"
            rel = ', снятие брака в очереди' if m.get('reason') == 'release_requested' else ''
            print(f"  [proba] отметка {m['id']} {m['sku']} {m['generationKey'][:24]}: применил бы {kind}{rel}", flush=True)
            n += 1
            continue
        ack = apply_review(m)                  # сбой — наружу: курсор не двигается, тик повторит
        if ack:
            api('POST', '/api/lab/mesh-audit/items', {'acks': [{'sku': m['sku'], 'reworkStatus': ack}]})
            released += 1 if ack == 'cancelled' else 0
        _atomic_write(MARKS_CURSOR, str(m['id']))
        n += 1
    if released:
        import mesh_bind
        mesh_bind.bind_ready()                 # товар снова привязан к своему мешу
    if n:
        print(f"[audit] {'проба: применил бы' if proba else 'применено'} отметок: {n}", flush=True)
    return n


# ---------------------------------------------------------------- push: карточки и ACK

def variants_note(rep_name: str, variant_names: list[str]) -> str | None:
    """«+4 варианта: Белый · Латте · Терракотовый · Оливковый» — из имён вариантов остаются
    слова, которых нет в имени представителя (цвет/ткань)."""
    if not variant_names:
        return None
    base = set((rep_name or '').lower().split())
    tails = []
    for vn in variant_names:
        t = ' '.join(w for w in vn.split() if w.lower() not in base)
        tails.append(t or vn)
    n = len(variant_names)
    word = 'вариант' if n % 10 == 1 and n % 100 != 11 else 'варианта' if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 'вариантов'
    return f'+{n} {word}: ' + ' · '.join(tails[:8]) + (' …' if n > 8 else '')


def current_items() -> list[dict]:
    """Одна карточка на товар: текущее поколение + карточка товара + свежесть фото + постер.

    Роли, которым меш не положен по канону (`rules/asset-strategies.json`: ковры, пледы, шторы…
    идут вклейкой), на страницу НЕ попадают — даже если пилотный меш лежит на диске (владелец
    05.09: «ковры не показывай»). Их sku уходят в `retire`, и прод удаляет карточки."""
    import asset_strategy as AS
    from mesh_audit_posters import poster_name
    rows = db("""
      with cur as (
        select distinct on (g.sku) g.sku, g.generation_key, g.source_sha, g.seed, g.generated_at, g.glb_sha
          from mesh_generations g where g.pipeline_version = """ + q(PIPELINE_VERSION) + """
         order by g.sku, g.generated_at desc, g.generation_key desc),
      att as (select sku, count(*) as n, min(generated_at) as first_at from mesh_generations
               where pipeline_version = """ + q(PIPELINE_VERSION) + """ group by sku)
      select c.sku, c.generation_key, c.source_sha, c.seed, to_char(c.generated_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
             att.n, to_char(att.first_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
             coalesce(p.cat_role,''), regexp_replace(coalesce(p.name,''), E'[\\n\\r\\x1f]', ' ', 'g'),
             coalesce(""" + MP.photo_sql('p') + """, ''),
             case when pc.source_sha is null then 'unknown'
                  when pc.source_sha like c.source_sha||'%' then 'fresh' else 'stale' end,
             coalesce((select string_agg(regexp_replace(coalesce(v.name,''), E'[\\n\\r\\x1f]', ' ', 'g'), '\x1e' order by v.name)
                         from products v where v.mesh_family_rep = c.sku
                          and v.shop_mid||':'||v.external_id <> c.sku), ''),
             case when p.external_id is null then 'gone' else '' end
        from cur c
        join att on att.sku = c.sku
        left join products p on p.shop_mid||':'||p.external_id = c.sku
        left join product_photo_current pc on pc.sku = c.sku
       -- ОДИН МЕШ НА МОДЕЛЬ (владелец 05.09): на странице только представители семейств
       where coalesce(p.mesh_family_rep, c.sku) = c.sku
       order by att.first_at, c.sku""")
    out = []
    for r in rows:
        if len(r) != 13:
            continue
        sku, gk, sha16, seed, gen_at, n, _first, role, name, img, fresh, variants, gone = r
        # ТОВАРА НЕТ В КАТАЛОГЕ (T-20261113-05): ни названия, ни раздела, ни фото — проверять нечего; карточка уходит в `retire`
        # (прод не снимает карточку с решением, отметкой или комментарием — `repo-items.ts:retireItems`)
        if gone or AS.strategy(role or None) != 'hunyuan3d':
            continue
        poster = poster_name(gk)
        item = {'sku': sku, 'generationKey': gk, 'revisionKey': f'{sku}|{sha16}|{PIPELINE_VERSION}',
                'role': role or None, 'name': name or None, 'imageUrl': img or None,
                'posterUrl': f'/test/mesh-audit/posters/{poster}' if os.path.exists(os.path.join(POSTERS, poster)) else None,
                'posterHdUrl': f'/test/mesh-audit/posters-hd/{poster}' if os.path.exists(os.path.join(POSTERS_HD, poster)) else None,
                'modelPath': f'{sku.replace(":", "_", 1)}/model.glb',
                'seed': int(seed), 'attempt': int(n), 'generatedAt': gen_at, 'photoStale': fresh == 'stale',
                'variantsNote': variants_note(name, variants.split('\x1e') if variants else [])}
        # Zod на проде: `optional()` принимает отсутствие ключа, но не null — пустое не отправляем
        out.append({k: v for k, v in item.items() if v is not None})
    return out


def rework_acks() -> list[dict]:
    """Переход queued → done: поколение с зарезервированным seed появилось на диске."""
    db("""update mesh_rework_requests r set status='done', updated=now()
           where r.status in ('queued','requested') and r.next_seed is not null
             and exists (select 1 from mesh_generations g where g.sku=r.sku and g.seed=r.next_seed)""")
    return [{'sku': r[0], 'reworkStatus': r[1], **({'error': r[2]} if r[2] else {})}
            for r in db("select sku, status, coalesce(error,'') from mesh_rework_requests "
                        "where status in ('queued','done','blocked')") if len(r) == 3]


def push() -> int:
    state = _load_json(PUSH_STATE, {'items': {}, 'acks': {}})
    items = current_items()
    changed = [it for it in items if state['items'].get(it['sku']) != json.dumps(it, sort_keys=True, ensure_ascii=False)]
    acks = [a for a in rework_acks() if state['acks'].get(a['sku']) != a['reworkStatus']]
    # Карточки, которые раньше отправляли, а теперь не показываем (роль без меша, товар исчез)
    retire = sorted(set(state['items']) - {it['sku'] for it in items})
    for i in range(0, len(retire), 400):        # ручка принимает до 500 за раз
        chunk = retire[i:i + 400]
        r = api('POST', '/api/lab/mesh-audit/items', {'retire': chunk})
        # Забываем sku только когда прод ПОДТВЕРДИЛ, что умеет retire (ключ в ответе): старая
        # версия ручки молча отбрасывает неизвестное поле, и карточки остались бы навсегда.
        if 'retired' in r:
            for sku in chunk:
                state['items'].pop(sku, None)
            _atomic_write(PUSH_STATE, json.dumps(state, ensure_ascii=False))
            print(f'[audit] снято карточек: {r["retired"]} из {len(chunk)} (вариант семейства / роль без меша / товара нет)', flush=True)
    sent = 0
    for i in range(0, len(changed), 300):
        chunk = changed[i:i + 300]
        api('POST', '/api/lab/mesh-audit/items', {'items': chunk})
        for it in chunk:
            state['items'][it['sku']] = json.dumps(it, sort_keys=True, ensure_ascii=False)
        sent += len(chunk)
        _atomic_write(PUSH_STATE, json.dumps(state, ensure_ascii=False))
    if acks:
        api('POST', '/api/lab/mesh-audit/items', {'acks': acks})
        for a in acks:
            state['acks'][a['sku']] = a['reworkStatus']
        _atomic_write(PUSH_STATE, json.dumps(state, ensure_ascii=False))
    if sent or acks:
        print(f'[audit] отправлено карточек: {sent} (всего {len(items)}), ACK переделок: {len(acks)}', flush=True)
    return sent


# ---------------------------------------------------------------- партии

def serve_batches() -> None:
    st = api('GET', '/api/lab/mesh-audit/batch')
    pend = st.get('pending')
    py = sys.executable
    pub = os.path.join(HERE, 'mesh_audit_publish.py')
    # Сначала уборка (короткая, под тем же замком), потом заливка: иначе только что запущенный
    # публикатор проигрывал замок уборке и выходил с «уже работает», а партия зависала в requested.
    if st.get('retiring'):
        subprocess.run([py, pub, '--cleanup'], capture_output=True, text=True, timeout=600)
    if pend and pend.get('status') == 'requested':
        # публикатор — отдельный процесс со своим замком; тик его не ждёт
        subprocess.Popen([py, pub, '--token', pend['token'], '--batch', str(pend['batch'])],
                         stdout=open(os.path.join(STATE_DIR, 'publish.log'), 'a'), stderr=subprocess.STDOUT,
                         start_new_session=True)
        print(f'[audit] партия {pend["batch"]} отдана публикатору ({pend["token"]})', flush=True)


def publish_posters() -> None:
    """Инкрементальный rsync постеров (секунда-две, когда нового нет): карточка получает
    `posterUrl`, как только файл есть локально, — на проде он должен появиться тем же тиком."""
    for local, remote in ((POSTERS, 'posters'), (POSTERS_HD, 'posters-hd')):
        if not os.path.isdir(local):
            continue
        r = subprocess.run(['rsync', '-aq', '-e', 'ssh -p 22222 -o BatchMode=yes -o ConnectTimeout=20',
                            local + '/', f'root@89.167.127.0:/opt/remlab/test/mesh-audit/{remote}/'],
                           capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            print(f'[audit] {remote} не синхронизированы: {r.stderr.strip()[-160:]}', flush=True)


def tick() -> None:
    """Шаги независимы: упавший pull (например, 502 во время деплоя прода) не должен отменять
    публикацию постеров и обслуживание партии — каждый шаг ловит своё и жалуется в лог."""
    os.makedirs(STATE_DIR, exist_ok=True)
    for step in (pull, pull_cancellations, pull_marks, publish_posters, push, serve_batches):
        try:
            step()
        except Exception as e:  # noqa: BLE001 — следующий тик повторит; молчать нельзя
            print(f'[audit] {step.__name__}: {type(e).__name__}: {str(e)[:160]}', flush=True)


def _selftest() -> int:
    """Комментарий владельца проходит мост: sidecar и журнал `mesh_decisions` (поле `note`), пустой — без `note`, ACK как
    раньше, курсор после применения; отмена дописывает `cleared` того же поколения и разбор её не считает. Сеть и база —
    заглушки, файлы — во временной папке."""
    import remlab_tmp  # временное селфтеста — на диске, не в /tmp; папка убирается при выходе (T-20261107-13)
    remlab_tmp.use('mesh_audit_sync-selftest')
    import tempfile
    import types
    import mesh_decisions as MD
    global db, api, STATE_DIR, CURSOR, CANCEL_CURSOR, STUCK
    bad = 0

    def ok(name, cond, extra=''):
        nonlocal bad
        print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
        bad += 0 if cond else 1
    keep = (db, api, STATE_DIR, CURSOR, CANCEL_CURSOR, STUCK, MD.LOG, sys.modules.get('mesh_bind'))
    with tempfile.TemporaryDirectory() as td:
        gens = {g: os.path.join(td, g) for g in ('g1', 'g2')}
        for d in gens.values():
            os.makedirs(d)
        STATE_DIR, MD.LOG = td, os.path.join(td, 'decisions.jsonl')
        CURSOR, CANCEL_CURSOR, STUCK = (os.path.join(td, n) for n in ('c', 'cc', 'stuck.json'))
        sql_log, posted = [], []

        def fake_db(sql):
            sql_log.append(sql)
            for g, path in gens.items():
                if f"generation_key='{g}'" in sql and sql.startswith('select'):
                    return [[path, 'sha16']] if 'source_sha' in sql else [[path]]
            return []
        feed = {'decisions': [
            {'id': 11, 'sku': 'm:1', 'generationKey': 'g1', 'verdict': 'redo', 'manualAttemptNo': 1, 'comment': 'фото не дорезалось'},
            {'id': 12, 'sku': 'm:2', 'generationKey': 'g2', 'verdict': 'replace_needed', 'manualAttemptNo': 3, 'comment': None}],
            'cancellations': [{'id': 1, 'decisionId': 11, 'sku': 'm:1', 'generationKey': 'g1', 'verdict': 'redo'}]}

        def fake_api(method, path, body=None):
            if method == 'POST':
                posted.append(body)
                return {}
            return {k: v for k, v in feed.items() if k in path}
        db, api = fake_db, fake_api
        sys.modules['mesh_bind'] = types.SimpleNamespace(bind_ready=lambda: None)
        n = pull()
        side = json.load(open(os.path.join(gens['g1'], 'owner_reject.json'), encoding='utf-8'))
        side2 = json.load(open(os.path.join(gens['g2'], 'owner_reject.json'), encoding='utf-8'))
        ok('два решения применены, курсор — на последнем', n == 2 and _cursor(CURSOR) == 12)
        ok('sidecar несёт комментарий; без комментария — без поля', side.get('comment') == 'фото не дорезалось' and 'comment' not in side2,
           (side, side2))
        ok('ACK — как раньше (applied обоим)', posted and [a['reworkStatus'] for a in posted[0]['acks']] == ['applied', 'applied'], posted)
        recs = MD._log()
        ok('журнал: обе записи с поколением и источником приёмки; note — только у первой',
           len(recs) == 2 and recs[0].get('note') == 'фото не дорезалось' and 'note' not in recs[1]
           and all(r['source'].startswith(MD.AUDIT_SOURCE) and r['generation_key'] for r in recs), recs)
        ok('разбор видит комментарий', MD.summarize(recs, {}, '2000-01-01')['n'] == 1)
        pull_cancellations()
        recs = MD._log()
        ok('отмена: в журнал дописан cleared того же поколения, прошлое не тронуто',
           len(recs) == 3 and recs[2]['decision'] == 'cleared' and recs[2]['generation_key'] == 'g1', recs)
        ok('отмена: комментарий ушёл вместе с решением — разбор его не считает', MD.summarize(recs, {}, '2000-01-01')['n'] == 0)
        ok('отмена: решение по товару снято (журнал)', 'm:1' not in MD.latest(recs, {'m:1': 'g1', 'm:2': 'g2'}))
        # карточки: товар исчез из каталога — не на странице (T-20261113-05)
        row = ['m:5', 'g5', 'sha16', '0', '2026-11-13T00:00:00Z', '1', '2026-11-13T00:00:00Z', 'диван', 'Диван Тест', 'http://img', 'fresh', '']
        cards_db = [row + [''], ['m:6', 'g6', 'sha16', '0', '2026-11-13T00:00:00Z', '1', '2026-11-13T00:00:00Z', '', '', '', 'unknown', '', 'gone']]
        db = lambda sql: cards_db if 'mesh_family_rep' in sql else []  # noqa: E731
        cards = current_items()
        ok('карточки: товара нет в каталоге — карточки нет; есть — на месте', [c['sku'] for c in cards] == ['m:5'], cards)
    db, api, STATE_DIR, CURSOR, CANCEL_CURSOR, STUCK, MD.LOG, mb = keep
    if mb is None:
        sys.modules.pop('mesh_bind', None)
    else:
        sys.modules['mesh_bind'] = mb
    print(f'mesh_audit_sync selftest: ошибок {bad}')
    return 1 if bad else 0


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(_selftest())
    if '--tick' in sys.argv:
        tick()
    elif '--push' in sys.argv:
        os.makedirs(STATE_DIR, exist_ok=True)
        push()
    elif '--pull' in sys.argv:
        os.makedirs(STATE_DIR, exist_ok=True)
        pull()
    elif '--marks' in sys.argv:          # отметки «Проверен»/«Не брак»; --proba — только показать, что применил бы (работает и при MESH_REVIEW_PULL=0)
        os.makedirs(STATE_DIR, exist_ok=True)
        pull_marks(proba='--proba' in sys.argv)
    else:
        print(__doc__)
