#!/usr/bin/env python3
"""Учёт стоимости запросов OpenAI и ДНЕВНОЙ ЛИМИТ (решение владельца 17.08: «не более $5 в день на все
модели, скажу если поднять»).

- `log_spend(model, usage, n, note, batch=False)` — токены каждого ответа → openai-spend.jsonl, доллары
  по rules/openai_prices.json (за 1M токенов; Batch API ×0.5). Нет цены модели → cost_usd=null и
  консервативная оценка по fallback_per_request_usd (лимит считает ХУДШИЙ случай, не выдумывает дешёвое).
- `spent_today()` — сумма за сегодня (UTC-дата сервера).
- `allow(model, n_req, batch, note)` — гейт ПЕРЕД отправкой: если потрачено + оценка партии > лимита →
  пишет причину, шлёт алерт в TG (alert.sh) и возвращает False; вызывающий обязан НЕ отправлять.
- CLI: `openai_budget.py --report [days]` (по дням/моделям), `--check <model> <n> [--batch]`.

Файл-рубильник openai.off (refresh_daily/enrich_wait) — отдельный уровень: он вообще выключает платные шаги.

Журнал — ОДИН, в tools/scout ОСНОВНОЙ копии (`env_keys.shared`, T-20261105-52): прогон из worktree пишет туда же, и дневной
лимит видит его расход (раньше журнал ложился рядом со скриптом в worktree, лимит его не считал).
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import env_keys  # noqa: E402
import paid_control as PC  # noqa: E402
SPEND_LOG = env_keys.shared('openai-spend.jsonl', HERE)
PRICES = os.path.join(HERE, 'rules', 'openai_prices.json')


def _cfg() -> dict:
    try:
        return json.load(open(PRICES, encoding='utf-8'))
    except Exception:
        return {'daily_cap_usd': 5.0, 'models': {}, 'fallback_per_request_usd': 0.10}


def _az() -> dict:
    """Правила канала Azure (`rules/enrich-azure.json`, Z1646): тариф, потолок дня, оценка запроса. Нет файла/модуля — {}."""
    try:
        import azure_channel
        return azure_channel.rules()
    except Exception:  # noqa: BLE001 — учёт не должен падать из-за правил канала
        return {}


def price_of(model: str, pt: int, ct: int, batch: bool = False, channel: str | None = None) -> float | None:
    if channel == 'azure':      # тариф Azure — из правил канала; null → цену не выдумываем (None → консервативная оценка)
        p = _az().get('prices') or {}
        if p.get('input_per_1m') is None or p.get('output_per_1m') is None:
            return None
        return round(pt / 1e6 * float(p['input_per_1m']) + ct / 1e6 * float(p['output_per_1m']), 6)
    m = (_cfg().get('models') or {}).get(model)
    if not m or m.get('input_per_1m') is None or m.get('output_per_1m') is None:
        return None
    k = 0.5 if batch else 1.0
    return round(k * (pt / 1e6 * float(m['input_per_1m']) + ct / 1e6 * float(m['output_per_1m'])), 6)


def estimate_request(model: str, batch: bool = False, channel: str | None = None) -> float:
    """Оценка ОДНОГО запроса до отправки: типовые токены модели из конфига (typical_prompt/typical_output),
    иначе fallback_per_request_usd (консервативно). Канал azure — тот же типовой размер запроса, тариф и запасная оценка из `rules/enrich-azure.json`."""
    c = _cfg(); m = (c.get('models') or {}).get(model) or {}
    pt, ct = m.get('typical_prompt_tokens'), m.get('typical_output_tokens')
    if channel == 'azure':
        # Z1661: типовой запрос канала — по журналу расхода (≈11,3k входа, ≈0,5k выхода на ОДИН вызов; прежние 4k/1,2k занижали вход втрое), в правилах канала. Цена: тариф Azure, а пока он не внесён —
        # тариф той же модели в openai_prices.json как ДОПУЩЕНИЕ для оценки (в журнал расход всё равно идёт без цены); нет и его — запасная оценка на запрос.
        t = _az().get('typical_request') or {}
        if t.get('prompt_tokens') and t.get('output_tokens'):
            tp, tc = int(t['prompt_tokens']), int(t['output_tokens'])
            p = price_of(model, tp, tc, batch, 'azure')
            if p is None:
                p = price_of(model, tp, tc, batch, None)
            if p is not None:
                return p
    if pt and ct:
        p = price_of(model, int(pt), int(ct), batch, channel)
        if p is not None:
            return p
    if channel == 'azure':
        return float(_az().get('fallback_per_request_usd') or c.get('fallback_per_request_usd') or 0.10)
    return float(m.get('fallback_per_request_usd') or c.get('fallback_per_request_usd') or 0.10)


def log_otpravka(model: str, povtor: int, ishod: str, ushlo: bool, channel: str | None = 'azure') -> None:
    """Z2786: строка журнала расхода на КАЖДУЮ неудавшуюся отправку канала (429/5xx, таймаут, обрыв) — поле `povtor` = номер попытки с 0, `ishod` — что случилось.
    Ушло и ответа нет (таймаут/обрыв) — `est_usd` по оценке запроса (платить могли); сервер ответил отказом (429/5xx) или запрос не ушёл — `est_usd` 0: строка только для учёта числа отправок.
    Вызывает `enrich.ask_azure`, ТОЛЬКО когда включён `rules/enrich-azure.json:zhurnal_otpravok` (по умолчанию выкл — иначе счёт дня растёт)."""
    try:
        est = round(estimate_request(model, False, channel), 6) if ushlo else 0.0
        row = {'ts': time.strftime('%Y-%m-%d %H:%M'), 'model': model, 'n': 1, 'batch': False, 'prompt_tokens': 0, 'completion_tokens': 0,
               'cost_usd': None, 'est_usd': est, 'note': f'otpravka {ishod}', 'povtor': int(povtor), 'ishod': ishod}
        if channel:
            row['channel'] = channel
        with open(SPEND_LOG, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except Exception as e:  # noqa: BLE001 — учёт не роняет платный вызов, но и не молчит
        print(f'WARN:openai_spend_log: отправка не записана в {SPEND_LOG} — {type(e).__name__}: {e}', file=sys.stderr, flush=True)


def log_spend(model: str, usage: dict | None, n_req: int = 1, note: str = '', batch: bool = False, channel: str | None = None, povtor: int | None = None) -> None:
    try:
        u = usage or {}
        pt = int(u.get('prompt_tokens') or u.get('input_tokens') or 0)
        ct = int(u.get('completion_tokens') or u.get('output_tokens') or 0)
        cost = price_of(model, pt, ct, batch, channel) if (pt or ct) else None
        est = None if cost is not None else round(estimate_request(model, batch, channel) * n_req, 6)
        row = {'ts': time.strftime('%Y-%m-%d %H:%M'), 'model': model, 'n': n_req, 'batch': bool(batch),
               'prompt_tokens': pt, 'completion_tokens': ct, 'cost_usd': cost, 'est_usd': est, 'note': note}
        if channel:
            row['channel'] = channel      # строки канала Azure — отдельный счёт и потолок (не в $5 OpenAI)
        if povtor is not None:
            row['povtor'] = int(povtor)      # Z2786: успешная отправка после N неудавшихся (только при включённом журнале отправок)
        with open(SPEND_LOG, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except Exception as e:  # noqa: BLE001 — учёт не роняет платный вызов, но и не молчит
        print(f'WARN:openai_spend_log: расход не записан в {SPEND_LOG} — {type(e).__name__}: {e}', file=sys.stderr, flush=True)


def _rows(days: int) -> list[dict]:
    if not os.path.exists(SPEND_LOG):
        return []
    since = (_dt.date.today() - _dt.timedelta(days=days)).isoformat()
    out = []
    for line in open(SPEND_LOG, encoding='utf-8'):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get('ts', '')[:10] >= since:
            out.append(r)
    return out


def _stoimost(r: dict) -> float:
    return r.get('cost_usd') if r.get('cost_usd') is not None else (r.get('est_usd') or 0.0)


def spent_today(channel: str | None = None) -> float:
    """Расход за сегодня. Без channel — «все модели» OpenAI ($5 в день, владелец 17.08): строки канала Azure (Z1646) сюда НЕ входят, у них свой счёт и потолок; `channel='azure'` — только они."""
    today = _dt.date.today().isoformat()
    return round(sum(_stoimost(r) for r in _rows(0) if r.get('ts', '')[:10] == today and r.get('channel') == channel), 4)


def spent_today_step(step: str, channel: str | None = None) -> float:
    """Потрачено сегодня шагом (по первому слову примечания учёта) — для `cap_usd_day` шага в `rules/paid-steps.json`."""
    today = _dt.date.today().isoformat()
    return round(sum(_stoimost(r) for r in _rows(0) if r.get('ts', '')[:10] == today and r.get('channel') == channel and PC.step_of(r.get('note', '')) == step), 4)


def _blok(model: str, plan: float, note: str, channel: str | None, **extra) -> None:
    with open(SPEND_LOG, 'a', encoding='utf-8') as f:
        row = {'ts': time.strftime('%Y-%m-%d %H:%M'), 'model': model, 'n': 0, 'blocked': True, **extra, 'planned_usd': plan, 'note': note}
        if channel:
            row['channel'] = channel
        f.write(json.dumps(row, ensure_ascii=False) + '\n')


def allow(model: str, n_req: int, batch: bool = False, note: str = '', step: str | None = None, key: str | None = None, channel: str | None = None) -> bool:
    """Ворота ПЕРЕД платной отправкой: единый контроль `paid_control` (рубильник openai.off, шаг в реестре, повтор того же `key`, лимиты). False — не отправлять.
    Шаг — `step` или первое слово `note`; `key` (необязательный) — отпечаток партии: тот же ключ сегодня второй раз не пройдёт.
    channel='azure' (Z1646): потолок дня и расход — свои, из `rules/enrich-azure.json:daily_cap_usd` и строк канала; потолок 0/нет — отправка запрещена (канал ВЫКЛ, поднимает директор)."""
    az = channel == 'azure'
    cap = float(_az().get('daily_cap_usd') or 0.0) if az else float(_cfg().get('daily_cap_usd') or 5.0)
    kan = 'Azure OpenAI' if az else 'OpenAI'
    spent = spent_today(channel)
    plan = round(estimate_request(model, batch, channel) * max(1, n_req), 4)
    st = PC.step_of(note, step)
    if az and cap <= 0:
        print(f'платный шаг «{st}» ({n_req} запр., {model}, канал Azure): потолок дня не задан (rules/enrich-azure.json:daily_cap_usd = 0) — ОТПРАВКА ОТМЕНЕНА')
        _blok(model, plan, note, channel, reason='azure_cap_off')
        return False
    d = PC.check(st, plan, key=key, spent_today=spent, daily_cap=cap, step_spent_today=spent_today_step(st, channel))
    if not d.allowed and d.reason != 'daily_cap':
        print(f'платный шаг «{st}» ({n_req} запр., {model}): {d.reason} — {d.detail} — ОТПРАВКА ОТМЕНЕНА')
        _blok(model, plan, note, channel, reason=d.reason)
        return False
    if not d.allowed:
        msg = (f'{kan} дневной лимит ${cap:.2f}: потрачено ${spent:.2f}, партия {note or model} '
               f'({n_req} запр., {model}{", batch" if batch else ""}) ≈ ${plan:.2f} — ОТПРАВКА ОТМЕНЕНА')
        print(msg)
        try:
            subprocess.run(['bash', os.path.join(HERE, 'alert.sh'), 'remlab: ' + msg], timeout=180)   # alert.sh с повтором — до ~2,5 мин
        except Exception:
            pass
        _blok(model, plan, note, channel)
        return False
    print(f'бюджет {kan}: потрачено сегодня ${spent:.2f} + партия ≈ ${plan:.2f} ≤ ${cap:.2f} — ок')
    return True


def report(days: int = 7) -> None:
    rows = _rows(days)
    if not rows:
        print('openai-spend.jsonl пуст за период — расходов через конвейер не было')
        return
    by: dict = {}
    for r in rows:
        if r.get('blocked'):
            print(f"  {r['ts']} БЛОК лимита: {r.get('note')} ≈ ${r.get('planned_usd')}")
            continue
        k = (r['ts'][:10], r['model'])
        d = by.setdefault(k, {'n': 0, 'pt': 0, 'ct': 0, 'usd': 0.0, 'est': 0.0})
        d['n'] += r.get('n', 1); d['pt'] += r.get('prompt_tokens', 0); d['ct'] += r.get('completion_tokens', 0)
        if r.get('cost_usd') is not None:
            d['usd'] += r['cost_usd']
        else:
            d['est'] += r.get('est_usd') or 0.0
    print('date       model             req   prompt_tok  compl_tok      usd (факт)   usd (оценка)')
    tot = 0.0
    for (dte, m), d in sorted(by.items()):
        tot += d['usd'] + d['est']
        print(f"{dte} {m:16} {d['n']:>6} {d['pt']:>11} {d['ct']:>10}   {d['usd']:>10.3f}   {d['est']:>10.3f}")
    print(f'итого за {days} дн.: ≈ ${tot:.2f}; лимит в день: ${float(_cfg().get("daily_cap_usd") or 5):.2f}; сегодня: ${spent_today():.2f}')
    print(f'журнал: {SPEND_LOG}')


if __name__ == '__main__':
    a = sys.argv
    if '--report' in a:
        i = a.index('--report'); report(int(a[i + 1]) if len(a) > i + 1 and a[i + 1].isdigit() else 7)
    elif '--check' in a:
        i = a.index('--check'); ok = allow(a[i + 1], int(a[i + 2]), '--batch' in a, 'check'); sys.exit(0 if ok else 2)
    else:
        print(__doc__)
