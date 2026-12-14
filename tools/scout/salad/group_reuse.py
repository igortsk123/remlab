"""Повторное использование готовой группы Salad вместо создания новой (T-20261212-18, директор 12.12).

Зачем: 12.12 Salad перестал готовить НОВЫЕ группы — часами `pending` (`pending_change=true`, ни одного экземпляра), при свободных машинах и квоте.
Уже готовая `stopped`-группа стартует за секунды, а PATCH переменных/команды оставляет её готовой. Поэтому: берём stopped-группу с тем же образом и ресурсами,
переписываем окружение и команду, стартуем; после работы — stop, НЕ delete.

Замок: `flock` на файле `~/.local/state/remlab/salad-reuse/<группа>.lock`, держится до конца процесса (упал драйвер — замок снят сам). Двое на ОДНОЙ машине
(pakardev, откуда и идут драйверы) не возьмут одну группу; чужой живой держатель из реестра держателей тоже пропускается. Между машинами замка нет."""
from __future__ import annotations

import calendar
import fcntl
import json
import os
import time
import urllib.error
import urllib.request

import kit_driver as KD

MIN_AGE_NEVER_STARTED_S = 5 * 3600      # не стартовавшую группу моложе этого не берём: хозяин может ещё ждать, чтобы послать /start (--create-wait-min до 240)
MIN_IDLE_AFTER_START_S = 600            # после /start хозяина — пауза: тёплая группа могла быть остановлена на минуту перед повторным стартом
_HELD: dict = {}


def lock_dir() -> str:
    return os.environ.get('SALAD_REUSE_LOCKS') or os.path.expanduser('~/.local/state/remlab/salad-reuse')


def claim(name: str) -> bool:
    """Занять группу за этим процессом; False — уже занята."""
    os.makedirs(lock_dir(), exist_ok=True)
    f = open(os.path.join(lock_dir(), f'{name}.lock'), 'a+', encoding='utf-8')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    f.seek(0)
    f.truncate()
    f.write(f'pid {os.getpid()} {time.strftime("%Y-%m-%d %H:%M:%S")}\n')
    f.flush()
    _HELD[name] = f
    return True


def release(name: str) -> None:
    f = _HELD.pop(name, None)
    if f is not None:
        f.close()


def pometit(name: str, chey: str) -> None:
    """Метка «готовую группу взял этот прогон»: `chey` — имя, под которым прогон создал бы свою (trial-…-<suffix>). Переживает смерть драйвера; следующий взявший переписывает.
    По ней `--stop-only` отличает своё от чужого (урок 1361). Не записалась — строка в журнал: гасить брошенное будет сторож по мёртвому держателю."""
    if not chey:
        return
    try:
        os.makedirs(lock_dir(), exist_ok=True)
        with open(os.path.join(lock_dir(), f'{name}.run'), 'w', encoding='utf-8') as f:
            f.write(f'{chey}\n{os.getpid()}\n')
    except OSError as e:
        KD.say(f'!! метка взявшего группу {name} не записана ({type(e).__name__})')


def vzyatye(chey: str) -> list:
    """Готовые группы, которые последним взял прогон `chey`."""
    out = []
    try:
        fayly = sorted(os.listdir(lock_dir()))
    except OSError:
        return out
    for fn in fayly:
        if not fn.endswith('.run'):
            continue
        try:
            with open(os.path.join(lock_dir(), fn), encoding='utf-8') as f:
                if f.read().split('\n')[0].strip() == chey:
                    out.append(fn[:-len('.run')])
        except OSError:
            continue
    return out


def kto_vzyal(name: str) -> int | None:
    """pid драйвера из метки взявшего группу `name`."""
    try:
        with open(os.path.join(lock_dir(), f'{name}.run'), encoding='utf-8') as f:
            return int(f.read().split()[1])
    except (OSError, ValueError, IndexError):
        return None


def _ts(s) -> float | None:
    try:
        return calendar.timegm(time.strptime(str(s)[:19], '%Y-%m-%dT%H:%M:%S'))
    except ValueError:
        return None


def _same(v):
    return sorted(v) if isinstance(v, list) else v


def unsuitable(group: dict, body: dict, now: float, named: bool = False, strogo: bool = False) -> str | None:
    """Почему группу брать нельзя (None — можно). `named` — группу назвали по имени: проверки «хозяин может ещё ждать» не применяются (это решение зовущего).
    `strogo` — образ собран не под все карты (`cards_only` профиля): лишний класс у названной группы тоже отказ."""
    st = group.get('current_state') or {}
    have, want = group.get('container') or {}, body['container']
    if not str(group.get('name', '')).startswith('trial-'):
        return 'не проба (боевые mesh-/render- не трогаем)'
    if st.get('status') != 'stopped' or group.get('pending_change'):
        return 'не готова (не stopped или ждёт изменения)'
    if have.get('image') != want.get('image'):
        return 'другой образ'
    hr, wr = have.get('resources') or {}, want.get('resources') or {}
    def _chuzhoe(k, v):
        if _same(hr.get(k)) == _same(v):
            return False
        return not (named and not strogo and k == 'gpu_classes' and set(v or []) <= set(hr.get(k) or []))        # названная группа с БОЛЬШИМ набором классов карты — годится (добавлены вручную, к4 13.12)
    if any(_chuzhoe(k, v) for k, v in wr.items()):      # всё, что просит тело (и класс карты), — своих названий и чисел здесь нет: их даёт профиль
        return 'другие ресурсы или класс GPU'
    if named:
        return None
    made, started = _ts(group.get('create_time')), _ts(st.get('start_time'))
    if made is None:
        return 'нет времени создания'
    if started is not None and started - made > 5:
        return 'недавно стартовала' if now - started < MIN_IDLE_AFTER_START_S else None
    return 'не стартовала и свежая — хозяин может ещё ждать' if now - made < MIN_AGE_NEVER_STARTED_S else None


