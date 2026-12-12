"""Образ Pixal3D Comfy по рецепту (T-20261212-14): Dockerfile и воркер называют одни и те же коммит ComfyUI и ревизии весов; линтер слоёв меряет в точности рецепта.
Воркер читается как текст (его импорт тянет numpy и PIL)."""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))

import image_recipe_check as L  # noqa: E402

CTX = os.path.join(ROOT, 'tools', 'scout', 'salad', 'trellis')
WORKER = os.path.join(CTX, 'worker_trellis.py')
DOCKERFILE = os.path.join(CTX, 'Dockerfile.pixal3d-comfy')
WORKFLOW = os.path.join(ROOT, '.github', 'workflows', 'build-pixal3d-comfy-trial.yml')


def read(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def const(name):
    for node in ast.parse(read(WORKER)).body:
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', '') == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise KeyError(name)


def test_recipe_lint_passes_dockerfile_and_workflow():
    assert L.check_dockerfile(DOCKERFILE) == []
    assert L.check_workflow(read(WORKFLOW)) == []


def test_dockerfile_bakes_the_worker_comfy_commit_and_folder():
    text = read(DOCKERFILE)
    ref, src = const('COMFY_REF'), const('COMFY_SRC')
    assert f'ComfyUI/archive/{ref}.tar.gz' in text and f'echo {ref} > {src}/REF' in text


def test_dockerfile_verifies_every_int8_file_at_the_worker_revision():
    revs = const('COMFY_REVS')
    need = const('COMFY_COMMON')
    weights = None
    for node in ast.parse(read(WORKER)).body:
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', '') == 'COMFY_WEIGHTS' for t in node.targets):
            weights = ast.literal_eval(node.value)
    found = set(re.findall(r"\('(Comfy-Org/[\w.-]+)', '([\w./-]+\.safetensors)', '([0-9a-f]{40})'\)", read(DOCKERFILE)))
    assert found == {(repo, fn, revs[repo]) for repo, fn in need + weights['int8']}


def test_every_repo_the_worker_asks_for_has_a_revision():
    repos = {repo for repo, _ in const('COMFY_COMMON')} | {'Comfy-Org/TRELLIS.2', 'Comfy-Org/Pixal3D'}
    assert repos <= set(const('COMFY_REVS'))


def test_worker_passes_revision_when_fetching_comfy_weights():
    src = read(WORKER)
    assert 'return [(r, f, COMFY_REVS[r]) for r, f in COMFY_COMMON + COMFY_WEIGHTS[quant]]' in src     # ревизии даёт _models режима comfy
    assert re.search(r'hf_hub_download\(repo, fn, [^\n]*revision=rev\)', src)                   # и они доходят до загрузки


def layer(gib):
    return f'{int(gib * 2 ** 30)}\tRUN /bin/sh -c python3 -c "hf_hub_download(\'a\', \'b\')"\n'


def test_layer_limit_is_read_with_recipe_precision():
    assert L.check_layer_sizes(layer(5.201)) == []      # один файл Pixal3D int8 — 5,201 ГиБ: по рецепту «≤ 5,2», делить нечем
    assert L.check_layer_sizes(layer(5.3))
