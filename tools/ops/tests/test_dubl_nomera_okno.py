"""Z180-ochered-s40: ложный «❗ ДУБЛЬ НОМЕРА» — строка ХОД «[07:00] №228 · №2 c4 → a2: ВЗЯЛ Z163-…» читалась как автор-окно «228» (RE_AVTOR_HOD: «\\W*» съедало «№», [\\w-]+ брало число).
Теперь автор — только окно по маске [a-z]\\d{1,2}(w\\d{1,2})? (как OT_VEDUSHCHEGO), числа после «№» окном не бывают. Только tmp-база, без ssh.
Мутанты: env S40_MUT=1..3 подменяет O.RE_AVTOR_HOD — тест обязан упасть (см. MUTANTY)."""
import datetime as _dt
import os
import re
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

MUTANTY = {
    '1': r'\W*(?:ХОД\W+)?(?:(?:рабочий|ведущий)\W+)?([\w-]+)',                                       # прежнее: «\W*» съедает «№», берётся число
    '2': r'\W*(?:№\s*\d+\W*)*(?:ХОД\W+)?(?:(?:рабочий|ведущий)\W+)?([\w-]+)',                     # «№…» пропускаются, но автор — любое слово
    '3': r'\W*(?:№\s*\d+\W*)*(?:ХОД\W+)?(?:(?:рабочий|ведущий)\W+)?([a-z]\d{1,2}(?:w\d{1,2})?)',    # маска без (?![\w-]): «d1x» и «a4-n3» читаются окном
}
if os.environ.get('S40_MUT'):
    O.RE_AVTOR_HOD = re.compile(MUTANTY[os.environ['S40_MUT']], re.I)

VED = {1: ('router', 'рабочие:r13'), 2: ('algor', 'work:remlab-a2'), 3: ('common', 'common:remlab-c2'), 4: ('common', 'common:remlab-c1'), 5: ('router', 'рабочие:r12'),
       6: ('common', 'common:remlab-c3'), 7: ('algor', 'work:remlab-a5')}
HOD = {'a5': '7', 'a4': '5', 'a3': '7', 'a8': '7', 'd1': '7', 'c4': '2'}


@pytest.fixture(autouse=True)
def okruzhenie(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


@pytest.fixture
def c():
    k = Q.otkryt()
    yield k
    k.close()


def t(chas, minuta):
    return _dt.datetime(2026, 12, 31, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def _zd(hod_tekst, c):
    return O.z_dvazhdy(hod_tekst, VED, HOD, t(7, 10), Q, c)


def _vzyata(c, z, napr, kto):
    Q.dobavit(c, z, napr, kto='x', teper=1000)
    Q.vzyat(c, kto, napr=napr, teper=1100)


def test_nomer_posle_znaka_ne_okno(c):
    _vzyata(c, 'Z163-spisok-na-cheloveka-b', 2, 'c4')      # как в жизни: Z на окне c4 (направление 2); строка c4 → a2 «ВЗЯЛ» — его же
    hod = '[07:00] №228 · №2 c4 → a2: ВЗЯЛ Z163-spisok-na-cheloveka-b · срок 07:30\n'
    assert _zd(hod, c) == []
    assert O.RE_AVTOR_HOD.match(' №228 · №2 c4 → a2: ВЗЯЛ Z1').group(1) == 'c4'
    assert O.RE_AVTOR_HOD.match(' №228 ВЗЯЛ Z1') is None


def test_prezhnie_formy_avtora_ne_izmenilis(c):
    for s, ozh in (('[рабочий d1 algor] Z177-q44', 'd1'), ('ХОД [рабочий d1 algor] Z1', 'd1'), ('[ведущий a5 №7] ВЗЯЛ Z1', 'a5'),
                   ('c4 → a2: ВЗЯЛ Z1', 'c4'), (' a3 ВЗЯЛ Z500', 'a3'), ('[a5w1] Z1', 'a5w1'), ('remlab-a11 ВЗЯЛ Z2', 'remlab-a11')):
        assert O.RE_AVTOR_HOD.match(s).group(1) == ozh, s
    assert O.RE_AVTOR_HOD.match('a4-n3 ВЗЯЛ Z1') is None      # не окно


def test_nastoyashchij_dubl_i_vydacha_kak_ranshe(c):
    _vzyata(c, 'Z500', 5, 'a4')
    r = _zd('[07:06] a3 ВЗЯЛ Z500 (чужая) · срок 08:00\n', c)
    assert [k for k, _ in r] == ['z-dvazhdy a3 Z500']      # настоящий дубль двух окон остался
    r = _zd('[07:06] №228 · №2 c4 → a2: ВЗЯЛ Z500 (чужая)\n', c)
    assert [k for k, _ in r] == ['z-dvazhdy c4 Z500']      # и со «№»: автор c4 — окно, Z у a4, значит дубль про c4, не про «228»
    _vzyata(c, 'Z501', 5, 'a9')
    r = _zd('[07:07] ВЫДАЧА a8: Z501 из очереди\n', c)
    assert [k for k, _ in r] == ['z-dvazhdy a8 Z501']
