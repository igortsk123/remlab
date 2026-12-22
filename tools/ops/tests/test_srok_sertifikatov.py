"""Сторож срока сертификатов (Z101 А11/Д9, TG 4525): тревога при < 14 дн., при опоздавшем обновлении, при чужом имени и молчании;
имя «ещё не выпущено» по плану — не тревога. Без сети: цепочку подставляем, сертификаты — настоящие openssl."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("srok_sertifikatov", ROOT / "tools/ops/srok_sertifikatov.py")
S = importlib.util.module_from_spec(spec)
sys.modules["srok_sertifikatov"] = S
spec.loader.exec_module(S)

DAY = 86400


def vypusk(tmp_path: Path, name: str, days: int, san: str) -> str:
    key, crt = tmp_path / f"{name}.key", tmp_path / f"{name}.pem"
    r = subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", str(days),
                        "-subj", f"/CN={name}", "-addext", f"subjectAltName={san}", "-keyout", str(key), "-out", str(crt)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return crt.read_text()


CEL = {"imya": "rem-lab.online", "ozhid": "DNS:rem-lab.online", "obnovlenie_za": 30, "zhdem": True}


def test_fresh_cert_ok(tmp_path):
    c = S.razobrat(vypusk(tmp_path, "a", 90, "DNS:rem-lab.online,DNS:www.rem-lab.online"))
    assert S.ocenit(CEL, [c], 14, 5, time.time())[0] == "ok"


def test_less_than_14_days_alarm(tmp_path):
    c = S.razobrat(vypusk(tmp_path, "a", 10, "DNS:rem-lab.online"))
    ur, t = S.ocenit(CEL, [c], 14, 5, time.time())
    assert ur == "trevoga" and "< 14" in t


def test_renewal_late_alarm_before_14(tmp_path):
    c = S.razobrat(vypusk(tmp_path, "a", 20, "DNS:rem-lab.online"))  # Caddy должен был обновить за 30 дн. — уже 20: обновление не проходит
    ur, t = S.ocenit(CEL, [c], 14, 5, time.time())
    assert ur == "trevoga" and "обновление не проходит" in t


def test_shortest_in_chain_counts(tmp_path):
    leaf = S.razobrat(vypusk(tmp_path, "leaf", 30, "IP:10.129.102.85"))
    ca = S.razobrat(vypusk(tmp_path, "ca", 7, "DNS:ca"))  # УЦ стенда кончается — сайт тоже перестанет открываться
    cel = {"imya": "тест", "ozhid": "IP Address:10.129.102.85", "obnovlenie_za": 20, "zhdem": True}
    assert S.ocenit(cel, [leaf, ca], 14, 5, time.time())[0] == "trevoga"


def test_wrong_name_and_silence(tmp_path):
    other = S.razobrat(vypusk(tmp_path, "p", 3650, "DNS:proxy"))
    assert S.ocenit(CEL, [other], 14, 5, time.time())[0] == "trevoga"
    assert S.ocenit(CEL, [], 14, 5, time.time())[0] == "trevoga"
    # «api.rem-lab.online» не должен засчитываться за «rem-lab.online» и наоборот — только точное имя
    sub = S.razobrat(vypusk(tmp_path, "s", 90, "DNS:www.rem-lab.online"))
    assert S.ocenit(CEL, [sub], 14, 5, time.time())[0] == "trevoga"


def test_not_yet_issued_is_not_alarm(tmp_path):
    cel = {**CEL, "zhdem": False, "kogda": "релиз 1 (Д3)"}
    assert S.ocenit(cel, [], 14, 5, time.time())[0] == "zhdem"
    proxy = S.razobrat(vypusk(tmp_path, "p", 3650, "DNS:proxy"))
    assert S.ocenit(cel, [proxy], 14, 5, time.time())[0] == "zhdem"
    soon = S.razobrat(vypusk(tmp_path, "z", 5, "DNS:rem-lab.online"))  # выпущен — проверяется как все
    assert S.ocenit(cel, [soon], 14, 5, time.time())[0] == "trevoga"


def test_main_sends_one_line_only_on_alarm(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "STATE", str(tmp_path / "state.json"))
    good, bad = vypusk(tmp_path, "g", 90, "DNS:a.example"), vypusk(tmp_path, "b", 3, "DNS:b.example")
    celi = tmp_path / "celi.json"
    celi.write_text(json.dumps({"porog_dney": 14, "zapas_obnovleniya_dney": 5, "celi": [
        {"imya": "a", "host": "a.example", "port": 443, "sni": "a.example", "ozhid": "DNS:a.example", "obnovlenie_za": 30, "zhdem": True},
        {"imya": "b", "host": "b.example", "port": 443, "sni": "b.example", "ozhid": "DNS:b.example", "obnovlenie_za": 30, "zhdem": True}]}))
    sent: list[str] = []
    cert_of = {"a.example": [good], "b.example": [bad]}
    rc = S.main(["--celi", str(celi)], poluchit=lambda h, p, s: cert_of[h], poslat=sent.append)
    assert rc == 1 and len(sent) == 1 and "b:" in sent[0] and "a:" not in sent[0]
    sent.clear()
    assert S.main(["--celi", str(celi), "--proba"], poluchit=lambda h, p, s: cert_of[h], poslat=sent.append) == 1 and sent == []
    cert_of["b.example"] = [vypusk(tmp_path, "b2", 90, "DNS:b.example")]  # обновился — тишина
    assert S.main(["--celi", str(celi)], poluchit=lambda h, p, s: cert_of[h], poslat=sent.append) == 0 and sent == []


def test_targets_file_covers_all_names():
    cfg = json.loads((ROOT / "infra/server/direktor/srok-sertifikatov.json").read_text(encoding="utf-8"))
    names = {c["imya"] for c in cfg["celi"]}
    assert {"remont-lab.online", "rem-lab.online", "www.rem-lab.online", "api.rem-lab.online", "ruapi.rem-lab.online", "тестовый сайт"} <= names
    assert cfg["porog_dney"] == 14, "владелец TG 4525: меньше 14 дней — сообщение директору"
    live = [c for c in cfg["celi"] if c["imya"] == "remont-lab.online"][0]
    assert live["zhdem"] is True, "нынешний прод проверяется всегда"


def test_units():
    unit = (ROOT / "infra/server/direktor/remlab-srok-sertifikatov.service").read_text(encoding="utf-8")
    timer = (ROOT / "infra/server/direktor/remlab-srok-sertifikatov.timer").read_text(encoding="utf-8")
    assert "tools/ops/srok_sertifikatov.py" in unit and "--proba" not in unit
    assert "OnCalendar=*-*-* 09:10:00 Europe/London" in timer and "Persistent=true" in timer
