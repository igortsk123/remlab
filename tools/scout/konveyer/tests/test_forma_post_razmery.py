"""Круг 1 Astra (владелец TG 5677/5681, директор 25.12): размеры и растяжка — ДО покраски, брак по размерам ставит код (ADR-0578). Шаг forma конвейера 6т (`shag_forma_post`, ключ dop
`forma_razmery_v_post`): форма корпуса против каталога (`forma_razmery`) и растяжка оси от среднего — > 20 % брак, 10–20 % глазом. Без сети, Salad и денег."""
import json
import os

import numpy as np
import pytest

from tools.scout.konveyer import forma_razmery as FRZ
from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import shag_forma_post as FP
from tools.scout.konveyer import shag_gen as G

NOMER = '112923:10588882839817258224'
HERE = os.path.dirname(os.path.abspath(__file__))
FACES = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]


def _tovar(tmp_path, gabarit_m):
    papka = tmp_path / 't'
    papka.mkdir(exist_ok=True)
    v = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], np.float32) * gabarit_m
    syroy, rgba = papka / 'syroy.glb', papka / 'rgba.png'
    syroy.write_bytes(G._glb_bytes(v, FACES, np.tile(np.float32([0, 0, 1]), (8, 1))))
    rgba.write_bytes(b'x')
    return K.Tovar(nomer=NOMER, papka=str(papka), fayly={'glb_syroy': str(syroy), 'rgba': str(rgba)})


@pytest.fixture
def stend(monkeypatch):
    def nastroit(rol, card):
        monkeypatch.setattr(FP.PS, 'postanovka', lambda *a, **k: {'status': 'godna', 'prichiny': [], 'ne_provereno': [], 'M': np.eye(3)})
        monkeypatch.setattr(FP.F, 'kartochka', lambda *a: {'role': rol, 'name': 'т', 'params': None, 'card_cm': card, 'istochnik': 'тест'})
        monkeypatch.setattr(FP, 'proverki_formy', lambda *a: {'itog': 'ok', 'prichiny': [], 'ne_provereno': []})
    return nastroit


def _run(t, tmp_path, **dop):
    return FP.run(t, K.Kontekst(papka_progona=str(tmp_path), dop=dop))


# ── приговор по числам ──────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('pct,zhdem', [([0.0, 0.0, 0.0], ''), ([-5.0, 4.0, 1.0], ''), ([-10.0, 0.0, 10.0], ''), ([-12.0, 3.0, 9.0], 'glazom'), ([5.0, 5.0, -19.9], 'glazom'),
                                       ([-16.0, -16.0, 54.0], 'brak'), ([20.5, 0.0, 0.0], 'brak'), ([0.0, -25.0, 0.0], 'brak')])
def test_prigovor_po_rastyazhke(pct, zhdem):
    p, tekst = FP.prigovor_razmerov(pct, None)
    assert p == zhdem
    assert (tekst.startswith('решает глаз') if zhdem == 'glazom' else tekst.startswith(FRZ.BRAK) if zhdem == 'brak' else tekst == ''), tekst


def test_prigovor_porogi_iz_pravil_forma():
    assert FP.prigovor_razmerov([-16.0, -16.0, 54.0], None, {'post_rastyazhka_brak': 0.6})[0] == 'glazom'
    assert FP.prigovor_razmerov([-12.0, 0.0, 9.0], None, {'post_rastyazhka_glazom': 0.15})[0] == ''


def test_prigovor_forma_razmery_otkaz_brak_a_neprimenimo_net():
    otkaz = {'primenimo': True, 'ok': False, 'prichina': FRZ.BRAK + ': клин'}
    assert FP.prigovor_razmerov([0, 0, 0], otkaz) == ('brak', FRZ.BRAK + ': клин')
    assert FP.prigovor_razmerov([0, 0, 0], {'primenimo': False, 'ok': False, 'prichina': 'x'})[0] == ''      # не корпус — не судим
    assert FP.prigovor_razmerov([0, 0, 0], {'primenimo': True, 'ok': True, 'prichina': ''})[0] == ''


def test_prigovor_nazyvaet_os_i_chisla():
    p, tekst = FP.prigovor_razmerov([-16.0, -16.0, 54.0], None)
    assert 'глубина' in tekst and '+54 %' in tekst and '20 %' in tekst and p == 'brak'


# ── сквозь шаг: форма с глубиной 0,55 от карточки — отказ до краски ─────────────────────────────────────────
def test_glubina_055_ot_kartochki_brak_do_kraski(tmp_path, stend):
    stend('тумба', [200, 100, 50])
    t = _tovar(tmp_path, (1.0, 0.5, 0.1375))                       # глубина 0,55 от нужной при тех же ширине и высоте
    rez = _run(t, tmp_path, forma_razmery_v_post=True)
    assert rez.status == 'ne_proshla' and rez.prichina.startswith(FRZ.BRAK) and 'глубина' in rez.prichina, rez.prichina
    assert rez.chisla['razmery_polosa'] == 'brak' and rez.chisla['polosa'] == 'brak'
    assert os.path.isfile(rez.vyhod['glb_forma'])                  # модель есть и при браке (договор шага)


def test_bez_klyucha_prezhnee_povedenie(tmp_path, stend):
    """Без ключа приговора размеров (`forma_razmery_v_post`) браком по размерам не ставим — прежнее; но форму не маскируем (Z167-n9): глубина 0,55 от нужной растяжку не получает,
    модель — единым масштабом по высоте, полоса «не проверено» с причиной (раньше выходила «годной», вытянутой в глубину)."""
    stend('тумба', [200, 100, 50])
    rez = _run(_tovar(tmp_path, (1.0, 0.5, 0.1375)), tmp_path)
    assert 'razmery_polosa' not in rez.chisla and 'forma_razmery' not in rez.chisla
    assert rez.status == 'ne_proshla' and rez.prichina.startswith('не проверено') and 'rastyazhka_otkazana' in rez.chisla and rez.chisla['polosa'] == 'ne_provereno', rez.prichina
    assert rez.chisla['rastyazhka_osi_pct'] == pytest.approx([0.0, 0.0, 0.0], abs=0.2)


