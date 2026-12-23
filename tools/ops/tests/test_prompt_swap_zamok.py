"""С9 (приёмка Z101 Г2, r5 круг 2): `prompt_swap --zapis` с заменой снимка /try без `--podpis` стопорится только при включённом замке
(папка замка или потраченная подпись `<указатель>.nonce` — `zhivoy_set.zamok_vklyuchen`); без замка — переходный режим, решает zhivoy_set."""
import sys
import types
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))
import prompt_swap as S  # noqa: E402
import zhivoy_set as ZS  # noqa: E402


@pytest.fixture
def mir(tmp_path):
    pointer = tmp_path / "voronka" / "ZHIVOY"
    pointer.parent.mkdir()
    pointer.write_text("snap\n")
    return tmp_path / "etc-remlab-zhivoy", str(pointer)


def A(zamok, zapis=True, podpis=None):
    return types.SimpleNamespace(zapis=zapis, podpis=podpis, zamok=str(zamok))


def test_bez_zamka_perehodnyj_rezhim_propuskaet(mir):
    zamok, pointer = mir
    assert S.nuzhna_podpis(["PROMPT.md"], A(zamok), pointer) is False


def test_papka_zamka_stop(mir):
    zamok, pointer = mir
    zamok.mkdir()
    assert S.nuzhna_podpis(["PROMPT.md"], A(zamok), pointer) is True


def test_potrachennaya_podpis_stop_dazhe_bez_papki(mir):
    zamok, pointer = mir
    Path(ZS.nonce_fajl(pointer)).write_text("x")
    assert S.nuzhna_podpis(["PROMPT.md"], A(zamok), pointer) is True


def test_visyachaya_ssylka_vmesto_papki_zamka_stop(mir):
    zamok, pointer = mir
    zamok.symlink_to(zamok.parent / "netu")
    assert S.nuzhna_podpis(["PROMPT.md"], A(zamok), pointer) is True


@pytest.mark.parametrize("nashi,zapis,podpis", [([], True, None), (["PROMPT.md"], False, None), (["PROMPT.md"], True, "/x/reshenie.json")])
def test_zamok_vklyuchen_no_stop_ne_nuzhen(mir, nashi, zapis, podpis):
    """снимок не меняется / сухой прогон / подпись есть — СТОПа нет и при замке (проверит zhivoy_set)"""
    zamok, pointer = mir
    zamok.mkdir()
    assert S.nuzhna_podpis(nashi, A(zamok, zapis, podpis), pointer) is False


def test_zamok_po_umolchaniyu_kak_u_zhivoy_set():
    assert S.zamok_iz(types.SimpleNamespace()) == ZS.ZAMOK
    assert S.zamok_iz(types.SimpleNamespace(zamok=None)) == ZS.ZAMOK


def test_zhivoy_set_poluchaet_tot_zhe_zamok_i_stop_do_zapisi():
    ps = (OPS / "prompt_swap.py").read_text(encoding="utf-8")
    assert "cmd += ['--zamok', zamok_iz(a)]" in ps
    assert ps.index("if nuzhna_podpis(nashi, a, pointer):") < ps.index("git(koren, 'add', '--', *sorted(P['fajly']))")
    assert "if nashi and a.zapis and not getattr(a, 'podpis', None):" not in ps   # прежний безусловный СТОП ушёл


def test_cli_zamok_razbiraetsya(monkeypatch):
    vid = {}
    monkeypatch.setattr(S, "zamena", lambda a: vid.setdefault("z", a.zamok) and 0)
    S.main(["--opus", "x.md", "--zamok", "/tmp/zz"])
    assert vid["z"] == "/tmp/zz"
