"""Прогрев WanGP на готовом образе (`salad/trellis/boot_wangp.py`, план konveyer4-wangp-01 § 4) — без сети и машины.
  • порядок шагов; отказ шага (после повторов) → boot-error.txt с названием и без `ok`; бюджет времени; веса: всё на месте → 0, не скачался → 1;
  • команда группы: образ не меняется, скрипт едет переменной окружения и разворачивается той же командой, воркер идёт питоном из venv только при `ok`."""
import base64
import os
import shutil
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..', '..'))
TRELLIS = os.path.join(SCOUT, 'salad', 'trellis')
for p in (SCOUT, os.path.join(SCOUT, 'salad'), TRELLIS):
    sys.path.append(p)
import boot_wangp as B  # noqa: E402
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_wangp_boot')


class Env:
    def __enter__(self):
        self.d = tempfile.mkdtemp(prefix='wg-')
        self.old = os.environ.get('WANGP_HOME')
        os.environ['WANGP_HOME'] = self.d
        return self.d

    def __exit__(self, *a):
        if self.old is None:
            os.environ.pop('WANGP_HOME', None)
        else:
            os.environ['WANGP_HOME'] = self.old
        shutil.rmtree(self.d, ignore_errors=True)


def test_boot_poryadok_i_ok():
    cmds = []
    with Env() as d:
        assert B.boot(run=lambda c, t, env=None: cmds.append((c, env)), kod=lambda t: cmds.append((['kod'], None)), sleep=lambda s: None)
        assert os.path.isfile(os.path.join(d, 'ok')) and os.path.isfile(os.path.join(d, 'boot.json'))
    text = [' '.join(c) for c, _ in cmds]
    i = {k: next(n for n, x in enumerate(text) if k in x) for k in ('pip install -q uv', 'uv venv', 'download.pytorch.org', 'requirements.txt')}
    i['kod'] = [c for c, _ in cmds].index(['kod'])          # точная команда: подстрока 'kod' бывает и в пути временной папки
    poryadok = [i[k] for k in ('pip install -q uv', 'uv venv', 'download.pytorch.org', 'kod', 'requirements.txt')]
    assert poryadok == sorted(poryadok)
    assert all('PYTHONPATH' not in env for _, env in cmds if env)


def test_boot_otkaz_nazvan():
    def run(c, t, env=None):
        if 'venv' in c:
            raise RuntimeError('нет питона 3.11')
    with Env() as d:
        assert not B.boot(run=run, kod=lambda t: None, sleep=lambda s: None)
        assert not os.path.exists(os.path.join(d, 'ok'))
        with open(os.path.join(d, 'boot-error.txt'), encoding='utf-8') as f:
            assert f.read().startswith('python 3.11: нет питона 3.11')


def test_boot_byudzhet_vremeni():
    t = [0.0]

    def run(c, timeout, env=None):
        t[0] += B.BUDGET_S                                  # первый же вызов съедает весь бюджет
    with Env() as d:
        assert not B.boot(run=run, kod=lambda x: None, now=lambda: t[0], sleep=lambda s: None)
        with open(os.path.join(d, 'boot-error.txt'), encoding='utf-8') as f:
            assert 'кончилось время' in f.read()


def test_vesa():
    def horosho(repo_id, filename, revision, local_dir):
        p = os.path.join(local_dir, filename)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w') as f:
            f.write('x')

    def bez_odnogo(repo_id, filename, revision, local_dir):
        if 'rembg' in filename:
            raise OSError('обрыв')
        horosho(repo_id, filename, revision, local_dir)
    staryj, B.time.sleep = B.time.sleep, lambda s: None
    try:
        with Env():
            assert B.vesa(download=horosho) == 0 and not B.missing()
        with Env():
            assert B.vesa(download=bez_odnogo) == 1 and B.missing() == ['rembg/birefnet-general_bf16.safetensors']
    finally:
        B.time.sleep = staryj


def test_komanda_gruppy():
    import trellis_trial as TT
    body = TT.build_body('trial-x', 'ghcr.io/x/y@sha256:' + 'a' * 64, 'low', 'wangp', 'hf', 'проба', {})
    c = body['container']
    env, cmd = c['environment_variables'], c['command']
    assert c['image'].endswith('a' * 64) and cmd[0] == 'bash' and env['WANGP_ROOT'] == '/opt/wg/WanGP'
    kod = zlib.decompress(base64.b64decode(env['TRIAL_WANGP_BOOT_Z']))
    with open(os.path.join(TRELLIS, 'boot_wangp.py'), 'rb') as f:
        assert kod == f.read()
    assert 'boot_wangp.py boot' in cmd[2] and 'exec "$PY" -u -c "$0"' in cmd[2] and '[ -f /opt/wg/ok ]' in cmd[2]
    assert subprocess.run(['bash', '-n', '-c', cmd[2]]).returncode == 0


if __name__ == '__main__':
    for imya, fn in list(globals().items()):
        if imya.startswith('test_'):
            fn()
            print('  ✓', imya)
