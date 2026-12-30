"""Z177-n83э: сторож доступности тест-сайта без ключа — классы ответов, строка в ХОД только на смену состояния, без сети."""
import datetime
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

_P = Path(__file__).resolve().parents[1] / "stend_dostupnost.py"
_spec = importlib.util.spec_from_file_location("stend_dostupnost", _P)
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)

T = datetime.datetime(2026, 12, 30, 12, 25, tzinfo=datetime.timezone.utc)


def _fake(kody: dict):
    def f(url):
        put = "/" + url.split("://", 1)[1].split("/", 1)[1] if url.count("/") > 2 else "/"
        return kody.get(put, "200"), 0.1
    return f


@pytest.mark.parametrize("kod,plokho", [("200", False), ("302", False), ("307", False), ("401", False), ("403", True), ("404", True),
                                        ("500", True), ("502", True), ("503", True), ("таймаут", True), ("нет связи", True)])
def test_beda_po_kodu(kod, plokho):
    assert S.beda(kod) is plokho


def test_vse_puti_iz_brifa():
    assert set(S.PUTI) == {"/", "/lk/vhod", "/lab/mesh-audit", "/api/health"} and S.TAJMAUT_S == 5.0


def _run(tmp_path, kody):
    hod, st = tmp_path / "hod.txt", tmp_path / "st.json"
    rc = S.main(["--hod", str(hod), "--sostoyanie", str(st), "--zhurnal", str(tmp_path / "z.log")], zapros_fn=_fake(kody), seychas=T, zdorove_fn=lambda b: {"ok": True, "stend": {"labItems": 1, "shops": 1}})
    return rc, (hod.read_text(encoding="utf-8").splitlines() if hod.exists() else [])


def test_403_na_vsjo_kak_seychas_vidit_bedu_odin_raz_potom_otkrylsya(tmp_path):
    vse403 = {"/": "403", "/lk/vhod": "403", "/lab/mesh-audit": "403"}
    rc, h = _run(tmp_path, vse403)
    assert rc == 1 and len(h) == 1 and "❗ СТЕНД НЕ ОТКРЫВАЕТСЯ: / 403; /lk/vhod 403; /lab/mesh-audit 403 12:25" in h[0], h
    rc, h = _run(tmp_path, vse403)
    assert rc == 1 and len(h) == 1, "то же состояние — не спамить"
    rc, h = _run(tmp_path, {"/": "200", "/lk/vhod": "200", "/lab/mesh-audit": "307"})
    assert rc == 0 and len(h) == 2 and "✅ СТЕНД ОТКРЫЛСЯ" in h[1] and "/lab/mesh-audit 307" in h[1], h
    rc, h = _run(tmp_path, {"/lab/mesh-audit": "307"})
    assert len(h) == 2, "открыт и дальше — тишина"


def test_smena_bedy_novaya_stroka_i_tajmaut(tmp_path):
    _run(tmp_path, {"/": "403"})
    rc, h = _run(tmp_path, {"/": "403", "/api/health": "таймаут"})
    assert rc == 1 and len(h) == 2 and "/api/health таймаут" in h[1]
    assert json.loads((tmp_path / "st.json").read_text(encoding="utf-8"))["bedy"] == ["/ 403", "/api/health таймаут"]


def test_adres_s_klyuchom_ili_loginom_otkaz(tmp_path):
    for baza in ("https://x:8443/?k=1", "https://u:p@x:8443"):
        rc = S.main(["--hod", str(tmp_path / "h"), "--sostoyanie", str(tmp_path / "s"), "--baza", baza], zapros_fn=_fake({}), seychas=T)
        assert rc == 2 and not (tmp_path / "h").exists()


class _H(BaseHTTPRequestHandler):
    def do_GET(self):
        kod = {"/r": 302, "/z": 403, "/o": 500}.get(self.path, 200)
        self.send_response(kod)
        if kod == 302:
            self.send_header("Location", "/lk/vhod")
        self.end_headers()

    def log_message(self, *a):
        pass


def test_zapros_nastoyashchij_http_redirekt_ne_prohodit():
    srv = HTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        b = f"http://127.0.0.1:{srv.server_port}"
        assert [S.zapros(b + p, 2)[0] for p in ("/", "/r", "/z", "/o")] == ["200", "302", "403", "500"]
    finally:
        srv.shutdown()
        srv.server_close()
    assert S.zapros(f"http://127.0.0.1:{srv.server_port}/", 1)[0] == "нет связи"


# ---- Z177-q25: пустое — тоже беда (числа из /api/health, блок stend) ----

def _zdorove(**stend):
    return {"ok": True, "stend": stend}


def test_pustoe_vse_с_данными_нет_бед():
    assert S.pustoe(_zdorove(labItems=188, shops=2), "200") == []


def test_pustoe_ноль_карточек_и_магазинов():
    assert S.pustoe(_zdorove(labItems=0, shops=0), "200") == ["пусто: карточек приёмки мешей 0", "пусто: магазинов Каталога 0"]
    assert S.pustoe(_zdorove(labItems=5, shops=0), "200") == ["пусто: магазинов Каталога 0"]


