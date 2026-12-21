#!/usr/bin/env python3
"""ЛИНТЕР РЕЦЕПТА ОБРАЗА SALAD (T-20261212-14, владелец TG 5152/5157; ответ советника 299). Рецепт — tools/scout/rules/salad-image-recipe.json.

    python3 tools/ops/image_recipe_check.py --dockerfile D [--workflow W]   # до сборки: нарушение → код 1, образ не публикуется
    python3 tools/ops/image_recipe_check.py --history history.tsv           # после сборки, до push: слои весов ≤ predely.max_layer_gib
    python3 tools/ops/image_recipe_check.py --print-seal                    # печать рецепта → docker build --label remlab.recipe=<печать>
    python3 tools/ops/image_recipe_check.py --wiring                        # CI: каждый .github/workflows/build-*.yml зовёт линтер до push и ставит метку

history.tsv: `docker history --no-trunc --human=false --format '{{.Size}}\\t{{.CreatedBy}}' <образ>`.
Это статическая проверка текста, не доказательство: что воркер грузится без сети, доказывает только `docker run --network none` в самой сборке.
Только стандартная библиотека — идёт шагом сборки на голом раннере.
"""
import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
import conveyor_seal as SEAL  # noqa: E402

RECIPE = os.path.join(ROOT, 'tools', 'scout', 'rules', 'salad-image-recipe.json')
LABEL = 'remlab.recipe'

DIGEST_END = re.compile(r'@sha256:[0-9a-f]{64}$')
HF_CLI = re.compile(r'\b(?:huggingface-cli|hf)\s+download\b([^;&|]*)')
FETCH_SCRIPT = re.compile(r'([\w./-]*(?:fetch\w*weights|weights\w*fetch)\w*\.(?:py|sh))')
WEIGHT_URL = re.compile(r'\b(?:curl|wget)\b[^;&|]*\.(?:safetensors|pth|pt|ckpt|gguf|onnx|bin)\b')
AT_START = re.compile(r'\bpip3?\s+install\b|\bcurl\b|\bwget\b|\bgit\s+clone\b|snapshot_download|hf_hub_download|huggingface-cli')


def load_recipe(path: str) -> dict:
    """Рецепт с целой печатью; иначе ValueError."""
    with open(path, encoding='utf-8') as fh:
        text = fh.read()
    if SEAL.verify_text(text) is not True:
        raise ValueError(f'печать рецепта сломана или отсутствует: {path} (правит только советник: tools/ops/recipe_seal.py)')
    return json.loads(text)


# ---------------------------------------------------------------- разбор Dockerfile
def parse_dockerfile(text: str) -> list:
    """[(ИНСТРУКЦИЯ, аргументы)]: продолжения строк склеены, комментарии выброшены, тело heredoc — в аргументах своей инструкции."""
    out, buf, lines = [], '', iter(text.splitlines())
    for line in lines:
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        if s.endswith('\\'):
            buf += s[:-1] + ' '
            continue
        buf += s
        head, _, args = buf.partition(' ')
        buf = ''
        if head.upper() in ('RUN', 'COPY'):
            for mark in re.findall(r'<<-?\s*["\']?([A-Za-z_]\w*)["\']?', args):
                body = []
                for raw in lines:
                    if raw.strip() == mark:
                        break
                    body.append(raw)
                args += '\n' + '\n'.join(body)
        out.append((head.upper(), args.strip()))
    return out


def final_stage(instrs: list) -> list:
    starts = [i for i, (op, _) in enumerate(instrs) if op == 'FROM']
    return instrs[starts[-1]:] if starts else instrs


# ---------------------------------------------------------------- скачивание весов
def _call_args(text: str, start: int) -> str:
    depth = 0
    for i in range(start, len(text)):
        if text[i] == '(':
            depth += 1
        elif text[i] == ')':
            depth -= 1
            if depth == 0:
                return text[start + 1:i]
    return text[start + 1:]


