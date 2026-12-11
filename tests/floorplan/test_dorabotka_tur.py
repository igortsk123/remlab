"""«Доработать» на странице сотни: тур версии листа (T-20261211-dorabotka). Без сети, нейросети и Blender: сборка и камеры — подмены."""
import json
import sys
import urllib.error
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
sys.path.insert(0, str(TOOLS))
import dorabotka_tur as DT  # noqa: E402
import dorabotka_worker as W  # noqa: E402


def papka_versii(tmp_path, imya='plan.json', result=True):
    wd = tmp_path / 'wd'
    opus = wd / 'etazhi' / 'run' / 'try-x1' / 'opus'
    opus.mkdir(parents=True, exist_ok=True)
    (opus / imya).write_text(json.dumps({'levels': [], 'src': imya}), encoding='utf-8')
    if result:
        (wd / 'result.json').write_text(json.dumps({'panels': [{'id': 'p0'}]}), encoding='utf-8')
    return wd


def test_plan_i_result_berut_plan_clean_pervym(tmp_path):
    wd = papka_versii(tmp_path)
    assert DT.plan_i_result(wd)[0]['src'] == 'plan.json'
    (wd / 'etazhi' / 'run' / 'try-x1' / 'opus' / 'plan-clean.json').write_text('{"levels": [], "src": "clean"}', encoding='utf-8')
    plan, result = DT.plan_i_result(wd)
    assert plan['src'] == 'clean' and result == {'panels': [{'id': 'p0'}]}


def test_plan_i_result_net_fajlov_netura(tmp_path):
    with pytest.raises(DT.NetTura):
        DT.plan_i_result(papka_versii(tmp_path, result=False))
    with pytest.raises(DT.NetTura):
        DT.plan_i_result(tmp_path / 'pusto')


def test_kartinki_stranicy_tri_sluchaya():
    f = DT.kartinki_stranicy({'a.jpg'}, lambda p: p == 'img/b.jpg')
    tur = {'x': [{'sku': {'img': 'img/a.jpg', 'name': 'img/a.jpg его'}}, {'img': 'img/b.jpg'}, {'img': 'img/net.jpg'}, 5, None]}
    assert f(tur) == {'x': [{'sku': {'img': '../dimg/a.jpg', 'name': 'img/a.jpg его'}}, {'img': 'img/b.jpg'}, {'img': ''}, 5, None]}


def test_foto_iz_tur_i_dobavit_foto(tmp_path):
    papka = tmp_path / 'd'
    papka.mkdir()
    (papka / 'a.json').write_text(json.dumps({'variants': [{'items': [
        {'sku': {'pid': 'p1', 'img': '../dimg/x.jpg', 'swatch': '#111111'}},
        {'sku': {'pid': 'p2', 'img': 'img/demo.jpg'}},           # плитка /demo — не из докачанных, не берём
        {'sku': {'pid': 'p3'}}]}]}), encoding='utf-8')
    (papka / 'bad.json').write_text('{не json', encoding='utf-8')
    foto = DT.foto_iz_tur(str(papka))
    assert foto == {'p1': {'img': '../dimg/x.jpg', 'swatch': '#111111'}}
    tur = {'a': [{'sku': {'pid': 'p1'}}, {'sku': {'pid': 'p1', 'img': 'svoj.jpg'}}, {'sku': {'pid': 'p9'}}]}
    assert DT.dobavit_foto(tur, foto) == {'a': [{'sku': {'pid': 'p1', 'img': '../dimg/x.jpg', 'swatch': '#111111'}},
                                                {'sku': {'pid': 'p1', 'img': 'svoj.jpg'}}, {'sku': {'pid': 'p9'}}]}
    assert DT.foto_iz_tur(None) == {} and DT.foto_iz_tur(str(tmp_path / 'net')) == {}


