"""tools/ops/demo_modeli_page.py (Z98): модель Pixal3D до переноса фото, замечание проверки вместо вердикта кода, кнопка «Брак», разбор входа,
сборка на подставных прогонах. Сеть, БД и платное не трогаются: название — подставной `imena`, модель ≤5 МБ копируется как есть, фото — PIL."""
import argparse
import hashlib
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import demo_modeli_page as D  # noqa: E402

IOU = "совмещение формы с фото: IoU 88 % < 90 %; модель без краски"
DYRA = "dyra: форма: в модели провал там, где в фото предмет: кусок 0.0245 площади"
CLORE = "после отказа Salad — на Clore: не дошёл: машин не было: 3 раз подряд за 4 ч"


def pasport(папка, name, gen_status, prichina="", syroy=True, foto=True, razmery=(50, 40, 42), sha_ok=True, vyhod=True):
    """Папка товара: pasport.json с шагом gen; glb_syroy.glb (Pixal3D), glb.glb (итог с переносом фото — страница его не берёт), rgba.png."""
    d = os.path.join(папка, name)
    os.makedirs(d)
    data = b"glTF" + name.encode() * 400
    gen = {"imya": "gen", "status": gen_status, "prichina": prichina}
    if gen_status is None:
        gen = None
    if gen is not None and vyhod:
        sha = hashlib.sha256(data).hexdigest() if sha_ok else "0" * 64
        gen["vyhod"] = {"glb_syroy": ["glb_syroy.glb", sha]}
    ps = {"vhod": {"razmery": {"sh": razmery[0], "g": razmery[1], "v": razmery[2]}}, "shagi": [] if gen is None else [gen]}
    json.dump(ps, open(os.path.join(d, "pasport.json"), "w", encoding="utf-8"), ensure_ascii=False)
    if syroy:
        open(os.path.join(d, "glb_syroy.glb"), "wb").write(data)
    open(os.path.join(d, "glb.glb"), "wb").write(b"glTF-s-perenosom-foto" * 200)
    if foto:
        from PIL import Image
        Image.new("RGBA", (40, 30), (200, 10, 10, 255)).save(os.path.join(d, "rgba.png"))
    return d


def gen_of(d):
    return json.load(open(d + "/pasport.json"))["shagi"][0]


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


def test_pixal3d_только_выход_gen_с_совпавшим_хешем(tmp_path):
    p = str(tmp_path)
    d = pasport(p, "1_1", "proshla")
    f, why = D.pixal3d(d, gen_of(d))
    assert f == d + "/glb_syroy.glb" and why == ""
    assert not f.endswith("/glb.glb")                                                 # итог с переносом фото страница не берёт никогда
    d2 = pasport(p, "1_2", "proshla", sha_ok=False)                                   # файл не тот, что записал паспорт
    assert D.pixal3d(d2, gen_of(d2)) == (None, "файл не совпал с записью паспорта")
    d3 = pasport(p, "1_3", "ne_provereno", "gen к3: ждёт ресурса", vyhod=False)       # gen не отдал модель — чужой старый файл не в счёт
    assert D.pixal3d(d3, gen_of(d3))[0] is None
    d4 = pasport(p, "1_4", "proshla", syroy=False)
    assert D.pixal3d(d4, gen_of(d4)) == (None, "файла нет на диске")
    assert D.pixal3d(d4, None)[0] is None


def test_iz_pasporta_замечание_а_не_вердикт(tmp_path):
    p = str(tmp_path)
    e = D.iz_pasporta(pasport(p, "1_1", "proshla"))
    assert e["zamechanie"] == "" and e["glb"] and e["foto"] and e["razmer"] == "50×40×42 см"
    assert "status" not in e                                                          # вердикта кода в записи нет
    e = D.iz_pasporta(pasport(p, "1_2", "ne_proshla", IOU))
    assert "88 % при норме 90 %" in e["zamechanie"] and e["glb"]                      # модель Pixal3D показываем и при замечании
    e = D.iz_pasporta(pasport(p, "1_3", "ne_proshla", CLORE, syroy=False))
    assert "машин не было" in e["zamechanie"] and e["glb"] is None
    e = D.iz_pasporta(pasport(p, "1_4", None, syroy=False))
    assert "не запускался" in e["zamechanie"] and e["glb"] is None


