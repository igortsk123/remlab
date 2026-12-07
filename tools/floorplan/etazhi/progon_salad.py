#!/usr/bin/env python3
"""T-20261207-22: одна пачка шага «полный путь» на Salad. Получает pachka.json (пишет `progon_nabora.py`), пишет рядом itog.json.
    python3 progon_salad.py <pachka.json>
Задание для `tools/ops/salad_recount.py` (T-20261204-24): код по SHA + накладки + снимок чтения + замороженные папки листов; машины low по лестнице, ≤ 10, гасит сам
инструмент сразу после пачки, расход — из его summary.json. Ключ Salad — из окружения запустившего (SALAD_API_KEY); ключей моделей на машины не возим.

КОНТРОЛЬНЫЙ ЛИСТ. Инструмент требует эталон, посчитанный здесь: машины сверяются с ним. Эталон — ОДИН на весь прогон (первый лист первой пачки), один раз,
под heavy-slot; это единственный счёт полного пути на наших ядрах.

itog.json: {"usd", "listy": {имя: {"ok", "papka" | "prichina"}}} · пачка не считалась — "ne_zapustilas": причина (без "usd" = расход неизвестен) · стоп не подтверждён — "ne_pogasheno"."""
from __future__ import annotations

import fcntl
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE_PATHS = ['tools/floorplan', 'tools/scout', 'tools/ops', 'services/planner-solver/rules']
FONTS = ['/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf']
FRIBIDI = '/usr/lib/x86_64-linux-gnu/libfribidi.so.0'          # образу пересчётчика не хватает — везём свою
BEZ_PICKLE = shutil.ignore_patterns('*.pkl', '*.pickle')


