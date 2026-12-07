#!/usr/bin/env python3
"""T-20261207-22: полный путь ОДНОГО листа — то же задание `try_etazhi.py job`, что на сайте, поверх готового ответа агента. Одинаково здесь и на машине Salad
(из `polnyj_runner.py` рабочего c1, T-20261207-08).
    python -B progon_runner.py <recept.json> <лист> <pachka|kontrol>
Модель не зовётся: ответ уже в папке листа, `claude` подменён на /bin/false, ключ шлюза нерабочий (и для эталона здесь: промах кэша — отказ, а не платный вызов). Выход: pachka — вся папка задания после счёта; kontrol — только план, привязка и
главные поля результата (сверка машины с эталоном)."""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def kopiya(src, dst):
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def podgotovit(r):
    """один раз на машину (замок): файлы снимка чтения на свои пути и копия кода с накладками."""
    base, code = Path(r['base']), Path(r['code_dir'])
    base.mkdir(parents=True, exist_ok=True)
    with open(base / 'zamok', 'w') as z:
        fcntl.flock(z, fcntl.LOCK_EX)
        for dst, src in r['snimki']:
            if not os.path.exists(dst):
                kopiya(src if os.path.isabs(src) else code / src, dst)
        wt = base / 'wt'
        if not (wt / '.gotovo').is_file():
            for papka in ('tools', 'services'):
                if (code / papka).is_dir():
                    shutil.copytree(code / papka, wt / papka, symlinks=True, dirs_exist_ok=True)
            for rel, src in r['nakladka'].items():
                kopiya(src, wt / rel)
            (wt / '.gotovo').write_text('ok')


def v_storonu(p):
    if p.exists():
        p.rename('%s.prezhnij-%d' % (p, time.time_ns()))


def main():
    r = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    name, mode = sys.argv[2], sys.argv[3]
    base = Path(r['base'])
    podgotovit(r)
    j = r['listy'][name]
    W = base / 'w' / mode / name
    vyh = base / 'vyh' / (mode + '__' + name)
    v_storonu(W)
    v_storonu(vyh)
    shutil.copytree(j['vhod'], W, symlinks=True)
    v_storonu(W / 'error.json')
    wt = base / 'wt'
    cmd = [sys.executable, '-u', str(wt / 'tools/floorplan/try_etazhi.py'), 'job', '--input', j['input'], '--mime', j['mime'], '--workdir', str(W),
           '--job-id=' + j['job_id'], '--cap-usd', '0.10', '--runs-dir', str(base / 'runs' / mode / name), '--snap', r['snap'], '--no-slot']
    if j.get('listing'):
        cmd += ['--listing-file', j['listing']]
    env = dict(os.environ, TRIAL_READER='etazhi', TRIAL_ETAZHI_PY='/net', OCR_TRIAL_PY='/net', TRIAL_ETAZHI_DAY_CAP='400', TRIAL_ETAZHI_TIMEOUT_S='1500',
               OPUS_AGENT_CLAUDE='/bin/false', OPUS_AGENT_LIMIT_CMD='/bin/false', VERCEL_AI_GATEWAY_KEY='net-modeli', PYTHONUNBUFFERED='1')
    env.pop('TRIAL_ETAZHI_SNAP', None)
    p = subprocess.run(cmd, env=env, cwd=str(wt), capture_output=True, text=True, timeout=1700)
    log = (p.stdout or '') + (p.stderr or '')
    (W / 'pipeline-polnyj.log').write_text(log, encoding='utf-8')
    if p.returncode != 0 or not (W / 'result.json').is_file():
        err = (W / 'error.json').read_text(encoding='utf-8')[:600] if (W / 'error.json').is_file() else ''
        sys.stderr.write('%s: rc=%d %s\n%s' % (name, p.returncode, err, log[-1200:]))
        return 1
    if mode == 'kontrol':
        vyh.mkdir(parents=True)
        o = next(W.glob('etazhi/run/try-*/opus'))
        for rel in ('plan-clean.json', 'overlay/fit.json'):
            if (o / rel).is_file():
                kopiya(o / rel, vyh / rel.replace('/', '-'))
        res = json.loads((W / 'result.json').read_text(encoding='utf-8'))
        (vyh / 'rezultat.json').write_text(json.dumps({k: res.get(k) for k in ('flags', 'levels', 'rooms', 'walls')}, ensure_ascii=False, sort_keys=True, indent=1), encoding='utf-8')
    else:
        shutil.copytree(W, vyh, symlinks=False, ignore=shutil.ignore_patterns('*.pkl', '*.pickle'))
    print(name, mode, 'готово')
    return 0


if __name__ == '__main__':
    sys.exit(main())