def test_razbor_vhoda(tmp_path):
    p = str(tmp_path)
    d1 = pasport(p, "1_100", "proshla")
    pasport(p, "1_200", "ne_proshla", IOU)
    строки = ["# комментарий", "", d1, "1:200", "9:999", "7_1\t/x/m.glb\t-\tзамечание\tКресло Х"]
    by = {e["id"]: e for e in D.razobrat_vhod(строки, p)}
    assert by["1_100"]["glb"] and by["1_100"]["foto"]
    assert "88 %" in by["1_200"]["zamechanie"]
    assert by["9_999"]["glb"] is None and "паспорта не нашли" in by["9_999"]["zamechanie"]   # молча не теряем
    assert by["7_1"]["name"] == "Кресло Х" and by["7_1"]["glb"] == "/x/m.glb" and by["7_1"]["foto"] is None
    with pytest.raises(ValueError):
        D.razobrat_vhod(["a\tb"], p)
    assert by["7_1"]["posle_glb"] is None and by["7_1"]["podpis_do"] == ""


def test_tri_okna_do_posle(tmp_path):
    """Z99: строка с glb_после — карточка «фото | до | после», подписи с числами под окнами; без него — прежние два окна."""
    p = str(tmp_path)
    d = pasport(p, "1_100", "proshla")
    do, posle = os.path.join(d, "glb_syroy.glb"), os.path.join(d, "glb-cvet.glb")
    open(posle, "wb").write(b"glTF-posle" * 300)
    sp = tmp_path / "v.txt"
    sp.write_text(f"1_100\t{do}\t{d}/rgba.png\t\tШкаф\t\t\t{posle}\tΔE 7,1\tΔE 0,7 · подогнано\n"
                  f"1_200\t{do}\t{d}/rgba.png\t\tКомод\n", encoding="utf-8")
    a = args(tmp_path, vhod=[str(sp)])
    D.sobrat(a, imena=lambda mid: ("", ""))
    page = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    assert page.count('<div class="row tri">') == 1 and page.count('<div class="row">') == 1
    assert page.count("<model-viewer") == 3
    assert "<b>До</b> · ΔE 7,1" in page and "<b>После</b> · ΔE 0,7 · подогнано" in page
    assert len([f for f in os.listdir(tmp_path / "out" / "m") if f.endswith(".glb")]) == 3   # до и после — разные файлы (+ «до» второго)
    assert page.count('class="brak"') == 2


def test_kod_ne_brakuet(tmp_path):
    """Брак — только кнопка человека (владелец TG 4260, 4285): слова кода «брак/забракована/не берём/отказ/модель остаётся прежней»
    в замечании и подписях до/после становятся «пометкой»; на странице ни одна кнопка не нажата, счётчик берётся только с сервера."""
    p = str(tmp_path)
    d = pasport(p, "1_100", "proshla")
    do = os.path.join(d, "glb_syroy.glb")
    sp = tmp_path / "v.txt"
    sp.write_text(f"1_100\t{do}\t{d}/rgba.png\tбрак: цвет\tШкаф\t\t\t{do}\tне берём: часть стала хуже\tЗабракована, модель остаётся прежней\n"
                  f"1_200\t{do}\t{d}/rgba.png\tОтказ шага forma\tКомод\n", encoding="utf-8")
    a = args(tmp_path, vhod=[str(sp)])
    D.sobrat(a, imena=lambda mid: ("", ""))
    page = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    import re as _re
    tekst = _re.sub(r"<script.*?</script>", "", page, flags=_re.S)            # разметка без кода страницы (в JS — селекторы кнопки)
    vidimoe = _re.sub(r"<[^>]+>", " ", _re.sub(r"<style.*?</style>", "", tekst, flags=_re.S))
    assert "в браке:" in vidimoe and 'id="nbad">…<' in page                  # счётчик — только с сервера, кодом не заполнен
    vidimoe = vidimoe.replace("Брак", "").replace("в браке:", "")            # кнопка человека и её счётчик
    assert not _re.search(r"(?i)брак|не бер[её]м|отказ|оста[её]тся прежней", vidimoe), vidimoe
    razmetka = _re.sub(r"<style.*?</style>", "", tekst, flags=_re.S)          # кнопки в разметке; в CSS/JS — только селекторы
    assert razmetka.count('aria-pressed="true"') == 0 and razmetka.count('aria-pressed="false"') == 2
    assert "пометка: цвет" in page and "пометка: часть стала хуже" in page
    assert D.bez_braka("Модель забракована при приёмке") == "Модель пометка при приёмке"