def network_downloads(text: str) -> list:
    """Аргументы вызовов HF, которые ходят в сеть (local_files_only=True и HF_HUB_OFFLINE=1 — не ходят)."""
    if re.match(r'\s*HF_HUB_OFFLINE=1\b', text):
        return []
    names = {'hf_hub_download', 'snapshot_download'}
    names |= set(re.findall(r'(?:hf_hub_download|snapshot_download)\s+as\s+(\w+)', text))
    out = []
    for name in sorted(names):
        for m in re.finditer(r'(?<![\w.])(?:huggingface_hub\.)?' + name + r'\(', text):
            args = _call_args(text, m.end() - 1)
            if not re.search(r'local_files_only\s*=\s*True', args):
                out.append(args)
    out += [m.group(1) for m in HF_CLI.finditer(text)]
    return out


def is_weight_run(run: str) -> bool:
    if re.match(r'\s*HF_HUB_OFFLINE=1\b', run):
        return False
    fetch = FETCH_SCRIPT.search(run) and '--check' not in run
    return bool(network_downloads(run) or fetch or WEIGHT_URL.search(run))


def _pinned(args: str) -> bool:
    if re.search(r'--revision[ =]\S+', args):
        return not re.search(r'--revision[ =](?:main|master)\b', args)
    m = re.search(r'\brevision\s*=\s*([^,)\s]+)', args)
    return bool(m) and m.group(1).strip('\'"') not in ('None', 'main', 'master', '')


def _read_near(dockerfile_dir: str, ref: str) -> str | None:
    path = os.path.join(dockerfile_dir, os.path.basename(ref))
    try:
        with open(path, encoding='utf-8') as fh:
            return fh.read()
    except OSError:
        return None


# ---------------------------------------------------------------- проверки Dockerfile (имена — в поле proverka рецепта)
def check_from_digest(instrs: list, where: str = '.') -> list:
    args, stages, fails = {}, set(), []
    for op, a in instrs:
        if op == 'ARG' and not stages:
            k, _, v = a.partition('=')
            args[k.strip()] = v.strip().strip('"\'')
        if op != 'FROM':
            continue
        tokens = [t for t in a.split() if not t.startswith('--')]
        ref = tokens[0] if tokens else ''
        real = re.sub(r'\$\{?(\w+)\}?', lambda m: args.get(m.group(1), ''), ref)
        if real not in stages and real != 'scratch' and not DIGEST_END.search(real):   # FROM <имя своей стадии> — не чужой образ
            fails.append(('4.5', f'FROM {ref} — не по digest (нужно ARG BASE=…@sha256:<64 hex> и FROM ${{BASE}})'))
        stages.add(tokens[2] if len(tokens) > 2 and tokens[1].upper() == 'AS' else f'#{len(stages)}')
    return fails


def check_weights_revision(instrs: list, where: str = '.') -> list:
    fails = []
    for op, a in instrs:
        if op != 'RUN' or not is_weight_run(a):
            continue
        for call in network_downloads(a):
            if not _pinned(call):
                fails.append(('4.3', f'веса без закреплённой revision: ({call.strip()[:90]})'))
        m = FETCH_SCRIPT.search(a)
        if m:
            script = _read_near(where, m.group(1))
            if script is None:
                fails.append(('4.3', f'скрипт скачивания весов {m.group(1)} не найден рядом с Dockerfile — revision не проверить'))
            else:
                fails += [('4.3', f'{os.path.basename(m.group(1))}: веса без закреплённой revision: ({c.strip()[:70]})')
                          for c in network_downloads(script) if not _pinned(c)]
    return list(dict.fromkeys(fails))


