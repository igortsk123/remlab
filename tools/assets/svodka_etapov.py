#!/usr/bin/env python3
"""Z4251 (Астра №11 §3): сводка этапов владельца КОДОМ — по протоколам интегратора, без модели и без cpu1 (лёгкий счёт).

Таблица «этап владельца → исправлено и проверено N/M, прирост к прошлой сводке, что мешает, ссылка „посмотреть новые“»:
цвет · пятна · ткань · дерево · корпус · хром и зеркала, и строка «Полностью годны» (Q = полностью годные / 67).
Отдельно: «правка не требовалась (доказано)» и откаты.

Откуда что (чисел товаров в коде нет — только этапы, правила и формулы):
  • знаменатель M — по применимости: товар входит в этап, если этап есть в его протоколе и не помечен «неприменимо» (изменения `<этап>.status_koda = neprimenimo`
    или причина «неприменимо…» у KEEP); применимость берётся из паспорта через протокол интегратора. Этап «цвет» — по жалобам владельца: файл `--zhaloby`
    (колонки id, zhaloby; строка с непустой жалобой = товар с жалобой); файла нет — «нет данных», а не выдуманное число. Товар без протокола — в «нет протокола», в M не входит;
  • «исправлено и проверено»: этап дал OK и сменил модель (хеш выхода ≠ входа) И независимая проверка прошла (этап `proverki` = OK, по правилам этапа нет ни одного
    найденного/UNKNOWN/FAIL/внесённого дефекта);
  • «правка не требовалась (доказано)»: модель не менялась, но проверка прошла и правила этапа реально измерены (в `primenimo` есть запись по правилу этапа) — без измерения KEEP
    не доказательство;
  • откат: этап со статусом OTKAT или попыткой с признаком `otkat`/словом «откат» в причине; откат не засчитывается ни в «исправлено», ни в «доказано»;
  • «что мешает» — самая частая причина у товаров этапа, не дошедших до «исправлено» или «доказано»; словами, без путей и хешей; прироста нет — причина обязательна;
  • Q = товары со статусом PASS_EDITED/PASS_KEEP по правилам свода Z3486 (svod_67.status_tovara) / 67. Остановки остаются в знаменателе.
Прошлая сводка — файл состояния рядом с выводом (`sostoyanie-proshloj-svodki.json`): из него прирост и «новые» товары. Вывод: svodka-etapov.json (для страницы) и svodka-etapov.md
(MarkdownV2 для Telegram: слать с format=markdownv2). Один и тот же набор протоколов и состояния даёт тот же вывод байт в байт."""
import argparse
import csv
import json
import os
import re
import sys
from collections import Counter, OrderedDict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import svod_67 as S  # noqa: E402

# Этапы владельца: ключ → имя, этапы протокола интегратора, правила проверок S.PRAVILA, откуда знаменатель («pasport» — по применимости, «zhaloby» — по файлу жалоб).
ETAPY_VLADELCA = OrderedDict([
    ("cvet", {"imya": "Цвет", "etapy": ("cvet",), "pravila": ("R14", "R15"), "oblast": "zhaloby"}),
    ("pyatna", {"imya": "Пятна", "etapy": ("pyatna",), "pravila": ("R10", "R11", "R12", "R13"), "oblast": "pasport"}),
    ("tkan", {"imya": "Ткань", "etapy": ("tkan",), "pravila": ("R07", "R08", "R09"), "oblast": "pasport"}),
    ("derevo", {"imya": "Дерево", "etapy": ("derevo", "proverka_dereva"), "pravila": ("R16", "R17", "R18", "R19", "R21"), "oblast": "pasport"}),
    ("korpus", {"imya": "Корпус", "etapy": ("korpus",), "pravila": ("R03", "R04", "R05", "R06"), "oblast": "pasport"}),
    ("hrom", {"imya": "Хром и зеркала", "etapy": ("metall", "zashita"), "pravila": ("R22a", "R22b"), "oblast": "pasport"}),
])
PLOHIE_SOSTOYANIYA = ("naiden", "unknown", "fail", "vneseno")     # «ispravlen» и «ostavlen» (оставлено по правилу) дефектом не считаются
SLOVA_STATUSOV = {"NET_KODA": "исполнителя этапа нет", "ZAGLUSHKA": "этап — заглушка", "NE_ZAPUSCHEN": "этап не запускался", "PLAN": "этап только в плане"}
DONE, PROVEN = "ispravleno_proveryeno", "ne_trebovalas_dokazano"
FNAME_SOSTOYANIE = "sostoyanie-proshloj-svodki.json"


