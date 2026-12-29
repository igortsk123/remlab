"""Z195-Э2, допол. TG 611: источник ответа у задания. Воркер кладёт его в тело `POST /api/trial/worker/result` (`readSource`), сервер по нему решает, списывать ли пакет.
Только настоящее чтение (подписка, API, «дом не отвечает → API») списывается; запись стенда и кэш того же листа — нет.
Функция чистая: `istochnik.opredelit(povtor, vyzovov_api, perehod_avto, chteniy_podpiski)`; числа — по журналу вызовов задания (`vyzovy_uchet`/`traty.jsonl`).
Красные на текущем main: модуля `istochnik` нет."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import istochnik as IS  # noqa: E402


@pytest.mark.parametrize('povtor,api,avto,podp,ozhid', [
    (True, 0, False, 0, 'record'),            # TRIAL_POVTOR_ZAPISI: ответы из записи, нейросеть не звали
    (True, 3, False, 2, 'record'),            # даже если в журнале что-то есть — повтор записи главнее: стенд, денег нет, пакет не трогаем
    (False, 0, False, 2, 'subscription'),     # настоящее чтение по подписке
    (False, 2, False, 0, 'api'),              # рубильник владельца: API
    (False, 2, True, 0, 'api_home_down'),     # дом (подписка) не ответил → ушли на API (TRIAL_OPUS_AVTO)
    (False, 1, True, 3, 'api_home_down'),     # часть по подписке, часть по API: платное главнее, причина — «дом молчит»
    (False, 1, False, 3, 'api'),
    (False, 0, False, 0, 'cache'),            # ни одного вызова: лист уже читали (общий кэш) — настоящего чтения нет
])
def test_opredelit(povtor, api, avto, podp, ozhid):
    assert IS.opredelit(povtor, api, avto, podp) == ozhid


def test_spisok_zakryt_i_sovpadaet_s_kontraktom():
    """Список слов — тот же, что у сервера (`contracts/trial.ts`: `trialReadSource`); настоящее чтение — подмножество."""
    assert IS.VSE == ('subscription', 'api', 'api_home_down', 'record', 'cache')
    assert IS.NASTOYASHCHEE == ('subscription', 'api', 'api_home_down')
    assert set(IS.NASTOYASHCHEE) <= set(IS.VSE)


def test_telo_rezultata_nesyot_istochnik():
    """`telo_rezultata(body, istochnik)` добавляет `readSource` только допустимым словом; None — поля нет (старое поведение, charge)."""
    assert IS.telo_rezultata({'id': 'j'}, 'record') == {'id': 'j', 'readSource': 'record'}
    assert IS.telo_rezultata({'id': 'j'}, None) == {'id': 'j'}
    with pytest.raises(ValueError):
        IS.telo_rezultata({'id': 'j'}, 'free')
