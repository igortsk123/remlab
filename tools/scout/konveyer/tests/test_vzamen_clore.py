"""Salad не дал машину → та же пачка на Clore (P-072, владелец TG 2938/2940). Без сети, без машин, 0 долл.
    pytest tools/scout/konveyer/tests/test_vzamen_clore.py"""
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
sys.path.append(os.path.join(ROOT, 'tools', 'direktor'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_vzamen_clore')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pamyat as PM  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402
from tools.scout.konveyer import shag_gen as G  # noqa: E402
from tools.scout.konveyer import shag_gen_k3 as K3  # noqa: E402
from tools.scout.konveyer import vzamen_clore as VZ  # noqa: E402

N1 = '112923:10588882839817258221'
N2 = '99272:10883900372479286162'


def _net(nomer):
    return G._prichina([{'stopped_by': 'no_machine', 'jobs': []}], [], 1, '/net/takogo/loga', nomer)


def _paket(vyzovy, na_clore='proshla'):
    def f(tovary, k):
        ploshchadka = k.dop.get('ploshchadka', 'salad')
        vyzovy.append((ploshchadka, [t.nomer for t in tovary], k.clore_platno))
        if ploshchadka == 'salad':
            return {t.nomer: K.ne_provereno(_net(t.nomer)) if t.nomer == N1 else K.Rezultat('proshla', dollary=0.1) for t in tovary}
        if na_clore == 'proshla':
            return {t.nomer: K.Rezultat('proshla', dollary=0.2, dollary_clore=0.2) for t in tovary}
        return {t.nomer: K.ne_provereno(na_clore) for t in tovary}
    return f


def _progon(tmp_path, f_paket, dop, suho=False):
    kontekst = K.Kontekst(str(tmp_path), suho=suho, potolok=5.0, dop=dop)
    sost = [types.SimpleNamespace(nomer=n, tovar=types.SimpleNamespace(nomer=n, papka='')) for n in (N1, N2)]
    log = []
    return R._vyzvat_paket(f_paket, sost, kontekst, lambda *a: VZ.zamenit(*a, log=log.append)), '\n'.join(log)


def _dop(usd, stroki):
    return {'koshelek_clore': usd, 'stroka_direktoru': stroki.append, 'vzamen_clore': True}      # замена включена явным ключом (по умолчанию её нет)


def test_net_mashiny_salad_ta_zhe_pachka_na_clore(tmp_path):
    vyzovy, stroki = [], []
    out, log = _progon(tmp_path, _paket(vyzovy), _dop(5.0, stroki))
    assert vyzovy == [('salad', [N1, N2], False), ('clore', [N1], True)]      # на Clore — только те, кому Salad не дал машину
    assert out[N1].status == 'proshla' and out[N1].dollary_clore == 0.2 and out[N1].chisla['vzamen']
    assert out[N2].status == 'proshla' and not stroki and 'уходит на Clore' in log
    assert 'из них Clore по замене: 0.20 долл. (товаров 1)' in log


def test_koshelek_nizhe_poroga_clore_ne_zovyom(tmp_path):
    vyzovy, stroki = [], []
    out, log = _progon(tmp_path, _paket(vyzovy), _dop(0.2, stroki))
    assert [v[0] for v in vyzovy] == ['salad']
    assert len(stroki) == 1 and stroki[0].startswith('❓ пополнить кошелёк Clore') and '0.20' in stroki[0]
    assert PM.zhdet_li(out[N1].prichina) and 'Clore не заказан' in out[N1].prichina and out[N1].status == 'ne_provereno'
    zhurnal = (tmp_path / VZ.ZHURNAL).read_text(encoding='utf-8')
    assert '❓ пополнить' in zhurnal and '❓ пополнить' in log


def test_koshelek_ne_prochitan_clore_ne_zovyom(tmp_path):
    def padaet():
        raise OSError('сеть')
    vyzovy, stroki = [], []
    out, _ = _progon(tmp_path, _paket(vyzovy), _dop(padaet, stroki))
    assert [v[0] for v in vyzovy] == ['salad'] and 'кошелёк не прочитан' in stroki[0] and PM.zhdet_li(out[N1].prichina)


def test_clore_tozhe_bez_mashiny_zhdet_resursa(tmp_path):
    vyzovy, stroki = [], []
    out, _ = _progon(tmp_path, _paket(vyzovy, na_clore=_net(N1)), _dop(5.0, stroki))
    assert [v[0] for v in vyzovy] == ['salad', 'clore']                       # второго круга нет
    assert PM.zhdet_li(out[N1].prichina) and 'Clore не выдал машину' in out[N1].prichina


def test_bez_zameny_suho_clore_ploshchadka_i_drugaya_prichina(tmp_path):
    for dop, suho in (({'koshelek_clore': 5.0, 'vzamen_clore': True, 'stroka_direktoru': [].append}, True), ({'koshelek_clore': 5.0, 'vzamen_clore': True, 'ploshchadka': 'clore', 'stroka_direktoru': [].append}, False),
                      ({'zapusk': object(), 'vzamen_clore': True, 'stroka_direktoru': [].append}, False)):
        vyzovy = []
        _progon(tmp_path, _paket(vyzovy), dop, suho=suho)
        assert len(vyzovy) == 1, dop
    vyzovy = []
    drugaya = lambda t, k: vyzovy.append(1) or {x.nomer: K.ne_provereno('set: сети нет') for x in t}       # noqa: E731
    _progon(tmp_path, drugaya, _dop(5.0, []))
    assert vyzovy == [1]


@pytest.mark.parametrize('shag, podmenen, na_clore', [
    ('chasti', 'zapusk', True),            # clore_v_pasporta: формы из готовых файлов, части — настоящий Salad → через 30 мин на Clore (TG 2940)
    ('chasti', 'chasti_zapusk', False),
    ('gen', 'zapusk', False),
    ('gen', 'chasti_zapusk', True),
])
def test_zamenu_otmenyaet_tolko_podmena_drajvera_svoego_shaga(tmp_path, monkeypatch, shag, podmenen, na_clore):
    monkeypatch.setattr(VZ, 'koshelek_usd', lambda dop: 5.0)          # настоящий кошелёк в тесте не читаем
    kontekst = K.Kontekst(str(tmp_path), potolok=5.0, dop={podmenen: object(), 'stroka_direktoru': [].append, 'vzamen_clore': True})
    sost = [types.SimpleNamespace(nomer=n, tovar=types.SimpleNamespace(nomer=n, papka='')) for n in (N1, N2)]
    vyzovy = []
    R._vyzvat_paket(_paket(vyzovy), sost, kontekst, lambda *a: VZ.zamenit(*a, log=lambda s: None, shag=shag))
    assert len(vyzovy) == (2 if na_clore else 1), vyzovy


def test_net_dorogi_na_clore_zhdet_salad(tmp_path):
    vyzovy = []
    out, _ = _progon(tmp_path, _paket(vyzovy, na_clore='не подключено: путь «несколько фото» на Clore'), _dop(5.0, []))
    assert PM.zhdet_li(out[N1].prichina) and 'Salad не выдал машину' in out[N1].prichina


def test_k3_kraska_bez_mashiny_nazyvaet_prichinu():
    tovar = types.SimpleNamespace(nomer=N1, papka='', pasport=None, popytki_shaga=None)
    r = K3._bez_mashiny({'nomer': N1, 'dollary': 0.0, 'net_mashiny': True}, tovar)
    assert VZ.bez_mashiny(r)
    r = K3._bez_mashiny({'nomer': N1, 'dollary': 0.0}, tovar)
    assert not VZ.bez_mashiny(r)


def test_sboj_zameny_ne_stiraet_otvety_salad(tmp_path, monkeypatch):
    monkeypatch.setattr(VZ, 'porog_usd', lambda: 1 / 0)
    out, log = _progon(tmp_path, _paket([]), _dop(5.0, []))
    assert out[N2].status == 'proshla' and out[N2].dollary == 0.1 and PM.zhdet_li(out[N1].prichina) and 'замена на Clore не прошла' in log


def test_porog_i_stroka_direktoru():
    import puls
    assert VZ.porog_usd() == 1.0
    vyzovy = []

    def run(cmd, **kw):
        vyzovy.append((cmd, kw))
        return types.SimpleNamespace(returncode=0, stderr='')
    assert puls.stroka_direktoru('❓ пополнить', run=run) == ''
    assert vyzovy[0][1]['input'] == '❓ пополнить' and '[конвейер] ' in vyzovy[0][0][-1] and 'paste-buffer' in vyzovy[0][0][-1]
    assert puls.stroka_direktoru('x', run=lambda *a, **k: types.SimpleNamespace(returncode=3, stderr=''))     # окно занято выбором — причина, не пустая строка


def test_k2_est_zamena_na_clore(tmp_path):
    """otvet-37: у к2 замена есть — тот же образ и окружение Direct3D через драйвер Clore, отдельного текста «к2 без замены» не нужно."""
    from tools.scout.konveyer import shag_gen_k2 as K2
    kontekst = K2._k2(K.Kontekst(str(tmp_path), suho=False, potolok=5.0, dop={'ploshchadka': 'clore'}))
    assert G.drajver_trellis(kontekst.dop)[0] == G.CLORE_DRAJVER and G.obraz_k1(kontekst.dop) == K2.OBRAZ
    assert 'PIXTEX_D3D_FETCH' not in kontekst.dop['gen_worker_env'] and kontekst.dop['gen_worker_env']['PIXTEX_SHAPE_FROM'] == 'comfy-d3d'   # Z103: без докачки


def test_itog_progona_iz_svodki_bez_klyucha_zameny(tmp_path, monkeypatch, capsys):
    """otvet-38: ранний выход и подменный прогон дают сводку без `clore_po_zamene` — итог печатается, а не падает."""
    monkeypatch.setattr(R, 'vypolnit', lambda nomera, k, cfg: {'tovarov': 1, 'itogi': {}, 'potracheno': 0.0})
    monkeypatch.setattr(R, 'klyuch_shlyuza_est', lambda: True)
    (tmp_path / 'spisok.txt').write_text('112923:40000000000000000001\n')
    assert R.main(['--spisok', str(tmp_path / 'spisok.txt'), '--papka', str(tmp_path / 'p'), '--suho']) == 0
    assert 'Clore по замене: 0.00 долл.' in capsys.readouterr().out


# ───────────── замена на Clore по умолчанию ВЫКЛЮЧЕНА (29.12: прогон к1 сам ушёл на Clore) ─────────────
@pytest.mark.parametrize('dop_dop', [
    {},                                    # ключа нет
    {'vzamen_clore': False},
    {'vzamen_clore': 'true'},              # не булево true — тоже нет: деньги, только явное true
    {'vzamen_clore': 1},
    {'vzamen_clore': None},
])
def test_zamena_po_umolchaniyu_vyklyuchena_clore_ne_zovyom(tmp_path, monkeypatch, dop_dop):
    obrashcheniya = []
    monkeypatch.setattr(VZ, 'koshelek_usd', lambda dop: obrashcheniya.append('koshelek') or 99.0)     # ни кошелёк, ни Clore не трогаются
    monkeypatch.setattr(VZ, 'soobschit', lambda dop, s: obrashcheniya.append('direktor') or '')
    vyzovy = []
    stroki = []
    out, log = _progon(tmp_path, _paket(vyzovy), {'koshelek_clore': 99.0, 'stroka_direktoru': stroki.append, **dop_dop})
    assert vyzovy == [('salad', [N1, N2], False)]                         # f_paket (а за ним clore_driver) вызван один раз — на Salad
    assert obrashcheniya == [] and stroki == [] and 'Clore' not in log
    assert out[N1].status == 'ne_provereno' and PM.zhdet_li(out[N1].prichina) and not out[N1].chisla.get('vzamen')   # без машины — ждёт Salad
    assert not os.path.exists(os.path.join(str(tmp_path), VZ.ZHURNAL))


def test_koshelek_po_umolchaniyu_ne_chitaetsya_realnyj_api_clore_ne_zovyom(tmp_path, monkeypatch):
    """Ни ключа замены, ни `koshelek_clore` в dop: настоящий clore_api не импортируется и не вызывается."""
    monkeypatch.setitem(sys.modules, 'clore_api', None)                      # import clore_api → ImportError: любое обращение к API Clore падает
    vyzovy = []
    stroki = []
    out, _ = _progon(tmp_path, _paket(vyzovy), {'stroka_direktoru': stroki.append})
    assert [v[0] for v in vyzovy] == ['salad'] and PM.zhdet_li(out[N1].prichina) and stroki == []


def test_kluch_vzamen_clore_dop_z203_bez_clore_i_zamena_vkluchaetsya_tolko_true(tmp_path):
    assert VZ.RAZRESHENIE == 'vzamen_clore'
    vyzovy, stroki = [], []
    _progon(tmp_path, _paket(vyzovy), _dop(5.0, stroki))                      # с true — прежнее поведение
    assert [v[0] for v in vyzovy] == ['salad', 'clore']


# ───────────── страж: в тестах настоящий отправитель директору недостижим ─────────────
def test_strazh_realnyj_otpravitel_direktoru_nedostizhim(otpravitel_direktoru_vyzovy):
    assert getattr(sys.modules['puls'], 'ZAGLUSHKA_TESTA', False)            # `import puls` в тесте даёт заглушку, не tools/direktor/puls.py
    for k in ('TELEGRAM_BOT_TOKEN', 'TELEGRAM_TOKEN', 'BOT_TOKEN', 'TMUX', 'TMUX_PANE'):
        assert k not in os.environ
    otvet = VZ.soobschit({}, '❓ пополнить кошелёк Clore: тест')               # без заглушки в dop — идёт в `puls`, т.е. в заглушку
    assert 'недостижим' in otvet and len(otpravitel_direktoru_vyzovy) == 1
    otpravitel_direktoru_vyzovy.clear()                                        # этот тест вызов ожидал — без этого страж упал бы на выходе
    stroki = []
    assert VZ.soobschit({'stroka_direktoru': stroki.append}, 'x') == '' and stroki == ['x'] and not otpravitel_direktoru_vyzovy


def test_strazh_storozh_pachki_bez_zaglushki_ne_dostaet_do_okna(otpravitel_direktoru_vyzovy):
    from tools.scout.konveyer import storozh_pachki as SP
    assert 'недостижим' in SP._soobschit_direktoru('тест')
    assert otpravitel_direktoru_vyzovy == ['тест']
    otpravitel_direktoru_vyzovy.clear()
