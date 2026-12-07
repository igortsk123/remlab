"""Задания Opus (PROMPT.md) и Gemini (labels8d-try) — по-русски и в лад (T-20261207-26; владелец TG 4362, 4404–4409; план etazhi-nejroset-chistki-01 Ф3).
Без сети, моделей и данных DEV (CI, job planner).
  + общие правила владельца — в обоих: тип из {СПИСОК_ТИПОВ}, иначе «Помещение N»; площадь без округления; имена/коды как напечатаны; санузлы парой, кухня-гостиная;
  + Gemini 8d несёт все ключи ответа, которые разбирает код (те же, что в живом 8c), и концы размеров p1/p2;
  − сайт не переключён: живая версия Gemini — прежняя (VERSIYA ≠ labels8d-try) до «принято» владельца;
  − в русских заданиях нет английских строк правил (контроль: в 8c они есть — тест способен упасть)."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import reader_labels6_try as R  # noqa: E402

OPUS = (ROOT / 'tools' / 'floorplan' / 'etazhi' / 'PROMPT.md').read_text(encoding='utf-8')
GEM = R.zadanie('labels8d-try')
STAR = R.zadanie('labels8c-try')

OBSHCHIE = ('{СПИСОК_ТИПОВ}', 'Помещение 1', 'без округления', 'по содержимому', 'унитаз', '«С/У»', '«1ж»', 'меньшее', 'кухня-гостиная')
ANGL = ('Reply with', 'floor plan', 'Copy the', 'Never ', 'Read ')


def norm(s):
    return s.lower().replace('«', '').replace('»', '').replace('"', '').replace("'", '')


def test_obshchie_pravila_v_oboih():
    for f in OBSHCHIE:
        assert norm(f) in norm(OPUS), ('Opus', f)
        assert norm(f) in norm(GEM), ('Gemini', f)


def test_gemini_klyuchi_otveta_kak_v_8c():
    klyuchi = set(re.findall(r'"([a-z_0-9]+)"\s*:', STAR))
    assert {'plan', 'rooms', 'dims', 'totals', 'area_text', 'type', 'p1', 'p2', 'apt'} <= klyuchi
    net = sorted(k for k in klyuchi if '"%s"' % k not in GEM)
    assert net == [], net


def test_po_russki_bez_angl_strok():
    for t in (OPUS, GEM):
        assert [a for a in ANGL if a in t] == []
    assert any(a in STAR for a in ANGL)                                   # контроль: прежнее 8c английское


def test_sajt_ne_pereklyuchen():
    assert R.VERSIYA != 'labels8d-try' and R.VERSIYA in R.ZADANIYA