def check_code_last(instrs: list, where: str = '.') -> list:
    code, fails = '', []
    for op, a in final_stage(instrs):
        if op in ('COPY', 'ADD') and '--from=' not in a:
            tokens = [t.strip('[]",') for t in a.split() if not t.startswith('--')]
            for src in tokens[:-1]:
                helper = re.search(r'fetch|weights', os.path.basename(src), re.I)      # помощник скачивания весов и список весов — не код воркера
                if not helper and not code:
                    code = src
        elif op == 'RUN' and code and is_weight_run(a):
            fails.append(('4.4', f'веса скачиваются после кода (COPY {code}) — правка кода пересоберёт слои весов: {a[:80]}'))
    return fails[:1]


def check_offline_env(instrs: list, where: str = '.') -> list:
    value = None
    for op, a in final_stage(instrs):
        if op == 'ENV':
            pairs = dict(re.findall(r'(\w+)=("[^"]*"|\S+)', a)) if '=' in a.split()[0] else dict([a.split(None, 1)])
            if 'HF_HUB_OFFLINE' in pairs:
                value = pairs['HF_HUB_OFFLINE'].strip('"')
    return [] if value == '1' else [('4.2', 'в образе нет ENV HF_HUB_OFFLINE=1 — нода может пойти за весами в сеть')]


def check_start_command(instrs: list, where: str = '.') -> list:
    fails = []
    for op, a in final_stage(instrs):
        if op not in ('CMD', 'ENTRYPOINT'):
            continue
        texts = [(op, a)]
        for sh in re.findall(r'[\w./-]+\.sh\b', a):
            body = _read_near(where, sh)
            if body:
                texts.append((os.path.basename(sh), '\n'.join(x for x in body.splitlines() if not x.lstrip().startswith('#'))))
        for name, text in texts:
            m = AT_START.search(text)
            if m:
                fails.append(('4.2', f'{name}: на старте ноды «{m.group(0)}» — сеть за кодом/весами на машине запрещена'))
    return fails


DOCKERFILE_CHECKS = (check_from_digest, check_weights_revision, check_code_last, check_offline_env, check_start_command)


def check_dockerfile(path: str) -> list:
    with open(path, encoding='utf-8') as fh:
        instrs = parse_dockerfile(fh.read())
    where = os.path.dirname(os.path.abspath(path))
    if not any(op == 'FROM' for op, _ in instrs):
        return [('4.5', 'в файле нет FROM — это не Dockerfile')]
    return [f for check in DOCKERFILE_CHECKS for f in check(instrs, where)]


# ---------------------------------------------------------------- workflow и слои
def _yaml_code(text: str) -> str:
    """Текст workflow без строк-комментариев, продолжения строк склеены."""
    body = '\n'.join(x for x in text.splitlines() if not x.lstrip().startswith('#'))
    return re.sub(r'\\\n\s*', ' ', body)


def _before_push(code: str) -> str:
    m = re.search(r'docker\s+push\b|--push\b', code)
    return code[:m.start()] if m else code


def check_wiring_text(text: str) -> list:
    """Минимум любой сборки: линтер до push и метка на образе."""
    head, fails = _before_push(_yaml_code(text)), []
    if not re.search(r'image_recipe_check\.py[^\n]*--dockerfile', head):
        fails.append(('4.8', 'до push нет шага image_recipe_check.py --dockerfile'))
    if not re.search(r'--label[ =]["\']?' + re.escape(LABEL) + '=', head):
        fails.append(('4.8', f'образ не получает метку --label {LABEL}=<печать>'))
    return fails


def check_workflow(text: str, max_gib: float = 33) -> list:
    code = _yaml_code(text)
    head, fails = _before_push(code), check_wiring_text(text)
    if not re.search(r'docker\s+run\b[^\n]*--network[ =]none\b', head):
        fails.append(('4.2', 'до push нет проверки docker run --network none (воркер должен грузиться без сети)'))
    if not re.search(r'image_recipe_check\.py[^\n]*--history', head):
        fails.append(('4.3', 'до push нет проверки слоёв image_recipe_check.py --history'))
    if not re.search(r'>\s*%d\b|max_compressed_gib' % max_gib, code):
        fails.append(('4.6', f'нет гейта сжатого размера ≤ {max_gib:g} ГиБ'))
    return fails


