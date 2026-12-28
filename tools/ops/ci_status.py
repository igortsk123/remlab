"""СОСТОЯНИЕ «CI gate» НА MAIN — по API GitHub (T-20261107-41; с 25.12 — через `gh api`, если у gh есть ключ на чтение, иначе анонимно; /jobs завершённых прогонов — из файла-кэша).

07.11 гейт был красным с 15:38 почти три часа и ~25 пушей подряд: падал один шаг, а следующие за ним шаги того же
job не исполнялись вовсе — никто не смотрел. Скрипт отвечает одной строкой «зелёный / красный: шаг X, коммит Y».

    bash tools/ops/ci-status.sh             # строка; код 0 — зелёный, 1 — красный, 2 — API не ответил
    bash tools/ops/ci-status.sh --digest    # ночь (refresh_daily): DIGEST-строка (красный — закреплённая DIGEST:! и WARN:ci_status); код 0
    python3 tools/ops/ci_status.py --selftest

Правило: берётся последний ЗАВЕРШЁННЫЙ прогон workflow «CI gate» на ветке (отменённый/пропущенный не решает — смотрим
следующий). Красный — с какого прогона подряд (первый красный после последнего зелёного) и сколько часов; упавшие шаги —
из `/runs/{id}/jobs` (job: шаг). Репозиторий — из `git remote get-url origin`, иначе igortsk123/remlab.
Подмена для проверок: CI_STATUS_FIXTURE=<папка> с runs.json и jobs-<id>.json вместо сети; CI_STATUS_NOW=<ISO> — «сейчас»."""
import io
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone

API = 'https://api.github.com'
REPO_DEFAULT = 'igortsk123/remlab'
DECISIVE = {'success', 'failure', 'timed_out', 'startup_failure'}
# Z122: мягкие job (в ci.yml job-уровня `continue-on-error: true`: plan-evidence, pyright; image-amd64 и image-manifest с Z172-n1 блокирующие — выпуск зелёный только при обеих архитектурах) — их упавший шаг прогон не краснит, а GitHub шаг всё равно пишет «failure»; без пропуска отменённый новым пушем прогон ложно краснел. Список = такие job в ci.yml (сторож test_ci_minuty)
MYAGKIE_JOB = {'plan-evidence', 'pyright'}


def repo_of_remote(url: str) -> str:
    m = re.search(r'github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$', (url or '').strip())
    return f'{m.group(1)}/{m.group(2)}' if m else REPO_DEFAULT


def repo_here() -> str:
    try:
        url = subprocess.run(['git', 'remote', 'get-url', 'origin'], capture_output=True, text=True, timeout=10,
                             cwd=os.path.dirname(os.path.abspath(__file__))).stdout
    except (OSError, subprocess.SubprocessError):
        url = ''
    return repo_of_remote(url)


def fetch(path: str, _run=subprocess.run, _open=urllib.request.urlopen):
    """GET API (или файл подмены). Исключение — наверх: «неизвестно»."""
    fx = os.environ.get('CI_STATUS_FIXTURE')
    if fx:
        if '/commits/' in path:
            with open(os.path.join(fx, 'head.json'), encoding='utf-8') as f:
                return json.load(f)
        m = re.search(r'/actions/runs/(\d+)/(?:attempts/\d+/)?jobs', path)
        with open(os.path.join(fx, f'jobs-{m.group(1)}.json' if m else 'runs.json'), encoding='utf-8') as f:
            return json.load(f)
    return _set(path, _run, _open)


KESH_MAX = 60                                          # сколько ответов /jobs помним (старые вытесняются)


def _kesh_put():
    return os.environ.get('CI_STATUS_CACHE') or os.path.expanduser('~/.cache/ci-status/jobs.json')


def _kesh_chitat(p: str) -> dict:
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _kesh_pisat(p: str, d: dict) -> None:
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(dict(list(d.items())[-KESH_MAX:]), f)
        os.replace(tmp, p)
    except OSError:
        pass                                           # кэш — только экономия запросов: не записался — идём в сеть как прежде


def _jobs_zaversheny(o) -> bool:
    return isinstance(o, dict) and bool(o.get('jobs')) and all(j.get('status') == 'completed' for j in o['jobs'])


def _set(path: str, run, opn):
    """25.12: 06:20 «HTTP Error 403: rate limit exceeded» — без токена 60 запросов в час на адрес, а сторож каждые 5 мин тянул /jobs до 8 отменённых прогонов.
    Теперь: (1) /runs/{id}/attempts/{n}/jobs ЗАВЕРШЁННОЙ попытки не меняется — читаем из файла-кэша (Re-run — новый номер попытки, новый ключ); (2) в сеть — сперва через `gh api` (ключ gh на чтение, 5000 в час; ключ сам сторож не видит
    и не печатает), нет gh/ключа/ответа — как прежде, анонимно. CI_STATUS_GH=0 выключает gh."""
    jobs = re.search(r'/actions/runs/\d+/attempts/\d+/jobs$', path) is not None      # без номера попытки /jobs отдаёт ПОСЛЕДНЮЮ — при Re-run меняется, не кэшируем
    kp = _kesh_put()
    if jobs:
        got = _kesh_chitat(kp).get(path)
        if _jobs_zaversheny(got):
            return got
    body = None
    if os.environ.get('CI_STATUS_GH') != '0':
        try:
            r = run(['gh', 'api', '-H', 'Accept: application/vnd.github+json', path], capture_output=True, text=True, timeout=25)
            if r.returncode == 0:
                body = json.loads(r.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            body = None
    if body is None:
        req = urllib.request.Request(API + path, headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'remlab-ci-status'})
        with opn(req, timeout=20) as r:
            body = json.load(r)
    if jobs and _jobs_zaversheny(body):
        d = _kesh_chitat(kp)
        d.pop(path, None)
        d[path] = body
        _kesh_pisat(kp, d)
    return body


