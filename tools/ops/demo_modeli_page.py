#!/usr/bin/env python3
"""Страница «демо моделей» для владельца: у каждой модели слева фото товара, справа сама модель (крутится), под ними статус
«годен» / «брак: причина» / «не дошёл: причина» (Z98, владелец TG 3749–3753). Один скрипт: вход — список товаров/прогонов,
выход — страница; любой следующий запрос («покажи такие-то модели») собирается той же командой.

ЗАЧЕМ: владелец решает по глазам — видит фото магазина и нашу модель рядом и сразу читает вердикт. Брак показываем тоже
(владелец 3749–3753): по нему видно, что система отсеяла и почему. Нейросеть и платное не зовутся: только чтение готовых прогонов.

ВХОД (можно смешивать, повторять):
  --vhod ФАЙЛ        строки списка (пустые и «# …» пропускаются):
                       • путь к папке товара конвейера (в ней pasport.json);
                       • «магазин:внешнийid» (или «магазин_внешнийid») — тогда нужен --papka;
                       • вручную, через табуляцию: id  статус  glb  фото  причина  [название]
                         (статус: godne | brak | ne_doshel; glb/фото «-» если нет).
  --papka ПАПКА      папка конвейера для строк «магазин:id»;
  --spisok ФАЙЛ      список id (через пробел/строки) в --papka — то же, что у драйвера пачки;
  --iz-skriptov МАСКА  скрипты пачки (a-noch-*.sh): берутся пары «--spisok X --papka Y» из них.

СТАТУС берётся из паспорта прогона (шаг gen = покраска):
  proshla → годен · ne_proshla → брак (причину пишет проверка) · иначе (не запускался, ждал машину, формы нет) → не дошёл.
  ne_proshla с причиной «машин не было / не дошёл» — не брак товара, а не дошёл: показываем как «не дошёл».
МОДЕЛЬ — итоговая модель прогона `glb.glb` (уже ≤5 МБ); больше — лёгкая копия как у compare_paint_page.
ФОТО — вырезка магазина `rgba.png` → квадрат ≤300 КБ.

Запуск (тяжёлое — только так):
    tools/ops/heavy-slot.sh demo-modeli --prio 0 -- nice -n 19 ~/venvs/scout/bin/python tools/ops/demo_modeli_page.py \\
        --iz-skriptov '~/remlab-logs/T-20261220-salad-noch/a-noch-*.sh' --name demo-modeli-1221 --publish
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
LIMIT = 5 * 1024 * 1024
REMOTE = "root@89.167.127.0"
REMOTE_ROOT = "/opt/remlab/test"
URL_ROOT = "https://remont-lab.online/test"
STATUSES = ("godne", "brak", "ne_doshel")
TITLES = {"godne": "Годен", "brak": "Брак", "ne_doshel": "Не дошёл"}

# причина шага gen → кратко для человека (первое совпадение). Не нашлось — первые слова самой причины.
KRATKO = [
    (r"нет задней стенки", "нет задней стенки — сзади видна изнанка"),
    (r"провал там, где в фото предмет.*лиш", "провал в модели и лишний кусок"),
    (r"провал там, где в фото предмет", "в модели провал там, где на фото предмет"),
    (r"лиш\w* кусок|lishnij_kusok", "в модели лишний кусок"),
    (r"IoU (\d+)\s*%\s*<\s*(\d+)\s*%", None),  # собирается ниже — с числами
    (r"машин не было", "машин не было несколько раз подряд"),
    (r"ждёт ресурса", "ждал машину — не дождался"),
    (r"формы TRELLIS\.2 нет", "форму не построили — машина не вернула файл"),
    (r"не вернула модель", "покраска не вернула модель (не хватило памяти карты)"),
    (r"не запускался", "шаг покраски не запускался"),
]
NE_DOSHEL_RE = re.compile(r"машин не было|не дошёл|ждёт ресурса|ждёт покраски|формы TRELLIS\.2 нет|не запускался")


def kratko(prichina: str) -> str:
    p = prichina or ""
    m = re.search(r"IoU (\d+)\s*%\s*<\s*(\d+)\s*%", p)
    if m and not re.search(r"нет задней стенки|провал", p):
        return f"форма не совпала с фото: {m.group(1)} % при норме {m.group(2)} %"
    for rx, txt in KRATKO:
        if txt and re.search(rx, p):
            return txt
    first = re.split(r"[;—]", p, maxsplit=1)[0].strip() or "причина не записана"
    return first[:90]


def status_pasporta(g: dict | None) -> tuple[str, str]:
    """Шаг gen паспорта → (годен|брак|не дошёл, полная причина)."""
    if not g:
        return "ne_doshel", "шаг покраски не запускался"
    st, pr = g.get("status"), g.get("prichina") or ""
    if st == "proshla":
        return "godne", ""
    if st == "ne_proshla" and not NE_DOSHEL_RE.search(pr):
        return "brak", pr
    return "ne_doshel", pr


def razmer(ps: dict) -> str:
    r = (ps.get("vhod") or {}).get("razmery") or {}
    try:
        return f"{r['sh']:g}×{r['g']:g}×{r['v']:g} см"
    except (KeyError, TypeError, ValueError):
        return ""


def iz_pasporta(d: str) -> dict:
    ps = json.load(open(os.path.join(d, "pasport.json"), encoding="utf-8"))
    g = next((x for x in ps.get("shagi", []) if x.get("imya") == "gen"), None)
    st, pr = status_pasporta(g)
    glb, foto = os.path.join(d, "glb.glb"), os.path.join(d, "rgba.png")
    return {"id": os.path.basename(d.rstrip("/")), "status": st, "prichina": pr,
            "glb": glb if os.path.exists(glb) and os.path.getsize(glb) > 1024 and st != "ne_doshel" else None,
            "foto": foto if os.path.exists(foto) else None, "razmer": razmer(ps), "name": ""}


def razobrat_vhod(lines: list[str], papka: str = "") -> list[dict]:
    """Строки списка → записи (см. «ВХОД» в шапке). Папка без паспорта — запись «не дошёл: паспорта нет», не молчание."""
    out: list[dict] = []
    for raw in lines:
        ln = raw.rstrip("\n")
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if "\t" in ln:
            c = [x.strip() for x in ln.split("\t")]
            if len(c) < 5 or c[1] not in STATUSES:
                raise ValueError(f"строка вручную: id<TAB>статус(godne|brak|ne_doshel)<TAB>glb<TAB>фото<TAB>причина: {ln!r}")
            out.append({"id": c[0], "status": c[1], "prichina": c[4], "glb": None if c[2] in ("", "-") else c[2],
                        "foto": None if c[3] in ("", "-") else c[3], "razmer": "", "name": c[5] if len(c) > 5 else ""})
            continue
        s = ln.strip()
        d = s if os.path.isdir(os.path.expanduser(s)) else os.path.join(os.path.expanduser(papka), s.replace(":", "_", 1)) if papka else s
        d = os.path.expanduser(d)
        if os.path.exists(os.path.join(d, "pasport.json")):
            out.append(iz_pasporta(d))
        else:
            out.append({"id": os.path.basename(d.rstrip("/")) or s, "status": "ne_doshel", "prichina": "прогона нет: паспорта не нашли",
                        "glb": None, "foto": None, "razmer": "", "name": ""})
    return out


def iz_skriptov(maska: str) -> list[tuple[str, str]]:
    """Пары (список, папка) из скриптов пачки: «--spisok X --papka Y»."""
    pary: list[tuple[str, str]] = []
    for sh in sorted(glob.glob(os.path.expanduser(maska))):
        for sp, p in re.findall(r"--spisok (\S+) --papka (\S+)", open(sh, encoding="utf-8").read()):
            if (sp, p) not in pary:
                pary.append((sp, p))
    return pary


def roli_iz_skriptov(maska: str) -> dict[str, str]:
    """Тип товара (стул, шкаф…) из файлов «--dop X.json» скриптов пачки: {"roli": {"магазин:id": "тип"}}. Нужен только как запасное
    название, когда товара нет в каталоге."""
    roli: dict[str, str] = {}
    for sh in sorted(glob.glob(os.path.expanduser(maska))):
        for dp in re.findall(r"--dop (\S+)", open(sh, encoding="utf-8").read()):
            try:
                for k, v in (json.load(open(os.path.expanduser(dp), encoding="utf-8")).get("roli") or {}).items():
                    roli[k.replace(":", "_", 1)] = str(v)
            except Exception:  # noqa: BLE001 — нет файла/не тот вид: тип не обязателен
                continue
    return roli


def zapisi(a) -> list[dict]:
    lines: list[str] = []
    for f in a.vhod or []:
        lines += open(os.path.expanduser(f), encoding="utf-8").read().splitlines()
    out = razobrat_vhod(lines, a.papka or "")
    pary = list(iz_skriptov(a.iz_skriptov)) if a.iz_skriptov else []
    if a.spisok:
        pary.append((a.spisok, a.papka or ""))
    for sp, p in pary:
        sp = os.path.expanduser(sp)
        ids = open(sp, encoding="utf-8").read().split() if os.path.exists(sp) else []
        out += razobrat_vhod(ids, p)
    seen: set[str] = set()
    uniq = []
    for e in out:
        e["id"] = re.sub(r"[^A-Za-z0-9_-]", "_", e["id"].replace(":", "_", 1))   # id идёт в имя файла и в ссылку страницы
        if e["id"] in seen:       # товар в двух списках — одна карточка (важнее вторая запись: она свежее по порядку списка)
            uniq = [x for x in uniq if x["id"] != e["id"]]
        seen.add(e["id"])
        uniq.append(e)
    roli = roli_iz_skriptov(a.iz_skriptov) if a.iz_skriptov else {}
    for e in uniq:
        e["role"] = roli.get(e["id"], "")
    return uniq


def _cpp():
    """compare_paint_page (лёгкие копии, фото, название из каталога) — подгружается по требованию: тяжёлые импорты (numpy)."""
    spec = importlib.util.spec_from_file_location("compare_paint_page", os.path.join(HERE, "compare_paint_page.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("compare_paint_page", mod)
    spec.loader.exec_module(mod)
    return mod


def _sha8(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()[:8]


def model_kopiya(src: str, mdir: str, mid: str, cpp) -> dict:
    """Модель ≤5 МБ кладём как есть (имя с хешем — rsync --size-only не пропустит замену); больше — лёгкая копия."""
    h = _sha8(src)
    dst = os.path.join(mdir, f"{mid}-{h}.glb")
    if not os.path.exists(dst):
        if os.path.getsize(src) <= LIMIT:
            shutil.copyfile(src, dst)
        else:
            cpp.light_copy(open(src, "rb").read(), dst)
    return {"file": f"m/{mid}-{h}.glb", "size": os.path.getsize(dst)}


def foto_kopiya(src: str, mdir: str, mid: str, cpp) -> dict:
    h = _sha8(src)
    dst = os.path.join(mdir, f"{mid}-{h}.jpg")
    if not os.path.exists(dst):
        cpp.ref_photo(src, dst)
    return {"file": f"m/{mid}-{h}.jpg", "size": os.path.getsize(dst)}


def sobrat(a, imena=None) -> dict:
    """Записи → копии файлов, названия, index.html, status.json. Отказ по одному товару — в карточку и счёт, не молчание."""
    cpp = _cpp()
    imena = imena or cpp.catalog_name
    out = os.path.expanduser(a.out)
    mdir = os.path.join(out, "m")
    os.makedirs(mdir, exist_ok=True)
    cpath = os.path.join(out, "cache.json")
    try:
        cache = json.load(open(cpath, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cache = {}
    items = zapisi(a)
    for e in items:
        mid = e["id"]
        if not e["name"]:
            nm = cache.get(f"name:{mid}")
            if not nm:
                try:
                    nm = (imena(mid) or ("", ""))[0]
                except Exception:  # noqa: BLE001 — базы нет под рукой: название не обязательно
                    nm = ""
                if nm:
                    cache[f"name:{mid}"] = nm
            tip = (e.get("role") or "").strip()
            nomer = mid.split("_")[-1][-6:]
            e["name"] = nm or (f"{tip.capitalize()} — название не найдено, №{nomer}" if tip else f"Название не найдено, №{nomer}")
        e["kratko"] = kratko(e["prichina"]) if e["prichina"] else ""
        e["model"] = e["fotofile"] = None
        e["otkaz"] = ""
        try:
            if e["glb"]:
                e["model"] = model_kopiya(e["glb"], mdir, mid, cpp)
        except Exception as exc:  # noqa: BLE001
            e["otkaz"] = f"модель не собралась: {str(exc)[:120]}"
            print(f"ОТКАЗ модель {mid}: {exc}", file=sys.stderr, flush=True)
        try:
            if e["foto"]:
                e["fotofile"] = foto_kopiya(e["foto"], mdir, mid, cpp)
        except Exception as exc:  # noqa: BLE001
            e["otkaz"] = (e["otkaz"] + "; " if e["otkaz"] else "") + f"фото не собралось: {str(exc)[:120]}"
            print(f"ОТКАЗ фото {mid}: {exc}", file=sys.stderr, flush=True)
    json.dump(cache, open(cpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    order = {s: i for i, s in enumerate(STATUSES)}
    items.sort(key=lambda e: order[e["status"]])
    open(os.path.join(out, "index.html"), "w", encoding="utf-8").write(render(items, a.zagolovok))
    cnt = {s: sum(1 for e in items if e["status"] == s) for s in STATUSES}
    stat = {"built": time.strftime("%H:%M:%S", time.gmtime()) + " UTC", "total": len(items), **cnt,
            "bez_modeli": [e["id"] for e in items if e["status"] != "ne_doshel" and not e["model"]],
            "otkazy": [{"id": e["id"], "why": e["otkaz"]} for e in items if e["otkaz"]],
            "max_model": max([e["model"]["size"] for e in items if e["model"]] or [0]),
            "items": [{"id": e["id"], "name": e["name"], "status": e["status"], "kratko": e["kratko"], "prichina": e["prichina"]} for e in items]}
    json.dump(stat, open(os.path.join(out, "status.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return stat


def karta(e: dict, n: int) -> str:
    x = html.escape
    nm, st = x(e["name"]), e["status"]
    razm = f' <small>{x(e["razmer"])}</small>' if e["razmer"] else ""
    if st == "ne_doshel":
        im = (f'<img src="{e["fotofile"]["file"]}" alt="Фото магазина — {nm}" loading="lazy">' if e["fotofile"] else '<span class="noimg"></span>')
        return (f'<div class="nd" id="p{n}">{im}<div><b>{nm}</b>{razm}<div class="st nd-t">не дошёл: {x(e["kratko"] or "причина не записана")}</div></div></div>')
    foto = (f'<figure class="ref"><img src="{e["fotofile"]["file"]}" alt="Фото магазина — {nm}" loading="lazy"><figcaption>Фото магазина</figcaption></figure>'
            if e["fotofile"] else '<figure class="ref"><div class="none">Фото магазина не найдено</div></figure>')
    if e["model"]:
        cap = "Модель" if st == "godne" else "Модель как получилась (краски нет)"
        mv = (f'<figure><model-viewer src="{e["model"]["file"]}" camera-controls touch-action="pan-y" loading="lazy" reveal="auto" '
              f'shadow-intensity="0.8" exposure="1" environment-image="neutral" camera-orbit="30deg 70deg auto" interaction-prompt="none" '
              f'alt="{nm} — модель"></model-viewer><figcaption>{cap} · {e["model"]["size"]/1e6:.1f} МБ · крутите пальцем или мышью</figcaption></figure>')
    else:
        mv = f'<figure><div class="none">Модели нет{(" — " + x(e["otkaz"])) if e["otkaz"] else ""}</div></figure>'
    if st == "godne":
        stat = '<div class="st ok">годен</div>'
    else:
        stat = f'<div class="st bad-t">брак: {x(e["kratko"] or "причина не записана")}</div>'
    return (f'<section class="pair {st}" id="p{n}"><h2><span class="n">{n}</span> {nm}{razm}</h2>'
            f'<div class="row">{foto}{mv}</div>{stat}</section>')


def render(items: list[dict], zagolovok: str) -> str:
    cnt = {s: sum(1 for e in items if e["status"] == s) for s in STATUSES}
    cards, parts, nd, k = [], [], [], 0
    for e in items:
        k += 1
        if e["status"] == "ne_doshel":
            nd.append(karta(e, k))
        else:
            cards.append(karta(e, k))
    parts.append("\n".join(cards))
    if nd:
        parts.append('<h3 class="ndh">Не дошли до проверки</h3><div class="ndl">' + "\n".join(nd) + "</div>")
    return (PAGE.replace("@@TITLE@@", html.escape(zagolovok)).replace("@@G@@", str(cnt["godne"])).replace("@@B@@", str(cnt["brak"]))
            .replace("@@N@@", str(cnt["ne_doshel"])).replace("@@ALL@@", str(len(items)))
            .replace("@@BUILT@@", time.strftime("%H:%M", time.gmtime()) + " UTC")
            .replace("@@CARDS@@", "\n".join(parts) or "<p>Список пуст.</p>"))


PAGE = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>@@TITLE@@</title>
<script type="module">
  // копии упакованы meshopt: без декодера model-viewer их не разберёт («setMeshoptDecoder must be called»)
  import { ModelViewerElement } from 'https://unpkg.com/@google/model-viewer@3.5.0/dist/model-viewer.min.js';
  ModelViewerElement.meshoptDecoderLocation = 'https://cdn.jsdelivr.net/npm/meshoptimizer@0.20.0/meshopt_decoder.js';
</script>
<style>
  html, body { margin: 0; background: #e9e9e7; font-family: system-ui, sans-serif; color: #222; }
  header { position: sticky; top: 0; z-index: 5; background: #e9e9e7ee; padding: 8px 16px; border-bottom: 1px solid #d0d0cc; }
  header b { font-size: 17px; }
  header span { font-size: 14px; color: #555; }
  main { padding: 0 16px 40px; max-width: 1100px; margin: 0 auto; }
  .pair { margin: 22px 0 30px; }
  h2 { font-size: 16px; margin: 0 0 8px; font-weight: 600; }
  h2 small, .nd small { font-weight: 400; color: #666; margin-left: 6px; }
  .n { display: inline-block; min-width: 24px; text-align: center; background: #222; color: #fff; border-radius: 12px; font-size: 13px; padding: 1px 6px; }
  .pair { scroll-margin-top: 52px; }
  .row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 10px; }
  .ref img { width: 100%; aspect-ratio: 1; object-fit: contain; background: #f4f4f2; border-radius: 10px; display: block; }
  figure { margin: 0; }
  model-viewer { width: 100%; aspect-ratio: 1; height: auto; background: #f4f4f2; border-radius: 10px; --poster-color: #f4f4f2; }
  .none { aspect-ratio: 1; display: flex; align-items: center; justify-content: center; text-align: center; background: #efefec; border: 2px dashed #c4c4be; border-radius: 10px; color: #777; padding: 8px; }
  figcaption { font-size: 13px; color: #555; padding: 4px 2px; }
  .st { margin-top: 8px; padding: 8px 12px; border-radius: 8px; font-size: 15px; font-weight: 600; }
  .st.ok { background: #d9f0dc; color: #14561f; }
  .st.bad-t { background: #fbdcdc; color: #8c1d1d; }
  .nd-t { background: none; padding: 0; margin: 2px 0 0; font-weight: 400; color: #666; font-size: 14px; }
  .ndh { margin: 34px 0 8px; font-size: 15px; color: #555; }
  .ndl { display: grid; gap: 6px; }
  .nd { display: flex; gap: 10px; align-items: center; background: #f4f4f2; border-radius: 8px; padding: 6px 10px; font-size: 14px; }
  .nd img, .nd .noimg { width: 56px; height: 56px; object-fit: contain; background: #fff; border-radius: 6px; flex: none; }
  .bad { color: #b00020; font-size: 13px; }
  @media (max-width: 760px) {
    header { padding: 5px 12px; } header b { font-size: 14px; } header span { font-size: 12px; }
    main { padding: 0 12px 40px; }
    .row { grid-template-columns: 1fr; }
    .ref img { aspect-ratio: auto; height: 26vh; }
    .none { aspect-ratio: auto; height: 120px; }
    model-viewer { aspect-ratio: auto; height: 38vh; min-height: 230px; }
    header .t { display: none; }
  }
</style>
</head>
<body>
<header><b>@@TITLE@@</b> <span>— годен @@G@@ · брак @@B@@ · не дошли @@N@@ (всего @@ALL@@)<span class="t"> · @@BUILT@@</span></span></header>
<main>
@@CARDS@@
</main>
</body>
</html>
"""


