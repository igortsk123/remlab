#!/usr/bin/env python3
"""ДРАЙВЕР SALAD «ШАГ КОНВЕЙЕРА» (T-20261213-salad-prov): задания `<папка>/<ключ>.zip` (собирает `konveyer/na_uzle.py`) → одна группа low → ответы `<out>/<ключ>.otvet.zip`.
Деньги, потолок, гашение и проверка «0 нод» — общий набор `kit_driver.run_probe`; здесь только «что отправить и как забрать». Модели и товаров он не знает.

Запуск (платный, только под лёгким держателем heavy-slot --prio 2):
  heavy-slot.sh konv-shag --min-gb 0.3 --cores 1 --prio 2 --short -- python konv_trial.py --image ghcr.io/…@sha256:… --zadaniya DIR --out DIR --apply
Без --apply — только разбор: тело группы без секретов и проверка образа (группа НЕ создаётся). `--stop-only --suffix X` — погасить группу и проверить «0 нод»."""
from __future__ import annotations

import argparse
import base64
import glob
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SALAD = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, SALAD)
import kit_driver as KD  # noqa: E402
import kit_worker as KW  # noqa: E402

PREFIX = 'trial-konv'                                              # `trial-` — чужие драйверы не считают эту группу посторонней (kit_driver.SAFE_PREFIXES)
WORK_TYPE = 'cpu_konv'
CARD_NAME = 'GTX 1650 (4 GB)'                                      # у Salad нет класса без видеокарты — самая дешёвая
PORT = 8000
WORKER = os.path.join(HERE, 'worker_konv.py')
JOB_RE = re.compile(r'[^A-Za-z0-9._\-]')


def say(*a) -> None:
    KD.say(*a)


def worker_command() -> tuple[list, str]:
    return KW.bundle(WORKER)


def build_body(name: str, image: str, tier: str, class_id: str, auth: dict, life_s: int, idle_s: int, procs: int, timeout_s: int) -> dict:
    command, worker_z = worker_command()
    env = {'PORT': str(PORT), 'MAX_LIFETIME_S': str(life_s), 'IDLE_S': str(idle_s), 'KONV_PROCS': str(procs), 'KONV_TIMEOUT_S': str(timeout_s),
           'DEPLOYMENT_EPOCH': f'20261213-{name}', 'KIT_WORKER_Z': worker_z}
    return KD.group_body(name, image, tier, class_id, PORT, env, auth, command, work_type=WORK_TYPE)


def zadaniya(papka: str) -> dict:
    """{ключ: путь zip}. Ключ — имя файла без .zip, годное в job_id."""
    return {JOB_RE.sub('-', os.path.basename(p)[:-4])[:100]: p for p in sorted(glob.glob(os.path.join(papka, '*.zip'))) if not p.endswith('.otvet.zip')}


def job_id(key: str, data: bytes) -> str:
    return f'{key}-{hashlib.sha256(data).hexdigest()[:12]}'


def submit_paket(gw, inputs: dict, t: float) -> tuple[dict | None, dict]:
    ids = {}
    for key, path in inputs.items():
        with open(path, 'rb') as f:
            data = f.read()
        jid = job_id(key, data)
        body = {'job_id': jid, 'zadanie': base64.b64encode(data).decode(), 'sha256': hashlib.sha256(data).hexdigest()}
        c, r, info = KD.post_job(gw, '/jobs', body, f'/jobs/{jid}', say_fn=say)
        if c == -1:                                                # воркер задания не видит; job_id идемпотентен — один повтор
            c, r, info = KD.post_job(gw, '/jobs', body, f'/jobs/{jid}', say_fn=say)
        say(f'задание {key}: POST /jobs → {c} (тело ≈{len(body["zadanie"]) / 2 ** 20:.1f} МБ)', '' if c == 202 else str(r)[:160])
        if c != 202:
            return None, {'http': c, 'detail': r, 'sku': key, 'accepted': list(ids), 'post': info, 'reason': (info or {}).get('reason')}
        ids[key] = jid
    return {'key': 'paket', 'id': f'paket-{int(t)}', 't0': t, 'ids': ids, 'got': {}}, {}


