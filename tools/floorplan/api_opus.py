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
import threading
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


def otmetit_zadanie(env, job_id: str, faza: str | None = None) -> str:
    """Пометить окружение процесса задания: каким путём читать и чьи это траты. Дальше его наследуют агент, агент фоном и обёртки.
    Рубильник не `api`, но учётки нет (ни одна не ответила / у всех нет запаса) — задание идёт по API само, владельцу сообщение (T-20261215-try-api, TG 3624/3625);
    метка `TRIAL_OPUS_AVTO` — «не рубильник, а нехватка учётки». Учётка освободилась — следующее задание пойдёт по подписке."""
    env['TRIAL_OPUS_ZADANIE'] = str(job_id)
    import povtor_zapisi as PZ
    if PZ.vkl(env):                  # повтор записи стенда: ответы — из записи, учётки не опрашиваем, на API не переходим никогда (Z101 23.12)
        env['TRIAL_OPUS_PUT'] = 'podpiska'
        return 'podpiska'
    env['TRIAL_OPUS_PUT'] = put(env)
    for k in ('TRIAL_OPUS_ZHDAT', 'TRIAL_OPUS_OTKAZ', 'TRIAL_OPUS_AVTO'):           # решение берётся заново на каждую фазу
        env.pop(k, None)
    if faza:
        env['TRIAL_OPUS_FAZA'] = str(faza)
    else:
        env.pop('TRIAL_OPUS_FAZA', None)
    if env['TRIAL_OPUS_PUT'] != 'api' and avto_vkl(env):
        why = net_uchetok()
        if why:
            r = reshenie(env, why)                      # сроки online/queue (Z195-Э1): сразу на API, ждать подписку или отказать
            if r['put'] == 'api':
                env['TRIAL_OPUS_PUT'] = 'api'
                env['TRIAL_OPUS_AVTO'] = '1'
                zapisat({'vid': 'perehod', 'id': uuid.uuid4().hex, 'zadanie': str(job_id), 'faza': faza or '', 'perehod': True, 'prichina': r['prichina'][:200]}, env)   # ОДИН переход на фазу — в счёт потолка «≤2 на задание»
                _zhurnal_perehoda(why, 'задание %s' % job_id)
                soobshchit_perehod(why, env)
            elif r['put'] == 'otkaz' and r.get('kod') == 'potolok':
                env['TRIAL_OPUS_PUT'] = 'api'           # путь API даст честный отказ с причиной (`main_claude`), платного вызова не будет
                env['TRIAL_OPUS_AVTO'] = '1'
                env['TRIAL_OPUS_OTKAZ'] = r['prichina']
            else:                                       # ждать (или срок queue 24 ч — вернёт сервер): чтение по подписке вернёт «нет запаса», задание уйдёт в очередь на срок решения
                env['TRIAL_OPUS_ZHDAT'] = str(r['zhdat_s'] or 0)
    return env['TRIAL_OPUS_PUT']


def reshenie(env=os.environ, why: str = 'учётки нет', now: float | None = None) -> dict:
    """Решение вызывальщика для задания из `env` (`vyzyvalshchik.reshit`): учётки нет — идти на API, ждать подписку или отказать по сроку задания.
    У задания нет режима (воркер его не передал — старый путь) — сразу API, как было до Z195."""
    import vyzyvalshchik
    job = vyzyvalshchik.zadanie_iz_okruzheniya(env)
    if job is None:
        return {'put': 'api', 'zhdat_s': None, 'prichina': why}
    zid = env.get('TRIAL_OPUS_ZADANIE') or ''
    n = perehodov_zadaniya(zid, env) if zid else 0
    faza = env.get('TRIAL_OPUS_FAZA') or None
    return vyzyvalshchik.reshit(job, True, now, perehodov=n, dom_molchit=str(env.get('TRIAL_DOM_MOLCHIT', '')).strip() == '1',
                                faza=faza, fazy=fazy_perehodov(zid, env) if zid else ())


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
    if not (avto_vkl(env) and bool(env.get('TRIAL_OPUS_ZADANIE')) and '-p' in argv and _arg(argv, '--model') == rules()['model']):
        return False
    r = reshenie(env)                                    # сроки online/queue (Z195-Э1): рано — ждём подписку (вызов вернёт «нет запаса»), не платим
    return r['put'] == 'api' or (r['put'] == 'otkaz' and r.get('kod') == 'potolok')    # потолок — идём в `perehod_na_api`: он даст честный отказ с причиной; срок 24 ч — сервер вернёт резерв