def test_pustoe_не_читается_и_мусор():
    assert S.pustoe(_zdorove(labItems=-1, shops=3), "200") == ["не читается: карточек приёмки мешей"]
    assert S.pustoe(_zdorove(labItems="7", shops=True), "200") == ["не читается: карточек приёмки мешей", "не читается: магазинов Каталога"]


def test_pustoe_нет_блока_stend_это_нет_сигнала():
    assert S.pustoe({"ok": True}, "200") == ["нет сигнала о данных (STEND_SOSTOYANIE выключен)"]


def test_pustoe_если_health_не_открылся_числа_не_добавляют_шума():
    assert S.pustoe(None, "200") == []
    assert S.pustoe({"ok": True}, "503") == []


def test_stroka_пустой_стенд_отдельная_строка_и_возврат():
    zam = [("/", "302", 0.1), ("/api/health", "200", 0.1)]
    s, bedy = S.stroka(zam, None, "14:50", ["пусто: карточек приёмки мешей 0"])
    assert "СТЕНД ПУСТОЙ" in s and "пусто: карточек приёмки мешей 0" in s and bedy == ["пусто: карточек приёмки мешей 0"]
    assert S.stroka(zam, bedy, "14:55", ["пусто: карточек приёмки мешей 0"]) == (None, bedy)   # без смены — молчим
    s2, bedy2 = S.stroka(zam, bedy, "15:00", [])
    assert "ОТКРЫЛСЯ" in s2 and "с данными" in s2 and bedy2 == []


def test_stroka_код_и_пустое_вместе_строка_про_открывается():
    zam = [("/lab/mesh-audit", "403", 0.1), ("/api/health", "200", 0.1)]
    s, bedy = S.stroka(zam, None, "14:50", ["пусто: магазинов Каталога 0"])
    assert "НЕ ОТКРЫВАЕТСЯ" in s and bedy == ["/lab/mesh-audit 403", "пусто: магазинов Каталога 0"]


def test_main_пишет_в_ход_пустое_и_молчит_без_смены(tmp_path):
    hod, sost = tmp_path / "hod.txt", tmp_path / "s.json"
    args = ["--hod", str(hod), "--sostoyanie", str(sost), "--baza", "https://x"]
    zd = lambda baza: _zdorove(labItems=0, shops=2)
    ok = lambda url: ("200", 0.0)
    assert S.main(args, zapros_fn=ok, seychas=T, zdorove_fn=zd) == 1
    assert "пусто: карточек приёмки мешей 0" in hod.read_text(encoding="utf-8")
    n = len(hod.read_text(encoding="utf-8"))
    assert S.main(args, zapros_fn=ok, seychas=T, zdorove_fn=zd) == 1
    assert len(hod.read_text(encoding="utf-8")) == n
    assert S.main(args, zapros_fn=ok, seychas=T, zdorove_fn=lambda b: _zdorove(labItems=188, shops=2)) == 0
    assert "ОТКРЫЛСЯ" in hod.read_text(encoding="utf-8").splitlines()[-1]


# ---- Z177-q56: после включения STEND_SOSTOYANIE=1 сторож пишет сами числа (не только «с данными») ----

def test_chisla_слова_и_пусто_когда_нечего_показать():
    assert S.chisla(_zdorove(labItems=188, shops=2)) == "карточек приёмки мешей 188, магазинов Каталога 2"
    assert S.chisla(_zdorove(labItems=0, shops=0)) == "карточек приёмки мешей 0, магазинов Каталога 0"
    assert S.chisla(_zdorove(labItems=-1, shops=3)) == "магазинов Каталога 3"          # «не читается» числом не показываем
    assert S.chisla(_zdorove(labItems="7", shops=True)) == ""                          # мусор не выдаём за число
    assert S.chisla({"ok": True}) == "" and S.chisla(None) == ""                       # сигнал выключен / не открылось


def test_stroka_открылся_содержит_число_карточек_и_магазинов():
    zam = [("/", "302", 0.1), ("/api/health", "200", 0.1)]
    s, bedy = S.stroka(zam, ["пусто: карточек приёмки мешей 0"], "15:00", [], "карточек приёмки мешей 188, магазинов Каталога 2")
    assert bedy == [] and "данные: карточек приёмки мешей 188, магазинов Каталога 2" in s and "ОТКРЫЛСЯ" in s
    s0, _ = S.stroka(zam, ["x"], "15:00", [])                                           # без чисел — как раньше, без «данные:»
    assert "данные:" not in s0 and "с данными" in s0


