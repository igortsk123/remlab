"""24.12 · имена боевого `caddy/Caddyfile` ↔ новый прод `caddy/Caddyfile.rem-lab` ↔ что на проде руками.
Директор по слову владельца (TG 5142) поправил ПРОД вручную: у блока полного сайта добавил `rem-lab.online` (+ www) и сделал `docker restart remlab-caddy`. Выкладка кнопкой кладёт сюда репо-версию
`caddy/Caddyfile` (`infra/server/caddy-sync.sh`): без этих имён в репозитории она стёрла бы `rem-lab.online` с прода. Здесь закреплено:
  • таблица имён боевого файла (какое имя — полный сайт, какое — 301 на какое);
  • каждое имя «рем-лаб» нового прода, которое Caddy обязан знать до релиза 2, есть и в боевом файле (нет имени — красный);
  • `api.` и `ruapi.` в боевом файле нет (они только в новом проде);
  • выкладка `caddy-sync.sh` на подставном Docker: ручная правка на сервере БЕЗ выровненного снимка — стоп до подмены (файл и контейнер не тронуты); со снимком — репо-версия встаёт и перечитывается;
  • настоящий Caddy (`caddy:2.8-alpine`): файл проходит `validate`, имена и редиректы по таблице; нет Docker/образа — SKIPPED (досчитать на pakardev).
Запуск: ~/venvs/ci-ops/bin/python -m pytest tools/ops/tests/test_caddy_prod_names.py"""
from __future__ import annotations

import http.client
import json
import os
import re
import socket
import stat
import subprocess
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
OLD = ROOT / "caddy" / "Caddyfile"
NEW = ROOT / "caddy" / "Caddyfile.rem-lab"
SYNC = ROOT / "infra" / "server" / "caddy-sync.sh"
IMAGE = "caddy:2.8-alpine"

# Таблица имён боевого файла: заголовок блока → что это. Менять — только вместе с решением директора по проду.
OLD_TABLE = {
    "remont-lab.online, rem-lab.online": "full",     # полный сайт под двумя именами (rem-lab.online — со слова владельца 24.12)
    "www.remont-lab.online": "redir https://remont-lab.online{uri} 301",
    "www.rem-lab.online": "redir https://rem-lab.online{uri} 301",
}


def _blocks(text: str) -> dict[str, str]:
    """Блоки сайтов файла: заголовок (список имён через запятую) → тело. Глобальные настройки `{` и сниппеты `(x) {` не считаются."""
    return {h.strip(): b for h, b in re.findall(r"^([^\s#({][^\n{]*?) \{\n(.*?)^\}\n", text, re.M | re.S)}


def _names(header: str) -> list[str]:
    return [x.strip() for x in header.split(",")]


def test_old_caddyfile_names_table():
    blocks = _blocks(OLD.read_text(encoding="utf-8"))
    assert list(blocks) == list(OLD_TABLE), list(blocks)
    for h, what in OLD_TABLE.items():
        if what != "full":
            first = next(l.strip() for l in blocks[h].splitlines() if l.strip() and not l.strip().startswith("#"))
            assert first == what, (h, first)
    assert "reverse_proxy remlab-app:3000" in blocks["remont-lab.online, rem-lab.online"], "полный сайт — за ним приложение"
    # каждое имя ровно в одном блоке (дубль имени Caddy не примет: validate)
    allnames = [n for h in blocks for n in _names(h)]
    assert len(allnames) == len(set(allnames)), allnames


def test_every_rem_lab_name_of_new_prod_is_known_to_old_file():
    """Имена нового прода (кроме api. и ruapi.) боевой файл тоже знает: иначе кнопочная выкладка сняла бы их с прода (вернулся бы 'не знаю такого имени', нет серта/ответа)."""
    old = {n for h in _blocks(OLD.read_text(encoding="utf-8")) for n in _names(h)}
    new = {n for h in _blocks(NEW.read_text(encoding="utf-8")) for n in _names(h)}
    assert {"rem-lab.online", "www.rem-lab.online", "remont-lab.online", "www.remont-lab.online"} <= new
    assert (new - {"api.rem-lab.online", "ruapi.rem-lab.online"}) <= old, sorted((new - {"api.rem-lab.online", "ruapi.rem-lab.online"}) - old)


