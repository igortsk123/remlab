#!/usr/bin/env python3
"""СНИМОК «Каталог → Магазины» для кабинета владельца (Z177-n59, c3 №7 для c2 №3; макет согласован владельцем TG 656).

Зачем. Таблицы каталога живут только в `remlab-devdb` на pakardev; прод-сайт их не читает. Этот скрипт раз в час / раз в сутки
пишет готовые JSON-файлы, а ручки `/api/admin/magaziny…` читают файлы (как счётчик Salad/Clore → `salad-clore.json`).

ТОЛЬКО ЧТЕНИЕ: два запроса `select` в транзакции `read only`; в базу ничего не пишется, платных вызовов нет, сеть не трогается.
Единый источник «где стоит товар и почему» — `vedomost.classify` (Z184, этапы 1–10); здесь он лишь переводится на пять стадий экрана
и русские фразы. Своих правил «годен» скрипт не придумывает: четыре состояния считаются из итога ведомости (см. `sostoyanie`).

Файлы (в `--papka`, запись атомарная: временный файл → `os.replace`):
  magaziny.json        — {sdelano, magaziny:[…], fidy:{mid:[запуски]}}            (час: --tolko-magaziny)
  tovary-<mid>.json    — {sdelano, mid, magazin, tovary:[…]}                       (сутки; по магазину, чтобы страница читала один файл)
  obrazec.json         — по N первых товаров каждого магазина (для разработки экрана без прода; --obrazec N)

Пять стадий пути в 3D (`stadii`, порядок владельца): 1 выбор · 2 загрузка (фото) · 3 габариты · 4 стили · 5 модель.
  знак: ok ✅ прошёл · fail ❌ не прошёл · wip ⏳ в работе · wait ○ не дошёл или ещё не начато · na — не нужна. Стадия идёт следом, только если предыдущая ok.
Поле `zamechanie` (с 29.12): у «модель есть» сюда уходит то, что у остальных `prichina` (она у «модель есть» пустая). Четыре состояния (`sostoyanie`): model_est «модель есть» · goden_net_modeli «годен, модели ещё нет» · ne_goden «не годен» (причина в `prichina`) · ne_nuzhna «модель не нужна».
  «Годен» = товар дошёл до стадии 5 (выбор, фото, габариты, стили пройдены), модель ещё не сделана/не в очереди — условие (2) ждёт слова №2.

  ~/venvs/scout/bin/python tools/scout/magaziny_snimok.py --papka ПАПКА [--tolko-magaziny] [--obrazec 50]
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'salad'))

import vedomost as VD  # noqa: E402  (единый источник «где стоит товар»)

GDESLON_ADRES = 'https://export.gdeslon.ru/uploads/exports/%s.xml.zip'    # как в refresh_daily.sh (хеши фидов — там же, в git)
PUSTO_PRAVILO = 'Пусто — у магазина нет ни одного активного товара; вместе с «Давно не обновлялся», если и последний забор старше %d дней' % 3
STILI_ORDER = ('сканди', 'современный', 'минимализм', 'лофт', 'неоклассика', 'джапанди')   # 6 стилей `tools/scout/styles.json`
ZAPUSK_UTC = (10, 40)   # `40 10 * * *` в crontab pakardev (refresh_daily.sh; зимой Лондон = UTC) — сверяет тест с infra/dev/crontab
FRAZY_STATUS = {'ok': 'Работает', 'karantin': 'Карантин', 'ustarel': 'Давно не обновлялся', 'net_zapuskov': 'Нет запусков'}


def porog_stilej() -> float:
    """`in_style_min` из профиля `rules/demo-swap.json` (тот же порог читают asset_coverage и compose_*); нет файла — 6,6 (значение на 29.12)."""
    def _find(o):
        if isinstance(o, dict):
            if 'in_style_min' in o:
                return o['in_style_min']
            for v in o.values():
                r = _find(v)
                if r is not None:
                    return r
        return None
    try:
        with open(os.path.join(HERE, 'rules', 'demo-swap.json'), encoding='utf-8') as f:
            v = _find(json.load(f))
        return float(v) if v is not None else 6.6
    except (OSError, ValueError, TypeError):
        return 6.6


STILI_POROG = porog_stilej()


def stili_tovara(sirye) -> dict:
    """`product_style_scores.scores` (jsonb-текст) → {стиль: балл 0–10, один знак}; пусто/битое → {} («нет данных», не нули)."""
    s = (sirye or '').strip()
    if not s or s in ('null', '{}'):
        return {}
    try:
        d = json.loads(s)
    except ValueError:
        return {}
    out = {}
    for k in STILI_ORDER:
        v = d.get(k) if isinstance(d, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = round(float(v), 1)
    return out


STALE_DAYS = 3        # последний успешный забор старше — статус «давно не обновлялся»
RUNS_KEEP = 60        # запусков фида на магазин в `fidy`

# ------------------------------------------------------------------ справочник «код → короткая фраза»
# Причины ведомости (`vedomost.classify`) — точное совпадение по части до «:».
FRAZY_VEDOMOST = {
    'feed_archived': 'в архиве', 'feed_missing': 'пропал из фида', 'feed_unknown': 'нет в фиде',
    'card_no_role': 'нет типа', 'card_no_photo_url': 'нет фото', 'card_no_price': 'нет цены',
    'enrichment_stale': 'описание устарело', 'enrichment_pending': 'ждёт описания', 'enrichment_none': 'ждёт описания',
    'dims_missing': 'нет габаритов', 'stock_out': 'нет в наличии', 'stock_unconfirmed': 'наличие не проверено',
    'photo_not_cut': 'ждёт вырезки', 'photo_not_assessed': 'ждёт оценки фото',
    'photo_too_small': 'фото мелкое', 'photo_collage': 'на фото коллаж', 'photo_tiny_object': 'предмет мелкий',
    'photo_bad_cutout': 'плохая вырезка', 'photo_other': 'фото не годится',
    'model_rejected': 'модель забракована', 'model_quarantine': 'модель на карантине', 'model_stale': 'модель устарела',
    'model_queued': 'в очереди на модель', 'model_wanted': 'ждёт заказа модели', 'model_not_queued': 'модели ещё нет',
    'mesh_not_required': 'модель не нужна', 'site_not_published': 'не опубликована', 'site_not_bound': 'не привязана к сайту',
    'on_site': 'на сайте', 'site_blocked': 'модель не допущена',
}
# Причины «не допущена к показу» (`offer_asset_binding.reasons`) — по началу кода, порядок = порядок показа («первая + «+N»»).
FRAZY_KODY = (
    ('product_mesh_rejected', 'забракована'), ('rep:product_mesh_rejected', 'забракована'),
    ('rep:revision_owner_reject', 'забракована'), ('rep:owner_verdict', 'забракована'),
    ('orientation_review_pending', 'ждёт поворота'), ('rep:orientation_review_pending', 'ждёт поворота'),
    ('passport_dim_missing', 'нет размера в паспорте'), ('family_passport_dim_missing', 'нет размера в паспорте'),
    ('catalog_dims_missing', 'нет габаритов'), ('family_colour_mismatch', 'цвет не совпал'),
    ('family_passport_mismatch', 'размеры не сошлись'), ('passport_mismatch', 'размеры не сошлись'),     # модель и паспорт типа расходятся по ширине/глубине/высоте
    ('rep:family_passport_mismatch', 'размеры не сошлись'), ('rep:passport_mismatch', 'размеры не сошлись'),
    ('mesh_color_mismatch', 'цвет не измерен'),
    ('appearance_unverified', 'вид не проверен'), ('mesh_quarantine:cut', 'вырезка не прошла'), ('rep:mesh_quarantine:cut', 'вырезка не прошла'),
)


def fraza_koda(kod: str) -> str:
    for pref, f in FRAZY_KODY:
        if kod.startswith(pref):
            return f
    return 'причина: ' + (kod[:40] or '?')           # неизвестный код — виден как есть, не прячем


def kody_modeli(sirye) -> list[str]:
    """`offer_asset_binding.reasons` (jsonb-массив строк, в ведомости обрезан до 80 знаков) → коды."""
    s = (sirye or '').strip()
    if not s or s in ('null', '[]'):
        return []
    try:
        v = json.loads(s)
    except ValueError:                                   # обрезано посреди массива — берём то, что читается
        v = [x.strip(' "[]') for x in s.split(',')]
    if isinstance(v, str):
        v = [v]
    return [str(x) for x in v if str(x).strip()]


def _poryadok(kod: str) -> int:
    for i, (pref, _f) in enumerate(FRAZY_KODY):
        if kod.startswith(pref):
            return i
    return len(FRAZY_KODY)


def fraza(reason: str, binding_reasons: str = '') -> str:
    """Причина ведомости → 1–2 слова; у `site_blocked` — первая причина допуска + «+N»."""
    base = reason.split(':')[0]
    if base.startswith('photo_photo_'):                  # ведомость делает `photo_` + вердикт, а у вердикта `photo_too_small` свой префикс
        base = base[len('photo_'):]
    if base == 'site_blocked':
        kody = sorted(set(kody_modeli(binding_reasons)), key=_poryadok)
        if not kody:
            return FRAZY_VEDOMOST['site_blocked']
        t = fraza_koda(kody[0])
        return t + (f' +{len(kody) - 1}' if len(kody) > 1 else '')
    return FRAZY_VEDOMOST.get(base) or 'причина: ' + base[:40]


# ------------------------------------------------------------------ пять стадий
STADII = ('vybor', 'zagruzka', 'gabarity', 'stili', 'model')
NAZV = {'vybor': 'Выбор', 'zagruzka': 'Загрузка', 'gabarity': 'Габариты', 'stili': 'Стили', 'model': 'Модель'}


def _ok(): return {'znak': 'ok', 'prichina': ''}
def _fail(t): return {'znak': 'fail', 'prichina': t}
def _wait(t=''): return {'znak': 'wait', 'prichina': t}
def _wip(t): return {'znak': 'wip', 'prichina': t}


def stadii(r: dict, ved: dict, e: dict) -> dict:
    """Пять отметок по товару. `r` — вход ведомости, `ved` — её итог, `e` — поля показа (наличие, оценки стилей…)."""
    out: dict[str, dict] = {}
    # 1 выбор: в фиде, есть тип, в наличии (наличие — по проверке карточки)
    if r.get('status') != 'active':
        out['vybor'] = _fail(fraza('feed_' + (r.get('status') or 'unknown')))
    elif not VD._has(r.get('cat_role')):
        out['vybor'] = _fail(fraza('card_no_role'))
    elif not r.get('in_stock'):                                  # то же, что этап 5 ведомости: флаг фида + подтверждение наличия
        out['vybor'] = _fail(fraza('stock_out'))
    elif not VD._has(r.get('stock_evidence_at')):
        out['vybor'] = _fail(fraza('stock_unconfirmed'))
    else:
        out['vybor'] = _ok()
    # 2 загрузка: фото есть, живое и годное (вердикт оценки фото)
    if out['vybor']['znak'] != 'ok':
        out['zagruzka'] = _wait()
    elif not VD._has(r.get('image_url')):
        out['zagruzka'] = _fail(fraza('card_no_photo_url'))
    elif e.get('photo_alive') is False or e.get('page_state') == 'gone':
        out['zagruzka'] = _fail('фото или карточка пропали')
    elif ved['state'] == 'done':
        out['zagruzka'] = _ok()                                  # модель уже есть: оценка фото для неё не нужна (в ведомости — «огрех», не стадия)
    elif not VD._has(r.get('source_sha')):
        out['zagruzka'] = _wip(fraza('photo_not_cut'))
    elif not VD._has(r.get('verdict')):
        out['zagruzka'] = _wip(fraza('photo_not_assessed'))
    elif r.get('verdict') != 'ok':
        out['zagruzka'] = _fail(fraza('photo_' + r['verdict']))
    else:
        out['zagruzka'] = _ok()
    # 3 габариты — то же правило, что у ведомости (три меры / диаметр+высота / длина+высота)
    if out['zagruzka']['znak'] != 'ok':
        out['gabarity'] = _wait()
    elif VD.dims_ok(r):
        out['gabarity'] = _ok()
    else:
        out['gabarity'] = _fail(fraza('dims_missing'))
    # 4 стили: есть оценки стилей
    if out['gabarity']['znak'] != 'ok':
        out['stili'] = _wait()
    elif ved['stage'] == 3 and ved['state'] == 'waiting':        # этап 3 ведомости «обогащение» — описание карточки не готово/устарело; в стадию «Стили» входит он
        out['stili'] = _wip(fraza(ved['reason']))
    elif e.get('ima_stili'):
        out['stili'] = _ok()
    else:
        out['stili'] = _wip('ждёт стиль')
    # 5 модель — по итогу ведомости (этапы 7–10)
    if out['stili']['znak'] != 'ok' and ved['state'] not in ('done', 'not_required'):
        out['model'] = _wait()
    else:
        out['model'] = _model(ved, r)
    return out


def _model(ved: dict, r: dict) -> dict:
    st, stage, reason = ved['state'], ved['stage'], ved['reason']
    if st == 'done':
        return _ok()
    if st == 'not_required':
        return {'znak': 'na', 'prichina': fraza(reason)}
    if stage >= 9:                                             # модель есть, но на сайт не допущена / не опубликована
        z = _fail if reason.startswith('site_blocked') else _wip
        return z(fraza(reason, r.get('binding_reason') or ''))
    if stage == 7 and st == 'waiting':
        return (_wip if reason == 'model_queued' else _wait)(fraza(reason))
    return (_fail if st == 'stopped' else _wait)(fraza(reason))


def sostoyanie(ved: dict, st: dict) -> str:
    """Четыре состояния экрана из итога ведомости; «годен» — только если пройдены все четыре первые стадии (в т. ч. стили)."""
    if ved['state'] == 'done':
        return 'model_est'
    if ved['state'] == 'not_required':
        return 'ne_nuzhna'
    if ved['stage'] == 9 and not ved['reason'].startswith('site_blocked'):
        return 'model_est'                                     # готова, ждёт публикации
    if ved['stage'] == 7 and ved['state'] == 'waiting' and all(st[k]['znak'] == 'ok' for k in STADII[:4]):
        return 'goden_net_modeli'
    return 'ne_goden'


def prichina(st: dict) -> str:
    """Одна фраза: первая непройденная стадия + «+N» (остальные непройденные)."""
    bad = [(k, st[k]) for k in STADII if st[k]['znak'] in ('fail', 'wip') and st[k]['prichina']]
    if not bad:
        return st['model']['prichina'] if st['model']['znak'] in ('wait', 'na') else ''   # «модели ещё нет» / «модель не нужна»
    t = bad[0][1]['prichina']
    return t + (f' +{len(bad) - 1}' if len(bad) > 1 else '')


def opublikovana(r: dict) -> bool:
    """published_3d — boolean не null; из базы приходит текстом 'true'/'false' (vedomost._has видит в 'false' «есть», поэтому итог `done` ведомости шире: он включает привязку ready без публикации)."""
    return str(r.get('published_3d')).strip().lower() in ('true', 't', '1')


def sobrat_tovar(r: dict, e: dict) -> dict:
    ved = VD.classify(r)
    st = stadii(r, ved, e)
    sost = sostoyanie(ved, st)
    pr = fraza('mesh_not_required') if sost == 'ne_nuzhna' else prichina(st)
    return {
        'mid': e['mid'], 'eid': e['eid'], 'sku': r['sku'], 'model_id': f"{e['mid']}_{e['eid']}", 'magazin': e['shop'],
        'article': e['article'], 'name': e['name'], 'rol': r.get('cat_role'), 'price': e.get('price'),
        'status': r.get('status'), 'nalichie': e.get('availability_state'), 'proverka': e.get('stock_probe_at'), 'videli': e.get('last_seen'),
        'foto': e.get('foto'), 'ssylka': e.get('ssylka'), 'stil': e.get('top_style'),
        'stili': e.get('stili') or {}, 'stili_goden': [k for k, v in (e.get('stili') or {}).items() if v >= STILI_POROG],   # сырой балл из базы, без калибровки style_calib
        'stadii': {k: {**st[k], 's': (e.get('vremena') or {}).get(k)} for k in STADII},   # `s` — метка исходных данных стадии (не «вошёл в стадию»: журнала переходов нет), c2 29.12 п.4 'dostig': sum(1 for k in STADII if st[k]['znak'] in ('ok', 'na')),
        'sostoyanie': sost, 'prichina': '' if sost == 'model_est' else pr,
        'zamechanie': pr if sost == 'model_est' else '',       # «Модель есть, но сейчас нет в наличии / пропало фото» — не причина, а пометка (c2, 29.12)
        'vedomost': {'etap': ved['stage'], 'itog': ved['state'], 'kod': ved['reason'], 'ogrehi': VD.flags(r)},
        'v_3d': ved['state'] == 'done',
        'priyato': ved['state'] == 'done' and opublikovana(r),   # принята: mesh_status=ready + привязка ready + published_3d=true (число владельцу «из них принято», TG 872)
    }


# ------------------------------------------------------------------ чтение базы (только select)
SQL_EXTRA = """
select p.shop_mid || ':' || p.external_id, p.shop_mid::text, p.external_id, p.shop, coalesce(p.article, ''),
       left(regexp_replace(coalesce(p.name, ''), '[\\r\\n\\x1f]', ' ', 'g'), 160), coalesce(p.availability_state, ''),
       coalesce(p.stock_probe_at::text, ''), coalesce(p.last_seen::text, ''), coalesce(p.photo_alive::text, ''),
       left(regexp_replace(coalesce(nullif(p.image_url_hd, ''), p.image_url, ''), '[\\r\\n\\x1f]', ' ', 'g'), 300),
       left(regexp_replace(coalesce(p.direct_url, ''), '[\\r\\n\\x1f]', ' ', 'g'), 300), coalesce(p.price_rub::text, ''),
       coalesce(s.top_style, ''), case when s.scores is not null and s.scores::text <> '{}' then 't' else 'f' end,
       coalesce(regexp_replace(s.scores::text, '[\\r\\n\\x1f]', ' ', 'g'), ''),
       coalesce(ps.state, ''),
       coalesce(p.stock_evidence_at::text, ''), coalesce(p.photo_alive_at::text, ''), coalesce(s.scored_at::text, ''), coalesce(p.mesh_at::text, ''), 'e'
  from products p
  left join product_style_scores s on s.shop_mid = p.shop_mid and s.external_id = p.external_id
  left join product_page_status ps on ps.shop_mid = p.shop_mid and ps.external_id = p.external_id
 order by 1
