"""Z76 (26.12, директор): `zadacha otmenit Z90 …` отвечало «команда работника: нужен --nz» — такой команды нет (есть `otmenena`), а отказ вёл в тупик
(«у Z90 поручения нет, снять из очереди нельзя»). Теперь неизвестная команда — своя причина с подсказкой; `otmenena` из ОЧЕРЕДИ ключом директора работает.
Без боевых файлов: каталог журнала — временный."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_zhurnal_zadach import D, NOW, d, sostoyanie  # noqa: E402,F401
import zhurnal_zadach as ZZ  # noqa: E402


def _ochered(d):
    D('novaya', d, 'Z90', 'n90', 0, tekst='проба снятой задачи')
    D('ochered', d, 'Z90', 'o90', 1)
    assert sostoyanie(d, 'Z90')['status'] == 'OCHERED'


def test_otmenit_ne_komanda_rabotnika_a_podskazka(d):
    _ochered(d)
    with pytest.raises(ZZ.Otkaz) as ex:
        D('otmenit', d, 'Z90', 'x1', 2, tekst='не задача: снята')
    t = str(ex.value)
    assert 'нет команды «otmenit»' in t and 'otmenena' in t           # подсказка с настоящим именем
    assert '--nz' not in t and 'команда работника' not in t           # не уводит в «нужен ключ поручения»
    assert sostoyanie(d, 'Z90')['status'] == 'OCHERED'                       # ничего не записано


def test_neizvestnaya_komanda_bez_pohozhih_tozhe_ponyatna(d):
    _ochered(d)
    with pytest.raises(ZZ.Otkaz) as ex:
        D('zzzzzz', d, 'Z90', 'x2', 2)
    assert 'нет команды «zzzzzz»' in str(ex.value) and '--nz' not in str(ex.value)


def test_otmenena_iz_ocheredi_klyuchom_direktora(d):
    _ochered(d)
    D('otmenena', d, 'Z90', 'x3', 2, tekst='не задача: снята владельцем, рабочие на pakardev')
    assert sostoyanie(d, 'Z90')['status'] == 'OTMENENA'


def test_komandy_rabotnika_po_prezhnemu_trebuyut_nz(d):
    _ochered(d)
    with pytest.raises(ZZ.Otkaz) as ex:
        ZZ.vypolnit('hod', dict(Z='Z90', id='h1', tekst='x', nz='чужой'), d, NOW)
    assert 'нужен --nz действующего поручения' in str(ex.value)
