"""Z113, круг 1 Astra, п. 5 (25.12): машина «остановлена», но не освобождена (PowerState/stopped) — Azure берёт за неё вычислительные часы как за работающую;
не берёт только освобождённая (deallocated). Сторож раньше считал расход лишь у работающих и недосчитывал остановленную машину.
Стенд — поддельный Azure из test_azure_storozh_boevoj."""
import os
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_storozh_boevoj import G, T0, s, vmid  # noqa: E402,F401  (фикстура s — из стенда)


def arenda_za_chas(s, kod=None, run=False):
    """Строки «аренда» в таблице расхода после двух тиков с часом между ними; машина — в заданном состоянии питания (цена D8as spot — 0,074 долл./ч)."""
    s.fa.vm('vm1', run=run, minut=0)
    if kod:
        s.fa.vms[vmid('vm1')]['kod'] = kod
    s.tik('boevoj', now=T0)
    s.tik('boevoj', now=T0 + timedelta(hours=1))
    c = G.otkryt(str(s.t / 'g.sqlite'))
    return c.execute("SELECT coalesce(sum(summa),0) FROM rashod WHERE chto='аренда'").fetchone()[0]


def test_ostanovlennaya_no_ne_osvobozhdennaya_mashina_schitaetsya_po_cene_mashiny(s):
    assert arenda_za_chas(s, 'PowerState/stopped') == pytest.approx(0.074, abs=0.005)


def test_osvobozhdennaya_mashina_deneg_ne_beret(s):
    assert arenda_za_chas(s, 'PowerState/deallocated') == 0


def test_rabotayushchaya_mashina_schitaetsya_po_prezhnemu(s):
    assert arenda_za_chas(s, run=True) == pytest.approx(0.074, abs=0.005)


def test_ostanovlennaya_mashina_ne_schitaetsya_rabotayushchej_dlya_dejstvij(s):
    """«Платит» — только для счёта: сторож не гасит и не «освобождает» то, что и так не работает (старое поведение действий не меняется)."""
    s.fa.vm('vm1', run=False, minut=0, sku='Standard_NC24ads_A100_v4')                # видеокарта: у работающей при молчащем контроллере сторож освободил бы
    s.fa.vms[vmid('vm1')]['kod'] = 'PowerState/stopped'
    s.tik('boevoj', now=T0)
    s.tik('boevoj', now=T0 + timedelta(hours=1))
    assert s.fa.zapisi() == []


def test_ostanovlennaya_mashina_pishetsya_v_istoriyu_raz_v_6_chasov_i_ne_v_chat(s):
    """❓136: считаем и пишем в «Историю», не освобождаем и владельцу в чат не шлём."""
    s.fa.vm('vm1', run=False, minut=0)
    s.fa.vms[vmid('vm1')]['kod'] = 'PowerState/stopped'
    for k in (0, 1, 60):
        s.tik('boevoj', now=T0 + timedelta(minutes=k))
    z = [x for x in s.zhurnal() if 'не освобождена' in x]
    assert len(z) == 1 and 'ничего не выключено' in z[0] and s.fa.zapisi() == [] and s.outbox() == []
    s.tik('boevoj', now=T0 + timedelta(hours=7))
    assert len([x for x in s.zhurnal() if 'не освобождена' in x]) == 2


def test_osvobozhdennaya_mashina_v_istoriyu_ne_popadaet(s):
    s.fa.vm('vm1', run=False, minut=0)
    s.tik('boevoj', now=T0)
    assert [x for x in s.zhurnal() if 'не освобождена' in x] == []
