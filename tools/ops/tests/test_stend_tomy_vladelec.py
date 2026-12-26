"""Z130 (26.12) · `infra/test-env/tomy-vladelec.sh` и его вызов из `stend.sh zapusk`.

Случай: стенд не поднялся в 05:15 — `traces-init` упал на `chown -R` из-за файла root хоста в томе (`release.bak-z112` от `sudo cp`).
Теперь перед подъёмом тома проверяются, и вместо падения — отказ с файлом и готовой командой chown.
docker подменён скриптом: настоящего демона стенда здесь нет. Выражение `find` проверено вручную в настоящем контейнере (см. отчёт).
Запуск: ~/venvs/ci-ops/bin/python -m pytest tools/ops/tests/test_stend_tomy_vladelec.py
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TE = ROOT / "infra" / "test-env"
SKRIPT = TE / "tomy-vladelec.sh"

# Подставной docker: volume inspect — код 0, если том в FAKE_TOMA (через пробел); run … -v ИМЯ:/t:ro … — печатает файл FAKE_OUT_<ИМЯ> и
# возвращает FAKE_RC (по умолчанию 0); каждый вызов дописывается в FAKE_LOG.
DOCKER = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
case "$1" in
  volume) case " $FAKE_TOMA " in *" $3 "*) exit 0;; *) exit 1;; esac;;
  run)
    name=""; for a in "$@"; do case "$a" in *:/t:ro) name="${a%%:*}";; esac; done
    f="$FAKE_DIR/out-$name"; [ -f "$f" ] && cat "$f"
    exit "${FAKE_RC:-0}";;
esac
exit 2
"""

TRACES, TRIAL = "remlab-test_remlab-traces", "remlab-test_remlab-trial"


def _podporyadok(tmp_path, imya, nachalo, polzovatel="remlab-test"):
    """Подставной /etc/subuid или /etc/subgid: пользователь стенда и чужой."""
    f = tmp_path / imya
    f.write_text(f"pakar:100000:65536\n{polzovatel}:{nachalo}:65536\n")
    return str(f)


def _stend(tmp_path, tomy=(TRACES, TRIAL), vyvod=None, rc=0):
    d = tmp_path / "fake"
    d.mkdir()
    dk = d / "docker"
    dk.write_text(DOCKER)
    dk.chmod(dk.stat().st_mode | stat.S_IXUSR)
    for name, text in (vyvod or {}).items():
        (d / f"out-{name}").write_text(text)
    env = dict(os.environ, DOCKER_BIN=str(dk), FAKE_DIR=str(d), FAKE_LOG=str(d / "log"), FAKE_TOMA=" ".join(tomy), FAKE_RC=str(rc),
               TEST_TOMA_DIR="/mnt/test-sreda/docker/volumes", ALPINE_IMAGE="alpine:3.20",
               TEST_SUBUID=_podporyadok(tmp_path, "subuid", 165536), TEST_SUBGID=_podporyadok(tmp_path, "subgid", 165536))
    return env, d / "log"


def _run(env):
    return subprocess.run(["bash", str(SKRIPT)], capture_output=True, text=True, env=env, timeout=30)


def test_chisto_kod_0(tmp_path):
    env, log = _stend(tmp_path)
    r = _run(env)
    assert r.returncode == 0 and r.stderr == "", r.stderr
    zvany = log.read_text()
    # оба тома проверены, тома только на чтение, без сети, образ не скачивается
    assert zvany.count("run ") == 2 and f"-v {TRACES}:/t:ro" in zvany and f"-v {TRIAL}:/t:ro" in zvany
    assert "--network none" in zvany and "--pull never" in zvany and "alpine:3.20" in zvany


def test_chuzhoj_fajl_otkaz_s_gotovoj_komandoj(tmp_path):
    env, _ = _stend(tmp_path, vyvod={TRIAL: "/t\n/t/release.bak-z112\n/t/release.bak-z112/a.json\n"})
    r = _run(env)
    assert r.returncode == 1
    base = f"/mnt/test-sreda/docker/volumes/{TRIAL}/_data"
    # путь на хосте и готовая команда для директора; сам корень тома (/t) тоже назван
    assert f"chown -h 166536:231068 '{base}/release.bak-z112'" in r.stderr
    assert f"chown -h 166536:231068 '{base}/release.bak-z112/a.json'" in r.stderr
    assert f"файл {base}/release.bak-z112 владельца root" in r.stderr
    assert "ОТКАЗ" in r.stderr and TRIAL in r.stderr and "3" in r.stderr
    assert "ничего не копировать от root" in r.stderr
    assert TRACES not in r.stderr          # чистый том не упоминается


