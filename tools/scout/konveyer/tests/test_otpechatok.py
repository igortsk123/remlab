"""Отпечаток зависимостей бесплатного шага (директор 14.12, замечания советника otvet-38 §7): явный список, старые записи не пересчитываются,
у посчитанных платных пара «форма+краска» не трогается и товар уходит на глаз."""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', '..', '..')))
sys.path.insert(0, os.path.join(HERE, '..', '..'))

import remlab_tmp  # noqa: E402

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import otpechatok as O  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402

KONV = os.path.abspath(os.path.join(HERE, '..'))
N = '112923:10588882839817258224'


def test_spisok_zavisimostej_polon():
    proverili = set()
    for cfg in glob.glob(os.path.join(KONV, 'shagi*.json')):
        with open(cfg, encoding='utf-8') as f:
            shagi = json.load(f)['shagi']
        for imya, sh in shagi.items():
            modul = sh['modul'].rsplit('.', 1)[-1]
            if not O.besplatnyj(imya, sh):
                continue
            assert modul in O.karta(), f'{os.path.basename(cfg)}: шага {modul} нет в zavisit.json'
            net = sorted(set(O.sostav(os.path.join(KONV, f'{modul}.py'))) - set(O.karta()[modul]))
            assert not net, f'в zavisit.json у {modul} не хватает: {net}'
            proverili.add(modul)
    assert set(O.karta()) == proverili, set(O.karta()) ^ proverili
    assert all(os.path.isfile(os.path.join(O.SCOUT, f)) for v in O.karta().values() for f in v)
    assert {'konveyer/postanovka.py', 'konveyer/razmery_istochniki.py', 'rules/forma-postanovka.json'} <= set(O.karta()['shag_forma'])
    assert not {'konveyer/run.py', 'konveyer/pasport.py', 'konveyer/kontrakt.py'} & {f for v in O.karta().values() for f in v}


def _cfg(dep, platnyj=True):
    """forma и upak зависят от файла `dep`; chasti — платный между ними."""
    shag = lambda modul, vhod, mashina=False, **kw: {'modul': modul, 'vhod': vhod, 'mashina': mashina, 'versiya': '1', 'ocenka_dollary': 0.1 if mashina else 0.0, **kw}  # noqa: E731
    shagi = {'put': shag('x.put', []), 'gen': shag('x.gen', ['rgba'], True),
             'forma': shag('x.forma', ['glb_syroy'], zavisit=[str(dep)]),
             'chasti': shag('x.chasti', ['glb_forma'], True),
             'upak': shag('x.upak', ['glb_cvet' if platnyj else 'glb_forma'], zavisit=[str(dep)])}
    por = ['put', 'gen', 'forma', 'chasti', 'upak'] if platnyj else ['put', 'gen', 'forma', 'upak']
    return {'poryadok': por, 'obyazatelnye': por, 'ostanovka_posle_otkaza': True, 'shagi': shagi}


def _shagi(chislo):
    def zap(t, imya, tekst):
        p = t.novyj_put(imya)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(tekst)
        return K.Rezultat('proshla', vyhod={imya: p})

    def shag(imya, f):
        def run(t, k):
            chislo[imya] = chislo.get(imya, 0) + 1
            return f(t)
        return run, '1'

    def chitat(t, imya):
        with open(t.fayl(imya), encoding='utf-8') as f:
            return f.read()
    return {'put': shag('put', lambda t: zap(t, 'rgba', 'фото')),
            'gen': shag('gen', lambda t: zap(t, 'glb_syroy', 'сетка ' + chitat(t, 'rgba'))),
            'forma': shag('forma', lambda t: zap(t, 'glb_forma', 'форма ' + chitat(t, 'glb_syroy'))),
            'chasti': shag('chasti', lambda t: zap(t, 'glb_cvet', 'краска на ' + chitat(t, 'glb_forma'))),
            'upak': shag('upak', lambda t: zap(t, 'glb', 'пакет ' + chitat(t, 'glb_cvet' if 'glb_cvet' in t.fayly else 'glb_forma')))}


class _Stend:
    def __init__(self, d, tmp_path, platnyj=True):
        self.d, self.chislo = d, {}
        self.dep = tmp_path / 'postanovka.py'
        self.pravka('раз')
        self.cfg = _cfg(self.dep, platnyj)

    def pravka(self, tekst):
        self.dep.write_text(tekst, encoding='utf-8')
        O._sha.cache_clear()                                                   # новый запуск конвейера

    def progon(self, **dop):
        return R.vypolnit([N], K.Kontekst(papka_progona=self.d, versiya_koda='test', dop=dict(dop)), self.cfg, _shagi(self.chislo), log=lambda *a: None)

    def pas(self):
        return P.Pasport.otkryt(K.papka_tovara(self.d, N), N)


def test_staraya_zapis_bez_polya_ne_pereschityvaetsya(tmp_path):
    with remlab_tmp.tmpdir('konv-') as d:
        s = _Stend(d, tmp_path)
        assert s.progon()['tovary'][N]['itog'] == 'gotovo'
        pas = s.pas()
        for z in pas.d['shagi']:
            z.pop('zavisit', None)                                             # паспорт, записанный до отпечатка
        pas.zapisat()
        s.pravka('два')
        s.progon()
        assert s.chislo == {'put': 1, 'gen': 1, 'forma': 1, 'chasti': 1, 'upak': 1}, s.chislo
        assert s.pas().zapis('forma')['zavisit'] and 'ustarelo' not in s.pas().zapis('forma')