def test_foto_vyrezka_png(tmp_path):
    """TG 4287/4288: колонка «фото» — наша вырезка rgba.png: PNG с прозрачным фоном, обрезка по силуэту, не больше FOTO_MAX и не растянута,
    без серого фона; подпись — параметром (--podpis-foto)."""
    from PIL import Image
    p = str(tmp_path)
    d = pasport(p, "1_100", "proshla")
    im = Image.new("RGBA", (1600, 2000), (0, 0, 0, 0))
    im.paste((200, 150, 100, 255), (100, 100, 1500, 1900))
    im.save(os.path.join(d, "rgba.png"))
    sp = tmp_path / "v.txt"
    sp.write_text(f"1_100\t{d}/glb_syroy.glb\t{d}/rgba.png\t\tШкаф\n", encoding="utf-8")
    a = args(tmp_path, vhod=[str(sp)], podpis_foto="фото divan.ru")
    D.sobrat(a, imena=lambda mid: ("", ""))
    page = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    png = [f for f in os.listdir(tmp_path / "out" / "m") if f.endswith(".png")]
    assert len(png) == 1 and f"m/{png[0]}" in page and "<figcaption>фото divan.ru</figcaption>" in page
    out = Image.open(tmp_path / "out" / "m" / png[0])
    assert out.mode == "RGBA" and max(out.size) == D.FOTO_MAX and out.size[1] > out.size[0]   # обрезано по силуэту 1400×1800, уменьшено до 1200
    assert ".ref img { width: 100%; aspect-ratio: 1; object-fit: contain; background: transparent;" in page


def test_podpis_k6(tmp_path):
    """Z99: --k6 — подпись под моделью «к6: Pixal3D + Direct3D-V3, покраска UltraTex», а не «без переноса фото» (это Z98); своя подпись строки главнее;
    без флага — прежняя подпись."""
    p = str(tmp_path)
    d = pasport(p, "1_100", "proshla")
    sp = tmp_path / "v.txt"
    sp.write_text(f"1_100\t{d}/glb_syroy.glb\t{d}/rgba.png\t\tШкаф\n"
                  f"1_200\t{d}/glb_syroy.glb\t{d}/rgba.png\t\tКомод\tсвоя подпись\n", encoding="utf-8")
    D.sobrat(args(tmp_path, vhod=[str(sp)], k6=True), imena=lambda mid: ("", ""))
    page = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    assert page.count(f"<figcaption>{D.PODPIS_K6} ·") == 1 and page.count("<figcaption>своя подпись ·") == 1 and "без переноса фото" not in page
    t2 = tmp_path / "bez"
    t2.mkdir()
    D.sobrat(args(t2, vhod=[str(sp)]), imena=lambda mid: ("", ""))
    page2 = open(t2 / "out" / "index.html", encoding="utf-8").read()
    assert D.PODPIS_K6 not in page2 and page2.count("без переноса фото") == 1


def test_iz_skriptov(tmp_path):
    sh = tmp_path / "a-1.sh"
    sh.write_text("python x.py --spisok /s/a.txt --papka /p/a --shagi q\npython x.py --spisok /s/b.txt --papka /p/b\n"
                  "python x.py --spisok /s/a.txt --papka /p/a\n", encoding="utf-8")
    assert D.iz_skriptov(str(tmp_path / "a-*.sh")) == [("/s/a.txt", "/p/a"), ("/s/b.txt", "/p/b")]


