#!/usr/bin/env python3
"""Z177-n93к · «Каталог → Магазины/Товары/Фиды» на тест-стенде: ОБРАЗЦОВЫЙ срез ВЫДУМАННЫХ данных (файлы снимка каталога).

Зачем. Экран Админа читает не базу, а файлы `CATALOG_SNAPSHOT_DIR` (по умолчанию `/var/lib/remlab-dannye/`): `magaziny.json` и `tovary-<mid>.json`
(`lib/admin/magaziny/snimok.ts`, контракт `contracts/magaziny.ts`). На стенде папки нет — экран пуст. Здесь строится набор по согласованному макету `fidy-tovary-maket-v4`:
магазины hoff.ru (Карантин), tvoydom.ru, divan.ru (120 товаров, 2 фида), sanok.ru, h-f-l.ru (Пусто, давно не обновлялся); у товаров — все состояния
(модель есть / годен / не годен / не нужна), пути в 3D по стадиям, запуски фидов за 30 дней. Все данные ВЫДУМАНЫ; у каждого товара в названии «(пример)», у магазинов — mid из диапазона 990001…990005.

  python3 stend_katalog_srez.py --proba     [--dir /var/lib/remlab-dannye]   # ничего не пишет: какие файлы, сколько строк, что мешает
  python3 stend_katalog_srez.py --vypolnit  [--dir …]                         # пишет файлы (через временный файл + rename) и список `.srez-primer.json`
  python3 stend_katalog_srez.py --otkat     [--dir …]                         # удаляет ТОЛЬКО свои файлы из списка (и только если их содержимое не менялось)
  python3 stend_katalog_srez.py --selftest

ПРАВИЛА. Чужие файлы (настоящий снимок, пакет a5 Z482) не перезаписываются: если `magaziny.json` или `tovary-99000N.json` уже есть и их нет в нашем списке — отказ.
Секретов и сети нет; настоящих товаров, адресов фидов с ключами и фото нет (`foto` пусто, `ssylka` — на домен магазина). Файлы — 0644, каталог 0755 (читает контейнер app).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
from datetime import datetime, timedelta, timezone

DEFAULT_DIR = "/var/lib/remlab-dannye"
MANIFEST = ".srez-primer.json"
SEED = 93
STILI = ["сканди", "современный", "минимализм", "лофт", "неоклассика", "джапанди"]
STIL_POROG = 6.6
PRIMER = " (пример)"


class Otkaz(Exception):
    pass


# (mid, магазин, товаров, статус, фидов, итог последнего запуска)
MAGAZINY = [
    (990001, "hoff.ru", 30, "karantin", 1, "shrunk"),
    (990002, "tvoydom.ru", 40, "ok", 1, "ok"),
    (990003, "divan.ru", 120, "ok", 2, "ok"),
    (990004, "sanok.ru", 24, "ok", 1, "ok"),
    (990005, "h-f-l.ru", 3, "ustarel", 1, None),
]

# Витрина макета (первые строки divan.ru): (имя, артикул, цена, наличие, состояние, причина, стадии 1..5)
VITRINA = [
    ("Диван угловой «Монреаль»", "80412311", 64990, "in_stock", "model_est", "", "ok ok ok ok ok"),
    ("Кресло «Отто»", "80412377", 18999, "out_of_stock", "model_est", "сейчас нет в наличии", "fail ok ok ok ok"),
    ("Шкаф-купе «Прайм» 180", "80455120", 32490, "in_stock", "goden_net_modeli", "в очереди на модель", "ok ok ok ok wip"),
    ("Стул «Ларс»", "80455188", 5490, "in_stock", "ne_goden", "ждёт поворота", "ok ok ok ok fail"),
    ("Стол обеденный «Берген»", "80422231", 12400, "in_stock", "ne_goden", "нет габаритов", "ok ok fail wait wait"),
    ("Ковёр «Сахара» 160×230", "80233019", 9299, "in_stock", "ne_nuzhna", "модель не нужна", "ok ok ok ok na"),
    ("Тумба «Лайн»", "80410912", 4150, "unknown", "ne_goden", "в архиве", "fail wait wait wait wait"),
    ("Люстра «Орбита»", "80422104", 7990, "unknown", "ne_goden", "пропал из фида", "fail wait wait wait wait"),
]

ТИПЫ = [("Диван", "диван", 38000), ("Кресло", "кресло", 15000), ("Стул", "стул", 4500), ("Стол журнальный", "стол", 9000), ("Шкаф", "шкаф", 28000),
        ("Кровать", "кровать", 34000), ("Тумба", "тумба", 6000), ("Комод", "комод", 14000), ("Пуф", "пуф", 3500), ("Торшер", "торшер", 5200), ("Ковёр", "ковёр", 8000), ("Стеллаж", "стеллаж", 11000)]
ИМЕНА = ["Монако", "Лира", "Норд", "Фьорд", "Оскар", "Лофт", "Милан", "Верона", "Бруно", "Сканди", "Тайга", "Омега", "Рим", "Альфа", "Хельга", "Мальта", "Олимп", "Калинка", "Бриз", "Атлас"]
ПРИЧИНЫ_НЕ_ГОДЕН = [
    ("ждёт оценки фото", "zagruzka", "wip", 6, "waiting", "photo_not_assessed"),
    ("нет типа", "vybor", "fail", 2, "stopped", "card_no_role"),
    ("нет габаритов", "gabarity", "fail", 9, "waiting", "site_blocked:[\"catalog_dims_missing\"]"),
    ("нет размера в паспорте", "model", "fail", 9, "waiting", "site_blocked:[\"passport_dim_missing:w\"]"),
    ("размеры не сошлись +1", "model", "fail", 9, "waiting", "site_blocked:[\"passport_mismatch:w\", \"passport_mismatch:d\"]"),
    ("ждёт поворота", "model", "fail", 9, "waiting", "site_blocked:[\"orientation_review_pending\"]"),
    ("фото или карточка пропали", "zagruzka", "fail", 9, "waiting", "site_blocked:[\"passport_mismatch:w\"]"),
]
STADII = ["vybor", "zagruzka", "gabarity", "stili", "model"]


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def _db(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f+00")


def _stadii(znaki: list[str], prichina: str, sdelano: str, kogo: str) -> dict:
    out = {}
    for name, z in zip(STADII, znaki):
        pr = ""
        if z in ("fail", "wip") and (name == kogo or (kogo == "model" and name == "model")):
            pr = prichina
        if z == "na":
            pr = prichina or "модель не нужна"
        out[name] = {"znak": z, "prichina": pr, "s": None if z in ("wait", "na") else sdelano.replace("T", " ").replace("+00:00", "+00"), "v": sdelano, "vk": "vidim_s"}
    return out


def _vedomost(sost: str, prichina: str, row: tuple | None) -> dict:
    if sost == "model_est":
        return {"etap": 10, "itog": "done", "kod": "on_site", "ogrehi": []}
    if sost == "ne_nuzhna":
        return {"etap": 7, "itog": "not_required", "kod": "mesh_not_required", "ogrehi": []}
    if sost == "goden_net_modeli":
        return {"etap": 7, "itog": "waiting", "kod": "model_queued", "ogrehi": []}
    if prichina == "в архиве":
        return {"etap": 1, "itog": "stopped", "kod": "feed_archived", "ogrehi": []}
    if prichina == "пропал из фида":
        return {"etap": 1, "itog": "stopped", "kod": "feed_gone", "ogrehi": []}
    if row:
        return {"etap": row[3], "itog": row[4], "kod": row[5], "ogrehi": []}
    return {"etap": 9, "itog": "waiting", "kod": "site_blocked:[\"orientation_review_pending\"]", "ogrehi": []}


def tovar(mid: int, host: str, i: int, rnd: random.Random, now: datetime, vit: tuple | None = None) -> dict:
    sdelano = _iso(now)
    eid = str(8041000000 + mid % 1000 * 100000 + i)
    if vit:
        name, art, price, nal, sost, prich, zn = vit
        znaki = zn.split()
    else:
        t = ТИПЫ[rnd.randrange(len(ТИПЫ))]
        name = f"{t[0]} «{ИМЕНА[rnd.randrange(len(ИМЕНА))]}»"
        art = str(80000000 + rnd.randrange(1, 999999))
        price = int(t[2] * rnd.uniform(0.6, 1.8) / 10) * 10 + 9
        nal = rnd.choices(["in_stock", "out_of_stock", "unknown"], [14, 3, 2])[0]
        sost = rnd.choices(["model_est", "goden_net_modeli", "ne_goden", "ne_nuzhna"], [8, 6, 52, 34])[0]
        prich, znaki = "", ["ok"] * 5
        if sost == "goden_net_modeli":
            prich, znaki = "в очереди на модель", ["ok", "ok", "ok", "ok", "wip"]
        elif sost == "ne_nuzhna":
            prich, znaki = "модель не нужна", ["ok", "ok", "ok", "ok", "na"]
        elif sost == "ne_goden":
            p = ПРИЧИНЫ_НЕ_ГОДЕН[rnd.randrange(len(ПРИЧИНЫ_НЕ_ГОДЕН))]
            prich = p[0]
            idx = STADII.index(p[1])
            znaki = ["ok"] * idx + [p[2]] + ["wait"] * (4 - idx)
            if p[1] == "model":
                znaki = ["ok", "ok", "ok", "ok", "fail"]
        if sost == "model_est" and nal == "out_of_stock":
            prich = "сейчас нет в наличии"
            znaki[0] = "fail"
    arch = prich in ("в архиве", "пропал из фида")
    kogo = next((s for s, z in zip(STADII, znaki) if z in ("fail", "wip")), "model")
    ball = {s: round(rnd.uniform(3.4, 7.6), 1) for s in STILI}
    goden = [s for s in STILI if ball[s] >= STIL_POROG]
    row = next((p for p in ПРИЧИНЫ_НЕ_ГОДЕН if p[0] == prich), None)
    return {
        "mid": mid, "eid": eid, "sku": f"{mid}:{eid}", "model_id": f"{mid}_{eid}", "magazin": host, "article": art, "name": name + PRIMER, "rol": name.split()[0].lower(),
        "price": price, "status": "archived" if arch else "active", "nalichie": nal,
        "proverka": _db(now - timedelta(days=rnd.randrange(1, 90))), "videli": (now - timedelta(days=0 if not arch else rnd.randrange(3, 20))).strftime("%Y-%m-%d"),
        "foto": None, "ssylka": f"https://{host}/catalog/{eid}/", "stil": max(ball, key=ball.get), "stili": ball, "stili_goden": goden,
        "zamechanie": "", "stadii": _stadii(znaki, prich, sdelano, kogo), "sostoyanie": sost, "prichina": prich, "vedomost": _vedomost(sost, prich, row),
        "v_3d": sost == "model_est",
    }


def zapuski(n_tov: int, itog_posl: str | None, rnd: random.Random, now: datetime, dney: int = 30) -> list[dict]:
    """Запуски фида, новые первыми; последний — по `itog_posl` (shrunk = карантин: принято 66 % от прошлого)."""
    out, prev = [], n_tov
    for d in range(dney):
        t = now - timedelta(days=d)
        vz = int(n_tov * rnd.uniform(1.10, 1.25))
        bylo = prev
        if d == 0 and itog_posl == "shrunk":
            pr = int(bylo * 0.664)
            out.append({"data": t.strftime("%Y-%m-%d"), "vremya": _db(t), "vzyato": vz, "prinyato": pr, "dubli": 0, "bylo": bylo, "procent": 66.4, "itog": "shrunk", "karantin": True, "prinuditelno": False})
            continue
        pr = n_tov + rnd.randrange(-2, 3)
        out.append({"data": t.strftime("%Y-%m-%d"), "vremya": _db(t), "vzyato": vz, "prinyato": pr, "dubli": 0, "bylo": bylo, "procent": round(100.0 * pr / max(bylo, 1), 1), "itog": "ok", "karantin": False, "prinuditelno": False})
        prev = pr
    return out


def postroit(now: datetime) -> dict[str, dict]:
    """{имя файла: содержимое}. Детерминированно (SEED), время — `now`."""
    rnd = random.Random(SEED)
    sd = _iso(now)
    files: dict[str, dict] = {}
    mags, fidy, fajly = [], {}, []
    for mid, host, n, status, nfid, itog in MAGAZINY:
        rows = []
        if mid == 990003:
            rows = [tovar(mid, host, i, rnd, now, v) for i, v in enumerate(VITRINA)]
        rows += [tovar(mid, host, i, rnd, now) for i in range(len(rows), n)]
        if status == "ustarel":
            for r in rows:
                r.update({"status": "archived", "nalichie": "unknown", "sostoyanie": "ne_goden", "prichina": "в архиве", "v_3d": False, "stili_goden": []})
        files[f"tovary-{mid}.json"] = {"sdelano": sd, "mid": mid, "magazin": host, "tovary": rows}
        akt = [r for r in rows if r["status"] == "active"]
        sost = {k: sum(1 for r in rows if r["sostoyanie"] == k) for k in ("model_est", "goden_net_modeli", "ne_goden", "ne_nuzhna")}
        runs = zapuski(len(akt) or n, itog, rnd, now) if itog else []
        if mid == 990003:
            runs = [dict(r, vzyato=r["vzyato"] + 0) for r in runs]
        fidy[str(mid)] = runs
        fid_list = [{"fid": f"primer{mid}{k}", "adres": None, "istochnik": "выдуманный пример" + (" (основной)" if k == 0 else " (второй, нет данных)"),
                     "sostoyanie": "fresh" if k == 0 and itog else "net_dannyh", "offerov": int(n * 1.2) if k == 0 else 0,
                     "data_fajla": (now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M") if k == 0 and itog else None, "mids": [mid], "bez_magazina": False} for k in range(nfid)]
        fajly += [{k: v for k, v in f.items() if k != "adres"} for f in fid_list]
        mags.append({
            "mid": mid, "magazin": host, "tovarov": len(rows), "aktivnyh": len(akt), "v_nalichii": sum(1 for r in akt if r["nalichie"] == "in_stock"),
            "v_3d": sum(1 for r in rows if r["v_3d"]), "sostoyaniya": sost,
            "obnovlen": _db(now - timedelta(days=9 if status == "ustarel" else 0, hours=0 if status != "ok" else 1)) if True else None,
            "status": status, "status_fraza": {"ok": "Успех", "karantin": "Карантин", "ustarel": "Давно не обновлялся"}[status], "fidov": nfid, "zapuskov": len(runs),
            "fidy_spisok": [{"fid": f["fid"], "adres": None, "istochnik": f["istochnik"], "sostoyanie": f["sostoyanie"], "offerov": f["offerov"], "data_fajla": f["data_fajla"], "mids": [mid], "bez_magazina": False} for f in fid_list],
            "pusto": status == "ustarel", "posledniy_zapusk": runs[0] if runs else None,
        })
    files["magaziny.json"] = {
        "sdelano": sd,
        "raspisanie": {"cron": "40 10 * * *", "poyas": "UTC (зимой = Лондон)", "istochnik": "выдуманный пример", "posledniaya_zagruzka": _db(now - timedelta(hours=3)),
                       "sleduyushchij_start": _iso((now + timedelta(days=1)).replace(hour=10, minute=40, second=0)), "zagruzka_okolo": "через ≈1 ч после старта"},
        "fajly_fidov": fajly, "stili_porog": STIL_POROG, "stili_poryadok": STILI, "magaziny": mags, "fidy": fidy, "propusheno_strok": 0, "primer": True,
    }
    return files


def baity(obj: dict) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def plan(files: dict[str, dict], d: str) -> tuple[dict[str, bytes], list[str]]:
    """(что писать, что мешает). Мешает: файл есть, но его нет в нашем списке или он изменён."""
    data = {k: baity(v) for k, v in files.items()}
    mine = {}
    mp = os.path.join(d, MANIFEST)
    if os.path.exists(mp):
        try:
            mine = json.load(open(mp, encoding="utf-8")).get("files", {})
        except (OSError, ValueError):
            raise Otkaz(f"{mp} не читается — не трогаю каталог")
    bad = []
    for name in data:
        p = os.path.join(d, name)
        if os.path.exists(p):
            cur = sha(open(p, "rb").read())
            if name not in mine or mine[name] != cur:
                bad.append(f"{name}: уже есть и не наш (или изменён)")
    return data, bad


def zapis(path: str, b: bytes) -> None:
    tmp = f"{path}.tmp-primer"
    with open(tmp, "wb") as f:
        f.write(b)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def proba(d: str, now: datetime, vyvod=print) -> int:
    files = postroit(now)
    data, bad = plan(files, d)
    vyvod(f"каталог: {d} ({'есть' if os.path.isdir(d) else 'будет создан'})")
    for k, b in data.items():
        vyvod(f"  {k}: {len(b) / 1024:.0f} КБ" + (f", товаров {len(files[k]['tovary'])}" if k.startswith("tovary-") else f", магазинов {len(files[k]['magaziny'])}"))
    for x in bad:
        vyvod(f"МЕШАЕТ: {x}")
    if bad:
        raise Otkaz("есть чужие файлы — --vypolnit откажет")
    vyvod("ПРОБА: ничего не записано")
    return 0


def vypolnit(d: str, now: datetime, vyvod=print) -> int:
    files = postroit(now)
    data, bad = plan(files, d)
    if bad:
        raise Otkaz("; ".join(bad))
    os.makedirs(d, exist_ok=True)
    os.chmod(d, 0o755)
    for k, b in data.items():
        zapis(os.path.join(d, k), b)
    manifest = {"primer": True, "sdelano": _iso(now), "files": {k: sha(b) for k, b in data.items()}}
    zapis(os.path.join(d, MANIFEST), baity(manifest))
    vyvod(f"записано файлов: {len(data)} → {d}; список: {MANIFEST}")
    vyvod("ГОТОВО: выдуманный срез каталога. Проверка: Админ → Каталог → Магазины (5 магазинов, hoff.ru «Карантин», divan.ru 120 товаров). Откат: --otkat")
    return 0


def otkat(d: str, vyvod=print) -> int:
    mp = os.path.join(d, MANIFEST)
    if not os.path.exists(mp):
        vyvod("нашего списка нет — удалять нечего")
        return 0
    mine = json.load(open(mp, encoding="utf-8")).get("files", {})
    n = 0
    for k, h in mine.items():
        if os.sep in k or k.startswith(".") or not (k == "magaziny.json" or (k.startswith("tovary-99000") and k.endswith(".json"))):
            raise Otkaz(f"в списке постороннее имя {k!r} — не удаляю")
        p = os.path.join(d, k)
        if os.path.exists(p):
            if sha(open(p, "rb").read()) != h:
                vyvod(f"  {k}: изменён после нас (чужой) — оставлен")
                continue
            os.unlink(p)
            n += 1
    os.unlink(mp)
    vyvod(f"удалено своих файлов: {n}; список снят. Каталог {d} оставлен")
    return 0


def _selftest() -> int:
    bad = []

    def chk(c, n):
        if not c:
            bad.append(n)
    now = datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)
    f = postroit(now)
    chk(set(f) == {"magaziny.json", "tovary-990001.json", "tovary-990002.json", "tovary-990003.json", "tovary-990004.json", "tovary-990005.json"}, "файлы")
    chk(len(f["tovary-990003.json"]["tovary"]) == 120 and f["tovary-990003.json"]["tovary"][0]["name"].startswith("Диван угловой «Монреаль»"), "divan")
    chk(all(t["name"].endswith(PRIMER) for k, v in f.items() if k.startswith("tovary-") for t in v["tovary"]), "пометка «пример»")
    chk(baity(f["magaziny.json"]) == baity(postroit(now)["magaziny.json"]), "детерминированность")
    st = {t["sostoyanie"] for t in f["tovary-990003.json"]["tovary"]}
    chk(st == {"model_est", "goden_net_modeli", "ne_goden", "ne_nuzhna"}, f"все состояния {st}")
    chk([m["status"] for m in f["magaziny.json"]["magaziny"]] == ["karantin", "ok", "ok", "ok", "ustarel"], "статусы")
    chk(not any("password" in json.dumps(v) or "@" in json.dumps(v) for v in f.values()), "без секретов")
    print("selftest: " + ("ОК" if not bad else f"ОШИБКИ: {bad}"))
    return 0 if not bad else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    for k in ("proba", "vypolnit", "otkat", "selftest"):
        g.add_argument(f"--{k}", action="store_true")
    ap.add_argument("--dir", default=os.environ.get("CATALOG_SNAPSHOT_DIR") or DEFAULT_DIR)
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    d = os.path.abspath(a.dir)
    if d in ("/", "/var", "/var/lib", "/etc", "/home", "/root", "/usr") or not d.startswith("/"):
        print(f"ОТКАЗ: странный каталог {d}")
        return 1
    try:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        return proba(d, now) if a.proba else vypolnit(d, now) if a.vypolnit else otkat(d)
    except Otkaz as e:
        print(f"ОТКАЗ: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
