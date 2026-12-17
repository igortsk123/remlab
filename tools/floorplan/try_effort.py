"""Уровень размышления агента-чертёжника /try — по качеству листа, КОДОМ (T-20261130-effort-po-kachestvu; владелец TG 2647/2648:
«плохая — Extra High, пограничная — High, хорошая — Medium; это должно кодом выполняться, чтобы не забывалось»; 30.11 TG 2793: плохая — High, xhigh слишком долго).

Порядок: вердикт OpenCV (`etazhi/kachestvo_lista.py`, функция `reshenie` здесь же; бывший счёт улучшателя плохих фото, убран 17.12.2026) по ИСХОДНОМУ листу задания (не по увеличенным
байтам, что уходят модели) → уровень по правилу `tools/scout/rules/try-effort-po-kachestvu.json` → `--agent-effort` агента. Оценка упала / листа не прочитать →
`net_ocenki` (перестраховка). Правило выключено — как раньше: `TRIAL_AGENT_EFFORT` из окружения, иначе medium. Правило включено — оно главнее окружения,
окружение пишется в запись как «перекрыто». Оценка бесплатна (OpenCV, без сети), считается всегда.

`resolve(ctx)` ничего не бросает наружу: сбой оценки = `net_ocenki`, сбой записи — только журнал. Запись: `etazhi/effort.json`, шаг `try_effort_reshenie` в трассе
(`trace-try.jsonl`), поле `effort` в `etazhi` результата (служебная строка страницы проверки), поля `kachestvo/effort/istochnik` — в строке срока `calls.jsonl`."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = HERE.parent / 'scout' / 'rules' / 'try-effort-po-kachestvu.json'
ENV = 'TRIAL_AGENT_EFFORT'
LEVELS = ('low', 'medium', 'high', 'xhigh', 'max')            # допустимые `claude --effort` (как `opus_agent.EFFORTS`)
DEFAULT_NO_RULE = 'medium'                                    # правило выключено и окружение пусто — как было
FILE = 'effort.json'
STEP = 'try_effort_reshenie'
BY_VERDICT = {'плохой': 'plohoj', 'граница': 'granica', 'хороший': 'horoshij'}
DEFAULTS = {'enabled': True, 'plohoj': 'high', 'granica': 'high', 'horoshij': 'medium', 'net_ocenki': 'high'}


def log(msg: str) -> None:
    print(f'try_effort: {msg}', file=sys.stderr, flush=True)


def rules(path=None) -> dict:
    """Правило: файл поверх умолчаний; не читается / уровень не из списка → умолчание для этого поля (ошибка настроек не роняет задание)."""
    r = dict(DEFAULTS)
    try:
        data = json.loads(Path(path or RULES).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return r
    if not isinstance(data, dict):
        return r
    if isinstance(data.get('enabled'), bool):
        r['enabled'] = data['enabled']
    for k in ('plohoj', 'granica', 'horoshij', 'net_ocenki'):
        if data.get(k) in LEVELS:
            r[k] = data[k]
    return r


def _kachestvo():
    sys.path.insert(0, str(HERE / 'etazhi'))
    try:
        import kachestvo_lista
    finally:
        sys.path.remove(str(HERE / 'etazhi'))
    return kachestvo_lista


def _reshenie(sheet) -> dict:
    """Вердикт листа OpenCV БЕЗ n_labels → {'nuzhno', 'verdict', 'main', 'reasons', 'flags', 'mnogo_planov'}. Картинка не читается — verdict «нет»."""
    import cv2
    img = cv2.imread(str(sheet), cv2.IMREAD_COLOR)
    if img is None:
        return {'nuzhno': False, 'verdict': 'нет', 'main': '', 'reasons': 'картинка не читается', 'flags': [], 'mnogo_planov': False}
    d = _kachestvo().classify_image(img, None, None)
    return {'nuzhno': d['verdict'] == 'плохой', 'verdict': d['verdict'], 'main': d['main'], 'reasons': d['reasons'],
            'flags': [x['key'] for x in d['flags'] if x['kind'] in ('hard', 'soft')],
            'mnogo_planov': any(x['key'] == 'multi_plan' for x in d['flags'])}


def otsenka(sheet, reshenie=None) -> dict:
    """Вердикт OpenCV по листу → {'verdict': 'плохой'|'граница'|'хороший'|'нет', 'prichina': слова, 'why': полный разбор}. Упало — verdict «нет» с причиной."""
    try:
        if reshenie is None:
            reshenie = _reshenie
        d = reshenie(sheet)
        v = d.get('verdict')
        if v in BY_VERDICT:
            return {'verdict': v, 'prichina': str(d.get('main') or '')[:60], 'why': str(d.get('reasons') or '')[:300]}
        return {'verdict': 'нет', 'prichina': str(d.get('reasons') or 'нет вердикта')[:60], 'why': ''}
    except Exception as e:  # noqa: BLE001 — оценка не должна ронять задание: «нет оценки» → перестраховка
        return {'verdict': 'нет', 'prichina': f'{type(e).__name__}: {e}'[:60], 'why': ''}


def vybrat(r: dict, ocenka: dict, env=os.environ) -> dict:
    """Правило + оценка + окружение → {'kachestvo': {...}, 'effort', 'istochnik': pravilo|env|net_ocenki|umolchanie, 'perekryto': значение env или None}."""
    zadan = (env.get(ENV) or '').strip() or None
    kach = {'verdict': ocenka['verdict'], 'prichina': ocenka.get('prichina', '')}
    if r.get('enabled'):
        key = BY_VERDICT.get(ocenka['verdict'])
        if key:
            return {'kachestvo': kach, 'effort': r[key], 'istochnik': 'pravilo', 'perekryto': zadan}
        return {'kachestvo': kach, 'effort': r['net_ocenki'], 'istochnik': 'net_ocenki', 'perekryto': zadan}
    if zadan:
        return {'kachestvo': kach, 'effort': zadan, 'istochnik': 'env', 'perekryto': None}
    return {'kachestvo': kach, 'effort': DEFAULT_NO_RULE, 'istochnik': 'umolchanie', 'perekryto': None}


def _write(d: Path, rec: dict) -> None:
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / (FILE + '.tmp')
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, d / FILE)


def _trace(ctx, rec: dict, ms: float) -> None:
    """Шаг решения — в тот же файл шагов, что у таблицы комнат (`try_trace.collect` его читает)."""
    sys.path.insert(0, str(HERE))
    try:
        import try_trace
    finally:
        sys.path.remove(str(HERE))
    step = try_trace._step(STEP, 'text', 'opencv', 'kachestvo_lista', params={'rule': rec['pravilo_vklyucheno'], 'env': rec.get('perekryto')},
                           out=json.dumps({k: rec[k] for k in ('kachestvo', 'effort', 'istochnik', 'perekryto')}, ensure_ascii=False), ms=ms, usd=0.0)
    p = Path(ctx.wd) / 'etazhi' / 'run' / 'vlm6' / try_trace.sid_of(ctx.job_id) / 'trace-try.jsonl'
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'a', encoding='utf-8') as f:
        f.write(json.dumps(step, ensure_ascii=False) + '\n')


def resolve(ctx, env=os.environ, reshenie=None, rules_path=None) -> dict:
    """Решение для задания: считает один раз (повтор фазы в той же папке берёт `etazhi/effort.json`), пишет запись и шаг трассы. → запись (всегда есть effort)."""
    f = Path(ctx.wd) / 'etazhi' / FILE
    r = rules(rules_path)
    try:
        old = json.loads(f.read_text(encoding='utf-8'))
        if old.get('pravilo_vklyucheno') == r['enabled'] and old.get('sheet') == str(Path(ctx.sheet).name) and old.get('effort') in LEVELS:
            return old
    except (OSError, ValueError):
        pass
    t0 = time.time()
    o = otsenka(ctx.sheet, reshenie)                        # бесплатно, считается всегда — и при выключенном правиле (вердикт попадает в запись и трассу)
    v = vybrat(r, o, env)
    rec = {**v, 'pravilo_vklyucheno': bool(r['enabled']), 'sheet': str(Path(ctx.sheet).name), 'sec': round(time.time() - t0, 2),
           'at': time.strftime('%Y-%m-%dT%H:%M:%S')}
    try:
        _write(Path(ctx.wd) / 'etazhi', rec)
        _trace(ctx, rec, (time.time() - t0) * 1000)
    except Exception as e:  # noqa: BLE001 — запись только журнал: уровень уже выбран
        log(f'запись решения: {type(e).__name__}: {e}')
    log(f'качество {o["verdict"]} ({o.get("prichina") or "-"}) → effort {rec["effort"]} [{rec["istochnik"]}]' + (f', env {rec["perekryto"]} перекрыто' if rec.get('perekryto') else ''))
    return rec


def read(ctx) -> dict | None:
    """Запись решения с диска (результат собирает другая фаза/процесс, чем агент); нет файла или он битый — None."""
    try:
        return json.loads((Path(ctx.wd) / 'etazhi' / FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def stroka(rec: dict | None) -> dict | None:
    """Поле `etazhi.effort` результата (служебная строка страницы проверки) из записи; нет записи — None."""
    if not rec or rec.get('effort') not in LEVELS:
        return None
    k = rec.get('kachestvo') or {}
    out = {'kachestvo': k.get('verdict') or 'нет', 'prichina': str(k.get('prichina') or '')[:60], 'effort': rec['effort'], 'istochnik': rec.get('istochnik') or 'umolchanie'}
    if rec.get('perekryto'):
        out['perekryto'] = str(rec['perekryto'])[:12]
    return out