def args(tmp_path, **kw):
    a = dict(vhod=None, papka=None, spisok=None, iz_skriptov=None, dop=None, zagolovok="Проба", out=str(tmp_path / "out"), name="t-1", publish=False)
    a.update(kw)
    return argparse.Namespace(**a)


def sborka(tmp_path):
    p = str(tmp_path / "papka")
    os.makedirs(p)
    pasport(p, "1_100", "proshla")
    pasport(p, "1_200", "ne_proshla", IOU, razmery=(1, 2, 3))
    pasport(p, "1_300", "ne_proshla", DYRA)
    pasport(p, "1_400", "ne_provereno", "gen к5: формы TRELLIS.2 нет", syroy=False, vyhod=False)
    pasport(p, "1_500", "proshla", foto=False)
    sp = tmp_path / "s.txt"
    sp.write_text("1:100 1:200 1:300 1:400 1:500 1:999", encoding="utf-8")
    имена = {"1_100": "Стул <b>Мягкий</b>", "1_200": "Кресло"}
    st = D.sobrat(args(tmp_path, spisok=str(sp), papka=p), imena=lambda mid: (имена.get(mid, ""), ""))
    return st, open(tmp_path / "out" / "index.html", encoding="utf-8").read(), sp, p, имена


def test_sborka_i_stranica(tmp_path):
    st, page, sp, p, имена = sborka(tmp_path)
    assert (st["total"], st["s_modelyu"], st["bez_modeli"], st["s_zamechaniem"]) == (6, 4, 2, 4)
    # справа ТОЛЬКО Pixal3D: четыре модели, подпись «без переноса фото», итоговых glb.glb в копиях нет
    assert page.count("<model-viewer") == 4 and "Модель Pixal3D, без переноса фото" in page
    m = os.listdir(tmp_path / "out" / "m")
    assert sum(f.endswith(".glb") for f in m) == 4 and sum(f.endswith(".png") for f in m) == 4   # фото — наша вырезка PNG (TG 4287/4288)
    for f in m:
        if f.endswith(".glb"):
            assert b"s-perenosom-foto" not in open(tmp_path / "out" / "m" / f, "rb").read()
    # нет модели — строка, а не карточка с пустым окном
    assert page.count("нет модели Pixal3D") >= 2 and page.index('<h3 class="ndh">') > page.rindex("<model-viewer")
    # вердикты кода не показываются: ни «годен», ни «брак: причина»; замечание — нейтральной строкой
    assert "годен" not in page.lower() and "брак:" not in page
    assert "замечание проверки: форма не совпала с фото: 88 % при норме 90 %" in page
    assert "замечание проверки: в модели провал" in page
    assert "замечание проверки: форму не построили" in page
    # одна кнопка «Брак» на каждый товар (и с моделью, и без), по одной на id
    assert page.count('class="brak"') == 6
    for i in ("1_100", "1_200", "1_300", "1_400", "1_500", "1_999"):
        assert f'<button type="button" class="brak" data-item="{i}"' in page
    # запись на сервер: желаемое состояние, имя страницы
    assert 'data-page="t-1"' in page and "/api/lab/demo-modeli/marks" in page and "bad: want" in page
    assert "Стул &lt;b&gt;Мягкий&lt;/b&gt;" in page and "<b>Мягкий</b>" not in page           # название экранируется
    assert "Название не найдено" in page and "Фото магазина не найдено" in page
    assert "с моделью Pixal3D 4, без модели 2 (всего 6)" in page
    assert "1×2×3 см" in page
    assert json.load(open(tmp_path / "out" / "status.json", encoding="utf-8"))["otkazy"] == []
    # повтор: файлы те же (имя по содержимому), ничего не пересобирается заново
    st2 = D.sobrat(args(tmp_path, spisok=str(sp), papka=p), imena=lambda mid: (имена.get(mid, ""), ""))
    assert st2["s_modelyu"] == 4 and sorted(os.listdir(tmp_path / "out" / "m")) == sorted(m)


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


