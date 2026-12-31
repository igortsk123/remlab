#!/usr/bin/env python3
"""Z3486 (Z-A09, Астра §6.1, §6.3, §8.2): свод результата на 67 товаров ТОЛЬКО из протоколов интегратора (Z3405).

Что считает (знаменатель всегда 67; всё, чего нет, — «нет данных», а не 0):
  • Q = (PASS_EDITED + PASS_KEEP) / 67; рядом четыре доли: исправлено / не требовало правки / подтверждено независимой проверкой / карточка обновлена;
  • лист по каждому из правил R01–R23 (R22а, R22б): применимо, найдено, исправлено, оставлено по правилу, UNKNOWN, FAIL, внесено новых,
    ложных срабатываний и пропусков (только по независимой разметке владельца из файла эталонов Z3402);
  • по товарам: статус, причина отказа, повторы этапов, время и ресурсы; причины отказов и повторы — сводом.
Каждое число несёт `istochniki` — список файлов протоколов (и этапов), из которых оно получено; хеши входов пишутся в шапку свода.
Один и тот же набор протоколов даёт байт-в-байт тот же свод (без времени запуска и случайности).

Запись дефектов исполнителями (договор, дополняет integrator_kontrakt.md; пока заглушки пишут пусто → «нет данных»):
  stage.json → izmereniya.defekty  = [{"pravilo":"R07","part_id":"d1","oblast":"nozhka-1","sostoyanie":"naiden|ispravlen|ostavlen|unknown|fail|vneseno"}]
  stage.json → izmereniya.primenimo = [{"pravilo":"R07","part_id":"d1"}]   (проверено правилом, дефекта может не быть)
  stage.json → izmereniya.resursy   = {"vremya_s":…, "cpu_s":…, "pamyat_mb":…, "stoimost_usd":…}
Единица учёта — товар + деталь + правило; одна область с трёх ракурсов — один дефект (ключ товар+деталь+правило+область);
при повторной записи той же области выигрывает более поздний этап цепочки. «vneseno» — новое нарушение, внесённое правкой (в «найдено» не входит).
Номеров товаров в коде нет: список 1..67 — это знаменатель плана, а не особый случай."""
import argparse
import csv
import glob
import hashlib
import json
import os
import re
import sys
from collections import Counter, OrderedDict

VSEGO = 67
PORO_Q = 64 / 67 * 100          # Астра §6.6: ≥ 64/67
STAT_OK = ("OK", "KEEP")
STAT_NE_RABOTA = ("ZAGLUSHKA", "NET_KODA", "NE_ZAPUSCHEN", "PLAN")
SOSTOYANIYA = ("naiden", "ispravlen", "ostavlen", "unknown", "fail", "vneseno")

PRAVILA = OrderedDict([
    ("R01", "Потеря карточки или неверный вариант"), ("R02", "Неверное назначение материала из текста"),
    ("R03", "Перепутанные грани пака"), ("R04", "Неполная или смешанная маска"), ("R05", "Повреждение геометрии"),
    ("R06", "Общие UV разных материалов"), ("R07", "Ткань на металле, дереве или пластике"),
    ("R08", "Отсутствует фактура явно названной ткани"), ("R09", "Неверный характер ткани"), ("R10", "Зерно островами"),
    ("R11", "Крупные острова цвета"), ("R12", "Размытые тёмные пятна при видимом зерне"), ("R13", "Мелкие чёрные точки"),
    ("R14", "Разный тон одинаковых деталей"), ("R15", "Неверный оттенок дерева или обивки"),
    ("R16", "Дерево нанесено на окрашенную поверхность"), ("R17", "Дерево гладкое, волокна не видны"),
    ("R18", "Полосатая, синтетическая или повторяющаяся плитка"), ("R19", "Видимый шов текстуры"),
    ("R20", "Рябь края и муар"), ("R21", "Спина, торцы и низ остались без рисунка"),
    ("R22a", "Хром: пятнистый или отсутствует"), ("R22b", "Зеркало: запечённое отражение"),
    ("R23", "Вес, целостность файла, потерянные исправления")])
KOLONKI = ("primenimo", "najdeno", "ispravleno", "ostavleno", "unknown", "fail", "vneseno", "lozhnyh", "propuscheno")


