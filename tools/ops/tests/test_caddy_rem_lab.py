"""Z101 · Д1: `caddy/Caddyfile.rem-lab` — новый прод «только /try» (rem-lab.online, www, remont-lab.online, api., ruapi.): список «разрешено», всё прочее — 404.
Источник истины — таблица `caddy/rem-lab-matrix.json` (хост × метод × путь → ответ). Здесь она проверяется НАСТОЯЩИМ Caddy (образ `caddy:2.8-alpine`, тот же, что на проде): конфиг
берётся из репозитория как есть, меняются только адреса сайтов (http://имя:порт), три «сервиса» за ним (app, draft, mesh — маленькие HTTP-серверы, называют себя в заголовке) и корень
файлов `/srv` (временная папка). Ни прод, ни боевые данные не трогаются.
Проверено: каждый путь Д1 открыт и идёт в нужный сервис, а `/`, `/lab`, старое демо, `/api/internal` и все прочие закрытые — 404; метод вне списка — 404; редиректы (www, зеркало, `/` → /try);
заслон Next-Action; очередь `_queue` закрыта; три мутации конфига (дыра в последнем `handle`, лишний путь, снятая очередь) ловятся таблицей.
Без Docker/образа проверки с настоящим Caddy пропускаются (SKIPPED — не «зелёный», досчитать на pakardev: `docker image inspect caddy:2.8-alpine`).
Запуск: ~/venvs/ci-ops/bin/python -m pytest tools/ops/tests/test_caddy_rem_lab.py"""
from __future__ import annotations

import http.client
import json
import re
import shutil
import socket
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CADDY = ROOT / "caddy"
FILE = CADDY / "Caddyfile.rem-lab"
SNIPPET = CADDY / "ruapi.snippet.caddy"
MATRIX = json.loads((CADDY / "rem-lab-matrix.json").read_text(encoding="utf-8"))
HOSTS: dict[str, str] = MATRIX["hosts"]
CASES: list[dict] = MATRIX["cases"]
IMAGE = "caddy:2.8-alpine"
MARKERS = {"DEMO-IMG": ("demo/img/a.jpg"), "DEMO-SPRITE": ("demo/topsprites/t.png"), "DEMO-INDEX": ("demo/index.html"), "RT-GLB": ("test/rt/x.glb"),
           "SHARE": ("test/share/abc/index.html"), "FRAMES": ("test/share/frames/a.jpg"), "SHOTS": "test/share/shots.json", "SHSRC": "test/share/src/x.jpg"}
# файлы, которые Caddy отдавать НЕ должен (проверяют, что закрытое закрыто, а не просто нечем отвечать)
TRAPS = {"test/share/_queue/x.json": "TRAP-QUEUE", "test/try-pokaz/index.html": "TRAP-POKAZ", "test/buildup/index.html": "TRAP-BUILDUP", "test/index.html": "TRAP-TEST", "demo.html": "TRAP-DEMO"}


