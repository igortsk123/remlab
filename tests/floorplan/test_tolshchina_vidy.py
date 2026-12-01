"""Стоп по виду листа для толщины по пикселям: `etazhi/tolshchina.json → vidy_listov_vyklyucheny` (T-20261201-tolshchina-vkl, ответ 133 п.2, директор router 01.12).
Ключ лежал без читателя («правило без кода»); теперь его читает `try_etazhi.tolshchina_po_pikselyam`. Пустой список = поведение как до правки."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
import test_tolshchina_provodka as TP  # noqa: E402
import tolshchina as TL  # noqa: E402
import try_etazhi as TE  # noqa: E402


def _cfg(vidy):
    c = TL.load_cfg()
    c['vidy_listov_vyklyucheny'] = vidy
    return c


def test_klyuch_v_repo_pust_i_vidy_izvestny():
    """В репозитории список пуст (заполняется ПО МЕРКЕ), все его возможные значения — из VIDY_LISTOV; ключ читается кодом (не мёртвый)."""
    c = TL.load_cfg()
    assert c['vidy_listov_vyklyucheny'] == []
    assert set(c['vidy_listov_vyklyucheny']) <= set(TL.VIDY_LISTOV)
    src = open(os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'try_etazhi.py'), encoding='utf-8').read()
    assert 'vidy_listov_vyklyucheny' in src


def test_pustoj_spisok_zamer_kak_ranshe(tmp_path, monkeypatch):
    """Пустой список → замер идёт, поля пишутся; результат побайтно тот же, что с вызовом без cfg (прежнее поведение)."""
    monkeypatch.setattr(TL, 'vid_lista', lambda bgr, rules=None: 'foto')
    a, b = tmp_path / 'a', tmp_path / 'b'
    a.mkdir(), b.mkdir()
    ctx, col, pc, fp, wp, sw = TP._mk(a, True)
    zh1 = TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw)
    ctx2, col2, pc2, fp2, wp2, sw2 = TP._mk(b, True)
    zh2 = TE.tolshchina_po_pikselyam(ctx2, col2, None, switch=sw2, cfg=_cfg([]))
    assert zh1 and zh2 and zh1['izmereno_ok'] >= 4 and zh1['vid_lista'] == 'foto'
    assert pc.read_bytes() == pc2.read_bytes()


def test_vyklyuchennyj_vid_plan_pobaitno(tmp_path, monkeypatch):
    """Вид листа в списке → шаг молчит: план, привязка, walls.csv, лист побайтно как были, возврат None; строка в журнале."""
    monkeypatch.setattr(TL, 'vid_lista', lambda bgr, rules=None: 'foto')
    ctx, col, pc, fp, wp, sw = TP._mk(tmp_path, True)
    before = [p.read_bytes() for p in (pc, fp, wp, ctx.sheet)]
    msgs = []
    monkeypatch.setattr(TE, 'log', msgs.append)
    assert TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw, cfg=_cfg(['foto'])) is None
    assert [p.read_bytes() for p in (pc, fp, wp, ctx.sheet)] == before
    assert any('выключен' in m for m in msgs), msgs


def test_drugoj_vid_ne_vyklyuchen(tmp_path, monkeypatch):
    """В списке «foto», а лист — «skan» → замер идёт."""
    monkeypatch.setattr(TL, 'vid_lista', lambda bgr, rules=None: 'skan')
    ctx, col, pc, fp, wp, sw = TP._mk(tmp_path, True)
    zh = TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw, cfg=_cfg(['foto']))
    assert zh and zh['izmereno_ok'] >= 4 and zh['vid_lista'] == 'skan'


def test_vid_ne_opredelilsya(tmp_path, monkeypatch):
    """Классификатор упал: список пуст → замер идёт (vid None); список непуст → шаг молчит, план побайтно (осторожно: вид неизвестен)."""
    def padaet(bgr, rules=None):
        raise RuntimeError('нет признаков')
    monkeypatch.setattr(TL, 'vid_lista', padaet)
    a, b = tmp_path / 'a', tmp_path / 'b'
    a.mkdir(), b.mkdir()
    ctx, col, pc, fp, wp, sw = TP._mk(a, True)
    zh = TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw, cfg=_cfg([]))
    assert zh and zh['vid_lista'] is None and zh['izmereno_ok'] >= 4
    ctx, col, pc, fp, wp, sw = TP._mk(b, True)
    before = pc.read_bytes()
    assert TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw, cfg=_cfg(['foto'])) is None
    assert pc.read_bytes() == before


def test_neizvestnyj_vid_v_spiske_pishet_v_zhurnal(tmp_path, monkeypatch):
    """Опечатка в списке («foto_») не тихо ничего не делает: строка в журнале, остальные виды работают."""
    monkeypatch.setattr(TL, 'vid_lista', lambda bgr, rules=None: 'skan')
    ctx, col, pc, fp, wp, sw = TP._mk(tmp_path, True)
    msgs = []
    monkeypatch.setattr(TE, 'log', msgs.append)
    zh = TE.tolshchina_po_pikselyam(ctx, col, None, switch=sw, cfg=_cfg(['foto_']))
    assert any('неизвестный вид' in m for m in msgs), msgs
    assert zh is None or zh['vid_lista'] == 'skan'


def test_vid_lista_realnyj_klassifikator_vozvrashchaet_izvestnyj_vid():
    """Настоящий `kachestvo_lista` на синтетическом листе — один из четырёх видов (не падает)."""
    import numpy as np
    img = np.full((600, 800, 3), 245, dtype=np.uint8)
    img[100:110, 100:700] = 20
    assert TL.vid_lista(img) in TL.VIDY_LISTOV