def test_old_file_has_no_api_or_ruapi_names():
    old = {n for h in _blocks(OLD.read_text(encoding="utf-8")) for n in _names(h)}
    assert not {n for n in old if n.startswith(("api.", "ruapi."))}, sorted(old)


def test_www_redirects_are_the_same_in_both_files():
    """www.* → своё основное имя: одинаково в боевом и новом файле (человек получает то же, что получит после релиза 2)."""
    for text in (OLD.read_text(encoding="utf-8"), NEW.read_text(encoding="utf-8")):
        b = _blocks(text)
        assert b["www.rem-lab.online"].lstrip().startswith("redir https://rem-lab.online{uri} 301\n")
        assert b["www.remont-lab.online"].lstrip().startswith("redir https://remont-lab.online{uri} 301\n")


# ── выкладка: что делает caddy-sync.sh, когда на проде правка руками ─────────────────────────────────────────────
@pytest.fixture
def sync_env(tmp_path):
    """Подставной `docker` (validate/reload — успех, вызовы в журнал) и каталог «сервера»: Caddyfile (серверный), Caddyfile.deployed (снимок), Caddyfile.new (репо)."""
    d = tmp_path / "srv"
    d.mkdir()
    fake = tmp_path / "bin"
    fake.mkdir()
    log = tmp_path / "docker.log"
    dk = fake / "docker"
    dk.write_text(f'#!/usr/bin/env bash\necho "$*" >> {log}\ncat >/dev/null 2>&1 || true\nexit 0\n')
    dk.chmod(dk.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}", CADDY_DIR=str(d))
    return d, env, log


def _run_sync(env):
    return subprocess.run(["bash", str(SYNC)], capture_output=True, text=True, env=env)


def test_sync_stops_before_replacing_when_server_file_was_edited_by_hand(sync_env):
    """Состояние прода после ручной правки: файл ≠ снимку прошлой выкладки. Выкладка кнопкой обязана СТАТЬ (FATAL) до подмены и до перезагрузки Caddy — ничего не откатывает и не ломает."""
    d, env, log = sync_env
    snap = "global\nremont-lab.online {\n\tbody\n}\n"
    hand = snap.replace("remont-lab.online {", "remont-lab.online, www.remont-lab.online, rem-lab.online, www.rem-lab.online {")
    (d / "Caddyfile.deployed").write_text(snap)
    (d / "Caddyfile").write_text(hand)
    (d / "Caddyfile.new").write_text(OLD.read_text(encoding="utf-8"))
    r = _run_sync(env)
    assert r.returncode == 1 and "правили руками" in r.stdout, (r.returncode, r.stdout, r.stderr)
    assert (d / "Caddyfile").read_text() == hand, "серверный файл не тронут"
    assert not log.exists() or "reload" not in log.read_text(), "Caddy не перезагружали"


def test_sync_installs_repo_file_once_the_hand_edit_is_adopted(sync_env):
    """Правка принята в репо (имена есть в `caddy/Caddyfile`) и снимок выровнен под серверный файл (`cp -p Caddyfile Caddyfile.deployed`, директор): репо-версия встаёт, Caddy перечитывает, снимок обновлён."""
    d, env, log = sync_env
    snap = "global\nremont-lab.online {\n\tbody\n}\n"
    hand = snap.replace("remont-lab.online {", "remont-lab.online, www.remont-lab.online, rem-lab.online, www.rem-lab.online {")
    repo = OLD.read_text(encoding="utf-8")
    (d / "Caddyfile").write_text(hand)
    (d / "Caddyfile.deployed").write_text(hand)           # выровнено директором
    (d / "Caddyfile.new").write_text(repo)
    ino = (d / "Caddyfile").stat().st_ino
    r = _run_sync(env)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert (d / "Caddyfile").read_text() == repo and (d / "Caddyfile.deployed").read_text() == repo
    assert (d / "Caddyfile").stat().st_ino == ino, "подмена в тот же inode (bind-монтирование): иначе Caddy не увидит файл"
    assert "reload" in log.read_text()
    names = {n for h in _blocks((d / "Caddyfile").read_text()) for n in _names(h)}
    assert {"rem-lab.online", "www.rem-lab.online"} <= names, "rem-lab с прода не пропал"