def test_na_demo_po_seti_404_net_set_net_ostalnoe_est():
    zvali = []

    def vyzov(req, timeout):
        zvali.append(req.full_url)
        if req.full_url.endswith('net.jpg'):
            raise urllib.error.HTTPError(req.full_url, 404, 'x', None, None)
        if req.full_url.endswith('set.jpg'):
            raise urllib.error.URLError('нет сети')
        return None
    est = DT.na_demo_po_seti(vyzov)
    assert [est('img/a.jpg'), est('img/net.jpg'), est('img/set.jpg'), est('img/a.jpg')] == [True, False, False, True]
    assert len(zvali) == 3                                       # повтор — из памяти


def sborka(tmp_path, **kw):
    """sobrat_tur с подменой сборки и сохранения камер."""
    def build(imya, result, plan, katalog, ctx):
        assert imya == 't41-e001' and result == {'panels': [{'id': 'p0'}]} and katalog == 'KAT' and ctx == 'CTX'
        return {'raw': True}, {}

    def save(data, out):
        Path(out).write_text(json.dumps(kw.pop('tur', {'variants': [{'id': 1}], 'trial': {'a': 1}, 'img': 'img/q.jpg'})), encoding='utf-8')
    return DT.sobrat_tur(papka_versii(tmp_path), 'e001', 'KAT', 'CTX', lambda t: dict(t, img='../dimg/q.jpg'), build=kw.get('build', build), save=save,
                         **{k: v for k, v in kw.items() if k in ('max_bytes',)})


def test_sobrat_tur_formata_stranicy(tmp_path):
    t = sborka(tmp_path)
    assert t['variants'] == [{'id': 1}] and t['trial'] == {'a': 1} and t['img'] == '../dimg/q.jpg'


def test_sobrat_tur_potolok_razmera_i_plohoj_format(tmp_path):
    with pytest.raises(DT.NetTura, match='больше'):
        sborka(tmp_path, max_bytes=10)
    with pytest.raises(DT.NetTura, match='variants'):
        sborka(tmp_path, tur={'variants': 'не список'})


def test_sobrat_tur_lyuboj_sboj_sborki_netura(tmp_path):
    def lomaetsya(*a):
        raise KeyError('нет камеры')
    with pytest.raises(DT.NetTura, match='KeyError'):
        sborka(tmp_path, build=lomaetsya)


# ── воркер ──────────────────────────────────────────────────────────────────────────────────────────

Z = {'stranica': 'str', 'list': 'e001', 'id': 'i'}


def test_tur_versii_bez_nastrojki_none_i_podmena_zovetsya(monkeypatch, tmp_path):
    zvali = []
    assert W.tur_versii(Z, {}, tmp_path, lambda *a, **k: zvali.append(a)) is None and not zvali
    monkeypatch.setattr(W, '_TUR_SREDA', {'str': ('KAT', 'CTX', 'KART')})
    R = {'tur': {'str': {'katalog': 'x', 'kamery_s': 77}}, 'tur_max_bytes': 123}

    def sdelat_tur(wd, list_, kat, ctx, kart, maks, kamery_s=None):
        zvali.append((wd, list_, kat, ctx, kart, maks, kamery_s))
        return {'tur': 1}
    assert W.tur_versii(Z, R, tmp_path, sdelat_tur) == {'tur': 1}
    assert zvali == [(tmp_path, 'e001', 'KAT', 'CTX', 'KART', 123, 77)]


def test_tur_versii_netura_dayot_none_a_ne_padenie(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(W, '_TUR_SREDA', {'str': (1, 2, 3)})

    def ne_vyshlo(*a, **k):
        raise DT.NetTura('камеры не взяли')
    assert W.tur_versii(Z, {'tur': {'str': {'katalog': 'x'}}}, tmp_path, ne_vyshlo) is None
    assert 'камеры не взяли' in capsys.readouterr().out                 # причина — в журнал воркера


def test_tur_versii_net_kataloga_none(monkeypatch, tmp_path):
    monkeypatch.setattr(W, '_TUR_SREDA', {})
    assert W.tur_versii(Z, {'tur': {'str': {'katalog': str(tmp_path / 'net.json')}}}, tmp_path) is None