def publish(out: str, name: str) -> str:
    out = os.path.expanduser(out)
    rd = f"{REMOTE_ROOT}/{name}"
    sh = lambda *c: subprocess.run(c, check=True)  # noqa: E731
    sh("ssh", "-o", "BatchMode=yes", REMOTE, f"mkdir -p {rd}/m")
    # модели и фото — сперва (rsync не передаёт неизменённое), страница — последней, чтобы не ссылаться на ещё не лежащее
    sh("rsync", "-a", "--size-only", "-e", "ssh -o BatchMode=yes", out + "/m/", f"{REMOTE}:{rd}/m/")
    sh("rsync", "-a", "-e", "ssh -o BatchMode=yes", out + "/index.html", out + "/status.json", f"{REMOTE}:{rd}/")
    sh("ssh", "-o", "BatchMode=yes", REMOTE, f"chmod -R a+rX {rd}")
    return f"{URL_ROOT}/{name}/"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--vhod", action="append", help="файл со списком товаров/прогонов (можно несколько раз)")
    ap.add_argument("--papka", help="папка конвейера для строк «магазин:id»")
    ap.add_argument("--spisok", help="список id в --papka")
    ap.add_argument("--iz-skriptov", help="маска скриптов пачки (a-noch-*.sh): пары --spisok/--papka берутся из них")
    ap.add_argument("--zagolovok", default="Модели: фото слева, модель справа")
    ap.add_argument("--out", help="куда собрать страницу (по умолчанию ~/remlab-logs/demo-modeli/<name>)")
    ap.add_argument("--name", default="demo-modeli", help="папка на проде: /opt/remlab/test/<name>/ (латиница, цифры, дефис)")
    ap.add_argument("--publish", action="store_true")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", a.name):
        ap.error("--name: латиница, цифры, дефис")
    if not (a.vhod or a.spisok or a.iz_skriptov):
        ap.error("нужен вход: --vhod, --spisok или --iz-skriptov")
    a.out = a.out or os.path.join(HOME, "remlab-logs", "demo-modeli", a.name)
    st = sobrat(a)
    print(f"всего {st['total']}: годен {st['godne']}, брак {st['brak']}, не дошли {st['ne_doshel']}; "
          f"без модели {len(st['bez_modeli'])}, отказов {len(st['otkazy'])}, самая большая модель {st['max_model']/1e6:.1f} МБ; страница {a.out}/index.html")
    if a.publish and st["total"]:
        print("выложено:", publish(a.out, a.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
