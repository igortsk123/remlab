"""Решение человека о модели для шагов конвейера: только его строка, только о той модели, последняя главнее. Без сети и настоящих моделей."""
import json
import os
import sys
import types
import pytest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
for p in (ROOT, os.path.join(ROOT, 'tools', 'scout'), os.path.join(ROOT, 'tools', 'scout', 'konveyer')):
    sys.path.insert(0, p)
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import povtor  # noqa: E402
from tools.scout.konveyer import reshenie_cheloveka as RC  # noqa: E402
from tools.scout.konveyer import shag_forma as F  # noqa: E402

N = '112923:1111111111111111'


def fajl(tmp_path, imya, chto):
    p = tmp_path / imya
    p.write_bytes(chto)
    return str(p)


def nastrojka(tmp_path, *stroki):
    (tmp_path / 'itogi.jsonl').write_text(''.join(json.dumps(z, ensure_ascii=False) + '\n' for z in stroki), encoding='utf-8')
    n = {'shtatnaya': str(tmp_path / 'stranica'), 'konvejery': [{'klyuch': 'k3', 'itogi': [str(tmp_path / 'itogi.jsonl')]}]}
    return fajl(tmp_path, 'konvejery.json', json.dumps(n).encode())


def test_po_sha_i_po_failu_poslednee_glavnee(tmp_path):
    a, b = fajl(tmp_path, 'a.glb', b'a' * 100), fajl(tmp_path, 'b.glb', b'b' * 100)
    n = nastrojka(tmp_path, {'nomer': N, 'itog': 'брак', 'kto': 'директор', 'glb': a},
                  {'nomer': N, 'itog': 'годен', 'kto': 'Владелец', 'sha_glb': RC._sha(a), 'pochemu': 'как на фото'})
    r = RC.naiti('k3', N, [a], n)
    assert (r['vid'], r['kto']) == ('ok', 'владелец') and RC.pometka(r) == 'принят глазом (владелец): как на фото'
    assert RC.naiti('k3', N, [b], n) is None            # о другой модели решение не переносится
    assert RC.naiti('k1', N, [a], n) is None            # чужой конвейер
    assert RC.naiti('k3', '1:2', [a], n) is None


def test_zapis_programmy_i_stroka_bez_itoga_ne_reshenie(tmp_path):
    a = fajl(tmp_path, 'a.glb', b'a' * 100)
    n = nastrojka(tmp_path, {'nomer': N, 'itog': 'годен', 'glb': a}, {'nomer': N, 'kto': 'директор', 'glb': a, 'pochemu': 'уточнение'})
    assert RC.naiti('k3', N, [a], n) is None


def test_stroka_bez_ssylki_po_pamyati_stranicy(tmp_path):
    a = fajl(tmp_path, 'a.glb', b'a' * 100)
    z = {'nomer': N, 'itog': 'годен', 'kto': 'директор'}
    n = nastrojka(tmp_path, z)
    assert RC.naiti('k3', N, [a], n) is None            # привязки нет — ни к какой модели
    (tmp_path / 'stranica').mkdir()
    (tmp_path / 'stranica' / 'versii.json').write_text(json.dumps({'privyazki': {'k3': {json.dumps(z, ensure_ascii=False, sort_keys=True): RC._sha(a)}}}), encoding='utf-8')
    assert RC.naiti('k3', N, [a], n)['vid'] == 'ok'


def test_klyuch_po_faylu_shagov():
    assert (RC.klyuch_po_shagam('/x/shagi.json'), RC.klyuch_po_shagam('/x/shagi-k4.json')) == ('k1', 'k4')


def test_brak_cheloveka_glavnee_godnoj_u_programmy_i_ne_zapuskaet_platnuyu_peredelku(tmp_path, monkeypatch):
    a = fajl(tmp_path, 'a.glb', b'a' * 100)
    monkeypatch.setattr(RC.SK, 'NASTROJKA', nastrojka(tmp_path, {'nomer': N, 'itog': 'брак', 'kto': 'директор', 'glb': a, 'pochemu': 'трапеция'}))
    tovar = types.SimpleNamespace(nomer=N, fayly={'glb_syroy': a})
    kontekst = types.SimpleNamespace(dop={'put_shagov': '/x/shagi-k3.json'}, suho=False)
    rez = K.Rezultat(status='proshla', vyhod={'glb_forma': a}, chisla={})
    F.po_resheniyu_cheloveka(rez, tovar, kontekst)
    assert rez.status == 'ne_proshla' and rez.prichina == 'брак (директор): трапеция; программа: proshla'
    pasport = {'shagi': [{'imya': 'forma', 'status': rez.status, 'prichina': rez.prichina, 'chisla': rez.chisla}], 'popytki': []}
    r = povtor.reshit(pasport, kontekst)
    assert r.to_dict()['reshenie'] == 'ne_provereno' and 'по его слову' in r.to_dict()['prichina']

    svoj = K.Rezultat(status='ne_proshla', prichina='proporcii: мимо карточки', vyhod={'glb_forma': a}, chisla={})   # брак программы не переписываем
    F.po_resheniyu_cheloveka(svoj, tovar, kontekst)
    assert svoj.prichina == 'proporcii: мимо карточки' and 'po_resheniyu_cheloveka' not in svoj.chisla


