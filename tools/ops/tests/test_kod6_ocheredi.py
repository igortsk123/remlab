"""Z180-f3-kod6 (директор 12:40): пинок ведущему возвращал код 6 «в строке ввода набран текст», когда в строке ввода стояла подсказка Claude
«Press up to edit queued messages» (очередь сообщений ведущего) — это не набранный текст. Настоящий набранный текст по-прежнему даёт 6."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402

from test_obhod_rabochie import fake_tmux, vypolnit  # noqa: E402,F401

PODSKAZKA = '✻ Cooked for 9s · done 5:40 PM\n❯ Press up to edit queued messages'
PODSKAZKA2 = '✻ Cooked for 9s · done 5:40 PM\n❯ Press up to edit queued messages, Enter to send them now'
TEKST = '✻ Cooked for 9s · done 5:40 PM\n❯ набрано что-то'


def test_podskazka_ocheredi_ne_nabrannyj_tekst_pinok_idet(fake_tmux):
    kom = O.komanda_pinka('work:remlab-a5', 'проверка', zanyato_ok=True)
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a5', pane=PODSKAZKA) == 0
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a5', pane=PODSKAZKA2) == 0      # полная подсказка Claude 2.1.358 с хвостом «, Enter to send them now»
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a5', pane=TEKST) == 6


def test_podskazka_ocheredi_i_u_okna_rabochego(fake_tmux):
    kom = O.komanda_pinka('work:remlab-a8', 'проверка')
    assert vypolnit(fake_tmux, kom, pane=PODSKAZKA) == 0
    assert vypolnit(fake_tmux, kom, pane=TEKST) == 6


def test_enter_podskazka_ne_tekst_ввода_пуст(fake_tmux):
    kom = O.komanda_enter('work:remlab-a5')
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a5', pane=PODSKAZKA2) == 7      # подсказка с хвостом
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a5', pane=PODSKAZKA) == 7      # «ввод уже пуст»: подсказка — не набранный текст


def test_tekst_pered_podskazkoj_ostaetsya_nabrannym(fake_tmux):
    kom = O.komanda_pinka('work:remlab-a5', 'проверка', zanyato_ok=True)
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a5', pane='✻ Cooked for 9s · done 5:40 PM\n❯ привет Press up to edit queued messages') == 6
