#!/usr/bin/env python3
"""«ГЛАЗ» НА ФОТО ТОВАРА — нейросетью, автоматом в шаге put (T-20261212-06, слово владельца TG 5046: «работника запускай в конвейере автоматом, по аналогии с распознаванием планов»;
план `.memory_bank/plans/views-glaz-avto-01.md`).

Было: при ≥ 2 пригодных (по коду) кадрах ворота `views_gate` требовали запись «смотрели глазом» по артикулу в `rules/views-gate.json → verdicts` (её делал человек).
Стало: нет ручной записи → один вызов нейросети на товар (`claude -p` по подписке, как `tools/floorplan/opus_agent.py`: без инструментов, из пустой папки, вход по подписке,
учётка по запасу лимита, лимит недели/5 ч) → вердикт ТОГО ЖЕ ФОРМАТА, что у ручной записи (`reject`, `seen`, `ne_goden`) + пометка «кто смотрел» (`nejroset`).
Ворота (`views_gate`) не меняются: они видят обычный вердикт. Ручная запись в `verdicts` всегда главнее нейросети (есть — нейросеть не зовём).

  primenit(nomer, row, r, pv, kontekst) → (r, pv, glaz): единственная точка входа из шага put. glaz — словарь для паспорта/журнала.
  proveri(...)                          → (вердикт | None, info): вызов или кэш; None — «не проверено» (причина в info['prichina']) — шаг put отвечает как раньше (`ne_provereno`).

Любой сбой (нет программы, не вошла по подписке, лимит, таймаут, мусор вместо JSON, низкая уверенность) = «не проверено», конвейер не падает и НЕ спит (окно 5 ч — «не проверено до следующего прогона»).
Кэш по sha кадров (общая папка `kesh_dir`): тот же набор кадров, модель, усилие и версия промпта — вызова нет. Платных ключей нет: apiKeySource должен быть `none`.
Включение: `kontekst.dop['glaz'] = True` (ставит запуск конвейера) и `rules/views-glaz.json → on` — ПО УМОЛЧАНИЮ ВЫКЛЮЧЕНО (on=false) до PASS мерки (приёмка советника 293, R1). Без ключа в dop шаг put работает как раньше байт в байт.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'rules', 'views-glaz.json')
FLOORPLAN = os.path.abspath(os.path.join(HERE, '..', 'floorplan'))
UVERENNOST = ('nizkaya', 'srednyaya', 'vysokaya')

DEFAULTS = {'on': False, 'model': 'claude-opus-5-5', 'effort': 'medium', 'max_kadrov': 8, 'px': 1024, 'prompt_version': 'v1', 'min_uverennost': 'srednyaya',
            'kesh_dir': '~/remlab-logs/glaz-kesh', 'timeout_s': 600, 'fon': 214}


def config(path: str | None = None) -> dict:
    p = path or os.environ.get('VIEWS_GLAZ_RULES') or RULES
    try:
        d = json.load(open(p, encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    out = dict(DEFAULTS)
    out.update({k: v for k, v in d.items() if not k.startswith('_')})
    return out


def _oa():
    """Модуль opus_agent (учётка, лимит, разбор потока) — по пути рядом, как его грузят другие."""
    if FLOORPLAN not in sys.path:
        sys.path.append(FLOORPLAN)
    import opus_agent  # noqa: WPS433
    return opus_agent


def sha(b) -> str:
    return hashlib.sha256(b if isinstance(b, bytes) else str(b).encode('utf-8')).hexdigest()


def kadr_jpeg(path: str, cfg: dict) -> bytes:
    """Кадр товара (PNG с прозрачностью) → JPEG на нейтральном сером фоне, длинная сторона `px`."""
    from PIL import Image
    im = Image.open(path)
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGB', im.size, (cfg['fon'],) * 3)
        bg.paste(im, mask=im.getchannel('A'))
        im = bg
    else:
        im = im.convert('RGB')
    im.thumbnail((cfg['px'], cfg['px']))
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=88)
    return buf.getvalue()


def prompt_text(views: list[str]) -> str:
    return (
        'Ты проверяешь фотографии ОДНОГО товара (мебель, зеркала, декор) перед тем, как по ним строят 3D-модель: нужно решить, какие кадры годятся как РАЗНЫЕ РАКУРСЫ этого товара. '
        'Кадры уже вырезаны на сером фоне. Названия кадров: ' + ', '.join(views) + '.\n\n'
        'Кадр НЕ годится («не ракурс»), если:\n'
        '• открыты дверцы или выдвинуты ящики, ярусы, полки — товар в другом состоянии (кроме самого товара «как продаётся» — закрытого);\n'
        '• на товаре лежит или торчит лишняя подушка, бельё, плед, декор, а форма товара без них не видна; цвет белья или матраса — это не форма;\n'
        '• это интерьер: несколько предметов, пол, стены, комната, фото покупателя;\n'
        '• это крупный кусок или деталь (ножка, ткань вблизи), товар не виден целиком;\n'
        '• в кадре другой товар или другая модель;\n'
        '• тот же угол, что у другого кадра из списка (не новый ракурс; из двух одинаковых негодным назови второй);\n'
        '• товар обрезан рамкой кадра.\n'
        'Годен кадр, где товар виден целиком, закрытый, как продаётся, под своим углом. Однотонный светлый фон с одним предметом целиком — это нормально.\n\n'
        'Ответь ТОЛЬКО одним JSON-объектом, без пояснений вокруг и без блока кода:\n'
        '{"kadry": {"<имя кадра>": {"godyen": true или false, "prichina": "коротко по-русски; для негодного обязательно"}, … по каждому кадру из списка},\n'
        ' "uverennost": "vysokaya" или "srednyaya" или "nizkaya", "zametki": "одна строка, что смутило (можно пусто)"}\n'
        'Имена кадров — ровно как в списке. Не уверен в кадре — ставь godyen false и uverennost nizkaya.')


def kesh_key(cfg: dict, views: list[str], jpegs: list[bytes]) -> str:
    h = hashlib.sha256()
    h.update(f'{cfg["prompt_version"]}|{cfg["model"]}|{cfg["effort"]}|{cfg["px"]}|{cfg["fon"]}'.encode())
    h.update(sha(prompt_text(views)).encode())
    for v, j in zip(views, jpegs):
        h.update(v.encode() + b'|' + sha(j).encode())
    return h.hexdigest()


def razbor(text: str, views: list[str], cfg: dict) -> tuple[dict | None, str]:
    """Ответ модели → (данные, '') или (None, причина). Проверка строгая: имена кадров, булевы, причина у негодных, уверенность."""
    s = (text or '').strip()
    s = re.sub(r'^```(?:json)?\s*|\s*```$', '', s)
    i, j = s.find('{'), s.rfind('}')
    if i < 0 or j <= i:
        return None, 'ответ не JSON'
    try:
        d = json.loads(s[i:j + 1])
    except ValueError:
        return None, 'ответ не разбирается как JSON'
    kad = d.get('kadry') if isinstance(d, dict) else None
    if not isinstance(kad, dict):
        return None, 'в ответе нет объекта kadry'
    if set(kad) != set(views):
        return None, f'имена кадров не совпали: ждали {sorted(views)}, пришло {sorted(kad)}'
    for v in views:
        e = kad[v]
        if not isinstance(e, dict) or not isinstance(e.get('godyen'), bool):
            return None, f'кадр {v}: godyen не true/false'
        if not e['godyen'] and not str(e.get('prichina') or '').strip():
            return None, f'кадр {v}: негодный без причины'
    u = d.get('uverennost')
    if u not in UVERENNOST:
        return None, f'uverennost «{u}» не из {UVERENNOST}'
    if UVERENNOST.index(u) < UVERENNOST.index(cfg['min_uverennost']):
        return None, f'уверенность нейросети «{u}» ниже порога «{cfg["min_uverennost"]}» — пусть смотрит человек' + (f' ({d.get("zametki")})' if d.get('zametki') else '')
    return d, ''


def kto(meta: dict) -> str:
    return f'нейросеть {meta.get("model")} {meta.get("effort")}, {meta.get("kogda")}, учётка {meta.get("uchetka") or "?"}'


def build_verdict(d: dict, views: list[str], meta: dict) -> dict:
    """Вердикт в формате ручной записи `verdicts` + `nejroset` (кто/когда/откуда)."""
    who = kto(meta)
    kad = d['kadry']
    good = [v for v in views if kad[v]['godyen']]
    reject = {v: f'{who}: {str(kad[v].get("prichina") or "").strip()}' for v in views if not kad[v]['godyen']}
    out: dict = {'nejroset': dict(meta, kadry={v: bool(kad[v]['godyen']) for v in views}, uverennost=d.get('uverennost'), zametki=str(d.get('zametki') or '')[:300])}
    if reject:
        out['reject'] = reject
    if good:
        out['seen'] = f'{who}: годны {", ".join(good)}'
    else:
        out['ne_goden'] = f'{who}: нет годного кадра'
    return out


def _run_proc(cmd, msg, env, cwd, timeout):
    p = subprocess.run(cmd, input=json.dumps(msg, ensure_ascii=False) + '\n', capture_output=True, text=True, cwd=cwd, env=env, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def vyzvat(cfg: dict, views: list[str], jpegs: list[bytes], runner=None, limits=None, say=print) -> tuple[dict | None, dict, str]:
    """Один товар → (данные ответа | None, мета вызова, причина отказа). До двух попыток при сбое программы/мусоре; лимит — сразу стоп."""
    oa = _oa()
    meta = {'model': cfg['model'], 'effort': cfg['effort'], 'prompt_version': cfg['prompt_version'], 'kogda': time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}
    try:
        nums = (limits or oa.limit_numbers)()
        verdikt, why, _secs = oa.gate(nums)[:3]
    except oa.AgentStop as e:
        return None, meta, f'лимит не прочитан: {e}'
    if verdikt == 'stop':
        return None, meta, f'лимит недели: {why}'
    if verdikt == 'pause':
        return None, meta, f'окно 5 ч занято, не жду до следующего прогона: {why}'
    try:
        claude = oa.find_claude()
        env, _ = oa.clean_env(effort=cfg['effort'])
    except oa.AgentStop as e:
        return None, meta, str(e)
    cmd = oa.build_cmd(claude, cfg['effort'])
    cmd[cmd.index('--model') + 1] = cfg['model']
    cwd = os.path.join(os.path.expanduser(cfg['kesh_dir']), 'cwd-empty')
    os.makedirs(cwd, exist_ok=True)
    content = [{'type': 'text', 'text': prompt_text(views)}]
    for v, j in zip(views, jpegs):
        content += [{'type': 'text', 'text': f'Кадр {v}:'}, {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': base64.b64encode(j).decode()}}]
    msg = {'type': 'user', 'message': {'role': 'user', 'content': content}}
    last = 'нет ответа'
    for attempt in (1, 2):
        t0 = time.time()
        try:
            rc, out, err = (runner or _run_proc)(cmd, msg, env, cwd, cfg['timeout_s'])
        except subprocess.TimeoutExpired:
            last = f'таймаут {cfg["timeout_s"]} с'
            continue
        except OSError as e:
            return None, meta, f'программа claude не запустилась: {e}'
        parsed = oa.parse_stream(out)
        hit = oa.limit_hit(parsed)
        if hit or (not parsed['result'] and oa.LIMIT_RX.search(err or '')):
            return None, meta, f'лимит подписки: {hit or (err or "")[:160]}'
        res = parsed['result']
        if rc != 0 or not res or res.get('is_error'):
            last = f'сбой программы rc={rc}: {str((res or {}).get("result") or err or "нет result")[:160]}'
            continue
        src = (parsed['init'] or {}).get('apiKeySource')
        if src != 'none':
            return None, meta, f'вход НЕ по подписке (apiKeySource={src!r}) — платный ключ не используем'
        if res.get('stop_reason') in ('refusal', 'max_tokens'):
            return None, meta, f'ответ не получен: stop_reason={res.get("stop_reason")}'
        u = res.get('usage') or {}
        meta.update(sec=round(time.time() - t0, 1), tokens_out=u.get('output_tokens'), usd_list=round(res.get('total_cost_usd') or 0.0, 5), popytka=attempt,
                    uchetka=(oa.uchetka_fields(parsed) or {}).get('учётка'))
        d, why = razbor(res.get('result') or '', views, cfg)
        if d is None:
            last = why
            if why.startswith('уверенность'):
                return None, meta, why
            continue
        return d, meta, ''
    return None, meta, last


def proveri(nomer: str, usable: list[dict], cfg: dict | None = None, kesh_dir: str | None = None, runner=None, limits=None, log_path: str | None = None,
            say=print) -> tuple[dict | None, dict]:
    """Вердикт по пригодным (кодом) кадрам товара. `usable` = pv['usable'] ({'view','path'}). → (вердикт | None, info)."""
    cfg = cfg or config()
    info = {'kto': 'нейросеть', 'model': cfg['model'], 'effort': cfg['effort'], 'vyzvan': False, 'kesh': False, 'prichina': '', 'kadrov': len(usable)}
    views = [u['view'] for u in usable][:int(cfg['max_kadrov'])]
    if len(usable) > len(views):
        info['prichina'] = f'кадров {len(usable)} > {cfg["max_kadrov"]}: нейросеть не смотрит, нужен человек'
        return None, info
    try:
        jpegs = [kadr_jpeg(u['path'], cfg) for u in usable]
    except Exception as e:  # noqa: BLE001 — кадр не читается: «не проверено», причина в паспорт
        info['prichina'] = f'кадр не читается: {type(e).__name__}: {str(e)[:100]}'
        return None, info
    key = kesh_key(cfg, views, jpegs)
    info['kesh_klyuch'] = key[:16]
    kd = os.path.expanduser(kesh_dir or cfg['kesh_dir'])
    kp = os.path.join(kd, key + '.json')
    try:
        c = json.load(open(kp, encoding='utf-8'))
        if isinstance(c, dict) and isinstance(c.get('verdikt'), dict):
            info.update(kesh=True)
            _journal(log_path, nomer, info, c.get('meta') or {})
            return c['verdikt'], info
    except (OSError, ValueError):
        pass
    d, meta, why = vyzvat({**cfg, 'kesh_dir': kd}, views, jpegs, runner=runner, limits=limits, say=say)      # папка запуска агента (cwd-empty) — рядом с кэшем, что реально используется: тест с временным кэшем не лезет в ~/remlab-logs/glaz-kesh
    info.update(vyzvan=bool(meta.get('popytka')), uchetka=meta.get('uchetka'), tokens_out=meta.get('tokens_out'), sec=meta.get('sec'))
    if d is None:
        info['prichina'] = why
        _journal(log_path, nomer, info, meta)
        return None, info
    v = build_verdict(d, views, meta)
    try:
        os.makedirs(kd, exist_ok=True)
        tmp = kp + f'.tmp{os.getpid()}'
        json.dump({'verdikt': v, 'meta': meta, 'views': views, 'sha_kadrov': [sha(j) for j in jpegs], 'nomer': nomer}, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        os.replace(tmp, kp)
    except OSError as e:
        info['kesh_ne_zapisan'] = f'{type(e).__name__}: {e}'
    _journal(log_path, nomer, info, meta)
    return v, info


def _journal(path: str | None, nomer: str, info: dict, meta: dict) -> None:
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'nomer': nomer, 'at': time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime()), **{k: v for k, v in info.items()}, 'meta': meta}, ensure_ascii=False) + '\n')
    except OSError:
        pass


_PREDPOLET: dict = {}


def predpolet(env=None, limits=None, pick=None) -> tuple[bool, str]:
    """Перед первым вызовом (приёмка советника 293, R2): учётка и счётчик заданы ЯВНО (`OPUS_AGENT_CLAUDE`, `OPUS_AGENT_LIMIT_CMD` — на машину с запасом лимита,
    как обвязка router-manager), программа есть, счётчик читается. На pakardev (лимит 97 %, `claude` нельзя) переменных нет → «нет», а не тихие `ne_provereno` по всем товарам.
    → (годно, строка для печати: какая учётка/программа/счётчик/запас). Модель не зовётся."""
    env = os.environ if env is None else env
    net = [k for k in ('OPUS_AGENT_CLAUDE', 'OPUS_AGENT_LIMIT_CMD') if not env.get(k)]
    if net:
        return False, ('глаз: учётка не задана явно — нет ' + ', '.join(net) + '. Задайте их на машину с запасом лимита (обвязка router-manager); '
                       'на pakardev `claude` нельзя (лимит), без них глаз не включаем')
    oa = _oa()
    try:
        claude = oa.find_claude()
        nums = (limits or oa.limit_numbers)()
    except oa.AgentStop as e:
        return False, f'глаз: {e}'
    uchetka = os.path.basename(claude)
    if os.path.basename(claude) == 'uchetki_claude.py':              # обёртка перебора: кто выбран сейчас — по запасу лимита
        try:
            import uchetki as _u
            uchetka = 'перебор учёток, сейчас лучшая — ' + str((pick or _u.pick)().get('name') or '?')
        except Exception as e:  # noqa: BLE001 — только для печати
            uchetka = f'перебор учёток (лучшая не определена: {type(e).__name__})'
    return True, f'глаз: учётка {uchetka}; программа {claude}; счётчик {oa.LIMIT_CMD}; лимит п5={nums[0]} % п7={nums[2]} %; модель {config()["model"]}'


def aktiven(dop: dict | None, cfg: dict | None = None) -> bool:
    return bool((dop or {}).get('glaz') is True and (cfg or config()).get('on'))


def primenit(nomer: str, row: dict | None, r: dict, pv: dict, kontekst, runner=None, limits=None) -> tuple[dict, dict, dict]:
    """Точка входа из шага put. Нужен глаз (≥ min_usable пригодных, нет вердикта, кадры — файлы) → вердикт нейросети кладём в копию правил и пересчитываем ракурсы.
    → (r, pv, glaz). glaz пуст, если глаз не нужен/выключен; иначе — {'kto','vyzvan','kesh','prichina',…} для паспорта."""
    import views_gate as VG
    dop = getattr(kontekst, 'dop', None) or {}
    cfg = config(dop.get('glaz_pravila'))
    if not aktiven(dop, cfg):
        return r, pv, {}
    if not pv.get('known') or pv.get('eye') or len(pv['usable']) < int(r['min_usable']) or not all(os.path.isfile(str(u.get('path') or '')) for u in pv['usable']):
        return r, pv, {}
    if runner is None:                                                   # настоящий запуск (не подставной из теста): учётка задана явно, один раз за процесс
        if 'itog' not in _PREDPOLET:
            _PREDPOLET['itog'] = predpolet()
        ok, stroka = _PREDPOLET['itog']
        if not ok:
            return r, pv, {'kto': 'нейросеть', 'vyzvan': False, 'kesh': False, 'prichina': stroka}
    kesh = dop.get('glaz_kesh') or cfg['kesh_dir']
    log = os.path.join(getattr(kontekst, 'papka_progona', '') or '', 'glaz-calls.jsonl') if getattr(kontekst, 'papka_progona', '') else None
    v, info = proveri(nomer, pv['usable'], cfg, kesh_dir=kesh, runner=runner, limits=limits, log_path=log, say=lambda *a: None)
    if not v:
        return r, pv, info
    r2 = dict(r)
    r2['verdicts'] = dict(r['verdicts'])
    r2['verdicts'][VG.norm(nomer)] = v
    info['kto_smotrel'] = v['nejroset']
    return r2, VG.product_views(nomer, row, r2), info


def chisla(glaz: dict) -> dict:
    """Числа для `chisla` шага put."""
    if not glaz:
        return {}
    return {'glaz_vyzovov': 1 if glaz.get('vyzvan') else 0, 'glaz_kesh': 1 if glaz.get('kesh') else 0}
