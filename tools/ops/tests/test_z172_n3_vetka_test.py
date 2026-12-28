"""Z172-n3 (план Astra, шаги 7–8): ветка `test` за переключателем + образ для теста отдельно от решения о проде.
  + по умолчанию всё как было: стенд, очередь пушей и CI смотрят main; `test` включается только словом (переменная/файл), мусор = main;
  + CI идёт на push в main И в test; образ собирается не по состоянию прода, а по `deploy-need.sh --obraz` (до предыдущей вершины ветки только доки → образ предка с новым тегом);
  + `obraz-predka.sh` — реестр: образ предка с обеими платформами, тег новому SHA тем же манифестом, иначе отказ (job собирает);
  + стенд принимает версию предка в /api/health только если между ним и выпуском одни доки (тот же белый список).
  python tools/ops/tests/test_z172_n3_vetka_test.py  (CI, job ops; pytest тоже подберёт)"""
import importlib.util
import json
import os
import stat
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')
NEED = os.path.join(ROOT, 'tools', 'ops', 'deploy-need.sh')
PREDOK = os.path.join(ROOT, 'tools', 'ops', 'obraz-predka.sh')
SHA1, SHA2, SHA3 = '1' * 40, '2' * 40, '3' * 40


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    sys.path.insert(0, os.path.dirname(os.path.join(ROOT, rel)))
    spec.loader.exec_module(mod)
    return mod


U = _load('test_env_update_z172n3', 'infra/test-env/test_env_update.py')
PO = _load('push_ochered_z172n3', 'tools/direktor/push_ochered.py')


def _ci():
    import yaml
    with open(CI, encoding='utf-8') as f:
        return yaml.safe_load(f)


# ── CI: триггеры и решение об образе ──

def test_ci_idet_na_push_v_main_i_test():
    d = _ci()
    on = d.get('on', d.get(True))                                    # YAML 1.1: `on` без кавычек читается как True
    assert on['push']['branches'] == ['main', 'test']


@pytest.mark.parametrize('job', ['image', 'image-amd64'])
def test_obraz_sobiraetsya_na_main_i_test_i_ne_zavisit_ot_prodakshena(job):
    j = _ci()['jobs'][job]
    assert "refs/heads/main" in j['if'] and "refs/heads/test" in j['if'] and "event_name == 'push'" in j['if']
    runs = '\n'.join(str(s.get('run', '')) for s in j['steps'])
    assert 'deploy-need.sh --obraz "$BEFORE_SHA" "$TARGET_SHA"' in runs, 'решение — по предыдущей вершине ветки'
    assert not any('deploy-need.sh "$TARGET_SHA"' in str(s.get('run', '')) for s in j['steps']), 'решение «нужна ли выкладка на прод» тесту не указ (шаг 8 Astra)'
    assert j['env']['BEFORE_SHA'] == '${{ github.event.before }}'
    for s in j['steps']:                                             # buildx/логин нужны и для копирования тега — без условия
        if str(s.get('uses', '')).startswith(('docker/setup-buildx', 'docker/login')):
            assert 'if' not in s, s


def test_arm64_job_kopiruet_tolko_cherez_obraz_predka_i_ready_eto_sborka():
    j = _ci()['jobs']['image']
    reuse = [s for s in j['steps'] if s.get('id') == 'reuse']
    assert len(reuse) == 1 and reuse[0]['if'] == "steps.need.outputs.mode == 'reuse'"
    assert 'obraz-predka.sh "$IMAGE" "$BEFORE_SHA" "$TARGET_SHA" --sozdat' in reuse[0]['run']
    assert reuse[0].get('continue-on-error') is True, 'не вышло скопировать — собираем, а не краснеем'
    gate = [s for s in j['steps'] if s.get('id') == 'gate'][0]['run']
    assert 'steps.reuse.outcome' in gate and 'ready=false' in gate and 'ready=true' in gate
    for s in j['steps']:                                             # сборки идут только при ready=true
        if str(s.get('uses', '')).startswith('docker/build-push-action'):
            assert "steps.gate.outputs.ready == 'true'" in str(s['if'])


def test_amd64_ne_sozdayot_teg_a_tolko_reshaet_sobirat_li():
    j = _ci()['jobs']['image-amd64']
    reuse = [s for s in j['steps'] if s.get('id') == 'reuse'][0]
    assert 'obraz-predka.sh' in reuse['run'] and '--sozdat' not in reuse['run'], 'тег ставит один job (arm64) — гонки нет'


# ── deploy-need.sh --obraz (боевой запуск, git во временной копии) ──

