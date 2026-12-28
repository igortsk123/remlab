"""Z172-n1 (план Astra 28.12, шаг 1): прод меняется ТОЛЬКО по слову владельца — сторожа путей на прод.
  + `.github/workflows/deploy.yml` не запускается сам: в `on:` ровно `workflow_dispatch` с тремя обязательными входами (sha, digest, подтверждение), нет workflow_run/push/schedule;
    случайное включение workflow в GitHub не выкатит прод; job отказывает без слова владельца, образ — по согласованному digest, без пересборки;
  + секрет `DEPLOY_SSH_KEY` (вход на прод) есть только в deploy.yml — ни ci.yml, ни другой workflow на прод не ходят;
  + `deploy.sh` отказывает без `--vladelec-razreshil` (код 64) и без решения, подписанного ключом ворот (код 65): нет файла, чужая подпись, не та версия, срок вышел,
    повтор того же решения (nonce), грязное дерево — Docker и сервер НЕ трогаются; верное решение пропускает ровно один раз.
Запуск: `python -m pytest tools/ops/tests/test_deploy_vorota.py -q -p no:cacheprovider`."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
WF = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / "infra" / "vorota"))
sys.path.insert(0, str(ROOT / "infra" / "test-env"))
import vorota_bot as VB  # noqa: E402
import zelenyj as ZL  # noqa: E402


def _bez_komment(path: Path) -> str:
    return "\n".join(l for l in path.read_text(encoding="utf-8").splitlines() if not l.lstrip().startswith("#"))


def _yaml(path: Path) -> dict:
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


# ── deploy.yml / другие workflow ──

def test_deploy_yml_tolko_ruchnoj_zapusk():
    d = _yaml(WF / "deploy.yml")
    on = d.get("on", d.get(True))                      # PyYAML читает ключ `on` как True
    assert set(on) == {"workflow_dispatch"}, f"в `on:` только ручной запуск, а там {sorted(on)}"
    vhody = on["workflow_dispatch"]["inputs"]
    assert set(vhody) >= {"sha", "digest", "podtverzhdenie"}
    assert all(vhody[k]["required"] is True for k in ("sha", "digest", "podtverzhdenie")), "три входа обязательны"
    kod = _bez_komment(WF / "deploy.yml")
    for zapret in ("workflow_run", "schedule:", "pull_request", "\n  push:"):   # `push: true` у шага сборки образа кадров — не триггер
        assert zapret not in kod, f"deploy.yml не должен содержать {zapret.strip()} вне комментариев"


def test_deploy_yml_otkazyvaet_bez_slova_vladeltsa():
    d = _yaml(WF / "deploy.yml")
    usl = str(d["jobs"]["deploy"]["if"])
    assert "workflow_dispatch" in usl and "inputs.podtverzhdenie == 'vladelec-razreshil'" in usl
    shagi = d["jobs"]["deploy"]["steps"]
    pervyj = shagi[0]
    assert "40 hex" in pervyj["name"] and "TARGET_DIGEST" in pervyj["run"] and "TARGET_SHA" in pervyj["run"], "формат SHA/digest — первым шагом, до checkout"
    assert d["env"]["TARGET_SHA"] == "${{ inputs.sha }}" and d["env"]["TARGET_DIGEST"] == "${{ inputs.digest }}"
    kod = _bez_komment(WF / "deploy.yml")
    assert "${IMAGE}@${TARGET_DIGEST}" in kod, "на прод — образ по digest, не по подвижному тегу"
    assert "latest" not in kod.split("REMLAB_IMAGE=", 1)[1].split("\n", 1)[0], "в REMLAB_IMAGE нет latest"


def test_klyuch_proda_tolko_v_deploy_yml():
    est = sorted(p.name for p in WF.glob("*.y*ml") if "DEPLOY_SSH_KEY" in p.read_text(encoding="utf-8"))
    assert est == ["deploy.yml"], f"секрет входа на прод в других workflow: {est}"
    for p in WF.glob("*.y*ml"):
        if p.name != "deploy.yml":
            assert "root@89.167.127.0" not in p.read_text(encoding="utf-8"), f"{p.name}: прямой адрес прода"
            assert "workflow_run" not in _bez_komment(p), f"{p.name}: workflow_run — цепочка запусков"


# ── deploy.sh ──

pytestmark_sh = pytest.mark.skipif(shutil.which("ssh-keygen") is None or shutil.which("git") is None, reason="нужны ssh-keygen и git")


def _git(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True, capture_output=True, text=True).stdout.strip()


class Stend:
    """Копия deploy.sh + ворот в своём git-репозитории, подставной docker (пишет вызовы и падает кодом 77), ключ «ворот»."""

    def __init__(self, tmp: Path):
        self.t = tmp
        self.repo = tmp / "repo"
        for rel in ("deploy.sh", "infra/vorota/proverit_ruchnoj.py", "infra/vorota/vorota_bot.py", "infra/test-env/zelenyj.py"):
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, self.repo / rel)
        _git(self.repo.parent, "init", "-q", str(self.repo))
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "x")
        self.sha = _git(self.repo, "rev-parse", "HEAD")
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.log = tmp / "docker.log"
        d = self.bin / "docker"
        d.write_text('#!/bin/sh\necho "docker $*" >> "%s"\nexit 77\n' % self.log)
        d.chmod(0o755)
        for nm in ("ssh", "scp", "rsync"):               # сервер трогать нельзя: любой вызов — в журнал и код 78
            f = self.bin / nm
            f.write_text('#!/bin/sh\necho "%s $*" >> "%s"\nexit 78\n' % (nm, self.log))
            f.chmod(0o755)
        self.klyuch = tmp / "vorota_key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.klyuch)], check=True, capture_output=True)
        self.signers = tmp / "allowed"
        self.podpisat_allowed(self.klyuch)
        self.nonce_log = tmp / "nonce.log"
        self.n = 0

    def podpisat_allowed(self, klyuch: Path):
        pub = Path(str(klyuch) + ".pub").read_text().split()
        self.signers.write_text('%s namespaces="%s" %s %s\n' % (VB.PODPISANT, VB.NS_SAJT, pub[0], pub[1]))
        self.signers.chmod(0o644)

    def reshenie(self, klyuch=None, **izm) -> Path:
        self.n += 1
        d = {"deystvie": "vyklad", "rezhim": "seychas", "sha": self.sha, "digest": "sha256:" + "ab" * 32, "image": "ghcr.io/x/r@sha256:" + "ab" * 32,
             "db_init_sha256": "0" * 64, "zapis_sha256": "1" * 64, "nonce": f"{self.n:032x}", "srok": int(time.time()) + 3600, "chat_id": 1, "at": int(time.time())}
        d.update(izm)
        p = self.t / f"reshenie{self.n}.json"
        b = VB.kanon(d)
        p.write_bytes(b)
        Path(str(p) + ".sig").write_bytes(ZL.podpis_bajtov(b, klyuch or self.klyuch, VB.NS_SAJT))
        return p

    def zapusk(self, *args, reshenie=None, **env_izm):
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.t), "REMLAB_VOROTA_ALLOWED": str(self.signers), "REMLAB_VOROTA_NONCE_LOG": str(self.nonce_log)}
        if reshenie is not None:
            env["REMLAB_VOROTA_RESHENIE"] = str(reshenie)
        env.update(env_izm)
        return subprocess.run(["bash", str(self.repo / "deploy.sh"), *args], cwd=self.repo, env=env, capture_output=True, text=True, timeout=120)

    def vyzovy(self) -> str:
        return self.log.read_text() if self.log.exists() else ""


@pytest.fixture
def st(tmp_path):
    return Stend(tmp_path)


@pytestmark_sh
def test_bez_flaga_otkaz_i_nichego_ne_trogaet(st):
    r = st.zapusk(reshenie=st.reshenie())
    assert r.returncode == 64 and "без слова владельца" in r.stderr
    assert st.vyzovy() == ""
    r2 = st.zapusk("20261228-1200", reshenie=st.reshenie())   # прежний вызов `./deploy.sh <tag>` — тоже отказ
    assert r2.returncode == 64 and st.vyzovy() == ""


@pytestmark_sh
def test_flag_bez_resheniya_otkaz(st):
    r = st.zapusk("--vladelec-razreshil")
    assert r.returncode == 65 and "нет подписанного решения" in r.stderr and st.vyzovy() == ""
    p = st.reshenie()
    Path(str(p) + ".sig").unlink()
    r = st.zapusk("--vladelec-razreshil", reshenie=p)
    assert r.returncode == 65 and "нет подписанного решения" in r.stderr and st.vyzovy() == ""


@pytestmark_sh
def test_chuzhaya_podpis_otkaz(st):
    chuzhoj = st.t / "chuzhoj"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(chuzhoj)], check=True, capture_output=True)
    r = st.zapusk("--vladelec-razreshil", reshenie=st.reshenie(klyuch=chuzhoj))
    assert r.returncode == 65 and "подпись" in r.stderr and st.vyzovy() == ""


@pytestmark_sh
def test_ne_ta_versiya_i_srok_i_pravka_dereva(st):
    r = st.zapusk("--vladelec-razreshil", reshenie=st.reshenie(sha="e" * 40))
    assert r.returncode == 65 and "собирать можно только согласованное" in r.stderr
    r = st.zapusk("--vladelec-razreshil", reshenie=st.reshenie(srok=int(time.time()) - 5))
    assert r.returncode == 65 and "срок решения истёк" in r.stderr
    r = st.zapusk("--vladelec-razreshil", reshenie=st.reshenie(srok=int(time.time()) + 40 * 3600))
    assert r.returncode == 65 and "дальше 36 ч" in r.stderr
    r = st.zapusk("--vladelec-razreshil", reshenie=st.reshenie(deystvie="otkat"))
    assert r.returncode == 65 and "не выкладка" in r.stderr
    (st.repo / "deploy.sh").write_text((st.repo / "deploy.sh").read_text() + "\n# правка\n")   # отслеживаемый файл изменён
    r = st.zapusk("--vladelec-razreshil", reshenie=st.reshenie())
    assert r.returncode == 65 and "непринятые правки" in r.stderr
    assert st.vyzovy() == "", "ни один отказ не дошёл до docker/ssh"


@pytestmark_sh
def test_vernoe_reshenie_propuskaet_odin_raz(st):
    p = st.reshenie()
    r = st.zapusk("--vladelec-razreshil", reshenie=p)
    assert r.returncode == 77, r.stderr                         # прошло ворота и упёрлось в подставной docker
    assert "решение владельца принято" in r.stdout and "docker buildx inspect" in st.vyzovy()
    assert st.nonce_log.read_text().split() == [json.loads(p.read_text())["nonce"]]
    st.log.unlink()
    r = st.zapusk("--vladelec-razreshil", reshenie=p)           # то же решение второй раз
    assert r.returncode == 65 and "уже использовано" in r.stderr and st.vyzovy() == ""


@pytestmark_sh
def test_deploy_sh_vorota_pervoj_komandoj():
    """В тексте deploy.sh проверка слова владельца раньше любого docker/ssh/scp (иначе отказ мог бы случиться уже после действия)."""
    kod = _bez_komment(ROOT / "deploy.sh")
    i_vorota = kod.index("--vladelec-razreshil")
    for cmd in ("docker ", "ssh ", "scp ", "rsync "):
        assert kod.index(cmd) > i_vorota, f"{cmd.strip()} раньше ворот"
    assert "proverit_ruchnoj.py" in kod and kod.index("proverit_ruchnoj.py") < kod.index("docker ")
    assert re.search(r"^set -euo pipefail$", kod, re.M)
