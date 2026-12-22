"""Сторож мультиархитектурного образа сайта в CI (Z101 А2): прод — arm64, тестовый стенд на pakardev — amd64, оба берут ОДИН digest общего манифеста.
  + job `image` (нативный arm64) кладёт `<SHA>-arm64`, `image-amd64` (нативный amd64, без QEMU) — `<SHA>-amd64`, `image-manifest` склеивает их в общий тег = SHA;
  + общий тег ставит ТОЛЬКО image-manifest, и без `latest` (его ставит Deploy после зелёного CI); сборка сайта не пишет тег = SHA сама;
  + сбой amd64 или склейки CI не краснит (`continue-on-error`), а сборка arm64 для прода остаётся блокирующей; нет общего тега — Deploy собирает образ сам (контракт `imagetools inspect` цел);
  + Dockerfile сайта без привязки к архитектуре.
  python tools/ops/tests/test_ci_image_multiarch.py   (CI, job ops; pytest тоже подберёт)"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')
DEPLOY = os.path.join(ROOT, '.github', 'workflows', 'deploy.yml')


def _jobs():
    import yaml
    with open(CI, encoding='utf-8') as f:
        return yaml.safe_load(f)['jobs']


def _builds(job, site=True):
    """Шаги docker/build-push-action; site=True — только образ сайта (корневой Dockerfile; образ кадров — с `file: infra/draft/Dockerfile`)."""
    out = []
    for s in job['steps']:
        if str(s.get('uses', '')).startswith('docker/build-push-action'):
            w = s.get('with', {})
            if ('file' not in w) == site:
                out.append(w)
    return out


def test_tri_job_est():
    jobs = _jobs()
    for name in ('image', 'image-amd64', 'image-manifest'):
        assert name in jobs, name


def test_arm64_nativno_i_blokiruyushchaya():
    j = _jobs()['image']
    assert j['runs-on'] == 'ubuntu-24.04-arm'
    assert 'continue-on-error' not in j, 'сборка arm64 для прода — блокирующая, как была'
    b = _builds(j)
    assert len(b) == 1 and b[0]['platforms'] == 'linux/arm64'
    assert str(b[0]['tags']).endswith('${{ env.TARGET_SHA }}-arm64')
    assert j['outputs']['ready'] == '${{ steps.gate.outputs.ready }}', 'image-manifest берёт «выкладка нужна» отсюда'


def test_amd64_nativno_i_ne_krasnit_ci():
    j = _jobs()['image-amd64']
    assert j['runs-on'] == 'ubuntu-latest' and 'arm' not in j['runs-on']
    assert j['continue-on-error'] is True
    assert not any('qemu' in str(s.get('uses', '')) for s in j['steps']), 'amd64 — нативно, без QEMU'
    b = _builds(j)
    assert len(b) == 1 and b[0]['platforms'] == 'linux/amd64'
    assert str(b[0]['tags']).endswith('${{ env.TARGET_SHA }}-amd64')
    assert 'scope=app-amd64' in str(b[0]['cache-from']) and 'scope=app-amd64' in str(b[0]['cache-to']), 'свой кэш слоёв, не затирает arm64'
    assert any('deploy-need.sh' in str(s.get('run', '')) for s in j['steps']), 'при «выкладка не нужна» — не собираем'


def test_obshchij_teg_stavit_tolko_manifest_bez_latest():
    jobs = _jobs()
    for name in ('image', 'image-amd64'):
        for w in _builds(jobs[name]):
            t = str(w['tags'])
            assert t.endswith('-arm64') or t.endswith('-amd64'), (name, t)
            assert ':latest' not in t
            assert str(w.get('provenance')).lower() == 'false' and str(w.get('sbom')).lower() == 'false', 'без аттестаций: в манифесте только linux/arm64 и linux/amd64'
    m = jobs['image-manifest']
    assert m['continue-on-error'] is True
    assert set(m['needs']) == {'image', 'image-amd64'}
    cond = str(m['if'])
    assert 'always()' in cond and "needs.image.result == 'success'" in cond and "needs.image.outputs.ready == 'true'" in cond
    run = '\n'.join(str(s.get('run', '')) for s in m['steps'])
    assert 'docker buildx imagetools create -t "${IMAGE}:${TARGET_SHA}" $srcs' in run
    assert '${IMAGE}:${TARGET_SHA}-arm64' in run and '${IMAGE}:${TARGET_SHA}-amd64' in run
    assert 'imagetools inspect "${IMAGE}:${TARGET_SHA}-amd64"' in run and '::warning::' in run, 'нет amd64 — общий тег всё равно ставится (arm64), с предупреждением'
    assert ':latest' not in run, '`latest` ставит Deploy после зелёного CI'


def test_deploy_kontrakt_ne_izmenen():
    d = open(DEPLOY, encoding='utf-8').read()
    assert 'docker buildx imagetools inspect "${IMAGE}:${TARGET_SHA}"' in d, 'Deploy ищет образ по тегу = SHA (теперь это общий манифест)'
    assert 'imagetools create -t "${IMAGE}:latest" "${IMAGE}:${TARGET_SHA}"' in d


def test_dockerfile_bez_arhitektury():
    t = open(os.path.join(ROOT, 'Dockerfile'), encoding='utf-8').read()
    bad = re.findall(r'(?i)(arm64|aarch64|x86[_-]64|amd64)', t)
    assert not bad, f'Dockerfile сайта привязан к архитектуре: {bad}'


if __name__ == '__main__':
    fails = 0
    for n, f in sorted(globals().items()):
        if n.startswith('test_') and callable(f):
            try:
                f()
                print('ok  ', n)
            except AssertionError as e:
                fails += 1
                print('FAIL', n, e)
    sys.exit(1 if fails else 0)
