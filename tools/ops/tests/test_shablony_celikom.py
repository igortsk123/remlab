"""Страж: проверки по шаблону `^…$` — только `fullmatch` (директор 24.12, дыра ворот).

`re.match(r"^[0-9a-f]{40}$", "a" * 40 + "\\n")` — совпадение: `$` пропускает перевод строки в конце, и значение «40 hex + \\n»
проходило проверку ворот и шло дальше (в окружение deploy-remote.sh, в команды). Здесь — разбор кода ворот, стенда, воркеров Salad и проверок
реестра: у шаблона с `$` в конце (с `^` или без) нельзя звать `.match(`/`.search(`, и `re.match/re.search` с таким шаблоном —
строкой, константой-строкой (`re.match(IMAGE_RE, …)`, `re.match(KD.X, …)`) или `re.compile(КОНСТАНТА)` — тоже (приёмка р8 24.12:
страж требовал `^` и не видел шаблонов в константах — пропустил recreate_group, trellis_trial). Нужно: `fullmatch`, а кусок из конца
строки поиском — `\\Z` вместо `$`.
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


def _imya(node) -> str | None:
    """X или Z.X → «X» (константа своего или чужого модуля: `KD.DIGEST_RE`)."""
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None


def _stroka(node, konst: dict) -> list:
    """Аргумент-шаблон → строки, которыми он может быть: литерал или имя константы-строки (все её присваивания)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    return konst.get(_imya(node), [])


def _re_compile(node) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "compile"
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "re" and bool(node.args))


def s_dollarom(p: str) -> bool:
    """`$` в конце — пропустит «…\\n» и у `.match`, и у `.search`, с `^` и без (р8 24.12: `[0-9a-f]{40}$` + `.match` — та же дыра)."""
    return isinstance(p, str) and p.endswith("$") and not p.endswith("\\$")


def _prisvoeniya(derevya):
    for t in derevya:
        for n in ast.walk(t):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                yield n.targets[0].id, n.value


def shablony(derevya) -> tuple[dict, dict]:
    """→ (константы-строки, скомпилированные): имя → [строки шаблона]. re.compile(КОНСТАНТА) — по значению константы."""
    derevya = list(derevya)
    konst: dict = {}
    for im, v in _prisvoeniya(derevya):
        if isinstance(v, ast.Constant) and isinstance(v.value, str):
            konst.setdefault(im, []).append(v.value)
    komp: dict = {}
    for im, v in _prisvoeniya(derevya):
        if _re_compile(v):
            komp.setdefault(im, []).extend(_stroka(v.args[0], konst))
    return konst, komp


def imena_shablonov(derevya) -> set:
    konst, komp = shablony(derevya)
    return {im for d in (konst, komp) for im, ps in d.items() if any(s_dollarom(p) for p in ps)}


def narusheniya(kod: dict) -> list:
    """kod: {путь: исходник} → ['путь:строка: что']."""
    derevya = {f: ast.parse(s) for f, s in kod.items()}
    konst, komp = shablony(derevya.values())
    out = []
    for f, t in derevya.items():
        for n in ast.walk(t):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("match", "search")):
                continue
            imya = _imya(n.func.value)
            if imya == "re" and isinstance(n.func.value, ast.Name):
                if n.args and any(s_dollarom(p) for p in _stroka(n.args[0], konst)):
                    out.append(f"{f}:{n.lineno}: re.{n.func.attr}({ast.unparse(n.args[0])[:60]}")
            elif any(s_dollarom(p) for p in komp.get(imya, [])):
                out.append(f"{f}:{n.lineno}: {imya}.{n.func.attr}(")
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
    assert {"SHA_RE", "DIGEST_RE", "SHA256_RE", "NONCE_RE", "ID_RE", "TRY_ID_RE", "RUN_ID_RE", "IMYA_RE", "FLAG_RE", "JOB_RE", "CAST_RE",
            "IMAGE_RE", "ENV_KEY_RE"} <= im, im   # IMAGE_RE/ENV_KEY_RE — константы-строки (recreate_group)


@pytest.mark.parametrize("kod,plohoj", [
    ('import re\nX_RE = re.compile(r"^[0-9a-f]{40}$")\ndef f(s):\n    return X_RE.match(s)\n', True),
    ('import re\nimport z as Z\ndef f(s):\n    return Z.SHA_RE.search(s)\nSHA_RE = re.compile(r"^a$")\n', True),
    ('import re\ndef f(s):\n    return re.match(r"^[0-9a-f]{64}$", s)\n', True),
    ('import re\nX_RE = re.compile(r"^[0-9a-f]{40}$")\ndef f(s):\n    return X_RE.fullmatch(s)\n', False),
    ('import re\nX_RE = re.compile(r"^T-\\d+")\ndef f(s):\n    return X_RE.match(s)\n', False),      # префикс без $ — не проверка целиком
    ('import re\nX_RE = re.compile(r"^a\\$")\ndef f(s):\n    return X_RE.match(s)\n', False),         # «\\$» — знак доллара, не конец
    ('import re\nX_RE = re.compile(r"/([a-z]{16,})\\.png$")\ndef f(s):\n    return X_RE.search(s)\n', True),   # $ и у поиска пропускает «…\\n»
    ('import re\nX_RE = re.compile(r"/([a-z]{16,})\\.png\\Z")\ndef f(s):\n    return X_RE.search(s)\n', False),  # \\Z — без «\\n»
    ('import re\nX_RE = re.compile(r"[0-9a-f]{40}$")\ndef f(s):\n    return X_RE.match(s)\n', True),   # р8 24.12: без ^ — та же дыра
    ('import re\nX = r"^[A-Z_]+$"\ndef f(s):\n    return re.match(X, s)\n', True),             # шаблон константой-строкой
    ('import re\nimport k as KD\ndef f(s):\n    return re.search(KD.X, s)\nX = "^a$"\n', True),  # константа чужого модуля
    ('import re\nX = r"^a$"\nY = re.compile(X)\ndef f(s):\n    return Y.match(s)\n', True),      # re.compile(КОНСТАНТА)
    ('import re\nX = r"^a$"\ndef f(s):\n    return re.fullmatch(X, s)\n', False),
    ('import re\ndef f(s):\n    return re.search(r"@sha256:[0-9a-f]{64}$", s)\n', True),     # trellis_trial:634 до правки
])
def test_strazh_lovit_i_molchit(kod, plohoj):
    assert bool(narusheniya({"x.py": kod})) is plohoj
