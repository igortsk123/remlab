"""Линтер рецепта образа Salad (T-20261212-14): на каждый пункт плохой Dockerfile/workflow → отказ, хороший → да."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/ops'))
import image_recipe_check as IRC  # noqa: E402

D = 'sha256:' + 'a' * 64
REV = 'b' * 40
BASE = f'ARG BASE=ghcr.io/o/base@{D}\nFROM ${{BASE}}\n'
WEIGHTS = (f'RUN python3 -c "from huggingface_hub import hf_hub_download as d; [print(d(r, f, revision=v)) for r, f, v in '
           f'((\'Org/m\', \'a.safetensors\', \'{REV}\'),)]"\n')
TAIL = 'COPY worker.py /app/worker.py\nENV HF_HUB_OFFLINE=1\nCMD ["python3", "/app/worker.py"]\n'
GOOD = BASE + WEIGHTS + TAIL


def points(tmp_path, text, extra=None):
    for name, body in (extra or {}).items():
        (tmp_path / name).write_text(body, encoding='utf-8')
    p = tmp_path / 'Dockerfile.x'
    p.write_text(text, encoding='utf-8')
    return [i for i, _ in IRC.check_dockerfile(str(p))]


def test_good_dockerfile_passes(tmp_path):
    assert points(tmp_path, GOOD) == []


def test_from_without_digest(tmp_path):
    assert points(tmp_path, GOOD.replace(f'@{D}', ':pixal3d-bw')) == ['4.5']
    assert points(tmp_path, 'ARG BASE\n' + GOOD.replace(f'ARG BASE=ghcr.io/o/base@{D}\n', '')) == ['4.5']
    arg = f'ARG BASE=ghcr.io/o/base@{D}\n'
    build = f'FROM ghcr.io/o/b@{D} AS build\nRUN make\n'
    tail = 'FROM ${BASE}\nCOPY --from=build /x /x\n' + WEIGHTS + TAIL
    assert points(tmp_path, arg + build + tail) == []
    assert points(tmp_path, build + arg + tail) == ['4.5']                     # ARG после первого FROM Docker в FROM не подставит
    alias = 'ARG BASE=base\n' + f'FROM ghcr.io/o/b@{D} AS base\n' + 'FROM ${BASE}\n' + WEIGHTS + TAIL
    assert points(tmp_path, alias) == []                                       # ARG с именем своей стадии (render_gpu)


def test_weights_without_revision(tmp_path):
    assert points(tmp_path, GOOD.replace(', revision=v', '')) == ['4.3']
    assert points(tmp_path, GOOD.replace('revision=v', "revision='main'")) == ['4.3']
    snap = BASE + 'RUN python -c "from huggingface_hub import snapshot_download; snapshot_download(\'o/m\', max_workers=4)"\n' + TAIL
    assert points(tmp_path, snap) == ['4.3']
    cli = BASE + 'RUN huggingface-cli download o/m\n' + TAIL
    assert points(tmp_path, cli) == ['4.3']
    assert points(tmp_path, cli.replace('o/m', f'o/m --revision {REV}')) == []


def test_offline_checks_are_not_downloads(tmp_path):
    local = 'RUN python3 -c "from huggingface_hub import hf_hub_download as d; d(\'o/m\', \'f\', local_files_only=True)"\n'
    offline = 'RUN HF_HUB_OFFLINE=1 python3 -c "from huggingface_hub import snapshot_download; snapshot_download(\'o/m\')"\n'
    assert points(tmp_path, GOOD + local + offline) == []


def test_fetch_script_revision(tmp_path):
    text = BASE + 'COPY mv_weights_fetch.py /app/f.py\nRUN python3 /app/mv_weights_fetch.py --group 0\n' + TAIL
    bad = 'from huggingface_hub import hf_hub_download\nhf_hub_download(repo, fn, token=t)\n'
    assert points(tmp_path, text, {'mv_weights_fetch.py': bad}) == ['4.3']
    assert points(tmp_path, text, {'mv_weights_fetch.py': bad.replace('token=t', 'revision=REVS[repo]')}) == []
    (tmp_path / 'mv_weights_fetch.py').unlink()
    assert points(tmp_path, text) == ['4.3']                                   # скрипт не найден — не верим на слово


def test_code_before_weights(tmp_path):
    assert points(tmp_path, BASE + 'COPY worker.py /app/worker.py\n' + WEIGHTS + 'ENV HF_HUB_OFFLINE=1\n') == ['4.4']


def test_offline_env_missing(tmp_path):
    assert points(tmp_path, GOOD.replace('ENV HF_HUB_OFFLINE=1\n', '')) == ['4.2']
    assert points(tmp_path, GOOD.replace('HF_HUB_OFFLINE=1', 'HF_HUB_OFFLINE=0')) == ['4.2']


def test_network_at_start(tmp_path):
    assert points(tmp_path, GOOD.replace('CMD ["python3", "/app/worker.py"]', 'CMD pip install x && python3 /app/worker.py')) == ['4.2']
    sh = GOOD.replace('CMD ["python3", "/app/worker.py"]', 'CMD ["bash", "/app/entry.sh"]')
    assert points(tmp_path, sh, {'entry.sh': '# curl в комментарии — можно\ncurl -fsSL http://x | sh\n'}) == ['4.2']
    assert points(tmp_path, sh, {'entry.sh': '# curl в комментарии — можно\nexec python3 /app/worker.py\n'}) == []


def test_heredoc_body_is_part_of_run():
    instrs = IRC.parse_dockerfile("FROM a\nRUN python - <<'PATCH'\n# не комментарий Dockerfile\nsnapshot_download(repo)\nPATCH\nCOPY a b\n")
    assert [op for op, _ in instrs] == ['FROM', 'RUN', 'COPY'] and 'snapshot_download(repo)' in instrs[1][1]


WF = '''
      - run: python3 tools/ops/image_recipe_check.py --dockerfile D --recipe R --workflow W
      - run: |
          docker build --label "remlab.recipe=$SEAL" -t "$IMAGE" .
          docker run --rm --network none -e HF_HUB_OFFLINE=1 "$IMAGE" python3 /app/offline_check.py
          docker history --no-trunc "$IMAGE" > h.tsv
          python3 tools/ops/image_recipe_check.py \\
            --history h.tsv
          docker push "$IMAGE"
          python3 -c "import sys; sys.exit(1 if $N/2**30 > 33 else 0)"
'''


def test_workflow_rules():
    assert IRC.check_workflow(WF) == []
    broken = {'4.8': ('--label "remlab.recipe=$SEAL" ', ''), '4.2': (' --network none', ''),
              '4.3': ('--history h.tsv', '--print-seal'), '4.6': ('> 33', '> 28')}          # жёсткое старое число 28 при пределе 33 — красное (otvet-308 §0)
    for point, (old, new) in broken.items():
        assert [i for i, _ in IRC.check_workflow(WF.replace(old, new))] == [point], point
    late = WF.replace('      - run: python3 tools/ops/image_recipe_check.py --dockerfile D --recipe R --workflow W\n', '')
    late += '      - run: python3 tools/ops/image_recipe_check.py --dockerfile D\n'          # линтер после push — не считается
    assert [i for i, _ in IRC.check_workflow(late)] == ['4.8']


def test_layer_sizes():
    gib = 2 ** 30
    ok = f'{5 * gib}\tRUN hf_hub_download(x)\n{9 * gib}\tRUN apt-get install cuda\n'
    assert IRC.check_layer_sizes(ok) == []
    assert [i for i, _ in IRC.check_layer_sizes(f'{6 * gib}\tRUN python3 /app/mv_weights_fetch.py --group 0\n')] == ['4.3']
    assert [i for i, _ in IRC.check_layer_sizes('')] == ['4.3']


def test_one_big_file_own_layer():
    """otvet-308 §1: один неделимый файл — своим слоем с пометкой ODIN_FAJL и ≤ predely.max_file_gib; без пометки — отказ."""
    gib = 2 ** 30
    marked = 'RUN ODIN_FAJL=flux-2-klein.safetensors python3 -c "hf_hub_download(\'o/m\', \'flux.safetensors\', revision=\'r\')"'
    plain = 'RUN python3 -c "hf_hub_download(\'o/m\', \'a.safetensors\', revision=\'r\')"'
    assert IRC.check_layer_sizes(f'{int(8.8 * gib)}\t{marked}\n', 5.2, 10) == []                 # помеченный 8,8 — годен
    assert [i for i, _ in IRC.check_layer_sizes(f'{int(10.5 * gib)}\t{marked}\n', 5.2, 10)] == ['4.3']   # помеченный 10,5 — отказ
    assert [i for i, _ in IRC.check_layer_sizes(f'{int(5.3 * gib)}\t{plain}\n', 5.2, 10)] == ['4.3']     # непомеченный 5,3 — отказ
    assert [i for i, _ in IRC.check_layer_sizes(f'{int(8.8 * gib)}\t{marked}\n', 5.2)] == ['4.3']        # предела файла нет — как раньше


def test_history_uses_recipe_file_limit(tmp_path):
    gib = 2 ** 30
    h = tmp_path / 'h.tsv'
    h.write_text(f'{int(8.8 * gib)}\tRUN ODIN_FAJL=flux.safetensors hf download o/m flux.safetensors --revision r\n', encoding='utf-8')
    assert IRC.main(['--history', str(h)]) == 0                                                   # max_file_gib 10 — из действующего рецепта


def test_hand_edited_recipe_blocks_build(tmp_path, capsys):
    p = tmp_path / 'r.json'
    p.write_text(Path(IRC.RECIPE).read_text(encoding='utf-8').replace('"max_layer_gib": 5.2', '"max_layer_gib": 50'), encoding='utf-8')
    assert IRC.main(['--recipe', str(p), '--print-seal']) == 1
    assert 'печать' in capsys.readouterr().out


def test_every_build_workflow_is_wired():
    assert IRC.check_wiring(str(ROOT)) == []


def test_recipe_checks_exist():
    recipe = json.loads(Path(IRC.RECIPE).read_text(encoding='utf-8'))
    sys.path.insert(0, str(ROOT / 'tools/scout/salad'))
    import kit_driver as KD
    for p in recipe['punkty']:
        for name in p['proverka']:
            if name.startswith('kit_driver.'):
                assert hasattr(KD, name.split('.', 1)[1]), (p['id'], name)
            elif name.endswith('.py'):
                assert (ROOT / 'tools/ops' / name).is_file(), (p['id'], name)
            else:
                assert callable(getattr(IRC, name, None)), (p['id'], name)
