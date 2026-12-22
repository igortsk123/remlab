"""Z87 (22.12) — первый проход тура (`Conveyor.walls_only` → `fon_mebel`, версия `v2-fon`) просит заказ фото комнат (`Worker.tour_foto`): раньше его звал только `EtazhiEdit`
(«Подтвердить»), и туры с мебелью после фона оставались без фото. Условия заказа (человек / машина / не знаем) проверяет `tour_foto` — здесь сквозь воркер до `zakaz_kadrov`."""
import json
import sys
from pathlib import Path

from test_fon_try import _cv, JID  # noqa: F401
from test_worker import mk, prod  # noqa: F401 — фикстуры поддельного прода
import worker as wk


def _tour_podmena(monkeypatch):
    """Поддельный `render_tour`: машину и сеть не трогаем."""
    class RT:
        @staticmethod
        def begin(jid, py, log=print):
            pass

        @staticmethod
        def publish(jid, data, tag, log=print):
            return True
    monkeypatch.setattr(wk.Worker, '_tour_mod', lambda self: RT)


def test_fon_zovet_tour_foto_posle_versii_s_mebelyu(prod, mk, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(wk.Worker, 'tour_foto', lambda self, jid, data, tag: seen.append((jid, tag, bool(json.loads(data).get('opus')))) or 0)
    w, cv, plan = _cv(prod, mk, tmp_path)
    assert cv.walls_only(plan) == 'result'
    assert seen == [(JID, 'v2-fon', True)]                    # один раз и с версией, где мебель; «стены» (v1) заказа не просят


def test_fon_ne_zovet_tour_foto_esli_versiya_s_mebelyu_ne_prinyata(prod, mk, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(wk.Worker, 'tour_foto', lambda self, jid, data, tag: seen.append(tag) or 0)
    w, cv, plan = _cv(prod, mk, tmp_path)
    real = w.post_json
    calls = []

    def post(path, body, tries=5):
        calls.append(path)
        return (422, {'ok': False, 'error': 'ready_without_items'}) if len(calls) == 2 else real(path, body, tries)
    w.post_json = post
    assert cv.walls_only(plan) == 'result' and seen == []


def test_fon_sboj_tour_foto_zadanie_ne_valit(prod, mk, tmp_path, monkeypatch):
    def boom(self, jid, data, tag):
        raise RuntimeError('x')
    monkeypatch.setattr(wk.Worker, 'tour_foto', boom)
    w, cv, plan = _cv(prod, mk, tmp_path)
    assert cv.walls_only(plan) == 'result' and cv.last is not None and cv.last['opus']


def test_fon_chelovek_zakaz_mashina_i_neizvestno_net(prod, mk, tmp_path, monkeypatch):
    """Сквозь настоящий `tour_foto`: человек (byMachine=false) → заказ кадров ушёл; наша машина (true) и «не знаем» (нет записи) → заказа нет, машину не греем."""
    _tour_podmena(monkeypatch)
    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    ef = str(Path(wk.__file__).resolve().parent / 'etazhi')
    if ef not in sys.path:
        sys.path.append(ef)
    import render_foto
    seen = []
    monkeypatch.setattr(render_foto, 'zakaz_kadrov', lambda jid, data, rt, py, r=None, log=print: seen.append((jid, bool(data.get('opus')))) or 1)
    out = {}
    for kto in (False, True, None):
        seen.clear()
        d = tmp_path / str(kto)
        d.mkdir()
        w, cv, plan = _cv(prod, mk, d)
        if kto is not None:
            w.postavil[JID] = kto
        assert cv.walls_only(plan) == 'result'
        out[kto] = list(seen)
    assert out[False] == [(JID, True)] and out[True] == [] and out[None] == []
