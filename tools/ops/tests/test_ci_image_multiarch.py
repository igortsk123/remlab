"""Сторож мультиархитектурного образа сайта в CI (Z101 А2): прод — arm64, тестовый стенд на pakardev — amd64, оба берут ОДИН digest общего манифеста.
  + job `image` (нативный arm64) кладёт `<SHA>-arm64`, `image-amd64` (нативный amd64, без QEMU) — `<SHA>-amd64`, `image-manifest` склеивает их в общий тег = SHA;
  + общий тег ставит ТОЛЬКО image-manifest, и без `latest` (его ставит Deploy после зелёного CI); сборка сайта не пишет тег = SHA сама;
  + Z172-n1 (план Astra, шаг 6): ВСЕ ТРИ job блокирующие — выпуск приложения зелёный, только если собраны обе архитектуры и общий манифест (раньше amd64 и склейка
    стояли с `continue-on-error`, упавший amd64 CI не краснил и «зелёный» выпуск не доезжал до стенда); склейка без любого из образов — отказ, не «тег только arm64»;
    после склейки манифест проверяется на обе платформы; образ в deploy.yml берётся по согласованному digest, без пересборки;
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


def test_amd64_nativno_i_krasnit_ci():
    j = _jobs()['image-amd64']
    assert j['runs-on'] == 'ubuntu-latest' and 'arm' not in j['runs-on']
    assert 'continue-on-error' not in j, 'Z172-n1: упавший amd64 обязан краснить CI — зелёный выпуск = обе архитектуры'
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
    assert 'continue-on-error' not in m, 'Z172-n1: сбой склейки краснит CI'
    assert set(m['needs']) == {'image', 'image-amd64'}
    cond = str(m['if'])
    assert 'always()' in cond and "needs.image.result == 'success'" in cond and "needs.image.outputs.ready == 'true'" in cond
    run = '\n'.join(str(s.get('run', '')) for s in m['steps'])
    assert 'docker buildx imagetools create -t "${IMAGE}:${TARGET_SHA}" "${IMAGE}:${TARGET_SHA}-arm64" "${IMAGE}:${TARGET_SHA}-amd64"' in run, 'склейка — из ОБЕИХ архитектур'
    assert 'for arch in arm64 amd64' in run and 'imagetools inspect "${IMAGE}:${TARGET_SHA}-${arch}"' in run, 'нет любого из двух образов — проверка до склейки'
    assert 'exit 1' in run and '::error::' in run
    assert '::warning::' not in run and '$srcs' not in run, '«тег только arm64 с предупреждением» убран: зелёный только с обеими'
    assert 'linux/arm64' in run and 'linux/amd64' in run and 'Platform:' in run, 'после склейки — обе платформы в манифесте'
    assert ':latest' not in run, '`latest` ставит только согласованная выкладка'


def test_amd64_i_manifest_ne_myagkie():
    """Z172-n1: ни одна из трёх image-job не мягкая ни на уровне job, ни на шагах, что определяют образ сайта (кроме образа кадров в `image`)."""
    jobs = _jobs()
    for name in ('image', 'image-amd64', 'image-manifest'):
        assert jobs[name].get('continue-on-error') is not True, name
    for name in ('image-amd64', 'image-manifest'):
        assert not any(s.get('continue-on-error') is True for s in jobs[name]['steps']
                       if 'docker buildx imagetools' in str(s.get('run', '')) or str(s.get('uses', '')).startswith('docker/build-push-action')), name


def test_deploy_kontrakt_obraz_po_digest():
    """deploy.yml: образ сайта ищется по тегу = SHA (общий манифест), совпадение с согласованным digest — обязательно; пересборки после согласия нет."""
    d = open(DEPLOY, encoding='utf-8').read()
    assert 'docker buildx imagetools inspect "${IMAGE}:${TARGET_SHA}"' in d, 'Deploy ищет образ по тегу = SHA (общий манифест)'
    assert '"$have" != "$TARGET_DIGEST"' in d, 'digest образа ≠ согласованному — отказ'
    assert 'imagetools create -t "${IMAGE}:latest" "${IMAGE}:${TARGET_SHA}"' in d
    assert 'docker/build-push-action' in d and d.count('build-push-action@v6') == 1, 'остался только образ кадров (arm64, continue-on-error); образ сайта после согласия не пересобирается'
    assert "REMLAB_IMAGE='${IMAGE}@${TARGET_DIGEST}'" in d, 'на сервер уходит образ по digest, не по подвижному тегу'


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