def _zhurnal_perehoda(why: str, kto: str) -> None:
    try:
        import uchetki
        uchetki.journal({'режим': 'вызов', 'итог': uchetki.PEREHOD_ITOG, 'кто': kto, 'ошибка': why})
        sys.stderr.write('api_opus: ушло на API (%s): %s (вызовов на API за сутки: %d)\n' % (kto, why, uchetki.perehodov_za_sutki()))     # строка в журнал воркера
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


def stroki_trat_syrye(env=os.environ) -> list:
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


def stroki_trat(env=os.environ, now: float | None = None) -> list:
    """Строки журнала трат. Вызов, который начат (`vid=nachalo`), но не закрыт строкой `vyzov` дольше срока ответа + 90 с (процесс убит по сроку до записи расхода), показывается
    строкой `vyzov` с `ocenka=True` и расходом по входу (выход неизвестен): деньги за оборванный вызов не пропадают из сводок и потолков (директор 23.12)."""
    syrye = stroki_trat_syrye(env)
    rows = [r for r in syrye if r.get('vid') != 'nachalo']                                 # «начато» — служебная строка, потребителям не нужна
    now = time.time() if now is None else now
    zakryto = {r.get('nachalo_id') for r in rows if r.get('vid') == 'vyzov' and r.get('nachalo_id')}
    try:
        zhdem = float(rules().get('srok_s') or 570) + 90
    except Exception:  # noqa: BLE001
        zhdem = 660.0
    for r in syrye:
        if r.get('vid') == 'nachalo' and r.get('id') not in zakryto and now - float(r.get('t') or 0) > min(zhdem, float(r.get('srok_s') or zhdem) + 90):   # срок вниз: у вызова свой срок, он записан в «начат»
            rows.append({'vid': 'vyzov', 'zadanie': r.get('zadanie') or '', 'id': r.get('id'), 'nachalo_id': r.get('id'), 'model': r.get('model'), 'input': int(r.get('vhod_tokenov') or 0),
                         'output': 0, 'cache_read': 0, 'cache_write': 0, 'usd': float(r.get('ocenka_usd') or 0.0), 'ok': False, 'ocenka': True, 'perehod': bool(r.get('perehod')),
                         'oshibka': 'оборван до записи расхода (процесс убит по сроку); расход — оценка по входу', 't': r.get('t')})
    return rows


def vhod_tokenov(msg: dict, system: str | None) -> int:
    """Грубая оценка входа в токенах: текст — знак/3, картинка — 1600 (не размер base64)."""
    n = len(system or '') // 3
    c = (msg.get('message') or {}).get('content')
    for b in (c if isinstance(c, list) else [c]):
        if isinstance(b, dict) and b.get('type') == 'image':
            n += 1600
        elif isinstance(b, dict):
            n += len(str(b.get('text') or b)) // 3
        else:
            n += len(str(b or '')) // 3
    return n


def perehodov_zadaniya(job: str, env=os.environ) -> int:
    """Сколько раз это задание уходило на API из-за отказа учёток (по журналу трат: начатые вызовы с пометкой `perehod` и решения на старте фазы — строки `vid=perehod`)."""
    ids = {r.get('nachalo_id') or r.get('id') for r in stroki_trat_syrye(env) if r.get('zadanie') == job and r.get('perehod') and r.get('vid') in ('nachalo', 'vyzov', 'perehod')}
    return len(ids)


def fazy_perehodov(job: str, env=os.environ) -> tuple:
    """Фазы задания, где переход на API уже решён на старте (строки `perehod` с фазой): у queue на одну фазу — ОДНА попытка по API (Z195-Э1)."""
    return tuple(sorted({str(r.get('faza')) for r in stroki_trat_syrye(env) if r.get('zadanie') == job and r.get('vid') == 'perehod' and r.get('faza')}))


def potolok_perehodov(why: str, env=os.environ) -> tuple | None:
    """Потолок переходов на API на одно задание (`perehodov_na_zadanie`, по умолчанию 2): достигнут → (rc, поток, текст) — честный отказ с причиной, API не зовём."""
    job = env.get('TRIAL_OPUS_ZADANIE') or ''
    try:
        cap = int(rules().get('perehodov_na_zadanie', 2))
        n = perehodov_zadaniya(job, env) if job else 0
    except Exception:  # noqa: BLE001 — счёт не должен ронять задание
        return None
    if job and n >= cap:
        zapisat({'vid': 'potolok', 'zadanie': job, 'perehod': True, 'perehodov': n, 'potolok': cap}, env)
        return _otkaz(rules()['model'], 'API Vercel: потолок — по этому заданию на API уже ушло %d вызова(ов) после отказа учётных записей (потолок %d), дальше не платим; причина этого вызова: %s' % (n, cap, why))
    return None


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