# ── что открыто по Д1 (независимый список: если из таблицы пропадёт строка, этот тест покажет) ───────────────────────────
D1_OPEN = [  # (хост, метод, путь, куда)
    ("site", "GET", "/try", "app"), ("site", "GET", "/try/abc", "app"), ("site", "GET", "/try/abc/tour", "app"), ("site", "POST", "/api/trial", "app"),
    ("site", "GET", "/api/trial/abc/photos", "app"), ("site", "POST", "/api/trial/worker/claim", "app"), ("site", "GET", "/api/health", "app"),
    ("site", "GET", "/_next/static/chunks/a.js", "app"), ("site", "GET", "/icon.png", "app"), ("site", "GET", "/apple-icon.png", "app"),
    ("site", "GET", "/demo/img/a.jpg", "static:DEMO-IMG"), ("site", "GET", "/rt/x.glb", "static:RT-GLB"),
    ("site", "GET", "/privacy", "app"), ("site", "GET", "/terms", "app"), ("site", "GET", "/cookies", "app"),
    ("site", "GET", "/manager", "app"), ("site", "GET", "/api/manager", "app"), ("site", "POST", "/api/manager/sends", "app"), ("site", "GET", "/api/sends/abc", "app"),
    ("site", "POST", "/api/sends/abc/event", "app"), ("site", "GET", "/test/share/abc/", "static:SHARE"),
    ("site", "GET", "/api/collections/abc", "app"), ("site", "POST", "/api/collections", "app"), ("site", "PATCH", "/api/collections/abc", "app"), ("site", "POST", "/api/events", "app"),
    ("site", "GET", "/api/draft/paid", "draft"),
    ("mirror", "POST", "/api/leads/tg-admin", "app"), ("mirror", "POST", "/api/manager-bot", "app"), ("mirror", "POST", "/api/pay/yookassa/webhook", "app"),
    ("mirror", "GET", "/manager", "app"), ("mirror", "GET", "/api/sends/abc", "app"), ("mirror", "GET", "/test/share/abc/", "static:SHARE"), ("mirror", "POST", "/mesh-sink/x", "mesh"),
    ("api", "GET", "/manager", "app"), ("api", "GET", "/api/manager", "app"), ("api", "GET", "/api/sends/abc", "app"), ("api", "GET", "/test/share/abc/", "static:SHARE"),
    ("api", "POST", "/mesh-sink/x", "mesh"), ("api", "POST", "/api/leads/tg-admin", "app"), ("api", "POST", "/api/manager-bot", "app"),
    ("site", "POST", "/api/render/frame", "draft"), ("site", "GET", "/api/job", "draft"), ("site", "GET", "/api/apartments/flat-215", "app"),
    ("api", "POST", "/api/trial", "app"), ("api", "GET", "/api/health", "app"), ("api", "POST", "/api/leads/tg-client", "app"), ("api", "POST", "/api/pay/yookassa/webhook", "app"),
    ("api", "GET", "/embed/p/f", "app"), ("api", "GET", "/embed.js", "app"), ("api", "GET", "/try/abc/tour", "app"), ("api", "GET", "/demo/img/a.jpg", "static:DEMO-IMG"),
    ("ru", "GET", "/try/abc/tour", "app"), ("ru", "GET", "/embed.js", "app"), ("ru", "POST", "/api/render/frame", "draft"),
]
D1_CLOSED = [  # должны быть 404 (хост, метод, путь)
    ("site", "GET", "/lab"), ("site", "GET", "/calc"), ("site", "GET", "/test/buildup"), ("site", "GET", "/demo"), ("site", "GET", "/api/internal/share-request"),
    ("site", "POST", "/api/internal/share-request"), ("site", "GET", "/test/share/_queue/x.json"), ("site", "GET", "/api/events"), ("site", "GET", "/api/draft"),
    # решение директора (раздел Е, ❓5): ПРИЁМНОЕ — вебхуки, заявки, бот менеджеров, ЮKassa, мешей — НЕ на основном имени
    ("site", "POST", "/api/leads/tg-admin"), ("site", "POST", "/api/leads/tg-client"), ("site", "POST", "/api/manager-bot"), ("site", "POST", "/api/pay/yookassa/webhook"),
    ("site", "POST", "/mesh-sink/x"),
    # платное и «шлёт людям» страница /demo/ зовёт, но не открыто нигде (❓6)
    ("site", "POST", "/api/warm"), ("site", "POST", "/api/render"), ("site", "POST", "/api/render/cycles"), ("site", "POST", "/api/share"),
    ("mirror", "GET", "/test/share/_queue/x.json"), ("api", "GET", "/test/share/_queue/x.json"),
    ("api", "GET", "/"), ("api", "GET", "/try/abc"), ("api", "GET", "/privacy"), ("api", "GET", "/api/ru-proba"),
    ("ru", "GET", "/"), ("ru", "GET", "/try/abc"), ("ru", "POST", "/api/trial"), ("ru", "POST", "/api/leads/tg-admin"), ("ru", "GET", "/api/internal/x"),
    ("mirror", "GET", "/lab"),
]


