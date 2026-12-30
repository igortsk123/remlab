"""Z180-f2-kod5 (директор 11:07, владелец TG 1088): пинок ВЕДУЩЕМУ не доходил — «ведущему: №4/№7/№3: не дошло (код 5)» ×6 за обходы: ведущие почти всегда в ходе,
а код 5 = «занято». Для ступени «ведущему» (razoslat) занято не помеха: строка встаёт в очередь ввода (так же ложатся письма директора и ведущих); окну по-прежнему только готовому;
ведущему мешают: нет окна (4), диалог (3), набранный текст (6) и СЖАТИЕ контекста (5)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402

from test_obhod_rabochie import fake_tmux, vypolnit, VED7  # noqa: E402,F401

BUSY = '✢ Manifesting… (3m 4s · ↓ 3.6k tokens)\n❯ '
SPINNER_ESC = '● Правлю тест\n✻ Working… (12s · esc to interrupt)\n❯ '
COMPACT = '✻ Compacting conversation… (esc to interrupt)\n❯ '
IDLE = '✻ Cooked for 9s · done 5:40 PM\n❯ '


def test_okno_rabochego_zanyato_po_prezhnemu_5(fake_tmux):
    kom = O.komanda_pinka('work:remlab-a8', 'проверка')
    assert vypolnit(fake_tmux, kom, pane=BUSY) == 5 and vypolnit(fake_tmux, kom, pane=SPINNER_ESC) == 5 and vypolnit(fake_tmux, kom, pane=IDLE) == 0


def test_vedushchemu_zanyato_ne_pomeha_stroka_ushla(fake_tmux):
    log = fake_tmux['tmp'] / 'tmux.log'
    kom = O.komanda_pinka('work:remlab-c1', 'окно a8 стоит 14 мин', zanyato_ok=True)
    assert vypolnit(fake_tmux, kom, okna='work:remlab-c1', pane=BUSY) == 0
    assert 'send-keys -t work:remlab-c1 -l' in log.read_text(encoding='utf-8')
    assert vypolnit(fake_tmux, kom, okna='work:remlab-c1', pane=SPINNER_ESC) == 0


def test_vedushchemu_meshayut_szhatie_dialog_nabrannyj_tekst_net_okna(fake_tmux):
    log = fake_tmux['tmp'] / 'tmux.log'
    kom = O.komanda_pinka('work:remlab-c1', 'окно a8 стоит 14 мин', zanyato_ok=True)
    assert vypolnit(fake_tmux, kom, okna='work:remlab-c1', pane=COMPACT) == 5
    assert vypolnit(fake_tmux, kom, okna='work:remlab-c1', pane='Do you want to?\nEnter to confirm') == 3
    assert vypolnit(fake_tmux, kom, okna='work:remlab-c1', pane='✻ Cooked for 9s · done 5:40 PM\n❯ набрано что-то') == 6
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a1', pane=IDLE) == 4
    assert 'send-keys' not in log.read_text(encoding='utf-8') if log.exists() else True


def test_razoslat_vedushchemu_komanda_s_zanyato_ok_dohodit_do_zanyatogo_okna(fake_tmux):
    """Сквозной: razoslat собирает команду для ведущего №4 (common:remlab-c1) и она доходит до занятого окна кодом 0 → «отправлено»."""
    vyz = []

    def zapusk(m, k, v=''):
        vyz.append((m, k))
        return vypolnit(fake_tmux, k, okna='common:remlab-c1', pane=BUSY)

    ved = {'4': ('common', 'common:remlab-c1')}
    s = dict(mashina='algor', okno='work:remlab-a8', vid='prostoj', minuty=14, last='', z='Z415', napravlenie='4', vedN='4')
    itogi = O.razoslat([s], ved, zapusk, 1000000, sost={}, hod={}, dop='')
    assert itogi[0][2] == 'отправлено' and len(vyz) == 1 and vyz[0][0] == 'common'