"""
COLS_EXTRA = ('sku', 'mid', 'eid', 'shop', 'article', 'name', 'availability_state', 'stock_probe_at', 'last_seen', 'photo_alive',
              'foto', 'ssylka', 'price', 'top_style', 'ima_stili', 'stili_json', 'page_state', 't_vybor', 't_zagruzka', 't_stili', 't_model', 'end')

SQL_RUNS = """
select mid::text, run_date::text, created_at::text, raw_count::text, accepted_count::text, dedup_dropped::text,
       coalesce(previous_success_count::text, ''), verdict, forced::text, 'e'
  from catalog_import_runs order by mid, id desc
"""
COLS_RUNS = ('mid', 'run_date', 'created_at', 'raw', 'accepted', 'dubli', 'bylo', 'verdict', 'forced', 'end')


def _chitat(sql: str, cols: tuple) -> list[dict]:
    import mesh_queue as MQ
    out, skipped = [], 0
    for ln in MQ.db('begin read only;\n' + sql.strip() + ';\ncommit;', quiet=True):
        if len(ln) != len(cols):
            skipped += 1
            continue
        out.append(dict(zip(cols, ln)))
    return out, skipped


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def zapuski(runs: list[dict]) -> dict:
    """{mid: [запуски, новые первыми]} — `karantin` = итог не `ok` (feed_guard: принято сильно меньше прежнего)."""
    by: dict[str, list] = collections.defaultdict(list)
    for r in runs:
        if len(by[r['mid']]) >= RUNS_KEEP:
            continue
        acc, was = _int(r['accepted']), _int(r['bylo'])
        by[r['mid']].append({
            'data': r['run_date'], 'vremya': r['created_at'], 'vzyato': _int(r['raw']), 'prinyato': acc, 'dubli': _int(r['dubli']),
            'bylo': was, 'procent': round(100 * acc / was, 1) if acc is not None and was else None,
            'itog': r['verdict'], 'karantin': r['verdict'] != 'ok', 'prinuditelno': r['forced'] == 't'})
    return by


def status_fida(zs: list, sejchas: datetime.datetime) -> tuple[str, str | None]:
    """(статус, когда обновлён): ok · karantin (последний запуск не ok) · ustarel (успешный забор старше STALE_DAYS) · net_zapuskov."""
    if not zs:
        return 'net_zapuskov', None
    ok = next((z for z in zs if z['itog'] == 'ok' and (z['prinyato'] or 0) > 0), None)
    obnovlen = ok['vremya'] if ok else None
    if zs[0]['itog'] != 'ok':
        return 'karantin', obnovlen
    if not ok:
        return 'ustarel', None
    try:
        t = datetime.datetime.fromisoformat(ok['vremya'].replace(' ', 'T'))
        if t.tzinfo is None:
            t = t.replace(tzinfo=datetime.timezone.utc)
        if (sejchas - t).days >= STALE_DAYS:
            return 'ustarel', obnovlen
    except ValueError:
        pass
    return 'ok', obnovlen


def svodka_magazinov(tovary: list[dict], runs_by: dict, sejchas: datetime.datetime, fajly: list | None = None) -> list[dict]:
    by: dict[int, list] = collections.defaultdict(list)
    for t in tovary:
        by[t['mid']].append(t)
    out = []
    for mid, ts in sorted(by.items(), key=lambda kv: -len(kv[1])):
        zs = runs_by.get(str(mid), [])
        status, obnovlen = status_fida(zs, sejchas)
        sost = collections.Counter(t['sostoyanie'] for t in ts)
        out.append({
            'mid': mid, 'magazin': ts[0]['magazin'], 'tovarov': len(ts), 'aktivnyh': sum(1 for t in ts if t['status'] == 'active'),
            'v_nalichii': sum(1 for t in ts if t['nalichie'] == 'in_stock' and t['status'] == 'active'),
            'v_3d': sum(1 for t in ts if t['v_3d']), 'model_prinyato': sum(1 for t in ts if t['priyato']), 'sostoyaniya': {k: sost.get(k, 0) for k in ('model_est', 'goden_net_modeli', 'ne_goden', 'ne_nuzhna')},
            'obnovlen': obnovlen, 'status': status, 'status_fraza': FRAZY_STATUS.get(status, status), 'fidov': 1 if zs else 0, 'zapuskov': len(zs),
            'fidy_spisok': [f for f in (fajly or []) if mid in (f.get('mids') or [])],
            'pusto': not any(t['status'] == 'active' for t in ts),            # в магазине нет ни одного активного товара (c2 29.12, п.5)
            'posledniy_zapusk': zs[0] if zs else None})
    return out


VHOD_FAJL = 'vhod-v-etap.json'


def vhod_v_etap(tovary: list[dict], prev: dict, sejchas: datetime.datetime) -> dict:
    """«С какого часа товар в этапе»: сравниваем знак каждой стадии с прошлым снимком (журнала переходов в базе нет).
    `stadii.<k>.v` — ISO-время, с которого знак не менялся на наших снимках; `vk`: `tochno` (смену видели) или `vidim_s` (первый раз увидели
    уже в этом знаке — раньше могло быть и раньше). У товара — `etap` (первая непройденная стадия, иначе модель), `etap_s`, `etap_vk`.
    Возвращает новое состояние для файла `vhod-v-etap.json` ({sku: [[знак, время, точно] × 5]})."""
    now = sejchas.isoformat(timespec='seconds')
    novoe: dict[str, list] = {}
    for t in tovary:
        old = prev.get(t['sku']) or []
        rec = []
        for i, k in enumerate(STADII):
            z = t['stadii'][k]['znak']
            o = old[i] if i < len(old) and isinstance(old[i], list) and len(old[i]) == 3 else None
            if o and o[0] == z:
                z_, s_, t_ = o
            else:
                z_, s_, t_ = z, now, bool(o)                  # знак сменился (точно) или товар/стадию видим впервые
            rec.append([z_, s_, t_])
            t['stadii'][k]['v'] = s_
            t['stadii'][k]['vk'] = 'tochno' if t_ else 'vidim_s'
        novoe[t['sku']] = rec
        k_et = next((k for k in STADII if t['stadii'][k]['znak'] not in ('ok', 'na')), 'model')
        t['etap'] = k_et
        t['etap_s'], t['etap_vk'] = t['stadii'][k_et]['v'], t['stadii'][k_et]['vk']
    return novoe


def chitat_vhod(papka: str) -> dict:
    try:
        with open(os.path.join(papka, VHOD_FAJL), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def sleduyushchij_start(sejchas: datetime.datetime) -> str:
    """Ближайший запуск цикла `refresh_daily.sh` (ЧЧ:ММ UTC из crontab) после `sejchas`."""
    t = sejchas.replace(hour=ZAPUSK_UTC[0], minute=ZAPUSK_UTC[1], second=0, microsecond=0)
    if t <= sejchas:
        t += datetime.timedelta(days=1)
    return t.isoformat(timespec='minutes')


def raspisanie(runs_by: dict, sejchas: datetime.datetime) -> dict:
    """Когда забор: cron цикла, последняя загрузка фидов в базу (по журналу `catalog_import_runs`), следующий запуск."""
    poslednie = sorted((zs[0]['vremya'] for zs in runs_by.values() if zs), reverse=True)
    return {'cron': '%d %d * * *' % (ZAPUSK_UTC[1], ZAPUSK_UTC[0]), 'poyas': 'UTC (зимой = Лондон)', 'istochnik': 'crontab pakardev → tools/scout/refresh_daily.sh',
            'posledniaya_zagruzka': poslednie[0] if poslednie else None, 'sleduyushchij_start': sleduyushchij_start(sejchas),
            'zagruzka_okolo': 'через ≈1 ч после старта; 26–29.12: 11:17–13:13'}


def fajly_fidov() -> list[dict]:
    """Файлы фидов из `feed-freshness.json` (его пишет feed_guard; вне git — путь `SCOUT_FEED_FRESHNESS` или рядом со скриптом).
    Нет файла — пустой список; фид без магазина (`mids` пуст) виден отдельной строкой."""
    path = os.environ.get('SCOUT_FEED_FRESHNESS') or os.path.join(HERE, 'feed-freshness.json')
    try:
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for h, v in sorted(d.items()):
        if not isinstance(v, dict):
            continue
        gd = bool(re.fullmatch(r'[0-9a-f]{40}', h))
        out.append({'fid': h[:10], 'adres': GDESLON_ADRES % h if gd else None, 'istochnik': 'Гдеслон' if gd else 'свой загрузчик (advcake)',
                    'sostoyanie': v.get('state'), 'offerov': v.get('offers'), 'data_fajla': v.get('yml_date'),
                    'mids': v.get('mids') or [], 'bez_magazina': not (v.get('mids') or [])})
    return out


def sobrat() -> tuple[list[dict], dict, dict]:
    rows = VD.read_rows()
    extra, skipped = _chitat(SQL_EXTRA, COLS_EXTRA)
    ex = {x['sku']: x for x in extra}
    tovary = []
    for r in rows:
        x = ex.get(r['sku'])
        if not x:
            continue
        e = {'mid': int(x['mid']), 'eid': x['eid'], 'shop': x['shop'], 'article': x['article'], 'name': x['name'],
             'availability_state': x['availability_state'] or None, 'stock_probe_at': x['stock_probe_at'] or None,
             'last_seen': x['last_seen'] or None, 'photo_alive': {'true': True, 'false': False}.get(x['photo_alive']),
             'foto': x['foto'] or None, 'ssylka': x['ssylka'] or None, 'price': _int(x['price']), 'top_style': x['top_style'] or None,
             'ima_stili': x['ima_stili'] == 't', 'stili': stili_tovara(x['stili_json']), 'page_state': x['page_state'] or None,
             'vremena': {k: x['t_' + k] or None for k in ('vybor', 'zagruzka', 'stili', 'model')}}
        tovary.append(sobrat_tovar(r, e))
    runs, skipped2 = _chitat(SQL_RUNS, COLS_RUNS)
    return tovary, zapuski(runs), {'propusheno_strok': skipped + skipped2 + getattr(VD.read_rows, 'skipped', 0)}


def _zapisat(path: str, obj) -> None:
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--papka', required=True)
    ap.add_argument('--tolko-magaziny', action='store_true', help='час: только magaziny.json (товары не пишем)')
    ap.add_argument('--obrazec', type=int, default=0, help='ещё obrazec.json: по N первых товаров каждого магазина')
    a = ap.parse_args()
    os.makedirs(a.papka, exist_ok=True)
    sejchas = datetime.datetime.now(datetime.timezone.utc)
    sdelano = sejchas.isoformat(timespec='seconds')
    tovary, runs_by, info = sobrat()
    novoe = vhod_v_etap(tovary, chitat_vhod(a.papka), sejchas)
    fajly = fajly_fidov()
    magaziny = svodka_magazinov(tovary, runs_by, sejchas, fajly)
    shapka = {'raspisanie': raspisanie(runs_by, sejchas), 'fajly_fidov': fajly, 'stili_porog': STILI_POROG, 'stili_poryadok': list(STILI_ORDER),
              'pusto_pravilo': PUSTO_PRAVILO}
    _zapisat(os.path.join(a.papka, 'magaziny.json'), {'sdelano': sdelano, **shapka, 'magaziny': magaziny, 'fidy': runs_by, **info})
    _zapisat(os.path.join(a.papka, VHOD_FAJL), novoe)
    if not a.tolko_magaziny:
        by: dict[int, list] = collections.defaultdict(list)
        for t in tovary:
            by[t['mid']].append(t)
        for mid, ts in by.items():
            _zapisat(os.path.join(a.papka, f'tovary-{mid}.json'), {'sdelano': sdelano, 'mid': mid, 'magazin': ts[0]['magazin'], 'tovary': ts})
        if a.obrazec:
            _zapisat(os.path.join(a.papka, 'obrazec.json'), {
                'sdelano': sdelano, **shapka, 'magaziny': magaziny, 'fidy': runs_by,
                'tovary': {str(mid): ts[:a.obrazec] for mid, ts in by.items()}})
    print(f'магазинов {len(magaziny)}, товаров {len(tovary)}, пропущено строк {info["propusheno_strok"]}; '
          f'состояния: {dict(collections.Counter(t["sostoyanie"] for t in tovary))}; '
          f'статусы фидов: {dict(collections.Counter(m["status"] for m in magaziny))}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
