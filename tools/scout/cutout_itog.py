"""Честный итог ночного шага вырезки (Z4399, №7 цель 1; по разбору Z4389 § 5 п.1).

БЫЛО: при `CUTOUT_DAILY_MAX=0` (ночью так — refresh_daily.sh, решение владельца 29.08) `todo(0)` отдаёт пустой список, и шаг печатал
«вырезки актуальны — считать нечего». Это неправда: сотни товаров стоят без маски, тысяча молча встаёт, в утренней сводке об этом ни слова.
СТАЛО: лимит 0 (или лимит меньше очереди) и есть ждущие → честная строка в журнал и строка `DIGEST:!` (важное в утреннюю сводку,
`refresh_digest.py:94`). Поведение вырезки НЕ меняется: кого брать и сколько — прежнее; здесь только слова и счёт.

Модуль без torch и без базы: чистые функции, проверяются тестом в CI (`tools/scout/tests/test_cutout_itog.py`); `cutout_sync.py`
(тянет torch через preprocess) только вызывает их.
"""


def sql_ozhidayut(assessor_version: str, q) -> str:
    """Сколько товаров без оценки текущей версии (те же условия, что у `cutout_sync.todo`, но БЕЗ лимита) и сколько из них в спросе мешей.
    q — экранирование строки из cutout_sync. Один запрос, две цифры через разделитель."""
    return (
        "select count(*), count(*) filter (where exists (select 1 from mesh_demand d where d.sku = c.sku and d.status = 'wanted')) "
        "  from product_photo_current c "
        "  join products p on p.shop_mid||':'||p.external_id = c.sku "
        " where c.source_sha is not null "
        "   and not exists (select 1 from photo_assessment a "
        f"      where a.source_sha = c.source_sha and a.assessor_version = {q(assessor_version)})")


def razobrat(rows):
    """Строка ответа db() → (ждут, из них в спросе мешей) или None, если ответ не похож на две цифры."""
    try:
        r = rows[0]
        return int(r[0]), int(r[1])
    except (IndexError, TypeError, ValueError):
        return None


def ozhidayut(n_vzyato: int, daily_max: int, assessor_version: str, db, q) -> tuple:
    """(ждут вырезки всего | None, из них в спросе мешей | None). Считаем только когда это нужно: ничего не взято (лимит 0 или правда пусто)
    или лимит уперся в очередь; иначе todo уже отдал всех — ждут ровно столько, сколько взято. db(sql) → строки, q — экранирование.
    Сбой счёта ночь не валит: печатает WARN и отдаёт (None, None) — итог тогда скажет «не знаю», а не «актуальны»."""
    if 0 < n_vzyato < daily_max:
        return n_vzyato, None
    try:
        r = razobrat(db(sql_ozhidayut(assessor_version, q)))
    except Exception as e:  # noqa: BLE001 — счёт нужен только для честной строки
        print(f'WARN:cutout: не посчитала ждущих вырезки ({type(e).__name__}: {str(e)[:100]})', flush=True)
        return None, None
    return r if r else (None, None)


def itog(daily_max: int, zhdut, v_sprose, vzyato: int) -> list:
    """Строки итога шага.
    daily_max — лимит за ночь; zhdut — сколько всего ждут вырезки (None — не считали); v_sprose — из них в спросе мешей (None — неизвестно);
    vzyato — сколько взято в работу этой ночью (len(todo)). Пусто — ничего добавлять не надо, печатает сам прогон."""
    sp = '' if v_sprose is None else f', из них в спросе мешей {v_sprose}'
    if zhdut is None:
        if vzyato > 0:
            return []
        if daily_max > 0:           # лимит есть и ничего не нашлось — очередь правда пуста
            return ['вырезки актуальны — считать нечего']
        # лимит 0 и счёт не удался: «актуальны» не утверждаем (это и была ложь), говорим, что не знаем
        return [f'WARN:cutout: вырезка выключена лимитом {daily_max}, сколько ждут — посчитать не удалось; «актуальны» не утверждаю']
    if vzyato == 0:
        if zhdut == 0:
            return ['вырезки актуальны — считать нечего']
        # ничего не взято, а ждут: вырезка выключена лимитом (0) — «актуальны» здесь было бы неправдой
        return [f'вырезка выключена лимитом {daily_max}: ждут {zhdut}{sp}',
                f'DIGEST:!вырезка гостиной выключена лимитом {daily_max}: без маски стоят {zhdut} товаров{sp} — это не «актуальны»']
    if zhdut > vzyato:
        ostalos = zhdut - vzyato
        return [f'вырезка ограничена лимитом {daily_max}: взято {vzyato}, ждут ещё {ostalos}',
                f'DIGEST:вырезка ограничена лимитом {daily_max}: ждут ещё {ostalos} товаров без маски']
    return []       # лимит не меньше очереди — как было
