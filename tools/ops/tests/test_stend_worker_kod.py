"""Z101 · воркер /try стенда ставится из `git archive` (рецепт `infra/test-env/stend-worker-povtor-sudo.md`, п. 2) — в выкладке должны быть ВСЕ папки репо,
на которые ссылается код воркера, иначе сборка 3D падает на `FileNotFoundError`, а задание закрывается «готово без тура» (24.12: нет `services/planner-solver/rules`,
`public/vendor/planwalk`, `data/flat3d`, `lib/*/dorabotka.json`; экран «Не получилось собрать тур», видно только в журнале воркера).
Без сети и docker: `python -m pytest tools/ops/tests/test_stend_worker_kod.py -q -p no:cacheprovider`."""
import re
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
KOREN = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(OPS))
import stend_worker_skan as S  # noqa: E402

RECEPT = KOREN / "infra" / "test-env" / "stend-worker-povtor-sudo.md"
# найдено сканером, но воркеру стенда НЕ ставится — с причиной (пустая причина — тест красный)
ISKLYUCHENIYA = {
    ".env": "необязательный файл ключей проекта (`rug_kids.py`): секреты на стенд не кладём, без него код идёт по умолчанию",
}


def arhiv_recepta() -> list[str]:
    """Пути из строки `git -C … archive <APP_VERSION> <пути> | sudo tar …` (п. 2 рецепта)."""
    m = re.findall(r"archive <APP_VERSION>\s+([^|`]+?)\s*\|", RECEPT.read_text(encoding="utf-8"))
    assert len(m) == 1, "в рецепте должна быть ровно одна строка `git archive <APP_VERSION> <пути> | sudo tar` (п. 2)"
    return m[0].split()


def test_recept_pokryvaet_papki_kotorye_chitaet_kod_vorkera():
    arh = arhiv_recepta()
    nashli = S.ssylki(S.zamykanie())
    net = {p: sorted(k)[:2] for p, k in nashli.items() if not S.pokryto(p, arh) and p not in ISKLYUCHENIYA}
    assert not net, (
        "код воркера читает пути, которых нет в `git archive` рецепта (сборка 3D упадёт на FileNotFoundError): " + "; ".join(f"{p} ← {', '.join(k)}" for p, k in sorted(net.items()))
        + ". Добавить в строку `git archive` п. 2 рецепта `infra/test-env/stend-worker-povtor-sudo.md` (или, если воркеру не нужно, — в ISKLYUCHENIYA с причиной)"
    )


def test_recept_derzhit_tri_papki_tools():
    arh = arhiv_recepta()
    for p in S.V_VYKLADKE:
        assert p in arh, p


def test_skaner_vidit_to_chto_upalo_24_12():
    """Сканер не ослеп: пути, на которых упали задания YLaQga… и RYf861…, он находит в настоящем коде."""
    nashli = S.ssylki(S.zamykanie())
    assert any(p.startswith("services/planner-solver/rules") for p in nashli), sorted(nashli)
    assert "public/vendor/planwalk/planwalk.html" in nashli, sorted(nashli)
    assert "lib/trial/dorabotka.json" in nashli and "data/flat3d/wall-art.json" in nashli, sorted(nashli)


def test_isklyucheniya_s_prichinoj_i_ne_ustareli():
    nashli = S.ssylki(S.zamykanie())
    for p, prichina in ISKLYUCHENIYA.items():
        assert prichina.strip(), p
        assert p in nashli, f"{p}: код на него больше не ссылается — убрать из ISKLYUCHENIYA"


@pytest.mark.parametrize("vyrazhenie", [
    "Path(__file__).resolve().parents[2] / 'novaya' / 'x.json'",
    "HERE.parent.parent / 'novaya' / 'x.json'",
    "os.path.join(HERE, '..', '..', 'novaya', 'x.json')",
])
def test_skaner_lovit_novuyu_papku_vo_vsekh_zapisyakh(tmp_path, vyrazhenie):
    (tmp_path / "tools" / "floorplan").mkdir(parents=True)
    (tmp_path / "tools" / "floorplan" / "worker.py").write_text(f"HERE = 1\nX = {vyrazhenie}\n", encoding="utf-8")
    nashli = S.ssylki(S.zamykanie(tmp_path), tmp_path)
    assert list(nashli) == ["novaya/x.json"], nashli
    assert not S.pokryto("novaya/x.json", ["tools/floorplan"]) and S.pokryto("novaya/x.json", ["novaya"]) and S.pokryto("novaya/x.json", ["novaya/x.json"])


def test_skaner_ne_ruglyatsya_na_svoi_papki_i_chuzhuyu_glubinu(tmp_path):
    (tmp_path / "tools" / "floorplan").mkdir(parents=True)
    (tmp_path / "tools" / "floorplan" / "worker.py").write_text(
        "HERE = 1\nA = HERE / 'rules' / 'a.json'\nB = HERE.parent / 'scout' / 'rules' / 'b.json'\nC = Path(__file__).resolve().parents[1] / 'scout' / 'rules' / 'c.json'\n"
        "D = HERE.parent.parent / 'tools' / 'ops' / 'heavy-slot.sh'\n", encoding="utf-8")
    assert S.ssylki(S.zamykanie(tmp_path), tmp_path) == {}, "пути внутри tools/{floorplan,scout,ops} и «не до корня» — не в счёт"