def test_matrix_is_well_formed():
    assert set(HOSTS) == {"site", "www", "mirror", "api", "ru"}
    seen = set()
    for c in CASES:
        assert c["host"] in HOSTS and c["method"] in ("GET", "HEAD", "POST", "PATCH", "PUT", "DELETE") and c["path"].startswith("/") and c.get("src"), c
        assert re.fullmatch(r"app|draft|mesh|404|403|static:[A-Z-]+|redir:30[12]:\S+", c["x"]), c
        key = (c["host"], c["method"], c["path"], json.dumps(c.get("headers", {}), sort_keys=True))
        assert key not in seen, f"повтор строки таблицы: {key}"
        seen.add(key)
        if c["x"].startswith("static:"):
            assert c["x"].split(":", 1)[1] in MARKERS, c


def test_matrix_covers_every_d1_path():
    rows = {(c["host"], c["method"], c["path"]): c["x"] for c in CASES if not c.get("headers")}
    for host, method, path, x in D1_OPEN:
        assert rows.get((host, method, path)) == x, f"в таблице нет открытого пути Д1: {host} {method} {path} → {x} (есть: {rows.get((host, method, path))})"
    for host, method, path in D1_CLOSED:
        assert rows.get((host, method, path)) == "404", f"в таблице нет закрытого пути: {host} {method} {path} → 404 (есть: {rows.get((host, method, path))})"


def test_ruapi_block_is_the_generated_snippet_verbatim():
    cf, snippet = FILE.read_text(encoding="utf-8"), SNIPPET.read_text(encoding="utf-8")
    a, b = cf.index("# >>> ruapi\n") + len("# >>> ruapi\n"), cf.index("# <<< ruapi\n")
    assert cf[a:b] == snippet, "блок ruapi разошёлся со сниппетом: node tools/ops/ruapi-paths.mjs --write"
    assert "import site_common" in snippet


def test_file_shape_every_site_ends_in_404_and_old_site_is_not_in_it():
    cf = FILE.read_text(encoding="utf-8")
    blocks = re.findall(r"^([a-z0-9.-]+) \{\n(.*?)^\}\n", cf, re.M | re.S)
    names = [n for n, _ in blocks]
    assert names == ["rem-lab.online", "www.rem-lab.online", "remont-lab.online", "api.rem-lab.online", "ruapi.rem-lab.online"], names
    for name, body in blocks:
        if name.startswith("www."):
            continue
        assert body.rstrip().endswith('handle {\n\t\trespond "Не найдено" 404\n\t}'), f"{name}: последним должен быть закрывающий handle"
    imports = {n: re.findall(r"^\timport (site_webhooks|site_mesh|site_demo_calls|site_manager)$", b, re.M) for n, b in blocks}
    # решение директора (раздел Е, ❓5): приёмное (вебхуки, заявки, бот менеджеров, ЮKassa, мешей) — только api. и зеркало; запросы страницы /demo/ и кабинет менеджера — везде, где открыта /demo/
    assert sorted(imports["rem-lab.online"]) == ["site_demo_calls", "site_manager"], imports["rem-lab.online"]
    for n in ("remont-lab.online", "api.rem-lab.online"):
        assert sorted(imports[n]) == ["site_demo_calls", "site_manager", "site_mesh", "site_webhooks"], n
    assert imports["ruapi.rem-lab.online"] == []
    code = "\n".join(l for l in cf.splitlines() if not l.lstrip().startswith("#"))
    for banned in ("/lab", "/calc", "/estimates", "/api/calc", "/api/lab", "/api/trace", "/test/*", "/test/buildup", "browse", "reverse_proxy imagor", "/api/warm", "/api/share", "/api/render/cycles", "/api/etazhi"):
        assert banned not in code, f"в новом проде не должно быть: {banned}"
    # открыто точечно (запросы страницы /demo/): только POST /api/events и GET /api/draft/paid; весь /api/draft* и /api/render* — нет
    assert re.findall(r"/api/draft\S*", code) == ["/api/draft/paid"], re.findall(r"/api/draft\S*", code)
    assert re.findall(r"/api/events\S*", code) == ["/api/events"] and "method POST\n\t\tpath /api/events" in code
    assert sorted(set(re.findall(r"/api/render\S*", code))) == ["/api/render/frame"], "из /api/render* открыт только /api/render/frame"
    # боевой файл не тронут и не знает про новый
    assert "rem-lab.online" not in (CADDY / "Caddyfile").read_text(encoding="utf-8").replace("remont-lab.online", "")


