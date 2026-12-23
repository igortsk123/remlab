#!/usr/bin/env python3
"""/try: Opus по API через шлюз Vercel вместо подписки — по рубильнику (T-20261214-landing, владелец TG 3100/3102/3104).

Рубильник — файл ~/.config/remlab/trial-opus-put: `api` — читать по API (платно), всё остальное и отсутствие файла — по подписке, как было.
Читается при каждом задании: переключение без правки кода и без перезапуска.
С 16.12 (T-20261215-try-api, владелец TG 3624/3625) API включается и САМ, когда свободной учётки подписки нет (`uchetki.net_uchetok`: не ответила ни одна / у всех нет запаса):
на старте задания (`otmetit_zadanie`), на воротах очереди и пула, и на каждом вызове (`uchetki.main_claude`); владельцу — сообщение в Telegram не чаще раза в час (`tg_money.perehod`).
Учётка освободилась — следующее задание/вызов идёт по подписке. Выключить: `bez_uchetok: false` в rules/api-opus.json или env TRIAL_OPUS_BEZ_UCHETOK=0.

  python3 tools/floorplan/api_opus.py            # что сейчас
  python3 tools/floorplan/api_opus.py api        # включить API
  python3 tools/floorplan/api_opus.py podpiska   # вернуть подписку

Как встроено (снимок чтения не меняется): `opus_agent` зовёт «программу claude» (`uchetki_claude.py`) и «счётчик лимита» (`uchetki_limit.py`).
Задание /try помечает своё окружение `TRIAL_OPUS_PUT` (`otmetit_zadanie`); при `api` первая вместо claude делает HTTP-запрос и отвечает тем же потоком
событий, вторая отдаёт нули (окна подписки ни при чём). Экзамены и мерки этой пометки не имеют и идут по подписке.
Расход каждого вызова — строкой в `~/remlab-logs/trial-api/traty.jsonl`; рассылку по нему делает `tg_money.py`. Ключ в журналы и ответы не попадает.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = HERE / 'rules' / 'api-opus.json'
URL = 'https://ai-gateway.vercel.sh/v1/messages'
KEY_NAME = 'VERCEL_AI_GATEWAY_KEY'
KONTROL = 'Reply with the single word: OK'      # контрольный вызов `opus_agent.preflight`: отвечаем сами, за него не платим


def rules() -> dict:
    return json.loads(RULES.read_text(encoding='utf-8'))


# ── рубильник ──────────────────────────────────────────────────────────────────────────────────────────────

def put_file(env=os.environ) -> Path | None:
    p = env.get('TRIAL_OPUS_PUT_FILE')
    if p:
        return Path(p)
    return Path(env['HOME']) / '.config' / 'remlab' / 'trial-opus-put' if env.get('HOME') else None


def put(env=os.environ) -> str:
    """'api' только если так написано в файле рубильника; всё прочее — 'podpiska'."""
    f = put_file(env)
    try:
        return 'api' if f and f.read_text(encoding='utf-8').strip().lower() == 'api' else 'podpiska'
    except OSError:
        return 'podpiska'


def otmetit_zadanie(env, job_id: str) -> str:
    """Пометить окружение процесса задания: каким путём читать и чьи это траты. Дальше его наследуют агент, агент фоном и обёртки.
    Рубильник не `api`, но учётки нет (ни одна не ответила / у всех нет запаса) — задание идёт по API само, владельцу сообщение (T-20261215-try-api, TG 3624/3625);
    метка `TRIAL_OPUS_AVTO` — «не рубильник, а нехватка учётки». Учётка освободилась — следующее задание пойдёт по подписке."""
    env['TRIAL_OPUS_ZADANIE'] = str(job_id)
    import povtor_zapisi as PZ
    if PZ.vkl(env):                  # повтор записи стенда: ответы — из записи, учётки не опрашиваем, на API не переходим никогда (Z101 23.12)
        env['TRIAL_OPUS_PUT'] = 'podpiska'
        return 'podpiska'
    env['TRIAL_OPUS_PUT'] = put(env)
    if env['TRIAL_OPUS_PUT'] != 'api' and avto_vkl(env):
        why = net_uchetok()
        if why:
            env['TRIAL_OPUS_PUT'] = 'api'
            env['TRIAL_OPUS_AVTO'] = '1'
            _zhurnal_perehoda(why, 'задание %s' % job_id)
            soobshchit_perehod(why, env)
    return env['TRIAL_OPUS_PUT']


def avto_vkl(env=os.environ) -> bool:
    """Переход на API при нехватке учётки включён: `bez_uchetok` в rules/api-opus.json (по умолчанию да); env TRIAL_OPUS_BEZ_UCHETOK=0 — выключить, не правя файл."""
    if str(env.get('TRIAL_OPUS_BEZ_UCHETOK', '')).strip().lower() in ('0', 'off', 'net'):
        return False
    return bool(rules().get('bez_uchetok', True))


def net_uchetok() -> str | None:
    """Причина «свободной учётки нет» или None. Любой сбой опроса — None (по подписке, как было): платный путь сам по догадке не включаем."""
    try:
        import uchetki
        return uchetki.net_uchetok()
    except Exception:  # noqa: BLE001 — опрос учёток не должен ронять задание
        return None


def mozhno_bez_uchetok(argv: list, env=os.environ) -> bool:
    """Вызов `claude -p` можно отдать шлюзу, когда учётки нет: это задание /try (метка `TRIAL_OPUS_ZADANIE`, её у экзаменов и мерок нет) и наша модель."""
    return avto_vkl(env) and bool(env.get('TRIAL_OPUS_ZADANIE')) and '-p' in argv and _arg(argv, '--model') == rules()['model']


def _zhurnal_perehoda(why: str, kto: str) -> None:
    try:
        import uchetki
        uchetki.journal({'режим': 'вызов', 'итог': 'нет учётки — шлюз Vercel', 'кто': kto, 'ошибка': why})
        sys.stderr.write('api_opus: ушло на API (%s): %s\n' % (kto, why))     # строка в журнал воркера
    except Exception:  # noqa: BLE001
        pass


def soobshchit_perehod(why: str, env=os.environ) -> str:
    """Сообщение владельцу в Telegram (бот трат, не чаще раза в час). Ничего не бросает: сообщение — добавка, не условие чтения."""
    try:
        import tg_money
        return tg_money.perehod(why, env)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write('api_opus: сообщение о переходе не ушло: %s\n' % type(e).__name__)
        return 'sboj'


def v_zadanii_api(env=os.environ) -> bool:
    return env.get('TRIAL_OPUS_PUT') == 'api'


def _arg(argv: list, name: str) -> str | None:
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


def beret_na_sebya(argv: list, env=os.environ) -> bool:
    """Этот запуск «программы claude» идёт по API: задание помечено и зовут нашу модель (другую модель по API не подменяем)."""
    return v_zadanii_api(env) and ('-p' not in argv or _arg(argv, '--model') == rules()['model'])


# ── траты ──────────────────────────────────────────────────────────────────────────────────────────────────

def dir_trat(env=os.environ) -> Path:
    return Path(env.get('TRIAL_API_DIR') or os.path.expanduser('~/remlab-logs/trial-api'))


def zapisat(row: dict, env=os.environ) -> None:
    """Строка в журнал трат. Сбой записи не роняет чтение."""
    try:
        d = dir_trat(env)
        d.mkdir(parents=True, exist_ok=True)
        with open(d / 'traty.jsonl', 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(row, t=round(time.time(), 1)), ensure_ascii=False) + '\n')
    except OSError as e:
        sys.stderr.write('api_opus: расход не записан: %s\n' % e)


def stroki_trat(env=os.environ) -> list:
    out = []
    try:
        with open(dir_trat(env) / 'traty.jsonl', encoding='utf-8') as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
    except OSError:
        pass
    return out


def stoimost(usage: dict, ceny: dict) -> float:
    n = lambda k: int(usage.get(k) or 0)
    return round((n('input_tokens') * ceny['input'] + n('output_tokens') * ceny['output'] + n('cache_read_input_tokens') * ceny['cache_read']
                  + n('cache_creation_input_tokens') * ceny['cache_write']) / 1e6, 6)


def konec_zadaniya(workdir, job_id: str, phase: str, env=os.environ) -> None:
    """Конец фазы задания на пути API: отметка для рассылки и цена подписей листа (файл `spent` задания — накопительно). Ничего не бросает."""
    try:
        if not v_zadanii_api(env):
            return
        try:
            podpisi = float((Path(workdir) / 'spent').read_text(encoding='utf-8').strip() or 0)
        except (OSError, ValueError):
            podpisi = 0.0
        zapisat({'vid': 'konec', 'zadanie': str(job_id), 'phase': phase, 'podpisi_usd': podpisi}, env)
    except Exception as e:  # noqa: BLE001 — отчёт о тратах не должен ронять задание
        sys.stderr.write('api_opus: конец задания не отмечен: %s\n' % type(e).__name__)


# ── запрос ─────────────────────────────────────────────────────────────────────────────────────────────────

def klyuch() -> str | None:
    spec = importlib.util.spec_from_file_location('env_keys', HERE.parent / 'scout' / 'env_keys.py')   # по пути: scout в sys.path воркера подменил бы его модули
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.get(KEY_NAME)


class Obryv(Exception):
    """Поток ответа не дошёл до конца: причина — в тексте."""


def chitat_potok(lines, out: dict, deadline: float) -> None:
    """События SSE → out{'id','text','usage','stop_reason','konec'}. out наполняется по ходу: после обрыва видно, что уже потрачено."""
    for raw in lines:
        if time.time() > deadline:
            raise Obryv('срок ответа вышел')
        line = raw.decode('utf-8', 'replace').strip()
        if not line.startswith('data:'):
            continue
        try:
            e = json.loads(line[5:].strip())
        except ValueError:
            continue
        t = e.get('type')
        if t == 'message_start':
            m = e.get('message') or {}
            out['id'] = m.get('id')
            out['usage'].update(m.get('usage') or {})
        elif t == 'content_block_delta' and (e.get('delta') or {}).get('type') == 'text_delta':
            out['text'].append(e['delta'].get('text') or '')
        elif t == 'message_delta':
            out['stop_reason'] = (e.get('delta') or {}).get('stop_reason') or out['stop_reason']
            out['usage'].update({k: v for k, v in (e.get('usage') or {}).items() if v is not None})
        elif t == 'message_stop':
            out['konec'] = True
            return
        elif t == 'error':
            raise Obryv(str((e.get('error') or {}).get('message') or 'ошибка в потоке')[:200])
    raise Obryv('поток оборвался до конца ответа')


def telo(msg: dict, system: str | None, effort_agenta: str | None, r: dict, env) -> dict:
    try:
        potolok = int(env.get('CLAUDE_CODE_MAX_OUTPUT_TOKENS') or 0)
    except ValueError:
        potolok = 0
    body = {'model': r['model_shlyuza'], 'max_tokens': max(potolok, int(r['max_tokens'])), 'stream': True, 'thinking': {'type': 'adaptive'},
            'output_config': {'effort': r.get('effort') or effort_agenta or 'high'}, 'messages': [msg['message']]}
    if system:
        body['system'] = system
    return body


def _sobytiya(result: dict, model: str) -> str:
    """Поток того же вида, что `claude -p --output-format stream-json` (что читает `opus_agent.parse_stream`). `apiKeySource: none` — так его
    проверка входа отличает случайно подхваченный ключ; здесь API выбран явно рубильником, а учётка в журнале вызова — `api-vercel`."""
    ev = [{'type': 'system', 'subtype': 'init', 'apiKeySource': 'none', 'model': model}, dict(result, type='result'),
          {'type': 'uchetka', 'uchetka': 'api-vercel', 'zapasy': {}, 'propushcheny': {}, 'popytki': []}]
    return ''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in ev)


def _otkaz(model: str, why: str) -> tuple:
    return 1, _sobytiya({'subtype': 'error', 'is_error': True, 'result': why}, model), why


def vyzov(argv: list, data: str, env=os.environ, opener=urllib.request.urlopen, key_get=klyuch) -> tuple:
    """Один вызов по API вместо `claude -p`. → (rc, stdout, stderr)."""
    r = rules()
    model = r['model']
    try:
        msg = json.loads(data.strip().splitlines()[0])
        content = msg['message']['content']
    except (ValueError, KeyError, IndexError, TypeError):
        return _otkaz(model, 'API Vercel: вход не разобран')
    if len(content) == 1 and content[0].get('text') == KONTROL:
        return 0, _sobytiya({'subtype': 'success', 'is_error': False, 'result': 'OK', 'stop_reason': 'end_turn', 'total_cost_usd': 0.0,
                             'usage': {'input_tokens': 0, 'output_tokens': 0}}, model), ''
    key = key_get()
    if not key:
        return _otkaz(model, 'API Vercel: нет ключа %s' % KEY_NAME)
    body = telo(msg, _arg(argv, '--system-prompt'), _arg(argv, '--effort'), r, env)
    out = {'id': None, 'text': [], 'usage': {}, 'stop_reason': None, 'konec': False}
    why = None
    try:
        req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                     headers={'Authorization': 'Bearer %s' % key, 'Content-Type': 'application/json', 'anthropic-version': '2023-06-01'})
        with opener(req, timeout=300) as resp:
            chitat_potok(resp, out, time.time() + float(r['srok_s']))
    except urllib.error.HTTPError as e:
        # слова «quota» / «rate limit» — по ним `opus_agent` откладывает задание («очередь занята»), а не проваливает
        slovo = {402: ': нет денег на счёте (quota)', 429: ': rate limit'}.get(e.code)
        if slovo is None:
            try:
                slovo = ': ' + e.read()[:200].decode('utf-8', 'replace')
            except Exception:  # noqa: BLE001 — тело ошибки необязательно
                slovo = ''
        why = 'API Vercel%s, HTTP %d' % (slovo, e.code)
    except Obryv as e:
        why = 'API Vercel: %s' % e
    except OSError as e:
        why = 'API Vercel: сеть — %s' % type(e).__name__
    u = out['usage']
    usd = stoimost(u, r['ceny_za_1m_usd'])
    zapisat({'vid': 'vyzov', 'zadanie': env.get('TRIAL_OPUS_ZADANIE') or '', 'id': out['id'] or uuid.uuid4().hex, 'model': body['model'],
             'effort': body['output_config']['effort'], 'input': int(u.get('input_tokens') or 0), 'output': int(u.get('output_tokens') or 0),
             'cache_read': int(u.get('cache_read_input_tokens') or 0), 'cache_write': int(u.get('cache_creation_input_tokens') or 0), 'usd': usd,
             'ok': why is None, 'oshibka': why}, env)
    if why:
        return _otkaz(model, why)
    return 0, _sobytiya({'subtype': 'success', 'is_error': False, 'result': ''.join(out['text']), 'stop_reason': out['stop_reason'], 'usage': u,
                         'total_cost_usd': usd}, model), ''


def main_claude(argv: list) -> int:
    """Вместо `uchetki.main_claude`, когда задание идёт по API."""
    if '-p' not in argv:
        print('api-vercel (%s)' % rules()['model_shlyuza'])
        return 0
    return otdat(*vyzov(argv, sys.stdin.buffer.read().decode('utf-8')))


def otdat(rc: int, out: str, err: str) -> int:
    """Ответ вызова — в stdout/stderr процесса, как это делает `claude`."""
    sys.stdout.buffer.write(out.encode('utf-8'))
    sys.stdout.buffer.flush()
    sys.stderr.write(err)
    return rc


def main(argv: list) -> int:
    f = put_file()
    if argv:
        if argv[0] not in ('api', 'podpiska'):
            print('ждали: api | podpiska')
            return 2
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(argv[0] + '\n', encoding='utf-8')
    print('/try читает: %s (%s)' % ('API Vercel, платно' if put() == 'api' else 'по подписке', f))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
