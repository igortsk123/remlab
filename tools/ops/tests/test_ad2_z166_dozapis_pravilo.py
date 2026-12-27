"""Z166 · 27.12 12:54: боевую копию AD2 перевели на main (81238fded: пустой TG — не ошибка строки) — сводка упала в dozapis: «сверка после дозаписи:
расхождений 3 — запись откатана: реестр 156 ≠ последняя версия в базе 155: ['Z147']; Z147: % в базе None, в реестре 60». Текст реестра не менялся,
дозапись его не перечитывала, а сверка уже читала по новому правилу. Правило: изменилось правило разбора (отметки ошибочных строк в базе ≠ нынешние) —
версия реестра переписывается, как при изменённом тексте."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_z110_reestr import Z1, Z2, baza_i_pervyj, srez_s  # noqa: E402  (remlab_tmp, AD2_BEZ_SETI, путь к ad2)
import dozapis as dz  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import reestr as rst  # noqa: E402
import store as s  # noqa: E402

Z147 = 'Z147\tZ166\tИИ директор этап 2\t60\tr9: f8aff8f8f в main\t\t~/remlab-logs/T-20261225-proverka/hod.txt'   # TG пусто — как живая строка 27.12


def srez_drugoj(tmp, *stroki):
    """Тот же реестр, другой срез (свежий план): дозапись не «already_imported», как в живом обходе."""
    d = srez_s(tmp, *stroki)
    p = d / 'plan-zadach.md'
    p.write_text(p.read_text(encoding='utf-8') + '\nобход ' + tmp.name + '\n', encoding='utf-8')
    return d


def test_pravilo_razbora_novoe_tekst_tot_zhe(tmp_path, monkeypatch):
    monkeypatch.setattr(rst, 'PUSTO_TG', ())                              # прежнее правило (до 81238fded): пустой TG — ошибка строки
    db = baza_i_pervyj(tmp_path, Z1, Z2, Z147)
    with s.tx(db, True) as c:
        assert [x['z'] for x in nab.oshibki_reestra(c)] == ['Z147'] and c.execute("SELECT 1 FROM tasks WHERE id='Z147'").fetchone() is None
    monkeypatch.undo()                                                    # нынешнее правило: пустой TG — задача без слова владельца
    b = srez_drugoj(tmp_path / 'b', Z1, Z2, Z147)
    with s.tx(db, True) as c:
        assert dz.razbor_ustarel(c, (b / 'zadachi.tsv').read_text(encoding='utf-8'))
    st, res = dz.dozapis(db, b)                                           # было: s.Conflict «сверка после дозаписи … откатана»
    assert res == 'imported' and st['reestr_pravilo_razbora'] == 1 and st['zadach_novyh'] == 1
    with s.tx(db, True) as c:
        assert nab.oshibki_reestra(c) == [] and {z: f[3] for z, f, _ in nab.zadachi(c)[1]}['Z147'] == '60'
        assert not dz.razbor_ustarel(c, (b / 'zadachi.tsv').read_text(encoding='utf-8'))
    assert dz.proverit(db, b) == []
    st2, res2 = dz.dozapis(db, srez_drugoj(tmp_path / 'c', Z1, Z2, Z147))  # дальше — как обычно: реестр не трогается
    assert res2 == 'imported' and not st2.get('reestr_izmenen')


def test_tot_zhe_tekst_to_zhe_pravilo_ne_perepisyvaet(tmp_path):
    db = baza_i_pervyj(tmp_path, Z1, 'Z9\tНочь\tновая\t0\tp9\tabc\t-')     # ошибочная строка и по нынешнему правилу
    st, res = dz.dozapis(db, srez_drugoj(tmp_path / 'b', Z1, 'Z9\tНочь\tновая\t0\tp9\tabc\t-'))
    assert res == 'imported' and not st.get('reestr_izmenen') and not st.get('reestr_pravilo_razbora')
    with s.tx(db, True) as c:
        assert [x['z'] for x in nab.oshibki_reestra(c)] == ['Z9']
