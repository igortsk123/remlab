"""tools/ops/taucloud.py (T-20261223-taucloud): опись, план переноса и план включения прокси — на ПОДМЕНЁННОМ HTTP (локальный сервер), настоящего Taucloud не зовём.
Главное: за все команды на сервер не ушло НИ ОДНОГО запроса, кроме GET; ключ не напечатан; без `--suho` команды плана не работают."""
from __future__ import annotations

import importlib.util
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("taucloud_tool", ROOT / "tools" / "ops" / "taucloud.py")
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)

KEY = "tc_SECRET_KEY_0123456789abcdef"
APEX, WWW = "remont-lab.online", "www.remont-lab.online"


def rec(name, typ, value, ttl=600, proxy=None):
    return {"name": name, "type": typ, "ttl": ttl, "disabled": False, "value": value, "proxy": proxy}


GOOD = {
    APEX: [rec(APEX, "A", "89.167.127.0"), rec(APEX, "NS", "ns.taucloud.ru", 14400), rec(APEX, "SOA", "{}", 900),
           rec(f"_dmarc.{APEX}", "TXT", T.DMARC, 3600), rec(WWW, "CNAME", APEX, 3600)],
    "rem-lab.online": [rec("rem-lab.online", "A", "89.167.127.0"), rec("rem-lab.online", "NS", "ns.taucloud.ru", 14400), rec("_dmarc.rem-lab.online", "TXT", T.DMARC, 3600),
                       rec("www.rem-lab.online", "CNAME", "rem-lab.online", 3600), rec("api.rem-lab.online", "A", "89.167.127.0", 300),
                       rec("ruapi.rem-lab.online", "A", "193.187.96.6", 300)],
}
SETTINGS = {"tlsMode": "terminate", "originScheme": "auto", "originPort": None, "proxyProtocol": False, "serveHttp": False, "extraPorts": []}
NODES = ["13.143.243.16", "5.180.47.168", "90.156.211.212"]


class Fake:
    """Подменённый Taucloud: хранит состояние зон и ВСЕ принятые запросы."""

    def __init__(self, zones):
        self.zones, self.log, self.proxied = zones, [], set()
        fake = self

        class H(BaseHTTPRequestHandler):
            def _go(self):
                fake.log.append((self.command, self.path, self.headers.get("Authorization")))
                p = self.path
                if self.command != "GET":
                    return self._send(405, {"error": {"code": "method", "message": "no"}})
                if p == "/api/ips-v4":
                    body = "\n".join(NODES + ["194.135.34.52"]).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.headers.get("Authorization") != f"Bearer {KEY}":
                    return self._send(401, {"error": {"code": "unauthorized", "message": "bad key"}})
                if p == "/api/v1/zones":
                    return self._send(200, {"data": {"zones": [{"name": z} for z in fake.zones]}})
                parts = p.split("/")  # ['', 'api', 'v1', 'zones', Z, 'records'|'names', N]
                z = parts[4] if len(parts) > 4 else ""
                if z not in fake.zones:
                    return self._send(403, {"error": {"code": "forbidden", "message": "zone"}})
                if parts[5] == "records":
                    return self._send(200, {"data": {"records": fake.zones[z]}})
                name = parts[6]
                mine = [dict(r, proxy=("on" if name in fake.proxied else None)) for r in fake.zones[z] if r["name"] == name]
                return self._send(200, {"data": {"name": name, "pending": False, "records": mine, "settings": SETTINGS, "protection": None}})

            def _send(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _go

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_port}/api/v1"

    def stop(self):
        self.srv.shutdown()


@pytest.fixture
def tok(tmp_path):
    p = tmp_path / "token"
    p.write_text(KEY + "\n")
    return str(p)


@pytest.fixture
def fake():
    made = []

    def make(zones):
        f = Fake(zones)
        made.append(f)
        return f

    yield make
    for f in made:
        f.stop()


def run(f, tok, *args, nodes=None):
    out, err = io.StringIO(), io.StringIO()
    import contextlib
    with contextlib.redirect_stderr(err):
        extra = ["--uzly-file", str(nodes)] if nodes else []
        rc = T.main([*args, "--base", f.base, "--token-file", tok, *extra], out=out)
    return rc, out.getvalue(), err.getvalue()


def test_opis_prints_records_and_names_and_never_the_key(fake, tok):
    f = fake({k: list(v) for k, v in GOOD.items()})
    rc, out, err = run(f, tok, "opis")
    assert rc == 0
    assert "== зона remont-lab.online: записей 5" in out and "== зона rem-lab.online: записей 6" in out
    assert "www.remont-lab.online · CNAME · remont-lab.online · ttl 3600" in out
    assert "TLS terminate, к нам auto" in out and "защита None" in out
    assert KEY not in out + err
    assert all(m == "GET" for m, _, _ in f.log) and f.log
    assert all(a == f"Bearer {KEY}" for m, p, a in f.log)


def test_perenos_when_everything_is_already_there(fake, tok):
    f = fake({k: list(v) for k, v in GOOD.items()})
    rc, out, _ = run(f, tok, "perenos", "--suho")
    assert rc == 0, out
    assert "СОЗДАТЬ" not in out and "РАСХОДИТСЯ" not in out and "итого к созданию/правке: 0" in out
    assert "есть     api.rem-lab.online · A · 89.167.127.0" in out


