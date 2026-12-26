"""Срок «вниз» (Z120, план устойчивости /try, слабое место 2 и совет советника § 4): один крайний час на весь вызов агента, который знают все вложенные шаги.

Раньше сроки были вложены друг в друга и не знали друг о друге: весь раннер — 600 с, внутри вызовы по очереди учёток без срока, потом API со своими 570 с «от своего старта».
Первая учётка падала через 4 минуты — вторая и API начинали поздно, и их убивал внешний срок: в журнале «агент не дал ответа», деньги за убитый вызов — без записи.

Теперь раннер при запуске агента ставит в окружение `TRIAL_OPUS_DO` — время (секунды Unix), когда его убьют. Вложенные шаги его читают:
  • `uchetki.run_claude` — не начинает следующую учётку, если осталось меньше `srok_min_uchetke_s` (rules/uchetki.json): сразу дальше, на API;
  • `api_opus.vyzov` — срок потока `min(srok_s, осталось − srok_zapas_s)`; осталось меньше `srok_min_api_s` — вызова нет (деньги не тратим на заведомо убитый ответ).
Нет переменной (экзамены, мерки, прежний снимок) — всё как было: `ostalos()` даёт None.
"""
from __future__ import annotations

import os
import time

ENV = 'TRIAL_OPUS_DO'


def env_agenta(srok_s: float, nachalo: float | None = None) -> dict:
    """Добавка окружения агента: крайний час = начало + срок раннера. Для `_env(ctx, **…)` раннера."""
    t0 = time.time() if nachalo is None else nachalo
    return {ENV: '%.1f' % (t0 + float(srok_s))}


def ostalos(env=None, now: float | None = None) -> float | None:
    """Сколько секунд осталось до крайнего часа; None — часа нет или он не число (тогда срок не ограничиваем — как до Z120). Просрочено — 0."""
    env = os.environ if env is None else env
    raw = env.get(ENV)
    if not raw:
        return None
    try:
        do = float(raw)
    except (TypeError, ValueError):
        return None
    if do != do or do in (float('inf'), float('-inf')):          # NaN/inf — не срок
        return None
    return max(0.0, do - (time.time() if now is None else now))
