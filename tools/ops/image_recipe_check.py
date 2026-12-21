#!/usr/bin/env python3
"""ЛИНТЕР РЕЦЕПТА ОБРАЗА SALAD (T-20261212-14, владелец TG 5152/5157; ответ советника 299). Рецепт — tools/scout/rules/salad-image-recipe.json.

    python3 tools/ops/image_recipe_check.py --dockerfile D [--workflow W]   # до сборки: нарушение → код 1, образ не публикуется
    python3 tools/ops/image_recipe_check.py --history history.tsv           # после сборки, до push: слои весов ≤ predely.max_layer_gib
    python3 tools/ops/image_recipe_check.py --print-seal                    # печать рецепта → docker build --label remlab.recipe=<печать>
    python3 tools/ops/image_recipe_check.py --wiring                        # CI: каждый .github/workflows/build-*.yml зовёт линтер до push и ставит метку

history.tsv: `docker history --no-trunc --human=false --format '{{.Size}}\\t{{.CreatedBy}}' <образ>`.
Это статическая проверка текста, не доказательство: что воркер грузится без сети, доказывает только `docker run --network none` в самой сборке.
Только стандартная библиотека — идёт шагом сборки на голом раннере.

СЕТЬ НА НОДЕ (Z103/1, владелец TG 3914 «сделай чтоб больше никогда не нарушал»; к6 21.12 собран с весами UltraTex «на ноде по PIXTEX_K6_FETCH=1»):
  • Dockerfile целиком, с комментариями: флаг докачки `*_FETCH` или слова «исключение из Р2» — отказ (`check_node_fetch`);
  • код, который образ копирует в финальную стадию (`.py`, `.sh`), и скрипты CMD/ENTRYPOINT: curl/wget, pip/apt install, git clone, urlopen/urlretrieve
    наружу, флаг `*_FETCH`, снятие HF_HUB_OFFLINE (pop, del, ≠ '1'), `local_files_only=False` — отказ. hf_hub_download/snapshot_download без этого —
    чтение кэша образа: HF_HUB_OFFLINE=1 обязателен (4.2) и снять его коду нельзя;
  • шаг 4.2 сборки (`check_workflow`): `docker run --network none` обязан звать `*_image_check.py`/`load()`, скрипт проверки лежит рядом с Dockerfile
    и не подменяет скачивание, не кладёт пустышки вместо весов, не трогает `*_FETCH`/HF_HUB_OFFLINE; результат не глушится (`|| true`, continue-on-error).
  Исключение — ТОЛЬКО записью в запечатанном рецепте (правит советник, `recipe_seal.py`): ключ `isklyucheniya_seti` — список
  {"flag": "<ИМЯ_FETCH>"} или {"fajl": "<имя файла>", "soderzhit": "<кусок строки>"}, у каждой записи обязательны "pochemu" и "sovetnik". Запись в
  Dockerfile, брифе или коде воркера исключением не считается. Те же флаги отказывают драйверы (`kit_driver.fetch_refusal`).
"""
import argparse
import ast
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
FETCH_FLAG = re.compile(r'\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_FETCH)\b')
R2_EXCEPTION = re.compile(r'исключени\w*\s+(?:из|к|для)\s+(?:правила\s+|пункта\s+)?[РP]\s?2\b|exception\s+(?:to|from)\s+[РP]2\b', re.I)
NET_CMD = re.compile(r'(?:^|[;&|(]\s*|\bbash\s+-c\s+["\']?)(?:sudo\s+)?(?:curl|wget|pip3?\s+install|python3?\s+-m\s+pip\s+install|git\s+clone'
                     r'|apt(?:-get)?\s+(?:-\S+\s+)*install|huggingface-cli\s+download|hf\s+download)\b')
OFFLINE_OFF_SH = re.compile(r'\bHF_HUB_OFFLINE=(?!1\b)|\bunset\s+[^\n;]*\bHF_HUB_OFFLINE\b')
CHEAT_WORDS = re.compile(r'пустышк|dummy|placeholder', re.I)
LOCAL_URL = re.compile(r'^https?://(?:127\.0\.0\.1|localhost|0\.0\.0\.0)\b')
URL_CALLS = {'urlopen', 'urlretrieve', 'Request', 'get', 'post', 'download_url_to_file', 'load_state_dict_from_url'}


def load_recipe(path: str) -> dict:
    """Рецепт с целой печатью; иначе ValueError."""
    with open(path, encoding='utf-8') as fh:
        text = fh.read()
    if SEAL.verify_text(text) is not True:
        raise ValueError(f'печать рецепта сломана или отсутствует: {path} (правит только советник: tools/ops/recipe_seal.py)')
    return json.loads(text)