def patch_group(MG, name: str, doc: dict) -> tuple[int, str]:
    req = urllib.request.Request(f'{MG.API}/{name}', data=json.dumps(doc).encode(), method='PATCH',
                                 headers={'Salad-Api-Key': os.environ['SALAD_API_KEY'], 'User-Agent': 'remlab-mesh/1.0', 'Content-Type': 'application/merge-patch+json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, ''
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:200].decode('utf-8', 'replace')
    except Exception as e:  # noqa: BLE001
        return 599, f'{type(e).__name__}: {str(e)[:100]}'


def adopt(MG, name: str, group: dict, body: dict, patch=patch_group, sleep=time.sleep) -> str | None:
    """Переписать окружение и команду готовой группы под новое тело. None — переписано и группа осталась готовой; иначе причина."""
    have, want = group.get('container') or {}, body['container']
    env = {str(k): str(v) for k, v in (want.get('environment_variables') or {}).items()}
    env_patch: dict = {k: None for k in (have.get('environment_variables') or {}) if k not in env}      # merge-patch: лишний ключ удаляется только явным null
    env_patch.update(env)
    command = want.get('command') or []
    container: dict = {'environment_variables': env_patch, 'priority': want.get('priority')}
    if command != (have.get('command') or []):
        container['command'] = command or None
    code, why = patch(MG, name, {'container': container, 'priority': body.get('priority')})
    if code >= 300:
        return f'PATCH HTTP {code} {why}'
    for _ in range(6):
        sleep(2)
        c, g = MG.api(f'/{name}')
        if c != 200:
            continue
        got = g.get('container') or {}
        if ((g.get('current_state') or {}).get('status') == 'stopped' and not g.get('pending_change')
                and {k: str(v) for k, v in (got.get("environment_variables") or {}).items() if v is not None} == env and (got.get('command') or []) == command):
            return None
    return 'после PATCH группа не осталась готовой или окружение/команда не те'


def pick(MG, body: dict, explicit: str | None = None, say_fn=print, now: float | None = None, patch=patch_group, sleep=time.sleep, tries: int = 3, strogo: bool = False) -> tuple[str | None, str]:
    """Найти, занять замком и переписать готовую группу. `explicit` — имя (тогда только она). Возвращает (имя, '') или (None, причина). `body` правится: имя и DEPLOYMENT_EPOCH."""
    now = time.time() if now is None else now
    code, data = MG.api('')
    if code != 200:
        return None, f'список групп не прочитан: HTTP {code}'
    groups = sorted((g for g in data.get('items') or [] if not explicit or g.get('name') == explicit), key=lambda g: str(g.get('create_time')), reverse=True)
    if explicit and not groups:
        return None, f'группы {explicit} нет'
    old_name, attempts, last = body.get('name', ''), 0, 'подходящей готовой группы (тот же образ и ресурсы) нет'
    svoyo = str(old_name or '')                      # имя, под которым прогон создал бы свою группу, — оно же у его `--stop-only`
    for g in groups:
        name = g.get('name', '')
        why = unsuitable(g, body, now, bool(explicit), strogo)
        if why:
            last = f'{name}: {why}' if explicit else last
            continue
        if KD.foreign_holder(name) or not claim(name):
            last = f'{name}: занята другим процессом'
            continue
        c, fresh = MG.api(f'/{name}')                  # под замком — перечитать: пока искали, группу могли взять
        why = unsuitable(fresh, body, now, bool(explicit), strogo) if c == 200 else f'HTTP {c}'
        if not why:
            env = body['container'].get('environment_variables') or {}
            if old_name and env.get('DEPLOYMENT_EPOCH'):
                env['DEPLOYMENT_EPOCH'] = env['DEPLOYMENT_EPOCH'].replace(old_name, name)
            body['name'] = body['display_name'] = old_name = name
            attempts += 1
            why = adopt(MG, name, fresh, body, patch, sleep)
        if not why:
            pometit(name, svoyo)
            say_fn(f'готовая группа {name}: взята под замок, окружение и команда переписаны, осталась stopped — новую не создаю')
            return name, ''
        say_fn(f'готовая группа {name} не годится: {why}')
        last = f'{name}: {why}'
        release(name)
        if attempts >= tries:
            break
    return None, last
