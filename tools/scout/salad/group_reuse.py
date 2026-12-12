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
IMAGE_WAIT_TRIES, IMAGE_WAIT_PAUSE_S = 120, 20     # смена образа: ждём подготовки до 40 мин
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


def _ts(s) -> float | None:
    try:
        return calendar.timegm(time.strptime(str(s)[:19], '%Y-%m-%dT%H:%M:%S'))
    except ValueError:
        return None


def _same(v):
    return sorted(v) if isinstance(v, list) else v


def unsuitable(group: dict, body: dict, now: float, named: bool = False, any_image: bool = False) -> str | None:
    """Почему группу брать нельзя (None — можно). `named` — группу назвали по имени: проверки «хозяин может ещё ждать» не применяются (это решение зовущего)."""
    st = group.get('current_state') or {}
    have, want = group.get('container') or {}, body['container']
    if not str(group.get('name', '')).startswith('trial-'):
        return 'не проба (боевые mesh-/render- не трогаем)'
    if st.get('status') != 'stopped' or group.get('pending_change'):
        return 'не готова (не stopped или ждёт изменения)'
    if have.get('image') != want.get('image') and not (any_image and named):
        return 'другой образ'
    hr, wr = have.get('resources') or {}, want.get('resources') or {}
    if any(_same(hr.get(k)) != _same(v) for k, v in wr.items()):      # всё, что просит тело (и класс карты), — своих названий и чисел здесь нет: их даёт профиль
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
    new_image = want.get('image') if want.get('image') != have.get('image') else None      # только названная группа с --reuse-image
    if new_image:
        container['image'] = new_image
        if want.get('registry_authentication'):
            container['registry_authentication'] = want['registry_authentication']
    code, why = patch(MG, name, {'container': container, 'priority': body.get('priority')})
    if code >= 300:
        return f'PATCH HTTP {code} {why}'
    tries, pause = (IMAGE_WAIT_TRIES, IMAGE_WAIT_PAUSE_S) if new_image else (6, 2)      # новый образ Salad готовит долго (бесплатно) — ждём
    for _ in range(tries):
        sleep(pause)
        c, g = MG.api(f'/{name}')
        if c != 200:
            continue
        got = g.get('container') or {}
        if ((g.get('current_state') or {}).get('status') == 'stopped' and not g.get('pending_change')
                and {k: str(v) for k, v in (got.get('environment_variables') or {}).items()} == env and (got.get('command') or []) == command
                and (not new_image or got.get('image') == new_image)):
            return None
    return 'после PATCH группа не осталась готовой или окружение/команда не те'


def pick(MG, body: dict, explicit: str | None = None, say_fn=print, now: float | None = None, patch=patch_group, sleep=time.sleep, tries: int = 3,
         any_image: bool = False) -> tuple[str | None, str]:
    """Найти, занять замком и переписать готовую группу. `explicit` — имя (тогда только она). Возвращает (имя, '') или (None, причина). `body` правится: имя и DEPLOYMENT_EPOCH."""
    now = time.time() if now is None else now
    code, data = MG.api('')
    if code != 200:
        return None, f'список групп не прочитан: HTTP {code}'
    groups = sorted((g for g in data.get('items') or [] if not explicit or g.get('name') == explicit), key=lambda g: str(g.get('create_time')), reverse=True)
    if explicit and not groups:
        return None, f'группы {explicit} нет'
    old_name, attempts, last = body.get('name', ''), 0, 'подходящей готовой группы (тот же образ и ресурсы) нет'
    for g in groups:
        name = g.get('name', '')
        why = unsuitable(g, body, now, bool(explicit), any_image)
        if why:
            last = f'{name}: {why}' if explicit else last
            continue
        if KD.foreign_holder(name) or not claim(name):
            last = f'{name}: занята другим процессом'
            continue
        c, fresh = MG.api(f'/{name}')                  # под замком — перечитать: пока искали, группу могли взять
        why = unsuitable(fresh, body, now, bool(explicit), any_image) if c == 200 else f'HTTP {c}'
        if not why:
            env = body['container'].get('environment_variables') or {}
            if old_name and env.get('DEPLOYMENT_EPOCH'):
                env['DEPLOYMENT_EPOCH'] = env['DEPLOYMENT_EPOCH'].replace(old_name, name)
            body['name'] = body['display_name'] = old_name = name
            attempts += 1
            why = adopt(MG, name, fresh, body, patch, sleep)
        if not why:
            say_fn(f'готовая группа {name}: взята под замок, окружение и команда переписаны, осталась stopped — новую не создаю')
            return name, ''
        say_fn(f'готовая группа {name} не годится: {why}')
        last = f'{name}: {why}'
        release(name)
        if attempts >= tries:
            break
    return None, last
