"""tools/ops/demo_modeli_page.py (Z98): статус из паспорта, причина кратко, разбор входа, страница, сборка на подставных прогонах.
Сеть, БД и платное не трогаются: название — подставной `imena`, модель ≤5 МБ копируется как есть, фото — PIL."""
import argparse
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import demo_modeli_page as D  # noqa: E402

IOU = "совмещение формы с фото: IoU 88 % < 90 %; модель без краски"
DYRA = "dyra: форма: в модели провал там, где в фото предмет: кусок 0.0245 площади"
CLORE = "после отказа Salad — на Clore: не дошёл: машин не было: 3 раз подряд за 4 ч"


def pasport(папка, name, gen_status, prichina="", glb=True, foto=True, razmery=(50, 40, 42)):
    d = os.path.join(папка, name)
    os.makedirs(d)
    ps = {"vhod": {"razmery": {"sh": razmery[0], "g": razmery[1], "v": razmery[2]}},
          "shagi": ([] if gen_status is None else [{"imya": "gen", "status": gen_status, "prichina": prichina}])}
    json.dump(ps, open(os.path.join(d, "pasport.json"), "w", encoding="utf-8"), ensure_ascii=False)
    if glb:
        open(os.path.join(d, "glb.glb"), "wb").write(b"glTF" + name.encode() * 400)
    if foto:
        from PIL import Image
        Image.new("RGBA", (40, 30), (200, 10, 10, 255)).save(os.path.join(d, "rgba.png"))
    return d


@pytest.mark.parametrize("g,ожидание", [
    ({"status": "proshla"}, "godne"),
    ({"status": "ne_proshla", "prichina": IOU}, "brak"),
    ({"status": "ne_proshla", "prichina": DYRA}, "brak"),
    ({"status": "ne_proshla", "prichina": CLORE}, "ne_doshel"),   # не брак товара: машины не нашлось
    ({"status": "ne_provereno", "prichina": "gen к3: ждёт ресурса (1-й раз подряд)"}, "ne_doshel"),
    (None, "ne_doshel"),
])
def test_status(g, ожидание):
    assert D.status_pasporta(g)[0] == ожидание


@pytest.mark.parametrize("pr,часть", [
    (IOU, "88 % при норме 90 %"),
    (DYRA, "провал"),
    ("dyra: форма: нет задней стенки: 31% силуэта сзади лежит глубже", "нет задней стенки"),
    (CLORE, "машин не было"),
    ("gen к3: ждёт ресурса (2-й раз подряд) — машина", "ждал машину"),
    ("gen к5: формы TRELLIS.2 нет — шаг forma_t2 не дал файла", "форму не построили"),
    ("gen к3: ждёт покраски — задание отработало, покраска не вернула модель (oom_gpu)", "не вернула модель"),
    ("совсем новая причина; подробности", "совсем новая причина"),
    ("", "причина не записана"),
])
def test_kratko(pr, часть):
    assert часть in D.kratko(pr)


def test_razbor_vhoda(tmp_path):
    p = str(tmp_path)
    d1 = pasport(p, "1_100", "proshla")
    pasport(p, "1_200", "ne_proshla", IOU)
    строки = ["# комментарий", "", d1, "1:200", "9:999", "7_1\tbrak\t-\t-\tплохо\tКресло Х", "8_1\tbrak\t-\t-\tплохо"]
    r = D.razobrat_vhod(строки, p)
    by = {e["id"]: e for e in r}
    assert by["1_100"]["status"] == "godne" and by["1_100"]["glb"] and by["1_100"]["foto"]
    assert by["1_100"]["razmer"] == "50×40×42 см"
    assert by["1_200"]["status"] == "brak"
    assert by["9_999"]["status"] == "ne_doshel" and "паспорта не нашли" in by["9_999"]["prichina"]   # молча не теряем
    assert by["7_1"]["name"] == "Кресло Х" and by["7_1"]["glb"] is None
    with pytest.raises(ValueError):
        D.razobrat_vhod(["a\tneponyatno\t-\t-\tx"], p)


def test_iz_skriptov(tmp_path):
    sh = tmp_path / "a-1.sh"
    sh.write_text("python x.py --spisok /s/a.txt --papka /p/a --shagi q\npython x.py --spisok /s/b.txt --papka /p/b\n"
                  "python x.py --spisok /s/a.txt --papka /p/a\n", encoding="utf-8")
    assert D.iz_skriptov(str(tmp_path / "a-*.sh")) == [("/s/a.txt", "/p/a"), ("/s/b.txt", "/p/b")]