def _git(cwd, *a):
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t', GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1')
    return subprocess.run(['git', *a], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture()
def repo(tmp_path):
    _git(tmp_path, 'init', '-q')
    (tmp_path / 'app').mkdir()
    (tmp_path / '.memory_bank').mkdir()
    (tmp_path / 'app/x.ts').write_text('a')
    _git(tmp_path, 'add', '.')
    _git(tmp_path, 'commit', '-qm', 'c1')
    c1 = _git(tmp_path, 'rev-parse', 'HEAD')
    (tmp_path / '.memory_bank/m.md').write_text('m')
    _git(tmp_path, 'add', '.')
    _git(tmp_path, 'commit', '-qm', 'docs')
    c2 = _git(tmp_path, 'rev-parse', 'HEAD')
    (tmp_path / 'app/x.ts').write_text('b')
    _git(tmp_path, 'add', '.')
    _git(tmp_path, 'commit', '-qm', 'code')
    c3 = _git(tmp_path, 'rev-parse', 'HEAD')
    return tmp_path, c1, c2, c3


def _obraz(cwd, before, target, out=None):
    env = dict(os.environ, GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1')
    env.pop('GITHUB_OUTPUT', None)
    if out:
        env['GITHUB_OUTPUT'] = str(out)
    return subprocess.run(['bash', NEED, '--obraz', before, target], cwd=cwd, env=env, capture_output=True, text=True)


def test_obraz_tolko_doki_to_reuse_i_github_output(repo, tmp_path_factory):
    cwd, c1, c2, c3 = repo
    out = tmp_path_factory.mktemp('o') / 'out.txt'
    r = _obraz(cwd, c1, c2, out)
    assert r.returncode == 0 and r.stdout.strip() == 'mode=reuse', r
    assert out.read_text().strip() == 'mode=reuse'


def test_obraz_kod_ili_somneniye_to_build(repo):
    cwd, c1, c2, c3 = repo
    assert _obraz(cwd, c2, c3).stdout.strip() == 'mode=build'
    assert _obraz(cwd, c1, c3).stdout.strip() == 'mode=build'
    assert _obraz(cwd, c2, c2).stdout.strip() == 'mode=build', 'повторный запуск'
    assert _obraz(cwd, '0' * 40, c2).stdout.strip() == 'mode=build', 'новая ветка (нулевой SHA)'
    assert _obraz(cwd, '', c2).stdout.strip() == 'mode=build'
    assert _obraz(cwd, 'b' * 40, c2).stdout.strip() == 'mode=build', 'предка нет в клоне'


def test_selftest_deploy_need_zelenyj():
    r = subprocess.run(['bash', NEED, '--selftest'], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0 and 'образ предка' in r.stdout, r.stdout[-800:] + r.stderr[-400:]


# ── obraz-predka.sh: реестр (подставной docker) ──

def _docker(tmp_path, platformy, digest_ok=True):
    """Подставной docker: `buildx imagetools inspect <ref>` печатает Digest и платформы; `create -t <новый> <старый>` запоминает вызов."""
    b = tmp_path / 'bin'
    b.mkdir()
    (tmp_path / 'log').write_text('')
    plat = ''.join(f'  Platform:    {p}\n' for p in platformy)
    (tmp_path / 'inspect.txt').write_text(f'Name: x\nDigest: sha256:{"a" * 64}\n{plat}')
    (tmp_path / 'inspect2.txt').write_text(f'Name: x\nDigest: sha256:{("a" if digest_ok else "c") * 64}\n{plat}')
    sh = (f'#!/usr/bin/env bash\necho "$@" >> {tmp_path}/log\n'
          f'if [ "$3" = inspect ]; then\n'
          f'  case "$4" in *:{SHA1}) cat {tmp_path}/inspect.txt;; *:{SHA2}) [ -f {tmp_path}/created ] && cat {tmp_path}/inspect2.txt || {{ echo "not found" >&2; exit 1; }};; *) echo "not found" >&2; exit 1;; esac\n'
          f'elif [ "$3" = create ]; then touch {tmp_path}/created; fi\n')
    p = b / 'docker'
    p.write_text(sh)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return b


def _predok(tmp_path, bin_dir, *a):
    env = dict(os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}')
    return subprocess.run(['bash', PREDOK, 'ghcr.io/o/remlab-app', *a], env=env, capture_output=True, text=True)


def test_obraz_predka_obe_platformy_tegiruet_novyj_sha(tmp_path):
    b = _docker(tmp_path, ['linux/arm64', 'linux/amd64'])
    r = _predok(tmp_path, b, SHA1, SHA2)
    assert r.returncode == 0, r.stdout
    r = _predok(tmp_path, b, SHA1, SHA2, '--sozdat')
    assert r.returncode == 0 and 'пересборки нет' in r.stdout, r.stdout
    assert f'create -t ghcr.io/o/remlab-app:{SHA2} ghcr.io/o/remlab-app:{SHA1}' in (tmp_path / 'log').read_text()


def test_obraz_predka_net_odnoj_platformy_otkaz(tmp_path):
    b = _docker(tmp_path, ['linux/arm64'])
    r = _predok(tmp_path, b, SHA1, SHA2, '--sozdat')
    assert r.returncode == 1 and 'нет linux/amd64' in r.stdout
    assert 'create' not in (tmp_path / 'log').read_text(), 'неполный образ не размножаем'


def test_obraz_predka_net_obraza_ili_plohoj_sha_otkaz(tmp_path):
    b = _docker(tmp_path, ['linux/arm64', 'linux/amd64'])
    assert _predok(tmp_path, b, SHA3, SHA2, '--sozdat').returncode == 1
    assert _predok(tmp_path, b, 'zz', SHA2, '--sozdat').returncode == 1


def test_obraz_predka_digest_novogo_ne_sovpal_otkaz(tmp_path):
    b = _docker(tmp_path, ['linux/arm64', 'linux/amd64'], digest_ok=False)
    r = _predok(tmp_path, b, SHA1, SHA2, '--sozdat')
    assert r.returncode == 1 and 'digest' in r.stdout


# ── стенд: переключатель ветки и версия предка ──

def test_vetka_stenda_po_umolchaniyu_main_i_vklyuchenie_tolko_slovom(tmp_path, monkeypatch):
    monkeypatch.delenv('TEST_ENV_BRANCH', raising=False)
    assert U.vetka(tmp_path) == 'main' and U.vetka(None) == 'main'
    (tmp_path / 'vetka').write_text('test\n')
    assert U.vetka(tmp_path) == 'test'
    (tmp_path / 'vetka').write_text('feature/x')
    assert U.vetka(tmp_path) == 'main', 'мусор — main'
    (tmp_path / 'vetka').write_text('')
    assert U.vetka(tmp_path) == 'main'
    monkeypatch.setenv('TEST_ENV_BRANCH', 'test')
    assert U.vetka(tmp_path) == 'test'
    monkeypatch.setenv('TEST_ENV_BRANCH', 'prod')
    assert U.vetka(tmp_path) == 'main'


def _run(sha, branch, t='2026-12-28T10:00:00Z'):
    return {'conclusion': 'success', 'status': 'completed', 'event': 'push', 'head_branch': branch, 'head_sha': sha, 'created_at': t}


def test_vybrat_vypusk_smotrit_tolko_svoyu_vetku():
    runs = [_run(SHA1, 'main'), _run(SHA2, 'test')]
    ah = lambda b, h: True
    assert U.vybrat_vypusk(runs, None, ah)['head_sha'] == SHA1, 'без аргумента — main, как было'
    assert U.vybrat_vypusk(runs, None, ah, 'main')['head_sha'] == SHA1
    assert U.vybrat_vypusk(runs, None, ah, 'test')['head_sha'] == SHA2
    assert U.vybrat_vypusk([_run(SHA2, 'test')], None, ah) is None, 'прогон ветки test при выбранном main не берём'


def test_spisok_zapuskov_zaprashivaet_vetku(tmp_path, monkeypatch):
    monkeypatch.delenv('TEST_ENV_BRANCH', raising=False)
    urls = []
    for v, ozhid in (('', 'branch=main&'), ('test', 'branch=test&')):
        if v:
            (tmp_path / 'vetka').write_text(v)
        ob = U.Obnovlenie(tmp_path)
        ob.http_json = lambda url: (urls.append(url), {'workflow_runs': []})[1]
        ob.spisok_zapuskov()
        assert ozhid in urls[-1], urls[-1]


def _zdorove(ver):
    return json.dumps({'ok': True, 'version': ver, 'checks': {'showcase': 'ok'}})


def test_versiya_tochno_kak_bylo_i_predok_tolko_po_resheniyu_doka():
    assert U.razbor_zdorovya(_zdorove(SHA2), SHA2)['versiya'][0] is True
    assert U.razbor_zdorovya(_zdorove(SHA1), SHA2)['versiya'][0] is False, 'без решения «доки» версия предка — красная (как было)'
    ok = U.razbor_zdorovya(_zdorove(SHA1), SHA2, lambda v: v == SHA1)['versiya']
    assert ok[0] is True and 'только доки' in ok[1]
    assert U.razbor_zdorovya(_zdorove(SHA3), SHA2, lambda v: v == SHA1)['versiya'][0] is False, 'чужая версия — красная'
    assert U.razbor_zdorovya(_zdorove('prev'), SHA2, lambda v: True)['versiya'][0] is False, 'не SHA — красная при любом решении'


def test_versiya_ravna_obrazu_boevoj_zapusk_cherez_zerkalo(tmp_path):
    """Реальные git и deploy-need.sh: зеркало репозитория (bare), распаковка выпуска, версия предка."""
    work = tmp_path / 'w'
    work.mkdir()
    _git(work, 'init', '-q')
    (work / 'app').mkdir()
    (work / '.memory_bank').mkdir()
    (work / 'app/x.ts').write_text('a')
    _git(work, 'add', '.')
    _git(work, 'commit', '-qm', 'c1')
    c1 = _git(work, 'rev-parse', 'HEAD')
    (work / '.memory_bank/m.md').write_text('m')
    _git(work, 'add', '.')
    _git(work, 'commit', '-qm', 'docs')
    c2 = _git(work, 'rev-parse', 'HEAD')
    (work / 'app/x.ts').write_text('b')
    _git(work, 'add', '.')
    _git(work, 'commit', '-qm', 'code')
    c3 = _git(work, 'rev-parse', 'HEAD')
    env_dir = tmp_path / 'stend'
    env_dir.mkdir()
    _git(tmp_path, 'clone', '-q', '--bare', str(work), str(env_dir / 'repo.git'))
    rel = env_dir / 'release' / c2
    (rel / 'tools/ops').mkdir(parents=True)
    (rel / 'tools/ops/deploy-need.sh').write_text(open(NEED, encoding='utf-8').read())
    ob = U.Obnovlenie(env_dir)
    assert ob.versiya_ravna_obrazu(c2, c1) is True, 'c1→c2 одни доки'
    assert ob.versiya_ravna_obrazu(c2, c3) is False, 'c3 — не предок c2 и код'
    assert ob.versiya_ravna_obrazu(c2, 'f' * 40) is False, 'версии нет в зеркале'
    assert ob.versiya_ravna_obrazu(c2, 'prev') is False
    ob2 = U.Obnovlenie(tmp_path / 'net-takogo')
    assert ob2.versiya_ravna_obrazu(c2, c1) is False, 'нет зеркала/скрипта — красная'


# ── очередь пушей ──

class _Z:
    def __init__(self):
        self.vyzovy = []

    def __call__(self, argv, **kw):
        self.vyzovy.append((argv, kw.get('env')))
        return subprocess.CompletedProcess(argv, 0, '', '')


def test_ochered_vetka_po_umolchaniyu_main_i_pereklyuchenie_tolko_slovom(tmp_path):
    f = str(tmp_path / 'vetka')
    assert PO.vetka({}, f) == 'main'
    assert PO.vetka({'REMLAB_PUSH_VETKA': 'test'}, f) == 'test'
    assert PO.vetka({'REMLAB_PUSH_VETKA': 'x'}, f) == 'main'
    (tmp_path / 'vetka').write_text('test\n')
    assert PO.vetka({}, f) == 'test'
    (tmp_path / 'vetka').write_text('Main!')
    assert PO.vetka({}, f) == 'main'


def test_ochered_rebase_i_ci_po_vetke(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('REMLAB_PUSH_VETKA', raising=False)
    z = _Z()
    PO.ci_po_umolchaniyu(run=z)
    PO.rebase_po_umolchaniyu('/w/a', run=z)
    assert z.vyzovy[0][0][-1].endswith('ci-status.sh') and '--branch' not in z.vyzovy[0][0], 'по умолчанию вызов как раньше'
    assert z.vyzovy[2][0] == ['git', '-C', '/w/a', 'rebase', '-q', 'origin/main']
    monkeypatch.setenv('REMLAB_PUSH_VETKA', 'test')
    z = _Z()
    PO.ci_po_umolchaniyu(run=z)
    PO.rebase_po_umolchaniyu('/w/a', run=z)
    assert z.vyzovy[0][0][-2:] == ['--branch', 'test']
    assert z.vyzovy[2][0] == ['git', '-C', '/w/a', 'rebase', '-q', 'origin/test']


def test_ochered_push_peredayot_vetku_skriptu(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    (tmp_path / 'remlab-logs').mkdir()
    monkeypatch.delenv('REMLAB_PUSH_VETKA', raising=False)
    z = _Z()
    PO.push_po_umolchaniyu('/w/a', False, run=z)
    assert z.vyzovy[0][1]['REMLAB_PUSH_VETKA'] == 'main'
    monkeypatch.setenv('REMLAB_PUSH_VETKA', 'test')
    z = _Z()
    PO.push_po_umolchaniyu('/w/a', True, run=z)
    assert z.vyzovy[0][1]['REMLAB_PUSH_VETKA'] == 'test' and z.vyzovy[0][1]['CHINKA_CI'] == '1'


# ── ci_changes: пропуск заметок и в test ──

def test_ci_changes_selftest_zelenyj():
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools/ops/ci_changes.py'), '--selftest'], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-600:] + r.stderr[-300:]


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q']))
