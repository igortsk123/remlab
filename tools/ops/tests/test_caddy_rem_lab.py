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
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CADDY = ROOT / "caddy"
FILE = CADDY / "Caddyfile.rem-lab"
SNIPPET = CADDY / "ruapi.snippet.caddy"
MATRIX = json.loads((CADDY / "rem-lab-matrix.json").read_text(encoding="utf-8"))
HOSTS: dict[str, str] = MATRIX["hosts"]
CASES: list[dict] = MATRIX["cases"]
def _load_stand():
    import importlib.util
    spec = importlib.util.spec_from_file_location("rem_lab_stand", ROOT / "tools/ops/rem_lab_stand.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_S = _load_stand()
IMAGE, MARKERS, TRAPS, Stand, _docker_ready = _S.IMAGE, _S.MARKERS, _S.TRAPS, _S.Stand, _S.docker_ready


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
    assert set(HOSTS) == {"site", "www", "wwwm", "mirror", "api", "ru"}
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
    assert names == ["rem-lab.online", "www.rem-lab.online", "www.remont-lab.online", "remont-lab.online", "api.rem-lab.online", "ruapi.rem-lab.online"], names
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
    # боевой файл не знает про НОВЫЙ прод: ни api., ни ruapi. (с 24.12 в нём есть rem-lab.online и www.rem-lab.online как имена полного сайта — таблица имён: test_caddy_prod_names.py)
    old = (CADDY / "Caddyfile").read_text(encoding="utf-8")
    assert "api.rem-lab.online" not in old and "ruapi.rem-lab.online" not in old


# ── СЖАТИЕ — ТОЛЬКО gzip (Z114, владелец TG 4507/4508, директор ❓9 23.12) ───────────────────────────────────────────────────────
# zstd Caddy отдаёт страницу одним куском: пока он не пришёл целиком, браузеру нечего показать (из РФ — пустая страница без названия).
# Защита от возврата: в обоих Caddyfile (боевой и новый прод) zstd нет нигде вне комментариев; каждое `encode` — ровно `encode gzip`.
def _szhatie_oshibki(text: str) -> list[str]:
    """Нарушения правила «только gzip» в тексте Caddyfile: zstd в любой директиве (encode, encode { … }, precompressed), encode не gzip, encode нет вовсе."""
    code = [(n, l.split("#", 1)[0].strip()) for n, l in enumerate(text.splitlines(), 1)]
    code = [(n, l) for n, l in code if l]
    bad = [f"строка {n}: zstd — «{l}»" for n, l in code if re.search(r"\bzstd\b", l, re.I)]
    enc = [(n, l) for n, l in code if re.match(r"encode\b", l)]
    bad += [f"строка {n}: «{l}» — ждали «encode gzip»" for n, l in enc if l != "encode gzip"]
    if not enc:
        bad.append("нет ни одного encode — страницы уйдут несжатыми")
    return bad


@pytest.mark.parametrize("name", ["Caddyfile", "Caddyfile.rem-lab"])
def test_compression_is_gzip_only_no_zstd(name):
    assert _szhatie_oshibki((CADDY / name).read_text(encoding="utf-8")) == [], name


@pytest.mark.parametrize("old,new", [
    ("\tencode gzip\n", "\tencode zstd gzip\n"),                       # как было до Z114
    ("\tencode gzip\n", "\tencode gzip zstd\n"),                       # другой порядок
    ("\tencode gzip\n", "\tencode {\n\t\tzstd\n\t\tgzip 5\n\t}\n"),    # блочная форма
    ("\tencode gzip\n", "\tencode gzip\n\tencode zstd\n"),             # второй encode
    ("precompressed br gzip", "precompressed zstd br gzip"),           # заранее сжатые .zst
    ("\tencode gzip\n", "\n"),                                         # сжатие снято вовсе
])
@pytest.mark.parametrize("name", ["Caddyfile", "Caddyfile.rem-lab"])
def test_compression_check_catches_zstd_back(name, old, new):
    text = (CADDY / name).read_text(encoding="utf-8")
    assert text.count(old) == 1, (name, old)
    assert _szhatie_oshibki(text.replace(old, new)), f"{name}: мутация «{new.strip()}» не поймана"
    # комментарий со словом zstd — не нарушение (пояснение о причине стоит над encode)
    assert _szhatie_oshibki(text.replace(old, old + "\t# zstd не ставить\n")) == []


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


def test_demo_3d_static_is_open_where_the_page_is():
    """Z131 (стенд 25.12): 3D в /demo берёт картинки по абсолютному пути — текстуры (`materials.json` baseUrl), растения (`plants.json` base), небо
    (`PANORAMA` в demo-scene.ts), вид из окна (`public/scene/views`). На закрытом имени Caddy их не было — 3D без текстур, неба и вида из окна, а
    тест сверял только `/api/` и `/test/share/`. Каждый такой префикс из кода/данных обязан иметь открытую строку GET в таблице на основном имени, зеркале и api."""
    prefixes = {
        json.loads((ROOT / "data/flat3d/materials.json").read_text(encoding="utf-8"))["baseUrl"],
        json.loads((ROOT / "data/flat3d/plants.json").read_text(encoding="utf-8"))["base"],
        re.search(r'PANORAMA\s*=\s*"(/[^"]*/)[^"/]+"', (ROOT / "lib/viewer3d/demo-scene.ts").read_text(encoding="utf-8")).group(1),
        "/scene/views/",
        re.search(r'MESH_BASE\s*=[^"]*"(/[^"]*/)"', (ROOT / "lib/configurator/mesh-url.ts").read_text(encoding="utf-8")).group(1),
        re.search(r'ktx2Path:\s*"(/[^"]*/)"', (ROOT / "lib/viewer3d/viewer.ts").read_text(encoding="utf-8")).group(1),
    }
    assert all(p.startswith("/") and p.endswith("/") for p in prefixes), prefixes
    assert (ROOT / "public/scene/views").is_dir() and (ROOT / "public/flat3d/materials").is_dir()
    for host in ("site", "mirror", "api"):
        for pref in sorted(prefixes):
            ok = [c for c in CASES if c["host"] == host and c["method"] == "GET" and c["path"].startswith(pref) and _is_open(c["x"])]
            assert ok, f"{host}: картинки 3D-сцены /demo по {pref} закрыты или не в таблице (Caddyfile.rem-lab, @scene3d + rem-lab-matrix.json)"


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


# ── настоящий Caddy: стенд — общий с `tools/ops/rem_lab_stand.py` ──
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
    return bad


@pytest.fixture(scope="module")
def need_docker():
    if os.environ.get("PREPUSH_NODB_LOG"):   # под prepush docker подменён стражем — образ не зовём (иначе «проглотил отказ»); досчитать на pakardev
        pytest.skip("под prepush docker подменён — настоящий Caddy досчитать на pakardev")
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
        out = capsys.readouterr().out
        assert rc == want, out[-600:]
        if want:
            assert "/lab" in out


def test_stand_script_runs_the_whole_table_green_and_reports_per_host(need_docker, capsys):
    """Д5: `python3 tools/ops/rem_lab_stand.py` — поднимает стенд, гонит всю таблицу, гасит; в отчёте — по каждому имени открыто/закрыто/переадресации."""
    rc = _S.main(["--podrobno"])
    out = capsys.readouterr().out
    assert rc == 0, out[-800:]
    assert f"{len(CASES)}/{len(CASES)} совпало" in out
    for host in HOSTS:
        assert re.search(rf"^  {host}\s", out, re.M), host
    assert "✓ site    GET    /try/abc/tour" in out and "✗" not in out


def test_checker_notices_wrong_upstream_and_file_served_by_service():
    chk = _load_checker()
    case = {"host": "site", "method": "GET", "path": "/api/job", "x": "draft"}
    assert chk.judge(case, 200, {"x-upstream": "draft"}, "") is None
    assert "ждали сервис draft, ответил app" in chk.judge(case, 200, {"x-upstream": "app"}, "")
    assert "ждали файл" in chk.judge({**case, "x": "static:DEMO-IMG"}, 200, {"x-upstream": "app"}, "")
    assert chk.judge({**case, "x": "404"}, 404, {}, "Не найдено") is None
    assert chk.judge({**case, "x": "404"}, 200, {"x-upstream": "app"}, "UP:app") is not None


def test_live_checker_skips_post_for_production(need_docker, tmp_path, capsys):
    chk = _load_checker()
    st = Stand(tmp_path)
    try:
        st.start(FILE.read_text(encoding="utf-8"))
        assert chk.main([f"http://127.0.0.1:{st.port}", "--bez-post"]) == 0
    finally:
        st.stop()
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


# ── API ПАРТНЁРОВ v1 (план partner-api-01 § «Новый прод», «Журналы»; директор 23.12) ─────────────────────────────────────────────
# Открыто на основном имени и зеркале (GET, HEAD, POST; тело ≤ 16 МБ); на api. и ruapi. — нет, пока директор не решит адрес API. Ключ партнёра
# (`Authorization: Bearer`) и номер заказа в пути в журнал не попадают — в каждом фильтре журнала обоих файлов (боевой и новый прод).
PARTNER_V1 = [  # независимый список (хост, метод, путь, куда): пропала строка таблицы — тест покажет
    *[(h, m, p, "app") for h in ("site", "mirror") for m, p in (
        ("GET", "/api/partner/v1/limit"), ("POST", "/api/partner/v1/plans"), ("GET", "/api/partner/v1/plans/abc"), ("GET", "/api/partner/v1/plans/abc/vector?format=svg"),
        ("GET", "/api/partner/v1/proba?mb=1"), ("POST", "/api/partner/v1/proba"), ("POST", "/api/partner/v1/ping"), ("POST", "/api/partner/v1/plans/abc/extend"))],
    *[(h, "DELETE", "/api/partner/v1/plans/abc", "404") for h in ("site", "mirror")],
    *[(h, m, p, "404") for h in ("api", "ru") for m, p in (("POST", "/api/partner/v1/plans"), ("GET", "/api/partner/v1/limit"))],
]


def test_partner_api_v1_rows_in_matrix():
    rows = {(c["host"], c["method"], c["path"]): c["x"] for c in CASES if not c.get("headers")}
    for host, method, path, x in PARTNER_V1:
        assert rows.get((host, method, path)) == x, f"API партнёров: в таблице нет {host} {method} {path} → {x} (есть: {rows.get((host, method, path))})"


def test_partner_api_v1_snippet_only_on_site_and_mirror():
    cf = FILE.read_text(encoding="utf-8")
    blocks = dict(re.findall(r"^([a-z0-9.-]+) \{\n(.*?)^\}\n", cf, re.M | re.S))
    where = sorted(n for n, b in blocks.items() if re.search(r"^\timport site_partner_api$", b, re.M))
    assert where == ["rem-lab.online", "remont-lab.online"], where


# ── КАБИНЕТ ПАРТНЁРА И «АДМИН» (Z120, директор 25.12 ❓1) ─────────────────────────────────────────────────────────────────────
# Открыто ТОЛЬКО на основном имени: /lk, /admin и их ручки; вебхук бота кабинета /api/lk/tg/* — приёмное, здесь 404; зеркало, api., ruapi. — 404 (не задеты).
# Отказ без входа даёт приложение (страж — test_kabinet_vhod.py); здесь — что Caddy пускает ровно это, тело ≤ 1 МБ, куки входа и ключ владельца не в журнале.
KABINET = [  # независимый список (хост, метод, путь, куда)
    *[("site", m, p, "app") for m, p in (
        ("GET", "/lk"), ("GET", "/lk/vhod"), ("GET", "/lk/zadaniya"), ("GET", "/lk/klyuchi"), ("GET", "/lk/limit"), ("GET", "/lk/podpiska"), ("GET", "/lk/dokumentaciya"), ("GET", "/admin"), ("GET", "/admin/enter?o=x"), ("GET", "/admin/vhod"), ("POST", "/admin/enter"),
        ("GET", "/admin/partners"), ("GET", "/admin/podpiski"), ("GET", "/api/admin/podpiski"), ("POST", "/api/admin/podpiski"), ("POST", "/api/admin/podpiski/vypiska"), ("POST", "/api/lk/login/verify"), ("POST", "/api/lk/login/link"), ("GET", "/lk/vhod/t/abc"), ("GET", "/lk/vhod/ustarela"), ("POST", "/api/lk/keys"), ("PUT", "/api/lk/webhook"), ("GET", "/api/lk/plans"), ("POST", "/api/lk/plans/abc/extend"),
        ("POST", "/api/lk/client-error"), ("POST", "/api/lk/podpiska"), ("PATCH", "/api/lk/podpiska"), ("GET", "/api/lk/podpiska/invoice/abc"),
        ("POST", "/api/admin/partners"), ("POST", "/api/admin/partners/abc/access"), ("GET", "/api/admin/v1/uploads"),
        ("GET", "/lk/istoriya"), ("GET", "/lk/otchet"), ("GET", "/api/lk/otchet"), ("POST", "/api/lk/plans"), ("GET", "/api/lk/istoriya"), ("GET", "/api/lk/plans/abc/vector"),
        ("GET", "/admin/scheta"), ("GET", "/admin/partners/abc"), ("GET", "/api/admin/scheta"), ("GET", "/api/admin/partners/abc/nachisleniya"),
        ("POST", "/api/admin/partners/abc/nachisleniya"), ("POST", "/api/admin/partners/abc/dostup"))],
    ("site", "POST", "/api/lk/tg/webhook", "404"), ("site", "GET", "/lkx", "404"), ("site", "GET", "/adminka", "404"), ("site", "GET", "/api/lk", "404"),
    *[(h, m, p, "404") for h in ("mirror", "api", "ru") for m, p in (("GET", "/lk/vhod"), ("GET", "/admin/partners"), ("POST", "/api/lk/login/verify"), ("GET", "/api/admin/partners"))],
]


def test_kabinet_rows_in_matrix():
    rows = {(c["host"], c["method"], c["path"]): c["x"] for c in CASES if not c.get("headers")}
    for host, method, path, x in KABINET:
        assert rows.get((host, method, path)) == x, f"кабинет: в таблице нет {host} {method} {path} → {x} (есть: {rows.get((host, method, path))})"
    # каждая ручка и страница кабинета из app/ — строкой «открыто» на основном имени (новая ручка без строки — тест покажет)
    opened = {re.sub(r"\?.*$", "", c["path"]) for c in CASES if c["host"] == "site" and c["x"] == "app"}
    for f in sorted((ROOT / "app").glob("**/*")):
        rel = f.relative_to(ROOT / "app").as_posix()
        if f.name not in ("route.ts", "page.tsx") or not re.match(r"(api/)?(lk|admin)(/|$)", rel) or rel.startswith("api/lk/tg/"):
            continue
        url = "/" + re.sub(r"/?(route\.ts|page\.tsx)$", "", re.sub(r"\([^)]*\)/", "", rel))
        url = re.sub(r"\[[^\]]+\]", "abc", url)
        assert url in opened, f"кабинет: {rel} → {url} нет в таблице строкой «site … → app»"


def test_kabinet_snippet_only_on_main_site():
    cf = FILE.read_text(encoding="utf-8")
    blocks = dict(re.findall(r"^([a-z0-9.-]+) \{\n(.*?)^\}\n", cf, re.M | re.S))
    where = sorted(n for n, b in blocks.items() if re.search(r"^\timport site_kabinet$", b, re.M))
    assert where == ["rem-lab.online"], where
    assert "site_kabinet" not in (CADDY / "ruapi.snippet.caddy").read_text(encoding="utf-8")


def test_mutation_kabinet_tg_webhook_and_wrong_host_are_caught(need_docker, tmp_path):
    txt = FILE.read_text(encoding="utf-8")
    bad = run_matrix(tmp_path, _mut(txt, "\t\tnot path /api/lk/tg /api/lk/tg/*\n", ""))
    assert any("site POST /api/lk/tg/webhook" in b for b in bad), bad[:5]
    a = txt.index("remont-lab.online {\n")
    zerkalo = txt[:a] + txt[a:].replace("\timport site_partner_api\n", "\timport site_partner_api\n\timport site_kabinet\n", 1)
    bad2 = run_matrix(tmp_path, zerkalo)
    assert any("mirror GET /lk/vhod" in b for b in bad2), bad2[:5]
    s = txt.index("rem-lab.online {\n")
    bez = txt[:s] + txt[s:].replace("\timport site_kabinet\n", "", 1)
    bad3 = run_matrix(tmp_path, bez)
    assert any("site GET /lk/zadaniya" in b for b in bad3) and any("site POST /api/admin/partners" in b for b in bad3), bad3[:5]


def _kabinet_send(port: int, method: str, path: str, body: bytes | None, cookie: str) -> tuple[int | str, str | None]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        c.request(method, path, body=body, headers={"Host": HOSTS["site"], "Cookie": cookie, "Content-Type": "application/json"})
        r = c.getresponse()
        r.read()
        return r.status, r.getheader("X-Upstream")
    except (BrokenPipeError, ConnectionResetError):
        try:
            r = c.getresponse()
            return r.status, r.getheader("X-Upstream")
        except Exception:                                       # noqa: BLE001 — ответа не дождались
            return "oborvano", None
    finally:
        c.close()


def _logs_wait(name: str, need: list[str], timeout: float = 10.0, pause: float = 0.25) -> str:
    """Журнал контейнера, дождавшись строк доступа. Caddy пишет строку ПОСЛЕ ответа, а после запроса на 16 МБ (отказ с разрывом) — с задержкой:
    одно чтение `docker logs` сразу за запросом бывало пустым (CI main e8b1cbac5, 26.12, «журнал обращений пуст»). Опрос до `timeout`;
    не дождались — отдаём что есть, и проверка в тесте падает, как раньше (пустой журнал ничего не доказывает)."""
    end = time.monotonic() + timeout
    while True:
        r = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
        text = r.stdout + r.stderr
        if all(n in text for n in need) or time.monotonic() >= end:
            return text
        time.sleep(pause)


def test_logs_wait_zhdet_stroku_i_ne_vydumyvaet(monkeypatch):
    """Сам опрос (без docker): строка появилась на 4-м чтении — дождались; не появилась — вернули без неё (проверка теста останется красной)."""
    vyvody = ["", "", "x /api/a", "x /api/a /api/b"]
    chteniya = []

    def fake_run(cmd, **kw):
        chteniya.append(cmd)
        out = vyvody[min(len(chteniya) - 1, len(vyvody) - 1)]
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert "/api/b" in _logs_wait("c", ["/api/a", "/api/b"], timeout=5, pause=0) and len(chteniya) == 4
    chteniya.clear()
    t0 = time.monotonic()
    text = _logs_wait("c", ["/net/takoj"], timeout=0.4, pause=0.05)
    assert "/net/takoj" not in text and len(chteniya) >= 2 and time.monotonic() - t0 < 5      # ждали, но не вечно


def test_kabinet_body_cap_and_no_cookie_or_owner_key_in_log_on_real_caddy(need_docker, tmp_path):
    own, lk, adm = "OWNKEYsekret0123456789abcdefABCDEF0123", "LKkukaSEKRET.0123456789abcdef", "ADMkukaSEKRET.0123456789abcdef"
    st = Stand(tmp_path)
    try:
        st.start(FILE.read_text(encoding="utf-8"))
        assert _kabinet_send(st.port, "GET", f"/admin/enter?o={own}", None, f"lk_admin={adm}") == (200, "app")
        assert _kabinet_send(st.port, "GET", "/lk/zadaniya", None, f"lk_partner={lk}") == (200, "app")
        assert _kabinet_send(st.port, "POST", "/api/lk/keys", b"{" + b" " * (900 * 1024) + b"}", f"lk_partner={lk}") == (200, "app")
        big = _kabinet_send(st.port, "POST", "/api/lk/keys", b"x" * (1024 * 1024 + 1), f"lk_partner={lk}")
        assert big[1] is None and big[0] in (413, "oborvano"), big            # до приложения не дошло
        text = _logs_wait(st.name, ["/lk/zadaniya", "/admin/enter"])
        assert "/lk/zadaniya" in text and "/admin/enter" in text, "журнал обращений пуст — проверка ничего не доказывает"
        for s in (own, lk, adm, "OWNKEYsekret", "LKkukaSEKRET", "ADMkukaSEKRET"):
            assert s not in text, f"в журнал попал секрет входа {s[:6]}…"
    finally:
        st.stop()


@pytest.mark.parametrize("path", [FILE, CADDY / "Caddyfile"], ids=["новый прод", "боевой"])
def test_every_log_filter_drops_authorization(path):
    text = path.read_text(encoding="utf-8")
    filters = re.findall(r"format filter \{(.*?)\n\s*\}\n\s*\}", text, re.S)
    assert filters, f"{path.name}: нет фильтра журнала"
    logs = re.findall(r"^\s*log\b", text, re.M)               # каждый журнал — с фильтром: новый `log { output … }` без него — провал (a1 З2)
    assert len(logs) == len(filters), f"{path.name}: журналов {len(logs)}, фильтров {len(filters)}"
    for f in filters:                                           # Caddy по умолчанию пишет Authorization как REDACTED; строка держит это и при log_credentials
        assert re.search(r"^\s*request>headers>Authorization delete$", f, re.M), f"{path.name}: фильтр журнала без Authorization"


def _send(port: int, method: str, path: str, body: bytes | None, key: str) -> tuple[int | str, str | None]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        c.request(method, path, body=body, headers={"Host": HOSTS["mirror"], "Authorization": f"Bearer {key}", "Content-Type": "application/octet-stream"})
        r = c.getresponse()
        r.read()
        return r.status, r.getheader("X-Upstream")
    except (BrokenPipeError, ConnectionResetError):           # Caddy ответил отказом и закрыл, не дочитав тело
        try:
            r = c.getresponse()
            return r.status, r.getheader("X-Upstream")
        except Exception:                                       # noqa: BLE001 — ответа не дождались
            return "оборвано", None
    finally:
        c.close()


@pytest.mark.parametrize("name", ["Caddyfile.rem-lab", "Caddyfile"], ids=["новый прод", "боевой"])
def test_partner_api_v1_body_cap_and_no_key_in_log_on_real_caddy(need_docker, tmp_path, name):
    key, plan = "rl_live_SEKRETKEY0123456789abcdefABCDEF", "AbCdEfGhIjKlMnOpQrStUv"
    st = Stand(tmp_path)
    try:
        st.start((CADDY / name).read_text(encoding="utf-8"))
        assert _send(st.port, "POST", "/api/partner/v1/plans", b"x" * (15 * 1024 * 1024), key) == (200, "app")
        big = _send(st.port, "POST", "/api/partner/v1/plans", b"x" * (16 * 1024 * 1024 + 1), key)
        assert big[1] is None and big[0] in (413, "оборвано"), big          # до приложения не дошло
        assert _send(st.port, "GET", f"/api/partner/v1/plans/{plan}/vector", None, key) == (200, "app")
        text = _logs_wait(st.name, ["/api/partner/v1/plans", "/api/partner/v1/plans/…/vector"])
        assert "/api/partner/v1/plans" in text, "журнал обращений пуст — проверка ничего не доказывает"
        assert "SEKRETKEY" not in text, "ключ партнёра попал в журнал"
        assert plan not in text and "/api/partner/v1/plans/…/vector" in text, "номер заказа партнёра попал в журнал"
    finally:
        st.stop()