def _kartochki(tmp_path, id_, kart):
    p = tmp_path / "p"
    os.makedirs(p, exist_ok=True)
    pasport(str(p), f"1_{id_}", "proshla")
    (tmp_path / "s.txt").write_text(f"1:{id_}", encoding="utf-8")
    (tmp_path / "d.json").write_text(json.dumps({"roli": {f"1:{id_}": "стул"}, "kartochki": kart}), encoding="utf-8")
    (tmp_path / "a-1.sh").write_text(f"x --spisok {tmp_path}/s.txt --papka {p} --dop {tmp_path}/d.json\n", encoding="utf-8")


def test_nazvanie_iz_kartochki_mcp_i_zapasnoe(tmp_path):
    _kartochki(tmp_path, 88, {"1:88": {"name": "Тумба Моррис 47x55", "role": "тумба"}})
    D.sobrat(args(tmp_path, iz_skriptov=str(tmp_path / "a-*.sh")), imena=lambda mid: ("", ""))
    page = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    assert "Тумба Моррис 47x55" in page and "название не найдено" not in page.lower()
    D.sobrat(args(tmp_path, iz_skriptov=str(tmp_path / "a-*.sh"), out=str(tmp_path / "o2")), imena=lambda mid: ("Из каталога", ""))   # каталог главнее
    assert "Из каталога" in open(tmp_path / "o2" / "index.html", encoding="utf-8").read()
    # ни каталога, ни карточки — тип и номер, а не пустая строка
    _kartochki(tmp_path, 77, {})
    D.sobrat(args(tmp_path, iz_skriptov=str(tmp_path / "a-*.sh"), out=str(tmp_path / "o3")), imena=lambda mid: ("", ""))
    assert "Стул — название не найдено, №77" in open(tmp_path / "o3" / "index.html", encoding="utf-8").read()


def _varianty_vhod(tmp_path, kolonka8):
    """Ручная строка: id, glb «-», фото, замечание, название, подпись, размеры, 8–10 (до/после Z99) пустые, 11-й столбец — варианты."""
    from PIL import Image
    Image.new("RGBA", (40, 30), (9, 9, 9, 255)).save(tmp_path / "f.png")
    for n in ("a", "b", "c"):
        (tmp_path / f"{n}.glb").write_bytes(b"glTF" + n.encode() * 400)
    v = tmp_path / "v.tsv"
    v.write_text("\t".join(["9_1", "-", str(tmp_path / "f.png"), "", "Стол Фитч", "", "", "", "", "", kolonka8]) + "\n", encoding="utf-8")
    return str(v)


def test_varianty_odin_tovar_neskolko_modelej_brak_i_vmeste(tmp_path):
    """Z126: страница пятен собиралась руками и была без «Брак». Теперь — общий шаблон: у товара несколько моделей (было | стало | стало 2) в одной
    карточке, одна кнопка «Брак» на товар, камеры связаны."""
    kol8 = f"Было={tmp_path}/a.glb;Стало={tmp_path}/b.glb;Стало 2={tmp_path}/c.glb"
    D.sobrat(args(tmp_path, vhod=[_varianty_vhod(tmp_path, kol8)]), imena=lambda mid: ("", ""))
    page = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    assert page.count("<model-viewer") == 3 and page.count('data-pair="1"') == 3
    assert page.count('class="brak"') == 1 and '<button type="button" class="brak" data-item="9_1"' in page   # одна кнопка на товар, не на модель
    assert 'class="row r4"' in page                                    # фото + три модели в ряд
    for pod in ("Было", "Стало", "Стало 2"):
        assert f"{pod} · " in page
    assert "camera-change" in page and "data-pair" in page and "/api/lab/demo-modeli/marks" in page
    assert sum(f.endswith(".glb") for f in os.listdir(tmp_path / "out" / "m")) == 3
    st = json.load(open(tmp_path / "out" / "status.json", encoding="utf-8"))
    assert (st["total"], st["s_modelyu"], st["otkazy"]) == (1, 1, [])


