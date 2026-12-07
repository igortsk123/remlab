"""Промпт чтения листа = общая часть + раздел страны из `tools/floorplan/strany/<код>.md` (T-20261207-16; база — promptB3, замены строк по сводке 07.12)."""
import importlib.util
import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
FP = HERE.parents[1]
sp = importlib.util.spec_from_file_location('sobrat_prompt', FP / 'strany' / 'sobrat.py')
S = importlib.util.module_from_spec(sp)
sp.loader.exec_module(S)

PROMPT = (FP / 'etazhi' / 'PROMPT.md').read_text(encoding='utf-8')
RU = (FP / 'strany' / 'ru.md').read_text(encoding='utf-8')
ZAMENENNYE = json.loads((HERE / 'prompt_zamenennye.json').read_text(encoding='utf-8'))
ZAGOLOVOK = 'Правила российских планов (обязательно)'   # задание по-русски (T-20261207-26, TG 4408)


def test_razdel_odin_i_v_konce():
    assert PROMPT.count(ZAGOLOVOK) == 1
    assert PROMPT.endswith('\n\n' + RU)
    assert PROMPT == S.sobrat(PROMPT)                          # PROMPT.md не разошёлся с файлом страны


def test_starye_stroki_zameneny():
    stroki = PROMPT.split('\n')
    assert len(ZAMENENNYE) == 14
    assert [s for s in ZAMENENNYE if s in stroki] == []
    assert '0.85 m' not in PROMPT
    assert 'The railing on the outer edge alone does not establish glazing' not in PROMPT


def test_pravila_vladelca_na_meste():
    for s in ('межкомнатная — 0,8 м', 'самое маленькое помещение квартиры — «Санузел»', 'вдоль косого (не 90°) или кривого участка наружной стены',
              'пространство между ними — «Балкон»', 'дай ему id "d_entrance"', '(3) Построй ОДИН граф стен',
              '{СПИСОК_ТИПОВ}', '«Помещение 1», «Помещение 2»', 'без округления и без пересчёта', 'Входная дверь квартиры открывается наружу',
              'Окна — только те, что нарисованы на листе', 'застекли по наружному краю'):
        assert s in PROMPT, s


def test_vtoraya_strana_vstaet_ryadom(tmp_path, monkeypatch):
    shutil.copy(FP / 'strany' / 'ru.md', tmp_path / 'ru.md')
    (tmp_path / 'uk.md').write_text('UK floor plan conventions (mandatory)\n- test line\n', encoding='utf-8')
    monkeypatch.setattr(S, 'HERE', tmp_path)
    oba = S.sobrat(PROMPT, ('ru', 'uk'))
    assert oba == PROMPT + '\nUK floor plan conventions (mandatory)\n- test line\n'
    assert S.sobrat(oba, ('ru',)) == PROMPT                    # пересборка заменяет разделы, не копит