def test_dobor_ne_proshla_bez_glb_у_не_дошёл(tmp_path):
    d = pasport(str(tmp_path), "1_1", "ne_provereno", "gen к5: формы TRELLIS.2 нет")
    e = D.iz_pasporta(d)
    assert e["status"] == "ne_doshel" and e["glb"] is None and e["foto"]   # старая модель у не дошедшего не показывается


def args(tmp_path, **kw):
    a = dict(vhod=None, papka=None, spisok=None, iz_skriptov=None, zagolovok="Проба", out=str(tmp_path / "out"), name="t", publish=False)
    a.update(kw)
    return argparse.Namespace(**a)


def test_sborka_i_stranica(tmp_path):
    p = str(tmp_path / "papka")
    os.makedirs(p)
    pasport(p, "1_100", "proshla")
    pasport(p, "1_200", "ne_proshla", IOU, razmery=(1, 2, 3))
    pasport(p, "1_300", "ne_proshla", DYRA)
    pasport(p, "1_400", "ne_provereno", "gen к5: формы TRELLIS.2 нет", glb=False)
    pasport(p, "1_500", "proshla", foto=False)
    sp = tmp_path / "s.txt"
    sp.write_text("1:100 1:200 1:300 1:400 1:500 1:999", encoding="utf-8")
    имена = {"1_100": "Стул <b>Мягкий</b>", "1_200": "Кресло"}
    st = D.sobrat(args(tmp_path, spisok=str(sp), papka=p), imena=lambda mid: (имена.get(mid, ""), ""))
    assert (st["godne"], st["brak"], st["ne_doshel"], st["total"]) == (2, 2, 2, 6)
    page = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    # порядок: годен → брак → не дошёл; у годных и брака — модель и фото; у не дошедших — только строка
    assert page.index("годен</div>") < page.index("брак: форма не совпала") < page.index("не дошёл: форму не построили")
    assert page.count("<model-viewer") == 4
    assert "брак: форма не совпала с фото: 88 % при норме 90 %" in page
    assert "брак: в модели провал" in page
    assert "Стул &lt;b&gt;Мягкий&lt;/b&gt;" in page and "<b>Мягкий</b>" not in page           # название экранируется
    assert "Название не найдено" in page                                              # названия нет — не пустая строка
    assert "Фото магазина не найдено" in page                                                    # у 1_500 фото нет
    assert "годен 2 · брак 2 · не дошли 2 (всего 6)" in page
    assert "1×2×3 см" in page
    m = os.listdir(tmp_path / "out" / "m")
    assert sum(f.endswith(".glb") for f in m) == 4 and sum(f.endswith(".jpg") for f in m) == 4
    assert json.load(open(tmp_path / "out" / "status.json", encoding="utf-8"))["bez_modeli"] == []
    # повтор: файлы те же (имя по содержимому), ничего не пересобирается заново
    st2 = D.sobrat(args(tmp_path, spisok=str(sp), papka=p), imena=lambda mid: (имена.get(mid, ""), ""))
    assert st2["godne"] == 2 and sorted(os.listdir(tmp_path / "out" / "m")) == sorted(m)


def test_dva_spiska_odin_tovar(tmp_path):
    p = str(tmp_path / "p")
    os.makedirs(p)
    pasport(p, "1_1", "proshla")
    sp = tmp_path / "s.txt"
    sp.write_text("1:1 1:1", encoding="utf-8")
    assert len(D.zapisi(args(tmp_path, spisok=str(sp), papka=p))) == 1


def test_imya_dlya_prod_papki():
    with pytest.raises(SystemExit):
        D.main(["--vhod", "x", "--name", "../etc"])
    with pytest.raises(SystemExit):
        D.main(["--name", "ok"])   # входа нет


def test_zapasnoe_nazvanie_po_tipu(tmp_path):
    p = tmp_path / "p"
    os.makedirs(p)
    pasport(str(p), "1_77", "proshla")
    (tmp_path / "s.txt").write_text("1:77", encoding="utf-8")
    (tmp_path / "d.json").write_text(json.dumps({"roli": {"1:77": "стул"}}), encoding="utf-8")
    (tmp_path / "a-1.sh").write_text(f"x --spisok {tmp_path}/s.txt --papka {p} --dop {tmp_path}/d.json\n", encoding="utf-8")
    D.sobrat(args(tmp_path, iz_skriptov=str(tmp_path / "a-*.sh")), imena=lambda mid: ("", ""))
    assert "Стул — название не найдено, №77" in open(tmp_path / "out" / "index.html", encoding="utf-8").read()