def _uchet_op(uchet, fn: str, *a, **kw):
    """Обращение к серверу учёта: недоступен → None (событие/закрытие не роняют чтение — деньги уже потрачены, строка расхода в журнале есть)."""
    import vyzovy_uchet as VU
    try:
        return getattr(uchet, fn)(*a, **kw)
    except VU.UchetNedostupen as e:
        sys.stderr.write('api_opus: учёт вызовов недоступен (%s): %s\n' % (fn, e))
        return None


def _kod(why_in: dict, tekst: str) -> str:
    """Слово кода для текста ошибки: `[api_server]` — рядом с прежними словами (по ним `opus_agent` откладывает задание)."""
    import read_errors
    return read_errors.classify(dict(why_in, text=tekst))['code']


def vyzov(argv: list, data: str, env=os.environ, opener=urllib.request.urlopen, key_get=klyuch, perehod: bool = False, uchet=None) -> tuple:
    """Один вызов по API вместо `claude -p`. → (rc, stdout, stderr).
    Общий учёт (Z195-Э2): перед запросом — `open` на сервере (аренда, потолок переходов, один открытый запрос), события `request_sent`/`answer_received`, итог `close` с кодом ошибки.
    `uchet` не дан — берётся из окружения (`vyzovy_uchet.iz_okruzheniya`); нет — как до Э2. Настроен, но не отвечает — платного вызова нет (`api_ledger`)."""
    import vyzovy_uchet as VU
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
        return _otkaz(model, 'API Vercel: [api_no_key] нет ключа %s' % KEY_NAME)
    srok_fakt = float(r['srok_s'])
    try:
        import srok_vniz
        ost = srok_vniz.ostalos(env)
    except ImportError:
        ost = None
    if ost is not None:                                                                  # срок вниз (Z120): поток не должен жить дольше, чем раннер агента; до крайнего часа мало — не платим
        srok_fakt = min(srok_fakt, ost - float(r.get('srok_zapas_s') or 0))
        if srok_fakt < float(r.get('srok_min_api_s') or 0):
            return _otkaz(model, 'API Vercel: [api_no_time] не успеваем — до срока вызова осталось %d с' % ost)
    body = telo(msg, _arg(argv, '--system-prompt'), _arg(argv, '--effort'), r, env)
    out = {'id': None, 'text': [], 'usage': {}, 'stop_reason': None, 'konec': False}
    why = None
    kod = 'api_unknown'
    cid = uuid.uuid4().hex
    if uchet is None:
        uchet = VU.iz_okruzheniya(env)
    if uchet is not None:                                                                  # общий учёт: сервер решает, можно ли платить (потолок, аренда, один запрос)
        import hashlib
        zad = env.get('TRIAL_OPUS_ZADANIE') or ''
        otvet = None
        try:
            otvet = uchet.open({'id': cid, 'jobId': zad, 'workerId': (env.get('TRIAL_WORKER_ID') or '')[:64], 'attempt': int(env.get('TRIAL_UCHET_ATTEMPT') or 0),
                                'leaseToken': env.get('TRIAL_UCHET_LEASE') or '', 'key': hashlib.sha256(data.encode('utf-8')).hexdigest()[:32], 'phase': env.get('TRIAL_OPUS_FAZA') or '',
                                'path': 'api', 'reason': (env.get('TRIAL_OPUS_PRICHINA') or '')[:300], 'transition': bool(perehod or str(env.get('TRIAL_OPUS_AVTO') or '') == '1')})
        except VU.UchetNedostupen as e:
            return _otkaz(model, 'API Vercel: [api_ledger] учёт вызовов недоступен, платный вызов не идёт — %s' % e)
        if not otvet.get('ok'):
            kod = otvet.get('code') or 'api_cap'
            if kod == 'api_cap':
                return _otkaz(model, 'API Vercel: [api_cap] потолок — по этому заданию на API уже ушло столько вызовов после отказа учётных записей, сколько разрешено, дальше не платим')
            if kod == 'api_off':                                                           # Z195-Э4: рубильник платного чтения на сервере — запроса нет, задание ждёт (слово «пауза» — по нему ждём, а не отказ)
                return _otkaz(model, 'API Vercel: [api_off] платное чтение выключено на сервере (рубильник) — пауза, пока директор не включит')
            return _otkaz(model, 'API Vercel: [%s] вызов не открыт сервером учёта' % kod)
    vt = vhod_tokenov(msg, _arg(argv, '--system-prompt'))
    zapisat({'vid': 'nachalo', 'zadanie': env.get('TRIAL_OPUS_ZADANIE') or '', 'id': cid, 'model': body['model'], 'perehod': perehod, 'vhod_tokenov': vt, 'srok_s': round(srok_fakt),
             'ocenka_usd': round(vt * r['ceny_za_1m_usd']['input'] / 1e6, 6)}, env)      # до запроса: убьют процесс — расход всё равно виден (stroki_trat)
    box: list = []
    srok = [False]

    def _srok_vyshel():                                                                    # молчащий поток не даёт проверить срок по строкам: закрываем ответ сами
        srok[0] = True
        for x in box:
            try:
                x.close()
            except Exception:  # noqa: BLE001
                pass
    taimer = threading.Timer(srok_fakt, _srok_vyshel)
    taimer.daemon = True
    taimer.start()
    try:
        req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                     headers={'Authorization': 'Bearer %s' % key, 'Content-Type': 'application/json', 'anthropic-version': '2023-06-01'})
        if uchet is not None:
            _uchet_op(uchet, 'event', cid, 'request_sent')                                 # запрос уходит сейчас: с этой секунды вызов в счёте, даже если ответа не будет
        with opener(req, timeout=300) as resp:
            box.append(resp)
            chitat_potok(resp, out, time.time() + srok_fakt)
        if uchet is not None:
            _uchet_op(uchet, 'event', cid, 'answer_received', {'stop': out.get('stop_reason')})
    except urllib.error.HTTPError as e:
        # слова «quota» / «rate limit» — по ним `opus_agent` откладывает задание («очередь занята»), а не проваливает
        slovo = {402: ': нет денег на счёте (quota)', 429: ': rate limit'}.get(e.code)
        if slovo is None:
            try:
                slovo = ': ' + e.read()[:200].decode('utf-8', 'replace')
            except Exception:  # noqa: BLE001 — тело ошибки необязательно
                slovo = ''
        kod = _kod({'via': 'api', 'status': e.code}, '')
        why = 'API Vercel [%s]%s, HTTP %d' % (kod, slovo, e.code)
    except Obryv as e:
        kod = _kod({'via': 'api'}, str(e))
        why = 'API Vercel: [%s] %s' % (kod, e)
    except Exception as e:  # noqa: BLE001 — закрытый по сроку поток бросает что угодно (ValueError, IncompleteRead…)
        kod = _kod({'via': 'api', 'kind': 'timeout' if srok[0] else ('network' if isinstance(e, OSError) else 'unknown')}, '')
        why = ('API Vercel: [%s] срок ответа вышел' % kod) if srok[0] else ('API Vercel: [%s] сеть — %s' % (kod, type(e).__name__) if isinstance(e, OSError)
                                                                               else 'API Vercel: [%s] сбой чтения — %s' % (kod, type(e).__name__))
    finally:
        taimer.cancel()
    u = out['usage']
    usd = stoimost(u, r['ceny_za_1m_usd'])
    zapisat({'vid': 'vyzov', 'zadanie': env.get('TRIAL_OPUS_ZADANIE') or '', 'id': out['id'] or cid, 'nachalo_id': cid, 'perehod': perehod, 'model': body['model'],
             'effort': body['output_config']['effort'], 'input': int(u.get('input_tokens') or 0), 'output': int(u.get('output_tokens') or 0),
             'cache_read': int(u.get('cache_read_input_tokens') or 0), 'cache_write': int(u.get('cache_creation_input_tokens') or 0), 'usd': usd,
             'ok': why is None, 'oshibka': why}, env)
    if uchet is not None:                                                                  # итог в общий учёт; не вышло — чтение не роняем (деньги потрачены, строка расхода уже в журнале)
        _uchet_op(uchet, 'close', cid, ok=why is None, errorCode=None if why is None else kod, usd=usd, tokensIn=int(u.get('input_tokens') or 0),
                  tokensOut=int(u.get('output_tokens') or 0), requestSent=True)
    if why:
        return _otkaz(model, why)
    return 0, _sobytiya({'subtype': 'success', 'is_error': False, 'result': ''.join(out['text']), 'stop_reason': out['stop_reason'], 'usage': u,
                         'total_cost_usd': usd}, model), ''


def main_claude(argv: list) -> int:
    """Вместо `uchetki.main_claude`, когда задание идёт по API."""
    if '-p' not in argv:
        print('api-vercel (%s)' % rules()['model_shlyuza'])
        return 0
    data = sys.stdin.buffer.read().decode('utf-8')
    if os.environ.get('TRIAL_OPUS_OTKAZ'):                # старт фазы решил «потолок переходов исчерпан» (`otmetit_zadanie`): честный отказ с причиной, платного вызова нет
        return otdat(*_otkaz(rules()['model'], 'API Vercel: потолок — %s' % os.environ['TRIAL_OPUS_OTKAZ']))
    return otdat(*vyzov(argv, data))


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
