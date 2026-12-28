"""tools/ops/demo_modeli_page.py · Z116-n7 (владелец TG 6618 «многие стоят не ровно»): модель покраски без отметки шага конвейера forma
(постановка: ровно, перёд к фото) на страницу не попадает и не выкладывается. Сеть и платное не трогаются: glb — подставные байты, фото — PIL."""
import argparse
import hashlib
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import demo_modeli_page as D  # noqa: E402

MODUL = "tools.scout.konveyer.shag_forma_post"


def args(tmp_path, **kw):
    a = dict(vhod=None, papka=None, spisok=None, iz_skriptov=None, dop=None, zagolovok="Проба", out=str(tmp_path / "out"), name="t-1", publish=False)
    a.update(kw)
    return argparse.Namespace(**a)


def tovar(tmp_path, imya="model.glb", otmetka=None):
    """Папка с моделью и фото; otmetka: None — без отметки, 'rez' — rezultat.json шага, 'rez-chuzhoj' — rezultat.json с чужим sha."""
    d = tmp_path / "t"
    d.mkdir(exist_ok=True)
    glb = d / imya
    glb.write_bytes(b"glTF" + b"pokraska" * 300)
    from PIL import Image
    Image.new("RGBA", (40, 30), (200, 10, 10, 255)).save(d / "rgba.png")
    if otmetka:
        sha = hashlib.sha256(glb.read_bytes()).hexdigest() if otmetka == "rez" else "0" * 64
        (d / "rezultat.json").write_text(json.dumps({"shag": "forma", "modul": MODUL, "sha_vyhoda": sha}), encoding="utf-8")
    sp = tmp_path / "v.txt"
    sp.write_text(f"1_100\t{glb}\t{d}/rgba.png\t\tШкаф\n", encoding="utf-8")
    return str(glb), str(sp)


def test_pokraska_bez_otmetki_otkaz_i_stranicy_net(tmp_path, capsys):
    _, sp = tovar(tmp_path)
    with pytest.raises(D.BezPostanovki) as e:
        D.sobrat(args(tmp_path, vhod=[sp]), imena=lambda mid: ("", ""))
    assert len(e.value.args[0]) == 1 and "1_100" in e.value.args[0][0] and D.BEZ_CEPOCHKI in e.value.args[0][0]
    assert not (tmp_path / "out" / "index.html").exists()
    assert D.main(["--vhod", sp, "--name", "t-1", "--out", str(tmp_path / "out")]) == 3                 # командой — код 3 и список
    assert "ОТКАЗ: модели покраски без шага постановки (1)" in capsys.readouterr().err


def test_otmetka_shaga_s_tem_zhe_sha_proxodit(tmp_path):
    _, sp = tovar(tmp_path, otmetka="rez")
    st = D.sobrat(args(tmp_path, vhod=[sp], pokraska=True, cepochka=("forma",)), imena=lambda mid: ("", ""))
    assert st["s_modelyu"] == 1 and st["postanovka"] == {"provereno": True, "bez_postanovki": "", "pokraska": True, "cepochka": ["forma"]}
    assert (tmp_path / "out" / "index.html").exists()


def test_chuzhoj_sha_i_flag_pokraska_na_lyubom_imeni(tmp_path):
    _, sp = tovar(tmp_path, otmetka="rez-chuzhoj")                         # файл заменили после шага — отметка не его
    with pytest.raises(D.BezPostanovki):
        D.sobrat(args(tmp_path, vhod=[sp]), imena=lambda mid: ("", ""))
    t2 = tmp_path / "b"
    t2.mkdir()
    _, sp2 = tovar(t2, imya="a.glb")
    assert D.sobrat(args(t2, vhod=[sp2]), imena=lambda mid: ("", ""))["s_modelyu"] == 1          # не покраска (старые страницы) — как прежде
    with pytest.raises(D.BezPostanovki):
        D.sobrat(args(t2, vhod=[sp2], pokraska=True, out=str(t2 / "o2")), imena=lambda mid: ("", ""))


def test_pasport_progona_forma_potom_vyhod(tmp_path):
    glb, sp = tovar(tmp_path, imya="glb_cvet.glb")
    sha = hashlib.sha256(open(glb, "rb").read()).hexdigest()
    ps = os.path.join(os.path.dirname(glb), "pasport.json")
    json.dump({"shagi": [{"imya": "gen", "status": "proshla", "vyhod": {"glb_syroy": ["glb_syroy.glb", "1" * 64]}},
                         {"imya": "forma", "status": "ne_proshla", "vyhod": {"glb_forma": ["glb_forma.glb", "2" * 64]}},
                         {"imya": "cvet", "status": "proshla", "vyhod": {"glb_cvet": ["glb_cvet.glb", sha]}}]}, open(ps, "w"))
    assert D.otmetka_postanovki(glb) == ""
    json.dump({"shagi": [{"imya": "cvet", "status": "proshla", "vyhod": {"glb_cvet": ["glb_cvet.glb", sha]}},
                         {"imya": "forma", "status": "proshla", "vyhod": {}}]}, open(ps, "w"))    # выход ДО постановки — не считается
    assert D.otmetka_postanovki(glb) == D.BEZ_OTMETKI


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def cepochka(tmp_path, est=("forma", "cvet", "upak"), slom=False):
    """Папка товара как после postanovka_paketom --shagi forma,cvet,upak: rezultat.json (forma), rezultat-cvet.json, rezultat-upak.json, итог glb.glb."""
    d = tmp_path / "c"
    d.mkdir()
    b = {"forma": b"glTF-forma", "cvet": b"glTF-cvet", "upak": b"glTF-upak"}
    (d / "glb.glb").write_bytes(b["upak"])
    from PIL import Image
    Image.new("RGBA", (40, 30), (200, 10, 10, 255)).save(d / "rgba.png")
    vh = {"forma": _sha(b"syroj"), "cvet": _sha(b["forma"]), "upak": _sha(b"chuzhoj" if slom else b["cvet"])}
    for sh in est:
        z = {"shag": sh, "modul": MODUL if sh == "forma" else f"tools.scout.konveyer.shag_{sh}", "sha_vhoda": vh[sh], "sha_vyhoda": _sha(b[sh])}
        (d / ("rezultat.json" if sh == "forma" else f"rezultat-{sh}.json")).write_text(json.dumps(z), encoding="utf-8")
    sp = tmp_path / "c.txt"
    sp.write_text(f"1_200\t{d}/glb.glb\t{d}/rgba.png\t\tДиван\n", encoding="utf-8")
    return str(d / "glb.glb"), str(sp)