def jobs_path(repo: str, run: dict) -> str:
    """Путь /jobs прогона. Номер попытки (`run_attempt` из списка прогонов) — в пути: Re-run того же прогона — другая попытка, другой ответ (и другой ключ кэша)."""
    base = f'/repos/{repo}/actions/runs/{run["id"]}'
    a = run.get('run_attempt')
    return f'{base}/attempts/{a}/jobs' if isinstance(a, int) and not isinstance(a, bool) and a > 0 else f'{base}/jobs'


def jobs_reader(repo: str, runs: list):
    """jobs_of для verdict: id прогона → ответ /jobs ЕГО текущей попытки (по списку прогонов)."""
    po_id = {r.get('id'): r for r in runs or []}
    return lambda i: fetch(jobs_path(repo, po_id.get(i) or {'id': i}))


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace('Z', '+00:00'))


def golova(repo: str, branch: str = 'main', fetch_=None):
    """SHA головы ветки (полные 40 hex) или None, если GitHub не ответил: тогда вердикт — по прогонам, как прежде."""
    try:
        sha = ((fetch_ or fetch)(f'/repos/{repo}/commits/{branch}') or {}).get('sha')
    except Exception:  # noqa: BLE001 — сеть, лимит, нет файла подмены
        return None
    return sha if isinstance(sha, str) and re.fullmatch(r'[0-9a-f]{40}', sha) else None


MAX_OTMENENNYH = 8   # сколько новейших отменённых прогонов проверяем на красный job (по запросу на прогон)


def otmenennyj_krasnyj(runs: list, workflow: str, jobs_of) -> list:
    """Z117 п. А: первый красный job гасит запуск (`gh run cancel`), и GitHub пишет итог «cancelled» — красное стало бы невидимым. Отменённый прогон этого workflow
    с упавшим job считаем красным (`failure`); отменённый новым пушем (concurrency, job'ы не падали) остаётся нерешающим. `jobs_of(id) → ответ API /jobs`; не ответил — прогон как был."""
    novye, proveno = [], 0
    for r in runs:
        if r.get('name') == workflow and r.get('status') == 'completed' and r.get('conclusion') == 'cancelled' and proveno < MAX_OTMENENNYH:
            proveno += 1
            try:
                if failed_steps(jobs_of(r['id'])):
                    r = {**r, 'conclusion': 'failure', 'otmenen_za_krasnyj': True}
            except Exception:  # noqa: BLE001 — не знаем: не решающий, как прежде
                pass
        novye.append(r)
    return novye


def verdict(runs: list, workflow: str = 'CI gate', jobs_of=None, head_sha: str = None) -> dict:
    """Из списка прогонов (новые первыми, как отдаёт API): последний решающий, начало красной полосы. `jobs_of` — чтение job'ов прогона: отменённый с красным job считается красным."""
    if jobs_of:
        runs = otmenennyj_krasnyj(runs, workflow, jobs_of)
    if head_sha:                                                    # 25.12: «CI снова зелёный» по СТАРОМУ коммиту, пока «CI gate» головы main отменён (gate упал, потом отмена) — голова не зелёная
        gol = sorted((r for r in runs if r.get('name') == workflow and r.get('status') == 'completed' and r.get('head_sha') == head_sha),
                     key=lambda r: r.get('created_at') or '', reverse=True)
        if gol and gol[0].get('conclusion') == 'cancelled':           # отмена новым пушем сюда не попадает: у новой головы своего завершённого прогона ещё нет
            runs = [{**r, 'conclusion': 'failure', 'otmenen_golova': True} if r is gol[0] else r for r in runs]
    rs = [r for r in runs if r.get('name') == workflow and r.get('status') == 'completed' and r.get('conclusion') in DECISIVE]
    rs.sort(key=lambda r: r.get('created_at') or '', reverse=True)
    if not rs:
        return {'state': 'unknown', 'why': f'нет завершённых прогонов «{workflow}»'}
    last = rs[0]
    if last['conclusion'] == 'success':
        return {'state': 'green', 'last': last}
    first, closed = last, False
    for r in rs[1:]:
        if r['conclusion'] == 'success':
            closed = True
            break
        first = r
    return {'state': 'red', 'last': last, 'first': first, 'closed': closed, 'n': rs.index(first) + 1}


def failed_steps(jobs: dict) -> list:
    out = []
    for j in (jobs or {}).get('jobs') or []:
        if j.get('name') in MYAGKIE_JOB:
            continue
        bad, otmena = [], False
        for s in j.get('steps') or []:
            sc = s.get('conclusion')
            if sc == 'cancelled':
                otmena = True
            elif sc in ('failure', 'timed_out') and not (otmena and j.get('conclusion') == 'cancelled'):
                bad.append(s.get('name', '?'))        # 25.12 (ef2a772d): шаг упал ПОСЛЕ отмены в отменённом job («Stop containers» при уборке) — это следствие отмены новым пушем, не красный
        # Z117 п. А: job, чей шаг остановки погасил запуск, сам получает итог «cancelled», а упавший шаг в нём остаётся — такой job тоже красный
        if j.get('conclusion') not in ('failure', 'timed_out') and not bad:
            continue
        out.append(f"{j.get('name', '?')}: {bad[0] if bad else 'job упал без шага'}" + (f' (+{len(bad) - 1})' if len(bad) > 1 else ''))
    return out


