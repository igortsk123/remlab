"""Сторож замка DNS (приёмка r4, 23.12): сегодня кода записи DNS в `tools/` нет — а когда появится, он обязан
(1) сперва звать замок `rf_whitelist … zapis` (или `razreshit_zapis`), (2) отказывать, если замок сказал «нельзя», (3) не иметь флага «без замка».

Как ищем: по признакам записи в API записей (`.post/.put/.patch/.delete(".../records")`, кортеж `("PUT", ".../records")`, `curl -X POST …/records`).
Это эвристика, а не доказательство: запись другим способом (иной путь API, другой хостер) сторож не увидит — это закрывает правило плана («любая запись DNS русского имени — через `zapis`»).
Сам сторож проверяется на образцах (хороший код проходит, плохие — красные), чтобы он не стал пустым.
"""
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(os.path.dirname(HERE))  # <repo>/tools
sys.path.insert(0, os.path.dirname(HERE))

import rf_whitelist  # noqa: E402,F401 — замок на месте

METODY = r"(?:POST|PUT|PATCH|DELETE)"
ZAPIS_DNS = re.compile("|".join([
    r"\.(?:post|put|patch|delete)\(\s*f?[\"'][^\"'\n]*/records",                    # api.post(f"/zones/{z}/records", …)
    r"[\"']" + METODY + r"[\"']\s*,\s*f?[\"'][^\"'\n]*/records",                    # ("PUT", f"/zones/{z}/records/{id}", …)
    r"curl[^\n]*-X\s*" + METODY + r"[^\n]*/records",                                # curl … -X POST …/records
    r"/records[^\n]*curl[^\n]*-X\s*" + METODY,
    r"method\s*=\s*[\"']" + METODY + r"[\"'][^\n]*/records",                        # Request(url/records, method="POST")
]), re.I)
ZOVET_ZAMOK = re.compile(r"razreshit_zapis\s*\(|rf_whitelist(?:\.py)?[^\n]{0,80}[\"'\s]zapis[\"'\s]")
SMOTRIT_NA_OTKAZ = re.compile(r"if\s+not\s+\w+|returncode\s*!=\s*0|\brc\s*!=\s*0|\brc\s*>\s*0|check\s*=\s*True|\$\?\s*-ne\s*0|\|\|\s*(?:exit|return)")
OTKAZYVAET = re.compile(r"\breturn\b|\braise\b|sys\.exit|SystemExit|\bexit\b|\bdie\b")
BEZ_ZAMKA = re.compile(r"bez[-_ ]?zamk|no[-_ ]?lock|skip[-_ ]?lock|obhod[-_ ]?zamk|force[-_ ]?dns", re.I)


def problemy(text: str) -> list[str]:
    """Что не так с кодом записи DNS; пусто — записи нет или она за замком."""
    w = ZAPIS_DNS.search(text)
    if not w:
        return []
    out = []
    z = ZOVET_ZAMOK.search(text)
    if not z:
        return ["код записи DNS не зовёт замок `rf_whitelist … zapis`"]
    if z.start() > w.start():
        out.append("замок зовётся ПОСЛЕ первой записи DNS")
    else:
        mezhdu = text[z.end():w.start()]
        if not (SMOTRIT_NA_OTKAZ.search(mezhdu) and OTKAZYVAET.search(mezhdu)):
            out.append("между вызовом замка и записью DNS нет отказа (`if not ok: return …` / rc≠0 → выход)")
    if BEZ_ZAMKA.search(text):
        out.append("есть флаг «без замка»")
    return out


def _faily():
    for dp, dn, fn in os.walk(TOOLS):
        dn[:] = [d for d in dn if d not in ("tests", "__pycache__", "node_modules", ".venv", "venv")]
        for f in fn:
            if f.endswith((".py", ".sh", ".mjs")):
                yield os.path.join(dp, f)


def test_scan_really_covers_tools():
    fs = list(_faily())
    assert len(fs) > 50 and any(f.endswith("rf_whitelist.py") for f in fs), "сторож ничего не сканирует"