def test_main_пишет_числа_в_ход_и_в_журнал(tmp_path):
    hod, sost, zh = tmp_path / "hod.txt", tmp_path / "s.json", tmp_path / "zh.log"
    args = ["--hod", str(hod), "--sostoyanie", str(sost), "--baza", "https://x", "--zhurnal", str(zh)]
    ok = lambda url: ("200", 0.0)
    assert S.main(args, zapros_fn=ok, seychas=T, zdorove_fn=lambda b: _zdorove(labItems=188, shops=2)) == 0
    assert "данные: карточек приёмки мешей 188, магазинов Каталога 2" in hod.read_text(encoding="utf-8")
    assert zh.read_text(encoding="utf-8").rstrip().endswith("| карточек приёмки мешей 188, магазинов Каталога 2")
    assert S.main(args, zapros_fn=ok, seychas=T, zdorove_fn=lambda b: _zdorove(labItems=190, shops=2)) == 0   # числа сменились, беды нет — в ХОД не шумим
    assert len(hod.read_text(encoding="utf-8").splitlines()) == 1
    assert "190" in zh.read_text(encoding="utf-8").splitlines()[-1]                                            # а в журнале — каждый замер


def test_main_health_не_открылся_числа_не_пишет(tmp_path):
    hod, sost, zh = tmp_path / "hod.txt", tmp_path / "s.json", tmp_path / "zh.log"
    args = ["--hod", str(hod), "--sostoyanie", str(sost), "--baza", "https://x", "--zhurnal", str(zh)]
    kody = lambda url: ("503", 0.0) if url.endswith("/api/health") else ("200", 0.0)
    S.main(args, zapros_fn=kody, seychas=T, zdorove_fn=lambda b: _zdorove(labItems=188, shops=2))
    assert "|" not in zh.read_text(encoding="utf-8") and "данные:" not in hod.read_text(encoding="utf-8")


# ---- Z177-q54: ветка таймаута у сторожа (замечание a14/a8 к q25): тест раньше покрывал только обрыв (throw), не таймаут ----

class _Zavis:
    """Сервер, который принимает соединение и молчит до сигнала (или `dolgo` секунд) — клиент должен сам оборвать по таймауту."""

    def __init__(self, dolgo: float = 5.0):
        self.ev = threading.Event()
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.ev.wait(dolgo)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.baza = f"http://127.0.0.1:{self.srv.server_port}"

    def stop(self):
        self.ev.set()
        self.srv.shutdown()
        self.srv.server_close()


def test_zapros_molchashchij_server_otsechen_po_tajmautu_a_ne_po_zhdanke():
    z = _Zavis(5.0)
    try:
        kod, dt = S.zapros(z.baza + "/", 0.4)
    finally:
        z.stop()
    assert kod == "таймаут"
    assert dt < 2.5, f"оборвано только через {dt:.1f} с — таймаут запроса не работает (ждали ответа сервера)"


def test_zapros_otvet_po_kapele_dolshe_tajmauta_schitaetsya_tajmautom():
    # сервер шлёт строку статуса по байту с паузами: каждое чтение короче таймаута сокета, но весь ответ дольше 2 таймаутов — это тоже «таймаут»
    import socket
    ls = socket.socket()
    ls.bind(("127.0.0.1", 0))
    ls.listen(1)
    port = ls.getsockname()[1]

    def kapaet():
        c, _ = ls.accept()
        try:
            c.recv(4096)
            import time as _t
            for ch in b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n":
                c.sendall(bytes([ch]))
                _t.sleep(0.05)
        except OSError:
            pass
        finally:
            c.close()

    th = threading.Thread(target=kapaet, daemon=True)
    th.start()
    try:
        kod, dt = S.zapros(f"http://127.0.0.1:{port}/", 0.5)
    finally:
        ls.close()
    th.join(5)
    assert dt > 0.5, "тест не создал медленный ответ"
    assert kod == "таймаут", f"ответ 200 за {dt:.1f} с при таймауте 0,5 с принят за здоровый"


def test_chitat_zdorove_molchashchij_server_none_bystro():
    z = _Zavis(5.0)
    try:
        import time as _t
        t0 = _t.monotonic()
        d = S.chitat_zdorove(z.baza, 0.4)
        dt = _t.monotonic() - t0
    finally:
        z.stop()
    assert d is None, "молчащее здоровье не должно давать числа"
    assert dt < 2.5, f"чтение здоровья ждало {dt:.1f} с — таймаут не применён"


def test_chitat_zdorove_zhivoj_server_chitaetsya():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            b = json.dumps({"ok": True, "stend": {"labItems": 3, "shops": 2}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        d = S.chitat_zdorove(f"http://127.0.0.1:{srv.server_port}", 2)
    finally:
        srv.shutdown()
        srv.server_close()
    assert d == {"ok": True, "stend": {"labItems": 3, "shops": 2}}


def test_main_zdorove_tajmaut_odna_beda_po_kodu_bez_shuma_pro_chisla(tmp_path):
    # /api/health молчит (код «таймаут», числа не прочитаны) → одна беда «/api/health таймаут», строк «пусто/нет сигнала» нет
    rc, h = _run(tmp_path, {"/api/health": "таймаут"})
    assert rc == 1 and len(h) == 1
    assert "/api/health таймаут" in h[0]
    assert "пусто" not in h[0] and "нет сигнала" not in h[0]
