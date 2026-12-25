"""Z113 (владелец 25.12, TG 5575/5577/5580): бот пишет владельцу только о критичном; «нет цены» — не повод гасить и не повод писать; бот ничего не считает.
Использует стенд test_azure_storozh_boevoj (поддельный Azure), здесь только новые правила тишины."""
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_storozh_boevoj import G, T0, s, vmid  # noqa: E402,F401  (фикстура s — из стенда)


def test_net_ceny_ne_gasit_ne_pishet_vladeltsu_a_v_zhurnal_raz_v_6_chasov(s):
    s.ceny.write_text('{}')
    s.fa.vm('vm1', minut=5, cpu=90.0)
    s.fa.kod['prices.azure.com'] = 500
    for k in (0, 16, 30, 60):                                   # сайт цен лёг и лежит дольше 15 минут — раньше это гасило машину и слало в чат
        s.tik('boevoj', now=T0 + timedelta(minutes=k))
    assert s.fa.zapisi() == [] and s.fa.vms[vmid('vm1')]['run'] is True, [x.split(' — ', 1)[-1] for x in s.zhurnal()]     # ничего не выключено
    ob = s.outbox()                                                                      # владельцу — ОДНО К3 с 30-й минуты («цены не известны»), без денег и без догадок
    assert len(ob) == 1 and 'цены размеров машин не известны' in ob[0] and 'Standard_D8as_v5' in ob[0], ob
    assert 'долл' not in ob[0] and not any(ch.isdigit() for ch in ob[0].split(': ', 1)[-1].replace('Standard_D8as_v5', '').replace('2026', '')), ob
    z = [x for x in s.zhurnal() if 'нет цены' in x]
    assert len(z) == 1 and 'расход считается по счёту Azure' in z[0]                     # в журнал — один раз, а не каждую минуту
    assert 'считаю дорого' not in s.vse_teksty()                                         # бот не рассуждает и не догадывается
    s.tik('boevoj', now=T0 + timedelta(hours=7))
    assert len([x for x in s.zhurnal() if 'нет цены' in x]) == 2                         # через 6 часов — ещё раз


def test_net_ceny_ne_rastit_schetchik_srabatyvanij(s):
    """Раньше три «нет цены» подряд снимали право у контроллера (ночь 25.12, 03:51). Теперь счётчик не растёт."""
    s.ceny.write_text('{}')
    s.fa.vm('vm1', minut=5, cpu=90.0)
    s.fa.kod['prices.azure.com'] = 500
    for k in range(5):
        p = s.tik('boevoj', now=T0 + timedelta(minutes=30 * k))
    assert not p.get('rol') and s.fa.zapisi() == []


def test_chtenie_sdelal_by_ne_idet_v_chat_a_v_zhurnale_est(s):
    s.fa.vm('vm1', minut=60 * 7, cpu=90.0)                                                          # машина живёт дольше 6 часов — в режиме чтения это «сделал бы»
    s.tik('chitat', now=T0)
    assert s.outbox() == []
    assert any(x.startswith('[чтение: сделал бы] освободить') for x in s.zhurnal())


def test_boevoj_sdelal_idet_v_chat(s):
    s.fa.vm('vm1', minut=60 * 7, cpu=90.0)
    s.tik('boevoj', now=T0)
    assert not any('освободить' in t for t in s.outbox())               # в тот же проход, что команда, — ещё не К1
    s.tik('boevoj', now=T0 + timedelta(minutes=1))                      # Azure перечитан: машина остановлена — теперь К1
    assert any('освободить' in t and 'живёт дольше' in t for t in s.outbox())


def test_dlya_chata_otdelno():
    K = G.Stroka
    ok = [K('остановить: x — потолок', 'К1'), K('снять Contributor у remlab-controller СРАЗУ (предел)', 'К2'), K('❗ не удалось vm1: код 500', 'К4')]
    assert G.dlya_chata(ok, None, 'boevoj') == ok
    k3 = [K('❗ потолок GPT по токенам не работает уже 40 мин: нет цены', 'К3')]                    # К3 теперь идёт в чат (после 30 мин решает tik)
    assert G.dlya_chata(k3, 3, 'boevoj') == k3
    bez_metki = ['остановлено: vm1', 'счётчик 2 из 3 — осталась одна попытка', K('счётчик 2 из 3 — осталась одна попытка'), 'просто строка']
    assert G.dlya_chata(bez_metki, None, 'boevoj') == []                                              # без метки — только в Историю
    azure = K('Azure не читается: нет связи с Azure (сеть)', 'К3')
    assert G.dlya_chata([azure], 3, 'boevoj') == []
    assert G.dlya_chata([azure], 35, 'boevoj') == [azure]
    assert G.dlya_chata([K('Azure снова читается (не читался 7 мин)', 'К3')], None, 'boevoj') == []
    assert G.dlya_chata([K('Azure снова читается (не читался 35 мин)', 'К3')], None, 'boevoj')
    assert G.dlya_chata([K('Azure не читается: у ключа сторожа сняли права (чтение 403)', 'К3')], 0, 'boevoj')    # отозванный ключ — сразу
    assert G.dlya_chata([K('освободить: vm1 — живёт дольше 6 ч (+1)', 'К1')], None, 'chitat') == []              # чтение: «сделал бы» не идёт
    assert G.dlya_chata([azure], 40, 'chitat') == [azure]                                                       # а К3 в чтении идёт: тишина при мёртвой защите — не «всё хорошо»