def test_every_dns_write_code_in_tools_is_behind_the_lock():
    plokhie = {}
    for f in _faily():
        try:
            text = open(f, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        p = problemy(text)
        if p:
            plokhie[os.path.relpath(f, os.path.dirname(TOOLS))] = p
    assert not plokhie, f"запись DNS без замка (правило плана § 4: любая запись DNS русского имени — через `rf_whitelist zapis`, отказ при rc≠0): {plokhie}"


# ---- образцы: сторож сам должен ловить ----
HOROSHIJ_PY = '''
import rf_whitelist
def zapisat(api, zona, imya, ip, papka):
    ok, why = rf_whitelist.razreshit_zapis(imya, ip, papka)
    if not ok:
        raise SystemExit("замок: " + why)
    api.post(f"/zones/{zona}/records", {"name": imya, "type": "A", "value": ip})
'''
HOROSHIJ_SUBPROCESS = '''
import subprocess, sys
r = subprocess.run([sys.executable, "tools/ops/rf_whitelist.py", "zapis", name, ip], capture_output=True)
if r.returncode != 0:
    sys.exit(r.returncode)
api.put(f"/zones/{z}/records/{rid}", body)
'''
HOROSHIJ_SH = '''
python3 tools/ops/rf_whitelist.py zapis "$NAME" "$IP" || exit 2
curl -s -X POST "$API/zones/$Z/records" -d "$BODY"
'''
PLOHIE = {
    "без замка": 'api.post(f"/zones/{z}/records", body)\n',
    "кортеж без замка": 'ZAPISI = [("PUT", f"/zones/{z}/records/{rid}", body)]\n',
    "curl без замка": 'curl -s -X PUT "$API/zones/$Z/records/$ID" -d "$B"\n',
    "результат замка не смотрим": 'import rf_whitelist\nrf_whitelist.razreshit_zapis(n, ip)\napi.post(f"/zones/{z}/records", b)\n',
    "замок после записи": 'api.post(f"/zones/{z}/records", b)\nok, why = razreshit_zapis(n, ip)\nif not ok:\n    return 2\n',
    "смотрим, но не выходим": 'ok, why = razreshit_zapis(n, ip)\nif not ok:\n    print(why)\napi.delete(f"/zones/{z}/records/1")\n',
    "флаг без замка": HOROSHIJ_PY + '\nparser.add_argument("--bez-zamka")\n',
    "sh: замок без выхода": 'python3 tools/ops/rf_whitelist.py zapis "$N" "$IP"\ncurl -X POST "$API/zones/$Z/records"\n',
}
NE_ZAPIS = {
    "чтение": 'recs = api.get(f"/zones/{zone}/records")["records"]\n',
    "текст плана": 'lines.append(f"  СОЗДАТЬ  POST /zones/{zone}/records  {{name: {name}}}")\n',
    "запись не в records": '("PUT", f"/zones/{zone}/names/{name}/proxy", {"enabled": True}, "прокси")\n',
    "curl GET": 'curl -s "$API/zones/$Z/records"\n',
}


@pytest.mark.parametrize("obrazec", [HOROSHIJ_PY, HOROSHIJ_SUBPROCESS, HOROSHIJ_SH])
def test_guard_accepts_code_behind_the_lock(obrazec):
    assert ZAPIS_DNS.search(obrazec), "образец должен распознаваться как запись DNS"
    assert problemy(obrazec) == []


@pytest.mark.parametrize("imya", sorted(PLOHIE))
def test_guard_catches_bad_dns_write_code(imya):
    assert ZAPIS_DNS.search(PLOHIE[imya]) or imya == "флаг без замка"
    assert problemy(PLOHIE[imya]), imya


@pytest.mark.parametrize("imya", sorted(NE_ZAPIS))
def test_guard_does_not_flag_reads_and_plan_text(imya):
    assert not ZAPIS_DNS.search(NE_ZAPIS[imya]) and problemy(NE_ZAPIS[imya]) == [], imya