def neprimenimo(e):
    izm = e.get("izmereniya") or {}
    return izm.get("%s.status_koda" % e.get("etap")) == "neprimenimo" or (e.get("status") == "KEEP" and str(e.get("prichina") or "").startswith("неприменимо"))


def otkat(e):
    return e.get("status") == "OTKAT" or any(p.get("otkat") or "откат" in str(p.get("prichina") or "").lower() for p in e.get("popytki") or [])


def slovami(prichina):
    """Причина без путей, хешей и хвоста после «;» — чтобы одинаковое считалось одним."""
    s = re.sub(r"/[\w.\-/]+", "…", str(prichina or "")).split(";")[0]
    s = re.sub(r"\b[0-9a-f]{8,}\b", "…", s).strip()
    return (s[:110] or "причина не названа")


def sost_etapa(pid, rel, p, cfg):
    """→ (класс, причина, откат). Классы: ne_primenimo, net_ispolnitelya, fail, unknown, otkat, ne_podtverzhdeno, ispravleno_proveryeno, ne_trebovalas_dokazano."""
    es = [e for e in p.get("etapy") or [] if e.get("etap") in cfg["etapy"]]
    if not es:
        return "ne_primenimo", "этапа нет в протоколе", False
    es = [e for e in es if not neprimenimo(e)]
    if not es:
        return "ne_primenimo", "неприменимо по паспорту", False
    rollback = any(otkat(e) for e in es)
    for e in es:
        if e.get("status") in S.STAT_NE_RABOTA:
            return "net_ispolnitelya", SLOVA_STATUSOV.get(e["status"], e["status"]) + ": " + e.get("etap", ""), rollback
    for bad, klass in (("FAIL", "fail"), ("UNKNOWN", "unknown"), ("OTKAT", "otkat")):
        for e in es:
            if e.get("status") == bad:
                return klass, slovami(e.get("prichina")), rollback
    if rollback:
        return "otkat", "откат этапа", True
    defekty, primenimo = S.sobrat_defekty(pid, rel, p, [])
    pravila = set(cfg["pravila"])
    plohie = sorted({k[2] for k, (s, _) in defekty.items() if k[2] in pravila and s in PLOHIE_SOSTOYANIYA})
    proverki = [e for e in p.get("etapy") or [] if e.get("etap") == "proverki"]
    if not proverki or proverki[-1].get("status") != "OK":
        why = slovami(proverki[-1].get("prichina")) if proverki else "проверок (proverki) в протоколе нет"
        return "ne_podtverzhdeno", "независимая проверка не пройдена: " + why, False
    if plohie:
        return "ne_podtverzhdeno", "по проверке остались нарушения: " + ", ".join(plohie), False
    if any(e.get("status") == "OK" and e.get("vyhod_sha256") != e.get("vhod_sha256") for e in es):
        return DONE, "", False
    if not any(k[2] in pravila for k in primenimo):
        return "ne_podtverzhdeno", "правила этапа не измерены (нет записей «применимо»): KEEP не доказательство", False
    return PROVEN, "", False


