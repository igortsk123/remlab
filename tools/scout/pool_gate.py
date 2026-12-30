#!/usr/bin/env python3
"""Ворота пула подбора и порог качества обогащения — ОДНО место (план mesh-14, 21.10).

ЗАЧЕМ. Порог «quality ≥ 0.65» жил шестью копиями SQL (`cutout_sync`, `candidates`, `mesh_queue`, `compose2`,
`pipeline_funnel`), и все сравнивали НЕ ТО: `product_enrichment.quality` — `real`, а литерал 0.65 — `numeric`;
`0.65::real` хранится как 0.6499999…, и `0.65::real >= 0.65` даёт false. Товары с оценкой ровно 0.65 молча выпадали
из пула подбора (377 активных на 21.10) и из хеширования фото (23 из 176 вечных stale). Сравнение — по округлённому
до сотых значению: оценка обогащения дискретна с шагом 0.05, округление ничего не сдвигает, кроме самой границы.

  python3 pool_gate.py --selftest
"""
import sys

MIN_QUALITY = 0.65


def quality_ok(col: str = 'e.quality') -> str:
    """SQL-условие «качество обогащения не ниже порога», включительно."""
    return f'round({col}::numeric, 2) >= {MIN_QUALITY}'


def enrichment_current(col: str = 'e.enrichment_status') -> str:
    """SQL-условие «обогащение актуально» (Z186). `stale` (сменились текст/размеры/фото/параметры) и `pending` (ещё не обогащали) — НЕ актуально,
    как и нет строки обогащения. Нужна НОВОЙ генерации (спрос мешей, задания, выдача на Salad): платить за 3D по старому описанию нельзя.
    В `POOL_SQL` (вырезка, хеширование фото) не входит — они читают фото, а не обогащение, и должны идти и пока обогащение переделывается."""
    return f"coalesce({col}, 'none') = 'current'"


# Z191 п.2 · ворота «плохое и устаревшее фото не уходит в НОВУЮ генерацию». ОДНО правило для постановки заданий (`mesh_scheduler`) и выдачи на Salad
# (`mesh_queue.export`). Ничего нового не придумано: вердикты выносит `photo_fit.verdict_from_metrics` (в `photo_assessment.verdict`), порог кадра — `min_cut_side_px`
# из `rules/mesh-photo.json` (512, TG 1894), хеш — тот же SHA-256 байтов фото (`photo_hash`). Уже стоящие и готовые задания/модели не трогаются — задержанное просто не уходит.
PHOTO_BAD_VERDICTS = ('collage', 'bad_cutout', 'tiny_object', 'photo_too_small')   # вердикты маски: коллаж, фон не отделён, предмет крошечный, вырезка мала
PHOTO_WAIT_MASK = ('net_hesha', 'net_maski')                                       # «ждёт маску»: нет хеша текущего фото / нет оценки маски — отдельная строка отчёта, платного нет


def photo_hold_reason(key_sha, cur_sha, assessed, verdict, frame_wh, min_frame=None, same_pic=None):
    """Причина, по которой задание НЕ уходит в новую генерацию, или None (пускаем). Чистая функция: тот же вход — тот же ответ, базы нет.
    key_sha — хеш фото в ключе задания/спросе; cur_sha — хеш фото в карточке (`product_photo_current`); assessed — есть ли оценка маски на cur_sha;
    verdict — её вердикт; frame_wh — (ширина, высота) кадра из метрик оценки; min_frame — порог короткой стороны кадра (None — не проверять).
    Порядок: хеш → маска → вердикт → кадр; первая сработавшая причина — главная."""
    if not cur_sha:
        return 'net_hesha'                       # хеша текущего фото в карточке нет — сравнить не с чем, оценки нет
    if key_sha and key_sha != cur_sha and not (same_pic and same_pic(key_sha, cur_sha)):
        return 'hesh_ne_tot'                     # задание/спрос по ДРУГОМУ фото, чем в карточке сейчас — устарело
    # same_pic(a, b) → bool (Z450): байты разные, а картинка та же (divan.ru CDN пережимает на лету — у 61 % ссылок байты плавают, замен 0) — не «устарело».
    # Нет хеша картинки у любой стороны — False (закрыто, как до правила); None — прежнее поведение (сравнение только sha).
    if not assessed:
        return 'net_maski'                       # маска для текущего фото не считалась — «ждёт маску»
    if verdict in PHOTO_BAD_VERDICTS:
        return verdict
    if verdict != 'ok':
        return 'verdikt_' + (verdict or 'pust')   # любой иной, не «ok» (в том числе будущие) — не пускаем
    try:
        w, h = int(frame_wh[0]), int(frame_wh[1])
    except (TypeError, ValueError, IndexError):
        return None                              # размер кадра не записан — кадр по вердикту уже оценён, придумывать нечего
    if min_frame and min(w, h) < int(min_frame):
        return 'kadr_mal'
    return None


def current_skus(rows: dict, current: set) -> tuple[dict, dict]:
    """Разбор спроса: {sku: v} → (оставить, отложено); отложены те, кого нет в `current`. Чистая функция — для теста без базы."""
    keep = {k: v for k, v in rows.items() if k in current}
    return keep, {k: v for k, v in rows.items() if k not in current}


# Пул подбора: всё, что ТЕОРЕТИЧЕСКИ может попасть в сет (роль, активен, в наличии, фото и цена, активное обогащение
# с качеством не ниже порога). Его режет вырезка (`cutout_sync`), его считает воронка (`pipeline_funnel`).
POOL_SQL = (" from products p join product_enrichment e using (shop_mid, external_id)"
            " where p.cat_role is not null and p.status='active' and p.in_stock"
            " and p.image_url is not null and p.price_rub is not null"
            f" and e.status='active' and e.payload is not null and {quality_ok('e.quality')} ")


def _selftest() -> int:
    bad = 0

    def ok(name: str, cond: bool) -> None:
        nonlocal bad
        print(('  ✓ ' if cond else '  ✗ ') + name)
        bad += 0 if cond else 1

    ok('порог сравнивается по округлённому numeric (real 0.65 = 0.6499999… не теряется)',
       quality_ok('x.q') == 'round(x.q::numeric, 2) >= 0.65')
    ok('пул подбора несёт ту же границу', quality_ok('e.quality') in POOL_SQL and '>= 0.65' not in
       POOL_SQL.replace(quality_ok('e.quality'), ''))
    # округление до сотых не сдвигает соседние ступени оценки (шаг 0.05)
    ok('0.60 не проходит, 0.65 и 0.70 проходят (как в базе: real → round 2)',
       [round(float(f'{v:.7f}'), 2) >= MIN_QUALITY for v in (0.6000000238, 0.6499999762, 0.6999999881)] == [False, True, True])
    print(f'pool_gate selftest: ошибок {bad}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(_selftest() if '--selftest' in sys.argv else 0)