def test_pravka_zavisimosti_pereschityvaet_besplatnye_i_pishet_prichinu(tmp_path):
    with remlab_tmp.tmpdir('konv-') as d:
        s = _Stend(d, tmp_path, platnyj=False)
        s.progon()
        s.progon()
        assert s.chislo['forma'] == 1 and s.chislo['upak'] == 1
        s.pravka('два')
        s.progon()
        assert s.chislo == {'put': 1, 'gen': 1, 'forma': 2, 'upak': 2}, s.chislo
        assert 'postanovka.py' in s.pas().zapis('forma')['pereschet_pochemu']
        s.progon()
        assert s.chislo['forma'] == 2


def test_vyklyuchatel(tmp_path, monkeypatch):
    with remlab_tmp.tmpdir('konv-') as d:
        s = _Stend(d, tmp_path, platnyj=False)
        s.progon()
        s.pravka('два')
        s.progon(bez_otpechatka=True)
        monkeypatch.setenv(O.VYKL_ENV, '1')
        s.progon()
        assert s.chislo['forma'] == 1 and s.chislo['upak'] == 1
        monkeypatch.delenv(O.VYKL_ENV)
        s.progon()
        assert s.chislo['forma'] == 2


def test_posle_platnogo_para_ne_trogaetsya_i_tovar_na_glaz(tmp_path):
    with remlab_tmp.tmpdir('konv-') as d:
        s = _Stend(d, tmp_path)
        s.progon()
        fayly = {i: s.pas().zapis(i)['vyhod'] for i in ('forma', 'chasti', 'upak')}
        s.pravka('два')
        svodka = s.progon()
        assert s.chislo['forma'] == 1 and s.chislo['chasti'] == 1, s.chislo
        assert {i: s.pas().zapis(i)['vyhod'] for i in fayly} == fayly
        assert svodka['pokraska_ustarela'] == 1 and svodka['tovary'][N]['itog'] == 'ne_provereno' and P.USTARELO in svodka['tovary'][N]['prichina'], svodka
        assert 'chasti' in s.pas().zapis('forma')['ustarelo']
        s.pravka('раз')                                                        # код вернулся — пометка снята, ничего не считалось
        assert s.progon()['tovary'][N]['itog'] == 'gotovo' and 'ustarelo' not in s.pas().zapis('forma') and s.chislo['chasti'] == 1
        s.pravka('три')
        s.progon()
        assert s.progon(otpechatok_platnye=True)['pokraska_ustarela'] == 0     # отдельный запуск перекраски: форма заново; файл тот же — краска цела
        assert s.chislo['forma'] == 2 and s.chislo['chasti'] == 1, s.chislo


def test_skolko_peresschet_nichego_ne_zovet_i_ne_pishet(tmp_path, capsys):
    with remlab_tmp.tmpdir('konv-') as d:
        s = _Stend(d, tmp_path)
        s.progon()
        put = os.path.join(K.papka_tovara(d, N), 'pasport.json')
        with open(put, 'rb') as f:
            bylo = f.read()
        assert O.skolko(d, s.cfg)['tovarov_derzhim'] == 0
        s.pravka('два')
        out = O.skolko(d, s.cfg)
        assert out['derzhim_platnye'] == {'forma': 1} and out['pereschet'] == {'upak': 1} and out['perekraska_dollary'] == 0.1, out
        with open(put, 'rb') as f:
            assert f.read() == bylo
        assert s.chislo['forma'] == 1


def test_stranica_govorit_pokraska_ustarela():
    from tools.scout.konveyer import stranica as S
    d = {'shagi': [{'imya': 'forma', 'status': 'proshla', 'ustarelo': 'изменился postanovka.py'}], 'itog': {'status': 'ne_provereno', 'prichina': P.USTARELO}}
    assert S.razobrat(d) == ('vrabote', 'Форма изменилась — покраска устарела: нужна перекраска.')


def test_skolko_beret_spisok_iz_zavisit_json(tmp_path):
    """В боевых shagi*.json списка в шаге нет — он в zavisit.json; сухой счёт обязан его видеть (иначе всегда «0»)."""
    cfg = {'poryadok': ['forma'], 'shagi': {'forma': {'modul': 'tools.scout.konveyer.shag_forma'}}}
    spisok = O.karta()['shag_forma']
    for imya, zavisit in (('bez', None), ('staryj', {spisok[0]: 'drugoj'}), ('svezhij', O.snimok(cfg['shagi']['forma']))):
        (tmp_path / imya).mkdir()
        z = {'imya': 'forma', 'status': 'proshla', **({'zavisit': zavisit} if zavisit else {})}
        (tmp_path / imya / 'pasport.json').write_text(json.dumps({'shagi': [z]}), encoding='utf-8')
    out = O.skolko(str(tmp_path), cfg)
    assert (out['tovarov'], out['bez_polya'], out['tovarov_pereschet']) == (3, 1, 1), out