def sha_faila(put):
    h = hashlib.sha256()
    with open(put, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def id_tovara(x):
    m = re.fullmatch(r"\s*n?0*(\d+)\s*", str(x), re.I)
    if not m:
        raise ValueError("не номер товара: %r" % (x,))
    return "n%02d" % int(m.group(1))


def pravilo_norma(s):
    """R07 → R07; «R22а» (кириллица) → R22a; R22 без буквы — не принимается (хром или зеркало?)."""
    t = str(s).strip().replace("а", "a").replace("б", "b").replace("А", "a").replace("Б", "b")
    m = re.fullmatch(r"[Rr]0*(\d{1,2})([ab]?)", t)
    if not m:
        raise ValueError("неизвестное правило %r" % (s,))
    kod = "R%02d%s" % (int(m.group(1)), m.group(2).lower())
    if kod not in PRAVILA:
        raise ValueError("неизвестное правило %r" % (s,))
    return kod


def zagruzit_protokoly(koren):
    """{id: (путь, protokol, sha256)}; повтор товара — ошибка; лишние номера (не 1..67) — в «lishnie»."""
    net, lishnie, oshibki = OrderedDict(), [], []
    nayd = {}
    for put in sorted(glob.glob(os.path.join(koren, "*", "itog-protokol.json"))):
        rel = os.path.relpath(put, koren)
        try:
            p = json.load(open(put, encoding="utf-8"))
            pid = id_tovara(p.get("product_id", os.path.basename(os.path.dirname(put))))
        except (ValueError, json.JSONDecodeError) as e:
            oshibki.append("%s: %s" % (rel, e))
            continue
        if not 1 <= int(pid[1:]) <= VSEGO:
            lishnie.append(rel)
            continue
        if pid in nayd:
            oshibki.append("%s: повторный протокол товара %s (уже %s)" % (rel, pid, nayd[pid]))
            continue
        nayd[pid] = rel
        net[pid] = (rel, p, sha_faila(put))
    return net, lishnie, oshibki


def proverit_protokol(p):
    """Противоречия внутри протокола. PASS с противоречием не засчитывается (защита от подделанного PASS)."""
    pr, es = [], p.get("etapy") or []
    for e in es:
        if e.get("obyazatelnyj", True) and e.get("status") in ("ZAGLUSHKA", "NET_KODA", "NE_ZAPUSCHEN"):
            pr.append("этап %s: %s при PASS" % (e.get("etap"), e.get("status")))
    ves = p.get("ves") or {}
    if ves.get("status") != "ОК":
        pr.append("вес: %s" % (ves.get("status") or "не проверен"))
    if p.get("neopredelennye"):
        pr.append("неопределённых деталей в паспорте: %d" % len(p["neopredelennye"]))
    ch =p.get("cepochka_heshey") or []
    for a, b in zip(ch, ch[1:]):
        if a.get("vyhod") != b.get("vhod"):
            pr.append("цепочка хешей разорвана между %s и %s" % (a.get("etap"), b.get("etap")))
    if not any(e.get("etap") == "proverki" for e in es):
        pr.append("нет этапа proverki")
    return pr


def status_tovara(p):
    """→ (status, причина) для свода: PASS_EDITED | PASS_KEEP | PASS_NEDOSTOVERNO | FAIL | UNKNOWN | INCOMPLETE | PLAN."""
    st = p.get("status")
    if st != "PASS":
        return st or "NET_STATUSA", p.get("prichina", "")
    pr = proverit_protokol(p)
    if pr:
        return "PASS_NEDOSTOVERNO", "; ".join(pr)
    izm = any(e.get("status") == "OK" and e.get("vyhod_sha256") != e.get("vhod_sha256") for e in p.get("etapy") or [])
    return ("PASS_EDITED" if izm else "PASS_KEEP"), ""


def prichina_otkaza(p, st):
    """Короткий ключ причины: этап + статус первого не-OK обязательного этапа, либо вес/паспорт."""
    if st.startswith("PASS_E") or st == "PASS_KEEP":
        return None
    if p.get("ostanovka_pasport"):
        return "паспорт: остановка"
    for e in p.get("etapy") or []:
        if e.get("status") == "FAIL" or e.get("status") == "UNKNOWN":
            return "этап %s: %s" % (e.get("etap"), e["status"])
    if (p.get("ves") or {}).get("status") == "НАРУШЕНИЕ":
        return "вес: НАРУШЕНИЕ"
    if p.get("neopredelennye"):
        return "паспорт: неопределённые детали"
    for e in p.get("etapy") or []:
        if e.get("obyazatelnyj", True) and e.get("status") not in STAT_OK:
            return "этап %s: %s" % (e.get("etap"), e.get("status"))
    if st == "PASS_NEDOSTOVERNO":
        return "PASS не подтверждён протоколом"
    return "прочее: %s" % st


def dannye_etapa_izmereny(p):
    """Товар «измерен» настоящими исполнителями: ни одного обязательного этапа-заглушки/без кода/не запущенного."""
    es = [e for e in p.get("etapy") or [] if e.get("obyazatelnyj", True)]
    return bool(es) and all(e.get("status") not in STAT_NE_RABOTA for e in es)


def sobrat_defekty(pid, rel, p, oshibki):
    """{(pid, part, pravilo, oblast): (sostoyanie, 'rel#etap')}; применимо: {(pid, part, pravilo): источник}."""
    defekty, primenimo = OrderedDict(), OrderedDict()
    for e in p.get("etapy") or []:
        izm = e.get("izmereniya") or {}
        src = "%s#%s" % (rel, e.get("etap"))
        for z in izm.get("primenimo") or []:
            try:
                primenimo[(pid, str(z.get("part_id", "")), pravilo_norma(z["pravilo"]))] = src
            except (ValueError, KeyError) as ex:
                oshibki.append("%s: primenimo: %s" % (src, ex))
        for z in izm.get("defekty") or []:
            try:
                pr = pravilo_norma(z["pravilo"])
                s = z["sostoyanie"]
                if s not in SOSTOYANIYA:
                    raise ValueError("состояние %r" % (s,))
                key = (pid, str(z.get("part_id", "")), pr, str(z.get("oblast", "")))
                defekty[key] = (s, src)         # поздний этап цепочки перекрывает ранний
                primenimo.setdefault(key[:3], src)
            except (ValueError, KeyError) as ex:
                oshibki.append("%s: defekty: %s" % (src, ex))
    return defekty, primenimo


def zagruzit_etalony(put):
    """[(id, pravilo, tip, chast)] только строки, размеченные ВЛАДЕЛЬЦЕМ (кандидаты Астры/p21 — гипотеза, не разметка)."""
    out = []
    for r in csv.DictReader(open(put, encoding="utf-8"), delimiter="\t"):
        if not (r.get("razmetka") or "").strip().lower().startswith("владелец"):
            continue
        if r.get("tip") not in ("defekt", "kontrprimer"):
            continue
        for pr in re.findall(r"R\d{1,2}[abабАБ]?", r.get("pravila") or ""):
            out.append((id_tovara(r["id"]), pravilo_norma(pr), r["tip"]))
    return out


def zagruzit_razdelenie(put):
    return {id_tovara(r["id"]): r["chast"] for r in csv.DictReader(open(put, encoding="utf-8"), delimiter="\t")}


def kvantil(v, q):
    v = sorted(v)
    if not v:
        return None
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 3)


