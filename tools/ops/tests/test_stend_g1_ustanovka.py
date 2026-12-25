"""Z120 · `infra/test-env/stend-g1-ustanovka.sh` — лист Г1 ставит в /opt файлы набора Я7 из ВЫПУСКА: набор — только FAJLY_USTANOVKI
g1_proverki.py выпуска, своего списка в листе нет (25.12: зашитые руками 13 файлов разошлись с выпуском после d1c1696cd, лист отказал,
compose в /opt остался старым, app стенда не получил TRIAL_OWN_KEY и PARTNER_API). Подставное дерево: корень `G1U_KOREN` вместо `/`,
подставной git. Запуск: python3 -m pytest tools/ops/tests/test_stend_g1_ustanovka.py -q -p no:cacheprovider"""
import importlib.util
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

KOREN = Path(__file__).resolve().parents[3]
SKRIPT = KOREN / "infra" / "test-env" / "stend-g1-ustanovka.sh"
SHA = "c" * 40
NABOR = ("infra/test-env/g1_proverki.py", "infra/test-env/test_env_update.py", "infra/test-env/compose.yml",
         "infra/test-env/novyj.sh", "tools/apply-db-init.sh")
SODER = {
    "infra/test-env/test_env_update.py": "import sys\nprint('povtor', sys.argv[1:])\n",
    "infra/test-env/compose.yml": "services:\n  app:\n    environment:\n      - PARTNER_API=${PARTNER_API:-}\n      - TRIAL_OWN_KEY=${TRIAL_OWN_KEY:-}\n",
    "infra/test-env/novyj.sh": "#!/bin/sh\necho novyj\n",
    "tools/apply-db-init.sh": "#!/bin/sh\necho init\n",
}


def _g1(nabor) -> str:
    return "FAJLY_USTANOVKI = (" + "".join(f"{f!r}, " for f in nabor) + ")\n"


