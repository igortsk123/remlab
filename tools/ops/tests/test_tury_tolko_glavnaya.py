"""Перевыпуск туров и выкладка /demo — только из основной копии ~/igor/remlab и не под тестом (22.12, директор).

Что случилось: `test_ssh_keys` запускал настоящий `publish_demo.sh --rollback` с подставным ssh, «откат» удавался, и скрипт звал
настоящий `tools/ops/tour-reissue.sh --bg` — за день 20 проходов по всем турам на проде из 9 рабочих копий ~/remlab-wt/*, кодом их веток.
Защита — в самих скриптах (блок «ТОЛЬКО ОСНОВНАЯ КОПИЯ», отказ кодом 3 ДО ssh и systemd-run); здесь — что она держит и что её
удаление ловится (мутация). Всё во временной папке: ssh, scp, curl, rsync, systemd-run, setsid — подставные, пишут вызов в журнал;
HOME подменён, «основная копия» — HOME/igor/remlab.
Запуск: python3 -m pytest tools/ops/tests/test_tury_tolko_glavnaya.py"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PUBLISH = "tools/scout/publish_demo.sh"
REISSUE = "tools/ops/tour-reissue.sh"
KH = "infra/server/hardening/ssh-keys/known_hosts"
BLOK = re.compile(r"^# >>> ТОЛЬКО ОСНОВНАЯ КОПИЯ.*?^# <<< только основная копия\n", re.S | re.M)
PODSTAVNYE = ("ssh", "scp", "curl", "rsync", "systemd-run", "setsid")


def _kopiya(kuda: Path, mutaciya: bool = False) -> Path:
    for f in (PUBLISH, REISSUE, KH):
        (kuda / f).parent.mkdir(parents=True, exist_ok=True)
        text = (ROOT / f).read_text(encoding="utf-8")
        if mutaciya and f != KH:
            text, n = BLOK.subn("", text)
            assert n == 1, f"{f}: блок защиты не найден — мутация ничего бы не проверила"
        (kuda / f).write_text(text, encoding="utf-8")
    return kuda


def _sreda(tmp_path: Path, pytest_pod: bool = False, **dop: str) -> tuple[dict, Path]:
    shim, log = tmp_path / "bin", tmp_path / "vyzovy.log"
    shim.mkdir(exist_ok=True)
    for name in PODSTAVNYE:
        body = 'printf 200\n' if name == "curl" else ""
        (shim / name).write_text(f'#!/usr/bin/env bash\necho "{name} $*" >> "{log}"\n{body}exit 0\n', encoding="utf-8")
        (shim / name).chmod(0o755)
    skip = ("PUB_", "TOUR_REISSUE_")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(skip) and k not in ("PYTEST_CURRENT_TEST", "GITHUB_ACTIONS", "REFRESH_DAILY_RUN", "REMLAB_KNOWN_HOSTS")}
    env.update(PATH=f"{shim}:{os.environ['PATH']}", HOME=str(tmp_path / "home"), XDG_RUNTIME_DIR=str(tmp_path))
    if pytest_pod:
        env["PYTEST_CURRENT_TEST"] = "test_tury_tolko_glavnaya.py::proba (call)"
    env.update(dop)
    (tmp_path / "home").mkdir(exist_ok=True)
    return env, log


def _zapusk(kopiya: Path, skript: str, args: list[str], env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(kopiya / skript), *args], env=env, capture_output=True, text=True, timeout=120,
                          cwd=kopiya / Path(skript).parent)


def _vyzovy(log: Path) -> str:
    return log.read_text(encoding="utf-8") if log.exists() else ""


def test_blok_zashchity_v_oboih_skriptah_rovno_odin():
    for f in (PUBLISH, REISSUE):
        assert len(BLOK.findall((ROOT / f).read_text(encoding="utf-8"))) == 1, f


# ── перевыпуск туров ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_perevypusk_iz_rabochej_kopii_otkaz_do_systemd_run(tmp_path):
    env, log = _sreda(tmp_path)
    r = _zapusk(_kopiya(tmp_path / "remlab-wt" / "chuzhaya"), REISSUE, ["--bg", "--why", "откат"], env)
    assert r.returncode == 3 and "только из основной копии" in r.stdout, r.stdout + r.stderr
    assert _vyzovy(log) == "", "до systemd-run/setsid дойти не должно"


def test_perevypusk_iz_osnovnoj_pod_pytest_otkaz(tmp_path):
    env, log = _sreda(tmp_path, pytest_pod=True)
    r = _zapusk(_kopiya(tmp_path / "home" / "igor" / "remlab"), REISSUE, ["--bg", "--why", "откат"], env)
    assert r.returncode == 3 and "под тестом/CI" in r.stdout, r.stdout + r.stderr
    assert _vyzovy(log) == ""


def test_perevypusk_iz_osnovnoj_bez_testa_idyot(tmp_path):
    """± контроль: защита не мешает ночи и ручной выкладке из основной копии."""
    env, log = _sreda(tmp_path)
    r = _zapusk(_kopiya(tmp_path / "home" / "igor" / "remlab"), REISSUE, ["--bg", "--why", "ночь"], env)
    assert r.returncode == 0 and "systemd-run --user" in _vyzovy(log), r.stdout + r.stderr


def test_mutaciya_bez_bloka_perevypusk_iz_rabochej_kopii_ushyol_by(tmp_path):
    env, log = _sreda(tmp_path, pytest_pod=True)
    r = _zapusk(_kopiya(tmp_path / "remlab-wt" / "chuzhaya", mutaciya=True), REISSUE, ["--bg", "--why", "откат"], env)
    assert r.returncode == 0 and "systemd-run --user" in _vyzovy(log), "мутация не поймана: без блока проход всё равно не стартует?"


# ── выкладка /demo ───────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("args", [[], ["--rollback"], ["--ekran"], ["--plitki"]], ids=["vykladka", "otkat", "ekran", "plitki"])
def test_demo_iz_rabochej_kopii_otkaz_do_ssh(tmp_path, args):
    env, log = _sreda(tmp_path)
    r = _zapusk(_kopiya(tmp_path / "remlab-wt" / "chuzhaya"), PUBLISH, args, env)
    assert r.returncode == 3 and "только из основной копии" in r.stdout, r.stdout + r.stderr
    assert _vyzovy(log) == "", "до ssh/scp/rsync дойти не должно"


def test_demo_iz_osnovnoj_pod_pytest_otkaz(tmp_path):
    env, log = _sreda(tmp_path, pytest_pod=True)
    r = _zapusk(_kopiya(tmp_path / "home" / "igor" / "remlab"), PUBLISH, ["--rollback"], env)
    assert r.returncode == 3 and "под тестом/CI" in r.stdout, r.stdout + r.stderr
    assert _vyzovy(log) == ""


def test_demo_ci_otkaz(tmp_path):
    env, log = _sreda(tmp_path, GITHUB_ACTIONS="true")
    r = _zapusk(_kopiya(tmp_path / "home" / "igor" / "remlab"), PUBLISH, ["--rollback"], env)
    assert r.returncode == 3 and _vyzovy(log) == "", r.stdout + r.stderr


def test_demo_spisok_i_proba_test_iz_rabochej_kopii_mozhno(tmp_path):
    """--list ничего не меняет; проба под /test/<имя> — законный путь проверить ветку до вливания; туры при этом не трогаются."""
    env, log = _sreda(tmp_path, pytest_pod=True)
    k = _kopiya(tmp_path / "remlab-wt" / "chuzhaya")
    assert _zapusk(k, PUBLISH, ["--list"], env).returncode == 0
    r = _zapusk(k, PUBLISH, ["--rollback"], {**env, "PUB_DIR": "test/proba"})
    assert r.returncode == 0, r.stdout + r.stderr
    v = _vyzovy(log)
    assert v.count("ssh ") == 2 and "systemd-run" not in v and "setsid" not in v, v


def test_demo_podmenyonnyj_server_nastoyashchij_perevypusk_ne_zovyot(tmp_path):
    """Самопроверка (PUB_ROOT подменён) без PUB_REISSUE_CMD — настоящий tour-reissue.sh не зовётся вовсе."""
    env, log = _sreda(tmp_path, PUB_ROOT="/proba-ne-prod")
    r = _zapusk(_kopiya(tmp_path / "home" / "igor" / "remlab"), PUBLISH, ["--rollback"], env)
    assert r.returncode == 0 and "настоящий перевыпуск туров не зовём" in r.stdout, r.stdout + r.stderr
    assert "systemd-run" not in _vyzovy(log)


def test_demo_iz_osnovnoj_bez_testa_otkat_i_perevypusk_idut(tmp_path):
    """± контроль: из основной копии откат и перевыпуск идут, как раньше (всё подставное)."""
    env, log = _sreda(tmp_path)
    r = _zapusk(_kopiya(tmp_path / "home" / "igor" / "remlab"), PUBLISH, ["--rollback"], env)
    v = _vyzovy(log)
    assert r.returncode == 0 and "ssh " in v and "systemd-run --user" in v, r.stdout + r.stderr + v


def test_mutaciya_bez_bloka_otkat_iz_rabochej_kopii_ushyol_by(tmp_path):
    env, log = _sreda(tmp_path)
    r = _zapusk(_kopiya(tmp_path / "remlab-wt" / "chuzhaya", mutaciya=True), PUBLISH, ["--rollback"], env)
    assert "ssh " in _vyzovy(log), "мутация не поймана: без блока откат всё равно не доходит до ssh?"