def poll_paket(gw, out: str, cur: dict, t: float) -> tuple[str, dict]:
    """Все задания закончились? Готовые ответы забираем (sha256 сверяем) → `<out>/<ключ>.otvet.zip`."""
    running = 0
    for key, jid in cur['ids'].items():
        if key in cur['got']:
            continue
        c, v = gw.call('GET', f'/jobs/{jid}', timeout=30)
        if c == 404:                                               # контейнер перезапущен — записи о задании нет
            cur['got'][key] = {'status': 'failed', 'error': 'job_lost: воркер не знает задание (404)'}
            continue
        if c != 200 or v.get('status') in ('queued', 'running'):
            running += 1
            continue
        if v.get('status') == 'failed':
            cur['got'][key] = {'status': 'failed', 'error': str(v.get('error'))[:300], 'run_s': v.get('run_s')}
            say(f'задание {key}: ОШИБКА {v.get("error")}')
            continue
        c2, data = gw.call('GET', f'/jobs/{jid}/result', timeout=300, raw=True)
        if c2 != 200 or not isinstance(data, bytes) or hashlib.sha256(data).hexdigest() != v.get('sha256'):
            running += 1                                           # не докачали — повторим на следующем опросе (потолок денег ограничивает)
            say(f'задание {key}: ответ не получен ({c2}) или sha256 не совпал — повторю')
            continue
        with open(os.path.join(out, f'{key}.otvet.zip'), 'wb') as f:
            f.write(data)
        cur['got'][key] = {'status': 'done', 'run_s': v.get('run_s'), 'queue_s': v.get('queue_s'), 'bytes': len(data)}
        say(f'задание {key}: ответ получен, {len(data) / 2 ** 20:.1f} МБ, шаг {v.get("run_s")} с')
    if running:
        return 'running', {}
    bad = {k: x for k, x in cur['got'].items() if x['status'] != 'done'}
    with open(os.path.join(out, 'itog.json'), 'w', encoding='utf-8') as f:
        json.dump(cur['got'], f, ensure_ascii=False, indent=1)
    if bad:
        return 'failed', {'status': 'failed', 'error': f'не посчитано {len(bad)} из {len(cur["got"])}: {json.dumps(bad, ensure_ascii=False)[:300]}', 'metrics': cur['got']}
    return 'done', {'metrics': cur['got']}


def make_spec(a, inputs: dict) -> KD.Spec:
    def build(name, class_id, auth):
        life_s = min(a.max_min * 60 + 600, 3 * 3600)
        return build_body(name, a.image, a.tier, class_id, auth, life_s, a.idle_s, a.procs, a.step_timeout_s)

    def preflight():
        if not inputs:
            return False, f'нет заданий *.zip в {a.zadaniya}'
        big = [k for k, p in inputs.items() if os.path.getsize(p) > 110 * 2 ** 20]
        if big:
            return False, f'задания больше 110 МБ не отправить: {big[:4]}'
        os.makedirs(a.out, exist_ok=True)
        return True, f'заданий {len(inputs)}, всего {sum(os.path.getsize(p) for p in inputs.values()) / 2 ** 20:.0f} МБ'

    return KD.Spec(prefix=PREFIX, card=a.card, model='cpu-konv', jobs=['paket'], build_body=build,
                   submit=lambda gw, k, t: submit_paket(gw, inputs, t), poll=lambda gw, cur, t: poll_paket(gw, a.out, cur, t),
                   preflight=preflight, ready_keys=('version', 'libs', 'procs'), z_keys=('KIT_WORKER_Z',), worker_file=WORKER, work_type=WORK_TYPE)


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--image', required=False, help='образ по digest')
    ap.add_argument('--zadaniya', default='', help='папка с <ключ>.zip')
    ap.add_argument('--out', default='', help='куда класть <ключ>.otvet.zip и сводку денег')
    ap.add_argument('--card', default=CARD_NAME)
    ap.add_argument('--tier', default='low', choices=['low'], help='только low (владелец TG 5947: повышение не работает)')
    ap.add_argument('--procs', type=int, default=2, help='заданий одновременно на ноде (4 vCPU, шаг берёт 2)')
    ap.add_argument('--step-timeout-s', type=int, default=900)
    ap.add_argument('--probe-cap', type=float, default=1.0)
    ap.add_argument('--cap', type=float, default=1.0)
    ap.add_argument('--max-min', type=int, default=45)
    ap.add_argument('--running-min', type=int, default=20)
    ap.add_argument('--health-min', type=int, default=8)
    ap.add_argument('--start-min', type=int, default=20)
    ap.add_argument('--ready-min', type=int, default=25)
    ap.add_argument('--stall-min', type=int, default=5)
    ap.add_argument('--stall-gb', type=float, default=0.05)
    ap.add_argument('--job-min', type=int, default=0)
    ap.add_argument('--idle-s', type=int, default=600)
    ap.add_argument('--suffix', default='')
    ap.add_argument('--stop-only', action='store_true')
    ap.add_argument('--apply', action='store_true')
    return ap


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    a.tier_fallback = False                                        # без лестницы тарифов: нет машин low — стоп, шаг остаётся дома
    a.series = ''
    a.suffix = a.suffix or (KD.new_suffix() + (f'-v{KD.worker_version(a.image, WORKER)}' if a.image else ''))
    import bench_run as BR
    import migrate_groups as MG
    if a.stop_only:
        MG.env_from_file()
        return 0 if KD.stop_and_verify(BR, f'{PREFIX}-{a.suffix}') else 1
    if not (a.image and a.zadaniya and a.out):
        sys.exit('нужны --image, --zadaniya и --out')
    return KD.run_probe(a, MG, BR, make_spec(a, zadaniya(os.path.expanduser(a.zadaniya))))


if __name__ == '__main__':
    sys.exit(main())
