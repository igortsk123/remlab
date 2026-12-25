"""tools/ops/demo_modeli_page.py: ручная строка списка с подписью под моделью и размерами каталога (23.12, ❓63: выборка мешей каталога — пуфы и торшеры,
не Pixal3D), шапка страницы `--shapka`. Прежняя подпись Pixal3D по умолчанию не меняется (её держит test_demo_modeli_page.py)."""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import demo_modeli_page as D  # noqa: E402


def test_zamechanie_dlya_cheloveka_i_podrobno():
    """Z116 (директор 25.12): «текст для человека ‖ числа» — строка без «замечание проверки:», числа свёрнуты «подробно»; без ‖ — как было."""
    h = D.zam_html("Цвет может не совпадать с фото — проверьте глазом: модель темнее ‖ ΔE 9.0; ΔL −6 <x>")
    assert h.startswith('<div class="zam">Цвет может не совпадать с фото — проверьте глазом: модель темнее<details class="podr"><summary>подробно</summary>')
    assert "ΔE 9.0; ΔL −6 &lt;x&gt;</details>" in h and "замечание проверки" not in h
    assert D.zam_html("пропорции 2,1×") == '<div class="zam">замечание проверки: пропорции 2,1×</div>'
    assert D.zam_html("Цвет не подгонялся под фото ‖ ") == '<div class="zam">Цвет не подгонялся под фото</div>', 'пустое «подробно» не рисуем'
    assert D.zam_html("") == ""


def test_ruchnaya_stroka_podpis_i_razmer(tmp_path):
    from PIL import Image
    foto = tmp_path / "f.png"
    Image.new("RGB", (40, 40), (200, 100, 50)).save(foto)
    glb = tmp_path / "m.glb"
    glb.write_bytes(b"glTF" + b"\0" * 64)
    vhod = tmp_path / "v.tsv"
    vhod.write_text(f"1_10\t{glb}\t{foto}\tпропорции 2,1×\tПуф <Тест>\tМеш Hunyuan, покраски нет\t110×45×51 см\n"
                    f"1_11\t{glb}\t{foto}\t\tТоршер\n", encoding="utf-8")
    a = argparse.Namespace(vhod=[str(vhod)], papka=None, spisok=None, iz_skriptov=None, dop=None, zagolovok="Проба", out=str(tmp_path / "out"),
                           name="t-2", publish=False, shapka="с моделью")
    st = D.sobrat(a, imena=lambda mid: ("", ""))
    page = open(tmp_path / "out" / "index.html", encoding="utf-8").read()
    assert st["total"] == 2 and st["s_modelyu"] == 2
    assert "Меш Hunyuan, покраски нет" in page and "110×45×51 см" in page and "замечание проверки: пропорции 2,1×" in page
    assert page.count("Модель Pixal3D, без переноса фото · ") == 1          # у второй строки подписи нет — прежняя по умолчанию
    assert "— с моделью 2, без модели 0" in page and "с моделью Pixal3D" not in page
    assert "Пуф &lt;Тест&gt;" in page                                      # название экранируется