def test_do_posle_chastnyj_sluchaj_variantov(tmp_path):
    """Z126 ↔ Z99: «до | после» (столбцы 8–10) собирается той же схемой «варианты» — те же две модели в карточке, те же подписи, и теперь они крутятся вместе
    (data-pair, общий код связи камер). Те же слова, что и через 11-й столбец, дают ту же карточку."""
    d = tmp_path / "x"
    d.mkdir()
    do, posle = d / "do.glb", d / "posle.glb"
    do.write_bytes(b"glTF-do" * 300)
    posle.write_bytes(b"glTF-posle" * 300)
    from PIL import Image
    Image.new("RGBA", (40, 30), (9, 9, 9, 255)).save(d / "f.png")
    sp = tmp_path / "v.tsv"
    sp.write_text("\t".join(["1_1", str(do), str(d / "f.png"), "", "Шкаф", "", "", str(posle), "ΔE 7,1", "ΔE 0,7"]) + "\n", encoding="utf-8")
    D.sobrat(args(tmp_path, vhod=[str(sp)]), imena=lambda mid: ("", ""))
    p1 = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    assert p1.count('data-pair="1"') == 2 and '<div class="row tri">' in p1
    assert "<b>До</b> · ΔE 7,1" in p1 and "<b>После</b> · ΔE 0,7" in p1 and 'alt="Шкаф — модель до"' in p1 and 'alt="Шкаф — модель после"' in p1
    assert p1.count('class="brak"') == 1
    # общая схема: те же две модели вариантами → тоже две карточных окна подряд и общая связь камер
    sp2 = tmp_path / "v2.tsv"
    sp2.write_text("\t".join(["1_1", "-", str(d / "f.png"), "", "Шкаф", "", "", "", "", "", f"До={do};После={posle}"]) + "\n", encoding="utf-8")
    D.sobrat(args(tmp_path, vhod=[str(sp2)], out=str(tmp_path / "o2")), imena=lambda mid: ("", ""))
    p2 = open(tmp_path / "o2" / "index.html", encoding="utf-8").read()
    assert p2.count("<model-viewer") == 2 and '<div class="row tri">' in p2


def test_varianty_odna_model_stranica_prezhnyaya(tmp_path):
    D.sobrat(args(tmp_path, vhod=[_varianty_vhod(tmp_path, f"Одна={tmp_path}/a.glb")]), imena=lambda mid: ("", ""))
    page = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    assert page.count("<model-viewer") == 1 and 'class="row"' in page and "row r" not in page.split("<body")[1]


def test_slova_stranicy_ne_pixal3d_kogda_zadany(tmp_path):
    """Z126: страница k6t-30 (TRELLIS.2 + UltraTex) говорила про Pixal3D. Заданные --podpis/--net-modeli/--shapka/--zagolovok вытесняют слова по умолчанию везде:
    шапка, подпись и alt модели, заголовок раздела «нет модели»; а без них — прежние слова (страницы Pixal3D не меняются)."""
    sp = tmp_path / "s.txt"
    sp.write_text("1:100 1:999", encoding="utf-8")
    p = str(tmp_path / "papka")
    os.makedirs(p)
    pasport(p, "1_100", "proshla")
    kw = dict(spisok=str(sp), papka=p)
    D.sobrat(args(tmp_path, **kw, zagolovok="k6t после цвета", shapka="с моделью k6t", podpis="Модель k6t (TRELLIS.2 + UltraTex)",
                  net_modeli="нет модели k6t"), imena=lambda mid: ("Стул", ""))
    page = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    assert "Pixal" not in page
    assert "Модель k6t (TRELLIS.2 + UltraTex) · " in page and "— Модель k6t (TRELLIS.2 + UltraTex)\"" in page
    assert '<h3 class="ndh">нет модели k6t</h3>' in page and "нет модели k6t" in page
    D.sobrat(args(tmp_path, **kw, out=str(tmp_path / "o2")), imena=lambda mid: ("Стул", ""))
    page2 = open(tmp_path / "o2" / "index.html", encoding="utf-8").read()
    assert "Модель Pixal3D, без переноса фото · " in page2 and '<h3 class="ndh">нет модели Pixal3D</h3>' in page2


def test_varianty_kriviye_stroki():
    with pytest.raises(ValueError):
        D.varianty_iz("без-равно")
    assert D.varianty_iz("") == [] and D.varianty_iz("-") == []
    assert D.varianty_iz("А=/x/1.glb; Б = /x/2.glb") == [("А", "/x/1.glb"), ("Б", "/x/2.glb")]