def _put(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


@pytest.fixture
def mir(tmp_path):
    k = tmp_path / "k"
    fb = tmp_path / "bin"
    st = tmp_path / "sd"
    st.mkdir()
    stend = k / "mnt/test-sreda/stend"
    rel = stend / "release" / SHA
    (stend / "state").mkdir(parents=True)
    (stend / "state/applied.json").write_text(f'{{"sha": "{SHA}"}}')
    for f in NABOR:
        _put(rel / f, _g1(NABOR) if f.endswith("g1_proverki.py") else SODER[f])
    ust = k / "opt/remlab-test"
    # в /opt: старый compose без имён шага 4, нового файла нет, остальное — как в выпуске
    for f in NABOR:
        if f.endswith("novyj.sh"):
            continue
        _put(ust / f, (rel / f).read_text())
    _put(ust / "infra/test-env/compose.yml", "services:\n  app:\n    environment:\n      - TRIAL_DAILY_CAP=${TRIAL_DAILY_CAP:-}\n")
    (k / "home/pakar/igor/remlab").mkdir(parents=True)
    # git: show <SHA>:<путь> — файл выпуска (или подмена из {st}/podmena), ls-tree — режим по расширению
    _put(fb / "git", f"""#!/bin/sh
[ "$1" = -C ] && shift 2
case "$1" in
  cat-file) exit 0;;
  show) p=${{2#*:}}; if grep -qx "$p" {st}/podmena 2>/dev/null; then echo podmena; else cat {rel}/"$p"; fi;;
  ls-tree) case "$3" in *.sh) echo "100755 blob x	$3";; *) echo "100644 blob x	$3";; esac;;
esac
""")
    (fb / "git").chmod(0o755)
    return {"k": k, "fb": fb, "st": st, "rel": rel, "ust": ust, "stend": stend}


def run(m, *args):
    env = {**os.environ, "G1U_TEST": "1", "G1U_KOREN": str(m["k"]), "PATH": f"{m['fb']}:{os.environ['PATH']}"}
    return subprocess.run(["bash", str(SKRIPT), *args], capture_output=True, text=True, env=env, timeout=120)


def snimok(m) -> dict:
    return {str(p.relative_to(m["k"])): (p.read_bytes() if p.is_file() else None)
            for p in sorted(m["k"].rglob("*")) if "remlab-logs" not in str(p)}


def test_sintaksis_bash_n():
    assert subprocess.run(["bash", "-n", str(SKRIPT)], capture_output=True).returncode == 0


def test_spisok_iz_repo_ravno_fajly_ustanovki():
    """Одно место истины: лист читает набор из g1_proverki.py — для репо это ровно FAJLY_USTANOVKI."""
    spec = importlib.util.spec_from_file_location("g1_proverki_t", KOREN / "infra/test-env/g1_proverki.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    r = subprocess.run(["bash", str(SKRIPT), "spisok", str(KOREN / "infra/test-env")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.split() == sorted(g.FAJLY_USTANOVKI)
    assert "infra/test-env/stend-g1-ustanovka.sh" in g.FAJLY_USTANOVKI, "сам лист — тоже файл набора (сверка Г1)"


def test_v_liste_net_svoego_spiska():
    """Своего набора в листе нет: ни массива файлов, ни имён файлов набора, кроме трёх, которые лист зовёт сам."""
    kod = "\n".join(s for s in SKRIPT.read_text(encoding="utf-8").splitlines() if not s.lstrip().startswith("#"))
    assert not re.search(r"FAJLY=\(", kod)
    for f in ("compose.yml", "stend.sh", "render_caddyfile", "apply-db-init", "playwright.stend", "g1-isklyucheniya", "try_zelenyj",
              "check-mount", "egress-check", "gen-cert", "stend-snimok", "stend-tur-proba", "stend-kadry", "stend-papi-ustanovka"):
        assert f not in kod, f


def test_proba_novyj_fajl_vypuska_viden_nichego_ne_menyaet(mir):
    do = snimok(mir)
    r = run(mir, "proba")
    assert r.returncode == 3, r.stdout + r.stderr
    assert "набор Я7 из выпуска (FAJLY_USTANOVKI): 5 файлов" in r.stdout
    assert "отличаются от выпуска: 2 из 5" in r.stdout and "infra/test-env/compose.yml" in r.stdout and "infra/test-env/novyj.sh" in r.stdout
    assert snimok(mir) == do


def test_ustanovit_novyj_fajl_bez_pravki_lista(mir):
    """Выпуск добавил файл в FAJLY_USTANOVKI (как d1c1696cd) — лист ставит его без правки; compose — новый."""
    r = run(mir, "ustanovit")
    assert r.returncode == 0, r.stdout + r.stderr
    for f in NABOR:
        assert (mir["ust"] / f).read_bytes() == (mir["rel"] / f).read_bytes(), f
    assert stat.S_IMODE((mir["ust"] / "infra/test-env/novyj.sh").stat().st_mode) == 0o755
    assert stat.S_IMODE((mir["ust"] / "infra/test-env/compose.yml").stat().st_mode) == 0o644
    bak = list(mir["ust"].glob("bak-g1ust-*/infra/test-env/compose.yml"))
    assert len(bak) == 1 and "PARTNER_API" not in bak[0].read_text(), "старый compose — в бэкап"
    assert "после установки: 5 из 5 совпали" in r.stdout and "povtor ['--povtor-g1']" in r.stdout
    r2 = run(mir, "proba")
    assert r2.returncode == 0 and "ставить нечего" in r2.stdout


def test_povtor_g1_krasnyj_rc_lista(mir):
    _put(mir["rel"] / "infra/test-env/test_env_update.py", "import sys\nsys.exit(1)\n")
    _put(mir["ust"] / "infra/test-env/test_env_update.py", "import sys\nsys.exit(1)\n")
    r = run(mir, "ustanovit")
    assert r.returncode == 1 and "--povtor-g1 rc=1" in r.stdout
    assert (mir["ust"] / "infra/test-env/compose.yml").read_bytes() == (mir["rel"] / "infra/test-env/compose.yml").read_bytes()


@pytest.mark.parametrize("put, znak", [("infra/test-env/compose.yml", "≠ коммиту"), ("infra/test-env/g1_proverki.py", "набор не читаю")])
def test_podmena_v_vypuske_nichego_ne_stavit(mir, put, znak):
    (mir["st"] / "podmena").write_text(put + "\n")
    do = snimok(mir)
    r = run(mir, "ustanovit")
    assert r.returncode == 1 and znak in r.stdout, r.stdout
    assert snimok(mir) == do


@pytest.mark.parametrize("plohoj", ["../etc/passwd", "/etc/passwd", "a b"])
def test_strannyj_put_v_nabore_otkaz(mir, plohoj):
    g1 = _g1(NABOR + (plohoj,))
    _put(mir["rel"] / "infra/test-env/g1_proverki.py", g1)
    _put(mir["ust"] / "infra/test-env/g1_proverki.py", g1)
    do = snimok(mir)
    r = run(mir, "ustanovit")
    assert r.returncode == 1 and "не прочитал FAJLY_USTANOVKI" in r.stdout, r.stdout
    assert snimok(mir) == do


def test_ne_primenennyj_sha_otkaz(mir):
    r = run(mir, "proba", "d" * 40)
    assert r.returncode == 1 and "Г1 сверяет /opt с применённым выпуском" in r.stdout


def test_bez_root_otkaz():
    r = subprocess.run(["bash", str(SKRIPT), "proba"], capture_output=True, text=True, timeout=60,
                       env={k: v for k, v in os.environ.items() if not k.startswith("G1U_")})
    if os.geteuid() != 0:
        assert r.returncode == 1 and "через sudo" in r.stdout


def test_net_rm_kill_heredoc():
    kod = [s for s in SKRIPT.read_text(encoding="utf-8").splitlines() if not s.lstrip().startswith("#")]
    tekst = "\n".join(s.split(" # ")[0] for s in kod)
    for zapret in (r"(^|[\s;&|(])rm\s", r"\bkill\b", r"\bpkill\b", r"/dev/stdin", r"<<"):
        assert not re.search(zapret, tekst), zapret
