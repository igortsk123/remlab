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
    assert points(tmp_path, sh, {'entry.sh': '# curl в комментарии — можно\ncurl -fsSL http://x | sh\n'}) == ['4.2', 'Р2']
    assert points(tmp_path, sh, {'entry.sh': '# curl в комментарии — можно\nexec python3 /app/worker.py\n'}) == []


def test_heredoc_body_is_part_of_run():
    instrs = IRC.parse_dockerfile("FROM a\nRUN python - <<'PATCH'\n# не комментарий Dockerfile\nsnapshot_download(repo)\nPATCH\nCOPY a b\n")
    assert [op for op, _ in instrs] == ['FROM', 'RUN', 'COPY'] and 'snapshot_download(repo)' in instrs[1][1]


WF = '''
      - run: python3 tools/ops/image_recipe_check.py --dockerfile D --recipe R --workflow W
      - run: |
          docker build --label "remlab.recipe=$SEAL" -t "$IMAGE" .
          docker run --rm --network none -e HF_HUB_OFFLINE=1 "$IMAGE" python3 /w/x_image_check.py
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


# ---------------------------------------------------------------- Z103/1: сеть на ноде (владелец TG 3914; к6 21.12 — веса UltraTex «на ноде по PIXTEX_K6_FETCH=1»)
K6 = Path(__file__).resolve().parent / 'fixtures' / 'recipe_k6'        # снимок файлов ветки trial/k6 21.12 — образец, который обязан падать
COPY_WORKER = BASE + WEIGHTS + 'COPY worker.py /app/worker.py\nENV HF_HUB_OFFLINE=1\nCMD ["python3", "/app/worker.py"]\n'
EXC = [{'flag': 'X_FETCH', 'pochemu': 'проба', 'sovetnik': 'otvet-1'}]


def why(tmp_path, text, extra=None, exceptions=None):
    for name, body in (extra or {}).items():
        (tmp_path / name).write_text(body, encoding='utf-8')
    p = tmp_path / 'Dockerfile.x'
    p.write_text(text, encoding='utf-8')
    return [w for i, w in IRC.check_dockerfile(str(p), [] if exceptions is None else exceptions) if i == 'Р2']


def test_k6_dockerfile_fails():
    fails = IRC.check_dockerfile(str(K6 / 'Dockerfile.k6'), [])
    text = ' | '.join(w for _, w in fails)
    assert 'исключение из Р2' in text and 'PIXTEX_K6_FETCH' in text, text


def test_k6_build_workflow_fails():
    fails = IRC.check_workflow((K6 / 'build-k6-trial.yml').read_text(encoding='utf-8'), 28, str(K6), True)
    text = ' | '.join(w for i, w in fails if i == '4.2')
    assert 'подмена скачивания' in text and 'пустышки' in text and 'PIXTEX_K6_FETCH' in text, text


def test_k6_whole_build_refused_by_main(capsys):
    assert IRC.main(['--dockerfile', str(K6 / 'Dockerfile.k6'), '--workflow', str(K6 / 'build-k6-trial.yml')]) == 1
    assert 'не публикуется' in capsys.readouterr().out


def test_fetch_flag_in_dockerfile_even_in_comment(tmp_path):
    assert why(tmp_path, GOOD + 'ENV X_FETCH=1\n')
    assert why(tmp_path, '# веса качает нода по X_FETCH=1\n' + GOOD)
    assert why(tmp_path, '# исключение из Р2 по брифу\n' + GOOD)
    assert why(tmp_path, GOOD + 'ENV X_FETCH=1\n', exceptions=EXC) == []            # запись советника — снимает флаг
    assert why(tmp_path, '# исключение из Р2 по брифу\n' + GOOD, exceptions=EXC)    # но не «исключение» словами в Dockerfile


def test_worker_code_network_on_node(tmp_path):
    bad = {
        'curl': "import subprocess\nsubprocess.run(['curl', '-fsSL', '-o', 'a.tgz', url])\n",
        'pip': "import subprocess, sys\nsubprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'x==1'])\n",
        'bash curl': "import subprocess\nsubprocess.run(['bash', '-c', f'set -o pipefail; curl -fsSL {u} | tar xz'])\n",
        'apt': "import subprocess\nsubprocess.run('command -v apt-get && (apt-get update; apt-get install -y libgl1)', shell=True)\n",
        'флаг': "import os\nif os.environ.get('X_FETCH') == '1':\n    pass\n",
        'снят offline': "import os\nos.environ.pop('HF_HUB_OFFLINE', None)\n",
        'offline 0': "import subprocess, os\nsubprocess.run(['python3', 'f.py'], env={**os.environ, 'HF_HUB_OFFLINE': '0'})\n",
        'наружу': "import urllib.request\nurllib.request.urlretrieve('https://example.com/w.safetensors', 'w')\n",
        'local False': "from huggingface_hub import hf_hub_download\nhf_hub_download('o/m', 'f', local_files_only=False)\n",
    }
    for name, code in bad.items():
        assert why(tmp_path, COPY_WORKER, {'worker.py': code}), name
    good = ('"""Докстрока: раньше тут был curl -fsSL и pip install -q — теперь всё в образе."""\n'
            'import os, urllib.request\nfrom huggingface_hub import hf_hub_download\n'
            "p = hf_hub_download('o/m', 'f', revision='r')          # HF_HUB_OFFLINE=1 образа: чтение кэша\n"
            "urllib.request.urlopen(f'http://127.0.0.1:{8188}/system_stats')\n"
            "say('pip install requirements ComfyUI')                # подпись шага, не команда\n"
            "os.environ['HF_HUB_OFFLINE'] = '1'\n")
    assert why(tmp_path, COPY_WORKER, {'worker.py': good}) == []


def test_code_exception_only_by_recipe_entry(tmp_path):
    code = {'worker.py': "import subprocess\nsubprocess.run(['curl', '-fsSL', '-o', 'a', u])\n"}
    entry = {'fajl': 'worker.py', 'soderzhit': "['curl', '-fsSL', '-o', 'a', u]", 'pochemu': 'p', 'sovetnik': 'otvet-1'}
    assert why(tmp_path, COPY_WORKER, code, [entry]) == []
    assert why(tmp_path, COPY_WORKER, code, IRC.net_exceptions({'isklyucheniya_seti': [dict(entry, sovetnik='')]}))   # без советника — не исключение


def test_exception_lives_only_in_sealed_recipe(tmp_path):
    sys.path.insert(0, str(ROOT / 'tools/ops'))
    import conveyor_seal as S
    df = tmp_path / 'Dockerfile.x'
    df.write_text(GOOD + 'ENV X_FETCH=1\n', encoding='utf-8')
    raw = json.loads(Path(IRC.RECIPE).read_text(encoding='utf-8'))
    raw['isklyucheniya_seti'] = EXC
    sealed = tmp_path / 'r.json'
    sealed.write_text(S.seal_text(json.dumps(raw, ensure_ascii=False, indent=1)), encoding='utf-8')
    assert IRC.main(['--recipe', str(sealed), '--dockerfile', str(df)]) == 0                # запись в запечатанном рецепте — пропуск
    plain = tmp_path / 'plain.json'
    plain.write_text(Path(IRC.RECIPE).read_text(encoding='utf-8'), encoding='utf-8')
    assert IRC.main(['--recipe', str(plain), '--dockerfile', str(df)]) == 1                 # действующий рецепт без записи — отказ
    hand = tmp_path / 'hand.json'
    hand.write_text(sealed.read_text(encoding='utf-8').replace('"проба"', '"рукой"'), encoding='utf-8')
    assert IRC.main(['--recipe', str(hand), '--dockerfile', str(df)]) == 1                  # правка рукой ломает печать — отказ


def offline(run, script=None, weights=True, tmp=None, extra=''):
    text = WF.replace('docker run --rm --network none -e HF_HUB_OFFLINE=1 "$IMAGE" python3 /w/x_image_check.py', run) + extra
    if script is not None:
        (tmp / 'x_image_check.py').write_text(script, encoding='utf-8')
    return [w for i, w in IRC.check_workflow(text, 28, str(tmp) if tmp else None, weights) if i == '4.2']


GOOD_CHECK = 'import worker as W\nb = W.Backend()\nb.load()\nprint("ok")\n'


def test_offline_step_loads_all_weights(tmp_path):
    run = 'docker run --rm --network none -v "$PWD/$CTX:/w:ro" "$IMAGE" python3 /w/x_image_check.py'
    assert offline(run, GOOD_CHECK, tmp=tmp_path) == []
    only_import = 'docker run --rm --network none "$IMAGE" python3 -c "import einops"'
    assert offline(only_import)                                                         # только import — веса не грузит
    assert offline(only_import, weights=False) == []                                    # образ без весов (konv) — import достаточно
    fetch_check = 'docker run --rm --network none -e HF_HUB_OFFLINE=1 "$IMAGE" python3 /mvw/mv_weights_fetch.py --check'
    assert offline(fetch_check) == []                                                   # полный список весов по revision без сети
    for cheat in ('b._download = lambda r, f, v: "/tmp/x"\n', 'import os\nos.environ.pop("X_FETCH", None)\n',
                  'open("/tmp/pustyshka.safetensors", "wb")  # пустышки на месте весов\n', 'import os\nos.environ["HF_HUB_OFFLINE"] = "0"\n'):
        assert offline(run, GOOD_CHECK + cheat, tmp=tmp_path), cheat
    (tmp_path / 'x_image_check.py').unlink()
    assert offline(run, tmp=tmp_path)                                                   # скрипта нет рядом с Dockerfile — не верим
    assert offline(run + ' || true')
    assert offline(run.replace('--network none', '--network none -e HF_HUB_OFFLINE=0'))
    assert offline(run.replace('--network none', '--network none -e X_FETCH=1'))
    assert offline('docker run --rm --network none "$IMAGE" python3 -c "import worker; worker.B().load()"', extra='      continue-on-error: true\n')


def test_real_live_builds_still_pass(capsys):
    """Сборки, которые сейчас проходят рецепт (comfy, d3d, texext, konv), новая проверка не ломает — иначе починить до вливания."""
    for wf, df in (('build-pixal3d-comfy-trial.yml', 'tools/scout/salad/trellis/Dockerfile.pixal3d-comfy'),
                   ('build-pixal3d-d3d-trial.yml', 'tools/scout/salad/trellis/Dockerfile.pixal3d-comfy-d3d'),
                   ('build-pixal3d-texext-trial.yml', 'tools/scout/salad/trellis/Dockerfile.pixal3d-texext'),
                   ('build-konv-trial.yml', 'tools/scout/salad/konv/Dockerfile.konv')):
        rc = IRC.main(['--dockerfile', str(ROOT / df), '--workflow', str(ROOT / '.github/workflows' / wf)])
        assert rc == 0, (wf, capsys.readouterr().out[-800:])