def net_exceptions(recipe: dict | None) -> list:
    """Исключения «сеть на ноде» из запечатанного рецепта: только записи с причиной и советником."""
    rows = (recipe or {}).get('isklyucheniya_seti') or []
    return [x for x in rows if isinstance(x, dict) and x.get('pochemu') and x.get('sovetnik') and (x.get('flag') or (x.get('fajl') and x.get('soderzhit')))]


def _default_exceptions() -> list:
    try:
        return net_exceptions(load_recipe(RECIPE))
    except (OSError, ValueError):
        return []


def _allowed(hit: tuple, exceptions: list) -> bool:
    """hit = (файл, строка, текст строки, флаг или '')."""
    fajl, _n, line, flag = hit
    for x in exceptions:
        if flag and x.get('flag') == flag:
            return True
        if x.get('fajl') and x.get('fajl') == os.path.basename(fajl) and x.get('soderzhit') and x['soderzhit'] in line:
            return True
    return False


# ---------------------------------------------------------------- сеть на ноде: разбор кода
def _str_const(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return ''.join(v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else '{}' for v in node.values)
    return None


def _docstrings(tree) -> set:
    out = set()
    for node in ast.walk(tree):
        for st in getattr(node, 'body', []) if isinstance(getattr(node, 'body', None), list) else []:
            if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant) and isinstance(st.value.value, str):
                out.add(id(st.value))
    return out


def _call_name(func) -> str:
    return func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else '')


def _key_is_offline(node) -> bool:
    return _str_const(node) == 'HF_HUB_OFFLINE'


def _not_one(node) -> bool:
    return _str_const(node) != '1'


def py_net_hits(text: str, fajl: str = '') -> list:
    """[(файл, строка, текст строки, флаг|'', что)] — места, где код ходит в сеть мимо HF_HUB_OFFLINE или включает/знает флаг докачки."""
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [(fajl, exc.lineno or 0, '', '', f'код не разбирается ({exc.msg}) — сеть не проверить')]
    lines, docs, out, seen = text.splitlines(), _docstrings(tree), [], set()

    def hit(node, what, flag=''):
        n = getattr(node, 'lineno', 0)
        if (n, flag) in seen:                                   # одна строка — одна находка (список и его строка — одно место)
            return
        seen.add((n, flag))
        out.append((fajl, n, lines[n - 1].strip() if 0 < n <= len(lines) else '', flag, what))

    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)):
            words = [s for s in (_str_const(e) for e in node.elts) if s is not None]
            joined = ' '.join(w.strip() for w in words)
            if words and (words[0].strip() in ('curl', 'wget') or re.search(r'(?:^|\s)pip3?\s+install\b|(?:^|\s)git\s+clone\b|(?:^|\s)apt(?:-get)?\s+install\b', joined)):
                hit(node, f'команда сети на ноде «{joined[:60]}»')
        elif isinstance(node, (ast.Constant, ast.JoinedStr)) and id(node) not in docs:
            s = _str_const(node)
            if s is None:
                continue
            m = FETCH_FLAG.search(s)
            if m:
                hit(node, f'флаг докачки {m.group(1)}', m.group(1))
            elif NET_CMD.search(s) and re.search(r'\s-{1,2}\w|[;|&]|://', s):         # команда с ключами/цепочкой/адресом; подпись шага («pip install requirements») — не команда
                hit(node, f'команда сети на ноде «{s.strip()[:60]}»')
        elif isinstance(node, ast.Call):
            name = _call_name(node.func)
            if name in ('snapshot_download', 'hf_hub_download') and any(k.arg == 'local_files_only' and isinstance(k.value, ast.Constant) and k.value.value is False for k in node.keywords):
                hit(node, f'{name}(local_files_only=False) — мимо HF_HUB_OFFLINE')
            if name in URL_CALLS and node.args:
                u = _str_const(node.args[0])
                if u and re.match(r'https?://', u) and not LOCAL_URL.match(u):
                    hit(node, f'{name}({u[:60]}) — скачивание наружу')
            if name == 'pop' and node.args and _key_is_offline(node.args[0]):
                hit(node, 'снят HF_HUB_OFFLINE')
            if any(k.arg == 'HF_HUB_OFFLINE' and _not_one(k.value) for k in node.keywords):
                hit(node, 'HF_HUB_OFFLINE ≠ 1')
        elif isinstance(node, ast.Dict):
            if any(k is not None and _key_is_offline(k) and _not_one(v) for k, v in zip(node.keys, node.values)):
                hit(node, 'HF_HUB_OFFLINE ≠ 1')
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Subscript) and _key_is_offline(t.slice) and _not_one(node.value):
                    hit(node, 'HF_HUB_OFFLINE ≠ 1')
        elif isinstance(node, ast.Delete):
            if any(isinstance(t, ast.Subscript) and _key_is_offline(t.slice) for t in node.targets):
                hit(node, 'снят HF_HUB_OFFLINE')
    return out


