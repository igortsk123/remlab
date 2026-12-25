#!/usr/bin/env python3
"""Z101 · Д5: стенд нового прода на pakardev — настоящий Caddy (образ `caddy:2.8-alpine`, как на проде) с файлом `caddy/Caddyfile.rem-lab` ИЗ РЕПОЗИТОРИЯ, а за ним три «сервиса»-заглушки
(app, draft, mesh — каждая в ответе называет себя заголовком `X-Upstream` и показывает, какой путь получила) и папка файлов (`/srv/demo`, `/srv/test/rt`, `/srv/test/share`) с метками.
Меняется только то, что нельзя оставить: адреса сайтов (`http://имя:порт`), порт, выключены TLS и admin, а `remlab-app:3000`, `draft:8099`, `mesh-receiver:8770` заменены на локальные заглушки.
Ни прод, ни боевые данные, ни сеть наружу не задействованы; контейнер сети `host`, слушает только 127.0.0.1-заглушки и свой порт.

  python3 tools/ops/rem_lab_stand.py                       # поднять стенд, сверить с таблицей `caddy/rem-lab-matrix.json`, погасить; код 0 — всё совпало
  python3 tools/ops/rem_lab_stand.py --podrobno            # то же, с полным списком «что открыто / что закрыто» по каждому имени
  python3 tools/ops/rem_lab_stand.py --derzhat --port 18791  # поднять и держать (Ctrl+C — погасить), чтобы гонять `rem-lab-matrix-check.py http://127.0.0.1:18791` руками
Стенд не заменяет проверку «живая цепочка /try» (Д5) с настоящим приложением и воркером — он проверяет только то, что отвечает Caddy и куда он направляет запрос.
"""
from __future__ import annotations

import argparse
import http.client
import importlib.util
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CADDYFILE = ROOT / "caddy" / "Caddyfile.rem-lab"
MATRIX = json.loads((ROOT / "caddy" / "rem-lab-matrix.json").read_text(encoding="utf-8"))
HOSTS: dict[str, str] = MATRIX["hosts"]
IMAGE = "caddy:2.8-alpine"
# метка файла → где лежит в /srv (тело файла = метка; по ней таблица узнаёт, что ответил Caddy, а не «сервис»)
MARKERS = {"DEMO-IMG": "demo/img/a.jpg", "DEMO-SPRITE": "demo/topsprites/t.png", "DEMO-INDEX": "demo/index.html", "RT-GLB": "test/rt/x.glb", "PILOT-GLB": "test/mesh-pilot10/x/model.glb",
           "SHARE": "test/share/abc/index.html", "FRAMES": "test/share/frames/a.jpg", "SHOTS": "test/share/shots.json", "SHSRC": "test/share/src/x.jpg"}
# файлы, которые Caddy отдавать НЕ должен (проверяют, что закрытое закрыто, а не просто нечем отвечать)
TRAPS = {"test/share/_queue/x.json": "TRAP-QUEUE", "test/try-pokaz/index.html": "TRAP-POKAZ", "test/buildup/index.html": "TRAP-BUILDUP", "test/index.html": "TRAP-TEST", "demo.html": "TRAP-DEMO"}


