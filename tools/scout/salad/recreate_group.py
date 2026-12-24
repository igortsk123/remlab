#!/usr/bin/env python3
"""ПЕРЕСОЗДАТЬ ОДНУ ГРУППУ SALAD ПОД ТЕМ ЖЕ ИМЕНЕМ — с новыми ресурсами, тем же образом (T-20261020-17).

ЗАЧЕМ (20.10). Память группы надо поднять до 24 ГБ (сбои 3090 = нехватка ОЗУ машины, решение
владельца). PATCH `resources` создаёт у группы новую версию: обещанное документацией «реплики на
подходящих машинах остаются» не выполнилось — нода оборвалась посреди задания, а инстансы версии 2
пришли БЕЗ `ssh_port`, и пул (`ssh_run.instances`) их не видит, хотя Salad за них берёт деньги.
Группы, созданные POST'ом (`migrate_groups.py`, 04.09), SSH получили — поэтому пересоздание.

ПОЧЕМУ ТО ЖЕ ИМЯ. Живой конвейер читает список групп ОДИН раз при старте (`ssh_run.GROUPS` из
`SALAD_GROUP`), сторожа и окно batch — из `salad.env` и `rules/salad-groups.json`. Новое имя
потребовало бы перезапуска волны и правки трёх мест; старое — ничего.

ЧТО ДЕЛАЕТ: GET образца (по умолчанию сама группа) → тело как у `migrate_groups.build_body` (тот же
digest образа, ADR-0154; env, сеть, пробы — с факта) + новая память → stop → DELETE → дождаться 404 →
POST → GET-сверка. Без --apply печатает тело без секретов и ничего не меняет.

    ~/venvs/scout/bin/python recreate_group.py mesh-low-4 --memory 24576                 # разбор
    ~/venvs/scout/bin/python recreate_group.py mesh-low-4 --memory 24576 --apply
    ~/venvs/scout/bin/python recreate_group.py mesh-batch-3 --memory 24576 --no-autostart --apply
    ~/venvs/scout/bin/python recreate_group.py mesh-low-8 --donor mesh-low-6 --memory 24576 --gpu "RTX A5000" \\
        --replicas 30 --no-autostart --create-only            # группа только на A5000 (без --apply — разбор)
    ~/venvs/scout/bin/python recreate_group.py mesh-try-1 --donor mesh-low-8 --memory 24576 \\
        --gpu-exact "RTX 3090 Ti (24 GB)" --replicas 2 --no-autostart --create-only   # класс, которого нет у образца
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request

import migrate_groups as MG
import salad_groups as SG
import salad_ceiling as SC


def wait(pred, timeout_s: float, every_s: float = 5.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if pred():
            return True
        time.sleep(every_s)
    return False


def gpu_classes() -> dict[str, str]:
    """id → имя всех классов GPU организации (`MG.api` ходит только в контейнеры проекта)."""
    url = MG.API.split('/projects/')[0] + '/gpu-classes'
    req = urllib.request.Request(url, headers={'Salad-Api-Key': os.environ['SALAD_API_KEY'],
                                               'User-Agent': 'remlab-mesh/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return {c['id']: c['name'] for c in (json.loads(r.read()).get('items') or [])}
    except Exception as e:  # noqa: BLE001 — пусто = отказ создавать в main()
        print(f'gpu-classes: {type(e).__name__}: {str(e)[:100]}')
        return {}


def pick_gpu(donor_ids: list[str], classes: dict[str, str], wanted: list[str]) -> list[str]:
    """Классы GPU для новой группы — ПОДМНОЖЕСТВО классов образца, по имени без «(24 GB)».

    ЗАЧЕМ (20.10, владелец «только A5000»). С 16.10 новые RTX 3090 умирают на первом же задании
    (обрывы на задание 4 % 05.09 → 59 % 20.10), A5000 — нет. Отсечь 3090 на стороне Salad можно
    только списком `gpu_classes` при создании группы. Ищем лишь среди классов образца: у Salad есть
    одноимённые классы разной памяти («RTX 3060 (12 GB)» и «(8 GB)»), а образец уже отобран под
    модель по видеопамяти. Не нашлось или неоднозначно — отказ, а не тихий выбор."""
    out = []
    for w in wanted:
        key = w.strip().lower()
        hit = [i for i in donor_ids if classes.get(i, '').split(' (')[0].strip().lower() == key]
        if len(hit) != 1:
            have = sorted(classes.get(i, i) for i in donor_ids)
            raise ValueError(f'GPU «{w}»: у образца совпадений {len(hit)}, есть {have}')
        if hit[0] not in out:
            out.append(hit[0])
    return out


def pick_gpu_exact(classes: dict[str, str], wanted: list[str]) -> list[str]:
    """Классы GPU по ТОЧНОМУ ПОЛНОМУ имени среди ВСЕХ классов организации («RTX 3090 Ti (24 GB)»).

    ЗАЧЕМ (21.10, проба 3090 Ti). `pick_gpu` ищет только среди классов образца, а у живых групп после 20.10 их
    один — A5000; взять класс, которого у образца нет, нельзя. Здесь имя полное, с памятью: одноимённые классы
    разной памяти так не путаются. Регистр и крайние пробелы не важны. Ровно одно совпадение, иначе отказ."""
    out = []
    for w in wanted:
        key = w.strip().lower()
        hit = [i for i, n in classes.items() if n.strip().lower() == key]
        if len(hit) != 1:
            raise ValueError(f'GPU «{w}»: у организации совпадений {len(hit)} по полному имени, есть {sorted(classes.values())}')
        if hit[0] not in out:
            out.append(hit[0])
    return out


IMAGE_RE = r'^ghcr\.io/igortsk123/mesh-hunyuan@sha256:[0-9a-f]{64}$'
ENV_KEY_RE = r'^[A-Z_][A-Z0-9_]*$'


def apply_overrides(body: dict, image: str | None, env_pairs: list[str] | None) -> dict:
    """ОПЫТНАЯ ГРУППА НА ДРУГОМ ОБРАЗЕ (T-20261106-85: `mesh-color-1`, слой color03). По умолчанию образ — боевой
    (`MG.IMAGE`, ADR-0154), и так остаётся. `--image` — только наш репозиторий и только по digest: тег можно
    перевесить, и группа молча уехала бы на другой код. `--env K=V` — переменные поверх образца (например
    `PIPELINE_VERSION=color03`: комплекты опыта ложатся в свою папку, а не в боевую v2). Ключи с TOKEN/KEY/SECRET
    не переопределяются: секреты группы приходят с образца, перебить их опечаткой — сломать приёмник. Отказ — ValueError."""
    import re
    if image:
        if not re.fullmatch(IMAGE_RE, image):
            raise ValueError(f'--image {image!r}: только ghcr.io/igortsk123/mesh-hunyuan@sha256:<64 hex>')
        body['container']['image'] = image
    env = body['container']['environment_variables']
    for pair in env_pairs or []:
        k, sep, v = pair.partition('=')
        if not sep or not re.fullmatch(ENV_KEY_RE, k):
            raise ValueError(f'--env {pair!r}: нужно KEY=значение, ключ латиницей в верхнем регистре')
        if any(s in k for s in ('TOKEN', 'KEY', 'SECRET', 'PASSWORD')):
            raise ValueError(f'--env {k}: секреты группы не переопределяются (приходят с образца)')
        env[k] = v
    return body


def self_donor_refusal(group: str, donor: str | None) -> str:
    """Группа-очередь по САМОЙ СЕБЕ не пересоздаётся (T-20261106-85/3, 06.11 21:36): образец удаляется вместе с
    группой, а Salad держит имя удалённой группы долго (`name_conflict` больше 50 мин при наших 20 мин попыток).
    Создание срывается — и ни группы, ни образца для `--create-only`. Группу-очередь создаёт `queue_setup.py` по
    живому образцу (`--donor`), для своего класса GPU — `--gpu-exact`. '' — можно; иначе текст отказа."""
    if SG.queue_of(group) and (donor or group) == group:
        return (f'{group}: группа очереди по самой себе не пересоздаётся (образец удалится вместе с ней, а имя Salad '
                f'держит долго) — удали её и создай через queue_setup.py --donor <живая группа-очередь>')
    return ''


def keep_queue(body: dict, donor: dict, group: str) -> dict:
    """Связь с очередью Salad при пересоздании (T-20261106-85/3). `MG.build_body` её не переносит: пересозданная
    группа-очередь (`queue` в rules/salad-groups.json, например `mesh-q-color-canary`) вышла бы без `queue_connection`,
    и задания висели бы `pending` — машина есть, а очередь её не видит (тот же случай описан в `queue_setup.py`).
    Связь задаётся только при создании, поэтому берём её у образца, но только если она указывает на очередь из правил.
    Группа без очереди в правилах — связи не будет, даже если у образца она есть. Отказ — ValueError."""
    want = SG.queue_of(group)
    if not want:
        body.pop('queue_connection', None)
        return body
    qc = donor.get('queue_connection') or {}
    if qc.get('queue_name') != want:
        raise ValueError(f'{group}: по правилам очередь {want!r}, а у образца queue_connection {qc or "нет"} — '
                         f'не пересоздаю (без связи задания висят pending; новую группу-очередь создаёт queue_setup.py)')
    body['queue_connection'] = {k: qc[k] for k in ('path', 'port', 'queue_name') if k in qc}
    return body


def summary(body: dict) -> str:
    c = body['container']
    r = c['resources']
    return (f"имя {body['name']}, образ …{c['image'][-12:]}, тариф {body.get('priority')}, реплик {body['replicas']}, "
            f"autostart {body.get('autostart_policy')}, cpu {r.get('cpu')}, memory {r.get('memory')}, "
            f"диск {r.get('storage_amount')}, GPU-классов {len(r.get('gpu_classes') or [])}, "
            f"env {sorted(k for k in c['environment_variables'] if 'TOKEN' not in k and 'KEY' not in k)}, "
            f"сеть {'да' if body.get('networking') else 'нет'}, пробы "
            f"{[k for k in ('readiness_probe', 'startup_probe', 'liveness_probe') if body.get(k)]}, "
            f"очередь {(body.get('queue_connection') or {}).get('queue_name') or 'нет'}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('group')
    ap.add_argument('--memory', type=int, required=True)
    ap.add_argument('--donor', default=None)
    ap.add_argument('--replicas', type=int, default=None)
    ap.add_argument('--no-autostart', action='store_true', help='не стартовать после создания (batch вне окна)')
    ap.add_argument('--gpu', default=None, help='оставить только эти GPU образца, через запятую: "RTX A5000"')
    ap.add_argument('--gpu-exact', default=None,
                    help='классы GPU организации по точному полному имени, через запятую: "RTX 3090 Ti (24 GB)"')
    ap.add_argument('--image', default=None,
                    help='опытная группа: другой образ, только ghcr.io/igortsk123/mesh-hunyuan@sha256:… (по умолчанию боевой)')
    ap.add_argument('--env', action='append', default=[], help='переменная поверх образца KEY=значение, можно несколько')
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--create-only', action='store_true', help='группа уже удалена (прошлый запуск упёрся в name_conflict)')
    a = ap.parse_args()
    if a.gpu and a.gpu_exact:
        return print('--gpu и --gpu-exact вместе не задаются') or 2
    if not a.group.startswith('mesh-') or not 1024 <= a.memory <= 61440:
        return print('группа не mesh-* или память вне 1024–61440 МБ') or 2
    why = self_donor_refusal(a.group, a.donor)
    if why:
        return print(why) or 2
    MG.env_from_file()
    code, donor = MG.api(f'/{a.donor or a.group}')
    if code != 200 or 'container' not in donor:
        return print(f'образец не прочитан: HTTP {code} {str(donor)[:150]}') or 1
    if donor['container'].get('image') != MG.IMAGE:
        print(f'!! образ образца {donor["container"].get("image")} ≠ боевого {MG.IMAGE} — беру боевой (ADR-0154)')
    tier = SG.tier(a.group)
    if tier == '?':
        return print(f'{a.group}: нет тарифа в rules/salad-groups.json — не пересоздаю') or 2
    body = MG.build_body(donor, {'name': a.group, 'tier': tier, 'replicas': a.replicas or donor.get('replicas') or 1})
    body['container']['resources']['memory'] = a.memory
    body['container']['environment_variables']['DEPLOYMENT_EPOCH'] = f'{time.strftime("%Y%m%d")}-{a.group}'
    body['autostart_policy'] = not a.no_autostart
    try:
        apply_overrides(body, a.image, a.env)
        keep_queue(body, donor, a.group)
    except ValueError as e:
        return print(e) or 2
    if a.image:
        print(f'!! ОПЫТНЫЙ образ {a.image} вместо боевого (--image)')
    if a.env:
        print(f'переменные поверх образца: {", ".join(p.split("=", 1)[0] + "=" + p.split("=", 1)[1] for p in a.env)}')
    if a.gpu or a.gpu_exact:
        classes = gpu_classes()
        if not classes:
            return print('классы GPU организации не прочитаны — не создаю') or 1
        try:
            ids = (pick_gpu_exact(classes, a.gpu_exact.split(',')) if a.gpu_exact
                   else pick_gpu(body['container']['resources']['gpu_classes'], classes, a.gpu.split(',')))
        except ValueError as e:
            return print(e) or 2
        body['container']['resources']['gpu_classes'] = ids
        print('GPU:', ', '.join(classes[i] for i in ids))
    print('создам:', summary(body))
    if not a.apply:
        return print('\nэто разбор без действий. Выполнить: --apply') or 0

    okc, why = SC.admit(MG, a.group, int(body.get('replicas') or 1))             # предел живых машин Salad — до сноса старой группы (T-20261124-58)
    print(why)
    if not okc:
        return 1
    if a.create_only:
        if MG.api(f'/{a.group}')[0] != 404:
            return print(f'{a.group} существует — --create-only только для уже удалённой') or 2
    else:
        st, _ = MG.api(f'/{a.group}/stop', 'POST')
        print(f'стоп {a.group}: HTTP {st}')
        wait(lambda: (MG.api(f'/{a.group}')[1].get('current_state') or {}).get('status') in ('stopped', None), 180)
        st, _ = MG.api(f'/{a.group}', 'DELETE')
        print(f'удаление {a.group}: HTTP {st}')
        if not wait(lambda: MG.api(f'/{a.group}')[0] == 404, 180):
            return print('!! группа не исчезла за 3 мин — не создаю, разбери руками') or 1
    # имя освобождается не мгновенно: 20.10 после 404 ещё ≥3 мин отвечал name_conflict
    for attempt in range(1, 41):
        why = SC.series_stopped()                                                     # T-58/3: стоп серии (метка) — перед КАЖДОЙ попыткой создания (предел уже проверен до сноса)
        if why:
            SC.release(a.group)
            return print(f'!! {a.group} НЕ создана: {why} — пул без группы, верни руками') or 1
        st, resp = MG.api('', 'POST', body)
        if st == 201:
            break
        print(f'  создание, попытка {attempt}: HTTP {st} {str(resp)[:100]}', flush=True)
        time.sleep(30)
    else:
        SC.release(a.group)
        return print(f'!! {a.group} НЕ создана — пул без группы, верни руками') or 1
    code, got = MG.api(f'/{a.group}')
    r = (got.get('container') or {}).get('resources') or {}
    genv = (got.get('container') or {}).get('environment_variables') or {}
    ok = (code == 200 and r.get('memory') == a.memory
          and (got.get('container') or {}).get('image') == body['container']['image']
          and all(genv.get(p.split('=', 1)[0]) == p.split('=', 1)[1] for p in a.env)
          and (got.get('queue_connection') or {}).get('queue_name') == (body.get('queue_connection') or {}).get('queue_name'))
    print(f'создана {a.group}: HTTP {code}, memory {r.get("memory")}, образ …{(got.get("container") or {}).get("image", "")[-12:]}, '
          f'реплик {got.get("replicas")}, autostart {got.get("autostart_policy")}, версия {got.get("version")}, '
          f'статус {(got.get("current_state") or {}).get("status")}')
    return 0 if ok else 3


if __name__ == '__main__':
    sys.exit(main())
