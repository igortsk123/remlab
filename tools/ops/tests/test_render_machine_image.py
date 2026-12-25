"""Z103: образ машины рендера Salad собирается на GitHub по рецепту (build-render-machine-trial.yml + Dockerfile.render-machine).
Раньше его собирал локальный build_render.sh без линтера и метки — платный запуск без метки отказывает. Сеть и docker не нужны: контекст собирается так же, как в CI, линтер читает настоящий код."""
import fnmatch
import os
import re
import subprocess
import sys

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
import image_recipe_check as C  # noqa: E402

MACHINE = os.path.join(ROOT, 'tools', 'scout', 'render_gpu', 'machine')
DOCKERFILE = os.path.join(MACHINE, 'Dockerfile.render-machine')
WORKFLOW = os.path.join(ROOT, '.github', 'workflows', 'build-render-machine-trial.yml')


def _read(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


@pytest.fixture
def ctx(tmp_path):
    """Контекст как в CI: stage_machine_code.py кладёт код в <ctx>/code/…, Dockerfile — рядом."""
    out = tmp_path / 'ctx'
    r = subprocess.run([sys.executable, os.path.join(MACHINE, 'stage_machine_code.py'), ROOT, str(out / 'code')], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    (out / 'Dockerfile.render-machine').write_text(_read(DOCKERFILE), encoding='utf-8')
    return out


def test_recept_obraza_prohodit_po_nastoyashchemu_kodu(ctx):
    assert C.check_dockerfile(str(ctx / 'Dockerfile.render-machine')) == []


def test_workflow_po_receptu_i_metka(ctx):
    text = _read(WORKFLOW)
    assert C.check_wiring_text(text) == []
    assert C.check_workflow(text, where=str(ctx), has_weights=C.dockerfile_has_weights(_read(DOCKERFILE))) == []
    assert 'build-render-machine-trial.yml' in text and '--label "remlab.recipe=$RECIPE_SEAL"' in text


def test_spisok_faylov_i_copy_sovpadayut():
    """Каждый файл списка — в COPY, каждый COPY из code/ — в списке (иначе образ едет с копией «на глаз» или без файла)."""
    spisok = {ln.strip() for ln in _read(os.path.join(MACHINE, 'render_machine_files.txt')).splitlines() if ln.strip() and not ln.startswith('#')}
    copied = set()
    for ln in _read(DOCKERFILE).splitlines():
        m = re.match(r'COPY\s+(?!--from)(.+)$', ln)
        if m:
            copied |= {t[len('code/'):] for t in m.group(1).split()[:-1] if t.startswith('code/')}
    assert copied == spisok
    assert all(os.path.isfile(os.path.join(ROOT, f)) for f in spisok)


def test_kod_obraza_ravnyj_celi_worker_prezhnego_dockerfile():
    """Тот же набор файлов, что копировала цель worker прежнего Dockerfile.render (воркер, агент, проба готовности, бенч, рендер, протокол, стена-картины)."""
    old = _read(os.path.join(ROOT, 'tools', 'scout', 'render_gpu', 'Dockerfile.render'))
    old_names = {t for ln in old.splitlines() if (m := re.match(r'COPY\s+(?!--from)(.+)$', ln)) for t in m.group(1).split()[:-1] if not t.startswith('scenes') and not t.endswith('.tar.xz')}      # сцены — цель bench, архив Blender — теперь качает сборка на GitHub по sha256
    new_names = {os.path.basename(t) for t in (ln.strip() for ln in _read(os.path.join(MACHINE, 'render_machine_files.txt')).splitlines() if ln.strip() and not ln.startswith('#'))}
    assert {os.path.basename(t) for t in old_names} == new_names


def test_vetka_ne_zapuskaet_build_render_trial():
    """build-render-trial.yml («кадры форм») идёт от trial/render*: ветка машины рендера под эту маску попасть не должна."""
    wf = yaml.safe_load(_read(WORKFLOW))
    other = yaml.safe_load(_read(os.path.join(ROOT, '.github', 'workflows', 'build-render-trial.yml')))
    mine = (wf.get('on') or wf.get(True))['push']['branches']
    theirs = (other.get('on') or other.get(True))['push']['branches']
    sample = [b.replace('*', 'x') for b in mine]
    assert sample and not any(fnmatch.fnmatch(s, pat) for s in sample for pat in theirs)
    assert not any(fnmatch.fnmatch('trial/render-1127', pat) for pat in mine)


def test_obraz_bez_seti_i_bez_pereopredeleniya_offline():
    text = _read(DOCKERFILE)
    assert re.search(r'^\s+HF_HUB_OFFLINE=1', text, re.M) or 'ENV HF_HUB_OFFLINE=1' in text
    assert 'latest' not in text.lower()
    wf = _read(WORKFLOW)
    assert wf.count('--network none') >= 3                 # Blender, воркер/агент, файлы — все без сети
    assert 'HF_HUB_OFFLINE=0' not in wf and '|| true' not in wf