# ── на машине Salad файлов решений нет: строки едут в задании ──

@pytest.mark.parametrize('itog, programma, status', [('брак', 'proshla', 'ne_proshla'), ('годен', 'ne_proshla', 'proshla')])
def test_na_uzle_reshenie_cheloveka_primenyaetsya(tmp_path, monkeypatch, itog, programma, status):
    """Задание → «узел» без файлов решений → ответ: «брак» и «годен» человека действуют так же, как дома, и «криво» модель не трогает."""
    from tools.scout.konveyer import krivo as KR
    from tools.scout.konveyer import na_uzle as U
    from tools.scout.konveyer import run as R
    doma = tmp_path / 'progon' / 'tovar'
    doma.mkdir(parents=True)
    a = fajl(doma, 'a.glb', b'a' * 100)
    monkeypatch.setattr(RC, 'SNYATYE', {})
    monkeypatch.setattr(RC.SK, 'NASTROJKA', nastrojka(tmp_path, {'nomer': N, 'itog': itog, 'kto': 'директор', 'glb': a, 'pochemu': 'слово'}))
    tovar = K.Tovar(nomer=N, papka=str(doma), fayly={'glb_syroy': a}, popytka=0, razresheno=None, postavlen_pri_neproverennom=False, ubrano={})
    kontekst = types.SimpleNamespace(papka_progona=str(tmp_path / 'progon'), potolok=1.0, potracheno=0.0, versiya_koda='x', dop={'put_shagov': '/x/shagi-k3.json'})
    zadanie = U.upakovat('tools.scout.konveyer.shag_forma', tovar, kontekst, ['glb_syroy'])

    (tmp_path / 'net.json').write_text('{}', encoding='utf-8')
    monkeypatch.setattr(RC.SK, 'NASTROJKA', str(tmp_path / 'net.json'))       # «на узле»: файлы решений не прочитать

    def shag(f, tovar, kontekst):
        rez = K.Rezultat(status=programma, prichina='' if programma == 'proshla' else 'мимо карточки', vyhod={'glb_forma': tovar.fayly['glb_syroy']}, chisla={})
        F.po_resheniyu_cheloveka(rez, tovar, kontekst)
        rez.chisla['ne_trogat'] = KR.pochemu_ne_trogat(tovar, kontekst, [tovar.fayly['glb_syroy']])
        return rez
    monkeypatch.setattr(R, '_vyzvat', shag)
    otvet = U.vypolnit_zadanie(os.path.dirname(os.path.dirname(U.raspakovat(zadanie, str(tmp_path / 'uzel')))))
    with zipfile.ZipFile(otvet) as z:
        rez = json.loads(z.read('rezultat.json'))['rezultat']
    assert rez['status'] == status and rez['chisla']['po_resheniyu_cheloveka']['kto'] == 'директор'
    assert rez['chisla']['ne_trogat'] == 'есть решение человека'


def test_bez_prochitannyh_reshenij_na_uzel_ne_otpravlyaem(tmp_path, monkeypatch):
    from tools.scout.konveyer import na_uzle as U

    def padaet(*a, **k):
        raise OSError('диск')
    monkeypatch.setattr(RC, 'snyat', padaet)
    tovar = K.Tovar(nomer=N, papka=str(tmp_path), fayly={}, popytka=0, razresheno=None, postavlen_pri_neproverennom=False, ubrano={})
    kontekst = types.SimpleNamespace(papka_progona=str(tmp_path), potolok=1.0, potracheno=0.0, versiya_koda='x', dop={})
    with pytest.raises(U.NeOtpravit, match='решения человека'):
        U.upakovat('tools.scout.konveyer.shag_forma', tovar, kontekst, [])

