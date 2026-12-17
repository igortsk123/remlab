"""Одношаговый вход листа (T-20261126-98/4, Fable otvet-5): весь вход одним вызовом `run(sheet, flags=None)`.

Что делает по порядку (каждый шаг включает только явный набор флагов, по умолчанию ВЫКЛ):
  0. доворот повёрнутого листа      deskew (flags['deskew']; главный угол линий 1,5…30° → поворот, угол в паспорт `source.inputDeskewDeg`;
                                    меняет геометрию → шаг 'deskew' в inputTransform; после него rect не применяется)
  1. выпрямление по линиям         rect   (flags['rect']; меняет геометрию → шаг 'rectify' в inputTransform)
  2. чистка фона скана             bg     (flags['bg'])
  3. снятие сетки «в клетку»       grid   (flags['grid'])
  4. усиление бледных линий        lines  (flags['lines'])
  5. вырезка нашей квартиры        cut    (flags['cut']; меняет геометрию → шаг 'crop')
Флаги — ЯВНЫЙ набор `flags` = {'rect','bg','grid','lines','cut',…: bool}; окружение (os.environ, FP_*) НЕ читается нигде (убрано 17.12.2026, Z26 п.25),
поэтому в службе с потоками параллельные вызовы с разными наборами не влияют друг на друга. Нет набора (flags=None) — всё выкл.
Прозрачность: вырезка заливает всё вне квартиры белым (не прозрачным: дальше конвейер работает с RGB-листом без альфа-канала).
Результат — один объект: {'sheet': PIL RGB, 'ops': [...], 'steps': [...геометрия для обратного преобразования...], 'cut': {...}}.
Любой сбой шага — лист как был (чистка и вырезка уже ловят свои исключения). Выключено всё — тот же объект листа, ops == [], steps == [].
Обратное преобразование ответа нейросети на исходный лист — `apartment_cut.source_point(steps, x, y)`."""
import apartment_cut
import cleanup

def _quarter(sheet, scorer):
    """шаг «четверть оборота» (до всех остальных): → (лист, ops, steps, k). Не применён (текста мало / исходный не хуже) — лист как был, без записи; сбой — лист как был + {'op':'quarter','fail':причина} в steps."""
    import cv2
    import numpy as np
    import quarter_turn
    from PIL import Image
    try:
        bgr = cv2.cvtColor(np.asarray(sheet.convert('RGB')), cv2.COLOR_RGB2BGR)
        out, info = quarter_turn.quarter_turn(bgr, scorer)
    except Exception as e:  # noqa: BLE001 — сбой шага: лист как был, но НЕ молча (T-171/quarter-otkaz): причина в steps
        return sheet, [], [{'op': 'quarter', 'fail': '%s: %s' % (type(e).__name__, ' '.join(str(e).split())[:120])}], None
    if out is None:
        return sheet, [], [], None
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB)), ['quarter'], [{'op': 'quarter', 'k': info['k'], 'turn': info['turn'], 'H': info['H']}], info['k']


def quarter_report(step_lists) -> dict:
    """счёт шага quarter по прогону: step_lists — `steps` (или `source['inputTransform']`) каждого листа → {'пропущено': N, 'нет оценщика': n, 'сбоев': M, 'причины сбоев': {текст: сколько}}"""
    skipped, fails = 0, {}
    for steps in step_lists:
        for s in steps or []:
            if s.get('op') != 'quarter':
                continue
            if 'skip' in s:
                skipped += 1
            if 'fail' in s:
                fails[s['fail']] = fails.get(s['fail'], 0) + 1
    return {'пропущено': skipped, 'нет оценщика': skipped, 'сбоев': sum(fails.values()), 'причины сбоев': fails}


def run(sheet, flags=None, scorer=None):
    """PIL RGB → {'sheet', 'ops', 'steps', 'cut', 'deskew_deg', 'quarter_k'}; flags=None — всё выкл (окружение не читается).
    scorer(k, img_bgr) → оценка поворота k по OCR (нужен только шагу quarter; флаг без оценщика — лист не меняется, в steps {'op':'quarter','skip':'нет оценщика'})."""
    flags = flags or {}
    q_ops, q_steps, q_k = [], [], None
    if flags.get('quarter'):
        if scorer is None:
            q_steps = [{'op': 'quarter', 'skip': 'нет оценщика'}]      # флаг включён, а OCR-оценщика нет: лист не меняем, но пропуск виден (молчаливый отказ запрещён)
        else:
            sheet, q_ops, q_steps, q_k = _quarter(sheet, scorer)
    sheet, ops, steps = cleanup.clean_sheet_steps(sheet, flags)
    ops, steps = list(q_ops) + list(ops), list(q_steps) + list(steps)
    if flags.get('quarter') and flags.get('quarter_after') and scorer is not None and q_k is None and 'deskew' in ops \
            and not any(s.get('op') == 'quarter' and 'fail' in s for s in q_steps):
        # T-171/k6-zashchita (Fable otvet-48): первый проход четверти шёл на ещё наклонном листе — OCR на нём плохо читает при любом k (ekb-14444966: 43 против 61, ×2 не набрано);
        # второй проход — на довёрнутом листе, только если доворот сработал и первый проход не повернул. Шаг — в конец steps (порядок применения; source_point разворачивает с конца)
        sheet, q2_ops, q2_steps, q_k = _quarter(sheet, scorer)
        ops, steps = list(ops) + list(q2_ops), list(steps) + list(q2_steps)
    sheet, cut = apartment_cut.cut_sheet(sheet, flags)
    if cut.get('status') == 'cut':
        ops = list(ops) + ['cut']
        steps = list(steps) + [{'op': 'crop', **cut['transform']}]
    deg = next((s['angle_deg'] for s in steps if s.get('op') == 'deskew' and 'angle_deg' in s), None)      # запись «защита доворота сработала» ({'op':'deskew','skip':…}) угла не несёт
    return {'sheet': sheet, 'ops': ops, 'steps': steps, 'cut': cut, 'deskew_deg': deg, 'quarter_k': q_k}
