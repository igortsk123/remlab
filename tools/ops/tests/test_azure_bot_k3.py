"""Z113, К3 (совет 25.12): «защита не работает» — одно сообщение на случай; повтор правит его на месте, «снова работает» правит то же сообщение, без нового звука."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_bot_klyuch import Mir, _outbox, bot, otvety  # noqa: E402,F401

NE_CHITAETSYA = 'Azure не читается: нет связи с Azure (сеть)'
SNOVA = 'Azure снова читается (не читался 47 мин)'


def _faily(*pary):
    return [(f'20261225T{i:02d}0000-00.json', dict(ts='x', tekst=t)) for i, t in pary]


def _opros(tmp_path, b, state, *faily):
    _outbox(tmp_path, *faily)
    b.opros(state, sohranit=lambda s: None)


def test_k3_sboj_odno_soobshchenie_potom_pravka_i_zakrytie(tmp_path):
    mir, state = Mir(), {}
    b, _ = bot(tmp_path, mir, outbox=str(tmp_path / 'outbox'))
    _opros(tmp_path, b, state, *_faily((10, NE_CHITAETSYA)))
    assert len(otvety(mir)) == 1 and state['k3']['mid'] == 501                       # первое — новое сообщение, номер запомнен
    for i in (11, 12, 13):                                                            # сторож повторяет «не читается» не чаще раза в 30 минут
        _opros(tmp_path, b, state, *_faily((i, NE_CHITAETSYA)))
    prav = [d for m, d in mir.tg if m == 'editMessageText']
    assert len(otvety(mir)) == 1 and len(prav) == 3 and all(d['message_id'] == 501 for d in prav)   # повторы правят то же, нового звука нет
    _opros(tmp_path, b, state, *_faily((15, SNOVA)))
    prav = [d for m, d in mir.tg if m == 'editMessageText']
    assert len(otvety(mir)) == 1 and prav[-1]['message_id'] == 501 and 'снова видит Azure' in prav[-1]['text'] and '47' in prav[-1]['text']
    assert state['k3'] is None


def test_k3_pravka_ne_vyshla_snova_rabotaet_idet_novym_soobshcheniem(tmp_path):
    """Старое сообщение удалено или Telegram не даёт править — «снова работает» не должно пропасть."""
    mir, state = Mir(tg_pravka_ok=False), {'k3': {'mid': 999}}
    b, _ = bot(tmp_path, mir, outbox=str(tmp_path / 'outbox'))
    _opros(tmp_path, b, state, *_faily((15, SNOVA)))
    assert len(otvety(mir)) == 1 and 'снова видит Azure' in otvety(mir)[0] and state['k3'] is None


def test_k3_drugie_trevogi_ne_trogayut_k3(tmp_path):
    mir, state = Mir(), {'k3': {'mid': 501}}
    b, _ = bot(tmp_path, mir, outbox=str(tmp_path / 'outbox'))
    _opros(tmp_path, b, state, *_faily((12, 'остановлено: vm1')))
    assert [m for m, _ in mir.tg].count('editMessageText') == 0 and len(otvety(mir)) == 1 and state['k3'] == {'mid': 501}


def test_k3_potolki_gpt_i_servisov_kazhdyj_svoj_sluchaj_svoe_soobshchenie(tmp_path):
    """К3 трёх видов (Azure не читается, потолок GPT, потолки сервисов) — у каждого своё сообщение, повтор и «снова работает» правят именно его."""
    mir, state = Mir(), {}
    b, _ = bot(tmp_path, mir, outbox=str(tmp_path / 'outbox'))
    _opros(tmp_path, b, state, *_faily((10, NE_CHITAETSYA), (11, '❗ потолок GPT по токенам не работает уже 30 мин: нет цены'),
                                       (12, '❗ потолки сервисов по счёту Azure не работают уже 31 мин: 429')))
    assert len(otvety(mir)) == 3 and state['k3']['mid'] == 501 and state['k3_gpt']['mid'] == 502 and state['k3_servisy']['mid'] == 503
    _opros(tmp_path, b, state, *_faily((13, '❗ потолок GPT по токенам не работает уже 30 мин: нет цены'), (14, 'потолок GPT по токенам снова работает (не работал 47 мин)')))
    prav = [d for m, d in mir.tg if m == 'editMessageText']
    assert len(otvety(mir)) == 3 and [d['message_id'] for d in prav] == [502, 502] and state['k3_gpt'] is None and state['k3_servisy']['mid'] == 503
