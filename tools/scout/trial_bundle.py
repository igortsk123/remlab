#!/usr/bin/env python3
"""ПРОБА АГЕНТА: ДАННЫЕ СТРАНИЦЫ /demo ПОД ЗАГРУЖЕННЫЙ ПЛАН (план agent-trial-08-demo-as-template, задачи А и З; T-20261109-21).

Итог пробы открывается ТЕМ ЖЕ `index.html`, что и `/demo`, поэтому у каждого задания свой `demo-data.json` по контракту
`flat215_demo.py:build`: `room`, `rooms_geo`, `apartment_rooms`, `variants`, `feeds` (и `v.cams`, `rules`, `quiz`). Вход:
`contracts/trial.ts:floorplanResult`, сцена гостиной `trial_demo.py` (`~/scout-scenes/trial/<id>/scene.json`), когда готова, и куски
других стадий (`parts`: спальни — `trial_bedroom.bundle_parts`), когда готовы.

ИСХОД МЕБЕЛИ ПО КОМНАТЕ (`apartment_rooms[].furniture_state`, Codex 09.11 третья проверка, владелец 09.11):
  `pending` — мебель подбирается (вариант `items: []`, `pending: true`: пустая комната с крутилкой);
  `ready` — обставлена (варианты с предметами);
  `refused` — честный отказ: комната остаётся ПУСТОЙ в 3D (вариант `items: []`, `furniture_state: failed`), текст покупателю
             `furniture_text`/`furniture_text_en`; нет подходящих товаров — «Нет подходящих товаров согласно действующим шаблонам»;
  `not_furnished` — комнату не обставляем по типу (кухня, санузел, прихожая, прочее): не цель, завершённости не мешает.
Цели — гостиные и спальни (`TARGET_KINDS`); `trial.complete` — ни одной цели в `pending` (дирижёр ставит `done` только при нём).

ОЧИСТКА (общий разрешённый список для ВСЕХ комнат): предмет — только `ITEM_KEYS`, его `sku` — только `SKU_KEYS` (имя, ключ модели,
размеры) и поля товара `/demo` (`PRODUCT_KEYS`), ленты — `FEED_KEYS`. `assert_public` проверяет ВЕСЬ собранный JSON; нашлось — отказ
`shop_leak`, а не публикация.

ТОВАР КАК В `/demo` (T-20261110-25, владелец 10.11 TG 744: «всё с товарами, как в России; на английской — без названия магазина и
цена с коэффициентом, ровно как на демо»): у предмета и строки ленты — название, цена, фото, ссылка «В магазин» и магазин, тем же
источником, что у витрины (`flat215_demo._sku`: название, фото, ссылка, магазин — товар банка по ключу `sid`, цена — текущая из
каталога `catalog_media`, нет её — банка; товара нет в банке — всё из каталога; фото — плитка витрины по адресу банка, нет его или
не скачался — по адресу каталога, плитки всех товаров банков докачивает ночь: `cache_bank_images`, T-20261110-25/2). Данные товара берутся ТОЛЬКО так по `sid`
(`catalog_goods`, `bank_index`), а не из входа стадий; `sid` в выход не идёт (`NEVER_KEYS`), поля товара — только на своих местах
(`variants[].items[].sku`, `feeds`, `sofa_feed`) и с проверенным видом (`_goods_ok`). Английскую цену (курс × наценка двойника /demo)
страница считает по `trial.money_en` (`uk_money` из `data/partners/demo-uk.json`), магазин и ссылку на английском прячет сама —
как у /demo (`index.html:MASK`). Товара нет ни в банке, ни в каталоге (или в каталоге он ушёл) — предмет остаётся с нейтральным именем без цены, как раньше.

ОПРОС: `quiz` — правило `rules/quiz.json` целиком, как в живом `/demo`: без `D.quiz.questions` ссылка покупателя `?quiz=1` опрос не откроет.

Комната — прямоугольное ядро как `trial_room.adapt`, проёмы — по стенам. Отличие от `adapt` одно: геометрия НЕ отказывает
из-за мебели (нет окна, диван не влезает, нет входа, масштаб не проверен) — это причины отказа мебели, а пустая
комната и в них честно показывается («сбой гостиной — 3D остаётся»). Неоднозначные данные — отказ, не угадывание:
`opening_ambiguous`, `contour_distorted`, `no_core`, `opening_cut_by_core`. Радиаторов в контракте нет — `radiators: []`,
не выдумываем. Этажи — `storey` у комнаты, только если подпись панели его подтверждает; `floor`/`floorsTotal` (этаж дома)
не трогаем. Папки и версии — на проде (`lib/trial/repo-bundle.ts`): здесь только сборка JSON.

  ~/venvs/scout/bin/python trial_bundle.py <job_id> <floorplanResult.json> [--scene scene.json] [--parts parts.json] [--out demo-data.json]
      [--release living,bedroom-1]      # комнаты, с которых снята «проверка размера» (кнопка «Обустроить»)
      [--walls-only]                    # итоговая версия без стадий мебели (путь Этажей): `awaiting_confirm` вместо `pending`
  ~/venvs/scout/bin/python trial_bundle.py --cache-images [--dry]   # плитки фото всех товаров банков пробы (ночной шаг `trial_images`)
Код выхода: 0 — собрано, 2 — честный отказ (причина JSON-строкой в stdout).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import trial_room as TR  # noqa: E402  (кладёт солвер в sys.path)
import trial_walls as TW  # noqa: E402  (А3: толщина стен у ребра контура)
import trial_demo as TD  # noqa: E402  (исход гостиной — `outcome_of`: «нет места» / «нет товаров», T-20261110-09)
import product_names as PN  # noqa: E402  (ЕДИНОЕ правило названия товара: витрина и туры, T-20261119-97)

LIVING = 'living'
BEDROOM = 'bedroom'
TARGET_KINDS = (LIVING, BEDROOM)          # завершённость задания — по ним; прочие комнаты — «не обставляется»
# как `flat215_demo.STYLE_IDS` и `STYLE_IDS` страницы (сверка — тестом): страница узнаёт стиль по этому ключу
STYLE_IDS = {'сканди': 'scandi', 'современный': 'modern', 'минимализм': 'minimal', 'лофт': 'loft', 'неоклассика': 'neoclassic',
             'джапанди': 'japandi'}
PENDING_STYLE = 'сканди'                 # стиль пустой комнаты: валидный, сменится с приходом вариантов
# причины ядра, которые решают судьбу МЕБЕЛИ, а не геометрии (см. шапку)
FURNITURE_ONLY_REASONS = {'living_core_small', 'no_entry'}
TITLES = {'living': ('Гостиная', 'Living room'), 'bedroom': ('Спальня', 'Bedroom'), 'kitchen': ('Кухня', 'Kitchen'),
          'bathroom': ('Санузел', 'Bathroom'), 'hall': ('Прихожая', 'Hall'), 'other': ('Помещение', 'Room')}
# статусы `trial_demo` (`scene.json`); `pending` (подбор не дошёл до конца) сюда не входит — конвейер (`tools/floorplan/conveyor.py`)
# такую сцену не отдаёт, а подменяет отказом `stage_failed`
SCENE_FURNITURE = {'ok': 'ready', 'partial': 'partial', 'no_products': 'failed', 'refused': 'failed', 'failed': 'failed'}
SCENE_READY = ('ok', 'partial')

# ───────────────────────── исход по комнате: код для страницы и тексты (ru, en) ─────────────────────────
# `furniture_state` — машина состояний (дирижёр), `furniture_outcome` — код для страницы (выбор надписи на любом языке),
# `furniture_code` — точная причина стадии (диагностика). Тексты — готовые на обоих языках, страница может взять свои по коду.
# `awaiting_confirm` — путь Этажей: версия «стены» опубликована БЕЗ стадий мебели (`build(walls_only=True)`), мебель запустит «Подтвердить планировку»;
# подбор НЕ идёт — поэтому не `pending` (тот держит крутилку и `complete: false`), а своё состояние с честной строкой (T-20261130-tur-mebel)
ROOM_STATES = ('pending', 'ready', 'refused', 'not_furnished', 'awaiting_check', 'awaiting_confirm')


def furniture_summary(apartment_rooms: list) -> dict:
    """Итог мебели версии для страницы (`trial.furniture_outcome`, совет 104 § 1 podbiraem): по комнатам-целям (гостиные и спальни, не балконы)
    — сколько обставлено, ждёт, отказало (комната, код для надписи `furniture_outcome` и причина стадии `furniture_code`). `state`:
    `ready` — все цели обставлены; `partial` — часть; `none` — подтвердили, а ни одна не встала (строка «Мебель не получилось расставить: … —
    комнаты показаны без мебели»); `pending` — ещё считается/ждёт; `no_rooms` — целей нет. Только сводка уже посчитанного — своих правил нет."""
    goal = [a for a in apartment_rooms if a.get('kind') in (LIVING, BEDROOM) and not a.get('outdoor')]
    ready = sum(1 for a in goal if a['furniture_state'] == 'ready')
    pending = sum(1 for a in goal if a['furniture_state'] == 'pending')
    waiting = sum(1 for a in goal if a['furniture_state'] == 'awaiting_confirm')   # путь Этажей до «Подтвердить»: подбор не запущен (не отказ и не «идёт»)
    refused = [{'room': a['id'], 'kind': a['kind'], 'outcome': a.get('furniture_outcome'), 'code': a.get('furniture_code')}
               for a in goal if a['furniture_state'] not in ('ready', 'pending', 'awaiting_confirm')]
    state = ('no_rooms' if not goal else 'pending' if pending else 'awaiting_confirm' if waiting else 'ready' if ready == len(goal)
             else 'partial' if ready else 'none')
    return {'state': state, 'total': len(goal), 'ready': ready, 'pending': pending, **({'awaiting_confirm': waiting} if waiting else {}), 'refused': refused}


# ПРАВКИ ЧЕЛОВЕКА У КОМНАТ В ТУРЕ (совет 107 § 1, 112): то же правило, что у Э4 (`lib/trial/owner-check.ts:roomNotes`) — серая «по вашим цифрам…»
# (`ruki.status` primeneno), жёлтая «…не получилось уложить — поправьте» (ne_ulozhilos) и «размер не сходится с листом» (`sverka.tekst`).
# Тексты пишет код плана (`plan-ruki.json`), здесь своих нет. Общий пример входа и выхода для обоих — `tests/fixtures/trial-pometki-komnat.json`.
RUKI_TON = {'primeneno': 'grey', 'ne_ulozhilos': 'yellow'}
POMETKA_MAX, POMETKI_MAX = 400, 400        # длина текста и число пометок — как в `contracts/trial-bundle.ts:trial.pometki`


def pometki(panels: list, ids: dict | None = None, bez_komnaty: list | None = None) -> list:
    """Комнаты результата (`rooms[].ruki` {status, tekst, tekst_en}, `rooms[].sverka` {tekst, tekst_en}) → `trial.pometki`:
    [{room (id комнаты тура), src_id, tone grey|yellow, text, textEn?}] по порядку комнат, у комнаты сперва правка, потом сверка.
    Чужие формы и пустые тексты — пропуск; старые задания без полей — пустой список (страница строк не пишет)."""
    s = lambda v: v.strip()[:POMETKA_MAX] if isinstance(v, str) else ''          # noqa: E731 — пределы = контракт пакета (иначе пакет не примут)
    out = []
    for p in panels or []:
        rs = p.get('rooms') if isinstance(p, dict) else None
        for r in rs if isinstance(rs, list) else []:
            if not isinstance(r, dict):
                continue
            base = {'room': (ids or {}).get(id(r)) or s(r.get('id')), 'src_id': s(r.get('id'))}
            ruki = r.get('ruki') if isinstance(r.get('ruki'), dict) else {}
            if s(ruki.get('tekst')) and ruki.get('status') in RUKI_TON:
                out.append({**base, 'tone': RUKI_TON[ruki['status']], 'text': s(ruki['tekst']),
                            **({'textEn': s(ruki.get('tekst_en'))} if s(ruki.get('tekst_en')) else {})})
            sv = r.get('sverka') if isinstance(r.get('sverka'), dict) else {}
            if s(sv.get('tekst')):
                out.append({**base, 'tone': 'yellow', 'text': s(sv['tekst']), **({'textEn': s(sv.get('tekst_en'))} if s(sv.get('tekst_en')) else {})})
    for b in bez_komnaty if isinstance(bez_komnaty, list) else []:    # правка без комнаты плана (`result.ruki_bez_komnaty`) — строкой с именем строки
        if isinstance(b, dict) and s(b.get('tekst')):
            out.append({'room': '', 'src_id': '', 'name': s(b.get('name'))[:120], 'tone': 'yellow', 'text': s(b['tekst']),
                        **({'textEn': s(b.get('tekst_en'))} if s(b.get('tekst_en')) else {})})
    return out[:POMETKI_MAX]
# «ЖДЁТ ПРОВЕРКИ РАЗМЕРА» (владелец 09.11, TG 531/533): гостиную/спальню, где распознавание пометило «размер не сошёлся», конвейер сам
# НЕ обставляет — агент поправит размер и нажмёт «Обустроить» (`release` — комнаты, с которых проверка снята). `done` не держит.
SIZE_CHECK_FLAGS = ('dims_mismatch',)      # флаги комнаты из распознавания (`tools/floorplan/pipeline.py:_room_flags`)
# масштаб ВСЕЙ квартиры не подтверждён (`scale.status == not_verified`) → все гостиные и спальни ждут проверки (TG 533: «не обставлять»);
# False — обставлять как обычно
SCALE_UNVERIFIED_AWAITS_CHECK = True
# мягкая пометка на плане по статусу масштаба (`trial.scale_note`, ru/en): `area` — масштаб по общей площади, комнаты обставляются
# как обычно (решение ведущего, T-20261109-26), но размеры примерные — говорим это
SCALE_NOTE = {
    'area': ('Размеры по общей площади — примерные.', 'Sizes are based on the total floor area — approximate.'),
}
# флаг комнаты в результате, который ставит пересборка «Обустроить» (`tools/floorplan/conveyor.py:Rebuild`): агент согласился
# обставить «как есть» — проверка размера снята, решатели не отказывают по масштабу, страница пишет «размеры примерные»
APPROX_CONSENT = 'approx_consent'
# флаг комнаты с размером, который агент задал правкой комнаты в туре (`tools/floorplan/room_edits.py`, T-20261110-36): размер дал
# человек — проверка размера снята (и масштаба квартиры для неё), «примерно» не пишем, фото можно
USER_DIMS = 'user_dims'
# флаг уличного помещения (балкон, лоджия, терраса) из распознавания (`tools/floorplan/pipeline.py:outdoor_room`, T-20261111-20): вид
# `other` (не обставляется), в `apartment_rooms[]` — `outdoor: true`
OUTDOOR = 'outdoor'
OUTCOME_TEXT = {
    'size_unverified': ('Размер может быть неточным — поправьте и нажмите «Обустроить».',
                        'Size may be approximate — adjust and tap “Furnish”.'),
    # путь Этажей: версия «стены» без мебели; её запускает «Подтвердить планировку» (не отказ и не «подбираем»)
    'awaiting_confirm': ('Мебель расставим после подтверждения планировки.', 'We’ll place the furniture after you confirm the layout.'),
    'no_products': ('Нет подходящих товаров согласно действующим шаблонам.', 'No suitable products under the current templates.'),
    # товары были, места под диван и ТВ решатель не нашёл (`trial_demo._no_space`, T-20261110-09); две двери и больше — «проходная»
    'no_space': ('Не нашлось места под диван и ТВ.', 'No space for a sofa and TV.'),
    'no_space_walkthrough': ('Проходная комната — не нашлось места под диван и ТВ.', 'Walk-through room — no space for a sofa and TV.'),
    'not_readable': ('Не удалось надёжно построить эту комнату по плану, поэтому мебель не расставлена.',
                     'This room could not be read reliably from the plan, so furniture was not placed.'),
    # у комнаты на плане не нашлось ни двери, ни прохода (`no_entry`, T-20261110-11) — честнее, чем «не разобрана»
    'no_entry': ('Не нашли вход в комнату на плане.', 'We couldn’t find a door into this room.'),
    'scale_unverified': ('Размеры комнаты по плану не подтверждены, поэтому мебель не расставлена.',
                         'Room dimensions could not be confirmed from this plan, so furniture was not placed.'),
    'no_window': ('В гостиной на плане нет окна, поэтому мебель гостиной не расставлена.',
                  'The living room has no window on the plan, so living-room furniture was not placed.'),
    'largest_living_only': ('Мебель подбираем только для самой большой гостиной.', 'Furniture is selected only for the largest living room.'),
    'not_furnished': ('Эту комнату не обставляем.', 'We do not furnish rooms of this type.'),
    'failed': ('Не удалось подобрать мебель для этой комнаты.', 'Furniture could not be placed in this room.'),
}
CODE_OUTCOME = {
    **{c: 'no_products' for c in ('no_products', 'bed_no_fit', 'room_too_small', 'living_core_small', 'layout_failed', 'style_rejected',
                                  'furniture_failed')},
    **{c: 'not_readable' for c in ('contour_distorted', 'no_core', 'opening_cut_by_core', 'opening_ambiguous')},
    'no_entry': 'no_entry',
    'scale_unverified': 'scale_unverified', 'living_no_window': 'no_window', 'one_living_furnished': 'largest_living_only',
    'room_kind_not_furnished': 'not_furnished',
    **{c: c for c in TD.SPACE_CODES},
}
OPENING_DROPPED = 'opening_dropped'       # флаг бандла: проём листа не встал на ребро контура комнаты (`geo['poly_dropped']`) — на 3D его нет
APPROX_SHARE = 0.92                       # ядро-прямоугольник меньше этой доли контура — комната «приближённая» (`rooms_geo[].approx`)

# ───────────────────────── подписи комнат (ru ↔ en) ─────────────────────────
# Распознанное имя переводится ЗДЕСЬ (Codex 09.11 lang п.2.1): страница выбирает `titleRu/titleEn`, а не лечит подписи словарём DOM.
# Составные («Kitchen/Diner», «Кухня-гостиная») — по частям; номер сохраняется; неизвестное слово — тип комнаты + номер.
ROOM_EN_RU = {
    'living room': 'гостиная', 'lounge': 'гостиная', 'reception room': 'гостиная', 'reception': 'гостиная', 'sitting room': 'гостиная',
    'family room': 'семейная комната', 'bedroom': 'спальня', 'master bedroom': 'главная спальня', 'kitchen': 'кухня', 'diner': 'столовая',
    'dining room': 'столовая', 'dining': 'столовая', 'kitchen-living room': 'кухня-гостиная', 'bathroom': 'ванная',
    'shower room': 'душевая', 'en-suite': 'санузел при спальне', 'ensuite': 'санузел при спальне', 'wc': 'туалет', 'toilet': 'туалет',
    'cloakroom': 'туалет', 'hall': 'прихожая', 'hallway': 'прихожая', 'entrance hall': 'прихожая', 'landing': 'лестничная площадка',
    'corridor': 'коридор', 'study': 'кабинет', 'office': 'кабинет', 'utility': 'подсобная', 'utility room': 'подсобная',
    'store': 'кладовая', 'storage': 'кладовая', 'dressing room': 'гардеробная', 'balcony': 'балкон', 'loggia': 'лоджия',
    'garage': 'гараж', 'workshop': 'мастерская', 'conservatory': 'зимний сад', 'nursery': 'детская', 'terrace': 'терраса',
    'en suite': 'санузел при спальне', 'pantry': 'кладовая', 'vestibule': 'тамбур', 'porch': 'тамбур', 'linen room': 'бельевая',
    'linen rm.': 'бельевая', 'linen': 'бельевая', 'laundry': 'прачечная', 'laundry room': 'прачечная', 'room': 'комната',
    'snug': 'малая гостиная', 'boot room': 'прихожая', 'playroom': 'игровая', 'gym': 'спортзал', 'kitchen/diner': 'кухня-столовая',
    'kitchen diner': 'кухня-столовая', 'open plan kitchen': 'кухня-гостиная',
}
ROOM_RU_EN = {
    'гостиная': 'living room', 'зал': 'living room', 'спальня': 'bedroom', 'кухня': 'kitchen', 'столовая': 'dining room',
    'кухня-гостиная': 'kitchen-living room', 'кухня-столовая': 'kitchen-diner', 'ванная': 'bathroom', 'ванная комната': 'bathroom',
    'санузел': 'bathroom', 'с/у': 'bathroom', 'туалет': 'WC', 'уборная': 'WC', 'душевая': 'shower room', 'прихожая': 'hall',
    'холл': 'hall', 'коридор': 'corridor', 'кабинет': 'study', 'детская': 'nursery', 'гардеробная': 'dressing room',
    'гардероб': 'dressing room', 'кладовая': 'storage', 'кладовка': 'storage', 'постирочная': 'utility room', 'балкон': 'balcony',
    'лоджия': 'loggia', 'терраса': 'terrace', 'гараж': 'garage', 'мастерская': 'workshop',
    'лестница': 'staircase',                      # п.6: единственное имя сотни без перевода (лист z3GK_N) — перевод имени нейросети, а не «Room» от кода
    # нейтральные имена Этажей и таблицы комнат (директор router 30.11): «Комната 2» / «Помещение 1» → «Room 2» / «Room 1» — то же имя
    # и тот же номер, что на листе и на Э2; не «Living room 2» / «Bedroom 2» по виду комнаты
    'комната': 'room', 'помещение': 'room',
}
_CYR = re.compile(r'[Ѐ-ԯ]')
_SEP_MAIN = re.compile(r'(\s*[/&+,]\s*|\s+-\s+|\s+(?:and|и)\s+)', re.I)
_SEP_DASH = re.compile(r'((?<=[^\W\d])-(?=[^\W\d]))')
_ROOM_NUM = re.compile(r'^(.*?)[\s.#№(]*(\d{1,2})\)?$')


def _tr_whole(text: str, table: dict) -> str | None:
    m = _ROOM_NUM.match(text.strip())
    words, num = (m.group(1), m.group(2)) if m and m.group(1).strip() else (text, None)
    hit = table.get(re.sub(r'\s+', ' ', words.strip().lower()))
    return None if hit is None else hit + (f' {num}' if num else '')


def _tr_room(text: str, table: dict, and_word: str) -> str | None:
    """Подпись целиком по словарю; иначе по частям (сперва `/ & + , and`, затем дефис между словами). Хоть одна часть не знакома — None."""
    whole = _tr_whole(text, table)
    if whole is not None:
        return whole
    for sep in (_SEP_MAIN, _SEP_DASH):
        bits = sep.split(text)
        if len(bits) < 2:
            continue
        out = []
        for i, b in enumerate(bits):
            if i % 2:
                out.append(f' {and_word} ' if b.strip().lower() in ('and', 'и') else b)
                continue
            t = _tr_room(b, table, and_word) if b.strip() else None
            if t is None:
                return None
            out.append(t)
        return ''.join(out)
    return None


def room_titles(name: str | None, kind: str) -> tuple[str, str]:
    """Распознанная подпись комнаты → (по-русски, по-английски). Язык подписи сохраняется как есть, другой — перевод словарём;
    перевода нет — тип комнаты с тем же номером («Bedroom 3» → «Спальня 3», «Кладовка у лестницы» → «Room»). Кириллица в EN — никогда."""
    tolko_nejroset = sovetnik().vkl('imya_tolko_nejroseti')   # п.6 (советник за владельца 20.12, TG 3709, ADR-0569): имени нет — подпись пустая; вид с номером подставляет `imena_po_vidu` в конце сборки
    base_ru, base_en = ('', '') if tolko_nejroset else TITLES.get(kind, TITLES['other'])
    src = re.sub(r'\s+', ' ', str(name or '').strip())
    if not src:
        return base_ru, base_en
    if src.isupper():                                       # «BEDROOM 1» с плана — «Bedroom 1»; сокращения («WC») — как есть
        src = ' '.join(w if len(w) <= 3 else w[:1] + w[1:].lower() for w in src.split(' '))
    if ' + ' in src:                                        # «Кухня 1 + Комната 2» — комнаты, слитые планом (`try_etazhi.imena_po_nomeram`): каждая своим именем
        parts = [room_titles(x, kind) for x in src.split(' + ')]
        return ' + '.join(a for a, _b in parts), ' + '.join(b for _a, b in parts)
    pm = re.match(r'^(\S{1,8}) · (.+)$', src)              # «1 · Спальня 12» (номер листа перед именем с другим числом, `KT.imya_s_nomerom`)
    if pm:
        ru, en = room_titles(pm.group(2), kind)
        return f'{pm.group(1)} · {ru}', f'{pm.group(1)} · {en}'
    m = _ROOM_NUM.match(src)
    num = m.group(2) if m and m.group(1).strip() else None

    def fb(base):
        return (f'{base} {num}' if num else base) if base else ''

    def cap(s):
        return s[:1].upper() + s[1:]
    if _CYR.search(src):
        en = _tr_room(src, ROOM_RU_EN, 'and')
        return src, (cap(en) if en and not _CYR.search(en) else fb(base_en))
    ru = _tr_room(src, ROOM_EN_RU, 'и')
    if not ru:
        # T-20261110-33: сокращения и раздельные написания листа — синонимы распознавания (`tools/floorplan/listing.py:alias_key`):
        # «ES» → en-suite, «ST.» → store, «BATH ROOM» → bathroom; английская подпись — полным словом
        al = _alias_key(src)
        ru = _tr_room(al, ROOM_EN_RU, 'и') if al else None
        if ru:
            return cap(ru), (src if al.replace(' ', '') == re.sub(r'\W', '', src.lower()) else cap(al))
    return (cap(ru) if ru else (src if tolko_nejroset else fb(base_ru))), src


_NOMER_V_KONCE = re.compile(r'^(.*?)\s+\d{1,3}$')


def _zapolnit_imena(rooms: list, lang: int) -> None:
    """Пустые подписи комнат (`titleRu` / `titleEn`) → название вида комнаты из `TITLES`; вид не из словаря (`other` и прочие) — «Помещение N»
    (EN «Room N»), номер всегда, первый свободный."""
    key = ('titleRu', 'titleEn')[lang]
    cur = [str(r.get(key) or '').strip() for r in rooms]
    for i, r in enumerate(rooms):
        if cur[i]:
            continue
        k = r.get('kind')
        if k in TITLES and k != 'other':
            cur[i] = TITLES[k][lang]
            continue
        base, n = TITLES['other'][lang], 1
        while f'{base} {n}'.casefold() in {x.casefold() for x in cur}:
            n += 1
        cur[i] = f'{base} {n}'
    for r, t in zip(rooms, cur):
        r[key] = t


def _nomera_odinakovym(rooms: list, lang: int) -> None:
    """Одинаковые подписи — по порядку списка: первая как есть, следующие «… 2», «… 3» (первый номер, которого ещё нет ни у одной комнаты — двойного
    «2» не бывает). Подпись, которую человек поправил руками (`edited`), не меняем, но её номер занят. EN считается отдельно от RU."""
    key = ('titleRu', 'titleEn')[lang]
    used = {str(r.get(key) or '').strip().casefold() for r in rooms}
    seen: set = set()
    for r in rooms:
        t = str(r.get(key) or '').strip()
        if t.casefold() not in seen:
            seen.add(t.casefold())
            continue
        if r.get('edited'):
            continue
        m = _NOMER_V_KONCE.match(t)
        base, n = (m.group(1) if m and m.group(1).strip() else t), 2
        while f'{base} {n}'.casefold() in used:
            n += 1
        r[key] = f'{base} {n}'
        used.add(r[key].casefold())
        seen.add(r[key].casefold())


def imena_po_vidu(out: dict) -> None:
    """п.6 (советник за владельца 20.12, TG 3709, ADR-0569; правки директора 20.12 00:55 и 01:55): имени от нейросети нет — человек видит название ВИДА
    комнаты («Спальня», «Помещение 1»; EN — «Bedroom», «Room 1»), а не технический `bedroom-1`; одинаковые подписи нумеруются по порядку
    («Спальня», «Спальня 2», «Спальня 3») — и подставленные, и имена нейросети. Меняется всё, что показывает страница: список комнат
    (`apartment_rooms`), подписи 3D (`rooms_geo`, гостиная — тот же объект), строка плана (`trial.panels[].rooms[].name`).
    `name_src` не трогаем — по нему страница знает, было ли имя на чертеже. Выключатель `imya_tolko_nejroseti`."""
    if not sovetnik().vkl('imya_tolko_nejroseti'):
        return
    rooms = out.get('apartment_rooms') or []
    geo = out.get('rooms_geo') or {}
    old = [(str(r.get('titleRu') or ''), str(r.get('titleEn') or '')) for r in rooms]
    for lang in (0, 1):
        _zapolnit_imena(rooms, lang)
        _nomera_odinakovym(rooms, lang)
    by_id = {r['id']: r for r in rooms}
    izmeneny = {r['id'] for r, (o_ru, _o) in zip(rooms, old) if o_ru != r['titleRu']}
    for r, (o_ru, o_en) in zip(rooms, old):
        g = geo.get(r['id'])
        if g is None:
            continue
        for key, o, n in (('title_ru', o_ru, r['titleRu']), ('title_en', o_en, r['titleEn'])):
            if o != n:
                tail = str(g.get(key) or '')
                tail = tail[len(o):] if o and tail.startswith(o) else tail
                g[key] = f'{n} {tail.strip()}'.strip()
        if o_ru != r['titleRu']:
            tail = str(g.get('title') or '')
            tail = tail[len(o_ru):] if o_ru and tail.startswith(o_ru) else tail
            g['title'] = f"{r['titleRu']} {tail.strip()}".strip()
    for pnl in ((out.get('trial') or {}).get('panels') or []):
        for pr in pnl.get('rooms') or []:
            r = by_id.get(pr.get('id'))
            if r is not None and not r.get('edited') and r['id'] in izmeneny:      # имя плана меняем только там, где поменялась подпись списка
                pr['name'] = r['titleRu']


def sovetnik():
    """`tools/floorplan/sovetnik_0569.py` — выключатели решений советника за владельца (ADR-0569)."""
    return TR.sovetnik()


def korobki():
    """`tools/floorplan/korobki.py` — правила мебели ответа нейросети."""
    fp = os.path.join(HERE, '..', 'floorplan')
    if fp not in sys.path:
        sys.path.append(fp)                                 # в конец: модули scout с теми же именами главнее
    import korobki as K
    return K


def mebel_plana(p: dict) -> dict:
    """Значки мебели панели итога для версии; на балконе и лоджии их нет (`korobki.bez_ulicy`, TG 3704)."""
    got = korobki().bez_ulicy(p['furniture'], korobki().komnaty_itoga(p)) if p.get('furniture') else []
    return {'furniture': got} if got else {}


def _alias_key(name: str) -> str:
    fp = os.path.join(HERE, '..', 'floorplan')
    if fp not in sys.path:
        sys.path.append(fp)                                 # в конец: модули scout с теми же именами главнее
    import listing
    return listing.alias_key(name)

# ───────────────────────── общий разрешённый список полей товара (все комнаты) ─────────────────────────
ITEM_KEYS = {'role', 'x', 'y', 'rot', 'w', 'd', 'h', 'dims_src', 'sku', 'corner', 'corner_left', 'section', 'elev', 'strategy'}
SKU_KEYS = {'name', 'name_en', 'colour_en', 'colour_ru', 'msid', 'w', 'd', 'h', 'sleep_w'}
# товар как в /demo (см. шапку): цена (₽ витрины), фото — плитка витрины `img/<md5>.jpg`, ссылка — та же партнёрская, магазин
PRODUCT_KEYS = {'price', 'img', 'url', 'shop', 'swatch', 'img_art', 'img_aspect'}   # swatch — цвет по фото (`put_swatches`, T-20261112-29); img_art/img_aspect — срез поля и пропорция вырезки плоского (`wall_art`, `flat_orient`; T-20261219-kartiny-fon)
# что товар каталога пишет в `sku` поставленного предмета (`attach_goods`): только поля товара, не модель и не размеры (T-96/3)
GOODS_ONLY = {'name', 'name_en', 'colour_en', 'colour_ru', 'price', 'img', 'url', 'shop', 'img_art', 'img_aspect'}
# поля 3D-сцены — тем же кодом, что у /demo (`sku_scene`, T-20261112-96): подкраска цвета, разворот модели, «подвесная»
SCENE_SKU_KEYS = {'tint', 'yaw', 'hung', 'fam'}            # fam — семья цветов («Цвета этой модели», `sku_scene.family`)
# ПУБЛИЧНЫЙ КЛЮЧ ТОВАРА `pid` (T-20261118-03/9): у ковра, картины, пледа… модели нет (`msid` = null), `sid` в данные страницы не идёт
# (`NEVER_KEYS`) — а заказ «Сделать фото» из тура должен назвать товар каждого предмета. `pid` — односторонний хеш `sid` с пространством имён (по нему
# ключ поставщика не восстановить; 96 бит), одинаковый между перевыпусками; цена, корзина и подбор от него не зависят (поле только для ссылки заказа)
PID_KEY = 'pid'
from product_pid import PID_NS, pid_of  # noqa: E402,F401 — ОДНО определение ключа товара (вынесено, T-20261119-97); здесь — для прежних обращений `TB.pid_of`
PID_RE = re.compile(r'p1:[0-9a-f]{24}')
PUBLIC_SKU_KEYS = SKU_KEYS | PRODUCT_KEYS | SCENE_SKU_KEYS | {PID_KEY}
# куски стадий (внутренние файлы DEV, в выход не идут): плюс ключ товара `sid` — по нему сборщик берёт товар из каталога — и его
# источник `offer_origin` (T-20261112-96/3: одинаковые mid/eid есть в `products` и в `room_catalog` спальни и прихожей)
STAGE_SKU_KEYS = SKU_KEYS | {'sid', 'offer_origin'}
# источник предложения: гостиная и декор — `products` (`catalog_media`), мебель спальни/прихожей — `room_catalog` своей комнаты
OFFER_ORIGINS = ('products', 'room_catalog:bedroom', 'room_catalog:hall')
FEED_KEYS = PUBLIC_SKU_KEYS | {'style', 'styles', 'src', 'corner'}
BANNED_KEYS = {'url', 'url_direct', 'shop', 'img', 'img_hd', 'price', 'brand'}
# в данных страницы — нигде и никогда: ключи товара у поставщика, служебная прямая ссылка, бренд
NEVER_KEYS = {'sid', 'mid', 'eid', 'probe_url', 'url_direct', 'img_hd', 'brand', 'offer_origin'}
# где у данных страницы товар: предмет и декор варианта (лампа на комоде, T-20261112-101), строки лент замен (`sofa_feed` — лента дивана)
GOODS_AT = re.compile(r'\$\.variants\[\d+\]\.(?:items|decor)\[\d+\]\.sku|\$\.feeds\.[^\[\]]+\[\d+\]|\$\.sofa_feed\[\d+\]')
IMG_RE = re.compile(r'img/[0-9a-f]{16}\.jpg')
ART_RE = re.compile(r'img/[0-9a-f]{16}-art\.jpg')
URL_RE = re.compile(r'https://[^\s"\'<>`\\]{4,2000}')
UK_PARTNER = os.path.join(HERE, '..', '..', 'data', 'partners', 'demo-uk.json')   # британский двойник /demo: курс и наценка
SHOP_LINKS = re.compile(r'(https?:|//[a-z0-9.-]+\.[a-z]{2,}|gdeslon|\berid=)', re.I)
TOKEN_MIN = 6                             # короче — слишком общее слово (роль «пуф»), ловило бы само себя
# имя товара на странице — нейтральное по роли: по-русски (`name`) и по-английски (`name_en`, словарь ролей живой витрины
# `data/names-en-dict.json` → `names_en.neutral`); цвет — `colour_en` (хвост цвета/материала из названия, без модели и магазина)
NEUTRAL_RU = {'тв-тумба': 'ТВ-тумба', 'стол обеденный': 'Обеденный стол', 'тумба прикроватная': 'Прикроватная тумба',
              'стол рабочий': 'Рабочий стол', 'стул рабочий': 'Рабочий стул', 'кровать детская': 'Детская кровать',
              'стол детский': 'Детский стол', 'стул детский': 'Детский стул'}


class BundleRefused(Exception):
    """Честный отказ собрать данные: страницу без вариантов открыть нельзя (`load()` упадёт), выдумывать комнату — тоже."""

    def __init__(self, code: str, detail: str = ''):
        super().__init__(f'{code}: {detail}')
        self.code, self.detail = code, detail


def quiz_rule() -> dict:
    """Правило опроса живого демо (`flat215_demo.build` кладёт его же в `D.quiz`)."""
    return json.load(open(os.path.join(HERE, 'rules', 'quiz.json'), encoding='utf-8'))


def default_ctx() -> dict:
    """Что берётся у живого демо: числа правил страницы, модель товара, правило опроса. Импорт `flat215_demo` тяжёлый — только здесь."""
    import flat215_demo as FD
    return {'rules': FD.page_rules(), 'msid_of': FD._msid, 'slot_band': FD._slot_band, 'quiz': quiz_rule(),
            'goods': _demo_goods, 'room_goods': _demo_room_goods, 'img_queue': queue_images, 'money_en': uk_money(), 'demo_feeds': _demo_feeds, 'dev_flat': dev_flat(), 'scene_live': scene_live}


PARTNERS_DIR = os.path.join(HERE, '..', '..', 'data', 'partners')


def dev_flat(root: str = PARTNERS_DIR) -> dict | None:
    """ОТДЕЛКА ЗАСТРОЙЩИКА В ТУРЕ (T-20261110-37 Г, план `tour-as-demo-01`): своего застройщика у пробы нет — по умолчанию отделка
    витрины, как в /demo: по-русски квартира-хозяйка витрины (`sources.demoData` = `/demo/demo-data.json`, не двойник), по-английски
    её британский двойник (`enTwin`, `data/partners/demo-uk.json`). Страница берёт группы опций карточкой `/api/apartments/<id>`
    (`index.html:loadFlatCard`, в туре — только опции, без шапки квартиры). → {'ru': id, 'en': id} или None."""
    try:
        apts = [a for fn in sorted(os.listdir(root)) if fn.endswith('.json')
                for a in (json.load(open(os.path.join(root, fn), encoding='utf-8')).get('apartments') or [])]
    except (OSError, ValueError):
        return None
    twins = {a.get('enTwin') for a in apts if a.get('enTwin')}
    own = next((a for a in apts if (a.get('sources') or {}).get('demoData') == '/demo/demo-data.json' and a.get('id') not in twins), None)
    if not own:
        return None
    en = own.get('enTwin') if own.get('enTwin') in {a.get('id') for a in apts} else own['id']
    return {'ru': own['id'], 'en': en}


def _demo_feeds() -> dict:
    import demo_feeds as DF
    return DF.load()


def _demo_goods(sid, role):
    """Товар каталога; фото — плитка витрины по ключу, если своей плитки нет (товар пула ленты, подставленный по слоту, T-37)."""
    import demo_feeds as DF
    return catalog_goods(sid, role, tile=DF.tile_of)


# ───────────────────────── товар как в /demo (T-20261110-25) ─────────────────────────

def demo_img(u) -> str | None:
    """Фото товара — плитка витрины `/demo` (`flat215_demo.fetch_images`: `img/<md5 адреса>.jpg`); тур отдаёт `img/*` переадресацией
    на `/demo/img/` (`lib/trial/tour.ts:SHARED_IMG`). `u` — адрес или адреса по порядку (`goods_img_urls`): первая лежащая плитка.
    Плитки нет — фото нет (как у предмета /demo, не скачавшего фото: «нет фото»). Плитки докачивает ночь (`cache_bank_images`)."""
    import flat215_demo as FD
    for x in ([u] if isinstance(u, str) else (u or [])):
        if isinstance(x, str) and x:
            name = hashlib.md5(x.encode()).hexdigest()[:16] + '.jpg'
            if os.path.isfile(os.path.join(FD.OUT, 'img', name)):
                return f'img/{name}'
    return None


def goods_img_urls(b: dict | None, m: dict | None) -> list:
    """Адреса фото товара по порядку (T-20261110-25/2): банка — как у товара `/demo`; затем каталога (`catalog_media`, адрес
    берётся в момент кэширования, банк не переписываем) — у товара без `img` в банке или с мёртвым адресом банка;
    третьим — `img_hd` каталога (адрес Гдеслона бывает 404, а HD магазина жив: люстра Vitaluce, z47-068 ❓14) — его качает второй проход `cache_bank_images`."""
    out: list = []
    for u in ((b or {}).get('img'), (m or {}).get('img'), (m or {}).get('img_hd')):
        if isinstance(u, str) and u and u not in out:
            out.append(u)
    return out


# ───────────────────────── плитки товаров банков пробы (T-20261110-25/2) ─────────────────────────
# Ночь (`refresh_daily.sh`, шаг `trial_images` сразу за сборкой витрины, до публикации): плитки ВСЕХ товаров банков пробы — тем же
# кодом (`flat215_demo.fetch_images`) в ту же папку (`flat215_demo.OUT/img`), публикует их та же выкладка витрины
# (`publish_demo.sh`: папка сборки целиком). Папку локально никто не чистит, поэтому уже скачанное не перекачивается.
IMG_DIR_CAP_MB = 300            # потолок папки плиток (диск DEV тесный): с ожидаемой докачкой выше — не качаем, WARN
IMG_EST_KB = 60                 # оценка на товар: плитка ~15 КБ + крупная ~36 КБ (замер demo-26 Д)
IMG_FAIL_WARN_SHARE = 0.25      # не скачалось больше этой доли попыток — WARN (обычные мёртвые ссылки фида — тише)


def _dir_mb(path: str) -> float:
    try:
        return sum(e.stat().st_size for e in os.scandir(path) if e.is_file()) / 1e6
    except OSError:
        return 0.0


def bank_img_plan(idx: dict, media) -> tuple[dict, dict]:
    """{sid: [адреса фото по порядку]} по всем товарам банков пробы + счёт источников: `bank` — адрес есть в банке,
    `catalog` — только в каталоге, `none` — нигде (останется «нет фото»)."""
    plan, src = {}, {'bank': 0, 'catalog': 0, 'none': 0}
    for sid, b in idx.items():
        mid, eid = sid.split('_', 1) if '_' in sid else (sid, '')
        urls = goods_img_urls(b, media(mid, eid) if eid else None)
        plan[sid] = urls
        src['bank' if b.get('img') else 'catalog' if urls else 'none'] += 1
    return plan, src


def cache_bank_images(idx: dict | None = None, media=None, fetch=None, imgdir: str | None = None, dry: bool = False,
                      log=print, queue: str | None = None) -> dict:
    """Докачать плитки товаров банков пробы. Первый проход — первый адрес у товаров без плитки; второй — адрес каталога у тех, чей
    адрес банка не скачался. Итог — счётчики (до/после, источники, отказы по причинам, размер папки) строками в журнал.
    `queue` — файл очереди фото поставленных туром товаров вне банка (`queue_images`, T-96/3): качаются вместе с банком; получившие
    плитку из очереди уходят."""
    import flat215_demo as FD
    idx = _bank() if idx is None else idx
    if media is None:
        import catalog_media as CM
        try:
            CM._load()
            media = CM.media
        except Exception as e:  # noqa: BLE001 — без каталога качаем адреса банка, громко
            log(f'WARN:trial_images: каталог недоступен ({str(e)[:120]}) — только адреса банка')
            media = lambda mid, eid: None  # noqa: E731
    fetch = fetch or FD.fetch_images
    imgdir = imgdir or os.path.join(FD.OUT, 'img')

    def has(u):
        return os.path.isfile(os.path.join(imgdir, FD.img_name(u)))

    def tiled():
        return sum(1 for us in plan.values() if any(has(u) for u in us))

    plan, src = bank_img_plan(idx, media)
    queued = ({k: v for k, v in read_img_queue(queue).items() if k not in plan and v}   # поставленные туром вне банка (T-96/3)
              if queue else {})
    for k, v in queued.items():                     # очередь, поставленная до `img_hd`: адрес HD каталога — следом (второй проход)
        mid, eid = k.split('_', 1) if '_' in k else (k, '')
        queued[k] = v + [u for u in goods_img_urls(None, media(mid, eid) if eid else None) if u not in v]
    plan.update(queued)
    if queue:
        src['queue'] = len(queued)
    before = tiled()
    need = sorted({us[0] for us in plan.values() if us and not any(has(u) for u in us)})
    size0 = _dir_mb(imgdir)
    st = {'goods': len(plan), 'tiled_before': before, 'sources': src, 'to_fetch': len(need), 'dir_mb_before': round(size0, 1)}
    log(f'плитки товаров пробы: товаров {len(plan)}, с плиткой {before}; адрес фото — из банка {src["bank"]}, только из каталога '
        f'{src["catalog"]}, нигде {src["none"]}; качать {len(need)}; папка {size0:.1f} МБ')
    if dry:
        return st
    if size0 + len(need) * IMG_EST_KB / 1000 > IMG_DIR_CAP_MB:
        log(f'WARN:trial_images: папка плиток {size0:.0f} МБ + ~{len(need) * IMG_EST_KB / 1000:.0f} МБ докачки > потолка '
            f'{IMG_DIR_CAP_MB} МБ — не качаю')
        return {**st, 'capped': True}
    r1 = fetch(need, imgdir) if need else {'got': {}, 'fail': {}}
    # второй адрес (каталога) — только тем, у кого первый не скачался
    alt = sorted({u for us in plan.values() if us and not any(has(x) for x in us) for u in us[1:]})
    r2 = fetch(alt, imgdir) if alt else {'got': {}, 'fail': {}}
    after = tiled()
    fail: dict = {}
    for r in (r1, r2):
        for k, v in (r.get('fail') or {}).items():
            fail[k] = fail.get(k, 0) + v
    tried = len(need) + len(alt)
    size1 = _dir_mb(imgdir)
    st.update({'catalog_retry': len(alt), 'tiled_after': after, 'fail': fail, 'dir_mb_after': round(size1, 1)})
    if queued:
        rest = {k: v for k, v in read_img_queue(queue).items() if not any(has(u) for u in queued.get(k, v))}   # с адресом HD, добавленным выше
        write_atomic(queue, rest)
        st['queue_left'] = len(rest)
    log(f'плитки товаров пробы: с плиткой {before} → {after} из {len(plan)}; адрес каталога вторым — {len(alt)}; '
        f'{FD.fail_text(fail)}; без адреса фото — {src["none"]}; папка {size0:.1f} → {size1:.1f} МБ')
    nfail = sum(fail.values())
    if tried and nfail > tried * IMG_FAIL_WARN_SHARE:
        log(f'WARN:trial_images: не скачалось {nfail} из {tried} попыток — {FD.fail_text(fail)}')
    return st


def _bank_sid(it: dict) -> str | None:
    s = it.get('sid')
    if isinstance(s, str) and s:
        return s.replace(':', '_', 1)
    return f"{it['mid']}_{it['eid']}" if it.get('mid') and it.get('eid') else None


def bank_index(paths: list | None = None) -> dict:
    """{sid «mid_eid»: товар банка} — банки, из которых этапы пробы берут мебель: гостиная (`trial_demo.sets_path`, env `TRIAL_SETS`)
    и спальня (env `TRIAL_BEDROOM_SETS` или `sets-bedroom.json`). Товар — любой словарь с названием и ключом поставщика (наборы,
    `alternates`). Нет файла — пропуск."""
    if paths is None:
        paths = [TD.sets_path(), os.environ.get('TRIAL_BEDROOM_SETS') or os.path.join(HERE, 'sets-bedroom.json')]
    idx: dict = {}

    def walk(o):
        if isinstance(o, dict):
            sid = _bank_sid(o) if o.get('name') else None
            if sid:                     # в банке есть и урезанные копии товара (название + цена) — поля сливаем, первое непустое
                cur = idx.setdefault(sid, {})
                cur.update({k: v for k, v in o.items() if v not in (None, '') and cur.get(k) in (None, '')})
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    for p in paths:
        if p and os.path.isfile(p):
            walk(json.load(open(p, encoding='utf-8')))
    return idx


def catalog_goods(sid: str | None, role: str, bank: dict | None = None, tile=None) -> dict | None:
    """Товар по ключу `sid` («mid_eid») — ровно как у товара `/demo` (`flat215_demo._sku`): название, фото, партнёрская ссылка и
    магазин — из товара БАНКА, цена — текущая из каталога `catalog_media`, нет её — цена банка. Товара нет в банке (старые сцены) —
    всё из каталога. `_imgs` — адреса фото по порядку (внутреннее, как у `room_goods`: очередь кэша плиток в `_Goods`). Английское название — `trial_demo._names_en` (правило живой витрины). Не нашли / без названия / без цены — None
    (предмет остаётся нейтральным); каталог говорит «ушёл из продажи» — None и для товара банка (как демо снимает его из банка). Каталог недоступен — исключение."""
    if not isinstance(sid, str) or '_' not in sid:
        return None
    mid, eid = sid.split('_', 1)
    import catalog_media as CM
    m = CM.media(mid, eid) or {}
    b = (bank if bank is not None else _bank()).get(sid)
    if m.get('state') == 'gone':                          # снят с продажи — и товар банка тоже (`flat215_demo.drop_unavailable`, T-96)
        return None
    if b:
        src, price = b, m.get('price') or b.get('price')
    elif m:
        src, price = m, m.get('price')
    else:
        return None
    # НАЗВАНИЕ — ПО ЕДИНОМУ ПРАВИЛУ (`product_names.pick_name`, T-20261119-97): живой каталог, а не имя из банка (банк обновляется оборотом и отстаёт от фида)
    name = PN.pick_name(m) or PN.clean(src.get('name') or '') or None   # нет в каталоге — имя банка, но пробелы по тому же правилу (T-20261119-105/1)
    if not name or not isinstance(price, (int, float)) or not price > 0:
        return None
    # ссылка и магазин: товар банка, а у урезанной копии банка (название + цена) их нет — каталог (иначе у товара в туре нет «В магазин»)
    url = next((x['url'] for x in (src, m) if URL_RE.fullmatch(str(x.get('url') or ''))), None)
    shop = src.get('shop') or m.get('shop') or None
    ne = TD._names_en({'name': name, 'mid': mid, 'eid': eid}, role)
    urls = goods_img_urls(b, m)         # адреса фото по порядку — `_Goods` ставит их в очередь кэша плиток, если плитки ещё нет
    img = demo_img(urls) or (tile(sid) if tile else None)
    art = showcase_art(img)                  # срез поля у картины (нет среза — поля нет, плитка как раньше); пропорция — только вместе со срезом (он обрезан под неё)
    out = {'name': name, 'name_en': ne.get('name_en') or None, 'colour_en': ne.get('colour_en') or None, 'price': int(price),
           'img': img, 'url': url, 'shop': shop, '_imgs': urls}
    if art:
        out['img_art'] = art
        asp = showcase_aspect(img)
        if asp:
            out['img_aspect'] = asp
    return out


# ───────────────────────── предложение `room_catalog` (T-20261112-96/3, ответ Codex В2) ─────────────────────────
# Мебель спальни (и прихожей) стадия берёт из `room_catalog` своей комнаты; `catalog_goods` читает только банк и `products`, и кровать
# каталога на странице подменялась витринной (45 из 45 на трёх турах). Здесь — то же предложение из ЕГО таблицы: название, магазин,
# цена, партнёрская ссылка, фото; показываемое — тем же предикатом, что отбор (`<модуль комнаты>.shown_where`: цена, живое фото,
# свежий фид). Строки комнаты — одним запросом на процесс (как `catalog_media._load`); база недоступна — исключение, не «ушёл».
_ROOM_ROWS: dict = {}
ROOM_ROW_COLS = 'shop_mid, external_id, name, shop, price_rub, url, image_url, image_url_hd'


def room_rows(room: str, get=None) -> dict:
    """{'mid_eid': строка} показываемых строк `room_catalog` комнаты (`catalog_items._rc(room).shown_where`)."""
    if room not in _ROOM_ROWS:
        import catalog_items as CI
        M = CI._rc(room)
        rows = (get or CI.fetch)(f'select {ROOM_ROW_COLS} from room_catalog where {M.shown_where(M.rules())}')
        _ROOM_ROWS[room] = {f'{r[0]}_{r[1]}': r for r in rows}
    return _ROOM_ROWS[room]


def room_goods(sid: str | None, role: str, room: str, bank: dict | None = None, tile=None, rows: dict | None = None) -> dict | None:
    """Товар `room_catalog` комнаты по ключу «mid_eid» — поля как у `catalog_goods`; фото — плитка витрины по адресу банка (ночь качает
    банк), затем адресам строки; `_imgs` — адреса по порядку (внутреннее: очередь кэша фото, `_Goods`). Строки нет среди показываемых
    (ушла из фида, без цены, мёртвое фото) или без названия/цены — None."""
    if not isinstance(sid, str) or '_' not in sid:
        return None
    r = (rows if rows is not None else room_rows(room)).get(sid)
    if r is None:
        return None
    mid, eid = sid.split('_', 1)
    name, shop, url = PN.clean(r[2]) if r[2] else r[2], r[3], r[5]   # строка room_catalog — комнатная ветка единого правила `product_names`; пробелы — как у витрины
    try:
        price = float(r[4]) if r[4] not in (None, '') else None
    except (TypeError, ValueError):
        price = None
    if not name or price is None or not price > 0:
        return None
    b = (bank if bank is not None else _bank()).get(sid)
    urls = goods_img_urls(b, {'img': r[6]})
    if r[7] and r[7] not in urls:
        urls.append(r[7])
    ne = TD._names_en({'name': name, 'mid': mid, 'eid': eid}, role)
    return {'name': name, 'name_en': ne.get('name_en') or None, 'colour_en': ne.get('colour_en') or None, 'price': int(round(price)),
            'img': demo_img(urls) or (tile(sid) if tile else None),
            'url': url if URL_RE.fullmatch(str(url or '')) else None, 'shop': shop or None, '_imgs': urls}


def _demo_room_goods(sid, role, room):
    import demo_feeds as DF
    return room_goods(sid, role, room, tile=DF.tile_of)


def offer_origin(origin) -> str:
    """Источник предложения куска стадии; нет или чужой — `products` (старые куски и гостиная — как было)."""
    return origin if origin in OFFER_ORIGINS else 'products'


# ОЧЕРЕДЬ ФОТО (Codex В2: ночь кэширует банк и представителей /demo, а не все 1376 кроватей каталога): товар, поставленный туром без
# плитки фото, — адреса в очередь; ночной шаг `trial_images` (`cache_bank_images`) качает их вместе с банком, перевыпуск тура берёт плитку.
IMG_QUEUE = os.environ.get('TRIAL_IMG_QUEUE') or os.path.join(os.path.expanduser('~'), 'remlab-logs', 'trial', 'img-queue.json')
IMG_QUEUE_CAP = 3000                     # потолок очереди (товаров): старые вытесняются


def read_img_queue(path: str | None = None) -> dict:
    try:
        q = json.load(open(path or IMG_QUEUE, encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return {k: [u for u in v if isinstance(u, str) and u] for k, v in q.items() if isinstance(v, list)} if isinstance(q, dict) else {}


def queue_images(want: dict, path: str | None = None) -> int:
    """{sid: [адреса]} → в очередь (слияние, новые — в конец, потолок `IMG_QUEUE_CAP`). → сколько новых."""
    if not want:
        return 0
    path = path or IMG_QUEUE
    q = read_img_queue(path)
    new = 0
    for sid, urls in want.items():
        if urls and sid not in q:
            new += 1
        if urls:
            q.pop(sid, None)
            q[sid] = list(urls)
    if len(q) > IMG_QUEUE_CAP:
        q = dict(list(q.items())[-IMG_QUEUE_CAP:])
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    write_atomic(path, q)
    return new


_BANK: dict | None = None


def _bank() -> dict:
    global _BANK
    if _BANK is None:
        _BANK = bank_index()
    return _BANK


def uk_money() -> dict | None:
    """Английская цена — ровно как у английского `/demo` (`index.html:fxRateOf`): рубли × курс карточки британского двойника × его
    наценка (`demoMask.priceMarkup`, владелец 30.10 demo-31). Источник один — `data/partners/demo-uk.json`; нет/кривой — None
    (страница на английском тогда цену не пишет)."""
    try:
        p = json.load(open(UK_PARTNER, encoding='utf-8'))
    except (OSError, ValueError):
        return None
    fx = p.get('fx') or {}
    if not (fx.get('from') == 'RUB' and fx.get('to') == p.get('currency') and isinstance(fx.get('rate'), (int, float)) and fx['rate'] > 0):
        return None
    twin = next((a for a in p.get('apartments') or [] if (a.get('sources') or {}).get('demoData') == '/demo/demo-data.json'
                 and a.get('demoMask')), None)
    mk = ((twin or {}).get('demoMask') or {}).get('priceMarkup')
    return {'currency': p['currency'], 'fx': {k: fx.get(k) for k in ('from', 'to', 'rate', 'asOf')},
            'priceMarkup': mk if isinstance(mk, (int, float)) and mk > 0 else 1}


class _Goods:
    """Обёртка резолвера товара на одну сборку: каталог недоступен — товары выключаются на всю сборку (флаг `goods_unavailable`),
    тур собирается как раньше, без цен, а не падает.

    СОСТОЯНИЕ ПРЕДЛОЖЕНИЯ (T-20261112-96/3, Codex В2): `available` (товар с фото) · `media_missing` (товар есть, плитки фото ещё нет —
    адреса в очередь кэша `want_img`) · `gone` (не продаётся / нет в каталоге) · `catalog_down` (база недоступна — это не «ушёл») ·
    `no_resolver` (у источника нет резолвера в контексте). Счёт — `states` {источник: {состояние: n}} в журнал сборки.
    `fn(sid, role)` — `products`; `room_fn(sid, role, room)` — `room_catalog` комнаты."""

    def __init__(self, fn, room_fn=None):
        self.fn, self.room_fn, self.down = fn, room_fn, None
        self.states: dict = {}
        self.want_img: dict = {}

    def peek(self, sid, role, origin=None):
        """Товар как `offer`, но без счёта состояний (`states`) и без очереди фото: для сверки карточек (`unify_cards`) — журнал сборки не искажается."""
        want = dict(self.want_img)
        g = self.offer(sid, role, origin, count=False)[1]
        self.want_img = want
        return g

    def offer(self, sid, role, origin=None, count=True) -> tuple:
        """→ (состояние, товар | None)."""
        origin = offer_origin(origin)
        room = origin.split(':', 1)[1] if origin.startswith('room_catalog:') else None
        fn = self.fn if room is None else self.room_fn
        if not fn:
            st, g = 'no_resolver', None
        elif self.down:
            st, g = 'catalog_down', None
        else:
            try:
                g = fn(sid, role) if room is None else fn(sid, role, room)
                g = dict(g) if g else None
                imgs = g.pop('_imgs', None) if g else None
                st = 'gone' if not g else 'available' if g.get('img') else 'media_missing'
                if st == 'media_missing' and imgs:
                    self.want_img[sid] = imgs
            except Exception as e:  # noqa: BLE001 — сбой каталога не роняет тур: без товаров, с флагом
                self.down = str(e)[:200]
                st, g = 'catalog_down', None
        if sid and count:
            c = self.states.setdefault(origin, {})
            c[st] = c.get(st, 0) + 1
        return st, g

    def __call__(self, sid, role, origin=None):
        return self.offer(sid, role, origin)[1]


def put_pid(sku: dict, sid) -> dict:
    """`sku.pid` по ключу товара `sid` (на месте). Товар предмета сменился — ключ прежнего товара не остаётся: без `sid` поля нет."""
    if isinstance(sku, dict):
        sku.pop(PID_KEY, None)
        p = pid_of(sid)
        if p:
            sku[PID_KEY] = p
    return sku


def attach_goods(sku: dict, sid, role: str, goods, origin=None) -> dict:
    """Поля товара /demo в `sku` (на месте): название и английское название, цвет, цена, фото, ссылка, магазин. Нет товара — как было.
    `origin` — источник предложения (`OFFER_ORIGINS`; резолвер — `_Goods`). Товар меняет ТОЛЬКО поля товара: модель, размеры рамы и
    спального места — поставленного предмета (инвариант Codex В2: `msid/w/d/h/sleep_w` до и после одинаковы)."""
    if not (goods and sid):
        return sku
    g = goods(sid, _base_role(role), origin) if isinstance(goods, _Goods) else goods(sid, _base_role(role))
    if g:
        if g.get('img'):
            sku.pop('img_art', None)             # срез и пропорция — от фото ПРЕЖНЕГО товара: с новым фото без своего среза не остаются
            sku.pop('img_aspect', None)
        sku.update({k: v for k, v in g.items() if v not in (None, '') and k in GOODS_ONLY})
    return sku


# ───────────────────────── срез поля у картины (T-20261219-kartiny-fon) ─────────────────────────
# Плитка картины на витрине — фото с белым/серым полем; 3D рисует полотно срезом `img/<имя>-art.jpg` (`fromDemo.ts:wallArtItems`: `img_art ?? img`),
# а срез и пропорцию вырезки пишет только сборка витрины (`wall_art.annotate_crop`, `flat_orient.annotate_aspect`). Тур собирает `sku` по белому
# списку ключей, поэтому срез сюда подтягиваем сами — тем же путём, что плитку: лежит в папке витрины И отдаётся продом (иначе чёрное полотно, z47-040).
_SHOWCASE_ASPECT: dict = {}


def showcase_art(img, published=None) -> str | None:
    """`img/<имя>-art.jpg` для плитки `img/<имя>.jpg`, если срез лежит в папке витрины и отдаётся продом (`published(путь)`, по умолчанию
    `opus_dekor.na_prode`). Нет среза (не картина, плитка без поля, ещё не выложен) — None: тур рисует плитку как раньше."""
    if not (isinstance(img, str) and re.fullmatch(r'img/[0-9a-f]{16}\.jpg', img)):
        return None
    import flat215_demo as FD
    art = img[:-4] + '-art.jpg'
    if not os.path.isfile(os.path.join(FD.OUT, art)):
        return None
    if published is None:
        import opus_dekor as OD
        published = OD.na_prode
    return art if published(art) else None


def showcase_aspect(img) -> float | None:
    """Пропорция вырезки (`sku.img_aspect`) плитки `img` по данным витрины (`demo-data.json`, ленты и декор вариантов): ту же цифру `/demo`
    отдаёт сцене, и срез обрезан под ЕЁ ориентацию (`wall_art.annotate_crop`). Нет витрины/плитки в данных — None."""
    import flat215_demo as FD
    dd_path = os.path.join(FD.OUT, 'demo-data.json')
    try:
        mt = os.path.getmtime(dd_path)
    except OSError:
        return None
    if _SHOWCASE_ASPECT.get('mtime') != (dd_path, mt):
        by: dict = {}
        try:
            data = json.load(open(dd_path, encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        rows = [p for lst in (data.get('feeds') or {}).values() for p in lst if isinstance(p, dict)]
        rows += [d.get('sku') or {} for v in data.get('variants') or [] for d in (v.get('items') or []) + (v.get('decor') or [])]
        for p in rows:
            if isinstance(p, dict) and p.get('img') and isinstance(p.get('img_aspect'), (int, float)):
                by[p['img']] = float(p['img_aspect'])
        _SHOWCASE_ASPECT.clear()
        _SHOWCASE_ASPECT.update({'mtime': (dd_path, mt), 'by': by})
    return _SHOWCASE_ASPECT['by'].get(img)


def put_swatches(variants: list, swatch=None) -> int:
    """ЦВЕТ ТОВАРА НА ПЛАНЕ (T-20261112-29, владелец: «на схеме диван фиолетовый, а в 3D бежевый»): каждому предмету с плиткой витрины —
    `sku.swatch` '#rrggbb' тем же правилом, что образцы цвета /demo (`flat215_demo.swatch_hex` → `_swatch_tone`: цвет ткани по фото).
    Схема комнаты и план рисуют предмет этим цветом (`index.html:planCol`); нет плитки — нейтральный цвет роли. → сколько отмечено."""
    if swatch is None:
        try:
            import flat215_demo as FD
        except Exception:  # noqa: BLE001 — без модуля витрины (тесты без окружения) план рисует нейтральным цветом роли
            return 0
        cache: dict = {}
        swatch = lambda img: FD.swatch_hex(img, FD.OUT, cache)   # noqa: E731
    n = 0
    for v in variants:
        for it in (v.get('items') or []) + (v.get('decor') or []):
            sk = it.get('sku') if isinstance(it, dict) else None
            if not isinstance(sk, dict) or not sk.get('img') or sk.get('swatch'):
                continue
            h = swatch(sk['img'])
            if h:
                sk['swatch'] = h
                n += 1
    return n


def goods_meta(variants: list, money_en) -> dict:
    """`trial.goods` — у предметов есть товары (страница показывает цены, фото и «В магазин», как /demo); `trial.money_en` — курс и
    наценка английской цены. Товаров нет — полей нет (страница — прежний режим без цен)."""
    has = any(isinstance((it.get('sku') or {}).get('price'), (int, float)) for v in variants for it in v.get('items') or [])
    return {'goods': True, **({'money_en': money_en} if money_en else {})} if has else {}


# ───────────────────────── этажи ─────────────────────────

_STOREY_WORDS = (
    (r'\b(basement|cellar|цокол\w*|подвал\w*)\b', -1), (r'\bground\b', 0), (r'\b(first|1st)\s+(floor|level|storey)\b', 1),
    (r'\b(second|2nd)\s+(floor|level|storey)\b', 2), (r'\b(third|3rd)\s+(floor|level|storey)\b', 3),
    (r'\b(fourth|4th)\s+(floor|level|storey)\b', 4), (r'\bпервый\s+этаж\b', 1), (r'\bвторой\s+этаж\b', 2), (r'\bтретий\s+этаж\b', 3),
)
_STOREY_NUM = (r'\b(?:floor|level|storey)\s*(\d{1,2})\b', r'\b(\d{1,2})(?:-?(?:й|ой))?\s+этаж\b', r'\bэтаж\s*(\d{1,2})\b')


def storey_of(title: str | None) -> int | None:
    """Этаж по подписи панели; нет слова об этаже или подпись называет два разных (`Ground and First Floor`) — неизвестно."""
    s = re.sub(r'lower[\s-]*ground', 'basement', str(title or '').lower())
    found = {v for pat, v in _STOREY_WORDS if re.search(pat, s)}
    found |= {int(m) for pat in _STOREY_NUM for m in re.findall(pat, s)}
    return found.pop() if len(found) == 1 else None


def panel_part(title: str | None) -> tuple[str, str] | None:
    """Панель — не этаж, а отдельная часть дома с именем помещения («Garage», «Гараж»): → (по-русски, по-английски), иначе None.
    T-20261111-11 (bs30): панель «Garage» на плане тура подписывалась «Этаж 3» и снимала подтверждение этажей дома."""
    src = re.sub(r'\s+', ' ', str(title or '').strip())
    if not src or storey_of(src) is not None:
        return None
    if src.isupper():
        src = ' '.join(w if len(w) <= 3 else w[:1] + w[1:].lower() for w in src.split(' '))
    if _CYR.search(src):
        en = _tr_room(src, ROOM_RU_EN, 'and')
        return (src[:1].upper() + src[1:], en[:1].upper() + en[1:]) if en and not _CYR.search(en) else None
    ru = _tr_room(src, ROOM_EN_RU, 'и')
    return (ru[:1].upper() + ru[1:], src) if ru else None


def storeys(panels: list) -> tuple[dict, list]:
    """Индекс панели → этаж. Этаж считается подтверждённым, только если подписаны ВСЕ панели этажей и разными этажами; панель —
    часть дома с именем помещения (`panel_part`: гараж) — не этаж, этажа у неё нет и подтверждение она не снимает."""
    idx = [i for i, p in enumerate(panels) if panel_part(p.get('title')) is None]
    vals = [storey_of(panels[i].get('title')) for i in idx]
    if not idx or any(v is None for v in vals) or len(set(vals)) != len(vals):
        return {}, ['storey_unconfirmed'] if len(idx) > 1 else []
    return dict(zip(idx, vals)), []


_NUMBERED = re.compile(r'^(.*?)\s*(\d{1,3})$')


def room_order(panels: list, storey_map: dict) -> list:
    """Комнаты в порядке показа (главная, список): этажи снизу вверх (этаж подтверждён — по нему, иначе по порядку панелей), внутри
    этажа — как на чертеже, но одноимённые с номером («Bedroom 2», «Bedroom 1») — по номеру на своих же местах (TG 593: «Спальня 2»
    шла раньше «Спальни 1»). Остальные не двигаются."""
    out = []
    for i in sorted(range(len(panels)), key=lambda i: (storey_map.get(i, 0), i)):
        src = panels[i]['rooms']
        rooms = list(src)
        groups: dict = {}
        for k, r in enumerate(src):
            m = _NUMBERED.match(str(r.get('name') or '').strip())
            if m and m.group(1).strip():
                groups.setdefault(m.group(1).strip().lower(), []).append((int(m.group(2)), k))
        for g in groups.values():                     # места группы те же, комнаты на них — по номеру
            for pos, (_, k) in zip(sorted(k for _, k in g), sorted(g)):
                rooms[pos] = src[k]
        out += rooms
    return out


# ───────────────────────── геометрия комнаты ─────────────────────────

def _num(v: float) -> float | int:
    r = round(float(v), 1)
    return int(r) if r == int(r) else r


def _openings_for_page(ops: list) -> list:
    """Проёмы ядра → формат `room.openings` страницы: служебное (`_…`) снято; проход без полотна (`door` без дуги) — `opening`,
    как `trial_demo.core_room(render=True)`: дверь в проходе рисовать нечем."""
    out = []
    for src in ops:
        o = {k: v for k, v in src.items() if not k.startswith('_')}
        if o.get('kind') == 'door' and not o.get('swing_cm'):
            o = {k: v for k, v in o.items() if k != 'swing_cm'}
            o['kind'] = 'opening'
        out.append(o)
    return out


# отказы подбора ядра, нужные только МЕБЕЛИ: дверь, задетая углом ядра, и проём, которому на ядре не нашлось места. Стены они не касаются
# (проёмы листа — в `trial_bundle.panels[].openings`, контур — в `poly`), поэтому версия «только стены» (`walls_only`) их не принимает за отказ
WALLS_ONLY_IGNORED = ('opening_cut_by_core', 'opening_unplaced')


def core_geometry(panel: dict, room: dict, cfg: dict, walls_only: bool = False) -> dict:
    """Ядро комнаты и проёмы по её стенам (шаги `trial_room.adapt` без мебельных отказов) → w, d, openings. Отказ — `Refusal`.
    `walls_only` — версия «только стены» (путь Этажей, мебели нет — T-20261202-10): ядро нужно лишь как коробка комнаты, поэтому отказы,
    важные одной мебели (`WALLS_ONLY_IGNORED`), версию не роняют — берётся лучший кандидат без них, а когда свободного прямоугольника нет совсем
    (`no_core`) — габарит контура комнаты. Геометрические отказы (`opening_ambiguous`, ядро вне контура, `contour_distorted` кадра) — как были.
    Без флага — побайтно прежнее: мебельный путь отказывает по-прежнему."""
    from planner.geometry import largest_free_rectangles
    ours, amb = TR._openings_of(panel, room, cfg)
    if amb:
        raise TR.Refusal('opening_ambiguous', '; '.join(f"{o['kind']} {o['widthCm']:.0f} см в {o['_d']:.0f} см от стены" for o in amb))
    fr = TR.room_frame(panel, room, cfg)
    ops = TR.place_openings(fr, ours, cfg)
    rects = [g.bounds for g in largest_free_rectangles(fr['poly'], min_side_cm=cfg['core_min_side_cm'], limit=24)]
    if not rects:
        if not walls_only:
            raise TR.Refusal('no_core')
        # только стены: комнате мельче `core_min_side_cm` ядра не найти — коробка по габариту контура (`approx` покажет, что ядро меньше)
        rects = [fr['poly'].bounds]
        cands = [TR.core_candidate(fr['poly'], rects[0], ops, TR.need_group(), cfg)]
        cands[0]['reasons'] = [r for r in cands[0]['reasons'] if r.split(':')[0] not in ('core_outside',) + WALLS_ONLY_IGNORED]
    else:
        cands = [TR.core_candidate(fr['poly'], r, ops, TR.need_group(), cfg) for r in rects[:int(cfg['core_candidates'])]]
    blocking = [[r for r in c['reasons'] if r.split(':')[0] not in FURNITURE_ONLY_REASONS] for c in cands]
    ok = [c for c, b in zip(cands, blocking) if not b]
    if not ok and walls_only:      # чистого кандидата нет (иначе — побайтно прежний выбор): берём лучшего без мебельных отказов
        relaxed = [[r for r in b if r.split(':')[0] not in WALLS_ONLY_IGNORED] for b in blocking]
        ok = [c for c, b in zip(cands, relaxed) if not b]
    ok.sort(key=lambda c: (not c['light_on_core'], -c['area_m2']))
    if not ok:
        why = [r.split(':')[0] for b in blocking for r in b]
        code = 'opening_cut_by_core' if 'opening_cut_by_core' in why else 'no_core'
        raise TR.Refusal(code, '; '.join(f"ядро {c['w']:.0f}×{c['d']:.0f}: {', '.join(b)}" for c, b in zip(cands, blocking)))
    best = ok[0]
    return {'w': _num(best['w']), 'd': _num(best['d']), 'openings': _openings_for_page(TR.solver_openings(best, cfg))}


ANNEX_TOL_CM = 1.5


def _portals(ops: list) -> list:
    return sorted((o['wall'], float(o['offset_cm']), float(o['width_cm'])) for o in ops
                  if o.get('kind') == 'opening' or (o.get('kind') == 'door' and o.get('swing_cm') == 0))


def annexes_of(panel: dict, room: dict, geo: dict, cfg: dict) -> list:
    """Пристройки 3D-комнаты (`trial_room.annexes`, T-20261111-08) для ГОТОВОЙ коробки `geo` (w, d, openings): ядро ищется заново
    по контуру комнаты — то, у которого те же размеры и те же порталы-стыки. Так одно правило и у новой сборки, и у пересборки
    (`trial_reissue`: коробка прежняя, ядра в ней нет), без нового поля в записях стадий. Порталов нет — пристроек нет (быстро);
    ядро не нашлось (гостиная, расширенная мебелью к стенам ниш, `core_extended`) или проёмы неоднозначны — пусто, портал как был."""
    if not _portals(geo.get('openings') or []):
        return []
    m = _core_of(panel, room, geo, cfg)
    return TR.annexes(m[0], m[1], cfg) if m else []


def frames_of(panel: dict, room: dict, cfg: dict) -> list:
    """Кадры комнаты по порядку предпочтения: нынешний (`room_frame`: при А3 — по внутренним граням) и, если он иной, осевой `ortho_frame`: готовая коробка
    могла быть собрана до А3 (ядро по осям) — ей годится второй. Отказ первого (`Refusal`) — наружу."""
    fr = TR.room_frame(panel, room, cfg)
    return [fr] + ([TR.ortho_frame(room['contour'], cfg)] if fr.get('wall') else [])


def _core_of(panel: dict, room: dict, geo: dict, cfg: dict):
    """Ядро ГОТОВОЙ коробки `geo` в кадре контура комнаты: прямоугольник тех же размеров с теми же порталами-стыками →
    (кандидат ядра, проёмы в кадре, кадр `ortho_frame`); не нашлось или проёмы неоднозначны — None."""
    try:
        frames = frames_of(panel, room, cfg)
    except TR.Refusal:
        return None
    for fr in frames:
        m = _core_of_in(panel, room, geo, cfg, fr)
        if m:
            return m
    return None


def _core_of_in(panel: dict, room: dict, geo: dict, cfg: dict, fr: dict):
    """`_core_of` в заданном кадре `fr`."""
    want = _portals(geo.get('openings') or [])
    try:
        ours, amb = TR._openings_of(panel, room, cfg)
        if amb:
            return None
        ops = TR.place_openings(fr, ours, cfg)
    except TR.Refusal:
        return None
    return _core_match(fr, ops, geo, want, cfg)


def _core_match(fr: dict, ops: list, geo: dict, want: list, cfg: dict):
    """Ядро тех же размеров с теми же порталами-стыками среди прямоугольников контура при проёмах `ops` → (ядро, ops, кадр) | None."""
    from planner.geometry import largest_free_rectangles
    seen = set()
    for side in (float(cfg['core_min_side_cm']), 150.0):         # 150 — ядра спален уже порога гостиной (`trial_bedroom`)
        for g in largest_free_rectangles(fr['poly'], min_side_cm=side, limit=48):
            rect = tuple(round(v, 1) for v in g.bounds)
            if rect in seen:
                continue
            seen.add(rect)
            if abs(rect[2] - rect[0] - float(geo['w'])) > ANNEX_TOL_CM or abs(rect[3] - rect[1] - float(geo['d'])) > ANNEX_TOL_CM:
                continue
            cand = TR.core_candidate(fr['poly'], g.bounds, ops, TR.need_group(), cfg)
            so = TR.solver_openings(cand, cfg)
            # собранная до T-20261112-96/3 коробка — без портала углубления (`_junction` 'recess': там была стена): сверяем и без него
            old = [o for o in so if o.get('_junction') != 'recess']
            for i, got in enumerate((_portals(so), _portals(old))):
                if len(got) == len(want) and all(p[0] == q[0] and abs(p[1] - q[1]) <= ANNEX_TOL_CM and abs(p[2] - q[2]) <= ANNEX_TOL_CM
                                                 for p, q in zip(got, want)):
                    if i >= 1 and len(old) < len(so):        # у старой коробки там стена — пристройки углубления за ней нет
                        cand = dict(cand, residues=[r for r in cand['residues'] if r['kind'] != 'recess'])
                    return cand, ops, fr
    return None


OUTDOOR_GAP_MAX_CM = 80.0        # наружная стена между ядром и балконом: толщина стены листа с запасом
OUTDOOR_OVERLAP_MIN_CM = 60.0    # общая часть стороны ядра и балкона: меньше — балкон соседней комнаты, виден лишь углом


def outdoor_of(panel: dict, room: dict, geo: dict, cfg: dict, annexes: list = ()) -> list:
    """БАЛКОН В 3D КОМНАТЫ (T-20261111-20/2, владелец TG 1624: «все элементы, как на плане»): уличное помещение панели
    (флаг `outdoor`) за стороной ядра комнаты или её пристройки `annexes` (терраса у хвоста Г-образной гостиной) → пристройка `outdoor: true` той же формы, что `annexes` (x, y — от юго-западного угла
    ядра, оси те же). Рисует `lib/viewer3d/rooms.ts:buildOutdoor`: плита и ограждение, без стен и потолка; выход — дверь в стене самой
    комнаты (её проёмы), поэтому у пристройки проёмов нет. Толщина наружной стены между ними (`OUTDOOR_GAP_MAX_CM`) снимается:
    плита примыкает к стене комнаты. Балкон у стены нескольких комнат — в 3D каждой; меньше `OUTDOOR_OVERLAP_MIN_CM` общей стороны —
    не её балкон. Нет уличных помещений или ядра — пусто."""
    outs = [r for r in panel.get('rooms') or [] if OUTDOOR in (r.get('flags') or []) and r is not room]
    if not outs:
        return []
    m = _core_of(panel, room, geo, cfg)
    if m is None:
        return []
    from shapely.geometry import Polygon
    cx, cy = m[0]['rect'][:2]
    T = m[2]['T']
    # части комнаты в 3D: ядро и её пристройки (хвост Г-образной гостиной у террасы — TGva) — в кадре контура
    parts = [tuple(m[0]['rect'])] + [(cx + a['x'], cy + a['y'], cx + a['x'] + a['w'], cy + a['y'] + a['d'])
                                     for a in annexes if not a.get('outdoor')]
    res = []
    for o in outs:
        b = o.get('bbox') or {}
        ring = o.get('contour') or ([[b['x'], b['y']], [b['x'] + b['w'], b['y']], [b['x'] + b['w'], b['y'] + b['d']],
                                     [b['x'], b['y'] + b['d']]] if b else None)
        if not ring:
            continue
        bx0, by0, bx1, by1 = Polygon([T(p) for p in ring]).buffer(0).bounds
        w, d = bx1 - bx0, by1 - by0
        hit = None
        for x0, y0, x1, y1 in parts:
            sides = {'south': (max(bx0, x0), min(bx1, x1), y0 - by1), 'north': (max(bx0, x0), min(bx1, x1), by0 - y1),
                     'west': (max(by0, y0), min(by1, y1), x0 - bx1), 'east': (max(by0, y0), min(by1, y1), bx0 - x1)}
            for wall, (lo, hi, gap) in sides.items():
                if hi - lo >= OUTDOOR_OVERLAP_MIN_CM and -ANNEX_TOL_CM <= gap <= OUTDOOR_GAP_MAX_CM:
                    # плита примыкает к стороне части вплотную (толщина стены снята); координаты — от угла ядра
                    x = {'west': x0 - w, 'east': x1}.get(wall, bx0) - cx
                    y = {'south': y0 - d, 'north': y1}.get(wall, by0) - cy
                    hit = (x, y, wall)
                    break
            if hit:
                break
        if hit:
            # `wall` — сторона КОМНАТЫ (её части), к которой примыкает плита: с неё ограждения нет, там стена дома с дверью
            res.append({'x': _num(hit[0]), 'y': _num(hit[1]), 'w': _num(w), 'd': _num(d), 'outdoor': True, 'wall': hit[2],
                        'openings': []})
    return res


def shell_of(panel: dict, room: dict, geo: dict, cfg: dict) -> tuple[list, list]:
    """Всё, что 3D дорисовывает к коробке `geo` (w, d, openings), → (проёмы коробки, пристройки). Одно место для сборки и пересборки
    (`trial_reissue`): пристройки-остатки (`annexes_of`), балкон (`outdoor_of`), стыки с пристройками — без перемычки
    (`trial_room.mark_junctions`) и кусок прохода за порталом наружу (`trial_room.portal_stubs`; оба — T-20261112-41)."""
    ax = annexes_of(panel, room, geo, cfg)
    ax += outdoor_of(panel, room, geo, cfg, ax)
    ops = TR.mark_junctions(geo.get('openings') or [], ax)
    ax += TR.portal_stubs(float(geo['w']), float(geo['d']), ops, ax, cfg)
    return ops, ax


POLY_KEYS = ('poly', 'poly_openings', 'poly_dropped', 'poly_wall_cm', 'wall_mode', 'wall_cond', 'wall_note')


def with_poly(panel: dict, room: dict, geo: dict, cfg: dict, ax: list) -> list:
    """А2 «косые стены» (`trial_room.poly_ring`, `poly_openings`): комната с кадром `true_frame` получает в коробку `geo` контур `poly`
    и проёмы на его рёбрах (`poly_openings`); `geo['openings']` (ядро) остаётся для решателя и прежних потребителей страницы.
    Контур уже включает остаток комнаты, поэтому пристройки-остатки и куски прохода (`ax`) не нужны — остаются балконы, лежащие на
    границе контура (плита за стеной, не за косой частью). Не косая комната, выключатель, ядро не сошлось — `geo` не тронут,
    `ax` как был. Одно место для сборки и пересборки (`trial_reissue`). → пристройки."""
    from shapely.geometry import Point, Polygon
    for k in POLY_KEYS:
        geo.pop(k, None)
    if not (cfg.get('poly') or {}).get('enabled'):
        return ax
    try:
        ours, amb = TR._openings_of(panel, room, cfg)
        if amb:
            return ax
        frames = frames_of(panel, room, cfg)
    except TR.Refusal:
        return ax
    ring = None
    for fr in frames:            # кадр А3 (внутренние грани) — первым; ядро готовой коробки иное (собрана до А3) — осевой кадр, как в А2
        cand = TR.poly_ring(fr, cfg)
        x0, y0, x1, y1 = fr['poly'].bounds if cand else (0, 0, 0, 0)
        if cand and abs(x1 - x0 - float(geo['w'])) <= ANNEX_TOL_CM and abs(y1 - y0 - float(geo['d'])) <= ANNEX_TOL_CM:
            ring = cand
            break
    if not ring:
        return ax
    ops, dropped = TR.poly_openings(fr, ring, ours, cfg)
    geo['poly'] = [list(p) for p in ring]
    geo['poly_openings'] = ops
    if dropped:
        geo['poly_dropped'] = dropped       # проёмы листа, не вставшие на ребро контура (номера на листе): флаг `opening_dropped` бандла
    if fr.get('wall'):           # А3: толщина стены у каждого ребра `poly` (см; 0 — не нашлась), режим и «условная» — для служебного показа
        w = fr['wall']
        axes_f = [(fr['T'](p), fr['T'](q), t) for p, q, t in w['axes']]
        geo['poly_wall_cm'] = TW.edge_thickness(ring, axes_f)
        geo['wall_mode'] = w['mode']
        geo['wall_cond'] = bool(w['cond'])
        if w['note']:
            geo['wall_note'] = w['note']
    edge = Polygon(ring).exterior
    w, d = float(geo['w']), float(geo['d'])
    mid = {'south': (w / 2, 0), 'north': (w / 2, d), 'west': (0, d / 2), 'east': (w, d / 2)}
    # проёмы на сторонах ядра, не лежащих на контуре, — не стены: их место заняли `poly_openings`; остаются те, что на контуре
    # (их читают свет, шторы, ходьба — прежние потребители `openings`)
    def on_edge(o: dict) -> bool:
        u = float(o.get('offset_cm') or 0) + float(o.get('width_cm') or 0) / 2
        pt = {'south': (u, 0), 'north': (u, d), 'west': (0, u), 'east': (w, u)}.get(o.get('wall'))
        return pt is not None and edge.distance(Point(pt)) < 3.0
    geo['openings'] = [o for o in geo.get('openings', []) if on_edge(o)]
    return [a for a in ax if a.get('outdoor') and edge.distance(Point(mid[a['wall']])) < 3.0]


# ───────────────────────── очистка ─────────────────────────

def _base_role(role: str) -> str:
    return re.sub(r'\s+\d+$', '', role or '')


_NE: list = []


def _names_en():
    """(`names_en`, его словарь) — один раз на процесс."""
    if not _NE:
        import names_en
        _NE.extend([names_en, names_en.load_dict()])
    return _NE[0], _NE[1]


def neutral_names(role: str) -> tuple[str, str]:
    """Нейтральное имя предмета по роли: (по-русски, по-английски)."""
    base = _base_role(role)
    NE, D = _names_en()
    return NEUTRAL_RU.get(base, base[:1].upper() + base[1:]), NE.neutral(base, D)


def colour_en(name: str | None, role: str) -> str:
    """Цвет/материал товара по-английски из его названия (`names_en.translate`) — только слова словарей цвета, материала и рисунка:
    модель, бренд и магазин сюда не проходят (нашлось чужое слово — пусто)."""
    if not name:
        return ''
    NE, D = _names_en()
    return clean_colour((NE.translate(name, role, D).get('colour') or '').strip())


def clean_colour(c: str | None) -> str:
    """Готовый английский цвет (строка сцены `trial_demo`: `colour_en`) — пропускаем только слова словарей цвета, материала, рисунка."""
    c = (c or '').strip()
    if not c:
        return ''
    NE, D = _names_en()
    vocab = {w for t in ('colours', 'materials', 'patterns') for v in (D.get(t) or {}).values() for w in re.findall(r'[a-z]+', str(v).lower())}
    words = re.findall(r'[^\s,/-]+', c.lower())
    return c if words and not NE.bad(c, D) and all(w in vocab or w in ('and', 'with') for w in words) else ''


# ───────── имена предметов тура уникальны (T-20261109-35/3) ─────────
# Страница узнаёт товар по `sku.name` (строка списка, «Заменить», лента, примерка) — как в `/demo`, где названия магазина разные.
# В туре имя нейтральное по роли, и два разных дивана звались одинаково: «Заменить» отмечала не тот, лента пустела. Имя —
# «<Роль> · Ш×Г см»; один товар (роль, модель, размер) — одно имя во всём туре (в разных стилях тоже: лента замен общая);
# разные товары с одинаковой подписью — « · 2», « · 3» в порядке появления.

_ADJ = ('ый', 'ий', 'ой')
_GENDER = {'кровать': 'f', 'ткань': 'f', 'сталь': 'f', 'мебель': 'f', 'ясень': 'm', 'текстиль': 'm'}


def _gender(phrase: str) -> str:
    """Род существительного во фразе («Прикроватная тумба» → тумба → ж., «ТВ-тумба» → ж., «велюр» → м.): первое слово не-прилагательное."""
    words = [w for w in re.split(r'[\s-]+', (phrase or '').lower().replace('ё', 'е')) if w]
    nouns = [w for w in words if not w.endswith(_ADJ + ('ая', 'яя', 'ое', 'ее'))] or words[-1:]
    w = nouns[-1] if nouns else ''
    if w in _GENDER:
        return _GENDER[w]
    return 'f' if w.endswith(('а', 'я')) else ('n' if w.endswith(('о', 'е')) else 'm')


def _agree(adj: str, g: str) -> str:
    """Прилагательное мужского рода → нужный род; в составном («темно-серый») меняется последняя часть."""
    if g == 'm':
        return adj
    head, sep, last = adj.rpartition('-')
    if last.endswith('ий') and len(last) > 2 and last[-3] == 'н':           # синий → синяя, синее
        last = last[:-2] + ('яя' if g == 'f' else 'ее')
    elif last.endswith(_ADJ):                                                 # серый, бургундский, голубой
        last = last[:-2] + ('ая' if g == 'f' else 'ое')
    return head + sep + last


_RU_VOCAB: dict = {}


def _ru_vocab() -> dict:
    """Английская фраза цвета/материала/рисунка → (русская форма, прилагательное ли) по словарю `names_en` (обратно);
    у прилагательного — мужской род (с «ё», если есть), его потом согласуем."""
    if not _RU_VOCAB:
        _, D = _names_en()
        for t in ('colours', 'materials', 'patterns'):
            forms: dict = {}
            for ru, en in (D.get(t) or {}).items():
                if _CYR.search(ru):
                    forms.setdefault(str(en).lower(), []).append(ru)
            for en, rus in forms.items():
                adj = [r for r in rus if all(w.endswith(_ADJ) for w in r.split())]
                if t == 'materials' and rus[0] not in adj:     # материал-существительное, записанный первым («велюр»), главнее прилагательного («велюровый»)
                    adj = []
                pick = next((r for r in adj if 'ё' in r), adj[0]) if adj else rus[0]
                _RU_VOCAB.setdefault(en, (pick, bool(adj)))
    return _RU_VOCAB


def colour_ru(colour: str | None, item_ru: str) -> str:
    """Цвет/материал по-русски из готового `colour_en` (русского названия товара в данных тура нет): фразы словаря, прилагательное
    согласовано с материалом после него («серая рогожка», «мятный велюр»), без материала — с предметом («Прикроватная тумба» →
    «белая»). Хоть одно слово не из словаря — пусто (лучше без строки, чем полу-английская)."""
    toks = re.findall(r'[^\s/]+|/', (colour or '').lower())
    V = _ru_vocab()
    parts, i = [], 0
    while i < len(toks):
        if toks[i] == '/':
            parts.append(('/', '', False))
            i += 1
            continue
        for n in (4, 3, 2, 1):
            seg = toks[i:i + n]
            if '/' in seg:
                continue
            phrase = ' '.join(seg)
            if phrase in V:
                parts.append(('w', *V[phrase]))
                i += n
                break
            if n == 1 and phrase == 'and':
                parts.append(('w', 'и', False))
                i += 1
                break
        else:
            return ''
    if not parts:
        return ''
    out = []
    for k, (kind, ru, adj) in enumerate(parts):
        if kind == '/':
            out.append('/')
            continue
        if adj:
            noun = next((r for kk, r, a in parts[k + 1:] if kk == 'w' and not a and r != 'и'), None)
            ru = ' '.join(_agree(w, _gender(noun or item_ru)) for w in ru.split())
        out.append(ru)
    return re.sub(r'\s*/\s*', '/', ' '.join(out)).strip()


def _dims(sku: dict, it: dict) -> tuple[int, int] | None:
    w, d = sku.get('w', it.get('w')), sku.get('d', it.get('d'))
    return (round(w), round(d)) if isinstance(w, (int, float)) and isinstance(d, (int, float)) and w > 0 and d > 0 else None


def name_items(variants: list) -> None:
    """Имена предметов всех вариантов тура — уникальные и понятные (см. выше), плюс `colour_ru`. Меняет варианты на месте."""
    names: dict = {}                 # товар → (ru, en)
    taken: dict = {}                 # подпись ru → сколько разных товаров уже её носят
    for v in variants:
        for it in v.get('items') or []:
            sku = it.get('sku')
            if not isinstance(sku, dict) or isinstance(sku.get('price'), (int, float)):
                continue                             # товар каталога (`attach_goods`) — его название, как у /demo
            base = _base_role(it.get('role') or '')
            dm = _dims(sku, it)
            key = (base, sku.get('msid'), dm, sku.get('sleep_w'))
            role_ru, role_en = neutral_names(base)
            if key not in names:                     # от нейтрального имени, а не от `sku.name`: повторная сборка не удвоит размер
                ru, en = role_ru, role_en
                sw = sku.get('sleep_w')
                if isinstance(sw, (int, float)) and sw > 0:          # кровать — с шириной спального места (`_part_item`)
                    ru, en = f'{ru} {round(sw)} см', f'{en} {round(sw)} cm'
                if dm:
                    ru, en = f'{ru} · {dm[0]}×{dm[1]} см', f'{en} · {dm[0]}×{dm[1]} cm'
                n = taken[ru] = taken.get(ru, 0) + 1
                names[key] = (ru, en) if n == 1 else (f'{ru} · {n}', f'{en} · {n}')
            ru, en = names[key]
            sku.update(name=ru, name_en=en)
            c = colour_ru(sku.get('colour_en'), role_ru)
            if c:
                sku['colour_ru'] = c
            else:
                sku.pop('colour_ru', None)


def public_item(it: dict, sku_keys=PUBLIC_SKU_KEYS) -> dict:
    """Предмет варианта — только разрешённые поля: общий фильтр для гостиной, спален и любых будущих комнат. Стадии (внутренний файл)
    зовут его с `STAGE_SKU_KEYS` (с `sid`, без полей товара), сборщик — с `PUBLIC_SKU_KEYS` (поля товара, без `sid`)."""
    out = {k: v for k, v in it.items() if k in ITEM_KEYS}
    if isinstance(out.get('sku'), dict):
        out['sku'] = {k: v for k, v in out['sku'].items() if k in sku_keys}
    return out


def shop_tokens(scene: dict | None) -> list:
    """Что не должно попасть в вывод дословно: названия товаров и магазинов из входа (сцена гостиной)."""
    toks = set()

    def take(row):
        for k in ('name', 'shop', 'brand'):
            if isinstance(row.get(k), str):
                toks.add(row[k].strip().lower())
    for sv in (scene or {}).get('variants') or []:
        for row in sv.get('items') or []:
            take(row)
    # имена предметов кусков стадий сборка переписывает нейтральными (`_part_item`), поэтому в запрет не идут: стадия спален уже
    # выдаёт нейтральное («Bed 160 cm»), и оно совпало бы с нашим
    _, D = _names_en()
    names = {n.lower() for n in list(NEUTRAL_RU.values()) + list((D.get('roles') or {}).values())}
    return sorted(t for t in toks if len(t) >= TOKEN_MIN and t not in names)


def _goods_ok(k: str, v) -> bool:
    """Вид поля товара в данных страницы: цена — число ≥ 0, фото — плитка витрины, ссылка — https без кавычек и пробелов, магазин —
    короткая строка без разметки. Иное — утечка/мусор, отказ."""
    if k == 'price':
        return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0
    if k == 'img':
        return isinstance(v, str) and bool(IMG_RE.fullmatch(v))
    if k == 'url':
        return isinstance(v, str) and bool(URL_RE.fullmatch(v))
    if k == 'swatch':                                 # цвет товара по фото (`put_swatches`) — только '#rrggbb'
        return isinstance(v, str) and bool(re.fullmatch(r'#[0-9a-f]{6}', v))
    if k == 'shop':
        return isinstance(v, str) and 0 < len(v) <= 80 and not re.search(r'[<>"`\\]', v)
    if k == 'img_art':                                # срез поля плитки картины/ковра (`showcase_art`) — `img/<16 hex>-art.jpg`
        return isinstance(v, str) and bool(ART_RE.fullmatch(v))
    if k == 'img_aspect':                             # пропорция вырезки (`showcase_aspect`) — число > 0
        return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 100
    return False


def assert_public(obj, tokens: list, goods: bool = False) -> None:
    """Проверка очисткой ВЫВОДА: ни запрещённых полей, ни ссылок, ни названий товаров/магазинов во всём JSON → иначе `shop_leak`.
    `goods` (данные страницы, T-20261110-25): поля товара /demo (`PRODUCT_KEYS`) разрешены ТОЛЬКО на местах товара (`GOODS_AT`) и
    проверенного вида; их значения и название товара там — не утечка; `NEVER_KEYS` (`sid` и пр.) — нигде. Стадии зовут без `goods`."""
    pats = [re.compile(r'(?<!\w)' + re.escape(t) + r'(?!\w)') for t in tokens]

    def walk(v, path):
        if isinstance(v, dict):
            at = goods and bool(GOODS_AT.fullmatch(path))
            for k, x in v.items():
                if goods and k in NEVER_KEYS:
                    raise BundleRefused('shop_leak', f'запрещённое поле {path}.{k}')
                if at and k in PRODUCT_KEYS:
                    if x is not None and not _goods_ok(k, x):
                        raise BundleRefused('shop_leak', f'поле товара {path}.{k} не того вида')
                    continue
                if at and k == 'name' and isinstance(x, str):
                    continue                         # название товара на месте товара — как у /demo
                if at and k == PID_KEY:
                    if not (isinstance(x, str) and PID_RE.fullmatch(x)):
                        raise BundleRefused('shop_leak', f'поле {path}.{k} не публичный ключ товара')
                    continue
                if k in BANNED_KEYS or (isinstance(k, str) and (k.endswith('_url') or k == 'href')):
                    raise BundleRefused('shop_leak', f'запрещённое поле {path}.{k}')
                walk(x, f'{path}.{k}')
        elif isinstance(v, (list, tuple)):
            for i, x in enumerate(v):
                walk(x, f'{path}[{i}]')
        elif isinstance(v, str):
            s = v.lower()
            if SHOP_LINKS.search(s) or any(p.search(s) for p in pats):
                raise BundleRefused('shop_leak', f'значение в {path}: {v[:80]}')
    walk(obj, '$')


# ───────────────────────── варианты ─────────────────────────

def _geo_titles(room: dict, geo: dict, kind: str) -> dict:
    """Подпись комнаты в 3D/плане: `title` (по-русски, как в живом `/demo`), `title_ru`, `title_en`, исходное имя — `name_src`."""
    area = room.get('areaM2') or geo['w'] * geo['d'] / 1e4
    ru, en = room_titles(room.get('name'), kind)
    return {'title': f'{ru} {area:.1f} м²'.strip(), 'title_ru': f'{ru} {area:.1f} м²'.strip(), 'title_en': f'{en} {area:.1f} m²'.strip(),
            'name_src': room.get('name') or ''}


def _approx(room: dict, geo: dict) -> bool:
    """Комната показана ядром-прямоугольником заметно меньше контура (Г-образная, скошенная) — `approx`: страница помечает видимо.
    Так же — контур разошёлся с площадью, напечатанной на листе (`area_label_off`, `pipeline.area_shown`, T-20261111-12): подпись
    показана числом, а нарисованная форма — приблизительная."""
    if 'area_label_off' in (room.get('flags') or []):
        return True
    from shapely.geometry import Polygon
    try:
        area = Polygon(room['contour']).area
    except Exception:  # noqa: BLE001 — кривой контур: точно не «как на плане»
        return True
    return bool(area > 0 and geo['w'] * geo['d'] < APPROX_SHARE * area)


def _empty_variant(room_id: str, geo: dict, state: str, problem: dict | None = None) -> dict:
    out = {'id': f'trial-{room_id}', 'title': PENDING_STYLE.capitalize(), 'style': PENDING_STYLE, 'style_id': STYLE_IDS[PENDING_STYLE],
           'room_id': room_id, 'items': [], 'decor': [], 'dims_unknown': [], 'missing_item': [], 'fill': [], 'fill_pct': None,
           'cams': [], 'pending': state == 'pending', 'furniture_state': state, 'room_size': {'w': geo['w'], 'd': geo['d']}}
    if problem:
        out['furniture_problem'] = problem
    return out


def _outcome(state: str, code: str | None = None) -> dict:
    """Исход мебели по комнате: состояние (дирижёру), код для страницы `furniture_outcome` (`furnished` / `pending` / `no_products` /
    `no_space` / `no_space_walkthrough` / `not_readable` / `scale_unverified` / `no_window` / `largest_living_only` / `not_furnished` /
    `failed`), точная причина, тексты ru/en."""
    if state == 'ready':
        outcome = 'furnished'
    elif state == 'pending':
        outcome = 'pending'
    elif state == 'not_furnished':
        outcome = 'not_furnished'
    elif state == 'awaiting_check':
        outcome = 'size_unverified'
    elif state == 'awaiting_confirm':
        outcome = 'awaiting_confirm'
    else:
        outcome = CODE_OUTCOME.get(code or '', 'failed')
        outcome = 'failed' if outcome == 'not_furnished' else outcome
    ru, en = OUTCOME_TEXT.get(outcome, (None, None))
    return {'furniture_state': state, 'furniture_outcome': outcome, 'furniture_code': code, 'furniture_text': ru, 'furniture_text_en': en}


def _item(row: dict, place: dict | None, msid_of, goods=None) -> dict:
    """Строка сцены `trial_demo` → предмет варианта по разрешённому списку: имя — нейтральное по роли, модель — `msid`.
    Строка нового формата (`trial_demo.public_row`) несёт `msid` сама: там он уже проверен правилом «годная модель» (нет годной — null,
    в кадре серая форма); по `sid` его тогда НЕ выводим — иначе вернётся модель семьи, снятая проверкой. Цвет — её `colour_en`.
    Товар (название, цена, фото, ссылка, магазин) — из каталога по `sid` строки (`attach_goods`), не из самой строки."""
    p = place or {}
    h = row.get('h') if row.get('h') is not None else p.get('h')
    ru, en = neutral_names(row['role'])
    msid = row['msid'] if 'msid' in row else (msid_of(row.get('sid')) if row.get('sid') else None)
    colour = clean_colour(row['colour_en']) if row.get('colour_en') else colour_en(row.get('name'), _base_role(row['role']))
    sku = attach_goods({'name': ru, 'name_en': en, 'colour_en': colour, 'msid': msid, 'w': row.get('w'), 'd': row.get('d'), 'h': h},
                       row.get('sid'), row['role'], goods)
    out = public_item({'role': row['role'], 'x': row['x'], 'y': row['y'], 'rot': int(row.get('rot') or 0), 'w': row.get('w'), 'd': row.get('d'),
                       'h': h, 'dims_src': 'каталог', 'sku': sku, 'corner': bool(row.get('corner')), 'corner_left': bool(p.get('corner_left')),
                       'section': p.get('section')})
    return _keep_sid(out, row.get('sid'))


def _keep_sid(it: dict, sid: str | None) -> dict:
    """Ключ товара на время сборки — `sku._sid` (подкраске цвета нужен товар, `scene_fields`); в данные страницы не идёт: его снимает
    `scene_fields` до `assert_public`."""
    if sid and isinstance(it.get('sku'), dict):
        it['sku']['_sid'] = str(sid).replace(':', '_', 1)
        put_pid(it['sku'], sid)
    return it


def scene_fields(variants: list, live=None) -> dict:
    """ПОЛЯ 3D-СЦЕНЫ У ПРЕДМЕТОВ ТУРА — ТЕМ ЖЕ КОДОМ, ЧТО У /demo (T-20261112-96, `sku_scene`; у демо — `flat215_demo.annotate_*`):
    «подвесная» `hung` (по названию товара) и `strategy` зеркала/картины/ковра — всегда; разворот модели `yaw`, подкраска цветового
    варианта `tint` и семья цветов `fam` — из живых данных (`live(skus)`, у живой сборки — `scene_live` из `default_ctx`).
    Раньше тур их не ставил: вариант цвета — цветом представителя, модель с калибровкой — неразвёрнутой, подвесная тумба в «Фото» —
    на полу. Ключ товара `_sid` снимается всегда (в данные страницы не идёт). → счётчики."""
    import sku_scene as SS
    skus = [it['sku'] for v in variants for it in (v.get('items') or []) + (v.get('decor') or [])
            if isinstance(it, dict) and isinstance(it.get('sku'), dict)]
    items = [it for v in variants for it in v.get('items') or [] if isinstance(it, dict)]
    st = {'hung': SS.mark_hung(skus), 'strategy': SS.strategy(items)}
    if live is not None:
        st.update(live(skus))
    for sk in skus:
        sk.pop('_sid', None)
    return st


def scene_live(skus: list) -> dict:
    """Живая часть `scene_fields`: разворот (`orient.json` прода + ручные поправки), подкраска (замер сторожа или тоны плиток витрины
    `flat215_demo.OUT`, как у `put_swatches`), семья цветов (`room_bindings.mesh_rep`). Нет базы/сети — без них, но громко."""
    import sku_scene as SS
    st = {'yaw': 0, 'tint': 0, 'fam': 0}
    try:
        import flat215_demo as FD
        st['yaw'] = SS.yaw(skus)
        bp = SS.bez_pereda(skus)                                  # молчаливого 0 нет: модель без перёда — строкой в журнал сборки (TG 8103)
        st['bez_pereda'] = len(bp)
        for m, name in bp[:30]:
            print(f'trial_scene: нет перёда у модели «{name[:60]}» ({m}) — стоит как в файле модели (разворот 0)', flush=True)
        if len(bp) > 30:
            print(f'trial_scene: нет перёда ещё у {len(bp) - 30} моделей', flush=True)
        nr = SS.pered_ne_reshen(skus)                             # поворот из нерешённой записи — тоже строкой (Z95 п.5, TG 5786)
        st['pered_ne_reshen'] = len(nr)
        for m, name, src in nr[:30]:
            print(f'trial_scene: перед модели «{name[:60]}» ({m}) не решён ({src}) — может стоять задом или боком', flush=True)
        if len(nr) > 30:
            print(f'trial_scene: перед не решён ещё у {len(nr) - 30} моделей', flush=True)
        st['tint'] = SS.tint(skus, FD.OUT)
        st['fam'] = SS.family(skus, FD._mesh_rep())
    except Exception as e:  # noqa: BLE001 — без базы/сети тур собирается без подкраски, но громко
        print(f'WARN:trial_scene_fields: {repr(e)[:160]}', flush=True)
    return st


def carried_fams(variants: list, demo: dict | None, rep: dict | None = None) -> int:
    """СЕМЬЯ ЦВЕТОВ У ПЕРЕНЕСЁННЫХ ПРЕДМЕТОВ (T-20261112-53, владелец TG 936: кружки цвета в туре — как в /demo). Сборка ставит `fam`
    в `scene_fields` → `sku_scene.family` по артикулу товара `_sid`; у предмета, который перевыпуск перенёс из тура, собранного до
    T-96, нет ни `fam`, ни артикула — цвета со своей 3D-моделью выпадали из кружков. Артикул — из строки витрины того же товара
    (название + модель), семья — тем же `sku_scene.family` (`rep` — `room_bindings.mesh_rep`; без базы — без семьи, но громко).
    Трогаем только `sku` без `fam` и с найденным артикулом. → сколько отмечено."""
    import sku_scene as SS
    sid_of = {(r['name'], r.get('msid')): r['sid'] for rows in (demo or {}).values() if isinstance(rows, dict)
              for lst in rows.values() for r in lst or [] if isinstance(r, dict) and r.get('sid') and r.get('name')}
    skus = []
    for v in variants:
        for it in (v.get('items') or []) + (v.get('decor') or []):
            sk = it.get('sku') if isinstance(it, dict) else None
            sid = isinstance(sk, dict) and not sk.get('fam') and sid_of.get((sk.get('name'), sk.get('msid')))
            if sid:
                sk['_sid'] = str(sid).replace(':', '_', 1)
                skus.append(sk)
    if not skus:
        return 0
    try:
        if rep is None:
            import flat215_demo as FD
            rep = FD._mesh_rep()
        return SS.family(skus, rep)
    except Exception as e:  # noqa: BLE001 — без базы тур перевыпускается без семьи, но громко
        print(f'WARN:trial_carried_fams: {repr(e)[:160]}', flush=True)
        return 0
    finally:
        for sk in skus:
            sk.pop('_sid', None)


def carried_yaw(variants: list, live) -> dict:
    """РАЗВОРОТ ФРОНТА У ПЕРЕНЕСЁННЫХ ПРЕДМЕТОВ (Z95 п.8, TG 5786). Сборка ставит `yaw` в `scene_fields` → `live(skus)` (`scene_live`:
    `sku_scene.yaw` по `orient.json` прода + ручные поправки). Перевыпуск переносит мебель прежней вместе с `yaw` той сборки — решение
    о переде, опубликованное позже (комод 93965 90→270, ТВ-тумбы 180→0), до тура не доходило: 24 тура сотни перевыпущены 21.12 с прежним
    поворотом. Здесь — та же живая часть по `sku` перенесённых вариантов: из неё берётся ТОЛЬКО `yaw`: подкраска
    (`sku_scene.tint`) и семья (`sku_scene.family`) сперва снимают свои поля у всех, а ставят лишь товару с ключом `_sid`, которого у
    перенесённого нет — 21.12 первая версия так стёрла `tint`/`fam` у перенесённой мебели (ТВ-тумба «Дуб Золотистый» — цвета файла). Модель без записи в orient — `yaw` прежний. → {'yaw': сменено, 'skus': всего}."""
    skus = [it['sku'] for v in variants for it in (v.get('items') or []) + (v.get('decor') or [])
            if isinstance(it, dict) and isinstance(it.get('sku'), dict)]
    if not skus or live is None:
        return {'yaw': 0, 'skus': len(skus)}
    before = [dict(sk) for sk in skus]
    live(skus)
    n = 0
    for sk, old in zip(skus, before):
        y = sk.get('yaw')
        sk.clear()
        sk.update(old)                         # всё, кроме поворота, — как было до живой части
        if y is not None:
            sk['yaw'] = y
        n += y != old.get('yaw')
    return {'yaw': n, 'skus': len(skus)}


def catalog_tiles() -> dict:
    """Плитка фото → {нормализованные `sid`} по ВСЕМУ каталогу (`products.image_url`, плитка = `img/<md5 адреса>.jpg`, как `demo_img`); нет БД — {} и WARN
    (тогда остаются только строки витрины). Только чтение."""
    import subprocess
    import catalog_media as CM
    q = "select shop_mid||':'||external_id||E'\\t'||coalesce(image_url,'') from products where coalesce(image_url,'')<>''"
    try:
        r = subprocess.run(CM.PSQL + [q], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        print(f'WARN:carry_pids: каталог не прочитан ({repr(e)[:100]}) — pid только по строкам витрины', flush=True)
        return {}
    if r.returncode != 0:
        print(f'WARN:carry_pids: каталог не прочитан ({r.stderr[:100]}) — pid только по строкам витрины', flush=True)
        return {}
    out: dict = {}
    for ln in r.stdout.split('\n'):
        if '\t' in ln:
            sid, url = ln.split('\t', 1)
            out.setdefault('img/' + hashlib.md5(url.encode()).hexdigest()[:16] + '.jpg', set()).add(sid.replace(':', '_', 1))
    return out


def carried_pids(variants: list, demo: dict | None, tiles: dict | None = None) -> dict:
    """ПУБЛИЧНЫЙ КЛЮЧ ТОВАРА У ПЕРЕНЕСЁННЫХ ПРЕДМЕТОВ (T-20261118-03/9; ТОЛЬКО по явному включению — `trial_reissue --carry-pids-by-img`).
    Тур, собранный до `pid`, не несёт ни `sid`, ни `pid`, а у ковра, картины и пледа нет и `msid`: заказ фото из такой комнаты не называет товар.
    Входов подбора (там был `sid`) у перевыпуска нет. Единственный ДЕТЕРМИНИРОВАННЫЙ след товара в старой версии — плитка фото `img/<md5>.jpg`
    (md5 адреса картинки товара, как у /demo): `sid` берём из строки витрины с ТЕМ ЖЕ фото, и только если у всех строк с этим фото он один;
    по названию и размеру не ищем никогда. Источники плитки: строки витрины и (`tiles`, `catalog_tiles()`) весь каталог — объединением `sid`;
    нет строки или `sid` разные — предмет остаётся без `pid` (честно, в счёте). Трогаем только `sku` без `pid`.
    → {'set': n, 'none': n, 'ambiguous': n}."""
    by_img: dict = {}
    for rows in (demo or {}).values():
        if not isinstance(rows, dict):
            continue
        for lst in rows.values():
            for r in lst or []:
                if isinstance(r, dict) and r.get('sid') and r.get('img'):
                    by_img.setdefault(r['img'], set()).add(str(r['sid']).replace(':', '_', 1))
    for img, sids in (tiles or {}).items():
        by_img.setdefault(img, set()).update(sids)
    st = {'set': 0, 'none': 0, 'ambiguous': 0}
    for v in variants:
        for it in (v.get('items') or []) + (v.get('decor') or []):
            sk = it.get('sku') if isinstance(it, dict) else None
            if not isinstance(sk, dict) or sk.get(PID_KEY):
                continue
            sids = by_img.get(sk.get('img')) or set()
            if len(sids) == 1:
                put_pid(sk, next(iter(sids)))
                st['set'] += 1
            else:
                st['ambiguous' if sids else 'none'] += 1
    return st


MSID_TILES_ENV = 'TRIAL_MSID_TILES'


def msid_tiles_file(path: str | None = None) -> dict:
    """СНИМОК «msid → плитка» для переноса плиток там, где каталога нет (Z1703: воркер стенда без БД и без docker — `catalog_tiles()` пуст, товары
    `catalog_down`, и `carried_tiles` по `pid` не находит ничего). Файл JSON `{msid: "img/<16hex>.jpg"}` кладёт `msid_tiles_snapshot.py` ТАМ, где каталог
    есть (pakardev); путь — `path` или env `TRIAL_MSID_TILES`. Нет пути, файла или он битый — `{}` (поведение как до Z1703). Берутся только записи вида
    `img/<16hex>.jpg`; ничего не пишется."""
    path = path or os.environ.get(MSID_TILES_ENV) or ''
    if not path:
        return {}
    try:
        with open(path, encoding='utf-8') as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items() if isinstance(v, str) and re.fullmatch(r'img/[0-9a-f]{16}\.jpg', v)}


def carried_tiles(variants: list, tiles_of, goods, published, msid_tiles: dict | None = None) -> dict:
    """ПЛИТКА ФОТО У ПЕРЕНЕСЁННЫХ ПРЕДМЕТОВ И ДЕКОРА БЕЗ `img` (z47-068 ❓14: плитка товара появилась после сборки тура, а перенос варианта
    её не подтягивал — у картины гостиной полотно рисовалось серо-бежевым). Товар находим по `sku.pid` (`pid_of(sid)` кандидатов каталога,
    `tiles_of()` — `catalog_tiles()`, читается только если есть кого искать), фото — тем же резолвером, что у сборки (`catalog_goods`: адреса банка,
    затем каталога, плитка должна лежать в папке витрины); ставится ТОЛЬКО если плитку отдаёт прод (`published(img)`). Меняется одно поле `img`:
    без `sid`, цены и названия, без пересборки и заказов. Нет `pid`, товара с таким `pid`, плитки или плитки на проде — предмет как был.
    Картине с плиткой, но без среза поля (`img_art`) — срез и пропорция вырезки с витрины (`showcase_art`/`showcase_aspect`), тоже только если срез отдаёт прод
    (T-20261219-kartiny-fon: тур собирался без среза, полотно в 3D рисовалось с полем плитки).
    → {'set': n, 'no_pid': n, 'no_sid': n, 'no_tile': n, 'off_prod': n, 'art_set': n, 'art_off_prod': n} (предметы и декор без `img`; картины без `img_art`).
    `msid_tiles` (Z1703, снимок `msid_tiles_file()`): если по `pid`/`sid`/`goods` плитку не нашли, а у предмета есть `msid` из снимка — берём плитку оттуда, тем же правилом
    «ставится только если её отдаёт прод»; такие предметы идут в `set`/`off_prod`, а число поставленных этим путём — в ключе `msid_set` (ключ есть, только когда снимок дан).
    Ключ `box` (Z1803; есть, только если такие нашлись) — предметы `strategy: opus_box` без `pid` и без плитки по снимку: серая коробка нейросети, в списке «Предметы» её нет,
    поэтому в `no_pid` («настоящая потеря») она не идёт."""
    st = {'set': 0, 'no_pid': 0, 'no_sid': 0, 'no_tile': 0, 'off_prod': 0, 'art_set': 0, 'art_off_prod': 0}
    _carried_art(variants, published, st)
    todo = [(it, it['sku']) for v in variants for it in (v.get('items') or []) + (v.get('decor') or [])
            if isinstance(it, dict) and isinstance(it.get('sku'), dict) and not it['sku'].get('img')]
    if not todo:
        return st
    if msid_tiles:
        st['msid_set'] = 0

    def _po_msid(it: dict, sk: dict) -> bool:
        """Запасной путь: плитка из снимка по `msid`. True — предмет обработан (поставлен или «не на проде»)."""
        img = (msid_tiles or {}).get(str(sk.get('msid') or ''))
        if not img:
            return False
        if not published(img):
            st['off_prod'] += 1
            return True
        sk['img'] = img
        st['set'] += 1
        st['msid_set'] += 1
        _carried_art([{'decor': [it]}], published, st)
        return True

    sid_of = None
    for it, sk in todo:
        pid = sk.get(PID_KEY)
        if not pid:
            if _po_msid(it, sk):
                continue
            if it.get('strategy') == 'opus_box':      # коробка ответа нейросети без товара: плитки у неё не будет по замыслу — не потеря (Z1802)
                st['box'] = st.get('box', 0) + 1
            else:
                st['no_pid'] += 1
            continue
        if sid_of is None:
            sid_of = {pid_of(s): s for sids in (tiles_of() or {}).values() for s in sids}
        sid = sid_of.get(pid)
        if not sid:
            if not _po_msid(it, sk):
                st['no_sid'] += 1
            continue
        g = goods(sid, _base_role(it.get('role') or '')) if goods else None
        img = (g or {}).get('img')
        if not img:
            if not _po_msid(it, sk):
                st['no_tile'] += 1
        elif not published(img):
            st['off_prod'] += 1
        else:
            sk['img'] = img
            st['set'] += 1
            _carried_art([{'decor': [it]}], published, st)   # плитка пришла только что — срез к ней тоже
    return st


def _carried_art(variants: list, published, st: dict) -> None:
    """Картинам и коврам с плиткой `img`, но без `img_art`: срез поля с витрины (картине — ещё пропорция вырезки), если срез отдаёт прод.
    Меняет только `img_art`/`img_aspect`."""
    import wall_art as WA
    role = WA.rules()['role']
    for v in variants:
        for it in (v.get('items') or []) + (v.get('decor') or []):
            sk = it.get('sku') if isinstance(it, dict) else None
            rug = WA.is_rug(it.get('role') if isinstance(it, dict) else None)
            if not (isinstance(sk, dict) and sk.get('img') and not sk.get('img_art') and (rug or _base_role(it.get('role') or '') == role)):
                continue
            art = showcase_art(sk['img'], lambda p: True)       # лежит ли срез в папке витрины
            if not art:
                continue
            if not published(art):
                st['art_off_prod'] += 1
                continue
            sk['img_art'] = art
            asp = None if rug else showcase_aspect(sk['img'])      # у ковра пропорции вырезки нет — срез обрезан под Ш×Г
            if asp and not sk.get('img_aspect'):
                sk['img_aspect'] = asp
            st['art_set'] += 1


DECOR_PLACE_KEYS = {'x', 'y', 'bottom_cm', 'slot_instance_id', 'parent_slot_instance_id', 'anchor', 'local', 'carrier', 'fit'}


def _decor_item(row: dict, goods=None) -> dict:
    """Строка декора сцены `trial_demo` (лампа на комоде, `lamp_rows`, T-20261112-101) → декор варианта, как у /demo
    (`flat215_demo.lamp_decor`): роль, стратегия, место решателя паспорта (поля `DECOR_PLACE_KEYS` — числа и id мест), товар — нейтральное
    имя, модель и размеры строки, поля товара — из каталога по `sid` (`attach_goods`), как у предмета."""
    ru, en = neutral_names(row['role'])
    colour = clean_colour(row['colour_en']) if row.get('colour_en') else ''
    sku = attach_goods({'name': ru, 'name_en': en, 'colour_en': colour, 'msid': row.get('msid'), 'w': row.get('w'), 'd': row.get('d'),
                        'h': row.get('h')}, row.get('sid'), row['role'], goods)
    out = {'role': row['role'], 'strategy': row['strategy'],
           'place': {k: v for k, v in (row.get('place') or {}).items() if k in DECOR_PLACE_KEYS},
           'sku': {k: v for k, v in sku.items() if k in PUBLIC_SKU_KEYS}}
    if not out['strategy']:
        del out['strategy']                  # ваза на столе: стратегии нет — как у /demo, место считает сцена (`resolve.placeTabletop`)
    out['sku'].update({k: row[k] for k in ('dia', 'hang') if row.get(k)})      # люстра: диаметр и габарит подвеса по мешу (`fromDemo.ts:isCeilingDecor`)
    return _keep_sid(out, row.get('sid'))


def _scene_variant(sv: dict, room_id: str, geo: dict, msid_of, goods=None) -> dict:
    style = sv.get('style') or PENDING_STYLE
    failed = bool(sv.get('failed'))
    state = 'failed' if failed else ('ready' if sv.get('post_ok') and not sv.get('hard') else 'partial')
    place = {p['role']: p for p in sv.get('placements_core') or []}
    out = {'id': f"set{sv['set_index']}", 'title': style.capitalize(), 'style': style, 'style_id': STYLE_IDS.get(style, ''),
           'room_id': room_id, 'items': [_item(r, place.get(r['role']), msid_of, goods) for r in sv.get('items') or []],
           # лампа на комоде (T-20261112-101) — товар выбран и поставлен ещё в `trial_demo.lamp_rows`, банк здесь не перечитываем
           'decor': [_decor_item(r, goods) for r in sv.get('decor') or [] if not failed],
           'dims_unknown': [], 'missing_item': [{'role': r} for r in sv.get('absent_roles') or []], 'fill': [], 'fill_pct': None,
           'cams': [], 'pending': False, 'furniture_state': state, 'room_size': {'w': geo['w'], 'd': geo['d']}}
    if sv.get('slots'):
        out[SLOTS_KEY] = sv['slots']          # места предметов — только для лент (`feeds_for`), в данные страницы не идут
    if state != 'ready':
        out['furniture_problem'] = {'codes': sorted({p.get('code') for p in sv.get('problems') or []} | set(sv.get('hard') or []))}
    return out


def feed_key(room_id: str, base: str, room_keys: bool = True) -> str:
    """Ключ ленты замен — как ищет страница (`index.html:roomKeysOf`): у гостиных голая роль, у других комнат — «<комната>:<роль>»
    (у каждой спальни своя лента: свои товары и своя полоса размера). Голая роль у спальни — лента не находилась, «Выбрать кровать (0)»."""
    return base if not room_keys or room_id == LIVING or room_id.startswith(LIVING + '-') else f'{room_id}:{base}'


def _feeds(variants: list, room_keys: bool = True) -> dict:
    """Ленты замен — только товары вариантов задания (других для этого плана не считалось), `диван` → строки как в живом `feeds`."""
    out: dict = {}
    seen: dict = {}
    for v in variants:
        for it in v['items']:
            sku, base = it.get('sku') or {}, feed_key(v.get('room_id') or '', _base_role(it['role']), room_keys)
            key = (base, sku.get('msid') or sku.get('name'), sku.get('w'), sku.get('d'), sku.get('sleep_w'))
            if key in seen:
                if v['style'] not in seen[key]['styles']:
                    seen[key]['styles'].append(v['style'])
                continue
            row = {k: x for k, x in {**sku, 'style': v['style'], 'styles': [v['style']], 'src': 'set', 'corner': it.get('corner')}.items()
                   if k in FEED_KEYS}
            seen[key] = row
            out.setdefault(base, []).append(row)
    for lst in out.values():
        lst.sort(key=lambda p: (p.get('w') or 0, p.get('name') or ''))
    return out


# поля строки ленты витрины, которые страница читает у замены (штук в покупке, сторона угла, подвес, глубина каталога, поворот и тон
# модели) — числа и флаги, не данные магазина
# color_low — стили, где цвет товара «не очень» (в конец ленты, `demo-feeds.ts`), fam — семья цветов: у строк лент /demo они есть,
# тур их срезал (T-20261112-96)
FEED_EXTRA_KEYS = {'corner_left', 'pack', 'hung', 'd_catalog', 'yaw', 'swatch', 'tint', 'color_low', 'fam'}
SLOTS_KEY = '_slots'     # служебное поле варианта: места предметов сцены гостиной; `feeds_for` снимает его (в данные страницы не идёт)


PLACE_GROW = 1.1         # место предмета без места решателя: до 1,1 его размера (верх полосы владельца 22.10) в пределах свободного места
RUG_ROLES = ('ковёр', 'ковер')


def _box(it: dict) -> tuple:
    """Описанный прямоугольник предмета на плане комнаты (x0, y0, x1, y1) — как `index.html:box` (x, y — центр)."""
    a = math.radians(it.get('rot') or 0)
    c, s = abs(math.cos(a)), abs(math.sin(a))
    w, d = it.get('w') or 0, it.get('d') or 0
    sw, sd = w * c + d * s, w * s + d * c
    x, y = it.get('x') or 0, it.get('y') or 0
    return (x - sw / 2, y - sd / 2, x + sw / 2, y + sd / 2)


def free_place(it: dict, items: list, geo: dict | None) -> tuple:
    """(ширина, глубина) МЕСТА предмета в его осях, когда места решателя нет (вариант перенесён перевыпуском, `_slots` не сохранились):
    свободный пролёт до соседей и стен — тем же правилом, что «встаёт ли» на странице (`index.html:freeSpan`), но не больше
    `PLACE_GROW` его размера и не меньше его самого. Раньше местом считался размер самого товара, и в ленту шли только товары не крупнее
    текущего (стул 42×42 — один стул на весь тур, T-40). Ковёр — подложка под мебелью: его место — его размер."""
    w, d = it.get('w') or 0, it.get('d') or 0
    if _base_role(it.get('role') or '') in RUG_ROLES or not geo or not (w and d):
        return (w, d)
    b = _box(it)
    others = [_box(o) for o in items if o is not it and not str(o.get('role') or '').startswith(RUG_ROLES)]

    def span(ax: int) -> float:
        lo, hi = 0.0, float(geo.get('w' if ax == 0 else 'd') or 0)
        e0, e1 = (b[0], b[2]) if ax == 0 else (b[1], b[3])
        for o in others:
            cross = not (o[3] <= b[1] or o[1] >= b[3]) if ax == 0 else not (o[2] <= b[0] or o[0] >= b[2])
            if not cross:
                continue
            o0, o1 = (o[0], o[2]) if ax == 0 else (o[1], o[3])
            if o1 <= e0:
                lo = max(lo, o1)
            elif o0 >= e1:
                hi = min(hi, o0)
        return hi - lo
    sx, sy = span(0), span(1)
    along, across = (sy, sx) if round((it.get('rot') or 0) / 90) % 2 == 1 else (sx, sy)
    return (max(w, min(along, w * PLACE_GROW)), max(d, min(across, d * PLACE_GROW)))


def _sofa_w(v: dict) -> float:
    return max([it.get('w') or 0 for it in v.get('items') or [] if _base_role(it.get('role') or '') == 'диван'] or [0])


WALL_TOUCH_CM = 5.0      # край предмета ближе к стене — «у стены»: при замене на меньший товар этот край остаётся у стены


def _keep_wall_edge(it: dict, b0: tuple, geo: dict | None) -> None:
    """После замены размера предмета (центр прежний): край, что стоял у стены коробки комнаты, — снова у стены (иначе диван/комод
    меньшего товара «отъезжает» от стены); у стены нет — центр прежний."""
    if not geo:
        return
    b1 = _box(it)
    for ax, lim in ((0, float(geo.get('w') or 0)), (1, float(geo.get('d') or 0))):
        lo0, hi0, half = b0[ax], b0[ax + 2], (b1[ax + 2] - b1[ax]) / 2
        key = 'x' if ax == 0 else 'y'
        if lo0 <= WALL_TOUCH_CM:
            it[key] = round(lo0 + half, 1)
        elif lim and hi0 >= lim - WALL_TOUCH_CM:
            it[key] = round(hi0 - half, 1)


def goods_from_feeds(variants: list, demo: dict | None, goods=None, geo: dict | None = None) -> dict:
    """ТОВАР У КАЖДОГО ПРЕДМЕТА (T-20261110-40, владелец TG 917): у туров, собранных до T-25 и перенесённых перевыпуском, предметы — без
    товара (серые квадраты в списке, первая карточка ленты без фото). Предмету без товара — товар витрины /demo:
    (1) та же модель того же размера (`demo_feeds.same_goods`) — фото, магазин, цена, название; модель и место не меняются;
    (2) модель есть, а в витрине её нет (снята из /demo, но лежит в банке пробы) — товар, с которого модель снята: ключ модели = ключ
    товара (`goods`, резолвер сборки `catalog_goods`);
    (3) заглушка без модели (ковёр, обеденный стол без `msid`) или товар снят с продажи — самый крупный товар витрины своего стиля, что
    влезает в место (`free_place`, `demo_feeds.slot_pick`; ковёр — не короче дивана варианта, `index.html:rugFitsSofa`): центр
    прежний, край у стены — у стены (`_keep_wall_edge`), размер — товара, ковёр — длинной стороной вдоль своей длинной; у мебели — его
    модель. Ничего не нашлось — предмет как был (в списке — снимок модели). `geo` — коробки комнат {room_id: {w, d}}.
    ПОСТАВЛЕННЫЙ ТОВАР НЕ ПОДМЕНЯЕТСЯ (T-20261112-96/3, Codex В2): у предмета с ключом товара `sku._sid` (собран после T-25) товар —
    свой: ушёл из продажи, нет плитки фото, каталог недоступен — предмет остаётся своей моделью и размером (без цены/фото), а не
    витринным товаром под видом поставленного (кровать каталога спальни подменялась на трёх турах 45 из 45). Можно только взять у
    витрины фото ТОГО ЖЕ товара (строка с тем же `sid`). Счёт `own` — такие предметы без полного товара. Без `_sid` — как было.
    Меняет варианты на месте → счётчики {same, bank, slot, model_only, none, own}."""
    import demo_feeds as DF
    st = {'same': 0, 'bank': 0, 'slot': 0, 'model_only': 0, 'none': 0, 'own': 0}
    if not demo and not goods:
        return st
    for v in variants:
        kind = DF.room_kind(v.get('room_id') or '')
        for it in v.get('items') or []:
            sku = it.get('sku')
            if not isinstance(sku, dict) or DF.has_goods(sku):
                continue
            base = _base_role(it.get('role') or '')
            r = DF.same_goods(demo or {}, kind, base, sku)
            own = sku.get('_sid')
            if own:
                if r is not None and str(r.get('sid') or '').replace(':', '_', 1) == own:
                    sku.update({k: r[k] for k in DF.GOODS_FIELDS if r.get(k) not in (None, '') and not sku.get(k)})
                    st['same'] += 1
                else:
                    st['own'] += 1
                continue
            if r is not None:
                sku.update({k: r[k] for k in DF.GOODS_FIELDS if r.get(k) not in (None, '')})
                sku.pop('_sid', None)                  # товар витрины без подкраски (фото = цвет модели): `scene_fields` не красит
                put_pid(sku, r.get('sid'))
                st['same'] += 1
                continue
            if sku.get('msid') and base not in DF.NOMESH:
                g = goods(sku['msid'], base) if goods else None
                if g and DF.has_goods(g):
                    sku.update({k: x for k, x in g.items() if x not in (None, '')})
                    sku.pop('_sid', None)              # товар, с которого снята модель, — без подкраски
                    put_pid(sku, sku.get('msid'))     # ключ модели = ключ товара (`goods`)
                    st['bank'] += 1
                    continue
            if not demo:
                st['model_only' if sku.get('msid') else 'none'] += 1
                continue
            w, d, sofa = it.get('w') or 0, it.get('d') or 0, _sofa_w(v)
            place = free_place(it, v.get('items') or [], (geo or {}).get(v.get('room_id') or ''))
            r = DF.slot_pick(demo, kind, base, v.get('style') or '', place,
                             ok=lambda x: DF.has_goods(x) and not x.get('tint')
                             and (base not in RUG_ROLES or DF.side(base, x) >= sofa))
            if r is None:
                st['model_only' if sku.get('msid') else 'none'] += 1
                continue
            rw, rd = r.get('w') or 0, r.get('d') or 0
            if base in RUG_ROLES:                      # длинная сторона ковра — вдоль длинной стороны места
                rw, rd = (max(rw, rd), min(rw, rd)) if w >= d else (min(rw, rd), max(rw, rd))
            b0 = _box(it)
            it.update(w=rw, d=rd, **({'h': r['h']} if r.get('h') else {}))
            _keep_wall_edge(it, b0, (geo or {}).get(v.get('room_id') or ''))
            new = {'w': rw, 'd': rd, **({'h': r['h']} if r.get('h') else {}),
                   **{k: r[k] for k in DF.GOODS_FIELDS if r.get(k) not in (None, '')}}
            if base not in DF.NOMESH and r.get('msid'):
                new['msid'] = r['msid']
            sku.clear()
            sku.update(new)
            put_pid(sku, r.get('sid'))
            st['slot'] += 1
    return st


def feeds_for(variants: list, demo: dict | None = None, room_keys: bool = True, geo: dict | None = None,
              bands: dict | None = None) -> tuple[dict, dict]:
    """ЛЕНТЫ ЗАМЕН ТУРА = ЛЕНТЫ /demo ПОД СЛОТ (T-20261110-37): товары вариантов задания (`_feeds`, первыми) + товары лент витрины
    (`demo_feeds.room_feed`: модель есть, стиль совпадает, влезает в место предмета своего стиля в этой комнате). `demo` — ленты витрины
    (`demo_feeds.load`); нет — только товары вариантов, как раньше. → (ленты, `feeds_short`: {ключ ленты: {стиль: {n, demo}}} при n < 20).
    T-40: место без места решателя — `free_place` по коробке комнаты `geo` ({room_id: {w, d}}); не мельче `BAND_LO` текущего предмета
    стиля (ковёр — не короче дивана); `bands` (если передан) — полосы страницы по ключу ленты ({lo, hi, side} для
    `rules.slot_band_cm`): то же правило, что у ленты, — человек видит столько, сколько насчитал сборщик."""
    import demo_feeds as DF
    own = _feeds(variants, room_keys)
    slots: dict = {}                                   # ключ ленты → (вид комнаты, роль, {стиль: [(ш, г)]}, {стиль: нижняя граница})
    for v in variants:
        rid = v.get('room_id') or ''
        places = v.pop(SLOTS_KEY, None) or {}          # место предмета на расстановке (`trial_demo` → `slots`); нет — свободное место
        for it in v.get('items') or []:
            base = _base_role(it['role'])
            key = feed_key(rid, base, room_keys)
            k = slots.setdefault(key, (DF.room_kind(rid), base, {}, {}))
            sl = places.get(it['role']) or places.get(it.get('style_role') or '') or None
            w, d = (sl[0], sl[1]) if sl else free_place(it, v.get('items') or [], (geo or {}).get(rid))
            # место не меньше своего товара (подстановка могла поставить товар крупнее следа на свободной стороне)
            k[2].setdefault(v.get('style'), []).append((max(w or 0, it.get('w') or 0), max(d or 0, it.get('d') or 0)))
            low = _sofa_w(v) if base in RUG_ROLES else DF.side(base, it) * DF.BAND_LO
            s = v.get('style')
            k[3][s] = min(k[3].get(s, low), low)
    feeds, short = {}, {}
    keep = FEED_KEYS | FEED_EXTRA_KEYS
    for key, (kind, base, sl, lo) in slots.items():
        rows, count = DF.room_feed(demo or {}, kind, base, sl, own.get(key), lo=lo)
        if bands is not None and sl:
            bands[key] = {'lo': round(min(lo.values()) if lo else 0), 'side': 'long' if base in RUG_ROLES else 'w',
                          'hi': round(max(max(DF.side(base, {'w': a, 'd': b}) for a, b in x) for x in sl.values()) + DF.FIT_TOL_CM)}
        out = []
        for r in rows:
            row = {k: x for k, x in r.items() if k in keep}
            put_pid(row, r.get('sid'))                 # лента замен: поставленный из неё товар должен нести тот же публичный ключ
            if base in DF.NOMESH:
                row.pop('msid', None)                  # плита с фото: модели нет (у витрины `msid` ковра = ключ товара)
            out.append(row)
        feeds[key] = out
        # ПРИЧИНА — ЧИСЛОМ: `demo` — сколько товаров этого стиля с моделью, фото и магазином в ленте /demo вообще; n < demo — отсёк
        # размер места, n ≥ demo — у самой витрины в этом стиле меньше 20
        low = {s: {'n': n, 'demo': sum(1 for r in DF.kind_rows(demo or {}, kind, base)
                                       if s in DF.styles_of(r) and DF.model_ok(base, r) and DF.has_goods(r))}
               for s, n in count.items() if s and n < DF.MIN_FEED}
        if low:
            short[key] = low
    return feeds, short


# ───────────────────── ОДНА КАРТОЧКА ТОВАРА НА `pid` (T-20261119-07/5 п.2, план `product-names-01`) ─────────────────────
# Копии одного товара живут в разных местах и обновляются в разное время: предмет варианта (`room_catalog`/банк), лента замен (`/demo/demo-data.json`),
# декор. Магазин переименовал товар — название у копий разошлось, а `pid` (хеш `sid`) у всех одинаков. Финальный проход сводит ВСЕ вхождения
# одного `pid` к одной карточке по ЖИВОМУ каталогу на момент сборки (а нет живой — к первой настоящей карточке варианта) и считает; остаток —
# отказ публикации (ошибка кода, не данных); подозрение на подмену товара под тем же номером — карантин только этого товара.
CARD_KEYS = ('name', 'name_en', 'colour_en', 'price', 'url', 'shop', 'img')     # что сводится (поля товара; модель и размеры сцены не трогаем)
DIM_TOL_CM = 1.0


def _is_card(c) -> bool:
    """Настоящая карточка товара: `pid`, название и цена. Нейтральный предмет («Кровать 160 см», товара нет) карточкой не считается."""
    return (isinstance(c, dict) and isinstance(c.get(PID_KEY), str) and isinstance(c.get('name'), str)
            and isinstance(c.get('price'), (int, float)) and not isinstance(c.get('price'), bool))


def _cards_of(variants: list, feeds: dict):
    """Все вхождения товаров данных страницы → [(карточка, откуда: ('var'|'feed', вид комнаты, роль))]; порядок детерминирован
    (варианты по порядку, затем ленты по ключу): от него зависит, какая карточка станет эталоном, если живой нет."""
    out = []
    for v in variants:
        rid = v.get('room_id') or ''
        kind = rid.split('-')[0] if rid.split('-')[0] in ('bedroom', 'hall') else 'living'
        for part, is_decor in (('items', False), ('decor', True)):
            for it in v.get(part) or []:
                sk = it.get('sku') if isinstance(it, dict) else None
                if isinstance(sk, dict):
                    out.append((sk, ('var', 'products' if is_decor or kind == 'living' else f'room_catalog:{kind}', _base_role(it.get('role') or ''))))
    for key in sorted(feeds or {}):
        kind, _, base = key.partition(':')
        origin = {'bedroom': 'room_catalog:bedroom', 'hall': 'room_catalog:hall'}.get(kind.split('-')[0], 'products') if base else 'products'
        for row in feeds[key]:
            if isinstance(row, dict):
                out.append((row, ('feed', origin, _base_role(base or key))))
    return out


def _same_identity(a: dict, b: dict) -> bool:
    """Две карточки с разным названием — тот же товар (переименование) или другой: модель `msid` (если названа у обеих) и габариты `w/d/h`
    (у обеих; допуск 1 см). Плитка фото и цена не в счёте: фото-плитка у товара законно разная, цена меняется."""
    ma, mb = a.get('msid'), b.get('msid')
    if ma not in (None, '') and mb not in (None, '') and ma != mb:
        return False
    for k in ('w', 'd', 'h'):
        x, y = a.get(k), b.get(k)
        if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool) and not isinstance(y, bool) \
                and abs(x - y) > DIM_TOL_CM:
            return False
    return True


def known_sids(demo: dict | None = None) -> list:
    """Ключи товаров, которые сборка знает: банки пробы и ленты витрины — для хода `pid` → `sid` в `unify_cards` (у перенесённых при перевыпуске
    предметов `_sid` уже нет). Банк недоступен — только ленты."""
    out: list = []
    try:
        out += list(_bank())
    except Exception:  # noqa: BLE001 — нет банка (тесты без окружения): сверка пойдёт по тому, что есть
        pass

    def walk(o):
        if isinstance(o, dict):
            s = o.get('sid')
            if isinstance(s, str) and s:
                out.append(s)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(demo or {})
    return out


def unify_cards(variants: list, feeds: dict, goods=None, sids=()) -> dict:
    """Одна полная карточка на `pid` во всех вхождениях (предметы, декор, ленты). `goods` — резолвер сборки (`_Goods` или `fn(sid, role)`): живой
    каталог на момент сборки; `sids` — известные ключи товаров (для обратного хода `pid` → `sid`; плюс `_sid` у предметов варианта).
    Правило по `pid`: карточек с названием меньше двух — нечего сводить; два названия и тот же товар по `_same_identity` — переименование, поля
    `CARD_KEYS` ставятся из живого каталога (нет живой — из первой карточки варианта, иначе первой по порядку); другая модель или габариты под тем
    же ключом — подозрение на подмену: товар вон из лент, в предметах — нейтральное имя без товара (`identity_suspect`). Остаток после сведения
    (у одного `pid` два названия) — `BundleRefused('names_conflict')`. Данные меняются на месте. → {names_unified, identity_suspect, names_conflict,
    live_cards, pids, names_catalog}."""
    st = {'names_unified': 0, 'identity_suspect': 0, 'names_conflict': 0, 'live_cards': 0, 'pids': 0, 'names_catalog': 0}
    cards = _cards_of(variants, feeds)
    for c, _ in cards:                          # пробелы названий — по единому правилу (`product_names.clean`) у ВСЕХ вхождений, и без `pid`/цены (строки лент витрины): ДО сравнения,
        PN.clean_card(c)                        # табуляция и двойной пробел не делают два названия (T-20261119-105/1)
    by_pid: dict = {}
    for c, where in cards:
        if _is_card(c):
            by_pid.setdefault(c[PID_KEY], []).append((c, where))
    st['pids'] = len(by_pid)
    sid_of: dict = {}
    for s in list(sids) + [c.get('_sid') for c, _ in cards]:
        if isinstance(s, str) and s:
            sid_of.setdefault(pid_of(s), s.replace(':', '_', 1))
    live_cache: dict = {}

    def live(sid, role, origins):
        for o in origins:
            k = (sid, o)
            if k not in live_cache:
                try:
                    g = goods.peek(sid, role, o) if isinstance(goods, _Goods) else (goods(sid, role) if goods else None)
                except Exception:  # noqa: BLE001 — каталог недоступен: эталон — карточка варианта, сборку не роняем
                    g = None
                live_cache[k] = g
            if live_cache[k]:
                return live_cache[k]
        return None

    suspects = set()
    for pid, lst in by_pid.items():
        names = {c['name'] for c, _ in lst}
        if len(names) > 1 and not all(_same_identity(lst[0][0], c) for c, _ in lst[1:]):
            suspects.add(pid)
            continue
        sid = sid_of.get(pid)
        g = live(sid, lst[0][1][2], list(dict.fromkeys(w[1] for _, w in lst))) if sid else None
        ref = ({k: g[k] for k in CARD_KEYS if g.get(k) not in (None, '')} if g else None)
        if ref is None:
            first = next((c for c, w in lst if w[0] == 'var'), lst[0][0])
            ref = {k: first[k] for k in CARD_KEYS if first.get(k) not in (None, '')}
        else:
            st['live_cards'] += 1
            # СТОРОЖ «ТУР = КАТАЛОГ» (T-20261119-97): у скольких товаров название в собранных карточках не равно живому каталожному (то же правило, что у витрины, —
            # `product_names.pick_name`); после сведения расхождений нет, число в отчёт сборки/перевыпуска
            st['names_catalog'] += 1 if any(n != ref.get('name') for n in names) and ref.get('name') else 0
        changed = False
        for c, _ in lst:
            for k, v in ref.items():
                if c.get(k) != v:
                    if k == 'img':
                        c.pop('swatch', None)              # цвет по фото считается заново по новому фото (`put_swatches`)
                    c[k] = v
                    changed = True
            if 'name_en' not in ref and c.get('name') != ref.get('name'):
                c.pop('name_en', None)
        st['names_unified'] += 1 if changed and len(names) > 1 else 0
    for pid in suspects:                                        # карантин: ленты — вон, предметы — нейтральное имя без товара
        st['identity_suspect'] += 1
        for key in list(feeds or {}):
            feeds[key] = [r for r in feeds[key] if not (isinstance(r, dict) and r.get(PID_KEY) == pid)]
        for c, w in by_pid[pid]:
            if w[0] == 'var':
                ru, en = neutral_names(w[2])
                for k in ('price', 'url', 'shop', 'img', 'swatch', 'colour_en'):
                    c.pop(k, None)
                c['name'], c['name_en'] = ru, en
    left = {}
    for c, _ in _cards_of(variants, feeds):
        if _is_card(c):
            left.setdefault(c[PID_KEY], set()).add(c['name'])
    bad = sorted(p for p, n in left.items() if len(n) > 1)
    st['names_conflict'] = len(bad)
    if bad:
        raise BundleRefused('names_conflict', f'у {len(bad)} товаров после сведения два названия (первый pid {bad[0]})')
    return st


# ───────────────────────── сборка ─────────────────────────

def _check_input(job_id: str, result: dict, scene: dict | None) -> None:
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', job_id or ''):
        raise BundleRefused('bad_job_id', str(job_id))
    if result.get('version') != 1 or result.get('units') != 'cm' or not result.get('panels'):
        raise BundleRefused('bad_result', 'нужен floorplanResult v1 в сантиметрах')
    if scene is None:
        return
    if scene.get('trial_id') != job_id:
        raise BundleRefused('scene_mismatch', f"сцена другого задания: {scene.get('trial_id')}")
    if scene.get('status') not in SCENE_FURNITURE:
        raise BundleRefused('scene_mismatch', f"неизвестный статус сцены: {scene.get('status')}")
    if scene['status'] in SCENE_READY and not (scene.get('core') and scene.get('room') and scene.get('variants')):
        raise BundleRefused('scene_mismatch', 'сцена без ядра, комнаты или вариантов')


def size_check(result: dict, room: dict) -> str | None:
    """Почему комнату-цель нельзя обставлять сразу: `scale_unverified` (масштаб квартиры, при `SCALE_UNVERIFIED_AWAITS_CHECK`),
    флаг комнаты из `SIZE_CHECK_FLAGS` — или None. Размер, заданный агентом правкой комнаты (`USER_DIMS`), проверять не нужно."""
    if USER_DIMS in (room.get('flags') or []):
        return None
    if SCALE_UNVERIFIED_AWAITS_CHECK and (result.get('scale') or {}).get('status') == 'not_verified':
        return 'scale_unverified'
    return next((f for f in room.get('flags') or [] if f in SIZE_CHECK_FLAGS), None)


PHOTO_SCALES = ('verified', 'listing')


def photo_ok(result: dict, room: dict, kind: str, state: str, consent: bool) -> bool:
    """ДОВЕРИЕ К РАЗМЕРАМ КОМНАТЫ ДЛЯ ФОТО (план agent-trial-08 § «Правило фото», T-20261109-34): фото нейросети — только гостиной или
    спальне, которая обставлена (`ready`), с подтверждённым масштабом квартиры (`verified`/`listing`; `area` без сверки — нет), без флага
    размера и не обставленной «как есть» по согласию агента (мебель есть, фото нет). Одно правило — его читают страница (кнопка) и сервер
    (`/api/trial/<id>/photo`). Размер комнаты задал агент правкой (`USER_DIMS`) — ему и верим: фото можно при любом масштабе квартиры."""
    if kind not in (LIVING, BEDROOM) or state != 'ready':
        return False
    if USER_DIMS in (room.get('flags') or []):
        return True
    return (result.get('scale') or {}).get('status') in PHOTO_SCALES and not consent and size_check(result, room) is None


def _living_rooms(result: dict, cfg: dict) -> tuple[list, list]:
    """Комнаты типа «гостиная»: первая — та же, что выбирает `trial_room.pick_living` (её обставляет сцена), дальше по площади.
    Гостиной в плане нет (`no_living`) — пустой список и флаг `no_living`: тур всё равно собирается из остальных комнат (T-20261110-07)."""
    try:
        panel, main, flags = TR.pick_living(result, cfg)
    except TR.Refusal as e:
        if e.code == 'no_living':
            return [], ['no_living']
        raise BundleRefused(e.code, e.detail) from e
    from shapely.geometry import Polygon
    rest = [(p, r) for p in result['panels'] for r in p['rooms'] if TR.is_living(r, cfg) and r is not main]
    rest.sort(key=lambda pr: -Polygon(pr[1]['contour']).area)
    return [(panel, main)] + rest, flags


def _map_parts(parts: list, panels: list, ids: dict, livings: set, goods=None) -> dict:
    """Куски других стадий (спальни — `trial_bedroom.bundle_parts`) → {id комнаты задания: {entry, geo, variants}}.
    Комната кусков находится по (`panel`, `src_id`), если кусок их несёт, иначе по id; чужая, гостиная или повторная — `parts_mismatch`."""
    by_src = {(p['id'], r['id']): ids[id(r)] for p in panels for r in p['rooms']}
    ours = {ids[id(r)]: r for p in panels for r in p['rooms']}
    out: dict = {}
    for part in parts:
        remap = {}
        for e in part.get('apartment_rooms') or []:
            rid = by_src.get((e.get('panel'), e.get('src_id'))) if e.get('src_id') is not None else (e.get('id') if e.get('id') in ours else None)
            if rid is None or rid in out or id(ours[rid]) in livings or e.get('furniture_state') not in ROOM_STATES:
                raise BundleRefused('parts_mismatch', f"комната куска {e.get('id')} ({e.get('panel')}/{e.get('src_id')})")
            remap[e['id']] = rid
            out[rid] = {'entry': e, 'geo': (part.get('rooms_geo') or {}).get(e['id']), 'variants': []}
        for v in part.get('variants') or []:
            if v.get('room_id') not in remap:
                raise BundleRefused('parts_mismatch', f"вариант {v.get('id')} без комнаты куска")
            out[remap[v['room_id']]]['variants'].append({**v, 'room_id': remap[v['room_id']],
                                                         'items': [_part_item(it, goods) for it in v.get('items') or []]})
    return out


def _part_item(it: dict, goods=None) -> dict:
    """Предмет из куска стадии → разрешённые поля, имя — нейтральное по роли на обоих языках (кровать — с шириной спального места).
    Поля товара из куска не берём никогда; товар — из каталога по `sku.sid` куска (`attach_goods`; кусок старой сборки без `sid` —
    нейтральный предмет, как раньше)."""
    sid = (it.get('sku') or {}).get('sid') if isinstance(it.get('sku'), dict) else None
    origin = offer_origin((it.get('sku') or {}).get('offer_origin') if isinstance(it.get('sku'), dict) else None)
    out = public_item(it, SKU_KEYS)
    sku = dict(out.get('sku') or {})
    ru, en = neutral_names(out.get('role') or '')
    sw = sku.get('sleep_w')
    if isinstance(sw, (int, float)) and sw > 0:
        ru, en = f'{ru} {round(sw)} см', f'{en} {round(sw)} cm'
    sku.update(name=ru, name_en=en)
    out['sku'] = attach_goods(sku, sid, out.get('role') or '', goods, origin)
    return _keep_sid(out, sid)


def build(job_id: str, result: dict, scene: dict | None = None, ctx: dict | None = None, parts: list | None = None,
          release=(), stats: dict | None = None, walls_only: bool = False) -> dict:
    """floorplanResult (+ сцена гостиной, + куски стадий) → `demo-data.json`. Нечего показать или утечка магазина — `BundleRefused`.
    `walls_only` — версия ИТОГОВАЯ и без стадий мебели (путь Этажей до «Подтвердить планировку», правка окон и дверей): комнаты, которым
    не пришёл кусок стадии, — `awaiting_confirm`, а не `pending` (подбор не идёт — крутилка и `complete: false` были бы вечными).
    Гостиная/спальня с `size_check` — `awaiting_check` (мебель не показываем), кроме id из `release` (агент проверил размер) и главной
    гостиной с готовой сценой (её обставили по запросу)."""
    _check_input(job_id, result, scene)
    release = set(release or ())
    parts = list(parts or [])
    ctx = ctx or default_ctx()
    quiz = ctx.get('quiz') or quiz_rule()
    if not (isinstance(quiz, dict) and isinstance(quiz.get('questions'), list) and quiz['questions']):
        raise BundleRefused('quiz_missing', 'нет `questions` в правиле опроса: ссылка покупателя `?quiz=1` не откроет опрос')
    cfg = TR.rules()
    panels = result['panels']
    panel_of = {id(r): i for i, p in enumerate(panels) for r in p['rooms']}
    livings, flags = _living_rooms(result, cfg)
    main = livings[0][1] if livings else None
    if scene is not None and scene.get('room') and (main is None or scene['room'].get('id') != main['id'] or
                                                     scene['room'].get('panel') != panels[panel_of[id(main)]]['id']):
        raise BundleRefused('scene_mismatch', f"сцена про комнату {scene['room'].get('id')}, а гостиная плана — {(main or {}).get('id')}")
    furnished = scene is not None and scene['status'] in SCENE_READY
    idle = 'awaiting_confirm' if walls_only else 'pending'   # состояние комнаты, которой подбор ещё не вернул кусок
    walls_kw = {'walls_only': True} if walls_only else {}   # путь с мебелью зовёт `core_geometry` как раньше (без нового ключа)
    # «только стены» (путь /try): комната — весь контур, той же функцией, что версия с мебелью (`trial-room.json → ves_kontur`, T-20261220-kod-vs-nejroset)
    ves_kontur = walls_only and bool((cfg.get('ves_kontur') or {}).get('enabled'))

    def korobka(panel, room):
        if ves_kontur:
            import opus_mebel_tur as OM
            try:
                geo = OM.room_geo(panel, room, cfg)
                geo.pop('_shift')
                return geo
            except (ValueError, IndexError, TypeError, AttributeError) as e:   # вырожденный контур — прежний путь (он назовёт отказ)
                print(f"WARN:trial_ves_kontur: {room.get('id')}: {repr(e)[:160]}", flush=True)
        return core_geometry(panel, room, cfg, **walls_kw)
    geos, refused = {}, []
    for panel, room in livings:
        try:
            if room is main and furnished:
                first = next(v for v in sorted(scene['variants'], key=lambda v: bool(v.get('failed'))))
                ops = scene['geometries'][first['geometry']]['openings_core'] or scene['openings_core']
                geos[id(room)] = {'w': _num(scene['core']['w']), 'd': _num(scene['core']['d']), 'openings': _openings_for_page(ops)}
            else:
                geos[id(room)] = korobka(panel, room)
        except TR.Refusal as e:
            refused.append({'room': room, 'code': e.code, 'detail': e.detail})
    # ни одна гостиная не построилась (или её нет) — тур всё равно собирается: стены/план и остальные комнаты с честным исходом
    # (T-20261110-07: иначе задание закрывалось без версии данных и тур не открывался никогда). Отказ — только если показать нечего.
    # id: первая собранная гостиная — `living` (страница и `HOME.room` опираются на него); уникальны и через панели
    ids: dict = {}
    n_living = 0
    for _, room in livings:
        if id(room) in geos:
            n_living += 1
            ids[id(room)] = LIVING if n_living == 1 else f'{LIVING}-{n_living}'
    for _, room in livings:
        if id(room) not in geos:
            n_living += 1
            ids[id(room)] = f'{LIVING}-{n_living}'
    counters: dict = {}
    for p in panels:
        for r in p['rooms']:
            if id(r) not in ids:
                # уличные — свой счёт `outdoor-N` (T-20261111-20): новый балкон не сдвигает номера `other-N` кладовых и гардеробных
                key = OUTDOOR if OUTDOOR in (r.get('flags') or []) else r['kind']
                counters[key] = counters.get(key, 0) + 1
                ids[id(r)] = f"{key}-{counters[key]}"
    # товар как в /demo — из каталога по `sid` (контекст теста без него — без товаров); мебель спальни — из `room_catalog` (T-96/3)
    goods = _Goods(ctx.get('goods'), ctx.get('room_goods'))
    pmap = _map_parts(parts, panels, ids, {id(r) for _, r in livings}, goods)
    storey_map, storey_flags = storeys(panels)
    rooms_geo, apartment_rooms, variants = {}, [], []
    outcomes = {ids[id(x['room'])]: _outcome('refused', x['code']) for x in refused}

    def consented(r, rid):
        """Агент нажал «Обустроить» (Р1): комната обставляется «как есть», размеры — примерные (не `verified`!)."""
        return rid in release or APPROX_CONSENT in (r.get('flags') or [])

    def awaits(r, rid):
        return None if consented(r, rid) else size_check(result, r)

    # гостиная, чьё ядро не построилось при НЕПОДТВЕРЖДЁННОМ размере, — не «не разобрана»: ядро считали по угаданному масштабу
    # (T-20261110-29: спальни 3,2–3,5 м² вместо ~10 → `no_core`); исход — тот же, что у построенной: ждёт проверки, «Обустроить»
    for x in refused:
        rid = ids[id(x['room'])]
        if awaits(x['room'], rid):
            outcomes[rid] = _outcome('awaiting_check', awaits(x['room'], rid))

    def put_geo(panel, room, rid, geo, kind):
        full = {'w': geo['w'], 'd': geo['d'], **_geo_titles(room, geo, kind), 'openings': geo['openings'], 'radiators': [],
                'approx': _approx(room, geo)}
        if 'poly' in geo:                                # весь контур (`korobka` → `room_geo`): как в версии с мебелью — ни пристроек, ни `with_poly`
            full.update({k: geo[k] for k in ('poly', 'poly_openings', 'poly_dropped') if k in geo})
        else:
            # за порталом-стыком — остаток комнаты с его дверями, а не пустота (T-20261111-08, `annexes_of`)
            # и балкон за наружной стеной — плитой с ограждением (T-20261111-20/2, `outdoor_of`)
            # и за порталом наружу — кусок прохода, стык с пристройкой — без перемычки (T-20261112-41, `shell_of`)
            full['openings'], ax = shell_of(panel, room, full, cfg)
            ax = with_poly(panel, room, full, cfg, ax)   # косые стены (А2): контур и проёмы на его рёбрах, пристройки-остатки не нужны
            if ax:
                full['annexes'] = ax
        # ВИД КОМНАТЫ — В КОРОБКУ, КАК У /demo (T-20261110-16/3): правила ракурсов (`index.html:camZ`, ими же `demo-cams.mjs` при
        # сборке) берут зону по `kind` коробки, без него — гостиную: у спальни искали диван, и точка 1 смотрела в угол без мебели
        # (yb3_DQp3 «Спальня 2»: покрыто 0 из 5). Гостиной поле не пишем — у /demo его нет, зона по умолчанию та же
        if kind != LIVING:
            full['kind'] = kind
        if result.get('ceilingCm'):                   # T-20261110-38: высота потолков из объявления — высота стен тура
            full['height_cm'] = _num(float(result['ceilingCm']))
        st = storey_map.get(panel_of[id(room)])
        if st is not None:
            full['storey'] = st
        rooms_geo[rid] = full

    for panel, room in livings:
        if id(room) not in geos:
            continue
        rid, geo = ids[id(room)], geos[id(room)]
        put_geo(panel, room, rid, geo, LIVING)
        if room is main and furnished:
            ready = [_scene_variant(sv, rid, geo, ctx['msid_of'], goods) for sv in scene['variants']]
            shown = any(v['items'] and v['furniture_state'] != 'failed' for v in ready)
            if shown:
                variants += sorted(ready, key=lambda v: v['furniture_state'] == 'failed')
                outcomes[rid] = _outcome('ready')
            else:                                            # ни один стиль не встал — пустая комната с текстом, а не пустые «стили»
                variants.append(_empty_variant(rid, geo, 'failed', {'code': 'furniture_failed'}))
                outcomes[rid] = _outcome('refused', 'furniture_failed')
        elif awaits(room, rid):
            variants.append(_empty_variant(rid, geo, 'awaiting_check', {'code': awaits(room, rid)}))
            outcomes[rid] = _outcome('awaiting_check', awaits(room, rid))
        elif room is main and scene is not None:
            first = (scene.get('problems') or [{}])[0].get('code')
            space = TD.outcome_of(scene).get('code')        # по сцене заново: сцена старой сборки хранит прежний код исхода
            why = scene.get('refusal') or ({'code': space} if space in TD.SPACE_CODES else
                                           {'code': 'no_products' if scene['status'] == 'no_products' else (first or scene['status'])})
            variants.append(_empty_variant(rid, geo, 'failed', why))
            outcomes[rid] = _outcome('refused', why.get('code'))
        elif scene is not None:                              # `trial_demo` обставляет одну гостиную: эта уже не дождётся мебели
            variants.append(_empty_variant(rid, geo, 'failed', {'code': 'one_living_furnished'}))
            outcomes[rid] = _outcome('refused', 'one_living_furnished')
        else:
            variants.append(_empty_variant(rid, geo, idle))
            outcomes[rid] = _outcome(idle)
    # спальни (и комнаты, которые стадия спален признала спальнями): своя стадия; нет её куска — подбирается
    living_ids = {id(r) for _, r in livings}
    kind_of = {}
    for p in panels:
        for r in p['rooms']:
            rid = ids[id(r)]
            if id(r) in living_ids or not (r.get('kind') == BEDROOM or rid in pmap):
                continue
            kind_of[rid] = BEDROOM
            got = pmap.get(rid)
            geo, gcode = (got or {}).get('geo'), None
            if not geo:
                try:
                    geo = korobka(p, r)
                except TR.Refusal as e:
                    gcode = e.code
            if geo:
                put_geo(p, r, rid, geo, BEDROOM)
            if awaits(r, rid):                              # кусок стадии спален (если был) не показываем: размер ждёт проверки
                if geo:                                     # ядро не построилось по угаданному масштабу — тоже ждёт (T-29), без коробки
                    variants.append(_empty_variant(rid, geo, 'awaiting_check', {'code': awaits(r, rid)}))
                outcomes[rid] = _outcome('awaiting_check', awaits(r, rid))
                continue
            if got is None:
                if geo:
                    variants.append(_empty_variant(rid, geo, idle))
                    outcomes[rid] = _outcome(idle)
                else:
                    outcomes[rid] = _outcome('refused', gcode)
                continue
            e = got['entry']
            full = [v for v in got['variants'] if v.get('items')]
            if e['furniture_state'] == 'ready' and full:
                variants += sorted(got['variants'], key=lambda v: not v.get('items'))
                outcomes[rid] = _outcome('ready', e.get('furniture_code'))
            elif e['furniture_state'] == 'pending':
                if geo:
                    variants.append(_empty_variant(rid, geo, 'pending'))
                outcomes[rid] = _outcome('pending')
            else:
                code = (e.get('furniture_code') if e['furniture_state'] == 'refused' else None) or 'furniture_failed'
                if geo:                                      # владелец 09.11: без подходящих товаров комната остаётся пустой, с текстом
                    variants.append(_empty_variant(rid, geo, 'failed', {'code': code}))
                outcomes[rid] = _outcome('refused', code)
    with_variant = {v['room_id'] for v in variants}
    order = [r for _, r in livings] + [r for r in room_order(panels, storey_map) if id(r) not in living_ids]
    for i, r in enumerate(order, 1):
        rid = ids[id(r)]
        kind = kind_of.get(rid, r['kind'])
        t_ru, t_en = room_titles(r.get('name'), kind)
        entry = {'id': rid, 'kind': kind, 'ordinal': i, 'titleRu': t_ru, 'titleEn': t_en, 'name_src': r.get('name') or '',
                 'areaM2': r.get('areaM2') or None, 'contentState': 'ready' if rid in with_variant else 'soon',
                 **(outcomes.get(rid) or _outcome('not_furnished', 'room_kind_not_furnished'))}
        st = storey_map.get(panel_of[id(r)])
        if st is not None:
            entry['storey'] = st
        if kind in (LIVING, BEDROOM) and consented(r, rid) and size_check(result, r):
            entry['approx_consent'] = True                  # страница: «размеры примерные» — проверка снята агентом, не подтверждена
        entry['photo_ok'] = photo_ok(result, r, kind, entry['furniture_state'], consented(r, rid))
        if r.get('edited') or r.get('user_name'):
            entry['edited'] = True                          # страница: «✓ скорректировано» у подписи на плане
        if OUTDOOR in (r.get('flags') or []):
            entry['outdoor'] = True                         # балкон/лоджия/терраса (T-20261111-20): страница рисует уличным, не обставляется
        apartment_rooms.append(entry)
    if not variants:                                 # ни одной комнаты с коробкой — странице нечего открыть (контракт: ≥1 вариант)
        if refused:
            raise BundleRefused(refused[0]['code'], refused[0]['detail'])
        raise BundleRefused('no_living', TR.REFUSALS['no_living'] + '; ни одна другая комната не построилась')
    vids = [v['id'] for v in variants]
    if len(vids) != len(set(vids)):
        raise BundleRefused('parts_mismatch', 'id вариантов повторяются')
    rules = dict(ctx['rules'])
    if ctx.get('slot_band') and LIVING in rooms_geo:
        rules['slot_band_cm'] = ctx['slot_band'](rooms_geo[LIVING])
    demo = ctx['demo_feeds']() if ctx.get('demo_feeds') else None
    got = goods_from_feeds(variants, demo, goods, rooms_geo)   # предмет без товара — товар витрины (T-40); до имён: у товара — его название
    name_items(variants)                             # до лент: лента и строка списка узнают товар по одному имени
    # ленты — как у /demo под слот этой комнаты (T-37); меньше 20 на стиль позиции — `feeds_short` в журнал сборки (`stats`)
    bands: dict = {}
    feeds, short = feeds_for(variants, demo, geo=rooms_geo, bands=bands)
    names = unify_cards(variants, feeds, goods, known_sids(demo))   # одна карточка на pid во всех вхождениях (до `put_swatches`: цвет — по итоговому фото)
    rules['slot_band_cm'] = {**(rules.get('slot_band_cm') or {}), **bands}   # полоса «по размеру» — от места, как у ленты (T-40)
    # цвет предмета на плане — цвет товара по фото, не условная палитра (T-20261112-29): у предметов вариантов и у товаров лент (замена)
    put_swatches(variants + [{'items': [{'sku': f} for f in lst if isinstance(f, dict)]} for lst in feeds.values()])
    # подкраска, разворот, «подвесная», плоскость — тем же кодом, что /demo (T-20261112-96); строки лент приходят из /demo уже с ними
    scene_st = scene_fields(variants, ctx.get('scene_live'))
    if stats is not None:
        stats.update(feeds={k: len(v) for k, v in feeds.items()}, feeds_short=short, goods_from_feeds=got, scene_fields=scene_st,
                     offers=goods.states, names=names)
    if goods.want_img and ctx.get('img_queue'):      # фото поставленного товара без плитки — в очередь ночного кэша (T-96/3)
        try:
            n = ctx['img_queue'](goods.want_img)
            if stats is not None:
                stats['img_queued'] = {'new': n, 'want': len(goods.want_img)}
        except OSError as e:
            print(f'WARN:trial_img_queue: {repr(e)[:160]}', flush=True)
    note =SCALE_NOTE.get(result['scale']['status'])
    trial = {'job_id': job_id, 'scale': result['scale']['status'], 'furniture_outcome': furniture_summary(apartment_rooms),
             **({'pometki': pm} if (pm := pometki(panels, ids, result.get('ruki_bez_komnaty'))) else {}),       # правки человека у комнат — строками под планом (совет 107 § 1)
             **({'scale_note': {'ru': note[0], 'en': note[1]}} if note else {}), 'furniture': SCENE_FURNITURE[scene['status']] if scene else idle,
             'complete': all(r['furniture_state'] != 'pending' for r in apartment_rooms),
             'flags': sorted(set(result.get('flags') or []) | set(flags) | set(storey_flags) | set((scene or {}).get('flags') or [])
                             | ({'goods_unavailable'} if goods.down else set())
                             | ({OPENING_DROPPED} if any(g.get('poly_dropped') for g in rooms_geo.values()) else set())),
             **goods_meta(variants, ctx['money_en'] if 'money_en' in ctx else uk_money()),
             **({'dev_flat': ctx['dev_flat']} if ctx.get('dev_flat') else {}),
             'refused_rooms': [{'room_id': ids[id(x['room'])], 'code': x['code'], 'detail': x['detail']} for x in refused],
             'panels': [{'id': p['id'], 'title': p['title'],
                         **({'storey': storey_map[i]} if i in storey_map else {}),
                         # T-20261111-11: панель-часть дома (гараж) — своя подпись над планом вместо «Этаж N»
                         **(dict(zip(('titleRu', 'titleEn'), panel_part(p.get('title')))) if panel_part(p.get('title')) else {}),
                         # 2D-план — как прочитан (стены и проёмы панели не двигаются); правленая комната — исходные охват и контур
                         # (`plan`) и размер агента `edited` {w, d} (окошко правки показывает его)
                         'rooms': [{'id': ids[id(r)], 'src_id': r['id'], 'name': r.get('name'), 'kind': r['kind'], 'areaM2': r.get('areaM2'),
                                    'bbox': (r.get('plan') or {}).get('bbox') or r.get('bbox'),
                                    'contour': (r.get('plan') or {}).get('contour') or r.get('contour'), 'flags': r.get('flags') or [],
                                    # метка «~» и чем получена площадь («код» / «нейросеть» / «из общей» / «человек»): страница по ним берёт общую и пересчитывает
                                    **({'area_approx': r['area_approx']} if isinstance(r.get('area_approx'), bool) else {}),
                                    **({'area_by': r['area_by']} if isinstance(r.get('area_by'), str) and r['area_by'] else {}),
                                    **({'edited': r['edited']} if r.get('edited') else {})} for r in p['rooms']],
                         'openings': p.get('openings') or [], 'walls': p.get('walls') or [],
                         # мебель из ответа нейросети коробками (`tools/floorplan/korobki.py`; выключатель try-korobki.json — выкл, поля нет)
                         **mebel_plana(p),
                         **({'sheet': p['sheet']} if p.get('sheet') else {})} for i, p in enumerate(panels)],
             **source_meta(result)}
    room = rooms_geo.get(LIVING) or next(iter(rooms_geo.values()))
    out = {'room': room, 'rooms_geo': rooms_geo, 'apartment_id': '', 'plan': {}, 'apartment_rooms': apartment_rooms,
           'rooms_enabled': sorted(with_variant), 'variants': variants, 'sets': [], 'sofa_feed': feeds.get('диван', []), 'feeds': feeds,
           'rules': rules, 'incomplete_styles': [], 'quiz': quiz, 'trial': trial}
    imena_po_vidu(out)                                   # п.6: пустое имя → название вида комнаты, id человек не видит
    assert_public(out, shop_tokens(scene), goods=True)   # поймали — отказ, а не публикация
    return out


def source_meta(result: dict) -> dict:
    """Чертёж агента рядом с нашим планом (T-20261112-52): раскладка вырезов превью (`result.source.preview`) и страницы PDF.
    Саму картинку страница берёт ручкой тура `source?k=` — только по ключу агента; без превью — пусто (колонки чертежа нет)."""
    s = result.get('source') or {}
    pv = s.get('preview')
    if not pv:
        # превью нет (рамка панели не вышла или вырез меньше порога, `source_preview.MIN_SIDE_PX`): картинка-лист — страница покажет её целиком
        # (`index.html:trSrcMode`); PDF картинкой не показать — как раньше, колонки чертежа нет
        if str(s.get('mime') or '').startswith('image/') and s.get('imageW') and s.get('imageH'):
            return {'source': {'w': s['imageW'], 'h': s['imageH'], 'crops': [], 'pdf': False,
                               'pages': s.get('pages'), 'used': s.get('usedPages')}}
        return {}
    return {'source': {'w': pv['w'], 'h': pv['h'], 'crops': pv['crops'], 'pdf': s.get('mime') == 'application/pdf',
                       'pages': s.get('pages'), 'used': s.get('usedPages')}}


def write_atomic(path: str, data: dict) -> None:
    """Подменой: читатель (и сбой на полпути) не видит половину файла."""
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, path)


# РАКУРСЫ — В ДАННЫЕ ТУРА ПРИ СБОРКЕ (T-20261110-32, владелец 10.11 TG 806: тур «загрузился еле-еле»): как у /demo, страница берёт
# готовую пару варианта (`index.html:defaultCams`), а не перебирает точки в главном потоке при открытии (замер 10.11: 16 с у пустой
# спальни, 3,7 с у обставленной гостиной). Срок — меньше срока стадии сборки у конвейера и перевыпуска (`worker.Cfg.bundle_timeout_s` 180)
# ПАРАЛЛЕЛЬНО И К СРОКУ (T-20261111-23): тур aOv8 — 17 вариантов, один процесс 140 с при сроке 120 → ни одной пары. Теперь куски
# (`cams_par`) считают CAMS_JOBS процессов под общей очередью машины (`heavy_slot`, ядра = процессы); срок растёт с числом кругов
# (кусков на процесс), но не выходит за срок стадии (TRIAL_STAGE_TIMEOUT_S от конвейера и перевыпуска минус уже прошедшее и хвост):
# к сроку готовые пары идут в данные, остальные досчитает страница. Замер aOv8 — в отчёте T-23.
_T0 = time.monotonic()
CAMS_JOBS = 4               # процессов node (TRIAL_CAMS_JOBS; внутри чужого слота — не больше его HEAVY_SLOT_CORES)
CAMS_BASE_S = 20.0          # запуск и разбор страницы у каждого процесса
CAMS_ROUND_S = 30.0         # круг = по куску на процесс: вариант 8–16 с (aOv8, спальня без мебели дольше), под нагрузкой — больше
CAMS_MAX_S = 150.0          # без срока стадии (ручной запуск) — не дольше
CAMS_TAIL_S = 15.0          # после ракурсов: проверка публичности, итоговые строки, выход
CAMS_SLOT_GB = 1.0          # свободной памяти: замер aOv8 — пик дерева 0,36 ГБ на 4 процесса
CAMS_SLOT_WAIT_S = 30.0     # очередь машины дольше — считаем одним процессом без слота (как до T-23)


def cams_jobs() -> int:
    try:
        n = int(os.environ.get('TRIAL_CAMS_JOBS') or CAMS_JOBS)
    except ValueError:
        n = CAMS_JOBS
    held = os.environ.get('HEAVY_SLOT_CORES')    # уже внутри слота (ручной запуск под heavy-slot.sh) — его ядра
    if held and held.isdigit():
        n = min(n, int(held))
    return max(1, n)


def cams_budget(units: int, jobs: int, stage_s: float | None = None, elapsed: float = 0.0) -> float:
    """Срок подбора ракурсов, с: база + круги × CAMS_ROUND_S (≤ CAMS_MAX_S), но не дальше срока стадии минус прошедшее и хвост."""
    b = min(CAMS_MAX_S, CAMS_BASE_S + CAMS_ROUND_S * -(-max(units, 1) // max(jobs, 1)))
    if stage_s:
        b = min(b, stage_s - elapsed - CAMS_TAIL_S)
    return max(b, 0.0)


def _stage_s() -> float | None:
    try:
        return float(os.environ['TRIAL_STAGE_TIMEOUT_S'])
    except (KeyError, ValueError):
        return None


def _cams_run(path: str, skip: frozenset = frozenset()) -> str:
    """Куски → слот машины (ядра = процессы) → параллельный подбор к сроку. Очередь не дала слот за CAMS_SLOT_WAIT_S или модуля
    очереди нет — один процесс без слота (как до T-23). `skip` — id вариантов, чьи пары перенесены из прежней версии (`reuse_cams`):
    кусок, целиком из них, не считается."""
    import cams_par as CP
    root = os.path.abspath(os.path.join(HERE, '..', '..'))
    try:
        units = CP.units_of(root, path)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as e:
        return f'WARN:trial_cams: куски ракурсов не получены — ракурсы считает страница: {type(e).__name__}: {str(e)[:160]}'
    units = [u for u in units if not set(u) <= skip]
    if not units:
        return f'ракурсы окна в данных: все {len(skip)} перенесены из прежней версии (подбор не нужен)'
    jobs = min(cams_jobs(), len(units) or 1)
    budget = cams_budget(len(units), jobs, _stage_s(), time.monotonic() - _T0)
    if budget < CAMS_BASE_S:
        return f'WARN:trial_cams: на ракурсы не осталось срока стадии ({budget:.0f} с) — ракурсы считает страница'
    deadline = time.monotonic() + budget
    ops = os.path.abspath(os.path.join(HERE, '..', 'ops'))
    if ops not in sys.path:
        sys.path.insert(0, ops)
    try:
        import heavy_slot as HS
        cm = HS.heavy_slot('trial_cams', min_gb=CAMS_SLOT_GB, timeout=min(CAMS_SLOT_WAIT_S, budget / 3), cores=jobs,
                           cmd=f'trial_cams {os.path.basename(path)} ×{jobs}')
        try:
            import zamer_slot
            cm = zamer_slot.obertka('heavy-slot-cams', cm)      # Z183-zamer2: очередь ракурсов (и её отказ — до 30 с) → ozhidanie:* в папку задания (ZAMER_DIR)
        except Exception:  # noqa: BLE001
            pass
        with cm:
            return CP.cams(root, path, jobs, deadline - time.monotonic(), units=units)
    except ImportError:
        pass
    except Exception as e:                       # SlotTimeout и сбой очереди — не повод оставлять тур без ракурсов
        if type(e).__name__ != 'SlotTimeout':
            print(f'WARN:trial_cams: очередь машины: {type(e).__name__}: {str(e)[:120]}', flush=True)
    line = CP.cams(root, path, 1, deadline - time.monotonic(), units=units)
    return line + ' (без слота машины, одним процессом)'


# ПЕРЕНОС РАКУРСОВ ИЗ ПРЕЖНЕЙ ВЕРСИИ (T-20261112-92, автоперевыпуск туров после выкладки витрины): подбор пары — 82 из 83 с сборки
# тура (сухой прогон 12.11), 54 тура — ~75 мин на каждую выкладку. Пара зависит только от правил подбора (блок CAMFIT страницы),
# коробки комнаты и мебели варианта — правка движка (высота тумбы, свет, лента «Заменить») её не меняет. Поэтому у варианта
# хранится ключ этих входов (`v.cams_key`); совпал с прежней версией и пара там есть — пара переносится, подбор не идёт.
CAMS_FIELDS = ('cams', 'cam_level', 'cam_cover')


def camfit_sig(root: str | None = None) -> str:
    """Хеш правил подбора ракурсов — блок CAMFIT страницы, тот же срез, что исполняет `tools/flat3d/demo-cams.mjs`. Блока нет — ''."""
    root = root or os.path.abspath(os.path.join(HERE, '..', '..'))
    try:
        with open(os.path.join(root, 'tools', 'scout', 'flat215-demo', 'index.html'), encoding='utf-8') as f:
            html = f.read()
    except OSError:
        return ''
    a, b = html.find('// CAMFIT START'), html.find('// CAMFIT END')
    return hashlib.sha256(html[a:b].encode('utf-8')).hexdigest()[:16] if 0 <= a < b else ''


def _cams_geo(D: dict, v: dict):
    """Коробка комнаты варианта — правило `demo-cams.mjs:geoOf` (= `index.html:roomGeoOf`)."""
    rid = str(v.get('room_id') or 'living')
    rg = D.get('rooms_geo')
    if rg and rid in rg:
        return rg[rid]
    return D.get('room') if rid == 'living' or not rg else None


def cams_key(D: dict, v: dict, fit: str) -> str:
    """Ключ входов подбора пары варианта: правила (CAMFIT), «одна расстановка», коробка комнаты, сам вариант без ракурсов."""
    body = {k: x for k, x in v.items() if k not in CAMS_FIELDS and k != 'cams_key'}
    raw = json.dumps([fit, bool(D.get('one_layout')), _cams_geo(D, v), body], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]


def reuse_cams(path: str, old: dict | None, fit: str | None = None) -> set:
    """Ключи пар — всем вариантам файла; пары прежней версии с тем же ключом — переносятся. Общая пара комнаты (`one_layout`, без
    `cams_own`) — только если совпали ВСЕ варианты комнаты и их состав тот же. Правил подбора нет (`fit` пуст) — ничего не переносим.
    → id вариантов с перенесённой парой. Файл переписывается подменой."""
    fit = camfit_sig() if fit is None else fit
    with open(path, encoding='utf-8') as f:
        D = json.load(f)
    vs = D.get('variants') or []
    for v in vs:
        v['cams_key'] = cams_key(D, v, fit) if fit else ''
    got: set = set()
    if fit and old:
        prev = {str(v.get('id')): v for v in old.get('variants') or []}
        rooms: dict = {}
        for v in vs:
            rooms.setdefault(str(v.get('room_id') or 'living'), []).append(v)
        for rid, list_ in rooms.items():
            ok = [v for v in list_ if (p := prev.get(str(v.get('id')))) and p.get('cams_key') == v['cams_key']
                  and isinstance(p.get('cams'), list) and len(p['cams']) == 2]
            geo = _cams_geo(D, list_[0]) or {}
            if D.get('one_layout') and len(list_) > 1 and not geo.get('cams_own'):
                same = {str(p.get('id')) for p in prev.values() if str(p.get('room_id') or 'living') == rid} == {str(v.get('id')) for v in list_}
                ok = ok if len(ok) == len(list_) and same else []
            for v in ok:
                p = prev[str(v.get('id'))]
                v.update({k: p[k] for k in CAMS_FIELDS if k in p})
                got.add(str(v.get('id')))
        if got and old.get('cams_shared'):
            D['cams_shared'] = True
    tmp = f'{path}.reuse-{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(D, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, path)
    return got


def add_cams(path: str, tokens: list, runner=None, old: dict | None = None) -> str:
    """Пара ракурсов каждого варианта — в файл версии тем же подбором (`tools/flat3d/demo-cams.mjs` → `v.cams`), что у /demo,
    параллельно и к сроку (`_cams_run`). НЕ ВАЛИТ СБОРКУ: ни одной пары — версия без ракурсов (страница посчитает сама). Ракурсы
    дописаны (все или часть) — версия ещё раз проходит `assert_public`; не прошла — возвращаются прежние байты. → строка лога.
    `old` — прежняя версия (перевыпуск): пары с тем же ключом входов переносятся (`reuse_cams`), считаются только остальные."""
    note = ''
    with open(path, 'rb') as f:
        orig = f.read()
    try:
        reused = reuse_cams(path, old)
    except (OSError, ValueError) as e:            # перенос — ускорение, не условие: не вышел — считаем всё, как раньше
        reused, note = set(), f' · WARN перенос ракурсов: {type(e).__name__}: {str(e)[:120]}'
    if reused:
        note = f' · перенесено из прежней версии {len(reused)}' + note
    with open(path, 'rb') as f:
        mid = f.read()
    # откат — к перенесённым парам, если они есть (они из прежней проверенной версии), иначе к исходным байтам версии
    before = mid if reused else orig

    def restore():
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'wb') as f:
            f.write(before)
        os.replace(tmp, path)
    line = (runner or (lambda p: _cams_run(p, frozenset(reused))))(path)
    if line.startswith('WARN:') and mid == open(path, 'rb').read():
        restore()
        return line + note
    try:
        with open(path, encoding='utf-8') as f:
            assert_public(json.load(f), tokens, goods=True)
    except (OSError, ValueError, BundleRefused) as e:
        restore()
        return f'WARN:trial_cams: ракурсы сняты, версия — без них: {type(e).__name__}: {getattr(e, "detail", str(e))[:160]}'
    return line + note


# СТОРОЖ ЛЁГКИХ КОПИЙ (T-20261111-23): мебель тура подбирается из банков пробы, а копии (`tools/assets/runtime_mesh.py`) ночь делает
# только моделям вариантов /demo (`demo_rt.sh`). Тур aOv8: 4 модели гостиной без копии — браузер тянул исходники по 3,4–3,9 МБ
# (`lib/configurator/mesh-url.ts:meshUrl`). Сборка тура пишет такие модели в очередь ночи, ночь собирает и выкладывает их копии
# вместе с копиями витрины, а тур берёт новые записи таблицы витрины (`lib/trial/tour.ts:withNewCopies`).
RT_TABLE = os.path.expanduser('~/scout-scenes/flat3d-rt/runtime-meshes.json')
RT_QUEUE = os.path.expanduser('~/scout-scenes/rt-queue/trial.txt')


def rt_watch(path: str, table: str | None = None, queue: str | None = None) -> str:
    """Модели вариантов тура без лёгкой копии (обеих: 1024 и `-lite`) → в очередь ночи (без повторов) и строка лога сборки.
    Не валит сборку: сбой чтения — строка WARN."""
    table = table or os.environ.get('RT_MANIFEST') or RT_TABLE
    queue = queue or os.environ.get('RT_QUEUE') or RT_QUEUE
    try:
        assets = os.path.abspath(os.path.join(HERE, '..', 'assets'))
        if assets not in sys.path:
            sys.path.insert(0, assets)
        from runtime_mesh import demo_ids
        var, _ = demo_ids(path)
        with open(table, encoding='utf-8') as f:
            tab = json.load(f).get('meshes') or {}
    except Exception as e:  # noqa: BLE001 — сторож не валит сборку, но молчать нельзя
        return f'WARN:trial_rt: сторож лёгких копий не сработал: {type(e).__name__}: {str(e)[:160]}'
    miss = [m for m in var if not ((tab.get(m) or {}).get('size') and (tab.get(m) or {}).get('size-lite'))]
    if not miss:
        return f'лёгкие копии моделей тура: {len(var)} из {len(var)}'
    try:
        os.makedirs(os.path.dirname(queue), exist_ok=True)
        have = set(open(queue, encoding='utf-8').read().split()) if os.path.exists(queue) else set()
        new = [m for m in miss if m not in have]
        if new:
            with open(queue, 'a', encoding='utf-8') as f:
                f.write(''.join(f'{m}\n' for m in new))
        where = f'в очередь ночи {len(new)} новых ({queue})'
    except OSError as e:
        where = f'очередь не записана: {type(e).__name__}'
    return (f'WARN:trial_rt: без лёгкой копии {len(miss)} из {len(var)} моделей тура (браузер берёт исходник 3–10 МБ): '
            f'{" ".join(miss[:8])} — {where}')


def load_old(path: str | None) -> dict | None:
    """Прежняя версия для переноса ракурсов (`--old`): нет пути / нет файла / не читается / не данные тура → None (считаем всё, как раньше). Перенос — ускорение, не условие."""
    if not path:
        return None
    try:
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get('variants'), list) else None


def feeds_line(stats: dict) -> str:
    """Строка журнала сборки: товаров в лентах по позициям и `feeds_short` (позиция → стиль → n, где меньше 20)."""
    return 'feeds ' + json.dumps(stats.get('feeds') or {}, ensure_ascii=False) + ' feeds_short ' + \
        json.dumps(stats.get('feeds_short') or {}, ensure_ascii=False)


def _arg(args: list, name: str) -> str | None:
    if name not in args:
        return None
    i = args.index(name)
    val = args[i + 1]
    del args[i:i + 2]
    return val


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ['--cache-images']:          # ночной шаг `trial_images` (и разовая докачка): плитки товаров банков пробы
        cache_bank_images(dry='--dry' in args, queue=IMG_QUEUE)
        return 0
    scene_path, parts_path, out = _arg(args, '--scene'), _arg(args, '--parts'), _arg(args, '--out')
    release = [x for x in (_arg(args, '--release') or '').split(',') if x]
    old_path = _arg(args, '--old')                 # прежняя СОБРАННАЯ версия этого же задания (конвейер тура): её пары ракурсов с тем же ключом входов переносятся (R1, tour-speed-01)
    cams = '--no-cams' not in args                 # версия не для страницы (проверка / промежуточная пересборки) — без ракурсов
    if not cams:
        args.remove('--no-cams')
    walls_only = '--walls-only' in args            # итоговая версия без стадий мебели (путь Этажей): комнаты «ждут подтверждения», не «подбираются»
    if walls_only:
        args.remove('--walls-only')
    if len(args) != 2:
        print(__doc__)
        return 0
    job_id, result_path = args
    result = json.load(open(result_path, encoding='utf-8'))
    scene = json.load(open(scene_path, encoding='utf-8')) if scene_path else None
    parts = json.load(open(parts_path, encoding='utf-8')) if parts_path else []
    stats: dict = {}
    try:
        data = build(job_id, result, scene, parts=parts if isinstance(parts, list) else [parts], release=release, stats=stats, walls_only=walls_only)
    except BundleRefused as e:
        print(json.dumps({'refusal': e.code, 'detail': e.detail}, ensure_ascii=False))
        return 2
    if out:
        import build_stamp as BS                    # метка правил сборщика — проверка «демо = туры» (T-20261112-92)
        data['build'] = BS.stamp()
        write_atomic(out, data)
        if cams:
            print(add_cams(out, shop_tokens(scene), old=load_old(old_path)), flush=True)   # до итоговой строки: конвейер читает последнюю
            print(rt_watch(out), flush=True)                       # версия для страницы — её модели без копии в очередь ночи
        print(feeds_line(stats), flush=True)
        print(json.dumps({'ok': True, 'rooms': list(data['rooms_geo']), 'variants': len(data['variants'])}, ensure_ascii=False))
    else:
        json.dump(data, sys.stdout, ensure_ascii=False, separators=(',', ':'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