ODIN_FAJL = re.compile(r'\bODIN_FAJL=\S+')


def check_layer_sizes(history: str, max_gib: float = 5.2, max_file_gib: float | None = None) -> list:
    """4.3: слой весов ≤ max_layer_gib. Исключение (otvet-308 §1): один неделимый файл — своим слоем с пометкой `ODIN_FAJL=<имя>` в шаге и не больше
    predely.max_file_gib. Без пометки или больше max_file_gib — отказ."""
    rows = [x.split('\t', 1) for x in history.splitlines() if '\t' in x]
    if not rows:
        return [('4.3', 'пустая история образа — слои не проверить')]
    fails = []
    for size, by in rows:
        heavy = network_downloads(by) or FETCH_SCRIPT.search(by) or WEIGHT_URL.search(by) or re.search(r'hf_hub_download|snapshot_download', by) or ODIN_FAJL.search(by)
        gib = round(int(size) / 2 ** 30, 1)                         # точность самого рецепта (один знак): файл 5,201 ГиБ не делится
        if not heavy or gib <= max_gib:
            continue
        if ODIN_FAJL.search(by) and max_file_gib is not None and gib <= max_file_gib:
            continue                                               # один файл своим слоем, помечен — годен
        if ODIN_FAJL.search(by):
            fails.append(('4.3', f'слой одного файла {int(size) / 2 ** 30:.1f} ГиБ больше {max_file_gib if max_file_gib is not None else max_gib:g} (predely.max_file_gib): {by[:80]}'))
        else:
            fails.append(('4.3', f'слой весов {int(size) / 2 ** 30:.1f} ГиБ больше {max_gib:g} (один файл больше — своим слоем с пометкой ODIN_FAJL=<имя>): {by[:80]}'))
    return fails


def check_wiring(root: str) -> list:
    fails = []
    for path in sorted(glob.glob(os.path.join(root, '.github', 'workflows', 'build-*.yml'))):
        with open(path, encoding='utf-8') as fh:
            fails += [(i, f'{os.path.basename(path)}: {why}') for i, why in check_wiring_text(fh.read())]
    return fails


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--recipe', default=RECIPE)
    ap.add_argument('--dockerfile')
    ap.add_argument('--workflow')
    ap.add_argument('--history')
    ap.add_argument('--print-seal', action='store_true')
    ap.add_argument('--wiring', action='store_true')
    ap.add_argument('--root', default=ROOT)
    a = ap.parse_args(argv)
    try:
        recipe = load_recipe(a.recipe)
    except (OSError, ValueError) as exc:
        print(f'FAIL рецепт: {exc}')
        return 1
    if a.print_seal:
        print(recipe['_seal'])
        return 0
    limits = recipe['predely']
    fails = []
    if a.wiring:
        fails += check_wiring(a.root)
    if a.dockerfile:
        fails += check_dockerfile(a.dockerfile)
    if a.workflow:
        with open(a.workflow, encoding='utf-8') as fh:
            fails += check_workflow(fh.read(), limits['max_compressed_gib'])
    if a.history:
        with open(a.history, encoding='utf-8', errors='replace') as fh:
            fails += check_layer_sizes(fh.read(), limits['max_layer_gib'], limits.get('max_file_gib'))
    if not (a.wiring or a.dockerfile or a.workflow or a.history):
        ap.error('нужен --dockerfile, --workflow, --history, --wiring или --print-seal')
    for point, why in fails:
        print(f'FAIL {point}: {why}')
    print(f'рецепт образа (печать {recipe["_seal"][:12]}, {recipe["_sovetnik"]}): ' + (f'нарушений {len(fails)} — образ не публикуется' if fails else 'пройден'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
