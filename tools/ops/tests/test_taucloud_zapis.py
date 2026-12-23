"""tools/ops/taucloud_zapis.py (T-20261223-taucloud): proxy-vkl / proxy-vykl — ОДНО имя за вызов, по умолчанию сухо, с `--da` пишет и ведёт hod.txt «было → стало» с командой отката.
На ПОДМЕНЁННОМ HTTP (локальный сервер): настоящего Taucloud не зовём."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "ops"))
_spec = importlib.util.spec_from_file_location("taucloud_tool2", ROOT / "tools" / "ops" / "taucloud.py")
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)
import taucloud_zapis as Z  # noqa: E402

KEY = "tc_SECRET_KEY_0123456789abcdef"
Z1, Z2 = "remont-lab.online", "rem-lab.online"
WWW2, APEX2 = "www.rem-lab.online", "rem-lab.online"


def rec(name, typ, value):
    return {"name": name, "type": typ, "ttl": 600, "disabled": False, "value": value, "proxy": None}


ZONES = {
    Z1: [rec(Z1, "A", "89.167.127.0"), rec(f"www.{Z1}", "CNAME", Z1)],
    Z2: [rec(APEX2, "A", "89.167.127.0"), rec(WWW2, "CNAME", APEX2), rec("api.rem-lab.online", "A", "89.167.127.0"), rec("ruapi.rem-lab.online", "A", "193.187.96.6")],
}


class Fake:
    def __init__(self):
        self.log, self.proxy, self.pending_left, self.fail = [], {}, {}, {}
        fake = self

        class H(BaseHTTPRequestHandler):
            def _go(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                fake.log.append((self.command, self.path, body, self.headers.get("Authorization")))
                if self.headers.get("Authorization") != f"Bearer {KEY}":
                    return self._send(401, {"error": {"code": "unauthorized", "message": "bad key"}})
                parts = self.path.split("/")  # ['', 'api', 'v1', 'zones', Z, 'records'|'names', N, sub?]
                z = parts[4]
                if self.command == "GET":
                    if parts[5] == "records":
                        return self._send(200, {"data": {"records": ZONES[z]}})
                    name = parts[6]
                    left = fake.pending_left.get(name, 0)
                    if left > 0:
                        fake.pending_left[name] = left - 1
                    recs = [dict(r, proxy=fake.proxy.get(name)) for r in ZONES[z] if r["name"] == name]
                    return self._send(200, {"data": {"name": name, "pending": left > 0, "records": recs, "settings": {}, "protection": None}})
                name, sub = parts[6], parts[7]
                if name in fake.fail:
                    code, err = fake.fail[name]
                    return self._send(code, {"error": {"code": err, "message": "no"}})
                st = fake.proxy.get(name) or {"enabled": False, "origins": []}
                if sub == "origins":
                    st["origins"] = body["origins"]
                    fake.proxy[name] = st if st["enabled"] else st
                elif sub == "proxy":
                    st["enabled"] = body["enabled"]
                    fake.proxy[name] = st if st["enabled"] else None
                    if body["enabled"]:
                        fake.pending_left[name] = fake.pending_left.get(name, 0)
                return self._send(200, {"data": {"ok": True}})

            def _send(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            do_GET = do_PUT = do_POST = do_PATCH = do_DELETE = _go

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_port}/api/v1"

    def puts(self):
        return [(p, b) for m, p, b, _ in self.log if m == "PUT"]


@pytest.fixture
def fake():
    f = Fake()
    yield f
    f.srv.shutdown()


@pytest.fixture
def tok(tmp_path):
    p = tmp_path / "token"
    p.write_text(KEY + "\n")
    return str(p)


@pytest.fixture
def hod(tmp_path):
    return tmp_path / "hod.txt"


def run(f, tok, hod, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = T.main([*args, "--base", f.base, "--token-file", tok, "--hod", str(hod)], out=out)
    return rc, out.getvalue(), err.getvalue()


def test_dry_run_is_default_and_writes_nothing(fake, tok, hod):
    rc, out, err = run(fake, tok, hod, "proxy-vkl", "--imya", WWW2)
    assert rc == 0 and "СУХО: PUT /zones/rem-lab.online/names/www.rem-lab.online/proxy" in out and "ничего не отправлено" in out
    assert fake.puts() == [] and not hod.exists()
    assert all(m == "GET" for m, *_ in fake.log)


def test_vkl_one_put_hod_line_with_rollback(fake, tok, hod):
    rc, out, err = run(fake, tok, hod, "proxy-vkl", "--imya", WWW2, "--da")
    assert rc == 0, (out, err)
    assert fake.puts() == [(f"/api/v1/zones/{Z2}/names/{WWW2}/proxy", {"enabled": True})]
    line = hod.read_text(encoding="utf-8").splitlines()
    assert "прокси: выкл → прокси: ВКЛ" in line[0] and f"откат: python3 tools/ops/taucloud.py proxy-vykl --imya {WWW2} --da" in line[0]
    assert "итог: прокси ВКЛ" in line[1] and len(line) == 2
    assert KEY not in out + err + hod.read_text(encoding="utf-8")


def test_vykl_is_the_rollback(fake, tok, hod):
    run(fake, tok, hod, "proxy-vkl", "--imya", WWW2, "--da")
    rc, out, _ = run(fake, tok, hod, "proxy-vykl", "--imya", WWW2, "--da")
    assert rc == 0 and fake.puts()[-1] == (f"/api/v1/zones/{Z2}/names/{WWW2}/proxy", {"enabled": False})
    assert "прокси: ВКЛ → прокси: выкл" in hod.read_text(encoding="utf-8") and fake.proxy.get(WWW2) is None


def test_already_in_state_writes_nothing(fake, tok, hod):
    rc, out, _ = run(fake, tok, hod, "proxy-vykl", "--imya", WWW2, "--da")
    assert rc == 0 and "уже выкл" in out and fake.puts() == [] and not hod.exists()
    run(fake, tok, hod, "proxy-vkl", "--imya", WWW2, "--da")
    n = len(fake.puts())
    rc, out, _ = run(fake, tok, hod, "proxy-vkl", "--imya", WWW2, "--da")
    assert rc == 0 and "уже ВКЛ" in out and len(fake.puts()) == n


def test_direct_names_unknown_zone_and_missing_record_refused_before_any_write(fake, tok, hod):
    for imya in ("api.rem-lab.online", "ruapi.rem-lab.online"):
        rc, out, _ = run(fake, tok, hod, "proxy-vkl", "--imya", imya, "--da")
        assert rc == 2 and "прямое имя" in out
    rc, out, _ = run(fake, tok, hod, "proxy-vkl", "--imya", "example.com", "--da")
    assert rc == 2 and "не из наших зон" in out
    rc, out, _ = run(fake, tok, hod, "proxy-vkl", "--imya", "net.rem-lab.online", "--da")
    assert rc == 2 and "нет записи" in out
    assert fake.puts() == [] and not hod.exists()


def test_imya_required_and_only_one_name(fake, tok, hod):
    assert run(fake, tok, hod, "proxy-vkl")[0] == 2
    assert run(fake, tok, hod, "proxy-vkl", "--imya", APEX2, "--zona", Z2)[0] == 2
    assert fake.log == []


def test_origin_is_a_separate_write_with_its_own_line(fake, tok, hod):
    rc, out, _ = run(fake, tok, hod, "proxy-vkl", "--imya", WWW2, "--origin", "89.167.127.0", "--da")
    assert rc == 0
    assert [b for _, b in fake.puts()] == [{"origins": ["89.167.127.0"]}, {"enabled": True}]
    lines = hod.read_text(encoding="utf-8").splitlines()
    assert "origins: None → origins: ['89.167.127.0']" in lines[0] and "прежних origins не было" in lines[0]
    assert "прокси: выкл → прокси: ВКЛ" in lines[1]


@pytest.mark.parametrize("args", [["--origin", "не-адрес"], ["--origin", "2a02::1"]])
def test_bad_origin_refused(fake, tok, hod, args):
    rc, out, _ = run(fake, tok, hod, "proxy-vkl", "--imya", WWW2, *args, "--da")
    assert rc == 2 and fake.puts() == []
    rc, out, _ = run(fake, tok, hod, "proxy-vykl", "--imya", WWW2, "--origin", "89.167.127.0", "--da")
    assert rc == 2 and "только для proxy-vkl" in out


def test_api_error_is_logged_and_exit_3(fake, tok, hod):
    fake.fail[WWW2] = (403, "WHITELIST_PAYWALL")
    rc, out, _ = run(fake, tok, hod, "proxy-vkl", "--imya", WWW2, "--da")
    assert rc == 3 and "WHITELIST_PAYWALL" in out
    assert "НЕ УДАЛОСЬ" in hod.read_text(encoding="utf-8") and KEY not in out + hod.read_text(encoding="utf-8")


def test_hod_unwritable_means_nothing_is_sent(fake, tok, tmp_path):
    bad = tmp_path / "каталог"
    bad.mkdir()
    rc, out, _ = run(fake, tok, bad, "proxy-vkl", "--imya", WWW2, "--da")
    assert rc == 3 and "журнал" in out and fake.puts() == []


def test_waits_for_certificate_then_ok_and_gives_up(fake, hod):
    api = Z.ZapisApi(fake.base, KEY)
    sleeps = []
    fake.pending_left[WWW2] = 3
    out = io.StringIO()
    rc = Z.izmenit(api, "proxy-vkl", WWW2, list(ZONES), True, None, hod, out, zhdat=30, spat=sleeps.append)
    assert rc == 0 and sleeps and "ждали" in out.getvalue()
    fake.proxy.clear()
    fake.pending_left[WWW2] = 999
    out = io.StringIO()
    rc = Z.izmenit(api, "proxy-vkl", WWW2, list(ZONES), True, None, hod, out, zhdat=9, spat=lambda s: None)
    assert rc == 3 and "не дошло до конца" in out.getvalue()


def test_bad_key_is_exit_3_and_not_leaked(fake, tmp_path, hod):
    p = tmp_path / "bad"
    p.write_text("tc_WRONG_KEY\n")
    rc, out, err = run(fake, str(p), hod, "proxy-vkl", "--imya", WWW2, "--da")
    assert rc == 3 and "tc_WRONG_KEY" not in out + err and fake.puts() == []


def test_read_only_tool_still_has_no_write_methods():
    assert [m for m in dir(T.Api) if not m.startswith("_")] == ["get"]
    src = (ROOT / "tools" / "ops" / "taucloud.py").read_text(encoding="utf-8")
    for banned in ('method="PUT"', 'method="POST"', ".put(", ".post("):
        assert banned not in src, banned
    # запись — только в модуле записи и только PUT одного поля (proxy/origins)
    zsrc = (ROOT / "tools" / "ops" / "taucloud_zapis.py").read_text(encoding="utf-8")
    assert "POST" not in zsrc.replace("«", "") and "DELETE" not in zsrc and "PATCH" not in zsrc