def _hours(h: float) -> str:
    return (f'{h:.1f}'.replace('.', ',') if h < 10 else f'{h:.0f}') + ' ч'


def line(v: dict, steps: list, now: datetime, branch: str = 'main') -> str:
    if v['state'] == 'unknown':
        return f'CI на {branch}: неизвестно — {v["why"]}'
    last = v['last']
    sha = (last.get('head_sha') or '')[:8]
    if v['state'] == 'green':
        return f'CI на {branch}: зелёный · коммит {sha} · {_ts(last["created_at"]).strftime("%d.%m %H:%M")} UTC'
    first = v['first']
    age = _hours((now - _ts(first['created_at'])).total_seconds() / 3600)
    since = age if v['closed'] else f'≥ {age} (зелёного в выборке нет)'
    what = '; '.join(steps) if steps else ('прогон отменён' if last.get('otmenen_golova') else 'шаг не известен')
    return (f'CI на {branch}: красный {since}, прогонов подряд {v["n"]} · шаг {what} · коммит {sha}'
            + (f' (первый красный {(first.get("head_sha") or "")[:8]})' if first is not last else ''))


def status(repo: str, branch: str, workflow: str, now: datetime, wfile: str = 'ci.yml') -> tuple[str, int]:
    try:
        # прогоны ОДНОГО workflow: общий список /actions/runs делят memory-audit и выкладка — 100 строк были ~1,5 ч гейта
        runs = fetch(f'/repos/{repo}/actions/workflows/{wfile}/runs?branch={branch}&status=completed&per_page=100').get('workflow_runs') or []
    except Exception as e:  # сеть, лимит API, плохой JSON — честное «неизвестно», не зелёный
        return f'CI на {branch}: неизвестно — API GitHub не ответил ({type(e).__name__}: {str(e)[:80]})', 2
    v = verdict(runs, workflow, jobs_of=jobs_reader(repo, runs), head_sha=golova(repo, branch))
    steps = []
    if v['state'] == 'red':
        try:
            steps = failed_steps(fetch(jobs_path(repo, v['last'])))
        except Exception as e:
            steps = [f'не прочитан ({type(e).__name__})']
    return line(v, steps, now, branch), {'green': 0, 'red': 1}.get(v['state'], 2)


def status_commit(repo: str, sha: str, workflow: str = 'CI gate', wfile: str = 'ci.yml') -> tuple[str, int]:
    """CI ОДНОГО КОММИТА (Z172-n4: «main зелёный» не доказывает, что именно этот коммит прошёл; очередь пушей ждала фиксированные 90 с и шла дальше).
    Код 0 — прогон «CI gate» этого коммита завершён успешно; 1 — завершён красным; 2 — прогона нет, он идёт, отменён или API не ответил: ждать, зелёным не считать."""
    if not re.fullmatch(r'[0-9a-f]{7,40}', sha or ''):
        return f'CI коммита: неверный SHA {sha!r}', 2
    try:
        runs = fetch(f'/repos/{repo}/actions/workflows/{wfile}/runs?head_sha={sha}&per_page=20').get('workflow_runs') or []
    except Exception as e:  # сеть, лимит API, плохой JSON — честное «неизвестно», не зелёный
        return f'CI коммита {sha[:9]}: неизвестно — API GitHub не ответил ({type(e).__name__}: {str(e)[:80]})', 2
    mine = sorted((r for r in runs if r.get('name') == workflow and str(r.get('head_sha') or '').startswith(sha)), key=lambda r: r.get('created_at') or '', reverse=True)
    if not mine:
        return f'CI коммита {sha[:9]}: прогона «{workflow}» ещё нет', 2
    r = mine[0]
    if r.get('status') != 'completed':
        return f'CI коммита {sha[:9]}: идёт ({r.get("status")})', 2
    if r.get('conclusion') == 'success':
        return f'CI коммита {sha[:9]}: зелёный', 0
    if r.get('conclusion') in DECISIVE:
        return f'CI коммита {sha[:9]}: красный ({r.get("conclusion")})', 1
    return f'CI коммита {sha[:9]}: прогон {r.get("conclusion")} — решения нет', 2


def main(argv: list) -> int:
    if '--selftest' in argv:
        return _selftest()
    if '--commit' in argv:                                          # CI одного коммита (очередь пушей, ochered-shablon.sh): bash tools/ops/ci-status.sh --commit <sha>
        repo = argv[argv.index('--repo') + 1] if '--repo' in argv else repo_here()
        text, rc = status_commit(repo, argv[argv.index('--commit') + 1] if len(argv) > argv.index('--commit') + 1 else '')
        print(text)
        return rc
    branch = argv[argv.index('--branch') + 1] if '--branch' in argv else 'main'
    workflow = argv[argv.index('--workflow') + 1] if '--workflow' in argv else 'CI gate'
    repo = argv[argv.index('--repo') + 1] if '--repo' in argv else repo_here()
    now = _ts(os.environ['CI_STATUS_NOW']) if os.environ.get('CI_STATUS_NOW') else datetime.now(timezone.utc)
    wfile = argv[argv.index('--workflow-file') + 1] if '--workflow-file' in argv else 'ci.yml'
    text, rc = status(repo, branch, workflow, now, wfile)
    if '--digest' in argv:
        # красный — закреплённой строкой «❗» (`refresh_digest.py`: DIGEST:! — всегда, сразу за заголовком), остальное — обычной
        print(('DIGEST:!' if rc == 1 else 'DIGEST:') + text)
        if rc == 1:
            print('WARN:ci_status: ' + text.split(': ', 1)[1])
        return 0
    print(text)
    return rc