# ── настоящий Caddy ─────────────────────────────────────────────────────────────────────────────────────────────
def _docker_why():
    if os.environ.get("PREPUSH_NODB_LOG"):
        return "под prepush docker подменён — настоящий Caddy досчитать на pakardev"
    if subprocess.run(["which", "docker"], capture_output=True).returncode != 0:
        return "нет docker"
    return None if subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True).returncode == 0 else f"нет образа {IMAGE}"


@pytest.fixture
def need_docker():
    why = _docker_why()
    if why:
        pytest.skip(f"настоящий Caddy не проверен: {why}")


def _adapt(path: Path) -> dict:
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{path}:/etc/caddy/Caddyfile:ro", IMAGE, "caddy", "adapt", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout)


def test_live_old_file_validates_and_hosts_match_the_table(need_docker):
    """То же, что делает caddy-sync.sh до подмены (`caddy validate`) — на репо-версии; и по адаптированному конфигу: одно правило с двумя именами полного сайта, у каждого www — свой 301."""
    r = subprocess.run(["docker", "run", "--rm", "-i", IMAGE, "caddy", "validate", "--adapter", "caddyfile", "--config", "/dev/stdin"], input=OLD.read_text(encoding="utf-8"),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-600:]
    hosts = []
    for srv in _adapt(OLD)["apps"]["http"]["servers"].values():
        for rt in srv.get("routes", []):
            for m in rt.get("match", []):
                if "host" in m:
                    hosts.append(sorted(m["host"]))
    assert sorted(hosts) == [["rem-lab.online", "remont-lab.online"], ["www.rem-lab.online"], ["www.remont-lab.online"]], hosts
    assert sorted(h for hs in hosts for h in hs) == ["rem-lab.online", "remont-lab.online", "www.rem-lab.online", "www.remont-lab.online"], hosts


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.parametrize("path", ["/", "/try", "/try/abc?k=KEY&o=1", "/api/x?y=1"])
@pytest.mark.parametrize("www,apex", [("www.rem-lab.online", "rem-lab.online"), ("www.remont-lab.online", "remont-lab.online")])
def test_live_www_blocks_of_old_file_redirect_301_keeping_the_address(need_docker, tmp_path, www, apex, path):
    """Настоящий Caddy с блоком www ИЗ боевого файла: любой путь и запрос — 301 на основное имя целиком (ключ `?k=` не теряется)."""
    port = _free_port()
    body = _blocks(OLD.read_text(encoding="utf-8"))[www]
    conf = tmp_path / "Caddyfile.w"
    conf.write_text(f"{{\n\tauto_https off\n\tadmin off\n\thttp_port {port}\n}}\nhttp://{www}:{port} {{\n{body}}}\n")
    cname = f"prod-names-test-{uuid.uuid4().hex[:8]}"
    try:
        r = subprocess.run(["docker", "run", "-d", "--rm", "--name", cname, "--network", "host", "-v", f"{conf}:/etc/caddy/Caddyfile:ro", IMAGE, "caddy", "run", "--config", "/etc/caddy/Caddyfile",
                            "--adapter", "caddyfile"], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
                break
            except OSError:
                time.sleep(0.1)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", path, headers={"Host": f"{www}:{port}"})
        resp = c.getresponse()
        resp.read()
        assert resp.status == 301 and resp.getheader("Location") == f"https://{apex}{path}", (resp.status, resp.getheader("Location"))
    finally:
        subprocess.run(["docker", "rm", "-f", cname], capture_output=True)
