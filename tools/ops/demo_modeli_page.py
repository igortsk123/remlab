#!/usr/bin/env python3
"""Страница «демо моделей» для владельца: у каждого товара слева фото магазина, справа модель Pixal3D БЕЗ переноса фото (крутится),
под ними одна кнопка «Брак» (Z98, владелец TG 3749–3753, 3780–3788). Один скрипт: вход — список товаров/прогонов, выход — страница;
любой следующий запрос («покажи такие-то модели») собирается той же командой.

ПРАВИЛА ВЛАДЕЛЬЦА, на которых стоит страница:
  • БРАКУЕТ ТОЛЬКО ЧЕЛОВЕК (P-064): на странице нет «годен» и нет «брак: причина» от кода. Не нажата «Брак» — товар годен.
    Замечания проверок кода — нейтральной строкой «замечание проверки: …». Замечание ручной строки вида «текст для человека ‖ числа» (Z116, директор 25.12) —
    одной строкой текста без «замечание проверки:», числа — в свёрнутой строке «подробно» (`ZAM_PODROBNO`).
  • Кнопка «Брак» — одна на товар: нажал — в браке, нажал ещё раз — снял. Запись на сервере (`/api/lab/demo-modeli/marks`, кука владельца,
    как у /lab/mesh-audit; таблица `demo_modeli_marks`), после перезагрузки отметки видны. Не принял сервер — кнопка откатывается и говорит почему.
  • Справа ТОЛЬКО Pixal3D до переноса фото: выход шага gen паспорта (`glb_syroy.glb`), «где пиксели переносишь — плохо выходит» (TG 3786/3788).
    Файла нет (шаг не дошёл / не совпал с записью паспорта) — строка «нет модели Pixal3D».
  Нейросеть и платное не зовутся: только чтение готовых прогонов.

ВХОД (можно смешивать, повторять):
  --vhod ФАЙЛ        строки списка (пустые и «# …» пропускаются):
                       • путь к папке товара конвейера (в ней pasport.json);
                       • «магазин:внешнийid» (или «магазин_внешнийid») — тогда нужен --papka;
                       • вручную, через табуляцию: id  glb  фото  замечание  [название  [подпись  [размеры  [glb_после  подпись_до  подпись_после]]]]
                         (glb/фото «-», если нет; glb — модель Pixal3D; подпись — под моделью, размеры — в заголовке карточки). С glb_после
                         карточка — три окна «фото | до | после» (сравнение правки, например подгонки цвета, Z99), подписи — под окнами
                         «до» и «после» (числа мерки). Это частный случай «вариантов» (Z126): 11-й столбец «подпись=путь;подпись=путь» —
                         любое число моделей одного товара в карточке («фото | было | стало | стало 2»), одна кнопка «Брак», крутятся вместе.
  СЛОВА СТРАНИЦЫ: по умолчанию про Pixal3D (прежние страницы). Модель другого способа (TRELLIS.2 + UltraTex и т. п.) — ВСЕГДА задавать
                         --zagolovok, --shapka, --podpis, --net-modeli, иначе страница соврёт про способ (Z126: k6t-30 — TRELLIS + UltraTex).
  --papka ПАПКА      папка конвейера для строк «магазин:id»;
  --spisok ФАЙЛ      список id (через пробел/строки) в --papka — то же, что у драйвера пачки;
  --iz-skriptov МАСКА  скрипты пачки (a-noch-*.sh): берутся пары «--spisok X --papka Y» и файлы «--dop» (карточки MCP: название, тип);
  --dop ФАЙЛ         файл прогона с карточками MCP (dop-*.json) — название, если товара нет в каталоге.

МОДЕЛЬ — `glb_syroy.glb` из папки товара, если паспорт записал его выходом шага gen и хеш файла совпал (старый чужой файл не берём).
  Больше 5 МБ — лёгкая копия (gltfpack, текстура и треугольники по ступеням, как compare_paint_page).
ФОТО — вырезка магазина `rgba.png` → квадрат ≤300 КБ.
ЗАМЕЧАНИЕ ПРОВЕРКИ — причина шага gen, если он не прошёл, кратко.

ПОСТАНОВКА (Z116-n7, владелец TG 6618 «многие стоят не ровно, определение сторон же было в конвейере»): модель ПОКРАСКИ — только после шага
  конвейера `forma` (графы к6/к6т: `shag_forma_post`, постановка `postanovka.py` — низ, поворот, перёд к камере фото, размер по карточке).
  Покраска — флаг --pokraska или файл выхода машины покраски (`POKRASKA_IMENA`: model.glb, model-bake2.glb, glb_cvet.glb) в ручной строке.
  Отметка — рядом с моделью: `rezultat.json` шага (shag «forma», модуль из `FORMA_MODULI`, sha_vyhoda = sha файла) или `pasport.json` прогона, где после
  записи forma (proshla / ne_proshla) есть выход с тем же sha. Нет отметки — сборка отказывает целиком (код 3, список «id: файл: почему»), страница не пишется;
  `publish` отказывает странице, чей status.json не подтверждает проверку постановки. Сырой выход gen намеренно (сравнение способов) —
  --bez-postanovki «причина»: причина пишется в status.json.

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
NAME_RE = r"[a-z0-9][a-z0-9-]{0,60}"
NET_MODELI = "нет модели Pixal3D"
PODPIS = "Модель Pixal3D, без переноса фото"      # подпись под моделью по умолчанию; у ручной строки списка свой 6-й столбец
PODPIS_K6 = "к6: Pixal3D + Direct3D-V3, покраска UltraTex"   # флаг --k6: граф владельца put-c-k6.json (TG 4572); «без переноса фото» — старый способ (Z98), к к6 не относится
SHAPKA = "с моделью Pixal3D"                       # слова в шапке страницы; другой набор — --shapka

FORMA_MODULI = ("tools.scout.konveyer.shag_forma_post", "tools.scout.konveyer.shag_forma")
POKRASKA_IMENA = ("model.glb", "model-bake2.glb", "glb_cvet.glb")     # выход машины покраски (задание /generate, bake2) и шага cvet
BEZ_OTMETKI = "нет отметки шага конвейера «forma» (постановка: ровно, перёд к фото) для этого файла"
# Z167-n2 (владелец TG 6711): ночные модели шли мимо forma, cvet и upak — страница покраски берёт файл, только если он выход upak,
# вход upak — выход cvet, вход cvet — выход forma (sha по цепочке; rezultat-<шаг>.json от tools/scout/konveyer/postanovka_paketom.py
# или pasport.json прогона run.py). Свою цепочку — `--cepochka forma` (только постановка, страница Z116-n7).
CEPOCHKA_POKRASKI = ("forma", "cvet", "upak")
BEZ_CEPOCHKI = "нет цепочки шагов конвейера"


class BezPostanovki(Exception):
    """Модели покраски без отметки шага постановки — страница не собирается."""


def sha256_fayla(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def otmetka_postanovki(glb: str) -> str:
    """'' — файл прошёл шаг конвейера forma (рядом rezultat.json шага или pasport.json прогона с тем же sha выхода); иначе — почему нет."""
    if not os.path.isfile(glb):
        return "файла нет"
    d, s = os.path.dirname(glb), sha256_fayla(glb)
    try:
        z = json.load(open(os.path.join(d, "rezultat.json"), encoding="utf-8"))
        if isinstance(z, dict) and z.get("shag") == "forma" and z.get("modul") in FORMA_MODULI and z.get("sha_vyhoda") == s:
            return ""
    except (OSError, ValueError):
        pass
    try:
        shagi = json.load(open(os.path.join(d, "pasport.json"), encoding="utf-8")).get("shagi") or []
        i = next(n for n, x in enumerate(shagi) if isinstance(x, dict) and x.get("imya") == "forma" and x.get("status") in ("proshla", "ne_proshla"))
        if any(isinstance(v, list) and len(v) > 1 and v[1] == s for x in shagi[i:] if isinstance(x, dict) for v in (x.get("vyhod") or {}).values()):
            return ""
    except (OSError, ValueError, AttributeError, StopIteration):
        pass
    return BEZ_OTMETKI


def _rez_shaga(d: str, shag: str) -> dict:
    try:
        z = json.load(open(os.path.join(d, "rezultat.json" if shag == "forma" else f"rezultat-{shag}.json"), encoding="utf-8"))
        return z if isinstance(z, dict) and z.get("shag") == shag else {}
    except (OSError, ValueError):
        return {}


def otmetka_cepochki(glb: str, cepochka=CEPOCHKA_POKRASKI) -> str:
    """'' — файл есть выход последнего шага цепочки, и каждый шаг взял выход предыдущего (sha); иначе — почему нет."""
    cepochka = tuple(cepochka)
    if cepochka == ("forma",):
        return otmetka_postanovki(glb)
    if not os.path.isfile(glb):
        return "файла нет"
    d, s = os.path.dirname(glb), sha256_fayla(glb)
    zz = {sh: _rez_shaga(d, sh) for sh in cepochka}
    if zz[cepochka[-1]].get("sha_vyhoda") == s and zz["forma"].get("modul") in FORMA_MODULI and all(zz.values()):
        slom = next((b for a, b in zip(cepochka, cepochka[1:]) if not zz[a].get("sha_vyhoda") or zz[a]["sha_vyhoda"] != zz[b].get("sha_vhoda")), None)
        if slom is None:
            return ""
        return f"{BEZ_CEPOCHKI} {'→'.join(cepochka)}: вход шага {slom} — не выход предыдущего"
    try:
        shagi = json.load(open(os.path.join(d, "pasport.json"), encoding="utf-8")).get("shagi") or []
        idx, ot = [], 0
        for sh in cepochka:
            i = next(n for n in range(ot, len(shagi)) if isinstance(shagi[n], dict) and shagi[n].get("imya") == sh and (shagi[n].get("vyhod") or sh == "forma"))
            idx.append(i)
            ot = i + 1
        if any(isinstance(v, list) and len(v) > 1 and v[1] == s for v in (shagi[idx[-1]].get("vyhod") or {}).values()):
            return ""
    except (OSError, ValueError, AttributeError, StopIteration):
        pass
    net = next((sh for sh in cepochka if not zz[sh]), cepochka[-1])
    return f"{BEZ_CEPOCHKI} {'→'.join(cepochka)} для этого файла (нет шага {net})"


def otkazy_postanovki(items: list[dict], pokraska: bool, cepochka=("forma",)) -> list[str]:
    """Модели покраски (флаг или имя файла выхода покраски) без отметки шагов конвейера → строки «id: файл: почему»."""
    out = []
    for e in items:
        puti = [e.get("glb"), e.get("posle_glb")] + [p for _, p in e.get("varianty") or []]
        for p in dict.fromkeys(x for x in puti if x):
            if pokraska or os.path.basename(p) in POKRASKA_IMENA:
                why = otmetka_cepochki(os.path.expanduser(p), cepochka)
                if why:
                    out.append(f"{e['id']}: {p}: {why}")
    return out


# причина шага gen → кратко для человека (первое совпадение). Не нашлось — первые слова самой причины.
KRATKO = [
    (r"нет задней стенки", "нет задней стенки — сзади видна изнанка"),
    (r"провал там, где в фото предмет.*лиш", "провал в модели и лишний кусок"),
    (r"провал там, где в фото предмет", "в модели провал там, где на фото предмет"),
    (r"лиш\w* кусок|lishnij_kusok", "в модели лишний кусок"),
    (r"машин не было", "машин не было несколько раз подряд"),
    (r"ждёт ресурса", "ждал машину — не дождался"),
    (r"формы TRELLIS\.2 нет", "форму не построили — машина не вернула файл"),
    (r"не вернула модель", "покраска не вернула модель (не хватило памяти карты)"),
    (r"не запускался", "шаг покраски не запускался"),
]


def kratko(prichina: str) -> str:
    p = prichina or ""
    m = re.search(r"IoU (\d+)\s*%\s*<\s*(\d+)\s*%", p)
    if m and not re.search(r"нет задней стенки|провал", p):
        return f"форма не совпала с фото: {m.group(1)} % при норме {m.group(2)} %"
    for rx, txt in KRATKO:
        if re.search(rx, p):
            return txt
    first = re.split(r"[;—]", p, maxsplit=1)[0].strip() or "причина не записана"
    return first[:90]


def razmer(ps: dict) -> str:
    r = (ps.get("vhod") or {}).get("razmery") or {}
    try:
        return f"{r['sh']:g}×{r['g']:g}×{r['v']:g} см"
    except (KeyError, TypeError, ValueError):
        return ""


def _sha8(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()[:8]


def pixal3d(d: str, g: dict | None) -> tuple[str | None, str]:
    """Модель Pixal3D до переноса фото: выход шага gen (`glb_syroy.glb`). → (путь или None, чем объяснить отсутствие).
    Берём только если паспорт записал этот файл выходом gen и хеш совпал: файл прошлого прогона под тем же именем — не наш."""
    out = ((g or {}).get("vyhod") or {}).get("glb_syroy")
    f = os.path.join(d, "glb_syroy.glb")
    if not out:
        return None, "шаг gen не отдал модель"
    if not (os.path.exists(f) and os.path.getsize(f) > 1024):
        return None, "файла нет на диске"
    if len(out) > 1 and out[1] and _sha8(f) != str(out[1])[:8]:
        return None, "файл не совпал с записью паспорта"
    return f, ""


def iz_pasporta(d: str) -> dict:
    ps = json.load(open(os.path.join(d, "pasport.json"), encoding="utf-8"))
    g = next((x for x in ps.get("shagi", []) if x.get("imya") == "gen"), None)
    glb, pochemu = pixal3d(d, g)
    pr = "" if (g and g.get("status") == "proshla") else ((g or {}).get("prichina") or "шаг покраски не запускался")
    zam = kratko(pr) if pr else ""
    if pochemu and pochemu != "шаг gen не отдал модель":
        zam = (zam + "; " if zam else "") + pochemu
    foto = os.path.join(d, "rgba.png")
    return {"id": os.path.basename(d.rstrip("/")), "zamechanie": zam, "glb": glb,
            "foto": foto if os.path.exists(foto) else None, "razmer": razmer(ps), "name": ""}


_BRAK_KODA = re.compile(r"(?i)\b(?:за)?брак\w*|\bне\s+бер[её]м\b|\bотказ\w*|,?\s*модель\s+оста[её]тся\s+прежней")


def bez_braka(t: str) -> str:
    """Бракует ТОЛЬКО человек кнопкой «Брак» (владелец TG 3780–3788, 4260, 4285). Слово кода — шага конвейера, проверки, подписи
    «до/после» — «брак», «забракована», «не берём», «отказ», «модель остаётся прежней» — на странице становится нейтральной «пометкой»:
    код сообщает, человек решает. Единственный признак брака на странице — отметка кнопки с сервера."""
    return _BRAK_KODA.sub(lambda m: "" if "прежней" in m.group(0).lower() else "пометка", t or "")


def varianty_iz(s: str) -> list[tuple[str, str]]:
    """11-й столбец ручной строки: «подпись=путь;подпись=путь» — несколько моделей одного товара в одной карточке (было | стало | стало 2 …);
    они крутятся вместе. Главная схема карточки: «до | после» Z99 (столбцы 8–10) — её частный случай из двух моделей."""
    out: list[tuple[str, str]] = []
    for part in (s or "").split(";"):
        if part.strip() in ("", "-"):
            continue
        if "=" not in part:
            raise ValueError(f"варианты: «подпись=путь;подпись=путь», получено {part!r}")
        pod, path = part.split("=", 1)
        out.append((pod.strip(), os.path.expanduser(path.strip())))
    return out


def razobrat_vhod(lines: list[str], papka: str = "") -> list[dict]:
    """Строки списка → записи (см. «ВХОД» в шапке). Папка без паспорта — запись «нет модели Pixal3D + замечание», не молчание.
    Тексты кода (замечание, подписи до/после) — через bez_braka: брак ставит только кнопка человека."""
    out = [{**e, **{k: bez_braka(e[k]) for k in ("zamechanie", "podpis_do", "podpis_posle") if e.get(k)}} for e in _razobrat_vhod(lines, papka)]
    for e in out:
        if e.get("varianty"):
            e["varianty"] = [(bez_braka(pod), path) for pod, path in e["varianty"]]
    return out


def _razobrat_vhod(lines: list[str], papka: str = "") -> list[dict]:
    out: list[dict] = []
    for raw in lines:
        ln = raw.rstrip("\n")
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if "\t" in ln:
            c = [x.strip() for x in ln.split("\t")]
            if len(c) < 4:
                raise ValueError(f"строка вручную: id<TAB>glb<TAB>фото<TAB>замечание[<TAB>название]: {ln!r}")
            # 6-й столбец — подпись под моделью (не Pixal3D: каталожные меши Hunyuan и копии /rt/), 7-й — размеры каталога для заголовка карточки,
            # 8–10-й — сравнение правки «до/после»: glb после, подпись под «до», подпись под «после» (Z99)
            c += [""] * (11 - len(c))
            var = varianty_iz(c[10])
            out.append({"id": c[0], "zamechanie": c[3], "glb": var[0][1] if var else (None if c[1] in ("", "-") else c[1]), "varianty": var,
                        "foto": None if c[2] in ("", "-") else c[2], "razmer": c[6], "name": c[4], "podpis": c[5],
                        "posle_glb": None if c[7] in ("", "-") else c[7], "podpis_do": c[8], "podpis_posle": c[9]})
            continue
        s = ln.strip()
        d = s if os.path.isdir(os.path.expanduser(s)) else os.path.join(os.path.expanduser(papka), s.replace(":", "_", 1)) if papka else s
        d = os.path.expanduser(d)
        if os.path.exists(os.path.join(d, "pasport.json")):
            out.append(iz_pasporta(d))
        else:
            out.append({"id": os.path.basename(d.rstrip("/")) or s, "zamechanie": "прогона нет: паспорта не нашли",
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


def dop_iz(maska: str | None, dopy: list[str] | None) -> tuple[dict[str, str], dict[str, str]]:
    """Карточки товаров MCP, которыми шёл конвейер: файлы «--dop X.json» скриптов пачки (маска) и явные --dop.
    → (тип товара, название) по «магазин_id». Название отсюда — второй источник после каталога dev: товара в каталоге уже может не быть,
    а карточка MCP в прогоне осталась."""
    roli: dict[str, str] = {}
    imena: dict[str, str] = {}
    files = [os.path.expanduser(d) for d in dopy or []]
    for sh in sorted(glob.glob(os.path.expanduser(maska))) if maska else []:
        files += [os.path.expanduser(d) for d in re.findall(r"--dop (\S+)", open(sh, encoding="utf-8").read())]
    for dp in files:
        try:
            d = json.load(open(dp, encoding="utf-8"))
        except Exception:  # noqa: BLE001 — нет файла/не тот вид: тип и название не обязательны
            continue
        for k, v in (d.get("roli") or {}).items():
            roli[k.replace(":", "_", 1)] = str(v)
        for k, v in (d.get("kartochki") or {}).items():
            if isinstance(v, dict):
                kk = k.replace(":", "_", 1)
                if v.get("name"):
                    imena[kk] = str(v["name"])
                if v.get("role") and kk not in roli:
                    roli[kk] = str(v["role"])
    return roli, imena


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
    uniq: list[dict] = []
    for e in out:
        e["id"] = re.sub(r"[^A-Za-z0-9_-]", "_", e["id"].replace(":", "_", 1))   # id идёт в имя файла, в ссылку и в запись сервера
        if e["id"] in seen:       # товар в двух списках — одна карточка (важнее вторая запись: она свежее по порядку списка)
            uniq = [x for x in uniq if x["id"] != e["id"]]
        seen.add(e["id"])
        uniq.append(e)
    roli, imena = dop_iz(a.iz_skriptov, getattr(a, "dop", None))
    for e in uniq:
        e["role"] = roli.get(e["id"], "")
        e["name_dop"] = imena.get(e["id"], "")
    return uniq


def _cpp():
    """compare_paint_page (лёгкие копии, фото, название из каталога) — подгружается по требованию: тяжёлые импорты (numpy)."""
    spec = importlib.util.spec_from_file_location("compare_paint_page", os.path.join(HERE, "compare_paint_page.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("compare_paint_page", mod)
    spec.loader.exec_module(mod)
    return mod


def model_kopiya(src: str, mdir: str, mid: str, cpp) -> dict:
    """Модель ≤5 МБ кладём как есть (имя с хешем — rsync --size-only не пропустит замену); больше — лёгкая копия, один раз на содержимое."""
    h = _sha8(src)
    dst = os.path.join(mdir, f"{mid}-{h}.glb")
    if not os.path.exists(dst):
        if os.path.getsize(src) <= LIMIT:
            shutil.copyfile(src, dst)
        else:
            cpp.light_copy(open(src, "rb").read(), dst)
    return {"file": f"m/{mid}-{h}.glb", "size": os.path.getsize(dst)}


FOTO_MAX = 1200   # длинная сторона фото на странице, пикс.: только уменьшаем, не растягиваем (владелец TG 4287/4288: 480×480 — сжатое)


def foto_kopiya(src: str, mdir: str, mid: str, cpp) -> dict:
    """Фото товара для колонки «фото». Вырезка с прозрачным фоном (rgba.png) — PNG как есть: обрезка по силуэту, без серого фона и без JPEG;
    прочие фото — прежней копией магазина (cpp.ref_photo)."""
    h = _sha8(src)
    if src.lower().endswith(".png"):
        from PIL import Image
        dst = os.path.join(mdir, f"{mid}-{h}.png")
        if not os.path.exists(dst):
            im = Image.open(src)
            if im.mode == "RGBA" and im.getbbox():
                im = im.crop(im.getchannel("A").getbbox() or im.getbbox())
            if max(im.size) > FOTO_MAX:
                im.thumbnail((FOTO_MAX, FOTO_MAX), Image.LANCZOS)
            im.save(dst, optimize=True)
        return {"file": f"m/{mid}-{h}.png", "size": os.path.getsize(dst)}
    dst = os.path.join(mdir, f"{mid}-{h}.jpg")
    if not os.path.exists(dst):
        cpp.ref_photo(src, dst)
    return {"file": f"m/{mid}-{h}.jpg", "size": os.path.getsize(dst)}


def okna_modelej(e: dict) -> list[dict]:
    """Модели карточки: несколько (варианты — главная схема) или пусто (одна модель — прежняя карточка «фото | модель»).
    «До | после» Z99 (glb_после, подписи до/после) — частный случай: два варианта с жирными «До» и «После» и числами мерки в подписи."""
    if e.get("varianty"):
        return [{"glb": path, "zag": "", "podpis": pod, "alt": pod} for pod, path in e["varianty"]]
    if e.get("posle_glb") and e.get("glb"):
        return [{"glb": e["glb"], "zag": "До", "podpis": e.get("podpis_do") or "", "alt": "модель до"},
                {"glb": e["posle_glb"], "zag": "После", "podpis": e.get("podpis_posle") or "", "alt": "модель после"}]
    return []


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
    bez = (getattr(a, "bez_postanovki", None) or "").strip()
    cep = tuple(getattr(a, "cepochka", None) or CEPOCHKA_POKRASKI)
    otk = [] if bez else otkazy_postanovki(items, bool(getattr(a, "pokraska", False)), cep)
    if otk:
        raise BezPostanovki(otk)
    for e in items:
        e.setdefault("podpis_foto", getattr(a, "podpis_foto", None) or "Фото магазина")
        if getattr(a, "k6", False) and not e.get("podpis") and not getattr(a, "podpis", None):   # подпись к6 — карточкам без своей (6-й столбец и явный --podpis главнее)
            e["podpis"] = PODPIS_K6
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
            nm = nm or e.get("name_dop") or ""      # каталога нет — название из карточки MCP прогона
            tip = (e.get("role") or "").strip()
            nomer = mid.split("_")[-1][-6:]
            e["name"] = nm or (f"{tip.capitalize()} — название не найдено, №{nomer}" if tip else f"Название не найдено, №{nomer}")
        e["model"] = e["fotofile"] = None
        e["models"] = []
        e["otkaz"] = ""
        try:
            if e["glb"]:
                e["model"] = model_kopiya(e["glb"], mdir, mid, cpp)
            for sp in okna_modelej(e):
                e["models"].append({**(e["model"] if sp["glb"] == e["glb"] else model_kopiya(sp["glb"], mdir, mid, cpp)),
                                    **{k: sp[k] for k in ("zag", "podpis", "alt")}})
            if e["models"]:
                e["model"] = e["models"][0]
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
    items.sort(key=lambda e: (e["model"] is None, bool(e["zamechanie"])))   # сперва с моделью (без замечаний выше), потом «нет модели Pixal3D»
    open(os.path.join(out, "index.html"), "w", encoding="utf-8").write(render(items, a.zagolovok, a.name, getattr(a, "shapka", None) or SHAPKA,
                                                                  getattr(a, "podpis", None) or PODPIS, getattr(a, "net_modeli", None) or NET_MODELI))
    s_modelyu = sum(1 for e in items if e["model"])
    stat = {"built": time.strftime("%H:%M:%S", time.gmtime()) + " UTC", "total": len(items), "s_modelyu": s_modelyu,
            "bez_modeli": len(items) - s_modelyu, "s_zamechaniem": sum(1 for e in items if e["zamechanie"]),
            "otkazy": [{"id": e["id"], "why": e["otkaz"]} for e in items if e["otkaz"]],
            "max_model": max([e["model"]["size"] for e in items if e["model"]] or [0]),
            "postanovka": {"provereno": not bez, "bez_postanovki": bez, "pokraska": bool(getattr(a, "pokraska", False)), "cepochka": list(cep)},
            "items": [{"id": e["id"], "name": e["name"], "model": bool(e["model"]), "zamechanie": e["zamechanie"]} for e in items]}
    json.dump(stat, open(os.path.join(out, "status.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return stat


ZAM_PODROBNO = "‖"      # «текст для человека ‖ числа проверки»: текст — строкой, числа — свёрнуто «подробно» (Z116, директор 25.12)


def zam_html(zamechanie: str) -> str:
    """Замечание под моделью. С `ZAM_PODROBNO` — текст для человека и свёрнутое «подробно»; без него — прежняя строка «замечание проверки: …»."""
    x = html.escape
    if not zamechanie:
        return ""
    if ZAM_PODROBNO not in zamechanie:
        return f'<div class="zam">замечание проверки: {x(zamechanie)}</div>'
    tekst, podr = (s.strip() for s in zamechanie.split(ZAM_PODROBNO, 1))
    return (f'<div class="zam">{x(tekst)}' + (f'<details class="podr"><summary>подробно</summary>{x(podr)}</details>' if podr else '') + '</div>')


def karta(e: dict, n: int, podpis: str = PODPIS, net_modeli: str = NET_MODELI) -> str:
    x = html.escape
    nm = x(e["name"])
    razm = f' <small>{x(e["razmer"])}</small>' if e["razmer"] else ""
    zam = zam_html(e["zamechanie"])
    knopka = f'<button type="button" class="brak" data-item="{x(e["id"])}" aria-pressed="false">Брак</button>'
    if not e["model"]:
        im = (f'<img src="{e["fotofile"]["file"]}" alt="Фото магазина — {nm}" loading="lazy">' if e["fotofile"] else '<span class="noimg"></span>')
        why = f' ({x(e["otkaz"])})' if e["otkaz"] else ""
        return (f'<div class="nd" id="p{n}" data-item="{x(e["id"])}">{im}<div class="nd-t"><b>{nm}</b>{razm}'
                f'<div class="nm">{x(net_modeli)}{why}</div>{zam}</div>{knopka}</div>')
    pf = x(e.get("podpis_foto") or "Фото магазина")
    foto = (f'<figure class="ref"><img src="{e["fotofile"]["file"]}" alt="{pf} — {nm}" loading="lazy"><figcaption>{pf}</figcaption></figure>'
            if e["fotofile"] else '<figure class="ref"><div class="none">Фото магазина не найдено</div></figure>')
    pod = e.get("podpis") or podpis

    def okno(m: dict, alt: str, podp: str) -> str:
        return (f'<figure><model-viewer data-pair="{n}" src="{m["file"]}" camera-controls touch-action="pan-y" loading="lazy" reveal="auto" '
                f'shadow-intensity="0.8" exposure="1" environment-image="neutral" camera-orbit="30deg 70deg auto" interaction-prompt="none" '
                f'alt="{nm} — {alt}"></model-viewer><figcaption>{podp} · {m["size"]/1e6:.1f} МБ · крутите пальцем или мышью</figcaption></figure>')
    ms = e.get("models") or []
    if len(ms) > 1:             # несколько моделей товара (варианты; «до | после» Z99 — два): фото | модель | модель …, крутятся вместе
        mv = "".join(okno(m, x(m["alt"]), (f'<b>{x(m["zag"])}</b>' + (f' · {x(m["podpis"])}' if m["podpis"] else "")) if m["zag"] else x(m["podpis"] or pod))
                     for m in ms)
        tri = {2: " tri", 3: " r4", 4: " r5"}.get(len(ms), " r5")
    else:
        mv, tri = okno(e["model"], x(e.get("podpis") or (podpis if podpis != PODPIS else "модель Pixal3D")), x(pod)), ""
    return (f'<section class="pair" id="p{n}" data-item="{x(e["id"])}"><h2><span class="n">{n}</span> {nm}{razm}</h2>'
            f'<div class="row{tri}">{foto}{mv}</div><div class="bar">{knopka}{zam}</div></section>')


def render(items: list[dict], zagolovok: str, name: str = "demo-modeli", shapka: str = SHAPKA,
           podpis: str = PODPIS, net_modeli: str = NET_MODELI) -> str:
    cards, nd = [], []
    for k, e in enumerate(items, 1):
        (cards if e["model"] else nd).append(karta(e, k, podpis, net_modeli))
    parts = ["\n".join(cards)]
    if nd:
        parts.append(f'<h3 class="ndh">{html.escape(net_modeli)}</h3><div class="ndl">' + "\n".join(nd) + "</div>")
    return (PAGE.replace("@@SHAPKA@@", html.escape(shapka)).replace("@@TITLE@@", html.escape(zagolovok)).replace("@@NAME@@", html.escape(name))
            .replace("@@M@@", str(len(cards))).replace("@@N@@", str(len(nd))).replace("@@ALL@@", str(len(items)))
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
  #msg { display: none; margin: 6px 0 0; padding: 6px 10px; border-radius: 8px; background: #fff3cd; color: #6a4b00; font-size: 14px; }
  #msg a { color: inherit; }
  main { padding: 0 16px 40px; max-width: 1100px; margin: 0 auto; }
  .pair { margin: 22px 0 30px; scroll-margin-top: 52px; }
  h2 { font-size: 16px; margin: 0 0 8px; font-weight: 600; }
  h2 small, .nd small { font-weight: 400; color: #666; margin-left: 6px; }
  .n { display: inline-block; min-width: 24px; text-align: center; background: #222; color: #fff; border-radius: 12px; font-size: 13px; padding: 1px 6px; }
  .row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 10px; }
  .row.tri { grid-template-columns: repeat(3, minmax(0, 1fr)); } .row.r4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .row.r5 { grid-template-columns: repeat(5, minmax(0, 1fr)); }
  .ref img { width: 100%; aspect-ratio: 1; object-fit: contain; background: transparent; border-radius: 10px; display: block; }
  figure { margin: 0; }
  model-viewer { width: 100%; aspect-ratio: 1; height: auto; background: #f4f4f2; border-radius: 10px; --poster-color: #f4f4f2; }
  .none { aspect-ratio: 1; display: flex; align-items: center; justify-content: center; text-align: center; background: #efefec; border: 2px dashed #c4c4be; border-radius: 10px; color: #777; padding: 8px; }
  figcaption { font-size: 13px; color: #555; padding: 4px 2px; }
  .bar { display: flex; gap: 12px; align-items: center; margin-top: 8px; flex-wrap: wrap; }
  .zam { font-size: 14px; color: #666; }
  .zam .podr summary { cursor: pointer; color: #888; font-size: 13px; }
  button.brak { font: inherit; font-size: 15px; font-weight: 600; padding: 8px 18px; border-radius: 8px; border: 2px solid #b94a4a; background: #fff; color: #8c1d1d; cursor: pointer; flex: none; }
  button.brak[aria-pressed="true"] { background: #b94a4a; color: #fff; }
  button.brak[aria-pressed="true"]::after { content: " — в браке (нажмите, чтобы снять)"; font-weight: 400; font-size: 13px; }
  button.brak:disabled { opacity: .6; }
  .pair.isbrak .row { outline: 3px solid #b94a4a; outline-offset: 3px; border-radius: 10px; }
  .ndh { margin: 34px 0 8px; font-size: 15px; color: #555; }
  .ndl { display: grid; gap: 6px; }
  .nd { display: flex; gap: 10px; align-items: center; background: #f4f4f2; border-radius: 8px; padding: 6px 10px; font-size: 14px; }
  .nd.isbrak { outline: 3px solid #b94a4a; }
  .nd img, .nd .noimg { width: 56px; height: 56px; object-fit: contain; background: #fff; border-radius: 6px; flex: none; }
  .nd-t { flex: 1; min-width: 0; }
  .nd .nm { color: #444; margin-top: 2px; }
  .nd .zam { margin-top: 2px; }
  @media (max-width: 760px) {
    header { padding: 5px 12px; } header b { font-size: 14px; } header span { font-size: 12px; }
    main { padding: 0 12px 40px; }
    .pair { scroll-margin-top: 92px; }
    .row, .row.tri, .row.r4, .row.r5 { grid-template-columns: 1fr; }
    .ref img { aspect-ratio: auto; height: 26vh; }
    .none { aspect-ratio: auto; height: 120px; }
    model-viewer { aspect-ratio: auto; height: 38vh; min-height: 230px; }
    header .t { display: none; }
    .nd { flex-wrap: wrap; } .nd button.brak { width: 100%; }
  }
</style>
</head>
<body data-page="@@NAME@@">
<header><b>@@TITLE@@</b> <span>— @@SHAPKA@@ @@M@@, без модели @@N@@ (всего @@ALL@@) · в браке: <span id="nbad">…</span><span class="t"> · @@BUILT@@</span></span><div id="msg"></div></header>
<main>
@@CARDS@@
</main>
<script>
// Несколько моделей одного товара (data-pair): камера одной двигает камеры остальных (угол и наклон; приближение у каждой своё).
(function () {
  var lock = false, by = {};
  document.querySelectorAll('model-viewer[data-pair]').forEach(function (m) { (by[m.dataset.pair] = by[m.dataset.pair] || []).push(m); });
  Object.keys(by).forEach(function (k) {
    var g = by[k]; if (g.length < 2) return;
    g.forEach(function (a) {
      a.addEventListener('camera-change', function (ev) {
        if (lock || !ev.detail || ev.detail.source === 'none') return;
        var o = a.getCameraOrbit(); lock = true;
        g.forEach(function (b) { if (b !== a) b.cameraOrbit = o.theta + 'rad ' + o.phi + 'rad auto'; });
        setTimeout(function () { lock = false; }, 0);
      });
    });
  });
})();
// «Брак» — только человек. Состояние живёт на сервере (/api/lab/demo-modeli/marks); не нажата — отметки нет.
(function () {
  var page = document.body.dataset.page, API = '/api/lab/demo-modeli/marks', msg = document.getElementById('msg'), nbad = document.getElementById('nbad');
  function say(html) { if (html) { msg.innerHTML = html; msg.style.display = 'block'; } else { msg.style.display = 'none'; } }
  function holder(b) { return b.closest('[data-item]'); }
  function paint(b, bad) { b.setAttribute('aria-pressed', bad ? 'true' : 'false'); holder(b).classList.toggle('isbrak', bad); }
  function count() { nbad.textContent = document.querySelectorAll('button.brak[aria-pressed="true"]').length; }
  function why(r) {
    if (r.status === 401) return 'Нет входа владельца — откройте <a href="/lab/mesh-audit">вход</a> и вернитесь на эту страницу. Отметка не записана.';
    return 'Сервер не принял отметку (' + r.status + '). Отметка не записана.';
  }
  var btns = document.querySelectorAll('button.brak');
  fetch(API + '?page=' + encodeURIComponent(page), { credentials: 'same-origin', cache: 'no-store' }).then(function (r) {
    if (!r.ok) { nbad.textContent = '?'; say(why(r)); return null; }
    return r.json();
  }).then(function (j) {
    if (!j) return;
    var bad = {}; (j.bad || []).forEach(function (i) { bad[i] = 1; });
    btns.forEach(function (b) { paint(b, !!bad[b.dataset.item]); }); count();
  }).catch(function () { nbad.textContent = '?'; say('Нет связи с сервером — отметки не загрузились.'); });
  btns.forEach(function (b) {
    b.addEventListener('click', function () {
      var want = b.getAttribute('aria-pressed') !== 'true';
      b.disabled = true; paint(b, want); count();
      fetch(API, { method: 'POST', credentials: 'same-origin', headers: { 'content-type': 'application/json' },
                   body: JSON.stringify({ page: page, item: b.dataset.item, bad: want }) })
        .then(function (r) { if (!r.ok) { paint(b, !want); say(why(r)); } else { say(''); } })
        .catch(function () { paint(b, !want); say('Нет связи с сервером. Отметка не записана.'); })
        .then(function () { b.disabled = false; count(); });
    });
  });
})();
</script>
</body>
</html>
"""


