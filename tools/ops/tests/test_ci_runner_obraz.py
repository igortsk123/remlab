"""Z117: образ своего раннера (`infra/ci-runner/`) и границы его использования — сторож на трёх вещах.
  (а) репозиторий ОТКРЫТЫЙ: свои раннеры берут только job по push в main и workflow_dispatch; pull_request / pull_request_target / форки — никогда
      (иначе чужой запрос на слияние запустил бы чужой код на нашей машине). Проверка по .github/workflows/*.yml;
  (б) в скриптах образа нет значений токенов и JIT-настройки — только имена переменных; файла с ключом (`github-runners.token`) они не читают;
  (в) список пакетов и инструментов скрипта `ustanovka.sh` покрывает инвентарь job (`obraz-inventar.txt`, снимок ci.yml от 22.12) и то,
      что ci.yml использует сейчас (версии Python/Node, образ postgres для services:, psql/rsync/ionice в run:).
Без сети и Azure."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
PAPKA = ROOT / "infra" / "ci-runner"
WF = ROOT / ".github" / "workflows"
BEZOPASNYE_SOBYTIYA = {"push", "workflow_dispatch"}          # на них свой раннер разрешён
RAZRESHENNYE_VETKI = {"main", "test"}                      # Z172-n5: ветки origin, куда пишут только участники с правом записи (форки в них не пушат); без масок `**`/`*`
RAZRESHENNYE_METKI = {"self-hosted", "linux", "x64", "azure-spot", "azure-regular"}
# Z172-n3 (план Astra, шаг 7): к main добавляется ветка `test` — «принято технически», в неё, как и в main, пушит только владелец репозитория/очередь директора (защита веток — у директора);
# любые другие ветки, шаблоны (`*`, `feature/**`) и порядок/состав иначе — по-прежнему нарушение.
# выражение runs-on: contains(fromJSON('[...]'), github.event_name) && <свой раннер> || '<раннер GitHub>'
RX_STRAZH = re.compile(r"^\$\{\{\s*contains\(fromJSON\('(?P<spisok>\[[^']*\])'\),\s*github\.event_name\)\s*&&\s*(?P<svoj>.+?)\s*\|\|\s*'(?P<github>[A-Za-z0-9._-]+)'\s*\}\}$", re.S)


def _tekst(imya: str) -> str:
    return (PAPKA / imya).read_text(encoding="utf-8")


def _yaml(p: Path) -> dict:
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def _sobytiya(d: dict) -> dict:
    on = d.get("on", d.get(True))            # PyYAML читает ключ `on:` как True
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {x: None for x in on}
    return dict(on or {})


RX_GITHUB = re.compile(r"^(?:ubuntu|windows|macos)-[A-Za-z0-9._-]+$")     # метки раннеров GitHub: ubuntu-latest, ubuntu-24.04, ubuntu-24.04-arm …


def _raner_github(runs_on) -> bool:
    """Литерал раннера GitHub — строка или список только из таких меток. БЕЛЫЙ список (приёмка r6): раннер выбирается по меткам, слово
    «self-hosted» не обязательно — `azure-spot`, `[linux, x64]`, выражение с matrix/inputs/vars, словарь group/labels тоже уйдут на нашу машину."""
    if isinstance(runs_on, str):
        return bool(RX_GITHUB.match(runs_on.strip()))
    return isinstance(runs_on, list) and bool(runs_on) and all(isinstance(x, str) and RX_GITHUB.match(x.strip()) for x in runs_on)


def _mozhet_byt_svoim(runs_on) -> bool:
    """Всё, что не литерал раннера GitHub, считаем возможным своим раннером."""
    return not _raner_github(runs_on)


# ───────────────────────── (а) свои раннеры — не для pull_request ─────────────────────────

def _proverit_runs_on(runs_on, sobytiya: set, push_vetki=None) -> str | None:
    """None — можно; иначе причина. runs_on — значение из yaml; push_vetki — `on.push.branches` этого workflow (None — не задано)."""
    if not _mozhet_byt_svoim(runs_on):
        return None
    if "push" in sobytiya and not (isinstance(push_vetki, list) and push_vetki and set(push_vetki) <= RAZRESHENNYE_VETKI):
        return f"свой раннер возможен на push вне main/test (`push.branches` = {push_vetki!r}, нужно подмножество {sorted(RAZRESHENNYE_VETKI)}, без масок)"
    if not (sobytiya - BEZOPASNYE_SOBYTIYA):
        return None                              # только push в main и/или workflow_dispatch — условие по событию не нужно
    if not isinstance(runs_on, str):
        return "свой раннер списком меток — без условия по событию"
    m = RX_STRAZH.match(runs_on.strip())
    if not m:
        return "нет условия `contains(fromJSON('[\"push\",\"workflow_dispatch\"]'), github.event_name) && … || '<раннер GitHub>'`"
    razresheno = set(json.loads(m.group("spisok")))
    lishnie = razresheno - BEZOPASNYE_SOBYTIYA
    if lishnie or not razresheno:
        return f"условие пускает свой раннер на события {sorted(lishnie) or '(пусто)'}, разрешены только {sorted(BEZOPASNYE_SOBYTIYA)}"
    if "self-hosted" in m.group("github") or "vars." in m.group("github"):
        return "запасное значение — не раннер GitHub"
    return None


def _narusheniya(imya: str, d: dict) -> list[str]:
    """Причины, по которым job этого workflow (разобранного из yaml) может уйти на свой раннер вне push в main / workflow_dispatch."""
    sob = _sobytiya(d)
    vetki = (sob.get("push") or {}).get("branches") if isinstance(sob.get("push"), dict) else None
    out = []
    for jn, j in (d.get("jobs") or {}).items():
        prichina = _proverit_runs_on(j.get("runs-on"), set(sob), vetki)
        if prichina:
            out.append(f"{imya}: job {jn}: {prichina}")
    return out


def test_a_svoi_ranery_tolko_push_i_dispatch():
    nashli = 0
    for p in sorted(WF.glob("*.yml")):
        d = _yaml(p)
        nashli += sum(1 for j in (d.get("jobs") or {}).values() if _mozhet_byt_svoim(j.get("runs-on")))
        assert not _narusheniya(p.name, d), _narusheniya(p.name, d)
    assert nashli >= 10, f"сторож ничего не нашёл ({nashli}) — поменялся вид runs-on? ci.yml: RUNNER_* в группах job"


GUARD = "${{ contains(fromJSON('[\"push\",\"workflow_dispatch\"]'), github.event_name) && fromJSON(vars.RUNNER_OPS || '\"ubuntu-latest\"') || 'ubuntu-latest' }}"
ON_PR = {"pull_request": None}
ON_PR_PUSH = {"pull_request": None, "push": {"branches": ["main"]}}


@pytest.mark.parametrize("on, runs_on", [
    (ON_PR, "azure-spot"),                                              # метка своего раннера БЕЗ слова self-hosted
    (ON_PR, ["linux", "x64"]),
    (ON_PR, ["self-hosted", "azure-spot"]),
    (ON_PR, "${{ matrix.os }}"),
    (ON_PR, "${{ github.event.inputs.runner }}"),
    (ON_PR, "${{ fromJSON(vars.RUNNER_OPS || '\"ubuntu-latest\"') }}"),
    (ON_PR, {"group": "azure"}),
    (ON_PR, ["ubuntu-latest", "azure-spot"]),                           # смесь: хоть одна метка не GitHub
    (ON_PR_PUSH, "azure-spot"),
    ({"push": None}, "azure-spot"),                                      # push на любые ветки
    ({"push": {"branches": ["main", "**"]}}, GUARD),
    ({"push": {"branches": ["main", "test*"]}}, "azure-spot"),                      # маска — нельзя (test-evil, test/чужая)
    ({"push": {"branches": ["main", "release"]}}, "azure-spot"),
    ({"push": {"branches": []}}, "azure-spot"),
    ({"push": {"branches-ignore": ["x"]}}, "azure-spot"),
    ({"workflow_run": {"workflows": ["CI gate"]}}, "azure-spot"),
    ({"schedule": [{"cron": "0 3 * * *"}]}, GUARD.replace("RUNNER_OPS", "RUNNER_X").replace('"push",', '"schedule",')),
])
def test_a_novyj_ili_chuzhoj_workflow_so_svoim_ranerom_krasnyj(on, runs_on):
    assert _narusheniya("zz-novyj.yml", {"on": on, "jobs": {"x": {"runs-on": runs_on}}}), (on, runs_on)


@pytest.mark.parametrize("on, runs_on", [
    (ON_PR, "ubuntu-latest"),
    (ON_PR, ["ubuntu-24.04"]),
    (ON_PR, "ubuntu-24.04-arm"),
    (ON_PR_PUSH, GUARD),
    (ON_PR_PUSH, "windows-latest"),
    ({"push": {"branches": ["main"]}, "workflow_dispatch": None}, "azure-spot"),     # только main и ручной запуск — свой раннер можно
    ({"push": {"branches": ["main", "test"]}}, "azure-spot"),                         # Z172-n5: main и test — свой раннер можно
    ({"push": {"branches": ["test"]}}, "azure-spot"),
    ({"workflow_dispatch": None}, ["self-hosted", "azure-spot"]),
])
def test_a_dopustimye_formy_ne_krasnye(on, runs_on):
    assert not _narusheniya("zz-novyj.yml", {"on": on, "jobs": {"x": {"runs-on": runs_on}}}), (on, runs_on)


def test_a_pull_request_target_i_forki_svoih_ranerov_ne_imeyut():
    """pull_request_target запускает код с секретами репозитория: свой раннер там не допускается вообще, даже под условием."""
    for p in sorted(WF.glob("*.yml")):
        d = _yaml(p)
        if "pull_request_target" in _sobytiya(d):
            for imya, j in (d.get("jobs") or {}).items():
                assert not _mozhet_byt_svoim(j.get("runs-on")), f"{p.name}: job {imya} на pull_request_target не может идти на свой раннер"


def test_a_ci_yml_push_tolko_main():
    sob = _sobytiya(_yaml(WF / "ci.yml"))
    assert sob["push"]["branches"] == ["main", "test"], "push вне main/test запустил бы job на своём раннере с чужой ветки (Z172-n5: test — ветка стенда)"


@pytest.mark.parametrize("vetki, ozhid", [
    (["main"], None), (["main", "test"], None), (["test"], None),
    (["main", "test", "x"], "вне main/test"), (["*"], "вне main/test"), (["**"], "вне main/test"),
    (["main", "feature/**"], "вне main/test"), (None, "вне main/test"),
])
def test_a_vetki_push_main_i_test_i_nichego_bolshe(vetki, ozhid):
    r = _proverit_runs_on("self-hosted", {"push"}, vetki)
    assert (r is None) if ozhid is None else (r is not None and ozhid in r), r


@pytest.mark.parametrize("vyrazhenie, ozhid", [
    ("${{ contains(fromJSON('[\"push\",\"workflow_dispatch\"]'), github.event_name) && fromJSON(vars.RUNNER_OPS || '\"ubuntu-latest\"') || 'ubuntu-latest' }}", None),
    ("${{ fromJSON(vars.RUNNER_OPS || '\"ubuntu-latest\"') }}", "нет условия"),
    ("${{ contains(fromJSON('[\"push\",\"pull_request\"]'), github.event_name) && fromJSON(vars.RUNNER_OPS || '\"ubuntu-latest\"') || 'ubuntu-latest' }}", "pull_request"),
    ("${{ contains(fromJSON('[\"push\"]'), github.event_name) && fromJSON(vars.RUNNER_OPS || '\"ubuntu-latest\"') || fromJSON(vars.X) }}", "нет условия"),
    ("${{ contains(fromJSON('[\"push\"]'), github.event_name) && fromJSON(vars.RUNNER_OPS || '\"ubuntu-latest\"') || 'self-hosted' }}", "запасное"),
    ("ubuntu-latest", None),
])
def test_a_razbor_vyrazheniya(vyrazhenie, ozhid):
    r = _proverit_runs_on(vyrazhenie, {"pull_request", "push"}, ["main"])
    assert (r is None) if ozhid is None else (r is not None and ozhid in r), r


def test_a_spisok_metok_bez_usloviya_otvergaetsya():
    assert _proverit_runs_on(["self-hosted", "azure-spot"], {"pull_request"}) is not None


# ───────────────────────── (б) в скриптах нет значений токенов ─────────────────────────

SKRIPTY = [p for p in sorted(PAPKA.iterdir()) if p.is_file() and p.suffix in {".sh", ".py", ".yaml", ".service"}]
RX_TOKEN = [
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "токен GitHub (ghp_/gho_/ghu_/ghs_/ghr_)"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "fine-grained токен GitHub"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{20,}"), "заголовок Bearer с литералом"),
    (re.compile(r"[A-Za-z0-9+/]{100,}={0,2}"), "длинная base64-строка (похоже на JIT-настройку)"),
    (re.compile(r"(?i)\b\w*(?:token|secret|password|passwd|jit\w*)\w*\s*=\s*[\"']?[A-Za-z0-9+/_.-]{16,}"), "присвоение секретоподобной переменной литералом"),
    (re.compile(r"--jitconfig\s+[\"']?[A-Za-z0-9+/=]{16,}"), "литерал после --jitconfig"),
]


def test_b_net_znachenij_tokenov_v_skriptah_obraza():
    assert len(SKRIPTY) >= 8, SKRIPTY
    for p in SKRIPTY:
        for i, st in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for rx, imya in RX_TOKEN:
                m = rx.search(st)
                assert not m, f"{p.name}:{i}: {imya} — токены и JIT-настройка в скрипт не кладутся (их передаёт контроллер в userData): {m.group(0)[:30]}…"


def test_b_skripty_ne_chitayut_fajl_klyucha_i_ne_pechatayut_jit():
    for p in SKRIPTY:
        t = p.read_text(encoding="utf-8")
        assert "github-runners.token" not in t and ".config/remlab-ci" not in t, f"{p.name}: файл ключа у владельца — в образ не попадает"
    r = _tekst("ci-runner.sh")
    assert 'rm -f "$JIT"' in r and "set -x" not in r, "JIT-файл удаляется после чтения; xtrace напечатал бы настройку в журнал"
    assert 'echo "$cfg"' not in r and 'echo "$tekst"' not in r and "cat \"$JIT\" >&2" not in r


@pytest.mark.parametrize("plohaya", ["TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123", "x=\"" + "A" * 120 + "\"", "curl -H 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz'",
                                      "RUNNER_JIT=eyJabcdefghijklmnop12345", "./run.sh --jitconfig ABCDEFGHIJKLMNOP12345=="])
def test_b_razbor_lovit_znacheniya(plohaya):
    assert any(rx.search(plohaya) for rx, _ in RX_TOKEN), plohaya


@pytest.mark.parametrize("horoshaya", ['exec ./run.sh --jitconfig "$cfg"', "RUNNER_TOOL_CACHE=/opt/hostedtoolcache", 'echo "$SHA256  $TGZ" | sha256sum -c -',
                                       "SHA256=54f810059f43463d2caf9d57fec2fc04fab8f57fd207c6d77be57ff7f07ba11f"])
def test_b_razbor_ne_lovit_lishnego(horoshaya):
    assert not any(rx.search(horoshaya) for rx, _ in RX_TOKEN), horoshaya


# ───────────────────────── (в) пакеты и инструменты покрывают инвентарь ─────────────────────────

def _apt_pakety(t: str) -> set:
    blok = t.split("install --no-install-recommends", 1)[1].split("\n\n", 1)[0]
    blok = "\n".join(re.sub(r"\s#.*$", "", st) for st in blok.splitlines())      # слова после «#» — комментарий, не пакеты
    return {x for x in re.sub(r"\\\n", " ", blok).split() if not x.startswith("$")}


def _pw_pakety(t: str) -> set:
    return set(re.search(r'^PW_PAKETY="([^"]*)"', t, re.M | re.S).group(1).split())


def _konstanta(t: str, imya: str) -> str:
    return re.search(rf'^{imya}=("([^"]*)"|(\S+))', t, re.M).group(2) or re.search(rf'^{imya}=("([^"]*)"|(\S+))', t, re.M).group(3)


def _inventar() -> list[dict]:
    st = (PAPKA / "obraz-inventar.txt").read_text(encoding="utf-8").splitlines()
    kol = [c.strip() for c in st[0].split(" | ")]
    return [dict(zip(kol, [c.strip() for c in s.split(" | ")])) for s in st[1:] if s.strip()]


KOMANDY_PAKET = {"psql": "postgresql-client", "rsync": "rsync", "ionice": "util-linux", "git": "git", "curl": "curl", "jq": "jq", "gh": "gh"}


def test_v_inventar_razobran_i_ne_pust():
    inv = _inventar()
    assert len(inv) >= 10 and {"job", "runs-on", "python", "node", "docker", "services", "playwright"} <= set(inv[0]), inv[:1]


def test_v_pakety_pokryvayut_inventar():
    t = _tekst("ustanovka.sh")
    pak, pw = _apt_pakety(t), _pw_pakety(t)
    for r in _inventar():
        j = r["job"]
        if r["docker"] != "-":
            assert {"docker.io", "docker-buildx", "docker-compose-v2"} <= pak, f"{j}: нужен Docker (buildx, compose) — пакетов нет"
        if r["python"] != "-":
            assert {"python3", "python3-venv", "python3-pip", "build-essential"} <= pak, f"{j}: Python — пакетов сборки колёс нет"
            assert r["python"] in _konstanta(t, "PYTHON_V").split(), f"{j}: python {r['python']} не в кэше инструментов образа"
        if r["node"] != "-":
            assert r["node"] == _konstanta(t, "NODE_V"), f"{j}: node {r['node']} не в кэше инструментов образа"
        if r["services"] != "-":
            assert "postgres" in r["services"] and "pgvector" in _konstanta(t, "PGVECTOR"), f"{j}: services {r['services']} — образа нет"
        if r["playwright"] != "-":
            assert {"xvfb", "libnss3", "libgbm1", "libasound2t64", "fonts-liberation"} <= pw, f"{j}: Playwright — системных библиотек нет"
        for k in filter(None, (c.strip() for c in r["системные команды в run"].split(","))):
            if k == "-":
                continue
            assert k in KOMANDY_PAKET, f"{j}: команда {k} из инвентаря неизвестна тесту — добавить в KOMANDY_PAKET и в ustanovka.sh"
            assert KOMANDY_PAKET[k] in pak, f"{j}: для `{k}` нужен пакет {KOMANDY_PAKET[k]}"


def _ci_zadachi() -> dict:
    return _yaml(WF / "ci.yml")["jobs"]


def test_v_ci_yml_seychas_versii_i_obraz_postgres_sovpadayut_s_obrazom():
    t = _tekst("ustanovka.sh")
    py, nd, pg = _konstanta(t, "PYTHON_V").split(), _konstanta(t, "NODE_V"), _konstanta(t, "PGVECTOR")
    versii_py, versii_nd, obrazy = set(), set(), set()
    for imya, j in _ci_zadachi().items():
        for s in j.get("steps") or []:
            w = s.get("with") or {}
            if str(s.get("uses", "")).startswith("actions/setup-python"):
                versii_py.add(str(w.get("python-version")))
            if str(s.get("uses", "")).startswith("actions/setup-node"):
                versii_nd.add(str(w.get("node-version")))
        for sv in (j.get("services") or {}).values():
            obrazy.add(sv["image"])
    assert versii_py and versii_py <= set(py), f"ci.yml просит Python {sorted(versii_py)}, в кэше образа {py}"
    assert versii_nd and versii_nd == {nd}, f"ci.yml просит Node {sorted(versii_nd)}, в кэше образа {nd}"
    assert obrazy == {pg}, f"services: в ci.yml {sorted(obrazy)}, предзагружаемый образ {pg}"


def test_v_komandy_iz_run_ci_yml_est_v_obraze():
    pak = _apt_pakety(_tekst("ustanovka.sh"))
    kod = "\n".join(str(s.get("run", "")) for j in _ci_zadachi().values() for s in (j.get("steps") or []))
    kod = "\n".join(st for st in kod.splitlines() if not st.lstrip().startswith("#"))
    nashli = {k for k in ("psql", "rsync", "ionice") if re.search(rf"(?<![\w./-]){k}(?![\w-])", kod)}
    assert nashli, "ни psql, ни rsync, ни ionice в run: не нашли — разбор устарел?"
    for k in nashli:
        assert KOMANDY_PAKET[k] in pak, f"ci.yml вызывает `{k}`, а пакета {KOMANDY_PAKET[k]} в образе нет"


# gh — CLI GitHub: на раннерах GitHub стоит заранее, на своём без него `changes` (tools/ops/ci_changes.py → `gh api`) молча даёт полный прогон,
# а `gh run cancel … || true` не отменяет ничего (приёмка r6). Ищем в `run:` и в скриптах tools/…, которые run: вызывает (на один уровень).
RX_GH = re.compile(r"(?<![\w./-])gh\s+(?:run|api|pr|workflow|release|issue|auth)\b|\[\s*['\"]gh['\"]")
RX_SKRIPT_V_RUN = re.compile(r"(?<![\w./-])(tools/[A-Za-z0-9_./-]+\.(?:py|sh))\b")


def _bez_kommentariev(tekst: str) -> str:
    return "\n".join(st for st in tekst.splitlines() if not st.lstrip().startswith("#"))


def _vyzovy_gh() -> list[str]:
    """Где CI зовёт `gh`: ['run: …', 'tools/ops/ci_changes.py', …]."""
    kod = _bez_kommentariev("\n".join(str(s.get("run", "")) for j in _ci_zadachi().values() for s in (j.get("steps") or [])))
    gde = ["run: ci.yml"] if RX_GH.search(kod) else []
    for rel in sorted(set(RX_SKRIPT_V_RUN.findall(kod))):
        f = ROOT / rel
        if f.is_file() and RX_GH.search(_bez_kommentariev(f.read_text(encoding="utf-8", errors="replace"))):
            gde.append(rel)
    return gde


def test_v_gh_est_v_obraze_raz_ci_ego_zovet():
    gde = _vyzovy_gh()
    assert "tools/ops/ci_changes.py" in gde and "run: ci.yml" in gde, f"разбор устарел: gh не найден там, где его зовут (ci_changes.py, gh run cancel): {gde}"
    assert KOMANDY_PAKET["gh"] in _apt_pakety(_tekst("ustanovka.sh")), f"CI зовёт gh ({gde}), а пакета gh в образе нет"


@pytest.mark.parametrize("tekst, ozhid", [
    ('gh run cancel "$GITHUB_RUN_ID" --repo "$R" || true', True),
    ("subprocess.run(['gh', 'api', url])", True),
    ('subprocess.run(["gh", "run", "list"])', True),
    ("# gh run cancel — только комментарий", False),
    ("echo high api; ./sigh run", False),
    ("pip install ghapi", False),
])
def test_v_razbor_gh(tekst, ozhid):
    assert bool(RX_GH.search(_bez_kommentariev(tekst))) is ozhid, tekst


def test_v_metki_i_polzovatel_bez_sudo():
    t = _tekst("ustanovka.sh")
    assert set(_konstanta(t, "METKI").split()) == RAZRESHENNYE_METKI
    assert "sudo" not in _apt_pakety(t), "пакет sudo в образе не нужен: runner без sudo"
    assert "NOPASSWD" not in t and not re.search(r">\s*/etc/sudoers", t), "runner без sudo"
    assert "usermod -aG docker runner" in t and "usermod -aG sudo" not in t and "-G docker,sudo" not in t
    assert 'systemctl enable --now docker.service' in t and 'docker pull "$PGVECTOR"' in t, "образ postgres предзагружается при сборке"
    assert "kesh_instrumentov.py" in t and '--python "$PYTHON_V"' in t and '--node "$NODE_V"' in t


def test_v_kesh_skript_v_cloud_init():
    d = yaml.safe_load((PAPKA / "cloud-init.yaml").read_text(encoding="utf-8"))
    assert f"/usr/local/lib/ci-runner/kesh_instrumentov.py" in {f["path"] for f in d["write_files"]}, "ustanovka.sh вызывает его — в cloud-init он обязан лежать"