def svod(koren, etalony=None, razdelenie=None):
    protokoly, lishnie, oshibki = zagruzit_protokoly(koren)
    chasti = zagruzit_razdelenie(razdelenie) if razdelenie else {}
    tovary = OrderedDict()
    for n in range(1, VSEGO + 1):
        pid = "n%02d" % n
        if pid not in protokoly:
            tovary[pid] = {"status": "NET_PROTOKOLA", "prichina": "протокола интегратора нет — товар остаётся в знаменателе", "istochnik": None, "chast": chasti.get(pid)}
            continue
        rel, p, sha = protokoly[pid]
        st, pr = status_tovara(p)
        es = p.get("etapy") or []
        rs = {k: 0.0 for k in ("vremya_s", "cpu_s", "pamyat_mb", "stoimost_usd")}
        nayd = {k: False for k in rs}
        for e in es:
            r = (e.get("izmereniya") or {}).get("resursy") or {}
            for k in rs:
                if isinstance(r.get(k), (int, float)):
                    rs[k] += r[k]
                    nayd[k] = True
        povtory = [{"etap": e.get("etap"), "popytok": len(e["popytki"]), "prichiny": sorted({x.get("prichina", "") for x in e["popytki"] if x.get("prichina")})}
                   for e in es if len(e.get("popytki") or []) > 1]
        tovary[pid] = {"status": st, "prichina": pr or p.get("prichina", ""), "klyuch_otkaza": prichina_otkaza(p, st),
                       "izmeren_ispolnitelyami": dannye_etapa_izmereny(p), "istochnik": rel, "sha256_protokola": sha, "chast": chasti.get(pid),
                       "podtverzhdeno_nezavisimo": (st in ("PASS_EDITED", "PASS_KEEP") and
                                                    any(e.get("etap") == "proverki" and e.get("status") == "OK" for e in es)),
                       "povtory": povtory, "resursy": {k: (round(v, 3) if nayd[k] else None) for k, v in rs.items()}}

    def dolya(pred):
        ids = [i for i, t in tovary.items() if pred(t)]
        return {"n": len(ids), "iz": VSEGO, "istochniki": sorted(tovary[i]["istochnik"] for i in ids)}

    def q_chast(chast=None):
        ids = [i for i, t in tovary.items() if chast is None or t.get("chast") == chast]
        ok = [i for i in ids if tovary[i]["status"] in ("PASS_EDITED", "PASS_KEEP")]
        return {"n": len(ok), "iz": len(ids), "q_proc": round(len(ok) / len(ids) * 100, 2) if ids else None,
                "istochniki": sorted(tovary[i]["istochnik"] for i in ok)}
    q = q_chast()
    q["porog_proc"] = round(PORO_Q, 2)
    q["porog_dostignut"] = q["q_proc"] >= round(PORO_Q, 2)
    doli = {"ispravleno": dolya(lambda t: t["status"] == "PASS_EDITED"),
            "ne_trebovalo_pravki": dolya(lambda t: t["status"] == "PASS_KEEP"),
            "podtverzhdeno_nezavisimoj_proverkoj": dolya(lambda t: bool(t.get("podtverzhdeno_nezavisimo"))),
            "kartochka_obnovlena": {"n": None, "iz": VSEGO, "istochniki": [], "prichina_net": "в etapy_integratora.json нет этапа «карточка»"}}

    # --- по правилам
    defekty, primenimo = OrderedDict(), OrderedDict()
    for pid, (rel, p, _) in protokoly.items():
        d, pm = sobrat_defekty(pid, rel, p, oshibki)
        defekty.update(d)
        primenimo.update(pm)
    izmereny = {i for i in tovary if tovary[i].get("izmeren_ispolnitelyami")}
    tab = OrderedDict((r, {k: {"n": None, "istochniki": []} for k in KOLONKI}) for r in PRAVILA)
    for r in PRAVILA:
        yach = tab[r]
        # 0 — только если настоящий исполнитель назвал это правило (проверял или нашёл); иначе «нет данных»
        if any(k[2] == r and k[0] in izmereny for k in list(primenimo) + list(defekty)):
            for k in KOLONKI:
                if k not in ("lozhnyh", "propuscheno"):
                    yach[k]["n"] = 0
        for key, src in primenimo.items():
            if key[2] == r and key[0] in izmereny:
                yach["primenimo"]["n"] += 1
                yach["primenimo"]["istochniki"].append(src)
        for key, (s, src) in defekty.items():
            if key[2] != r or key[0] not in izmereny:
                continue
            if s != "vneseno":
                yach["najdeno"]["n"] += 1
                yach["najdeno"]["istochniki"].append(src)
            tochno = {"ispravlen": "ispravleno", "ostavlen": "ostavleno", "unknown": "unknown", "fail": "fail", "vneseno": "vneseno"}.get(s)
            if tochno:
                yach[tochno]["n"] += 1
                yach[tochno]["istochniki"].append(src)
    # ложные и пропуски — только по независимой разметке владельца
    et = zagruzit_etalony(etalony) if etalony else []
    for pid, pr, tip in et:
        yach = tab[pr]
        if pid not in izmereny:
            continue
        naiden = any(k[0] == pid and k[2] == pr and s in ("naiden", "ispravlen", "ostavlen", "unknown", "fail") for k, (s, _) in defekty.items())
        isto = tovary[pid]["istochnik"]
        if tip == "defekt" and not naiden:
            yach["propuscheno"]["n"] = (yach["propuscheno"]["n"] or 0) + 1
            yach["propuscheno"]["istochniki"].append(isto)
        elif tip == "kontrprimer" and naiden:
            yach["lozhnyh"]["n"] = (yach["lozhnyh"]["n"] or 0) + 1
            yach["lozhnyh"]["istochniki"].append(isto)
        else:
            for k in ("lozhnyh", "propuscheno"):
                if yach[k]["n"] is None:
                    yach[k]["n"] = 0
    for r in tab.values():
        for c in r.values():
            c["istochniki"] = sorted(set(c["istochniki"]))

    otkazy, povtory = {}, {}
    for pid, t in tovary.items():
        if t.get("klyuch_otkaza"):
            otkazy.setdefault(t["klyuch_otkaza"], []).append(pid)
        for pv in t.get("povtory", []):
            povtory.setdefault(pv["etap"], {"tovarov": 0, "popytok_vsego": 0, "prichiny": set(), "istochniki": []})
            z = povtory[pv["etap"]]
            z["tovarov"] += 1
            z["popytok_vsego"] += pv["popytok"]
            z["prichiny"] |= set(pv["prichiny"])
            z["istochniki"].append(t["istochnik"])
    for z in povtory.values():
        z["prichiny"] = sorted(z["prichiny"])
    res = {}
    for k in ("vremya_s", "cpu_s", "pamyat_mb", "stoimost_usd"):
        v = [t["resursy"][k] for t in tovary.values() if t.get("resursy") and t["resursy"][k] is not None]
        res[k] = {"tovarov_s_dannymi": len(v), "summa": round(sum(v), 3) if v else None, "p50": kvantil(v, 0.5), "p95": kvantil(v, 0.95)}
    return {
        "versiya": "svod-67-1", "znamenatel": VSEGO,
        "vhody": {"koren": "протоколы интегратора (путь не пишется: свод не зависит от места)", "protokolov": len(protokoly),
                  "sha256": {pid: v[2] for pid, v in protokoly.items()}, "etalony": os.path.basename(etalony) if etalony else None,
                  "razdelenie": os.path.basename(razdelenie) if razdelenie else None,
                  "etalony_sha256": sha_faila(etalony) if etalony else None, "razdelenie_sha256": sha_faila(razdelenie) if razdelenie else None},
        "Q": q, "Q_po_chastyam": {c: q_chast(c) for c in sorted(set(chasti.values()))}, "doli": doli,
        "statusy": dict(sorted(Counter(t["status"] for t in tovary.values()).items())),
        "tablica_pravil": tab, "tovary": tovary, "prichiny_otkazov": {k: v for k, v in sorted(otkazy.items())},
        "povtory_etapov": dict(sorted(povtory.items())), "resursy": res,
        "porog_gotovnosti_tysyache": {"Q": q["porog_dostignut"], "kriticheskih_propuskov": None, "lozhnyh_ostanovok_proc": None,
                                      "podtverzhdennyh_ispravlenij_proc": None, "prichina": "три последних числа — только после прогона с настоящими исполнителями и разметкой"},
        "lishnie_protokoly": lishnie, "oshibki_chteniya": sorted(oshibki),
    }