def publish(out: str, name: str) -> str:
    out = os.path.expanduser(out)
    try:
        pst = json.load(open(os.path.join(out, "status.json"), encoding="utf-8")).get("postanovka")
    except (OSError, ValueError, AttributeError):
        pst = None
    if not isinstance(pst, dict) or not (pst.get("provereno") or (pst.get("bez_postanovki") or "").strip()):   # собрано до проверки постановки — пересобрать
        raise BezPostanovki([f"{out}: страница собрана без проверки шага постановки (status.json) — пересобрать этой же командой"])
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
    ap.add_argument("--iz-skriptov", help="маска скриптов пачки (a-noch-*.sh): пары --spisok/--papka и файлы --dop берутся из них")
    ap.add_argument("--dop", action="append", help="файл прогона с карточками MCP (dop-*.json): название и тип, если товара нет в каталоге")
    ap.add_argument("--podpis-foto", default=None, help="подпись колонки фото (по умолчанию «Фото магазина»), напр. «фото divan.ru»")
    ap.add_argument("--k6", action="store_true", help="подпись под моделью — «к6: Pixal3D + Direct3D-V3, покраска UltraTex» вместо «без переноса фото» (карточкам без своей подписи)")
    ap.add_argument("--podpis", default=None, help="подпись под моделью, если у строки списка нет своей (6-й столбец). Не Pixal3D (TRELLIS, UltraTex, каталожные меши) — задать свою (главнее --k6)")
    ap.add_argument("--net-modeli", default=None, help="слова для товара без модели («нет модели Pixal3D» по умолчанию)")
    ap.add_argument("--zagolovok", default="Модели Pixal3D: фото слева, модель справа")
    ap.add_argument("--shapka", default=SHAPKA, help="слова шапки перед числом моделей (по умолчанию «с моделью Pixal3D»; для каталожных мешей — «с моделью»)")
    ap.add_argument("--out", help="куда собрать страницу (по умолчанию ~/remlab-logs/demo-modeli/<name>)")
    ap.add_argument("--name", default="demo-modeli", help="папка на проде: /opt/remlab/test/<name>/ (латиница, цифры, дефис); он же имя страницы в записи «Брак»")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--pokraska", action="store_true", help="страница покраски: каждая модель — только после шагов конвейера (--cepochka; Z116-n7, Z167-n2)")
    ap.add_argument("--cepochka", type=lambda v: tuple(x for x in v.split(",") if x), default=CEPOCHKA_POKRASKI,
                    help="шаги, которые модель покраски обязана пройти: forma,cvet,upak (по умолчанию) или forma")
    ap.add_argument("--bez-postanovki", default=None, help="сырой выход gen намеренно (сравнение способов): причина — в status.json; отметка постановки не требуется")
    a = ap.parse_args(argv)
    if not re.fullmatch(NAME_RE, a.name):
        ap.error("--name: латиница, цифры, дефис")
    if not (a.vhod or a.spisok or a.iz_skriptov):
        ap.error("нужен вход: --vhod, --spisok или --iz-skriptov")
    a.out = a.out or os.path.join(HOME, "remlab-logs", "demo-modeli", a.name)
    try:
        st = sobrat(a)
    except BezPostanovki as e:
        print(f"ОТКАЗ: модели покраски без шага постановки ({len(e.args[0])}) — страница не собрана:", *e.args[0], sep="\n  ", file=sys.stderr)
        return 3
    print(f"всего {st['total']}: с моделью Pixal3D {st['s_modelyu']}, без модели {st['bez_modeli']}, с замечанием проверки {st['s_zamechaniem']}; "
          f"отказов {len(st['otkazy'])}, самая большая модель {st['max_model']/1e6:.1f} МБ; страница {a.out}/index.html")
    if a.publish and st["total"]:
        try:
            print("выложено:", publish(a.out, a.name))
        except BezPostanovki as e:
            print("ОТКАЗ выкладки:", *e.args[0], sep="\n  ", file=sys.stderr)
            return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