def _run(i, sha, concl, at, status='completed', name='CI gate'):
    return {'id': i, 'name': name, 'head_sha': sha * 5, 'status': status, 'conclusion': concl, 'created_at': at}


def _selftest() -> int:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scout'))
    import remlab_tmp
    remlab_tmp.use('ci-status')
    import tempfile
    bad = []

    def check(cond, msg, got=None):
        print(('OK   ' if cond else 'FAIL ') + msg + ('' if cond else f': {got!r}'))
        if not cond:
            bad.append(msg)

    now = _ts('2026-11-07T18:00:00Z')
    # подставной ответ API: новые первыми, чужой workflow и незавершённый вперемешку
    runs = [_run(9, 'e9a1', None, '2026-11-07T17:59:00Z', status='in_progress'),
            _run(8, 'cc0b', 'failure', '2026-11-07T17:58:00Z'),
            _run(7, 'aaaa', 'success', '2026-11-07T17:57:00Z', name='memory-audit'),
            _run(6, '11cb', 'cancelled', '2026-11-07T17:56:00Z'),
            _run(5, '6f23', 'failure', '2026-11-07T15:38:00Z'),
            _run(4, '7584', 'success', '2026-11-07T15:35:00Z'),
            _run(3, '9e0b', 'failure', '2026-11-07T13:00:00Z')]
    v = verdict(runs)
    check(v['state'] == 'red' and v['last']['id'] == 8 and v['first']['id'] == 5 and v['closed'] and v['n'] == 2,
          'красный: последний решающий (в работе, чужой и отменённый не решают), полоса — с первого красного после зелёного', v)
    jobs = {'jobs': [{'name': 'planner', 'conclusion': 'success', 'steps': []},
                     {'name': 'gate', 'conclusion': 'failure', 'steps': [
                         {'name': 'Run pnpm install', 'conclusion': 'success'},
                         {'name': 'Run node tools/ops/demo-realistic.mjs --selftest', 'conclusion': 'failure'},
                         {'name': 'Run pnpm test', 'conclusion': 'skipped'}]}]}
    st = failed_steps(jobs)
    check(st == ['gate: Run node tools/ops/demo-realistic.mjs --selftest'], 'упавший шаг — job: шаг, пропущенные не в счёт', st)
    t = line(v, st, now)
    check(t.startswith('CI на main: красный 2,4 ч, прогонов подряд 2 · шаг gate: Run node tools/ops/demo-realistic.mjs')
          and 'коммит cc0bcc0b' in t and 'первый красный 6f236f23' in t, 'строка красного: часы с первого красного, шаг, коммиты', t)
    v2 = verdict([_run(2, 'abcd', 'success', '2026-11-07T17:00:00Z'), _run(1, 'dddd', 'failure', '2026-11-07T16:00:00Z')])
    t2 = line(v2, [], now)
    check(v2['state'] == 'green' and t2 == 'CI на main: зелёный · коммит abcdabcd · 07.11 17:00 UTC', 'зелёный — последний решающий', t2)
    v3 = verdict([_run(2, 'abcd', 'failure', '2026-11-07T06:00:00Z')])
    check(v3['state'] == 'red' and not v3['closed'] and '≥ 12 ч (зелёного в выборке нет)' in line(v3, [], now),
          'зелёного в выборке нет — «≥ N ч»', line(v3, [], now))
    check(verdict([_run(1, 'x', None, '2026-11-07T17:00:00Z', status='in_progress')])['state'] == 'unknown', 'нет завершённых — неизвестно')
    # Z117 п. А: первый красный job гасит запуск → итог «cancelled»; красное не должно пропасть. Отмена новым пушем (job'ы не падали) — по-прежнему не решает
    prog = [_run(3, 'cafe', 'cancelled', '2026-11-07T17:00:00Z'), _run(2, 'bead', 'success', '2026-11-07T16:00:00Z')]
    krasnyj = lambda i: jobs
    chistyj = lambda i: {'jobs': [{'name': 'gate', 'conclusion': 'cancelled', 'steps': [{'name': 'Run pnpm test', 'conclusion': 'cancelled'}]}]}
    sam_pogasil = lambda i: {'jobs': [{'name': 'ops', 'conclusion': 'cancelled', 'steps': [{'name': 'Run pytest', 'conclusion': 'failure'},
                                                                                         {'name': 'Остановить запуск — этот job красный', 'conclusion': 'cancelled'}]}]}

    def net_otveta(i):
        raise OSError('API')
    v4 = verdict(prog, jobs_of=krasnyj)
    check(v4['state'] == 'red' and v4['last']['id'] == 3 and v4['last'].get('otmenen_za_krasnyj'), 'отменённый прогон с упавшим job — красный (п. А)', v4)
    check(verdict(prog, jobs_of=sam_pogasil)['state'] == 'red' and failed_steps(sam_pogasil(3)) == ['ops: Run pytest'],
          'job с упавшим шагом, сам получивший «cancelled» от шага остановки — красный, виден шаг')
    myagkij = lambda i: {'jobs': [{'name': 'pyright', 'conclusion': 'failure', 'steps': [{'name': 'Run python3 tools/ops/pyright_changed.py', 'conclusion': 'failure'}]},
                                  {'name': 'gate', 'conclusion': 'cancelled', 'steps': [{'name': 'Run pnpm test', 'conclusion': 'cancelled'}]}]}
    check(verdict(prog, jobs_of=myagkij)['state'] == 'green' and failed_steps(myagkij(3)) == [], 'мягкий job (pyright) упал, прогон отменён новым пушем — не красный (Z122)')
    uborka = lambda i: {'jobs': [{'name': 'e2e (5)', 'conclusion': 'cancelled', 'steps': [{'name': 'Run pnpm e2e', 'conclusion': 'cancelled'}, {'name': 'Stop containers', 'conclusion': 'failure'}]},
                                 {'name': 'gate', 'conclusion': 'cancelled', 'steps': [{'name': 'Run pnpm test', 'conclusion': 'cancelled'}]}]}
    check(failed_steps(uborka(3)) == [] and verdict(prog, jobs_of=uborka)['state'] == 'green',
          'отменён новым пушем, а «Stop containers» упал уже при отмене (ef2a772d, 25.12) — не красный', (failed_steps(uborka(3)), verdict(prog, jobs_of=uborka)))
    nastoyashchij = lambda i: {'jobs': [{'name': 'e2e (5)', 'conclusion': 'cancelled', 'steps': [{'name': 'Run pnpm e2e', 'conclusion': 'failure'}, {'name': 'Stop containers', 'conclusion': 'failure'},
                                                                                        {'name': 'Post', 'conclusion': 'cancelled'}]}]}
    check(failed_steps(nastoyashchij(3)) == ['e2e (5): Run pnpm e2e (+1)'] and verdict(prog, jobs_of=nastoyashchij)['state'] == 'red',
          'упал шаг до отмены (настоящий failure) — красный, виден первый упавший шаг', failed_steps(nastoyashchij(3)))
    check(failed_steps({'jobs': [{'name': 'e2e (5)', 'conclusion': 'failure', 'steps': [{'name': 'Run pnpm e2e', 'conclusion': 'cancelled'}, {'name': 'Stop containers', 'conclusion': 'failure'}]}]}) == ['e2e (5): Stop containers'],
          'job закончился как failure — упавший шаг считается как прежде')
    check(verdict(prog, jobs_of=chistyj)['state'] == 'green', 'отменённый новым пушем (job не падал) — не решает', verdict(prog, jobs_of=chistyj))
    check(verdict(prog, jobs_of=net_otveta)['state'] == 'green' and verdict(prog)['state'] == 'green', 'API job’ов не ответил или не просили — отменённый не решает, как прежде')
    check(verdict([_run(5, 'f00d', 'cancelled', '2026-11-07T17:00:00Z', name='memory-audit')], jobs_of=krasnyj)['state'] == 'unknown', 'чужой workflow не трогаем')
    # 25.12: голова main — «CI gate» отменён после упавшего gate, а прежний зелёный — другой коммит: «зелёный» нельзя (ложное «CI снова зелёный»)
    gol_ = 'cafe' * 10
    progg = [{**prog[0], 'head_sha': gol_}, prog[1]]
    vg = verdict(progg, jobs_of=chistyj, head_sha=gol_)
    check(vg['state'] == 'red' and vg['last'].get('otmenen_golova') and 'прогон отменён' in line(vg, [], now) and 'коммит cafecafe' in line(vg, [], now),
          'голова main отменена (job не падал на виду) — не зелёный: «прогон отменён», зелёный прежнего коммита не в счёт', vg)
    check(verdict(progg, jobs_of=chistyj, head_sha='f00d' * 10)['state'] == 'green', 'голова — новый коммит без завершённого прогона (отмена новым пушем): прежний зелёный остаётся')
    check(verdict(progg, head_sha=gol_)['state'] == 'red', 'отмена головы видна и без чтения job’ов')
    check(verdict([{**_run(4, 'cafe', 'success', '2026-11-07T18:00:00Z'), 'head_sha': gol_}, *progg], head_sha=gol_)['state'] == 'green', 'повторный прогон головы успешен — зелёный')
    sper = {**_run(5, 'cafe', 'success', '2026-11-07T16:30:00Z'), 'head_sha': gol_}
    check(verdict([progg[0], sper, progg[1]], head_sha=gol_)['state'] == 'red', 'у головы был успех, но новейший её прогон отменён — не зелёный (берём новейший прогон головы)')
    check(golova('o/r', fetch_=lambda p: {'sha': gol_}) == gol_ and golova('o/r', fetch_=lambda p: {'sha': 'не-хеш'}) is None and golova('o/r', fetch_=net_otveta) is None,
          'голова main: полный хеш или None (не ответил — вердикт по прогонам)')
    # 25.12: лимит GitHub (403) — /jobs завершённых прогонов из кэша, в сеть сперва через gh api, потом анонимно
    kd = tempfile.mkdtemp(prefix='ci-status-kesh-')
    os.environ['CI_STATUS_CACHE'] = os.path.join(kd, 'sub', 'jobs.json')
    os.environ.pop('CI_STATUS_GH', None)
    os.environ.pop('CI_STATUS_FIXTURE', None)
    zvano = []

    class Otv:
        def __init__(self, rc, out):
            self.returncode, self.stdout = rc, out

    def gh_ok(cmd, **kw):
        zvano.append(('gh', cmd[-1]))
        return Otv(0, json.dumps({'jobs': [{'name': 'gate', 'status': 'completed', 'conclusion': 'success', 'steps': []}]}) if '/jobs' in cmd[-1] else json.dumps({'workflow_runs': []}))

    def gh_net(cmd, **kw):
        zvano.append(('gh', cmd[-1]))
        return Otv(1, '')

    class Seti:
        def __init__(self, tekst):
            self.t = tekst

        def __enter__(self):
            return io.StringIO(self.t)

        def __exit__(self, *a):
            return False

    def anon(req, timeout=0):
        zvano.append(('anon', req.full_url, req.get_header('Authorization')))
        return Seti(json.dumps({'jobs': [{'name': 'gate', 'status': 'in_progress', 'steps': []}]}))
    p1, p2 = '/repos/o/r/actions/runs/7/attempts/1/jobs', '/repos/o/r/actions/workflows/ci.yml/runs?branch=main'
    fetch(p1, gh_ok, anon)
    fetch(p1, gh_ok, anon)
    check(zvano == [('gh', p1)], '/jobs завершённого прогона: второй раз из кэша, в сеть не ходим', zvano)
    fetch(p2, gh_ok, anon)
    fetch(p2, gh_ok, anon)
    check(zvano.count(('gh', p2)) == 2, 'список прогонов не кэшируется — он меняется', zvano)
    del zvano[:]
    check(fetch(p1.replace('7', '8'), gh_net, anon)['jobs'][0]['status'] == 'in_progress' and zvano[-1][0] == 'anon' and zvano[-1][2] is None,
          'нет gh/ключа (код 1) — анонимно, как прежде, без заголовка Authorization', zvano)
    del zvano[:]
    fetch(p1.replace('7', '8'), gh_net, anon)
    check([z[0] for z in zvano] == ['gh', 'anon'], '/jobs незавершённого прогона не кэшируется (job ещё идёт)', zvano)
    os.environ['CI_STATUS_GH'] = '0'
    del zvano[:]
    fetch(p2, gh_ok, anon)
    check([z[0] for z in zvano] == ['anon'], 'CI_STATUS_GH=0 — gh не зовём', zvano)
    os.environ.pop('CI_STATUS_GH')
    os.environ['CI_STATUS_CACHE'] = '/proc/нет/такого/jobs.json'
    del zvano[:]
    check(fetch(p1.replace('7', '9'), gh_ok, anon)['jobs'][0]['status'] == 'completed', 'кэш не записался (нет каталога) — ответ всё равно получен')
    os.environ.pop('CI_STATUS_CACHE')
    kesh = {f'/repos/o/r/actions/runs/{i}/jobs': {'jobs': [{'status': 'completed'}]} for i in range(70)}
    _kesh_pisat(os.path.join(kd, 'm.json'), kesh)
    check(len(_kesh_chitat(os.path.join(kd, 'm.json'))) == KESH_MAX, 'кэш держит последние KESH_MAX ответов')
    # a1 по 04887da57: Re-run того же прогона — другая попытка, ответ job'ов другой; без номера попытки не кэшируем вовсе
    os.environ['CI_STATUS_CACHE'] = os.path.join(kd, 'sub', 'jobs.json')
    del zvano[:]
    fetch(p1, gh_ok, anon)
    fetch('/repos/o/r/actions/runs/7/attempts/2/jobs', gh_ok, anon)
    check(zvano == [('gh', '/repos/o/r/actions/runs/7/attempts/2/jobs')], 'повторный прогон того же номера (попытка 2) — не из кэша попытки 1', zvano)
    del zvano[:]
    fetch('/repos/o/r/actions/runs/7/jobs', gh_ok, anon)
    fetch('/repos/o/r/actions/runs/7/jobs', gh_ok, anon)
    check(len(zvano) == 2, '/jobs без номера попытки (последняя) не кэшируется — при Re-run меняется', zvano)
    check(jobs_path('o/r', {'id': 7, 'run_attempt': 2}) == '/repos/o/r/actions/runs/7/attempts/2/jobs' and jobs_path('o/r', {'id': 7}) == '/repos/o/r/actions/runs/7/jobs'
          and jobs_path('o/r', {'id': 7, 'run_attempt': True}) == '/repos/o/r/actions/runs/7/jobs', 'путь job’ов берёт попытку из прогона', jobs_path('o/r', {'id': 7, 'run_attempt': 2}))
    os.environ['CI_STATUS_FIXTURE'] = kd
    open(os.path.join(kd, 'jobs-7.json'), 'w').write(json.dumps({'jobs': [{'name': 'gate', 'status': 'completed', 'conclusion': 'success', 'steps': []}]}))
    check(jobs_reader('o/r', [{'id': 7, 'run_attempt': 3}])(7)['jobs'][0]['conclusion'] == 'success', 'jobs_reader читает job’ы по номеру прогона (фикстура с попыткой в пути)')
    os.environ.pop('CI_STATUS_FIXTURE')
    # код возврата gh: при ошибке HTTP gh пишет JSON ошибки в stdout и выходит с 1 — это не ответ
    del zvano[:]

    def gh_oshibka(cmd, **kw):
        zvano.append(('gh', cmd[-1]))
        return Otv(1, json.dumps({'message': 'API rate limit exceeded', 'workflow_runs': []}))
    got = fetch(p2, gh_oshibka, anon)
    check([z[0] for z in zvano] == ['gh', 'anon'] and 'workflow_runs' not in got, 'gh вышел с 1 и написал JSON ошибки в stdout — не ответ, идём анонимно', (zvano, got))
    # кэш не кэширует «смешанный» и пустой ответ
    for tel in ({'jobs': [{'status': 'completed'}, {'status': 'in_progress'}]}, {'jobs': []}):
        del zvano[:]
        pm = '/repos/o/r/actions/runs/55/attempts/1/jobs'
        fetch(pm, lambda cmd, **kw: Otv(0, json.dumps(tel)), anon)
        fetch(pm, lambda cmd, **kw: Otv(0, json.dumps(tel)), anon)
        check(_kesh_chitat(_kesh_put()).get(pm) is None, 'смешанный или пустой ответ job’ов в кэш не попадает', tel)
    # вытеснение: остаются НОВЫЕ ответы, а не старые
    kdm = os.path.join(kd, 'v.json')
    d70 = {f'/repos/o/r/actions/runs/{i}/attempts/1/jobs': {'jobs': [{'status': 'completed'}]} for i in range(70)}
    _kesh_pisat(kdm, d70)
    ostalis = set(_kesh_chitat(kdm))
    check(ostalis == {f'/repos/o/r/actions/runs/{i}/attempts/1/jobs' for i in range(70 - KESH_MAX, 70)}, 'кэш вытесняет старые, оставляет последние записанные', sorted(ostalis)[:2])
    zap = []
    glob_fetch = fetch
    try:
        globals()['fetch'] = lambda path: zap.append(path) or {'jobs': []}
        jobs_reader('o/r', [{'id': 7, 'run_attempt': 3}, {'id': 8}])(7)
        jobs_reader('o/r', [{'id': 7, 'run_attempt': 3}, {'id': 8}])(8)
        jobs_reader('o/r', [])(9)
    finally:
        globals()['fetch'] = glob_fetch
    check(zap == ['/repos/o/r/actions/runs/7/attempts/3/jobs', '/repos/o/r/actions/runs/8/jobs', '/repos/o/r/actions/runs/9/jobs'], 'jobs_reader: попытка — из списка прогонов', zap)
    # status() (ci-status.sh, ночной дайджест): job'ы по номеру попытки прогона
    zap2 = []
    glob2 = fetch

    def fe(path, *a, **k):
        zap2.append(path)
        if '/commits/' in path:
            return {'sha': 'c' * 40}
        if '/jobs' in path:
            return {'jobs': [{'name': 'gate', 'conclusion': 'failure', 'steps': [{'name': 'Run tests', 'conclusion': 'failure'}]}]}
        return {'workflow_runs': [{**_run(60, 'cccc', 'failure', '2026-11-18T10:00:00Z'), 'head_sha': 'c' * 40, 'run_attempt': 2}]}
    try:
        globals()['fetch'] = fe
        status('o/r', 'main', 'CI gate', datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc))
    finally:
        globals()['fetch'] = glob2
    dz2 = [z for z in zap2 if '/jobs' in z]
    check(dz2 and all(z == '/repos/o/r/actions/runs/60/attempts/2/jobs' for z in dz2), 'status(): «упавший шаг» читается по номеру попытки прогона', zap2)
    # пропущенный (skipped) шаг — не отмена: настоящий failure после него остаётся красным
    pr = {'jobs': [{'name': 'e2e (5)', 'status': 'completed', 'conclusion': 'cancelled', 'steps': [
        {'name': 'a', 'conclusion': 'success'}, {'name': 'b', 'conclusion': 'skipped'}, {'name': 'Run pnpm e2e', 'conclusion': 'failure'}, {'name': 'Stop containers', 'conclusion': 'cancelled'}]}]}
    check(failed_steps(pr) == ['e2e (5): Run pnpm e2e'], 'skipped до упавшего шага не прячет настоящий failure в отменённом job', failed_steps(pr))
    # Z172-n4: CI одного коммита — зелёный только его собственный прогон; «в работе», «нет прогона», отмена, ответ API не зелёные
    glob3 = fetch
    try:
        def fc(runs_):
            return lambda path: {'workflow_runs': runs_}
        sha_ = 'abcdef0' * 5 + 'abcde'
        for nm, rs_, ozhid in (
                ('зелёный', [_run(2, 'abcdef0', 'success', '2026-12-28T10:00:00Z')], 0),
                ('красный', [_run(2, 'abcdef0', 'failure', '2026-12-28T10:00:00Z')], 1),
                ('идёт', [_run(2, 'abcdef0', None, '2026-12-28T10:00:00Z', status='in_progress')], 2),
                ('отменён', [_run(2, 'abcdef0', 'cancelled', '2026-12-28T10:00:00Z')], 2),
                ('нет прогона', [], 2),
                ('чужой коммит зелёный не считается', [_run(2, 'ffffff0', 'success', '2026-12-28T10:00:00Z')], 2),
                ('чужой workflow не считается', [_run(2, 'abcdef0', 'success', '2026-12-28T10:00:00Z', name='memory-audit')], 2),
                ('новый красный важнее старого зелёного', [_run(3, 'abcdef0', 'failure', '2026-12-28T11:00:00Z'), _run(2, 'abcdef0', 'success', '2026-12-28T10:00:00Z')], 1)):
            globals()['fetch'] = fc(rs_)
            tx, rc_ = status_commit('o/r', sha_[:7])
            check(rc_ == ozhid, f'status_commit: {nm} → код {ozhid}', (rc_, tx))

        def boom(path):
            raise OSError('сеть')
        globals()['fetch'] = boom
        check(status_commit('o/r', 'abcdef0')[1] == 2 and status_commit('o/r', 'zz')[1] == 2, 'status_commit: API не ответил / плохой SHA — код 2, не зелёный')
    finally:
        globals()['fetch'] = glob3
    os.environ.pop('CI_STATUS_CACHE', None)
    check(repo_of_remote('git@github.com:igortsk123/remlab.git') == 'igortsk123/remlab'
          and repo_of_remote('https://github.com/a-b/c.d') == 'a-b/c.d' and repo_of_remote('') == REPO_DEFAULT, 'репозиторий из origin')
    # весь путь скрипта: подмена API файлами, коды выхода и --digest
    d = tempfile.mkdtemp(prefix='ci-status-')
    with open(os.path.join(d, 'runs.json'), 'w', encoding='utf-8') as f:
        json.dump({'workflow_runs': runs}, f)
    with open(os.path.join(d, 'jobs-8.json'), 'w', encoding='utf-8') as f:
        json.dump(jobs, f)
    sh = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ci-status.sh')
    env = dict(os.environ, CI_STATUS_FIXTURE=d, CI_STATUS_NOW='2026-11-07T18:00:00Z')
    r = subprocess.run(['bash', sh], capture_output=True, text=True, env=env)
    check(r.returncode == 1 and r.stdout.startswith('CI на main: красный'), 'ci-status.sh: красный — код 1', (r.returncode, r.stdout, r.stderr))
    r = subprocess.run(['bash', sh, '--digest'], capture_output=True, text=True, env=env)
    ls = r.stdout.splitlines()
    check(r.returncode == 0 and len(ls) == 2 and ls[0].startswith('DIGEST:!CI на main: красный 2,4 ч')
          and ls[1].startswith('WARN:ci_status: красный'), '--digest: закреплённая DIGEST:! + WARN, код 0 (шаг ночи warn, не FAIL)', (r.returncode, ls))
    with open(os.path.join(d, 'runs.json'), 'w', encoding='utf-8') as f:
        json.dump({'workflow_runs': runs[5:]}, f)   # без новых красных: последний решающий — зелёный 7584
    r = subprocess.run(['bash', sh], capture_output=True, text=True, env=env)
    check(r.returncode == 0 and 'зелёный · коммит 75847584' in r.stdout, 'ci-status.sh: зелёный — код 0', (r.returncode, r.stdout))
    r = subprocess.run(['bash', sh, '--digest'], capture_output=True, text=True, env=env)
    check(r.stdout.startswith('DIGEST:CI на main: зелёный') and 'WARN' not in r.stdout, '--digest зелёный: одна строка без WARN', r.stdout)
    with open(os.path.join(d, 'runs.json'), 'w', encoding='utf-8') as f:
        f.write('{не json')
    r = subprocess.run(['bash', sh], capture_output=True, text=True, env=env)
    check(r.returncode == 2 and 'неизвестно — API GitHub не ответил' in r.stdout, 'сломанный ответ API — «неизвестно», код 2, не зелёный', (r.returncode, r.stdout))
    r = subprocess.run(['bash', sh, '--digest'], capture_output=True, text=True, env=env)
    check(r.returncode == 0 and r.stdout.startswith('DIGEST:CI на main: неизвестно') and 'WARN' not in r.stdout,
          '--digest неизвестно: строка DIGEST, без WARN', r.stdout)
    # весь путь с головой main: прежний зелёный, а «CI gate» головы отменён — ci-status.sh красный (код 1), «прогон отменён»
    for nm, obj in (('runs.json', {'workflow_runs': progg}), ('jobs-3.json', chistyj(3)), ('head.json', {'sha': gol_})):
        with open(os.path.join(d, nm), 'w', encoding='utf-8') as f:
            json.dump(obj, f)
    r = subprocess.run(['bash', sh], capture_output=True, text=True, env=env)
    check(r.returncode == 1 and 'красный' in r.stdout and 'прогон отменён' in r.stdout and 'коммит cafecafe' in r.stdout,
          'ci-status.sh: голова main отменена, прежний коммит зелёный — красный, «прогон отменён» (код 1)', (r.returncode, r.stdout))
    with open(os.path.join(d, 'head.json'), 'w', encoding='utf-8') as f:
        json.dump({'sha': 'f00d' * 10}, f)
    r = subprocess.run(['bash', sh], capture_output=True, text=True, env=env)
    check(r.returncode == 0 and 'зелёный · коммит beadbead' in r.stdout,'ci-status.sh: у новой головы прогона ещё нет — по прежнему зелёному (код 0)', (r.returncode, r.stdout))
    print(f'ci_status selftest: ошибок {len(bad)}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