def test_tour_requests_from_code_are_all_open():
    """Д5: список запросов тура — по коду `lib/trial/tour.ts` (`tourTarget`) и `tour-page.ts` (пропуск песочницы): всё, что тур зовёт, открыто на основном имени; чужого нет."""
    tour = (ROOT / "lib/trial/tour.ts").read_text(encoding="utf-8")
    page = (ROOT / "lib/trial/tour-page.ts").read_text(encoding="utf-8")
    # 1) страницы и файлы тура — всё под /try/<id>/tour…; общие картинки — редирект на /demo/img|topsprites; модели — /rt
    assert "url: `/demo/${rel}`" in tour and "(img|topsprites)" in tour
    # 2) ручки, которые песочница пропускает: только /api/trial/<id>/…, кадр, ход рендера и карточка квартиры
    paths = re.findall(r"`/api/[a-z/]+(?:\$\{id\}[a-z/-]*)?`", page)
    allowed_prefix = ("/api/trial/${id}/", "/api/render/frame", "/api/job", "/api/etazhi/dorabotka")
    for p in paths:
        assert p.strip("`").startswith(allowed_prefix) or p.strip("`").startswith("/api/apartments/"), f"песочница пропускает неожиданный путь {p}"
    for mid in ("rebuild", "listing", "photo", "photos", "room-edit", "opening-edit", "confirm", "dorabotka", "nekorrektna", "pulse", "edits", "rebuild-status"):
        assert f"/api/trial/${{id}}/{mid}`" in page, mid
    on_site = {(c["method"], c["path"]): c["x"] for c in CASES if c["host"] == "site" and not c.get("headers")}
    for m, p, x in [("GET", "/try/abc/tour", "app"), ("GET", "/try/abc/tour/demo-data.json", "app"), ("GET", "/try/abc/tour/lib/scene.0123456789ab.js", "app"), ("GET", "/try/abc/tour/img/a.jpg", "app"),
                    ("GET", "/try/abc/tour/photos/0123456789abcdef.jpg", "app"), ("GET", "/demo/img/a.jpg", "static:DEMO-IMG"), ("GET", "/demo/topsprites/t.png", "static:DEMO-SPRITE"),
                    ("GET", "/rt/x.glb", "static:RT-GLB"), ("POST", "/api/trial/abc/photo", "app"), ("GET", "/api/trial/abc/photos", "app"), ("POST", "/api/trial/abc/pulse", "app"),
                    ("POST", "/api/render/frame", "draft"), ("GET", "/api/job", "draft"), ("GET", "/api/apartments/flat-215", "app")]:
        assert on_site.get((m, p)) == x, f"запрос тура не открыт на основном имени: {m} {p}"


# запросы страницы `/demo/` (её код — `tools/scout/flat215-demo/index.html`, тур берёт её же): литерал пути из кода → какие (метод, путь) он порождает.
# Добавился новый абсолютный запрос в странице — тест красный, пока его не внесли сюда (открыть) или в WITHHELD (сознательно закрыть).
DEMO_CALLS: dict[str, list[tuple[str, str]]] = {
    "/api/trial/": [("GET", "/api/trial/abc/photos"), ("POST", "/api/trial/abc/photo"), ("POST", "/api/trial/abc/rebuild"), ("POST", "/api/trial/abc/listing"), ("POST", "/api/trial/abc/dorabotka")],
    "/api/apartments/": [("GET", "/api/apartments/flat-215")],
    "/api/apartments": [],  # упоминание в комментарии страницы (строка 10972), запроса нет
    "/api/sends/": [("GET", "/api/sends/abc"), ("POST", "/api/sends/abc/event")],
    "/api/collections": [("GET", "/api/collections?ids=a,b"), ("POST", "/api/collections")],
    "/api/collections/": [("GET", "/api/collections/abc"), ("PATCH", "/api/collections/abc")],
    "/api/events": [("POST", "/api/events")],
    "/api/draft/paid": [("GET", "/api/draft/paid")],
    "/api/render/frame": [("POST", "/api/render/frame")],
    "/api/job": [("GET", "/api/job")],
    "/test/share/shots.json": [("GET", "/test/share/shots.json")],
    "/test/share/src/": [("GET", "/test/share/src/x.jpg")],
}
# страница зовёт, но это стоит денег или шлёт сообщения людям — сознательно НЕ открыто (вопрос ❓6 директору); пока слова владельца нет, остаются 404 на всех именах
DEMO_WITHHELD = {"/api/warm": "POST", "/api/render": "POST", "/api/render/cycles": "POST", "/api/share": "POST",
                 # ручка страницы СОТНИ владельца (`/test/<имя>/…`, строки 29–50 страницы; на /demo/ и в /try её нет): на проде закрыта, при 404 страница берёт demo-data.json как есть
                 "/api/etazhi/dorabotka": "GET"}