def v_chislo(x):
    return "нет данных" if x is None else str(x)


def tekst_md(s):
    q = s["Q"]
    L = ["# Свод на 67 товаров (Z3486)", "",
         "Только из протоколов интегратора; знаменатель 67. Хеш свода: `%s`." % s["svod_sha256"], "",
         "## Q", "", "**Q = %s из %d = %s %%**; порог готовности %s %% (≥ 64/67) — %s." % (
             q["n"], q["iz"], str(q["q_proc"]).replace(".", ","), str(q["porog_proc"]).replace(".", ","), "достигнут" if q["porog_dostignut"] else "НЕ достигнут"), ""]
    for c, v in s["Q_po_chastyam"].items():
        L.append("- %s: %d из %d = %s %%" % (c, v["n"], v["iz"], v["q_proc"]))
    L += ["", "Статусы: " + ", ".join("%s — %d" % kv for kv in s["statusy"].items()), "", "Четыре доли (из 67):", ""]
    for k, v in s["doli"].items():
        L.append("- %s: %s" % (k, v_chislo(v["n"])))
    L += ["", "## Правила R01–R23", "", "| правило | " + " | ".join(KOLONKI) + " |", "|---|" + "---|" * len(KOLONKI)]
    for r, nm in PRAVILA.items():
        L.append("| %s %s | " % (r, nm) + " | ".join(v_chislo(s["tablica_pravil"][r][k]["n"]) for k in KOLONKI) + " |")
    L += ["", "## Причины отказов", ""]
    for k, ids in s["prichiny_otkazov"].items():
        L.append("- %s — %d: %s" % (k, len(ids), ", ".join(ids[:12]) + (" …" if len(ids) > 12 else "")))
    L += ["", "## Повторы этапов", ""]
    for k, z in s["povtory_etapov"].items():
        L.append("- %s: товаров %d, попыток %d; причины: %s" % (k, z["tovarov"], z["popytok_vsego"], "; ".join(z["prichiny"]) or "—"))
    L += ["", "## Ресурсы", ""]
    for k, z in s["resursy"].items():
        L.append("- %s: данных у %d товаров, сумма %s, p50 %s, p95 %s" % (k, z["tovarov_s_dannymi"], v_chislo(z["summa"]), v_chislo(z["p50"]), v_chislo(z["p95"])))
    if s["oshibki_chteniya"] or s["lishnie_protokoly"]:
        L += ["", "## Ошибки чтения", ""] + ["- " + e for e in s["oshibki_chteniya"]] + ["- лишний протокол: " + e for e in s["lishnie_protokoly"]]
    return "\n".join(L) + "\n"


