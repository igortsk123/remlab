"""T-20261223-taucloud: Caddy за узлами Taucloud. Блок `servers { trusted_proxies static {$TAUCLOUD_NODES:192.0.2.1/32} }` в обоих Caddyfile (боевой и новый прод):
по умолчанию доверять нечем (адрес из TEST-NET-1) — Caddy ЗАМЕНЯЕТ X-Forwarded-For адресом соединения, как было; со списком узлов — цепочка от узла сохраняется и адрес узла
дописывается в конец (приложение читает её справа: `lib/ratelimit/taucloud.ts`). Проверяет НАСТОЯЩИЙ Caddy (`caddy:2.8-alpine`, как на проде); нет Docker/образа — SKIPPED (досчитать на pakardev).
Запуск: ~/venvs/ci-ops/bin/python -m pytest tools/ops/tests/test_caddy_taucloud.py"""
from __future__ import annotations

import http.client
import importlib.util
import json
import os
import re
import socket
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FILES = {"Caddyfile": ROOT / "caddy" / "Caddyfile", "Caddyfile.rem-lab": ROOT / "caddy" / "Caddyfile.rem-lab"}
IMAGE = "caddy:2.8-alpine"
NODES_FILE = ROOT / "caddy" / "taucloud-nodes.txt"
BLOCK = re.compile(r"^\tservers \{\n\t\ttrusted_proxies static \{\$TAUCLOUD_NODES:192\.0\.2\.1/32\}\n\t\}\n", re.M)


def _docker_why():
    if os.environ.get("PREPUSH_NODB_LOG"):
        return "под prepush docker подменён — настоящий Caddy досчитать на pakardev"
    r = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, text=True) if subprocess.run(["which", "docker"], capture_output=True).returncode == 0 else None
    return None if r is not None and r.returncode == 0 else f"нет docker или образа {IMAGE}"


@pytest.fixture
def need_docker():
    why = _docker_why()
    if why:
        pytest.skip(f"настоящий Caddy не проверен: {why}")


def test_both_caddyfiles_carry_the_same_switch_block():
    for name, p in FILES.items():
        text = p.read_text(encoding="utf-8")
        assert len(BLOCK.findall(text)) == 1, f"{name}: блок servers/trusted_proxies должен быть ровно один и с запасным адресом TEST-NET-1"
        head = text[: text.index("\n}\n", text.index("acme_ca")) + 1]
        assert BLOCK.search(head), f"{name}: блок должен стоять в ГЛОБАЛЬНЫХ настройках (первые фигурные скобки)"


