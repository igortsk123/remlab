"""Страница сотни: числа — из ЖИВОГО тура; метка «по старой сборке» — только когда живое не прочитано и на карточке числа первой сборки (Z95 п.3, директор 21.12).
Картинка карточки — исходное фото объявления, оно не стареет; у 100 из 100 туров живой результат отличается от a-папки (стены, проёмы), но числа комнат и м² те же — метка на всех была бы шумом."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('obnovlyalka', ROOT / 'tools/etazhi-stranica/sotnya-try/obnovlyalka.py')
OB = importlib.util.module_from_spec(spec)
spec.loader.exec_module(OB)

K = 'ZW8Z8Ds1bDlzlJbJansYMw'


def _komnaty(n_spalen, m2):
    kv = [{'id': 'living', 'kind': 'living', 'areaM2': m2}] + [{'id': f'b{i}', 'kind': 'bedroom', 'areaM2': m2} for i in range(n_spalen)]
    return {'apartment_rooms': kv}


@pytest.fixture
def mir(tmp_path, monkeypatch):
    trial, run = tmp_path / 'trial', tmp_path / 'run'
    monkeypatch.setattr(OB, 'TRIAL', trial)

    def tur(nomer, job, a_result, a_bundle):
        d = run / f'z47-{nomer:03d}'
        d.mkdir(parents=True)
        (d / 'vid.json').write_text(json.dumps({'status': 'done'}))
        (d / 'ssylka.txt').write_text(f'https://x.test/try/{job}?k={K}\n')
        a = trial / job / 'a1'
        a.mkdir(parents=True)
        (a / 'result.json').write_text(json.dumps(a_result))
        (a / 'bundle-1.json').write_text(json.dumps(a_bundle))

    return tur, run, tmp_path


def _zh(tmp, otvety):
    chitano = []

    def chitat(job):
        chitano.append(job)
        return otvety.get(job)
    z = OB.Zhivoe(tmp / 'kesh.json', chitat=chitat)
    return z, chitano


def test_chisla_zhivye_i_bez_metki_kogda_tur_ne_menyalsya(mir):
    tur, run, tmp = mir
    tur(1, 'J' * 22, {'panels': [1]}, _komnaty(1, 20.0))
    z, _ = _zh(tmp, {'J' * 22: {'version': 1, 'result': {'panels': [1]}, 'bundle': json.dumps(_komnaty(2, 15.0))}})
    s, _ = OB.sobrat(run, 100, z)
    x = s['listy'][0]
    assert (x['rooms'], x['spaces'], x['m2']) == (3, 3, 45.0)       # живые (гостиная + 2 спальни, 45 м²), не из a-папки (там 1 спальня, 40 м²)
    assert 'staroe' not in x
    assert K not in json.dumps(s)


def test_zhivoj_tur_izmenilsya_chisla_zhivye_metki_net(mir):
    tur, run, tmp = mir
    tur(1, 'J' * 22, {'panels': [{'walls': [1]}]}, _komnaty(1, 20.0))
    z, _ = _zh(tmp, {'J' * 22: {'version': 21, 'result': {'panels': [{'walls': [1, 2]}]}, 'bundle': json.dumps(_komnaty(1, 22.0))}})
    x = OB.sobrat(run, 100, z)[0]['listy'][0]
    assert 'staroe' not in x and (x['rooms'], x['spaces'], x['m2']) == (2, 2, 44.0) and z.d['J' * 22]['otl'] is True


def test_zhivogo_net_chisla_iz_a_papki_prichina_v_dannyh(mir, capsys):
    tur, run, tmp = mir
    tur(1, 'J' * 22, {'panels': []}, _komnaty(1, 20.0))
    z, _ = _zh(tmp, {})                      # сервер не ответил
    x = OB.sobrat(run, 100, z)[0]['listy'][0]
    assert x['staroe'].startswith('живое не прочитано') and 'нет ответа' in x['staroe'] and (x['rooms'], x['spaces'], x['m2']) == (2, 2, 40.0)
    # живое не читалось вовсе (--bez-zhivogo, zh=None): все карточки — по a-папке и честно с меткой
    assert '--bez-zhivogo' in OB.sobrat(run, 100, None)[0]['listy'][0]['staroe']


def test_chtenij_za_prohod_ne_bolshe_predela_i_zhivoe_pomnitsya(mir, monkeypatch):
    tur, run, tmp = mir
    monkeypatch.setattr(OB, 'ZHIVOE_ZA_PROHOD', 2)
    jobs = [c * 22 for c in 'ABC']
    for i, j in enumerate(jobs, 1):
        tur(i, j, {'p': 1}, _komnaty(1, 20.0))
    z, chitano = _zh(tmp, {j: {'version': 1, 'result': {'p': 1}, 'bundle': json.dumps(_komnaty(1, 21.0))} for j in jobs})
    s1 = OB.sobrat(run, 100, z)[0]['listy']
    assert chitano == jobs[:2] and s1[2].get('staroe', '').startswith('живое не прочитано: ещё не дошла очередь') and 'staroe' not in s1[0]      # третий в этот проход не прочитан → числа a-папки, метка
    OB.sobrat(run, 100, z)
    assert chitano == jobs                                                                      # дочитан; прочитанные не читаются повторно
    z2 = OB.Zhivoe(tmp / 'kesh.json', chitat=lambda j: pytest.fail('кэш на диске должен пережить перезапуск'))
    assert 'staroe' not in OB.sobrat(run, 100, z2)[0]['listy'][2]
