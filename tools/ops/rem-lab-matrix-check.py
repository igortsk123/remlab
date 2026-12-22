#!/usr/bin/env python3
"""Z101 · Д5: живая сверка нового прода с таблицей `caddy/rem-lab-matrix.json` (хост × метод × путь → ответ).

Только чтение: шлёт запросы с нужным `Host` на адрес стенда/прода и сравнивает с таблицей. Приложению за Caddy пустые запросы не нравятся (400/401/404 «нет такого плана»),
поэтому «открыто» здесь = Caddy пропустил запрос дальше (ответ не наш «Не найдено» и не 403 заслона), «закрыто» = ровно наш 404 с телом «Не найдено».
Редиректы — код и Location как в таблице. Запросы идут без ключей и без тел (POST — пустой JSON `{}`): ничего не создают (приложение отвечает отказом до записи); POST на вебхуки
и /api/trial — не слать на боевой прод без слова директора: `--bez-post` пропускает все POST.

  python3 tools/ops/rem-lab-matrix-check.py http://127.0.0.1:8080          # стенд на этой машине
  python3 tools/ops/rem-lab-matrix-check.py https://89.167.127.0 --tls-bez-proverki --bez-post
Код выхода 0 — всё совпало; 1 — есть расхождения (печатаются строками); 2 — неверный запуск.
"""
from __future__ import annotations

import argparse
import http.client
import json
import ssl
import sys
from pathlib import Path
from urllib.parse import urlsplit

MATRIX = Path(__file__).resolve().parents[2] / "caddy" / "rem-lab-matrix.json"
NOT_FOUND = "Не найдено"


def load(path: Path = MATRIX) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def ask(base: str, host: str, case: dict, insecure: bool):
    u = urlsplit(base)
    if u.scheme == "https":
        ctx = ssl.create_default_context()
        if insecure:
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        conn = http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=20, context=ctx)
    else:
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=20)
    headers = {"Host": host, **case.get("headers", {})}
    body = b"{}" if case["method"] in ("POST", "PATCH", "PUT") else None
    if body:
        headers["Content-Type"] = "application/json"
    conn.request(case["method"], case["path"], body=body, headers=headers)
    r = conn.getresponse()
    data = r.read(2000).decode("utf-8", "replace")
    out = (r.status, {k.lower(): v for k, v in r.getheaders()}, data)
    conn.close()
    return out


def judge(case: dict, status: int, hdr: dict, body: str) -> str | None:
    x, who = case["x"], f'{case["host"]} {case["method"]} {case["path"]}'
    if x == "404":
        if status != 404 or NOT_FOUND not in body:
            return f"{who}: ждали наш 404, пришло {status} {body[:40]!r}"
    elif x == "403":
        if status != 403:
            return f"{who}: ждали 403 заслона, пришло {status}"
    elif x.startswith("redir:"):
        _, code, loc = x.split(":", 2)
        want = loc.replace("{path}", case["path"])
        if status != int(code) or hdr.get("location") != want:
            return f"{who}: ждали {code} → {want}, пришло {status} → {hdr.get('location')}"
    else:  # app / draft / mesh / static — Caddy пропустил дальше
        if status in (403, 502, 503, 504) or (status == 404 and NOT_FOUND in body):
            return f"{who}: ждали открыто ({x}), пришло {status} {body[:40]!r}"
        up = hdr.get("x-upstream")  # заглушки стенда называют себя; у прода заголовка нет — тогда «куда» не проверяем
        if up and x in ("app", "draft", "mesh") and up != x:
            return f"{who}: ждали сервис {x}, ответил {up}"
        if up and x.startswith("static:"):
            return f"{who}: ждали файл {x}, ответил сервис {up}"
    return None


def kind(case: dict) -> str:
    x = case["x"]
    return "закрыто" if x in ("404", "403") else "переадресация" if x.startswith("redir:") else "открыто"


def main_report(rows: list[tuple[dict, str]]) -> None:
    """Сводка по именам: сколько строк таблицы открыто / закрыто / переадресаций и сколько из них совпало."""
    names = {}
    for c, msg in rows:
        d = names.setdefault(c["host"], {"открыто": [0, 0], "закрыто": [0, 0], "переадресация": [0, 0]})
        d[kind(c)][0] += 1
        d[kind(c)][1] += 0 if msg else 1
    for h, d in names.items():
        print(f"  {h:7} " + " · ".join(f"{k} {v[1]}/{v[0]}" for k, v in d.items() if v[0]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", help="адрес стенда или прода, например http://127.0.0.1:8080")
    ap.add_argument("--tls-bez-proverki", action="store_true", help="не проверять сертификат (по IP)")
    ap.add_argument("--bez-post", action="store_true", help="пропустить все POST/PATCH/PUT/DELETE (боевой прод)")
    ap.add_argument("--host", action="append", help="только эти ключи хостов таблицы (site, www, mirror, api, ru)")
    ap.add_argument("--podrobno", action="store_true", help="печатать каждую строку таблицы: что спросили, что ответили")
    a = ap.parse_args(argv)
    m = load()
    bad, rows = [], []
    for c in m["cases"]:
        if (a.bez_post and c["method"] in ("POST", "PATCH", "PUT", "DELETE")) or (a.host and c["host"] not in a.host):
            continue
        got = ""
        try:
            st, hdr, body = ask(a.base, m["hosts"][c["host"]], c, a.tls_bez_proverki)
            msg = judge(c, st, hdr, body)
            got = f'{st}' + (f' → {hdr["location"]}' if hdr.get("location") else "") + (f' [{hdr["x-upstream"]}]' if hdr.get("x-upstream") else "")
        except OSError as e:
            msg = f'{c["host"]} {c["method"]} {c["path"]}: нет ответа ({e})'
        rows.append((c, msg))
        if msg:
            bad.append(msg)
        if a.podrobno:
            print(f'{"✗" if msg else "✓"} {c["host"]:7} {c["method"]:6} {c["path"]}  ждали {c["x"]}, ответ {got or "нет"}')
    for b in bad:
        print("РАСХОЖДЕНИЕ", b)
    n = len(rows)
    main_report(rows)
    print(f"rem-lab-matrix-check: {n - len(bad)}/{n} совпало" + ("" if not bad else f", расхождений {len(bad)}"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