MANAGER_CALLS: dict[str, tuple[str, str]] = {"/api/manager": ("GET", "/api/manager"), "/api/manager/sends": ("POST", "/api/manager/sends"), "/api/manager/sends/": ("POST", "/api/manager/sends/x")}


def _row(host: str, method: str, path: str) -> str | None:
    return next((c["x"] for c in CASES if (c["host"], c["method"], c["path"]) == (host, method, path) and not c.get("headers")), None)


def _is_open(x: str | None) -> bool:
    return x is not None and x not in ("404", "403") and not x.startswith("redir:")


def _literals(src: str, pattern: str) -> set[str]:
    return set(re.findall(r"""[\'"`](""" + pattern + r"""[A-Za-z0-9_/.\-]*)""", src.replace("\\/", "/")))


def test_demo_page_requests_are_open_where_the_page_is():
    """Решение директора по ❓5: каждый запрос страницы /demo/ (по её коду) открыт на каждом имени, где открыта сама /demo/ (основное, зеркало, api.); платное и «шлёт людям» — закрыто на всех."""
    src = (ROOT / "tools/scout/flat215-demo/index.html").read_text(encoding="utf-8")
    lits = _literals(src, r"/(?:api|test/share)/")
    unknown = sorted(l for l in lits if l not in DEMO_CALLS and l not in DEMO_WITHHELD)
    assert unknown == [], f"страница /demo/ зовёт путь, по которому в проде нет решения (открыть — в DEMO_CALLS и в Caddyfile.rem-lab; закрыть — в DEMO_WITHHELD): {unknown}"
    gone = sorted(k for k in list(DEMO_CALLS) + list(DEMO_WITHHELD) if k not in lits)
    assert gone == [], f"в таблице есть запрос, которого в странице больше нет (убрать): {gone}"
    page_hosts = [h for h in HOSTS if _is_open(_row(h, "GET", "/demo/img/a.jpg"))]
    assert {"site", "mirror", "api"} <= set(page_hosts), page_hosts
    for host in ("site", "mirror", "api"):
        for lit, calls in DEMO_CALLS.items():
            for method, path in calls:
                assert _is_open(_row(host, method, path)), f"{host}: запрос страницы /demo/ закрыт или не в таблице: {method} {path}"
    for host in HOSTS:
        for path, method in DEMO_WITHHELD.items():
            assert _row(host, method, path) in ("404", None), f"{host}: платное {method} {path} открыто без слова владельца"
    for host in ("site", "mirror", "api"):
        for path, method in DEMO_WITHHELD.items():
            assert _row(host, method, path) == "404", f"{host}: нет строки «закрыто» для {method} {path}"


def test_manager_page_requests_are_open_where_the_page_is():
    """Страница /manager (components/manager/ManagerPage.tsx) и её запросы — на основном имени, зеркале и api.; приёмное (бот менеджеров, вебхуки) — нет."""
    src = (ROOT / "components/manager/ManagerPage.tsx").read_text(encoding="utf-8")
    lits = _literals(src, r"/api/manager")
    assert lits and lits <= set(MANAGER_CALLS), f"страница менеджера зовёт новый путь: {sorted(lits - set(MANAGER_CALLS))}"
    for host in ("site", "mirror", "api"):
        assert _is_open(_row(host, "GET", "/manager")), f"{host}: страница /manager закрыта"
        for method, path in MANAGER_CALLS.values():
            assert _is_open(_row(host, method, path)), f"{host}: запрос страницы /manager закрыт: {method} {path}"
    for path in ("/api/manager-bot", "/api/leads/tg-admin", "/api/pay/yookassa/webhook"):
        assert _row("site", "POST", path) == "404", path
        assert _is_open(_row("api", "POST", path)) and _is_open(_row("mirror", "POST", path)), path