def h(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def git(repo, *a) -> bytes:
    env = {k: v for k, v in os.environ.items() if k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR')}
    return subprocess.run(['git', '-C', str(repo), *a], capture_output=True, check=True, env=env).stdout


def kod(p: dict, base: Path) -> tuple[Path, list[str], list[str], dict]:
    """код по SHA в base/code (один раз на прогон) → (папка, пути кода, общие файлы, накладка {путь в репо: файл})."""
    wt, sha, code_dir = Path(p['kod']), p['sha'], base / 'code'
    paths = [x for x in CODE_PATHS if git(wt, 'ls-tree', '--name-only', sha, x).strip()]
    tgz = git(p['repo'], 'archive', '--format=tar.gz', sha, *paths)
    if not (code_dir / '.gotovo').is_file():
        with tarfile.open(fileobj=io.BytesIO(tgz), mode='r:gz') as t:
            t.extractall(code_dir, filter='data')
        (code_dir / '.gotovo').write_text(sha)
    nakladka, common = {}, []
    spisok = git(wt, 'diff', '--name-only', sha, '--', *paths) + git(wt, 'ls-files', '--others', '--exclude-standard', '--', *paths)
    for rel in sorted({x for x in spisok.decode().split('\n') if x and '__pycache__' not in x and (wt / x).is_file()}):
        dst = base / 'nakladka' / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(wt / rel, dst)
        nakladka[rel] = str(dst)
        common.append(str(dst))
    return code_dir, paths, common, nakladka


def snimok(p: dict, code_dir: Path) -> tuple[list, list[str]]:
    """файлы снимка чтения: те, что побайтно есть в коде, на машине копируются оттуда; остальные едут сами (по разу на содержимое)."""
    if not p.get('snimok'):
        return [], []
    snap = Path(p['snimok'])
    v_kode = {}
    for f in code_dir.rglob('*'):
        if f.is_file() and f.name != '.gotovo':
            v_kode.setdefault(h(f.read_bytes()), str(f.relative_to(code_dir)))
    snimki, vidano, common = [], {}, []
    rels = [ln.split(None, 1)[1].strip().lstrip('*') for ln in (snap / 'SHA256SUMS').read_text(encoding='utf-8').splitlines() if ln.strip()]
    for rel in ['SHA256SUMS', *rels]:
        src = snap / (rel[2:] if rel.startswith('./') else rel)
        x = h(src.read_bytes())
        if x in v_kode:
            snimki.append([str(src), v_kode[x]])
        elif x in vidano:
            snimki.append([str(src), vidano[x]])
        else:
            common.append(str(src))
            vidano[x] = str(src)
    return snimki, common


def zadanie(p: dict) -> tuple[Path, dict]:
    """замораживает входы пачки и пишет spec.json → (его путь, задание)."""
    progon, d = Path(p['progon']), Path(p['papka'])
    base = progon / 'salad'
    base.mkdir(parents=True, exist_ok=True)
    code_dir, paths, common, nakladka = kod(p, base)
    snimki, ot_snimka = snimok(p, code_dir)
    common += ot_snimka
    shutil.copy2(HERE / 'progon_runner.py', base / 'runner.py')
    common.append(str(base / 'runner.py'))
    env = {'HOME': os.path.expanduser('~'), 'PYTHONHASHSEED': '0', 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'}
    if os.path.exists(FRIBIDI):
        (base / 'lib').mkdir(exist_ok=True)
        shutil.copy(Path(FRIBIDI).resolve(), base / 'lib/libfribidi.so.0')
        common.append(str(base / 'lib/libfribidi.so.0'))
        env['LD_LIBRARY_PATH'] = str(base / 'lib')
    common += [f for f in FONTS if os.path.exists(f)]

    def list_vhoda(l: dict, vhod: Path) -> dict:
        if not vhod.is_dir():
            shutil.copytree(l['workdir'], vhod, symlinks=True, ignore=BEZ_PICKLE)
        return {'vhod': str(vhod), 'input': l['input'], 'mime': l['mime'], 'listing': l['listing'], 'job_id': l['job_id']}

    kf = base / 'kontrol.json'
    if not kf.is_file():
        l = p['listy'][0]
        kf.write_text(json.dumps({'name': l['name'], **list_vhoda(l, base / 'vhod' / '_kontrol' / l['name'])}, ensure_ascii=False), encoding='utf-8')
    kontrol = json.loads(kf.read_text(encoding='utf-8'))
    obshee = {'base': str(base), 'code_dir': str(code_dir), 'nakladka': nakladka, 'snimki': snimki, 'snap': p.get('snimok') or '-'}
    rk = base / 'recept-kontrol.json'
    rk.write_text(json.dumps({**obshee, 'listy': {kontrol['name']: kontrol}}, ensure_ascii=False, indent=1), encoding='utf-8')
    listy = {l['name']: list_vhoda(l, base / 'vhod' / d.name / l['name']) for l in p['listy']}
    rp = base / ('recept-%s.json' % d.name)
    rp.write_text(json.dumps({**obshee, 'listy': listy}, ensure_ascii=False, indent=1), encoding='utf-8')

    def job(n: str, mode: str, info: dict, recept: Path) -> dict:
        files = sorted(str(f) for f in Path(info['vhod']).rglob('*') if f.is_file())
        files += [x for x in (info['input'], info['listing']) if x] + [str(recept)]
        return {'id': '%s__%s' % (mode, n), 'files': files, 'data': None, 'args': {'recept': str(recept), 'list': n, 'mode': mode},
                'outputs': [str(base / 'vyh' / ('%s__%s' % (mode, n)))], 'weight': 90}

    spec = {'sha': p['sha'], 'code_paths': paths, 'code_dir': str(code_dir), 'common_files': common,
            'cmd': ['python', '-B', str(base / 'runner.py'), '{recept}', '{list}', '{mode}'], 'env': env, 'timeout_s': 1800,
            'ignore_keys': ['sek', 'sek_plastilin', 'timings'], 'time_text_keys': ['log'], 'control': 'kontrol__' + kontrol['name'], 'control_ref': '/',
            'jobs': [job(kontrol['name'], 'kontrol', kontrol, rk)] + [job(n, 'pachka', info, rp) for n, info in listy.items()]}
    sp = d / 'spec.json'
    sp.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding='utf-8')
    return sp, spec


def etalon(p: dict, spec: dict, run=subprocess.run) -> str:
    """эталон контрольного листа — один раз на прогон. → '' или причина отказа."""
    k = next(j for j in spec['jobs'] if j['id'] == spec['control'])
    if (Path(k['outputs'][0]) / 'rezultat.json').is_file():
        return ''
    cmd = [str(Path(p['repo']) / 'tools/ops/heavy-slot.sh'), 'progon-etalon', '--min-gb', '2', '--cores', '2', '--timeout', '7200', '--',
           'env', *['%s=%s' % kv for kv in spec['env'].items() if kv[0] != 'HOME'], sys.executable, '-B',
           str(Path(spec['cmd'][2])), k['args']['recept'], k['args']['list'], 'kontrol']
    r = run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not (Path(k['outputs'][0]) / 'rezultat.json').is_file():
        return 'эталон контроля не посчитался (rc=%d): %s' % (r.returncode, (r.stderr or r.stdout)[-300:])
    return ''


def sobrat(p: dict, spec: dict, out: Path) -> dict:
    """что пришло с машин: {имя: {ok, papka | prichina}}; папки листов переезжают в <прогон>/rezultat/<пачка>/."""
    summary = json.loads((out / 'summary.json').read_text(encoding='utf-8'))
    itog = {'usd': float(summary.get('usd') or 0.0), 'listy': {}}
    if summary.get('unverified_stop'):
        itog['ne_pogasheno'] = str(summary['unverified_stop'])
    schitalis = summary.get('jobs') or {}                        # {id задания: {status: done|failed, note}}
    pachka = [j for j in spec['jobs'] if j['args']['mode'] == 'pachka']
    if not any(j['id'] in schitalis for j in pachka):
        itog['ne_zapustilas'] = str(summary.get('halt') or 'ни один лист пачки не считался')
        return itog
    for j in pachka:
        n = j['args']['list']
        got = out / j['outputs'][0].lstrip('/')
        r = schitalis.get(j['id'])
        if r is None:                                            # пачку остановили (потолок, время) раньше этого листа
            itog['listy'][n] = {'ok': False, 'ne_schitalsya': True}
        elif r.get('status') == 'done' and (got / 'result.json').is_file():
            dst = Path(p['progon']) / 'rezultat' / Path(p['papka']).name / n
            if not dst.is_dir():
                shutil.copytree(got, dst, ignore=BEZ_PICKLE)
            itog['listy'][n] = {'ok': True, 'papka': str(dst)}
        else:
            itog['listy'][n] = {'ok': False, 'prichina': str(r.get('note') or 'нет result.json с машины')[:400]}
    return itog


def salad(p: dict, spec_path: Path, out: Path, run=subprocess.run) -> int:
    repo = Path(p['repo'])
    tool = ['python3', str(repo / 'tools/ops/salad_recount.py')]
    r = run(tool + ['check', '--spec', str(spec_path)], capture_output=True, text=True, cwd=str(repo))
    if r.returncode != 0:
        raise RuntimeError('check не зелёный: %s' % (r.stdout + r.stderr)[-400:])
    cmd = [str(repo / 'tools/ops/heavy-slot.sh'), 'recount', '--prio', '2', '--cores', '1', '--min-gb', '0.5', '--'] + tool + [
        'run', '--spec', str(spec_path), '--out', str(out), '--repo', str(repo), '--image', p['image'], '--groups', str(min(p['groups'], max(1, len(p['listy'])))),
        '--cap', str(p['cap']), '--max-min', str(p['max_min']), '--series', 'progon-%s' % Path(p['progon']).name, '--apply']
    return run(cmd, cwd=str(repo)).returncode


def main(argv=None, run=subprocess.run) -> int:
    pf = Path((argv or sys.argv[1:])[0]).resolve()
    p = json.loads(pf.read_text(encoding='utf-8'))
    d = Path(p['papka'])
    out = d / 'salad-out'

    def konec(itog: dict) -> int:
        (d / 'itog.json').write_text(json.dumps(itog, ensure_ascii=False, indent=1), encoding='utf-8')
        return 0 if not itog.get('ne_zapustilas') else 1

    with open(d / 'zamok', 'w') as z:
        fcntl.flock(z, fcntl.LOCK_EX)
        try:
            sp, spec = zadanie(p)
            why = etalon(p, spec, run)
            if why:
                return konec({'usd': 0.0, 'ne_zapustilas': why})
            rc = salad(p, sp, out, run)
        except Exception as e:  # noqa: BLE001 — причина уходит в итог пачки, а не теряется
            return konec({'usd': 0.0, 'ne_zapustilas': '%s: %s' % (type(e).__name__, str(e)[:500])})
        if not (out / 'summary.json').is_file():
            # платная команда шла, а отчёта нет: расход неизвестен — без 'usd' прогон считает пачку по её потолку
            return konec({'ne_zapustilas': 'salad_recount rc=%d без summary.json' % rc, **({'ne_pogasheno': 'rc=4'} if rc == 4 else {})})
        return konec(sobrat(p, spec, out))


if __name__ == '__main__':
    sys.exit(main())