def test_perenos_lists_missing_and_differing_and_extra(fake, tok):
    zone = [rec(APEX, "A", "1.1.1.1"), rec(APEX, "NS", "ns.taucloud.ru", 14400), rec("old." + APEX, "A", "2.2.2.2")]
    f = fake({APEX: zone})
    rc, out, _ = run(f, tok, "perenos", "--suho", "--zona", APEX)
    assert rc == 1
    assert f"РАСХОДИТСЯ {APEX} · A: в Taucloud «1.1.1.1», по описи «89.167.127.0»" in out
    assert f"СОЗДАТЬ  POST /zones/{APEX}/records  {{name: {WWW}, type: CNAME, value: {APEX}, ttl: 3600}}" in out
    assert "СОЗДАТЬ  POST /zones/remont-lab.online/records  {name: _dmarc.remont-lab.online, type: TXT" in out
    assert f"лишняя   old.{APEX} · A · 2.2.2.2" in out and "итого к созданию/правке: 3" in out
    assert all(m == "GET" for m, _, _ in f.log)


def test_perenos_cname_trailing_dot_and_case_are_equal(fake, tok):
    zone = [dict(r) for r in GOOD[APEX]]
    zone[-1] = rec(WWW, "CNAME", "Remont-Lab.Online.", 3600)
    f = fake({APEX: zone})
    rc, out, _ = run(f, tok, "perenos", "--suho", "--zona", APEX)
    assert rc == 0 and "РАСХОДИТСЯ" not in out


def test_vkl_proxy_plan_steps_and_warnings(fake, tok):
    f = fake({APEX: list(GOOD[APEX])})
    rc, out, _ = run(f, tok, "vkl-proxy", "--suho", "--zona", APEX)
    assert rc == 1
    for n in (APEX, WWW):
        assert f'PUT /zones/{APEX}/names/{n}/origins  {{"origins": ["89.167.127.0"]}}' in out
        assert f'PUT /zones/{APEX}/names/{n}/proxy  {{"enabled": true}}' in out
        assert f'PUT /zones/{APEX}/names/{n}/whitelist  {{"enabled": true}}' in out
    assert "СУХОЙ ПРОГОН: в Taucloud ничего не пишется" in out
    assert "TLS-ALPN-01" in out and "customConn" in out and "TAUCLOUD_REAL_IP=1" in out
    assert all(m == "GET" for m, _, _ in f.log), f.log


def test_vkl_proxy_skips_already_proxied(fake, tok):
    f = fake({APEX: list(GOOD[APEX])})
    f.proxied = {APEX, WWW}
    rc, out, _ = run(f, tok, "vkl-proxy", "--suho", "--zona", APEX)
    assert f"(уже сделано) PUT /zones/{APEX}/names/{APEX}/proxy" in out
    assert "сейчас прокси ВКЛ" in out


def test_without_suho_nothing_is_sent(fake, tok):
    f = fake({APEX: list(GOOD[APEX])})
    for cmd in ("perenos", "vkl-proxy"):
        rc, out, err = run(f, tok, cmd)
        assert rc == 2 and "--suho" in err and out == ""
    assert f.log == []


def test_only_get_exists_in_the_client():
    assert [m for m in dir(T.Api) if not m.startswith("_")] == ["get"]
    src = (ROOT / "tools" / "ops" / "taucloud.py").read_text(encoding="utf-8")
    for banned in ('method="POST"', 'method="PUT"', 'method="PATCH"', 'method="DELETE"', "method='POST'", "method='PUT'", ".post(", ".put(", ".patch(", ".delete("):
        assert banned not in src, banned


def test_bad_key_and_missing_key_file(fake, tmp_path):
    f = fake({APEX: list(GOOD[APEX])})
    bad = tmp_path / "bad"
    bad.write_text("WRONG_KEY_xyz")
    rc, out, err = run(f, str(bad), "opis")
    assert rc == 3 and "HTTP 401" in err and "WRONG_KEY_xyz" not in out + err
    rc, out, err = run(f, str(tmp_path / "net-takogo"), "opis")
    assert rc == 3 and "ключ не прочитан" in err
    empty = tmp_path / "empty"
    empty.write_text("\n")
    assert run(f, str(empty), "opis")[0] == 3


def test_unknown_zone_is_refused_before_any_request(fake, tok):
    f = fake({APEX: list(GOOD[APEX])})
    rc, _, err = run(f, tok, "opis", "--zona", "evil.example")
    assert rc == 2 and "неизвестная зона" in err and f.log == []


def test_uzly_compares_open_list_with_file(fake, tok, tmp_path):
    f = fake({})
    nodes = tmp_path / "nodes.txt"
    nodes.write_text("# список\n13.143.243.16\n5.180.47.168\n8.8.8.8\n")
    rc, out, _ = run(f, tok, "uzly", nodes=nodes)
    assert rc == 1
    assert "НОВЫЙ узел (нет в файле): 194.135.34.52" in out and "НОВЫЙ узел (нет в файле): 90.156.211.212" in out
    assert "узла больше нет у Taucloud: 8.8.8.8" in out
    assert "TAUCLOUD_NODES (через пробел): 13.143.243.16 5.180.47.168 90.156.211.212 194.135.34.52" in out
    assert all(a is None for _, _, a in f.log)  # открытый список — без ключа


def test_uzly_matches_repo_file_format(fake, tok):
    f = fake({})
    rc, out, _ = run(f, tok, "uzly")  # файл из репо: у него другой состав — расхождение, но формат читается
    assert rc in (0, 1) and "узлов Taucloud сейчас: 4" in out
