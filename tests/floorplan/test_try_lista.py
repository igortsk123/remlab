"""`etazhi.lista` результата /try (T-20261130-risuyushchij-v5, TG 2671/2680): воркер берёт «лист для модели» (размер до/после, p10 до/после, k, почему, контраст)
из строки вызова агента `vetka-a/calls.jsonl` (id `<лист>__b`) — строка страницы проверки читает именно это поле.
−контроли: прежний раннер (полей нет), вызова не было, битая строка — поля нет, чтение не падает."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_try_etazhi as T  # noqa: E402

te = T.te
SID = 'try-AbCdEfGhIjKlMnOpQr'


def ctx(tmp_path, rows):
    run = tmp_path / 'run'
    (run / 'vetka-a').mkdir(parents=True)
    (run / 'vetka-a' / 'calls.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    return SimpleNamespace(run=run, sid=SID)


ROW = {'id': f'{SID}__b', 'called': True, 'ok': True, 'k': 1.818, 'razmer_do': [1184, 1417], 'razmer_posle': [2152, 2576], 'kontrast': 'да', 'kontrast_clip': 2.5,
       'p10_do': 6.0, 'p10_posle': 11.0, 'k_pochemu': 'проходы', 'prokhody_n': 15464}


def test_lista_prokhody(tmp_path):
    assert te.lista_dlya_modeli(ctx(tmp_path, [ROW])) == {'razmerDo': [1184, 1417], 'razmerPosle': [2152, 2576], 'k': 1.818, 'pochemu': 'prokhody', 'maska': 'ok',
                                                          'p10Do': 6.0, 'p10Posle': 11.0, 'kontrast': True}


def test_lista_maloe_maska_pusta_i_ne_trogali(tmp_path):
    m = dict(ROW, k=3.463, razmer_do=[231, 217], razmer_posle=[800, 752], p10_do=None, p10_posle=None,
             k_pochemu='правило 800 (маска стен пуста или проходов не нашли: только правило длинной стороны)')
    z = te.lista_dlya_modeli(ctx(tmp_path / 'a', [m]))
    assert (z['pochemu'], z['maska'], z['p10Do'], z['p10Posle']) == ('maloe', 'pusta', None, None)
    n = dict(ROW, k=1.0, razmer_do=[832, 879], razmer_posle=[832, 879], p10_do=155.0, p10_posle=155.0, k_pochemu='не трогали', kontrast='нет')
    z = te.lista_dlya_modeli(ctx(tmp_path / 'b', [n]))
    assert (z['pochemu'], z['maska'], z['kontrast']) == ('ne_trogali', 'ok', False)
    v = dict(ROW, k_pochemu='правило 800 (проходы выключены)')
    assert te.lista_dlya_modeli(ctx(tmp_path / 'c', [v]))['maska'] == 'vyklyuchena'


def test_lista_net_polya_net_stroki(tmp_path):
    old = {'id': f'{SID}__b', 'called': True, 'ok': True, 'sec': 60}                                       # прежний раннер: полей листа нет
    assert te.lista_dlya_modeli(ctx(tmp_path / 'a', [old])) is None
    assert te.lista_dlya_modeli(ctx(tmp_path / 'b', [dict(ROW, called=False)])) is None                   # вызова не было
    assert te.lista_dlya_modeli(ctx(tmp_path / 'c', [dict(ROW, id='try-drugoj__b')])) is None              # чужой лист
    assert te.lista_dlya_modeli(ctx(tmp_path / 'd', [dict(ROW, razmer_do=['x', 'y'])])) is None            # битая строка — не падаем
    assert te.lista_dlya_modeli(SimpleNamespace(run=tmp_path / 'net-papki', sid=SID)) is None             # нет файла
