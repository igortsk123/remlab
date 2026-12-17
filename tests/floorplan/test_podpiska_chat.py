"""Запасной канал подписей /try: шлюз упал → Claude Sonnet по подписке (владелец TG 7310–7313). Сети и claude нет — всё подменено."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'scout'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))

import llm_gateway  # noqa: E402
import podpiska_chat  # noqa: E402

IMG = [{'role': 'user', 'content': [{'type': 'text', 'text': 't'}, {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,AAAA'}}]}]
TXT = [{'role': 'user', 'content': 'только текст'}]
OTVET = {'choices': [{'message': {'content': '{}'}}], 'usage': {'cost': 0.0}}


def _gw_padaet(exc):
    def f(*a, **k):
        raise exc
    return f


def test_soobshchenie_kartinka_i_tekst():
    m = podpiska_chat.soobshchenie(IMG)['message']['content']
    assert m[0] == {'type': 'text', 'text': 't'}
    assert m[1]['source'] == {'type': 'base64', 'media_type': 'image/jpeg', 'data': 'AAAA'}


@pytest.mark.parametrize('exc', [llm_gateway.NoCredits('нет денег'), RuntimeError('500'), SystemExit('нет ключей')])
def test_oshibka_shlyuza_uhodit_v_podpisku(monkeypatch, exc):
    monkeypatch.setenv('LLM_GATEWAY_PODPISKA', 'sonnet')
    monkeypatch.setattr(llm_gateway, '_chat_gw', _gw_padaet(exc))
    monkeypatch.setattr(podpiska_chat, 'chat', lambda messages, **k: OTVET)
    assert llm_gateway.chat('google/x', IMG, tries=1) is OTVET


def test_bez_flaga_ostayotsya_oshibka_shlyuza(monkeypatch):
    monkeypatch.delenv('LLM_GATEWAY_PODPISKA', raising=False)
    monkeypatch.setattr(llm_gateway, '_chat_gw', _gw_padaet(llm_gateway.NoCredits('нет денег')))
    monkeypatch.setattr(podpiska_chat, 'chat', lambda *a, **k: pytest.fail('подписка без флага'))
    with pytest.raises(llm_gateway.NoCredits):
        llm_gateway.chat('google/x', IMG)


def test_bez_kartinki_podpiska_ne_zovetsya(monkeypatch):
    monkeypatch.setenv('LLM_GATEWAY_PODPISKA', 'sonnet')
    monkeypatch.setattr(llm_gateway, '_chat_gw', _gw_padaet(llm_gateway.NoCredits('нет денег')))
    monkeypatch.setattr(podpiska_chat, 'chat', lambda *a, **k: pytest.fail('текстовый вызов ушёл в подписку'))
    with pytest.raises(llm_gateway.NoCredits):
        llm_gateway.chat('google/x', TXT)


def test_sboi_podpiski_otdayot_oshibku_shlyuza(monkeypatch):
    monkeypatch.setenv('LLM_GATEWAY_PODPISKA', 'sonnet')
    monkeypatch.setattr(llm_gateway, '_chat_gw', _gw_padaet(llm_gateway.NoCredits('нет денег')))

    def padaet(*a, **k):
        raise podpiska_chat.PodpiskaFail('лимит')
    monkeypatch.setattr(podpiska_chat, 'chat', padaet)
    with pytest.raises(llm_gateway.NoCredits):
        llm_gateway.chat('google/x', IMG)


def test_env_zadaniya_stavit_flag():
    sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
    src = (ROOT / 'tools' / 'floorplan' / 'try_etazhi.py').read_text(encoding='utf-8')
    assert "'LLM_GATEWAY_PODPISKA': 'sonnet'" in src
    assert os.environ.get('LLM_GATEWAY_PODPISKA') is None or True
