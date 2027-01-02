#!/usr/bin/env python3
"""Правила цепочки каталога — ЧИСТЫЕ функции, пригодные к проверке без базы и сети.

ЗАЧЕМ ОТДЕЛЬНЫЙ МОДУЛЬ (владелец 13.10: «тесты на ожидаемую бизнес-логику»). Правила цепочки
жили внутри длинных скриптов, которые при импорте СРАЗУ начинают платный прогон — проверить их
было нечем, и за зелёными тестами месяцами пряталась неработающая ступень. Правило, вынесенное
сюда, проверяется одной строкой и ровно тем же кодом, который работает в бою.

Сюда переезжает только то, что можно посчитать БЕЗ внешнего мира: отбор, предикаты, пороги.
Всё, что требует живых данных, проверяется сторожами и шагом `tests_chain.py --live`.
"""
from __future__ import annotations

import json
import os

# ФОТО РЕАЛЬНО СКАЧАЛОСЬ (план conv-05, ADR-0261). Поле пишет ОДИН писатель — `img_alive.py --sync-db`;
# здесь — единственная формулировка правила для SQL всех потребителей (оценка стиля, очередь моделей,
# отбор в комплекты, пул замен). NULL = «не проверяли» — не блокирует (новинки не теряем), считается в отчёте.
PHOTO_OK_SQL = "coalesce(p.photo_alive, true)"

ZHIVOE_RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'zhivoe.json')


def alive_sql(fresh_days: int | None = None) -> str:
    """«ЖИВОЙ ТОВАР» — ОДНО условие для всех отборов каталога (Z4591, №7 цель 1; отчёт Z4574: в каталоге 40 909 active, живых 33 018 = 80,7 %).
    Живой = `active` И в наличии И есть адрес фото (HD, иначе превью) И фото не мертво по базе (`PHOTO_OK_SQL`: NULL = не проверяли — не блокирует).
    `fresh_days` — свежесть фида (`last_seen` не старше N суток): по умолчанию None = НЕ проверяем (срок даст задача про основу фида). Псевдоним таблицы — `p`.
    Мёртвое съедает хеш, вырезку и деньги на модели — поэтому очередь меша и отбор пачек берут ТОЛЬКО это условие, а не своё `p.in_stock`."""
    cond = ("p.status = 'active' and p.in_stock and coalesce(nullif(p.image_url_hd, ''), nullif(p.image_url, '')) is not null "
            f"and {PHOTO_OK_SQL}")
    if fresh_days is not None:
        cond += f" and p.last_seen >= current_date - {int(fresh_days)}"
    return cond


def vitrina_tolko_zhivoe(path: str | None = None) -> bool:
    """Рубильник `rules/zhivoe.json:vitrina` — места, влияющие на витрину и подбор (compose2, demo_fill, lk_thumbs), берут `alive_sql()` только при true.
    По умолчанию ВЫКЛ (включает директор); файла нет или он битый — ВЫКЛ (как было)."""
    try:
        with open(path or ZHIVOE_RULES, encoding='utf-8') as f:
            return json.load(f).get('vitrina') is True
    except (OSError, ValueError, AttributeError):
        return False


def zhivoe_ili_kak_bylo(old_sql: str, path: str | None = None) -> str:
    """Условие витрины/подбора: рубильник вкл → `alive_sql()`, выкл → прежний текст `old_sql` без изменений."""
    return alive_sql() if vitrina_tolko_zhivoe(path) else old_sql


def products_shown_sql() -> str:
    """Условие «товар `products p` можно показать» ОДНОЙ формулировкой для потребителей роли (коробки /try, `korobki.py`; как у комнат `room_catalog.shown_where`):
    в наличии, роль есть, есть адрес фото (HD, иначе превью) и оно не мертво (`PHOTO_OK_SQL`: NULL = не проверяли — не блокирует). Псевдоним таблицы — `p`.

    И `status = 'active'` (Z87, 26.12, диван тура №4 без названия, фото и магазина): карточку товара для страницы строит `catalog_media.media()`, а он называет «ушёл»
    (`state = gone`) всё, что не `active` — товар, выпавший из фида (`archived`), но ещё `in_stock` по странице магазина. Отбор без этого условия ставил в комнату модель такого
    товара, а карточка к ней не прикреплялась: в списке строка «Диван · 220×90 см» без цены и «В магазин», не в сумме, «Заменить» отказывает (422 bad_item).
    Условие показа и условие карточки — ОДНО: что отбор может взять, то карточка и покажет (`availability()` ниже читает ту же запись)."""
    return f"{alive_sql()} and p.cat_role is not null"


def availability(media: dict | None) -> str:
    """Наличие в ТРИ состояния (план conv-09, Codex 13.10) по записи `catalog_media.media()`:
    `available` · `unavailable` (нет в каталоге или снят) · `unknown` (фид магазина не приехал — «не знаю»).
    Стоящий товар при `unknown` не снимаем; новую замену при `unknown` не берём."""
    if not media:
        return 'unavailable'
    st = media.get('state')
    return 'available' if st == 'available' else 'unknown' if st == 'unknown' else 'unavailable'


def photo_ok(photo_alive: bool | None) -> bool:
    """То же правило для Python: только явный приговор «мертво» исключает товар."""
    return photo_alive is not False


def twin_scores_sql(room: str) -> str:
    """Оценки стиля, уже лежащие в базе у товаров ОДНОЙ комнаты `room_catalog` (T-20261105-34/2).

    `product_style_scores` — одна строка на товар (общая у гостиной и комнат: спальня берёт оценку гостиной у
    близнеца модели). Раньше выборка соединялась с `room_catalog` без комнаты: товар спальни и прихожей давал две
    строки, а строки чужой комнаты попадали в словарь «уже оценено». Теперь — только товары своей комнаты, без дублей
    (`exists`, а не `join` + distinct: строка оценки одна на товар, сколько бы комнат его ни показывали)."""
    if not room.isascii() or not room.replace('_', '').isalpha():
        raise ValueError(f'комната {room!r}: ожидается имя вида bedroom/hall')
    return ("select s.shop_mid, s.external_id, s.scores, s.universal, s.src from product_style_scores s"
            " where exists (select 1 from room_catalog c where c.shop_mid = s.shop_mid"
            f" and c.external_id = s.external_id and c.room = '{room}')")


def daily_todo(todo: list, limit: int | None) -> list:
    """Дневная добивка: потолок считается от НЕСОСЧИТАННЫХ, а не от начала списка.

    До 11.10 лимит резал начало пула, а начало пула давно в кэше: `--limit 300` на полном кэше
    давал «скорить 0», и дневной шаг стиль-скоринга месяцами не добивал ничего, рапортуя «ок».
    Отсюда правило: на вход подаётся УЖЕ отфильтрованный список несосчитанных, лимит только
    ограничивает его длину.
    """
    if not limit or limit <= 0 or len(todo) <= limit:
        return todo
    return todo[:limit]