def sh_net_hits(text: str, fajl: str = '') -> list:
    out = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        m = FETCH_FLAG.search(line)
        if m:
            out.append((fajl, n, line, m.group(1), f'флаг докачки {m.group(1)}'))
        elif NET_CMD.search(line) or re.search(r'\b(?:curl|wget)\b', line):
            out.append((fajl, n, line, '', f'команда сети на ноде «{line[:60]}»'))
        elif OFFLINE_OFF_SH.search(line):
            out.append((fajl, n, line, '', 'HF_HUB_OFFLINE ≠ 1'))
    return out


def code_net_hits(path: str) -> list:
    try:
        with open(path, encoding='utf-8') as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError):
        return []
    if path.endswith('.py'):
        return py_net_hits(text, path)
    if path.endswith('.sh'):
        return sh_net_hits(text, path)
    return []


def _copied_code(instrs: list, where: str) -> list:
    """Файлы .py/.sh, которые финальная стадия копирует из контекста (папка — её .py/.sh), и .sh из CMD/ENTRYPOINT."""
    found = []
    for op, a in final_stage(instrs):
        if op in ('COPY', 'ADD') and '--from=' not in a:
            tokens = [t.strip('[]",') for t in a.split() if not t.startswith('--')]
            for src in tokens[:-1]:
                if re.match(r'https?://', src) or '<<' in src:
                    continue
                for p in sorted(glob.glob(os.path.join(where, src))) or [os.path.join(where, os.path.basename(src))]:
                    if os.path.isdir(p):
                        found += sorted(x for x in glob.glob(os.path.join(p, '**', '*'), recursive=True) if x.endswith(('.py', '.sh')))
                    elif p.endswith(('.py', '.sh')) and os.path.isfile(p):
                        found.append(p)
        elif op in ('CMD', 'ENTRYPOINT'):
            found += [p for p in (os.path.join(where, os.path.basename(sh)) for sh in re.findall(r'[\w./-]+\.sh\b', a)) if os.path.isfile(p)]
    return list(dict.fromkeys(found))


def check_node_fetch(text: str, instrs: list, where: str, exceptions: list) -> list:
    """Р2: на ноде ничего не качается. Dockerfile — целиком с комментариями; код образа — по разбору."""
    fails = []
    for n, raw in enumerate(text.splitlines(), 1):
        if R2_EXCEPTION.search(raw):
            fails.append(('Р2', f'Dockerfile строка {n}: «исключение из Р2» — исключение только записью советника в запечатанном рецепте (isklyucheniya_seti), не в Dockerfile/брифе'))
        for flag in FETCH_FLAG.findall(raw):
            if not _allowed(('Dockerfile', n, raw, flag), exceptions):
                fails.append(('Р2', f'Dockerfile строка {n}: флаг докачки {flag} — веса и код только в образе, нода в сеть не ходит'))
    for path in _copied_code(instrs, where):
        for h in code_net_hits(path):
            if not _allowed(h[:4], exceptions):
                fails.append(('Р2', f'{os.path.basename(h[0])}:{h[1]}: {h[4]} (образ копирует этот код на ноду)'))
    return list(dict.fromkeys(fails))