def docker_ready() -> str | None:
    """None — можно; иначе причина."""
    if not shutil.which("docker"):
        return "docker не найден"
    r = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, text=True)
    return None if r.returncode == 0 else f"нет образа {IMAGE} (docker pull {IMAGE})"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def service(name: str):
    class H(BaseHTTPRequestHandler):
        def _go(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            body = f"UP:{name} {self.command} {self.path}".encode()
            self.send_response(200)
            self.send_header("X-Upstream", name)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        do_GET = do_POST = do_HEAD = do_PUT = do_PATCH = do_DELETE = _go

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class Stand:
    """Caddy в Docker с конфигом из репозитория (адреса сайтов, сервисы и корень файлов подменены) + подставные app/draft/mesh."""

    def __init__(self, tmp: Path, port: int | None = None):
        self.tmp = tmp
        self.name = f"rem-lab-caddy-test-{uuid.uuid4().hex[:8]}"
        self.srv = tmp / "srv"
        for rel, mark in {**{v: k for k, v in MARKERS.items()}, **TRAPS}.items():
            p = self.srv / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(mark)
        self.svc = {n: service(n) for n in ("app", "draft", "mesh")}
        self.port = port or free_port()

    def render(self, text: str) -> str:
        t = re.sub(r"\A\{.*?^\}\n", f"{{\n\tauto_https off\n\tadmin off\n\thttp_port {self.port}\n}}\n", text, count=1, flags=re.S | re.M)
        # имя сайта или список «a, b» (боевой: remont-lab.online, rem-lab.online — 24.12): каждое имя → http://имя:порт
        t = re.sub(r"^([a-z0-9.-]+(?:, [a-z0-9.-]+)*) \{$", lambda m: ", ".join(f"http://{h}:{self.port}" for h in m.group(1).split(", ")) + " {", t, flags=re.M)
        for real, n in (("remlab-app:3000", "app"), ("draft:8099", "draft"), ("mesh-receiver:8770", "mesh")):
            t = t.replace(real, f"127.0.0.1:{self.svc[n].server_port}")
        return t

    def start(self, text: str):
        conf = self.tmp / f"Caddyfile.{self.name}"
        conf.write_text(self.render(text))
        r = subprocess.run(["docker", "run", "-d", "--rm", "--name", self.name, "--network", "host", "-v", f"{conf}:/etc/caddy/Caddyfile:ro", "-v", f"{self.srv}:/srv:ro",
                            IMAGE, "caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.3).close()
                return
            except OSError:
                time.sleep(0.1)
        logs = subprocess.run(["docker", "logs", self.name], capture_output=True, text=True)
        raise AssertionError(f"Caddy не поднялся: {logs.stdout[-800:]}{logs.stderr[-800:]}")

    def stop(self):
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)
        for s in self.svc.values():
            s.shutdown()

    def ask(self, case: dict):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": HOSTS[case["host"]], **case.get("headers", {})}
        body = b"{}" if case["method"] in ("POST", "PATCH", "PUT") else None
        if body:
            h["Content-Type"] = "application/json"
        c.request(case["method"], case["path"], body=body, headers=h)
        r = c.getresponse()
        data = r.read().decode("utf-8", "replace")
        out = (r.status, {k.lower(): v for k, v in r.getheaders()}, data)
        c.close()
        return out


def _checker():
    spec = importlib.util.spec_from_file_location("rem_lab_matrix_check", ROOT / "tools/ops/rem-lab-matrix-check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, help="порт стенда (по умолчанию свободный)")
    ap.add_argument("--derzhat", action="store_true", help="поднять и держать до Ctrl+C, сверку не гонять")
    ap.add_argument("--podrobno", action="store_true", help="печатать каждую строку таблицы с ответом")
    a = ap.parse_args(argv)
    why = docker_ready()
    if why:
        print(f"стенд не поднят: {why}", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="rem-lab-stand-") as tmp:
        st = Stand(Path(tmp), a.port)
        try:
            st.start(CADDYFILE.read_text(encoding="utf-8"))
            base = f"http://127.0.0.1:{st.port}"
            print(f"стенд: {base} (Caddy {IMAGE}, файл {CADDYFILE.relative_to(ROOT)}; app/draft/mesh — заглушки)")
            if a.derzhat:
                print(f"держу; сверка вручную: python3 tools/ops/rem-lab-matrix-check.py {base}  (Ctrl+C — погасить)")
                try:
                    while True:
                        time.sleep(3600)
                except KeyboardInterrupt:
                    return 0
            return _checker().main([base] + (["--podrobno"] if a.podrobno else []))
        finally:
            st.stop()


if __name__ == "__main__":
    sys.exit(main())
