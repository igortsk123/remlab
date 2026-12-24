"""Страж: проверки по шаблону `^…$` — только `fullmatch` (директор 24.12, дыра ворот).

`re.match(r"^[0-9a-f]{40}$", "a" * 40 + "\\n")` — совпадение: `$` пропускает перевод строки в конце, и значение «40 hex + \\n»
проходило проверку ворот и шло дальше (в окружение deploy-remote.sh, в команды). Здесь — разбор кода ворот, стенда, воркеров Salad и проверок
реестра: у шаблона с `$` в конце нельзя звать `.match(`/`.search(`, и `re.match/re.search` с таким шаблоном строкой — тоже.
Запуск: `python -m pytest tools/ops/tests/test_shablony_celikom.py -q -p no:cacheprovider`."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PAPKI = ("infra/vorota", "infra/test-env")
PAPKI_VGLUB = ("tools/scout/salad",)   # воркеры Salad и драйвер (r8 ❓8): job_id, code_sha, digest образа — то же «целиком»
FAJLY = ("tools/ops/rule_registry_audit.py", "tools/ops/trial_stub.py")   # проверки rule_id/run_id реестра, номер задания заглушки


def fajly():
    out = [p for d in PAPKI for p in sorted((ROOT / d).glob("*.py"))]
    out += [p for d in PAPKI_VGLUB for p in sorted((ROOT / d).rglob("*.py"))]
    return out + [ROOT / f for f in FAJLY]


def _shablon(node) -> str | None:
    """re.compile("…") → строка шаблона."""
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "compile"
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "re" and node.args
            and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
        return node.args[0].value
    return None


def s_dollarom(p: str) -> bool:
    """Проверка целиком: ^…$ (вытаскивание куска поиском — без ^ — не проверка, его не трогаем)."""
    return p.startswith("^") and p.endswith("$") and not p.endswith("\\$")


def imena_shablonov(derevya) -> set:
    im = set()
    for t in derevya:
        for n in ast.walk(t):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                p = _shablon(n.value)
                if p is not None and s_dollarom(p):
                    im.add(n.targets[0].id)
    return im


def narusheniya(kod: dict) -> list:
    """kod: {путь: исходник} → ['путь:строка: что']."""
    derevya = {f: ast.parse(s) for f, s in kod.items()}
    im = imena_shablonov(derevya.values())
    out = []
    for f, t in derevya.items():
        for n in ast.walk(t):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("match", "search")):
                continue
            v = n.func.value
            imya = v.id if isinstance(v, ast.Name) else v.attr if isinstance(v, ast.Attribute) else None
            if imya in im:
                out.append(f"{f}:{n.lineno}: {imya}.{n.func.attr}(")
            elif (imya == "re" and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)
                  and s_dollarom(n.args[0].value)):
                out.append(f"{f}:{n.lineno}: re.{n.func.attr}({n.args[0].value!r}")
    return out


def test_dollar_propuskaet_perevod_stroki():
    """Почему страж нужен: так ведёт себя `re`, а fullmatch — нет."""
    sha = re.compile(r"^[0-9a-f]{40}$")
    assert sha.match("a" * 40 + "\n") and not sha.fullmatch("a" * 40 + "\n") and sha.fullmatch("a" * 40)


def test_v_vorotah_i_stende_tolko_fullmatch():
    f = fajly()
    assert len(f) >= 100 and all(p.exists() for p in f), len(f)
    nar = narusheniya({str(p.relative_to(ROOT)): p.read_text(encoding="utf-8") for p in f})
    assert nar == [], "шаблон ^…$ проверяется .match/.search — пропустит «…\\n»; нужен fullmatch:\n" + "\n".join(nar)


def test_shablony_vorot_najdeny():
    """Страж смотрит на настоящие шаблоны (а не молчит, ничего не найдя)."""
    im = imena_shablonov(ast.parse(p.read_text(encoding="utf-8")) for p in fajly())
    assert {"SHA_RE", "DIGEST_RE", "SHA256_RE", "NONCE_RE", "ID_RE", "TRY_ID_RE", "RUN_ID_RE", "IMYA_RE", "FLAG_RE", "JOB_RE", "CAST_RE"} <= im, im


@pytest.mark.parametrize("kod,plohoj", [
    ('import re\nX_RE = re.compile(r"^[0-9a-f]{40}$")\ndef f(s):\n    return X_RE.match(s)\n', True),
    ('import re\nimport z as Z\ndef f(s):\n    return Z.SHA_RE.search(s)\nSHA_RE = re.compile(r"^a$")\n', True),
    ('import re\ndef f(s):\n    return re.match(r"^[0-9a-f]{64}$", s)\n', True),
    ('import re\nX_RE = re.compile(r"^[0-9a-f]{40}$")\ndef f(s):\n    return X_RE.fullmatch(s)\n', False),
    ('import re\nX_RE = re.compile(r"^T-\\d+")\ndef f(s):\n    return X_RE.match(s)\n', False),      # префикс без $ — не проверка целиком
    ('import re\nX_RE = re.compile(r"^a\\$")\ndef f(s):\n    return X_RE.match(s)\n', False),         # «\\$» — знак доллара, не конец
    ('import re\nX_RE = re.compile(r"/([a-z]{16,})\\.png$")\ndef f(s):\n    return X_RE.search(s)\n', False),  # кусок из адреса — не проверка целиком
])
def test_strazh_lovit_i_molchit(kod, plohoj):
    assert bool(narusheniya({"x.py": kod})) is plohoj