# ── настоящий Caddy ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _docker_ready() -> str | None:
    if not shutil.which("docker"):
        return "docker не найден"
    r = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, text=True)
    return None if r.returncode == 0 else f"нет образа {IMAGE} (docker pull {IMAGE})"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _service(name: str):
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

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.name = f"rem-lab-caddy-test-{uuid.uuid4().hex[:8]}"
        self.srv = tmp / "srv"
        for rel, mark in {**{v: k for k, v in MARKERS.items()}, **TRAPS}.items():
            p = self.srv / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(mark)
        self.svc = {n: _service(n) for n in ("app", "draft", "mesh")}
        self.port = _free_port()

    def render(self, text: str) -> str:
        t = re.sub(r"\A\{.*?^\}\n", f"{{\n\tauto_https off\n\tadmin off\n\thttp_port {self.port}\n}}\n", text, count=1, flags=re.S | re.M)
        t = re.sub(r"^([a-z0-9.-]+) \{$", lambda m: f"http://{m.group(1)}:{self.port} {{", t, flags=re.M)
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


def judge(case: dict, status: int, hdr: dict, body: str) -> str | None:
    """None — ответ как в таблице; иначе строка с расхождением."""
    x, who = case["x"], f'{case["host"]} {case["method"]} {case["path"]}'
    if x in ("app", "draft", "mesh"):
        if status != 200 or hdr.get("x-upstream") != x:
            return f"{who}: ждали {x}, пришло {status} {hdr.get('x-upstream')}"
        if case["method"] != "HEAD" and "up" in case and f" {case['up']}" not in body:
            return f"{who}: сервис увидел {body!r}, ждали путь {case['up']}"
    elif x.startswith("static:"):
        if status != 200 or x.split(":", 1)[1] not in body or "x-upstream" in hdr:
            return f"{who}: ждали файл {x}, пришло {status} {body[:40]!r}"
    elif x in ("404", "403"):
        if status != int(x) or "x-upstream" in hdr or "TRAP" in body:
            return f"{who}: ждали {x}, пришло {status} {hdr.get('x-upstream') or body[:40]!r}"
    elif x.startswith("redir:"):
        _, code, loc = x.split(":", 2)
        want = loc.replace("{path}", case["path"])
        if status != int(code) or hdr.get("location") != want:
            return f"{who}: ждали {code} → {want}, пришло {status} → {hdr.get('location')}"
    return None


def run_matrix(tmp: Path, text: str, cases=CASES) -> list[str]:
    st = Stand(tmp)
    try:
        st.start(text)
        bad = [m for c in cases for m in [judge(c, *st.ask(c))] if m]
    finally:
        st.stop()
        for s in st.svc.values():
            s.shutdown()
    return bad


@pytest.fixture(scope="module")
def need_docker():
    why = _docker_ready()
    if why:
        pytest.skip(f"настоящий Caddy не проверен: {why}")


def test_real_caddy_validates_the_file(need_docker, tmp_path):
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{FILE}:/etc/caddy/Caddyfile:ro", IMAGE, "caddy", "validate", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"],
                       capture_output=True, text=True)
    assert r.returncode == 0 and "Valid configuration" in r.stderr + r.stdout, r.stderr[-800:]


def test_real_caddy_answers_exactly_as_the_matrix(need_docker, tmp_path):
    bad = run_matrix(tmp_path, FILE.read_text(encoding="utf-8"))
    assert bad == [], f"{len(bad)} расхождений с таблицей:\n" + "\n".join(bad[:25])