def chitat_zhaloby(put):
    """Товары с жалобой владельца: строки с непустым `zhaloby`."""
    ids = set()
    with open(put, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if (r.get("zhaloby") or "").strip():
                ids.add(S.id_tovara(r["id"]))
    return ids


def svodka(koren, zhaloby=None, proshloe=None):
    """zhaloby — множество id товаров с жалобой или None; proshloe — {этап: {"n": N, "ids": [...]}} прошлой сводки или None."""
    protokoly, lishnie, oshibki = S.zagruzit_protokoly(koren)
    bez_protokola = sorted("n%02d" % n for n in range(1, S.VSEGO + 1) if "n%02d" % n not in protokoly)
    q_ids = sorted(pid for pid, (_, p, _) in protokoly.items() if S.status_tovara(p)[0] in ("PASS_EDITED", "PASS_KEEP"))
    etapy = OrderedDict()
    for key, cfg in ETAPY_VLADELCA.items():
        zh_rezhim = cfg["oblast"] == "zhaloby"
        yach = {"imya": cfg["imya"], "pravila": list(cfg["pravila"]), "etapy_protokola": list(cfg["etapy"]), "oblast": cfg["oblast"],
                "M": None, "N": None, "dokazano": None, "otkatov": None, "gotovo_ids": [], "dokazano_ids": [], "otkat_ids": [], "ne_gotovo": {}, "prichina": None}
        if zh_rezhim and zhaloby is None:
            yach["prichina"] = "нет файла жалоб владельца — знаменатель не известен"
            etapy[key] = yach
            continue
        klassy = {}
        for pid, (rel, p, _) in protokoly.items():
            if zh_rezhim and pid not in zhaloby:
                continue
            k, why, rb = sost_etapa(pid, rel, p, cfg)
            if k == "ne_primenimo" and zh_rezhim:
                k, why = "net_dannyh", "у товара есть жалоба, но этап не применён: " + why
            if k == "ne_primenimo":
                continue
            klassy[pid] = (k, why, rb)
        if zh_rezhim:
            for pid in sorted(zhaloby - set(protokoly)):
                klassy[pid] = ("net_protokola", "протокола интегратора нет", False)
        yach["M"] = len(klassy)
        yach["gotovo_ids"] = sorted(i for i, (k, _, _) in klassy.items() if k == DONE)
        yach["dokazano_ids"] = sorted(i for i, (k, _, _) in klassy.items() if k == PROVEN)
        yach["otkat_ids"] = sorted(i for i, (_, _, rb) in klassy.items() if rb)
        yach["N"], yach["dokazano"], yach["otkatov"] = len(yach["gotovo_ids"]), len(yach["dokazano_ids"]), len(yach["otkat_ids"])
        zhdut = Counter()
        for i, (k, why, _) in klassy.items():
            if k not in (DONE, PROVEN):
                yach["ne_gotovo"][i] = k
                zhdut[why] += 1
        if zhdut:
            top = sorted(zhdut.items(), key=lambda kv: (-kv[1], kv[0]))[0]
            yach["meshaet"] = {"prichina": top[0], "tovarov": top[1]}
        else:
            yach["meshaet"] = None
        pr = (proshloe or {}).get(key)
        yach["proshloe_N"] = pr["n"] if pr else None
        yach["prirost"] = yach["N"] - pr["n"] if pr else None
        yach["novye_ids"] = sorted(set(yach["gotovo_ids"]) - set(pr["ids"])) if pr else list(yach["gotovo_ids"])
        etapy[key] = yach
    prq = (proshloe or {}).get("Q")
    q = {"n": len(q_ids), "iz": S.VSEGO, "q_proc": round(len(q_ids) / S.VSEGO * 100, 1), "ids": q_ids,
         "prirost": len(q_ids) - prq["n"] if prq else None, "proshloe_n": prq["n"] if prq else None,
         "novye_ids": sorted(set(q_ids) - set(prq["ids"])) if prq else list(q_ids)}
    return {"versiya": "svodka-etapov-1", "znamenatel": S.VSEGO, "etapy": etapy, "Q": q, "bez_protokola": bez_protokola,
            "protokolov": len(protokoly), "lishnie_protokoly": lishnie, "oshibki_chteniya": sorted(oshibki)}


def sostoyanie(s):
    """Что запомнить до следующей сводки."""
    d = {k: {"n": v["N"], "ids": v["gotovo_ids"]} for k, v in s["etapy"].items() if v["N"] is not None}
    d["Q"] = {"n": s["Q"]["n"], "ids": s["Q"]["ids"]}
    return d


_MDV2 = re.compile(r"([_*\[\]()~`>#+\-=|{}.!\\])")


def esc(t):
    return _MDV2.sub(r"\\\1", str(t))


def chislo(x):
    return "нет данных" if x is None else str(x)


def prirost_tekst(x):
    return "первая сводка" if x is None else ("%+d" % x if x else "0")


def ssylka(shablon, key, ids):
    return shablon.replace("{etap}", key).replace("{novye}", ",".join(ids)) if shablon else None


def tekst_md(s, shablon=None):
    L = ["*Сводка этапов владельца*", ""]
    q = s["Q"]
    L.append("*Полностью годны:* %s из %d \\= %s %% · прирост %s" % (q["n"], q["iz"], esc(str(q["q_proc"]).replace(".", ",")), esc(prirost_tekst(q["prirost"]))))
    for key, v in s["etapy"].items():
        L.append("")
        if v["M"] is None:
            L.append("• *%s* — нет данных: %s" % (esc(v["imya"]), esc(v["prichina"])))
            continue
        L.append("• *%s* — исправлено и проверено *%d/%d* · прирост %s" % (esc(v["imya"]), v["N"], v["M"], esc(prirost_tekst(v["prirost"]))))
        L.append("  правка не требовалась \\(доказано\\): %d · откатов: %d" % (v["dokazano"], v["otkatov"]))
        if v["meshaet"]:
            L.append("  мешает: %s \\(у %d\\)" % (esc(v["meshaet"]["prichina"]), v["meshaet"]["tovarov"]))
        elif v["M"] == 0:
            L.append("  применимых товаров нет")
        else:
            L.append("  мешающего нет")
        url = ssylka(shablon, key, v["novye_ids"])
        if v["novye_ids"] and url:
            L.append("  [посмотреть новые \\(%d\\)](%s)" % (len(v["novye_ids"]), url.replace("\\", "\\\\").replace(")", "\\)")))
        elif v["novye_ids"]:
            L.append("  новые: %d \\(ссылка не задана\\)" % len(v["novye_ids"]))
    if s["bez_protokola"]:
        L += ["", "❗ Без протокола интегратора: %d товаров — в этапах не учтены, в Q остаются в знаменателе" % len(s["bez_protokola"])]
    return "\n".join(L) + "\n"


def zapisat(s, papka, shablon=None, put_sostoyaniya=None):
    """put_sostoyaniya=None — состояние для следующей сводки не записывается (проба)."""
    os.makedirs(papka, exist_ok=True)
    json.dump(s, open(os.path.join(papka, "svodka-etapov.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    open(os.path.join(papka, "svodka-etapov.md"), "w", encoding="utf-8").write(tekst_md(s, shablon))
    if put_sostoyaniya:
        json.dump(sostoyanie(s), open(put_sostoyaniya, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--protokoly", required=True, help="папка с <nN>/itog-protokol.json (выход интегратора)")
    ap.add_argument("--zhaloby", help="kosyaki-67.tsv: колонки id, zhaloby (товар с непустой жалобой входит в этап «цвет»)")
    ap.add_argument("--ssylka-shablon", help="адрес «посмотреть новые», подстановки {etap} и {novye} (id через запятую)")
    ap.add_argument("--sostoyanie", help="файл состояния прошлой сводки (по умолчанию — рядом с выводом)")
    ap.add_argument("--ne-obnovlyat", action="store_true", help="не записывать состояние для следующей сводки (проба)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    sf = a.sostoyanie or os.path.join(a.out, FNAME_SOSTOYANIE)
    proshloe = json.load(open(sf, encoding="utf-8")) if os.path.exists(sf) else None
    s = svodka(a.protokoly, chitat_zhaloby(a.zhaloby) if a.zhaloby else None, proshloe)
    zapisat(s, a.out, a.ssylka_shablon, None if a.ne_obnovlyat else sf)
    print("Q = %d из %d; %s" % (s["Q"]["n"], s["Q"]["iz"], "; ".join("%s %s/%s" % (v["imya"], chislo(v["N"]), chislo(v["M"])) for v in s["etapy"].values())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