def test_nodes_file_is_a_clean_ipv4_list():
    lines = [x.strip() for x in NODES_FILE.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    assert len(lines) >= 10 and len(set(lines)) == len(lines)
    for x in lines:
        assert re.fullmatch(r"(\d{1,3}\.){3}\d{1,3}", x) and all(int(o) <= 255 for o in x.split(".")), x


def _adapt(path: Path, env: dict | None = None) -> dict:
    cmd = ["docker", "run", "--rm", "-v", f"{path}:/etc/caddy/Caddyfile:ro"]
    for k, v in (env or {}).items():
        cmd += ["-e", f"{k}={v}"]
    r = subprocess.run(cmd + [IMAGE, "caddy", "adapt", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout)


def _ranges(conf: dict) -> list[list[str]]:
    return [s["trusted_proxies"]["ranges"] for s in conf["apps"]["http"]["servers"].values() if "trusted_proxies" in s]


@pytest.mark.parametrize("name", list(FILES))
def test_adapt_default_trusts_nobody_real(need_docker, name):
    rs = _ranges(_adapt(FILES[name]))
    assert rs and all(r == ["192.0.2.1/32"] for r in rs), rs


@pytest.mark.parametrize("name", list(FILES))
def test_adapt_with_nodes_trusts_exactly_them(need_docker, name):
    nodes = [x.strip() for x in NODES_FILE.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    rs = _ranges(_adapt(FILES[name], {"TAUCLOUD_NODES": " ".join(nodes)}))
    assert rs and all(r == nodes for r in rs), rs


# ── живой Caddy: что уходит приложению в X-Forwarded-For ─────────────────────────────────────────────
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Echo(BaseHTTPRequestHandler):
    def do_GET(self):
        body = (self.headers.get("X-Forwarded-For") or "-").encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _xff_seen_by_app(tmp: Path, env: dict | None, sent: str | None) -> str:
    """Поднять Caddy с ГЛОБАЛЬНЫМ блоком из боевого файла, спросить с 127.0.0.1 (сеть host: Caddy видит соединение с 127.0.0.1) и вернуть X-Forwarded-For, дошедший до «приложения»."""
    up = ThreadingHTTPServer(("127.0.0.1", 0), _Echo)
    threading.Thread(target=up.serve_forever, daemon=True).start()
    port = _free_port()
    block = BLOCK.search(FILES["Caddyfile"].read_text(encoding="utf-8")).group(0)
    conf = tmp / "Caddyfile.t"
    conf.write_text(f"{{\n\tauto_https off\n\tadmin off\n\thttp_port {port}\n{block}}}\nhttp://t:{port} {{\n\treverse_proxy 127.0.0.1:{up.server_port}\n}}\n")
    name = f"taucloud-caddy-test-{uuid.uuid4().hex[:8]}"
    cmd = ["docker", "run", "-d", "--rm", "--name", name, "--network", "host", "-v", f"{conf}:/etc/caddy/Caddyfile:ro"]
    for k, v in (env or {}).items():
        cmd += ["-e", f"{k}={v}"]
    try:
        r = subprocess.run(cmd + [IMAGE, "caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
                break
            except OSError:
                time.sleep(0.1)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/", headers={"Host": f"t:{port}", **({"X-Forwarded-For": sent} if sent else {})})
        return c.getresponse().read().decode()
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        up.shutdown()


# ── www.remont-lab.online → 301 на апекс (отдельное имя у DNS/Taucloud) ─────────────────────────────────
WWW_BLOCK = re.compile(r"^www\.remont-lab\.online \{\n\tredir https://remont-lab\.online\{uri\} 301\n(?:\t#[^\n]*\n)?(?P<log>\tlog \{\n.*?^\t\}\n)\}\n", re.M | re.S)
FIRST_LOG = re.compile(r"^\tlog \{\n.*?^\t\}\n", re.M | re.S)


@pytest.mark.parametrize("name", list(FILES))
def test_www_block_is_in_both_caddyfiles_once(name):
    text = FILES[name].read_text(encoding="utf-8")
    assert len(WWW_BLOCK.findall(text)) == 1 and text.count("www.remont-lab.online {") == 1, name


@pytest.mark.parametrize("name", list(FILES))
def test_www_block_has_the_same_access_log_as_the_main_site(name):
    """Журнал у www — копия журнала основного имени (те же вырезанные ключи и маски адреса), иначе на www в журнал попали бы ключи."""
    text = FILES[name].read_text(encoding="utf-8")
    assert WWW_BLOCK.search(text).group("log") == FIRST_LOG.search(text).group(0), name
    for h in ("X-Manager-Key", "X-Partner-Key", "X-Internal-Token", "X-Trace-Token", "X-Telegram-Bot-Api-Secret-Token", "X-Trial-Own-Key", "Referer"):
        assert f"request>headers>{h} delete" in WWW_BLOCK.search(text).group("log"), (name, h)


@pytest.mark.parametrize("name", list(FILES))
@pytest.mark.parametrize("path", ["/", "/try", "/try/abc?k=KEY&o=1", "/api/x?y=1"])
def test_live_www_redirects_301_to_apex_keeping_the_address(need_docker, tmp_path, name, path):
    """Настоящий Caddy с блоком ИЗ файла: любой путь и запрос уходят 301 на апекс целиком (ключ `?k=` не теряется)."""
    port = _free_port()
    block = WWW_BLOCK.search(FILES[name].read_text(encoding="utf-8")).group(0).replace("www.remont-lab.online {", f"http://www.remont-lab.online:{port} {{")
    conf = tmp_path / "Caddyfile.w"
    conf.write_text(f"{{\n\tauto_https off\n\tadmin off\n\thttp_port {port}\n}}\n{block}")
    cname = f"taucloud-www-test-{uuid.uuid4().hex[:8]}"
    try:
        r = subprocess.run(["docker", "run", "-d", "--rm", "--name", cname, "--network", "host", "-v", f"{conf}:/etc/caddy/Caddyfile:ro", IMAGE, "caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
                break
            except OSError:
                time.sleep(0.1)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", path, headers={"Host": f"www.remont-lab.online:{port}", "X-Forwarded-For": "1.2.3.4", "X-Real-IP": "5.6.7.8", "X-Manager-Key": "SECRETKEY123", "Referer": "https://x.test/?k=SECRET"})
        resp = c.getresponse()
        resp.read()
        assert resp.status == 301 and resp.getheader("Location") == f"https://remont-lab.online{path}", (resp.status, resp.getheader("Location"))
        time.sleep(0.5)
        lg = subprocess.run(["docker", "logs", cname], capture_output=True, text=True)
        line = next((json.loads(x) for x in (lg.stdout + lg.stderr).splitlines() if x.startswith("{") and '"request"' in x and '"status":301' in x.replace(" ", "")), None)
        assert line, lg.stdout + lg.stderr  # журнал у www есть: по нему смотрим живую пробу (адрес соединения и заголовки)
        hd = line["request"]["headers"]
        assert hd["X-Forwarded-For"] == ["1.2.3.4"] and hd["X-Real-Ip"] == ["5.6.7.8"], hd  # без доверенных узлов цепочку Caddy заменяет адресом соединения; здесь видно, что заголовки доходят в журнал
        assert "X-Manager-Key" not in hd and "Referer" not in hd, hd
        assert "SECRETKEY123" not in (lg.stdout + lg.stderr) and "SECRET\"" not in (lg.stdout + lg.stderr)
    finally:
        subprocess.run(["docker", "rm", "-f", cname], capture_output=True)


def test_live_default_replaces_header_with_connection_address(need_docker, tmp_path):
    """Выключено (по умолчанию): что бы клиент ни прислал, приложение получает адрес соединения — как было."""
    assert _xff_seen_by_app(tmp_path, None, "9.9.9.9") == "127.0.0.1"
    assert _xff_seen_by_app(tmp_path, None, None) == "127.0.0.1"


def test_live_peer_not_in_list_is_still_replaced(need_docker, tmp_path):
    """Список есть, но соединение пришло не от узла — подделка заголовка с улицы не проходит."""
    assert _xff_seen_by_app(tmp_path, {"TAUCLOUD_NODES": "5.180.47.168 87.228.32.93"}, "9.9.9.9") == "127.0.0.1"


def test_live_peer_is_a_node_header_kept_and_node_appended(need_docker, tmp_path):
    """Соединение от узла: цепочка сохранена, адрес узла дописан в конец — приложение берёт человека справа от узлов."""
    assert _xff_seen_by_app(tmp_path, {"TAUCLOUD_NODES": "127.0.0.1/32"}, "9.9.9.9") == "9.9.9.9, 127.0.0.1"
    assert _xff_seen_by_app(tmp_path, {"TAUCLOUD_NODES": "127.0.0.1"}, "6.6.6.6, 9.9.9.9") == "6.6.6.6, 9.9.9.9, 127.0.0.1"


# ── журнал: ключи-ссылки из адреса вырезаются в КАЖДОМ блоке log обоих Caddyfile (директор 23.12: у ?k= в Caddyfile дыра; новый блок без фильтра — красный) ─────────────────────
def _log_blocks(text: str) -> list[str]:
    """Все директивы `log` файла (на любой вложенности): от строки `log {` до строки `}` с тем же отступом. Директива `log` без тела — тоже блок (без фильтра)."""
    lines = text.split("\n")
    out = []
    i = 0
    while i < len(lines):
        m = re.match(r"^(\s*)log(\s*\{)?\s*$", lines[i])
        if m:
            if not m.group(2):
                out.append(lines[i])
            else:
                j = i + 1
                while not re.match(rf"^{m.group(1)}\}}\s*$", lines[j]):
                    j += 1
                out.append("\n".join(lines[i:j + 1]))
                i = j
        i += 1
    return out


URI_RE = re.compile(r'request>uri regexp "(?P<re>[^"]+)" "(?P<to>[^"]+)"')
KEY32 = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"  # 32 знака, как у ключа ссылки
KEY22 = "abcdefghijklmnopqrstuv"
LOG_CASES = [
    (f"/try/x?k={KEY32}", "/try/x?k=…"),
    (f"/try/x?a=1&k={KEY32}&b=2", "/try/x?a=1&k=…&b=2"),
    (f"/p?o={KEY32}", "/p?o=…"),
    (f"/p?s={KEY32}", "/p?s=…"),
    (f"/p?s={KEY22}", "/p?s=…"),
    (f"/try/{KEY22}", "/try/…"),
    (f"/try/{KEY32}/more", "/try/…/more"),
    (f"/api/trial/{KEY32}", "/api/trial/…"),
    (f"/api/trial/worker/{KEY32}", "/api/trial/worker/…"),
    (f"/api/sends/{KEY32}", "/api/sends/…"),
    (f"/api/collections/{KEY32}", "/api/collections/…"),
    # номер заказа партнёра (план partner-api-01 § «Журналы»): 22 знака `randomJobId`
    (f"/api/partner/v1/plans/{KEY22}", "/api/partner/v1/plans/…"),
    (f"/api/partner/v1/plans/{KEY22}/vector?format=svg", "/api/partner/v1/plans/…/vector?format=svg"),
    ("/api/partner/v1/plans", "/api/partner/v1/plans"),
    ("/api/partner/v1/limit", "/api/partner/v1/limit"),
]
ALL_LOG_BLOCKS = [(n, i, b) for n, p in FILES.items() for i, b in enumerate(_log_blocks(p.read_text(encoding="utf-8")))]


def test_log_blocks_are_found_in_both_files():
    for n in FILES:
        assert sum(1 for x in ALL_LOG_BLOCKS if x[0] == n) >= 2, (n, "ожидаем блоки log: основное имя и www — нашли меньше; поиск блоков сломан или блок ушёл")


@pytest.mark.parametrize("name,idx,block", ALL_LOG_BLOCKS, ids=[f"{n}#{i}" for n, i, _ in ALL_LOG_BLOCKS])
def test_every_log_block_masks_link_keys_in_uri(name, idx, block):
    """Каждый блок `log`: есть фильтр адреса, он вырезает ?s= ?k= ?o= любой длины от 22 знаков и 22+ после /try/, /api/trial/…; заголовки с ключами и Referer — удалены."""
    m = URI_RE.search(block)
    assert m, f"{name} #{idx}: в блоке log нет `request>uri regexp` — ключи ссылок попадут в журнал\n{block}"
    rx = re.compile(m.group("re"))
    for src, want in LOG_CASES:
        assert rx.sub(m.group("to").replace("${1}", r"\1"), src) == want, (name, idx, src)
    for h in ("X-Manager-Key", "X-Partner-Key", "X-Internal-Token", "X-Trace-Token", "X-Telegram-Bot-Api-Secret-Token", "X-Trial-Own-Key", "Referer", "Authorization"):
        assert f"request>headers>{h} delete" in block, (name, idx, h)


def test_uri_regexp_is_one_and_the_same_everywhere():
    found = {(n, i): URI_RE.search(b).group("re") for n, i, b in ALL_LOG_BLOCKS if URI_RE.search(b)}
    assert len(set(found.values())) == 1, found


@pytest.mark.parametrize("name,idx,block", ALL_LOG_BLOCKS, ids=[f"{n}#{i}" for n, i, _ in ALL_LOG_BLOCKS])
def test_live_every_log_block_masks_link_keys(need_docker, tmp_path, name, idx, block):
    """Настоящий Caddy с блоком log ИЗ файла: адрес с ключом выходит в журнал с «…»."""
    port = _free_port()
    conf = tmp_path / "Caddyfile.l"
    conf.write_text(f"{{\n\tauto_https off\n\tadmin off\n\thttp_port {port}\n}}\nhttp://x.test:{port} {{\n{block}\n\trespond \"ok\" 200\n}}\n")
    cname = f"taucloud-log-test-{uuid.uuid4().hex[:8]}"
    paths = [f"/try/x?k={KEY32}", f"/p?o={KEY32}", f"/p?s={KEY32}", f"/try/{KEY22}", f"/api/trial/{KEY32}", f"/api/partner/v1/plans/{KEY22}/vector"]
    try:
        r = subprocess.run(["docker", "run", "-d", "--rm", "--name", cname, "--network", "host", "-v", f"{conf}:/etc/caddy/Caddyfile:ro", IMAGE, "caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
                break
            except OSError:
                time.sleep(0.1)
        for path in paths:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("GET", path, headers={"Host": f"x.test:{port}", "X-Manager-Key": "SECRETKEY123", "Referer": "https://x.test/?k=REFSECRET", "Authorization": "Bearer PARTNERSECRET"})
            c.getresponse().read()
        time.sleep(0.5)
        lg = subprocess.run(["docker", "logs", cname], capture_output=True, text=True)
        out = lg.stdout + lg.stderr
        assert out.count('"request"') >= len(paths), out
        for secret in (KEY32, KEY22, "SECRETKEY123", "REFSECRET", "PARTNERSECRET"):
            assert secret not in out, (name, idx, secret)
        assert "…" in out
    finally:
        subprocess.run(["docker", "rm", "-f", cname], capture_output=True)