def _load_checker():
    import importlib.util
    spec = importlib.util.spec_from_file_location("rem_lab_matrix_check", ROOT / "tools/ops/rem-lab-matrix-check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_live_checker_agrees_on_the_stand_and_flags_a_hole(need_docker, tmp_path, capsys):
    """Д5: скрипт живой сверки на том же стенде: зелёный на верном файле, красный (код 1) на файле с дырой."""
    chk = _load_checker()
    txt = FILE.read_text(encoding="utf-8")
    for body, want in ((txt, 0), (_mut(txt, "@legal path /privacy /terms /cookies", "@legal path /privacy /terms /cookies /lab"), 1)):
        st = Stand(tmp_path)
        try:
            st.start(body)
            rc = chk.main([f"http://127.0.0.1:{st.port}"])
        finally:
            st.stop()
            for s in st.svc.values():
                s.shutdown()
        out = capsys.readouterr().out
        assert rc == want, out[-600:]
        if want:
            assert "/lab" in out


def test_live_checker_skips_post_for_production(need_docker, tmp_path, capsys):
    chk = _load_checker()
    st = Stand(tmp_path)
    try:
        st.start(FILE.read_text(encoding="utf-8"))
        assert chk.main([f"http://127.0.0.1:{st.port}", "--bez-post"]) == 0
    finally:
        st.stop()
        for s in st.svc.values():
            s.shutdown()
    assert f"/{len(CASES)}" not in capsys.readouterr().out  # POST-строки не посчитаны


def _mut(text: str, old: str, new: str) -> str:
    assert text.count(old) >= 1, old
    return text.replace(old, new, 1)


def test_mutation_open_tail_of_main_site_is_caught(need_docker, tmp_path):
    """Последний handle основного сайта вместо 404 проксирует всё в app — таблица обязана это заметить (/lab, /calc, …)."""
    txt = FILE.read_text(encoding="utf-8")
    a = txt.index("rem-lab.online {\n")
    end = txt.index('\thandle {\n\t\trespond "Не найдено" 404\n\t}\n', a)
    bad = run_matrix(tmp_path, txt[:end] + "\treverse_proxy remlab-app:3000\n" + txt[end + len('\thandle {\n\t\trespond "Не найдено" 404\n\t}\n'):])
    assert any("/lab" in b for b in bad) and any("/calc" in b for b in bad), bad[:5]


def test_mutation_extra_path_and_dropped_queue_guard_are_caught(need_docker, tmp_path):
    txt = _mut(FILE.read_text(encoding="utf-8"), "@legal path /privacy /terms /cookies", "@legal path /privacy /terms /cookies /lab /lab/*")
    bad = run_matrix(tmp_path, txt)
    assert any("/lab" in b for b in bad), bad[:5]
    txt2 = _mut(FILE.read_text(encoding="utf-8"), "@sharequeue path /test/share/_queue /test/share/_queue/*", "@sharequeue path /test/share/_nothing")
    bad2 = run_matrix(tmp_path, txt2)
    assert any("_queue" in b for b in bad2), bad2[:5]


def test_mutation_webhooks_back_on_main_site_are_caught(need_docker, tmp_path):
    txt = _mut(FILE.read_text(encoding="utf-8"), "\t# приёмное (вебхуки, заявки, /api/manager-bot, ЮKassa, /mesh-sink/*) здесь НЕ подключено — только `api.` и зеркало", "\timport site_webhooks\n\timport site_mesh")
    bad = run_matrix(tmp_path, txt)
    assert any("site POST /api/pay/yookassa/webhook" in b for b in bad) and any("site POST /mesh-sink/x" in b for b in bad), bad[:5]


def test_mutation_demo_page_calls_dropped_from_main_site_are_caught(need_docker, tmp_path):
    """Если с основного имени снять запросы страницы /demo/ (подборки, события) или кабинет менеджера — таблица красная."""
    txt = FILE.read_text(encoding="utf-8")
    a = txt.index("rem-lab.online {\n")
    cut = txt.index("\timport site_demo_calls\n\timport site_manager\n", a)
    bad = run_matrix(tmp_path, txt[:cut] + txt[cut + len("\timport site_demo_calls\n\timport site_manager\n"):])
    assert any("site POST /api/collections" in b for b in bad) and any("site GET /manager" in b for b in bad) and any("site GET /api/sends/abc" in b for b in bad), bad[:5]


def test_mutation_old_demo_page_alias_is_caught(need_docker, tmp_path):
    txt = _mut(FILE.read_text(encoding="utf-8"), "\t# главная — старый калькулятор", "\tredir /demo /demo/ 301\n\t# главная — старый калькулятор")
    bad = run_matrix(tmp_path, txt)
    assert any("/demo" in b for b in bad), bad[:5]
