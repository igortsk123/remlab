"""Совет 318: платная партия только с main; потолок и ворота — из rules/konvejery-75.json; к3/к4 красят только по частям; 5 МБ — одно число."""
import json
import os
import re
import subprocess

import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R
from tools.scout.konveyer import schet as SCH
from tools.scout.konveyer import shag_cvet as SC
from tools.scout.konveyer import shag_upak as SU
from tools.scout.konveyer import stranica as S

KOREN = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))


def _git(repo, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *a], check=True, capture_output=True, env=env)


def _pisat(repo, put, tekst):
    p = repo / put
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(tekst, encoding='utf-8')


def test_ne_s_main(tmp_path, monkeypatch):
    for k in [k for k in os.environ if k.startswith('GIT_')]:
        monkeypatch.delenv(k)
    _git(tmp_path, 'init', '-q')
    for f in ('tools/scout/x.py', 'tools/scout/rules/dev-disk.json', 'zametki.md'):
        _pisat(tmp_path, f, '1')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'a')
    assert 'origin/main' in K.ne_s_main(str(tmp_path)), 'origin/main нет — отказ'
    _git(tmp_path, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    assert K.ne_s_main(str(tmp_path)) == ''
    _pisat(tmp_path, 'zametki.md', '2')
    _pisat(tmp_path, 'tools/scout/rules/dev-disk.json', '2')
    assert K.ne_s_main(str(tmp_path)) == '', 'заметки и замер диска — не код'
    _pisat(tmp_path, 'tools/scout/y.py', '1')
    assert 'tools/scout/y.py' in K.ne_s_main(str(tmp_path))
    _git(tmp_path, 'add', 'tools/scout/y.py')
    _git(tmp_path, 'commit', '-qm', 'b')
    assert 'origin/main' in K.ne_s_main(str(tmp_path)), 'коммит, которого нет в main'


BOEVYE_PRAVILA = os.path.join(os.path.dirname(R.__file__), '..', 'rules', 'konvejery-75.json')


def _zapusk(tmp_path, monkeypatch, n, *klyuchi, net='', dop=None, shagi='shagi.json', s=0, potolok=3.0):   # боевой потолок отключён (TG 6234) — механизм проверяем с числом
    sp, df = tmp_path / 'spisok.txt', tmp_path / 'dop.json'
    sp.write_text(''.join(f'112923:{10000000000000000000 + i}\n' for i in range(s, s + n)), encoding='utf-8')
    df.write_text(json.dumps({'glaz': False, **(dop or {})}), encoding='utf-8')
    vidno = []
    with open(BOEVYE_PRAVILA, encoding='utf-8') as f:
        pr = json.load(f)
    pr['schet_deneg'] = str(tmp_path / 'schet')                        # общий счёт — во временной папке, не в боевой
    for x in pr['konvejery']:
        x['potolok_dollary'] = potolok
    (tmp_path / 'pravila.json').write_text(json.dumps(pr), encoding='utf-8')
    monkeypatch.setattr(R, 'PRAVILA_PARTII', str(tmp_path / 'pravila.json'))
    if not os.path.exists(tmp_path / 'stranica.json'):                    # папки страницы конвейера — тоже не боевые
        (tmp_path / 'stranica.json').write_text(json.dumps({'konvejery': []}), encoding='utf-8')
    monkeypatch.setattr(SCH, 'NASTROJKA_STRANICY', str(tmp_path / 'stranica.json'))
    monkeypatch.setattr(R, '_prichina_ne_main', lambda: net)
    monkeypatch.setattr(R, '_papki_konvejera', SCH.papki_konvejera)
    monkeypatch.setattr(R, '_vypolnit', lambda nomera, k, *a: vidno.append(k) or {'tovarov': n, 'itogi': {}, 'potracheno': 0.0})
    rc = R.main(['--spisok', str(sp), '--papka', str(tmp_path / 'p'), '--dop', str(df), '--shagi', os.path.join(os.path.dirname(R.__file__), shagi), *klyuchi])
    return rc, vidno[0] if vidno else None


def test_platnyj_progon_ne_s_main_otkaz(tmp_path, monkeypatch, capsys):
    rc, k = _zapusk(tmp_path, monkeypatch, 10, net='HEAD не в origin/main')
    assert rc == 5 and k is None and 'только с main' in capsys.readouterr().err
    rc, k = _zapusk(tmp_path, monkeypatch, 9, net='HEAD не в origin/main')     # проба из ветки можна (P-061), с пометкой
    assert rc == 0 and k.dop['proba_ne_s_main'] == 'HEAD не в origin/main' and 'проба не из main' in capsys.readouterr().out
    assert _zapusk(tmp_path, monkeypatch, 10, '--suho', net='x')[0] == 0
    assert _zapusk(tmp_path, monkeypatch, 10, '--potolok', '0', net='x')[0] == 0


def test_potolok_iz_pravil_i_vorota_partii(tmp_path, monkeypatch):
    for f in ('shagi.json', 'shagi-k2.json', 'shagi-k3.json', 'shagi-k4.json'):
        assert _zapusk(tmp_path, monkeypatch, 1, shagi=f)[1].potolok == 3.0, f
    assert _zapusk(tmp_path, monkeypatch, 1, '--potolok', '14')[1].potolok == 3.0
    assert _zapusk(tmp_path, monkeypatch, 1, '--potolok', '0.5')[1].potolok == 0.5
    assert 'vorota' not in _zapusk(tmp_path, monkeypatch, 9)[1].dop
    assert _zapusk(tmp_path, monkeypatch, 10)[1].dop['vorota'] is True
    assert _zapusk(tmp_path, monkeypatch, 10, dop={'vorota': False})[1].dop['vorota'] is False
    assert 'vorota' not in _zapusk(tmp_path, monkeypatch, 10, '--suho')[1].dop


def test_melkie_progony_iz_vetki_schitayutsya_partiej(tmp_path, monkeypatch, capsys):
    """Починка № 2: 10 прогонов по одному товару из ветки — на десятом отказ; повтор того же товара счёт не растит; прямой вызов `vypolnit` — тоже."""
    for i in range(9):
        assert _zapusk(tmp_path, monkeypatch, 1, net='ветка', s=i)[0] == 0, i
    assert _zapusk(tmp_path, monkeypatch, 1, net='ветка', s=0)[0] == 0, 'тот же товар — не новый'
    rc, k = _zapusk(tmp_path, monkeypatch, 1, net='ветка', s=9)
    assert rc == 5 and k is None and 'только с main' in capsys.readouterr().err
    kt = K.Kontekst(papka_progona=str(tmp_path / 'pryamo'), potolok=1.0)
    with pytest.raises(R.PT.NeSMain):
        R.vypolnit(['112923:10000000000000000099'], kt, R.zagruzit_konfig(), log=lambda s: None)
    assert _zapusk(tmp_path, monkeypatch, 1, s=9)[0] == 0, 'из main — идёт'


@pytest.mark.parametrize('ploshchadka, potracheno_salad, potracheno_clore, zhdem', [
    ('clore', 0.0, 50.0, ['gen', 'chasti']),                             # траты Clore потолок Salad не съедают — части на Salad идут
    ('clore', 50.0, 0.0, ['gen']),                                       # потолок выбран Salad: заказ Clore идёт, Salad-шаг — отказ
    ('salad', 50.0, 0.0, []),
])
def test_potolok_konvejera_tolko_salad(tmp_path, monkeypatch, capsys, ploshchadka, potracheno_salad, potracheno_clore, zhdem):
    """Директор 13.12: деньги Clore и Salad раздельно; потолок конвейера — только с Salad; обе суммы в строке «деньги конвейера» и в rashod.tsv."""
    from tools.scout.konveyer import shag_gen as G
    with open(BOEVYE_PRAVILA, encoding='utf-8') as f:
        pr = dict(json.load(f), schet_deneg=str(tmp_path / 'schet'))
    for x in pr['konvejery']:
        x['potolok_dollary'] = 3.0                                     # механизм потолка проверяем с числом (боевой отключён, TG 6234)
    (tmp_path / 'pravila.json').write_text(json.dumps(pr), encoding='utf-8')
    (tmp_path / 'stranica.json').write_text(json.dumps({'konvejery': []}), encoding='utf-8')
    monkeypatch.setattr(R, 'PRAVILA_PARTII', str(tmp_path / 'pravila.json'))
    monkeypatch.setattr(SCH, 'NASTROJKA_STRANICY', str(tmp_path / 'stranica.json'))
    monkeypatch.setattr(R, '_papki_konvejera', SCH.papki_konvejera)
    monkeypatch.setattr(R.PT, 'RASHOD_CLORE', str(tmp_path / 'rashod.tsv'))
    _trata(tmp_path / 'drugaya', potracheno_salad + potracheno_clore)
    if potracheno_clore:
        for d in (tmp_path / 'drugaya').iterdir():
            pas = d / 'pasport.json'
            pas.write_text(json.dumps(dict(json.loads(pas.read_text(encoding='utf-8')), dollary_clore=potracheno_clore)), encoding='utf-8')
    with SCH.dolya(str(tmp_path / 'schet'), 'k3', str(tmp_path / 'drugaya'), 3.0, 3.0, R.potracheno_v_papke, clore=R.potracheno_clore_v_papke):
        pass
    vyzovy = []

    def shag(imya, vyhod, clore):
        def f(t, k):
            vyzovy.append(imya)
            if imya == 'gen' and ploshchadka == 'clore':
                assert G.potolok_clore(0.0, k.ostatok(), k.clore_platno) > 0, 'заказ Clore с деньгами и при пустом потолке'
            put = t.novyj_put(vyhod)
            os.makedirs(os.path.dirname(put), exist_ok=True)
            with open(put, 'w', encoding='utf-8') as fh:
                fh.write(imya)
            return K.Rezultat('proshla', vyhod={vyhod: put}, dollary=1.0, dollary_clore=1.0 if clore else 0.0)
        return f
    cfg = {'konvejer': 'shagi-k3', 'poryadok': ['gen', 'chasti'], 'obyazatelnye': ['gen', 'chasti'],
           'shagi': {i: {'modul': 'x.' + i, 'vhod': v, 'popytka': [], 'mashina': True, 'ocenka_dollary': 0.05, 'versiya': '1'} for i, v in
                     (('gen', []), ('chasti', ['glb_syroy']))}}
    kt = K.Kontekst(papka_progona=str(tmp_path / 'progon'), versiya_koda='t', potolok=3.0, dop={'ploshchadka': ploshchadka, 'glaz': False})
    svodka = R.vypolnit(['112923:10000000000000000001'], kt, cfg,
                        {'gen': (shag('gen', 'glb_syroy', ploshchadka == 'clore'), '1'), 'chasti': (shag('chasti', 'glb_shvy', False), '1')}, log=print)
    out = capsys.readouterr().out
    assert vyzovy == zhdem, (vyzovy, out)
    assert f'потрачено в других папках {potracheno_salad:.2f}' in out and f'Clore мимо потолка: в других папках {potracheno_clore:.2f}' in out
    gen_clore = 1.0 if 'gen' in zhdem and ploshchadka == 'clore' else 0.0
    assert svodka['potracheno_clore'] == gen_clore and svodka['potracheno'] == len(zhdem) * 1.0
    assert kt.potracheno == len(zhdem) - gen_clore, 'с потолком сравнивается только Salad'
    assert R.potracheno_clore_v_papke(kt.papka_progona) == gen_clore and R.potracheno_v_papke(kt.papka_progona) == len(zhdem) - gen_clore
    rashod = (tmp_path / 'rashod.tsv')
    if gen_clore:
        assert f'Salad {len(zhdem) - 1:.2f} долл., Clore 1.00 долл.' in rashod.read_text(encoding='utf-8')
    else:
        assert not rashod.exists()


def test_ne_main_schitaetsya_po_vsem_kopiyam(tmp_path):
    a, b, c = tmp_path / 'wt-a', tmp_path / 'wt-b', tmp_path / 'wt-c'
    for d in (a, b, c):
        d.mkdir()

    def progon(kopiya, s, n):
        kt = K.Kontekst(papka_progona=str(tmp_path / f'p{s}-{kopiya.name}'), potolok=1.0)
        with R.PT.vorota_i_dengi([f'1:{i}' for i in range(s, s + n)], kt, 'k1', 3.0, 10, str(tmp_path / 'schet'), str(kopiya), 'ветка', R.potracheno_v_papke, (),
                                 lambda x: None):
            pass

    progon(a, 0, 5)
    progon(b, 0, 5)                                                      # те же товары из другой копии — не новые
    progon(b, 5, 4)
    with pytest.raises(R.PT.NeSMain):
        progon(c, 9, 1)
    b.rmdir()                                                            # копию убрали — её пробы не держат
    progon(c, 9, 1)


def test_vorota_posle_desyati_tovarov_melkimi_progonami(tmp_path, monkeypatch):
    """Из main по одному: на десятом товаре нужны ворота; «годна» обнуляет счёт."""
    for i in range(9):
        assert 'vorota' not in _zapusk(tmp_path, monkeypatch, 1, s=i)[1].dop, i
    assert _zapusk(tmp_path, monkeypatch, 1, s=9)[1].dop['vorota'] is True
    (tmp_path / 'p').mkdir(exist_ok=True)
    (tmp_path / 'p' / 'vorota-otvet.txt').write_text('годна\n', encoding='utf-8')
    assert _zapusk(tmp_path, monkeypatch, 1, s=10)[1].dop['vorota'] is True, 'счёт ещё полон — ворота (пройдены по ответу)'
    assert 'vorota' not in _zapusk(tmp_path, monkeypatch, 1, s=11)[1].dop


def test_tarif_vyshe_low_otkaz(tmp_path, monkeypatch, capsys):
    """Починка № 3 (TG 5947): любая ступень выше low — отказ, и всухую тоже."""
    for dop in ({'gen_tier': 'medium'}, {'k3_tier_formy': 'high'}, {'k3_tier_kraski': 'batch'}):
        rc, k = _zapusk(tmp_path, monkeypatch, 1, '--suho', dop=dop)
        assert rc == 2 and k is None and 'только low' in capsys.readouterr().err, dop
    assert _zapusk(tmp_path, monkeypatch, 1, '--suho', dop={'gen_tier': 'low', 'k3_tier_formy': None})[0] == 0


def test_cvet_tolko_po_chastyam_u_k3_k4(tmp_path):
    for f, zhdem in (('shagi.json', None), ('shagi-k2.json', None), ('shagi-k3.json', True), ('shagi-k4.json', True)):
        cfg = R.zagruzit_konfig(os.path.join(os.path.dirname(R.__file__), f))
        assert (cfg.get('dop') or {}).get('cvet_tolko_po_chastyam') is zhdem, f
        kontekst = K.Kontekst(papka_progona=str(tmp_path / f), suho=True)
        R.vypolnit([], kontekst, cfg, log=lambda s: None)
        assert kontekst.dop.get('cvet_tolko_po_chastyam') is zhdem, f
    for f in ('forma.glb', 'foto.png'):
        (tmp_path / f).write_bytes(b'x')
    tovar = K.Tovar('112923:10000000000000000001', str(tmp_path), fayly={'glb_forma': str(tmp_path / 'forma.glb'), 'rgba': str(tmp_path / 'foto.png')})
    s_klyuchom = K.Kontekst(papka_progona=str(tmp_path), dop={'cvet_tolko_po_chastyam': True})
    r = SC.run(tovar, s_klyuchom)
    assert r.status == K.ne_provereno('x').status and 'нет меток частей' in r.prichina and not r.vyhod
    assert SC.dop_vhod(tovar, s_klyuchom) and SC.dop_vhod(tovar, K.Kontekst(papka_progona=str(tmp_path))) is None, 'старый цвет без частей пересчитывается'


def test_pyat_mb_odno_chislo():
    with open(os.path.join(KOREN, 'tools', 'assets', 'glb_slim.py'), encoding='utf-8') as f:
        slim = int(re.search(r'^LIM = ([0-9_]+)$', f.read(), re.M).group(1))
    assert slim == S.LIM == SU.LIMIT_BYTES == 5_000_000


def _trata(papka, dollary):
    (papka / 'tovar').mkdir(parents=True, exist_ok=True)
    (papka / 'tovar' / 'pasport.json').write_text(json.dumps({'dollary_vsego': dollary}), encoding='utf-8')


def test_potolok_na_konvejer_po_vsem_papkam(tmp_path):
    schet, a, b, c = str(tmp_path / 'schet'), tmp_path / 'g1', tmp_path / 'g2', tmp_path / 'g3'
    dolya = lambda papka, potolok, konvejer='k2': SCH.dolya(schet, konvejer, str(papka), 3.0, potolok, R.potracheno_v_papke)  # noqa: E731
    with dolya(a, 1.0) as (pa, _):
        with dolya(b, 3.0) as (pb, stroka):
            assert (pa, pb) == (1.0, 2.0) and 'занято идущими 1.00' in stroka, 'идущий прогон держит свой потолок'
            with dolya(c, 3.0) as (pc, _):
                assert pc == 0.0
            with dolya(c, 3.0, 'k3') as (p3, _):
                assert p3 == 3.0, 'у каждого конвейера свой счёт'
            with pytest.raises(SCH.Zanyato):
                with dolya(a, 1.0):
                    pass
        _trata(a, 0.4)
    with dolya(c, 3.0) as (pc, _):
        assert pc == 2.6, 'после конца прогона занято только потраченное'
    with dolya(a, 3.0) as (pa, _):
        assert pa == 3.0, 'свои прежние траты входят в потолок своей папки'
    (a / 'tovar' / 'pasport.json').write_text('{}', encoding='utf-8')
    with dolya(c, 3.0) as (pc, _):
        assert pc == 2.6, 'папку убрали — запомненные траты остаются в счёте'


def test_partiya_beryot_potolok_iz_obshchego_scheta(tmp_path, monkeypatch, capsys):
    _trata(tmp_path / 'drugaya', 2.5)
    with SCH.dolya(str(tmp_path / 'schet'), 'k1', str(tmp_path / 'drugaya'), 3.0, 3.0, R.potracheno_v_papke):
        pass
    assert _zapusk(tmp_path, monkeypatch, 10)[1].potolok == 0.5
    assert 'деньги конвейера k1' in capsys.readouterr().out
    assert _zapusk(tmp_path, monkeypatch, 9)[1].potolok == 0.5, 'мелкий прогон — под тем же счётом конвейера'


def test_v_schyote_vse_papki_stranicy_konvejera(tmp_path, monkeypatch, capsys):
    for imya, dollary in (('progon-1', 1.5), ('progon-2', 1.0)):
        _trata(tmp_path / imya, dollary)
    (tmp_path / 'stranica.json').write_text(json.dumps({'konvejery': [{'klyuch': 'k1', 'progony': [str(tmp_path / 'progon-*')]},
                                                                     {'klyuch': 'k2', 'progony': []}]}), encoding='utf-8')
    assert _zapusk(tmp_path, monkeypatch, 10)[1].potolok == 0.5, 'траты прежних папок конвейера — до запуска'
    assert 'в других папках 2.50' in capsys.readouterr().out
    assert _zapusk(tmp_path, monkeypatch, 10)[1].potolok == 0.5, 'повтор не считает свою папку дважды'
    assert _zapusk(tmp_path, monkeypatch, 10, shagi='shagi-k2.json')[1].potolok == 3.0
    assert [os.path.basename(p) for p in SCH.papki_konvejera('k1')] == ['progon-1', 'progon-2']


def test_spisok_papok_iz_nastrojki_stranicy():
    for k in ('k1', 'k2', 'k3', 'k4'):
        with open(SCH.NASTROJKA_STRANICY, encoding='utf-8') as f:
            assert any(x['klyuch'] == k and x['progony'] for x in json.load(f)['konvejery']), k


def test_boevyh_potolkov_net():
    """Владелец TG 6234: потолок денег конвейеров отключён — в боевых правилах null у каждого."""
    with open(BOEVYE_PRAVILA, encoding='utf-8') as f:
        assert [x['potolok_dollary'] for x in json.load(f)['konvejery']].count(None) == 4


def test_net_potolka_zapusk_ne_rezhetsya(tmp_path, monkeypatch, capsys):
    _trata(tmp_path / 'drugaya', 250.0)
    (tmp_path / 'stranica.json').write_text(json.dumps({'konvejery': [{'klyuch': 'k1', 'progony': [str(tmp_path / 'drugaya')]}]}), encoding='utf-8')
    with SCH.dolya(str(tmp_path / 'schet'), 'k1', str(tmp_path / 'idyot'), K.BEZ_POTOLKA, K.BEZ_POTOLKA, R.potracheno_v_papke):   # рядом идущий прогон без потолка
        rc, kt = _zapusk(tmp_path, monkeypatch, 10, potolok=None)
    vyvod = capsys.readouterr().out
    assert rc == 0 and kt.potolok == K.BEZ_POTOLKA and kt.mozhno_potratit(10 ** 6) and kt.ostatok() == K.BEZ_POTOLKA
    assert 'потолка нет' in vyvod and 'в других папках 250.00' in vyvod, 'расход считается и виден'
    for p in (tmp_path / 'schet' / 'k1').glob('*.json'):
        if p.name != 'pravila.json':
            assert 'Infinity' not in p.read_text(encoding='utf-8')
    assert _zapusk(tmp_path, monkeypatch, 1, '--potolok', '0', potolok=None)[1].potolok == 0.0, 'руками «не платить» по-прежнему действует'
    assert _zapusk(tmp_path, monkeypatch, 1, '--potolok', '0.5', potolok=None)[1].potolok == 0.5


def test_net_potolka_peredelki_ne_vyklyuchayutsya_po_summe(tmp_path):
    pas = R.P.Pasport.otkryt(str(tmp_path), '1:1')
    kt = K.Kontekst(papka_progona=str(tmp_path), potolok=K.BEZ_POTOLKA, potracheno=100.0)
    assert 'выключены: потрачено' not in str(R.reshenie_o_peredelke(pas, kt, lambda *a: None)[1])
    kt = K.Kontekst(papka_progona=str(tmp_path), potolok=15.0, potracheno=100.0)
    assert 'выключены: потрачено' in str(R.reshenie_o_peredelke(pas, kt, lambda *a: None)[1])