def test_godnaya_korobka_prohodit(tmp_path, stend):
    stend('тумба', [200, 100, 50])
    rez = _run(_tovar(tmp_path, (1.0, 0.5, 0.25)), tmp_path, forma_razmery_v_post=True)
    assert rez.status == 'proshla', rez.prichina
    assert rez.chisla['razmery_polosa'] == 'godna' and rez.chisla['forma_razmery']['primenimo'] is True and rez.chisla['forma_razmery']['ok'] is True


def test_tekstil_bez_vysoty_ne_brak(tmp_path, stend):
    """В карточке дивана нет высоты — ось без числа растяжки не имеет, годная по ширине и глубине модель не бракуется."""
    stend('диван', [200, None, 90])
    rez = _run(_tovar(tmp_path, (1.0, 0.45, 0.45)), tmp_path, forma_razmery_v_post=True)
    assert rez.status == 'proshla', rez.prichina
    assert rez.chisla['rastyazhka_osi_pct'][1] == 0.0 and rez.chisla['razmery_polosa'] == 'godna'
    assert rez.chisla['forma_razmery']['primenimo'] is False        # мягкая мебель — не корпус, форма против каталога не судится


def test_tekstil_s_rastyanutoj_glubinoj_brak_po_rastyazhke(tmp_path, stend):
    stend('диван', [200, None, 90])
    rez = _run(_tovar(tmp_path, (1.0, 0.45, 0.2)), tmp_path, forma_razmery_v_post=True)       # глубина вдвое мельче нужной
    assert rez.status == 'ne_proshla' and rez.prichina.startswith(FRZ.BRAK) and rez.chisla['razmery_polosa'] == 'brak', rez.prichina


def test_sboj_proverki_ne_brak(tmp_path, stend, monkeypatch):
    stend('тумба', [200, 100, 50])
    monkeypatch.setattr(FRZ, 'proverit_glb', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('нет загрузчика')))
    rez = _run(_tovar(tmp_path, (1.0, 0.5, 0.25)), tmp_path, forma_razmery_v_post=True)
    assert rez.status == 'proshla' and 'нет загрузчика' in rez.chisla['forma_razmery']['oshibka']


def test_k6t_klyuch_vklyuchen_k2_k6_net():
    def dop(f):
        with open(os.path.join(HERE, '..', f), encoding='utf-8') as fh:
            return json.load(fh).get('dop') or {}
    assert dop('shagi-k6t.json').get('forma_razmery_v_post') is True
    assert all('forma_razmery_v_post' not in dop(f) for f in ('shagi-k6.json', 'shagi-k2.json', 'shagi-k3.json', 'shagi-k4.json', 'shagi-k5.json'))


# ── Z167-n9 сквозь шаг: карточка, расставленная постановкой, и стоп по размеру ────────────────────────────────
def test_run_beret_kartu_ot_postanovki(tmp_path, stend, monkeypatch):
    """Постановка расставила числа карточки по осям модели (шкаф 177×60 лежал в каталоге как 60×177): `postavit` ставит ИХ, а не исходные — растяжки нет."""
    stend('шкаф', [60, 220, 177])
    monkeypatch.setattr(FP.PS, 'postanovka', lambda *a, **k: {'status': 'godna', 'prichiny': [], 'ne_provereno': [], 'M': np.eye(3), 'karta_sm': [177.0, 220.0, 60.0]})
    videli = []
    monkeypatch.setattr(FP, 'proverki_formy', lambda dst, rgba, kar, R: videli.append((kar['card_cm'], kar['params'])) or {'itog': 'ok', 'prichiny': [], 'ne_provereno': []})
    rez = _run(_tovar(tmp_path, (1.742, 1.968, 0.535)), tmp_path)
    assert videli and videli[0][0] == [177.0, 220.0, 60.0], videli                 # проверки формы видят расставленную карточку, а не 60×177
    assert rez.chisla['karta_sm'] == [177.0, 220.0, 60.0] and 'rastyazhka_otkazana' not in rez.chisla, rez.chisla
    assert max(abs(x) for x in rez.chisla['rastyazhka_osi_pct']) < 15 and rez.status == 'proshla', rez.prichina


def test_run_postanovka_stop_po_razmeru_ne_maskiruet(tmp_path, stend, monkeypatch):
    """Постановка остановилась «размер не сходится»: форма — единым масштабом, полоса «не проверено» с причиной в паспорте."""
    stend('кровать', [213, 87, 107])
    monkeypatch.setattr(FP.PS, 'postanovka', lambda *a, **k: {'status': 'ne_provereno', 'prichiny': [], 'M': None,
                                                              'ne_provereno': ['размер: размер не сходится: карточка 213×87×107 см не ложится на модель (расхождение пропорций 76 %)']})
    rez = _run(_tovar(tmp_path, (1.64, 0.752, 1.971)), tmp_path)
    assert rez.chisla['polosa'] == 'ne_provereno' and 'остановилась по размеру' in rez.chisla['rastyazhka_otkazana']['prichina'], rez.chisla
    assert rez.chisla['rastyazhka_osi_pct'] == pytest.approx([0.0, 0.0, 0.0], abs=0.2) and rez.status == 'ne_proshla'
    assert 'не проверено' in rez.prichina and os.path.isfile(rez.vyhod['glb_forma'])

