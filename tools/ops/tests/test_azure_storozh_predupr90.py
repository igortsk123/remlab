"""Z113, ❓375 (решение советника за владельца, TG 5686): за 90 % месячного лимита сервиса — одно сообщение на сервис в месяц (К5, без денег), чтобы GPT не выключился ночью внезапно.
Дошёл до лимита — сторож уже действует (К1), предупреждения нет. Сервис, выключенный владельцем, молчит. ❓376: подпись суточного лимита GPT — «по ценам Azure»."""
import os
import re
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'azure', 'bot'))
from test_azure_storozh import G, POROGI, T0, g  # noqa: E402,F401
import trevogi_ekran as TE  # noqa: E402
from klyuch_bot import PODPISI_POROGOV  # noqa: E402

POTOLOK_GPT = POROGI['potolki']['gpt']
POTOLOK_DOCINT = POROGI['potolki']['docint']


def k5(r):
    return [x for x in r['stroki'] if getattr(x, 'k', None) == 'К5']


def gpt(mes):
    return dict(gpt_schet=dict(ok=True, mesyac=mes, sutki=0.0))


def test_gpt_90_procentov_odno_preduprezhdenie_v_mesyac_bez_deneg(g):
    r = g.tik(T0, [], **gpt(POTOLOK_GPT * 0.9))
    assert len(k5(r)) == 1 and k5(r)[0].startswith('Сервис «GPT»: израсходовано 90 % месячного лимита')
    assert not re.search(r'долл|\$|£', k5(r)[0]) and G.dlya_chata(r['stroki'], None, 'chitat') == k5(r)      # в чат и в режиме чтения, без сумм
    for k in (1, 60, 24 * 60):
        assert k5(g.tik(T0 + timedelta(minutes=k), [], **gpt(POTOLOK_GPT * 0.97))) == []                                 # в тот же месяц — молчит


def test_v_novom_mesyace_preduprezhdenie_snova(g):
    g.tik(T0, [], **gpt(POTOLOK_GPT * 0.9))
    assert len(k5(g.tik(T0 + timedelta(days=30), [], **gpt(POTOLOK_GPT * 0.92)))) == 1                                    # 22.01 — новый месяц


def test_do_90_procentov_i_posle_potolka_preduprezhdeniya_net(g):
    assert k5(g.tik(T0, [], **gpt(POTOLOK_GPT * 0.89))) == []
    assert k5(g.tik(T0 + timedelta(minutes=1), [], **gpt(POTOLOK_GPT * 1.0))) == []                                       # лимит достигнут — действует сторож (К1), не предупреждение


def test_chtenie_schyota_ne_udalos_preduprezhdeniya_net(g):
    assert k5(g.tik(T0, [], gpt_schet=dict(ok=False, mesyac=POTOLOK_GPT, sutki=0.0))) == []


def test_vyklyuchennyj_vladeltsem_servis_molchit(g, monkeypatch):
    monkeypatch.setitem(POROGI, 'servisy_vkl', {'gpt': False})
    assert k5(g.tik(T0, [], **gpt(POTOLOK_GPT * 0.95))) == []


def test_servis_plana_90_procentov_po_schetu_azure(g):
    r = g.tik(T0, [], servisy_schet=dict(ok=True, mesyac={4: POTOLOK_DOCINT * 0.95}))
    assert len(k5(r)) == 1 and 'Document Intelligence' in k5(r)[0]
    assert k5(g.tik(T0 + timedelta(minutes=1), [], servisy_schet=dict(ok=True, mesyac={4: POTOLOK_DOCINT * 0.95}))) == []


def test_vyklyuchennyj_vladeltsem_servis_plana_molchit(g, monkeypatch):
    """rab2 Q11: для сервиса плана (Document Intelligence) выключатель владельца работает так же, как для GPT."""
    monkeypatch.setitem(POROGI, 'servisy_vkl', {'docint': False})
    assert k5(g.tik(T0, [], servisy_schet=dict(ok=True, mesyac={4: POTOLOK_DOCINT * 0.95}))) == []


def test_kartochka_v_bote_bez_deneg_s_knopkoj_porogov(g):
    r = g.tik(T0, [], **gpt(POTOLOK_GPT * 0.9))
    k = TE.razobrat(str(k5(r)[0]))
    assert 'GPT' in k['tekst'] and '90 %' in k['tekst'] and k['knopki'] == TE.KNOPKI_POROGI
    assert not re.search(r'долл|\$|£', k['tekst'])


def test_podpis_sutochnogo_limita_gpt_po_cenam_azure():
    assert PODPISI_POROGOV['gpt_sutki'][0] == 'GPT за сутки (по ценам Azure)'