def check_image_script(text: str, name: str = 'проверка') -> list:
    """4.2: скрипт `docker run --network none` грузит ВСЕ веса режима сам, без подмен."""
    fails = []
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [('4.2', f'{name}: не разбирается ({exc.msg})')]
    for node in ast.walk(tree):
        targets = node.targets if isinstance(node, ast.Assign) else ([node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else [])
        for t in targets:
            nm = t.attr if isinstance(t, ast.Attribute) else (t.id if isinstance(t, ast.Name) else '')
            if isinstance(t, ast.Attribute) and 'download' in nm.lower():
                fails.append(('4.2', f'{name}:{node.lineno}: подмена скачивания ({nm} = …) — проверка обязана грузить настоящие веса образа'))
    for h in py_net_hits(text, name):
        if h[3] or 'HF_HUB_OFFLINE' in h[4]:
            fails.append(('4.2', f'{name}:{h[1]}: {h[4]} — проверка без сети не трогает флаги докачки и HF_HUB_OFFLINE'))
    for n, raw in enumerate(text.splitlines(), 1):
        if CHEAT_WORDS.search(raw):
            fails.append(('4.2', f'{name}:{n}: пустышки вместо весов — проверка обязана загрузить все веса графа/режима'))
            break
    return list(dict.fromkeys(fails))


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


def check_dockerfile(path: str, exceptions: list | None = None) -> list:
    """`exceptions` — исключения сети из рецепта (None — из действующего запечатанного рецепта)."""
    with open(path, encoding='utf-8') as fh:
        text = fh.read()
    instrs = parse_dockerfile(text)
    where = os.path.dirname(os.path.abspath(path))
    if not any(op == 'FROM' for op, _ in instrs):
        return [('4.5', 'в файле нет FROM — это не Dockerfile')]
    fails = [f for check in DOCKERFILE_CHECKS for f in check(instrs, where)]
    return fails + check_node_fetch(text, instrs, where, _default_exceptions() if exceptions is None else exceptions)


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


NET_NONE_RUN = re.compile(r'docker\s+run\b[^\n]*--network[ =]none\b[^\n]*')
LOAD_CHECK = re.compile(r'([\w./$-]*_image_check\.py)\b|\.load\(|(?:fetch\w*weights|weights\w*fetch)\w*\.py\b[^\n]*--check')
WEIGHTS_WORDS = re.compile(r'\bвеса(?:ми)?\b|weights|\.safetensors|\.ckpt\b|\.pth\b|\.gguf\b|hf_hub_download|snapshot_download', re.I)


def dockerfile_has_weights(text: str) -> bool:
    """Образ с весами: Dockerfile качает веса или говорит о них (с комментариями). Без весов (код, библиотеки) — load() весов не требуется, Р2 — как у всех."""
    return bool(WEIGHTS_WORDS.search(text)) or any(op == 'RUN' and is_weight_run(a) for op, a in parse_dockerfile(text))


def check_offline_step(head: str, code: str, where: str | None, has_weights: bool = True) -> list:
    """4.2: проверка без сети грузит ВСЕ веса режима и роняет сборку. `where` — папка Dockerfile (там лежит скрипт проверки)."""
    runs, fails = NET_NONE_RUN.findall(head), []
    if not runs:
        return [('4.2', 'до push нет проверки docker run --network none (воркер должен грузиться без сети)')]
    loads = [r for r in runs if LOAD_CHECK.search(r)]
    if not loads and has_weights:
        fails.append(('4.2', 'docker run --network none не грузит веса режима: нужен *_image_check.py (load() воркера со ВСЕМИ весами графа), не только import'))
    for r in runs:
        if re.search(r'(?:-e|--env)[ =]["\']?HF_HUB_OFFLINE=(?!1\b)', r):
            fails.append(('4.2', 'docker run --network none снимает HF_HUB_OFFLINE'))
        for flag in FETCH_FLAG.findall(r):
            fails.append(('4.2', f'docker run --network none с флагом докачки {flag}'))
        if re.search(r'\|\|\s*(?:true|:)(?:\s|$)', r):
            fails.append(('4.2', 'результат проверки без сети заглушён (|| true) — не загрузилось → сборка обязана быть красной'))
    if re.search(r'continue-on-error:\s*true\b', code):
        fails.append(('4.2', 'continue-on-error: true — провал проверки без сети не остановит сборку'))
    if where:
        for r in loads:
            m = LOAD_CHECK.search(r)
            if not m.group(1):
                continue
            name = os.path.basename(m.group(1))
            body = _read_near(where, name)
            if body is None:
                fails.append(('4.2', f'скрипт проверки {name} не найден рядом с Dockerfile — не проверить, что он грузит все веса'))
            else:
                fails += check_image_script(body, name)
    return list(dict.fromkeys(fails))


def check_workflow(text: str, max_gib: float = 33, where: str | None = None, has_weights: bool = True) -> list:
    code = _yaml_code(text)
    head, fails = _before_push(code), check_wiring_text(text)
    fails += check_offline_step(head, code, where, has_weights)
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
        fails += check_dockerfile(a.dockerfile, net_exceptions(recipe))
    if a.workflow:
        where, weights = None, True
        if a.dockerfile:
            where = os.path.dirname(os.path.abspath(a.dockerfile))
            with open(a.dockerfile, encoding='utf-8') as fh:
                weights = dockerfile_has_weights(fh.read())
        with open(a.workflow, encoding='utf-8') as fh:
            fails += check_workflow(fh.read(), limits['max_compressed_gib'], where, weights)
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