def test_oba_toma_i_bolshe_20_fajlov(tmp_path):
    env, _ = _stend(tmp_path, vyvod={TRACES: "/t/x\n", TRIAL: "".join(f"/t/f{i}\n" for i in range(25))})
    r = _run(env)
    assert r.returncode == 1
    assert "chown -h 166536:231068 '/mnt/test-sreda/docker/volumes/%s/_data/x'" % TRACES in r.stderr
    assert r.stderr.count("владельца root: chown -h") == 1 + 20          # из 25 — первые 20 (последняя строка «Правило» — не файл)
    assert "и ещё 5" in r.stderr


def test_toma_net_proveryat_nechego(tmp_path):
    env, log = _stend(tmp_path, tomy=())
    r = _run(env)
    assert r.returncode == 0 and r.stderr == ""
    assert "run " not in log.read_text(), "том не создаём сами: compose пометит свой том иначе"


def test_docker_ne_otrabotal_preduprezhdenie_ne_blokiruet(tmp_path):
    env, _ = _stend(tmp_path, rc=125)      # образа нет / демон не ответил, вывода нет
    r = _run(env)
    assert r.returncode == 0
    assert r.stderr.count("ПРЕДУПРЕЖДЕНИЕ") == 2 and "ОТКАЗ" not in r.stderr


def test_find_oshibka_no_fajly_nashlis_vse_ravno_otkaz(tmp_path):
    # find нашёл файл, но вернул 1 (часть каталогов без доступа): найденное важнее
    env, _ = _stend(tmp_path, vyvod={TRIAL: "/t/a\n"}, rc=1)
    r = _run(env)
    assert r.returncode == 1 and "chown -h 166536:231068" in r.stderr


def test_find_vyrazhenie_i_sokhranennyj_obraz():
    t = SKRIPT.read_text()
    # владелец ИЛИ группа 65534 (root хоста и чужие в rootless-контейнере), только тот же том (-xdev), без сети
    assert re.search(r"find /t -xdev \\\( -user 65534 -o -group 65534 \\\) -print", t)
    assert "ALPINE_IMAGE" in t and "--pull never" in t and ":/t:ro" in t
    # правильный владелец вычисляется, а не записан числами (prepush conveyor_ids: ID в коде): из compose и /etc/subuid, /etc/subgid
    assert "166536" not in t and "231068" not in t
    assert "/etc/subuid" in t and "/etc/subgid" in t and "chown -R" in t and "$((SUBU + CUID - 1))" in t


def test_stend_sh_zapusk_zovet_proverku_do_podema():
    s = (TE / "stend.sh").read_text()
    assert s.count("tomy-vladelec.sh") >= 2                      # zapusk и отдельная команда tomy
    i_prov, i_up = s.index('"$here/tomy-vladelec.sh" || fail'), s.index("dc up -d --remove-orphans")
    assert i_prov < i_up, "проверка томов — ДО compose up"
    assert "tomy)" in s and "zapusk | tomy" in s


def test_skript_v_nabore_ustanovki_g1():
    # без этого в /opt стояла бы stend.sh, зовущая файл, которого нет: лист Г1 берёт набор из FAJLY_USTANOVKI
    g = (TE / "g1_proverki.py").read_text()
    assert '"tomy-vladelec.sh"' in g
    assert os.access(SKRIPT, os.X_OK), "скрипт должен быть исполняемым (бит x в git)"
    # бит исполнения — по файлу на диске (checkout сохраняет режим git), не через `git ls-files`: тест со словом ls-files prepush_check
    # считает «стражем всего репозитория» и требует вписать в REPO_SCAN_TESTS (CI scout-selftest 26.12 красный)
    assert os.stat(SKRIPT).st_mode & 0o111 == 0o111, oct(os.stat(SKRIPT).st_mode)