def zapisat(s, papka):
    os.makedirs(papka, exist_ok=True)
    tel = json.dumps(s, ensure_ascii=False, indent=1, sort_keys=True)
    s["svod_sha256"] = hashlib.sha256(tel.encode("utf-8")).hexdigest()
    json.dump(s, open(os.path.join(papka, "svod-67.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    with open(os.path.join(papka, "tablica-pravil.tsv"), "w", encoding="utf-8") as f:
        f.write("\t".join(("pravilo", "nazvanie") + KOLONKI) + "\n")
        for r, nm in PRAVILA.items():
            f.write("\t".join([r, nm] + [v_chislo(s["tablica_pravil"][r][k]["n"]) for k in KOLONKI]) + "\n")
    with open(os.path.join(papka, "tablica-tovarov.tsv"), "w", encoding="utf-8") as f:
        f.write("id\tstatus\tchast\tprichina\tistochnik\tsha256_protokola\tvremya_s\n")
        for pid, t in s["tovary"].items():
            f.write("\t".join([pid, t["status"], t.get("chast") or "", (t.get("prichina") or "").replace("\t", " ").replace("\n", " ")[:200],
                               t.get("istochnik") or "", t.get("sha256_protokola") or "", v_chislo((t.get("resursy") or {}).get("vremya_s"))]) + "\n")
    open(os.path.join(papka, "svod-67.md"), "w", encoding="utf-8").write(tekst_md(s))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--protokoly", required=True, help="папка с <nN>/itog-protokol.json (выход интегратора)")
    ap.add_argument("--etalony", help="etalony.tsv Z3402 (ложные и пропуски — только строки, размеченные владельцем)")
    ap.add_argument("--razdelenie", help="razdelenie-45-22.tsv Z3402")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    s = svod(a.protokoly, a.etalony, a.razdelenie)
    zapisat(s, a.out)
    print("Q = %d из %d (%s %%); статусы: %s; хеш %s" % (s["Q"]["n"], s["Q"]["iz"], s["Q"]["q_proc"], s["statusy"], s["svod_sha256"][:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