def test_cepochka_forma_cvet_upak_prohodit(tmp_path):
    glb, sp = cepochka(tmp_path)
    assert D.otmetka_cepochki(glb) == ""
    st = D.sobrat(args(tmp_path, vhod=[sp], pokraska=True), imena=lambda mid: ("", ""))
    assert st["s_modelyu"] == 1 and st["postanovka"]["cepochka"] == ["forma", "cvet", "upak"]


def test_cikl_bez_shagov_otkaz(tmp_path, capsys):
    """Z167-n2: цикл записал выход машины в model.glb мимо шагов — страница покраски не собирается (по умолчанию нужна вся цепочка)."""
    _, sp = tovar(tmp_path)                                                                    # сырой model.glb, отметок нет
    assert D.main(["--vhod", sp, "--name", "t-1", "--out", str(tmp_path / "out"), "--pokraska"]) == 3
    assert D.BEZ_CEPOCHKI in capsys.readouterr().err and not (tmp_path / "out" / "index.html").exists()
    t2 = tmp_path / "b"
    t2.mkdir()
    _, sp2 = tovar(t2, otmetka="rez")                                                          # только постановка (страница Z116-n7)
    with pytest.raises(D.BezPostanovki) as e:
        D.sobrat(args(t2, vhod=[sp2], pokraska=True), imena=lambda mid: ("", ""))
    assert "нет шага cvet" in e.value.args[0][0]


def test_cepochka_bez_shaga_ili_s_razryvom_otkaz(tmp_path):
    t1, t2 = tmp_path / "1", tmp_path / "2"
    t1.mkdir()
    t2.mkdir()
    glb, _ = cepochka(t1, est=("forma", "upak"))
    assert "нет шага cvet" in D.otmetka_cepochki(glb)
    glb, _ = cepochka(t2, slom=True)                                                          # upak взял не выход cvet
    assert "вход шага upak" in D.otmetka_cepochki(glb)


def test_cepochka_po_pasportu_progona(tmp_path):
    glb, sp = tovar(tmp_path, imya="glb.glb")
    s = _sha(open(glb, "rb").read())
    ps = os.path.join(os.path.dirname(glb), "pasport.json")
    sh = [{"imya": "forma", "status": "ne_proshla", "vyhod": {"glb_forma": ["glb_forma.glb", "2" * 64]}},
          {"imya": "cvet", "status": "proshla", "vyhod": {"glb_cvet": ["glb_cvet.glb", "3" * 64]}},
          {"imya": "upak", "status": "proshla", "vyhod": {"glb": ["glb.glb", s]}}]
    json.dump({"shagi": sh}, open(ps, "w"))
    assert D.otmetka_cepochki(glb) == ""
    json.dump({"shagi": [sh[0], sh[2]]}, open(ps, "w"))                                          # прогон без cvet
    assert D.otmetka_cepochki(glb).startswith(D.BEZ_CEPOCHKI)


def test_bez_postanovki_s_prichinoj(tmp_path):
    _, sp = tovar(tmp_path)
    st = D.sobrat(args(tmp_path, vhod=[sp], bez_postanovki="сравнение сырых выходов gen"), imena=lambda mid: ("", ""))
    assert st["postanovka"]["provereno"] is False and st["postanovka"]["bez_postanovki"] == "сравнение сырых выходов gen"


def test_publish_otkaz_bez_proverki(tmp_path, monkeypatch):
    vyzovy = []
    monkeypatch.setattr(D.subprocess, "run", lambda *a, **k: vyzovy.append(a))
    out = tmp_path / "out"
    out.mkdir()
    (out / "status.json").write_text(json.dumps({"total": 3}), encoding="utf-8")                 # собрано прежним кодом
    with pytest.raises(D.BezPostanovki):
        D.publish(str(out), "t-1")
    assert vyzovy == []                                                                              # на сервер ничего не ушло
    (out / "status.json").write_text(json.dumps({"total": 3, "postanovka": {"provereno": True}}), encoding="utf-8")
    assert D.publish(str(out), "t-1").endswith("/test/t-1/") and len(vyzovy) == 4