def test_vladelec_vychislyaetsya_iz_podporyadka_i_compose(tmp_path):
    """Правильный владелец — не число в коде: контейнерные uid:gid из compose (traces-init) + начало подпорядка remlab-test."""
    env, _ = _stend(tmp_path, vyvod={TRIAL: "/t/a\n"})
    env["TEST_SUBUID"] = _podporyadok(tmp_path, "su2", 300000)
    env["TEST_SUBGID"] = _podporyadok(tmp_path, "sg2", 400000)
    r = _run(env)
    assert "chown -h 301000:465532 " in r.stderr, r.stderr          # 300000+1001−1 и 400000+65533−1 (compose: chown -R 1001:65533)
    assert "166536" not in r.stderr
    # и контейнерные id берутся из compose, а не из памяти скрипта
    c = tmp_path / "compose.yml"
    c.write_text('command: ["sh", "-c", "chown -R 7:9 /data /trial"]\n')
    env["TEST_COMPOSE"] = str(c)
    assert "chown -h 300006:400008 " in _run(env).stderr           # 300000+7−1, 400000+9−1 (строка remlab-test, а не первая — pakar:100000)


def test_net_zapisi_v_podporyadke_preduprezhdenie_i_zapolnitel(tmp_path):
    env, _ = _stend(tmp_path, vyvod={TRIAL: "/t/a\n"})
    env["TEST_USER"] = "netakogo"
    r = _run(env)
    assert r.returncode == 1                                           # чужой файл всё равно отказ
    assert "не вычислил правильного владельца" in r.stderr and "chown -h <uid>:<gid> " in r.stderr
    assert not re.search(r"chown -h \d+:\d+", r.stderr)               # выдуманных чисел нет


def test_umolchaniya_kak_v_boyu(tmp_path):
    # приёмка r4 (мутанты M3, M4): в бою stend.sh не задаёт TEST_TOMA_DIR и ALPINE_IMAGE — работают умолчания скрипта
    env, log = _stend(tmp_path, vyvod={TRIAL: "/t/release.bak-z112\n"})
    for k in ("TEST_TOMA_DIR", "ALPINE_IMAGE", "TEST_SREDA"):
        env.pop(k, None)
    r = _run(env)
    assert r.returncode == 1
    # путь на хосте — data-root демона стенда (remlab-test-docker.service: --data-root /mnt/test-sreda/docker)
    assert f"'/mnt/test-sreda/docker/volumes/{TRIAL}/_data/release.bak-z112'" in r.stderr
    assert "--data-root /mnt/test-sreda/docker " in (TE / "remlab-test-docker.service").read_text()
    # образ по умолчанию — тот же, что у traces-init в compose (иначе --pull never тихо отключит проверку)
    m = re.search(r"\$\{ALPINE_IMAGE:-([^}]+)\}", (TE / "compose.yml").read_text())
    assert m and f" {m.group(1)}" in log.read_text()


def test_tom_na_diske_est_a_docker_ne_vidit_preduprezhdenie(tmp_path):
    """Запуск мимо сокета стенда: `volume inspect` молча пропускал оба тома и давал rc=0. Каталог тома на диске стенда есть → слово, не тишина."""
    toma = tmp_path / "volumes"
    (toma / TRACES / "_data").mkdir(parents=True)
    env, log = _stend(tmp_path, tomy=())              # docker тома не знает
    env["TEST_TOMA_DIR"] = str(toma)
    r = _run(env)
    assert r.returncode == 0                          # не блокирует (проверить нечем), но говорит
    assert r.stderr.count("ПРЕДУПРЕЖДЕНИЕ") == 1 and TRACES in r.stderr and "НЕ проверен" in r.stderr and "сокетом стенда" in r.stderr
    assert TRIAL not in r.stderr                      # у trial каталога нет — это «первый запуск», тишина
    assert "run " not in log.read_text()


def test_bez_docker_host_preduprezhdenie():
    """Без DOCKER_HOST и без подмены — это Docker pakardev, где томов стенда нет: проверка пустая, об этом говорим."""
    t = SKRIPT.read_text()
    assert re.search(r'\[ -z "\$\{DOCKER_BIN:-\}" \] && \[ -z "\$\{DOCKER_HOST:-\}" \]', t) and "запускать через stend.sh tomy" in t
    env = {k: v for k, v in os.environ.items() if k not in ("DOCKER_BIN", "DOCKER_HOST")}
    env.update(TEST_TOMA_DIR="/nonexistent", PATH="/nonexistent-bin:/usr/bin:/bin")   # docker нет в PATH: тома «не видны»
    r = subprocess.run(["bash", str(SKRIPT)], capture_output=True, text=True, env=env, timeout=30)
    assert r.returncode == 0 and "DOCKER_HOST не задан" in r.stderr
