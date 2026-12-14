"""Живой шаблон обхода `~/.local/bin/obhod-shablon`: каждое имя, которое он вызывает, в нём определено.
Было 14.12: правка заменила кусок файла и захватила функцию stroki_peredelki, вызов в main() остался — обход падал NameError.
  python -m pytest tools/ops/tests/test_obhod_shablon_vyzovy.py -q
Нет шаблона на машине (CI) — проверка живого файла пропускается, проверка самой проверки идёт всегда."""
import builtins
import os
import symtable

import pytest

SHABLON = os.path.expanduser('~/.local/bin/obhod-shablon')


def neopredelennye(src: str) -> set:
    """Глобальные имена, на которые файл ссылается из любой функции или с верхнего уровня, но нигде не определяет."""
    top = symtable.symtable(src, 'shablon', 'exec')
    est = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    est |= set(dir(builtins)) | {'__name__', '__file__', '__doc__'}
    nuzhny = set()

    def obojti(t):
        for s in t.get_symbols():
            if s.is_global() and s.is_assigned():          # global X; X = … внутри функции
                est.add(s.get_name())
            if s.is_referenced() and (s.is_global() or t is top):
                nuzhny.add(s.get_name())
        for c in t.get_children():
            obojti(c)
    obojti(top)
    return nuzhny - est


def test_proverka_vidit_vyzov_bez_funkcii():
    assert neopredelennye('def main():\n    out = []\n    out += stroki_peredelki()\n') == {'stroki_peredelki'}


def test_proverka_molchit_na_celom_fajle():
    src = 'import os\nK = 1\ndef f(a):\n    def g():\n        return a, K, len(os.sep)\n    return [g() for _ in range(a)]\ndef main():\n    f(K)\n'
    assert neopredelennye(src) == set()


@pytest.mark.skipif(not os.path.exists(SHABLON), reason='нет obhod-shablon на этой машине')
def test_v_zhivom_shablone_vse_opredeleno():
    with open(SHABLON, encoding='utf-8') as f:
        assert neopredelennye(f.read()) == set()
