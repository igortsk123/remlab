"""Z180-n1: карточки направлений не падают на строках fakty-vladeltsa.tsv из двух столбцов (дата · «TG nnnn: текст») — их 32 из 78 в боевом файле."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'direktor', 'napravleniya'))
import napr_kartochka as K  # noqa: E402


def test_fakty_iz_dvuh_stolbcov_ne_ronyayut_i_otbirayutsya_po_tg_i_z():
    zadachi = [dict(z='Z10', tg_nomera={6974})]
    fakty = [('2026-12-27', 'TG 6974: интересует рост кредитов'),            # два столбца, TG задачи — берём
             ('2026-12-27', 'TG 1: чужое'),                                  # два столбца, чужое — нет
             ('27.12 09:17', 'TG 6625', 'про Z10 отдельно'),                 # три столбца, Z задачи — берём
             ('27.12 09:18', 'TG 6626', 'чужое')]
    out = K.fakty_napravleniya(fakty, zadachi)
    assert [f[1] for f in out] == ['TG 6974: интересует рост кредитов', 'TG 6625']
