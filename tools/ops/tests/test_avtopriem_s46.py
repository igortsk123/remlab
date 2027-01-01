"""Z180-ochered-s46 (c7): автопринятие по PASS — prinyat кодом только когда сходятся ВСЕ условия: (1) вердикт PASS актуальной версии сдачи (s5 или s3), (2) SHA из записи сдачи — предок origin/main,
(3) тот же SHA в вердикте, (4) CI gate на SHA или потомке зелёный; иначе «нужен ведущий: причина». Ключ выкл по умолчанию. git/gh — подставной Okr; боевая очередь не трогается (OCHERED_DB)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import avtopriem as A  # noqa: E402

SHA = '19982c1b888e83d5d654b154a792a07aa486f088'
MAIN = 'e98ce3b16efb26cead7251dc93237f06b035dbd1'


class Okr:
    def __init__(self, predok=True, ci=True):
        self.p, self.g, self.vyzovy = predok, ci, []

    def predok(self, shas):
        self.vyzovy.append(('predok', list(shas)))
        return {s: self.p for s in shas}

    def ci(self, shas):
        self.vyzovy.append(('ci', list(shas)))
        return {s: self.g for s in shas}

    def obnovit(self):      # s53: fetch origin/main
        return True

    def polnyj(self, shas):      # s53: короткий SHA → полный из известных
        return {s: next((f for f in (SHA, MAIN) if f.startswith(s)), None) for s in shas}


@pytest.fixture(autouse=True)
def sreda(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('AVTOPRIEM_KLYUCH', str(tmp_path / 'klyuch'))


def _sdana(c, z='Z1', tekst=f'СДАНО коммит {SHA}', kto='a1', ot=1000):
    Q.dobavit(c, z, 1, kto='c2', tekst='суть', teper=ot)
    Q.vzyat_z(c, kto, z, teper=ot + 100)
    Q.sdat(c, z, kto, tekst, teper=ot + 200)


def _s5(c, z='Z1', itog='PASS', sha=SHA, versiya=None):
    v = Q._versiya_sdachi(c, z)[0] if versiya is None else versiya
    c.execute("INSERT INTO priemka_proverka (z, versiya, proveryayushchij, vzyata_t, priznak_t, status, zakryta_t, verdikt) VALUES (?,?,?,?,?,'zakryta',?,?)",
              (z, v, 'b2', 1, 1, 2, json.dumps(dict(itog=itog, sha=sha, punkty={}, prichina='x'))))


def _s3(c, z='Z1', rezultat=f'PASS: проверено на {SHA[:9]}', kto='b3'):
    pz = z + '-priemka'
    Q.dobavit(c, pz, 1, kto='obhod', tekst=f'[приёмка] принять {z}', teper=1300)
    if not Q.vzyat_z(c, kto, pz, teper=1400):
        # Z3560: карточку версии, у которой уже есть проверка старым путём (s5), vzyat_z не выдаёт; в живой очереди такие пары остались с прежних дней,
        # а этот тест проверяет, что автоприём такую карточку не разбирает. Выдаём напрямую — и только по этой причине отказа.
        assert Q.proverka_starym_putem_dlya_karty(c, pz), pz      # иная причина отказа — настоящая ошибка теста
        assert Q._vzyat_stroku(c, kto, Q._zadacha(c, pz)['id'], 1400) == 1
    Q.sdat(c, pz, kto, rezultat, teper=1500)
    return pz


def _sost(c, z):
    return c.execute('SELECT sost FROM zadachi WHERE z=?', (z,)).fetchone()['sost']


def _r(c, okr=None, z='Z1'):
    return {d['z']: d for d in A.razbor(c, okr or Okr())}[z]


# ---- (а) принят ----------------------------------------------------------------------------------------------------------------------------------------------------

def test_prinyat_po_pass_s5_i_stroka_hod():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    d = _r(c)
    assert d['reshenie'] == 'prinyat' and d['sha'] == SHA and A.stroka_prinyatiya(d) == f'автоприём Z1 по PASS проверка b2, SHA {SHA}'


def test_prinyat_po_pass_s3_i_priemka_zakryta():
    c = Q.otkryt()
    _sdana(c)
    pz = _s3(c)
    A.klyuch_postavit(True)
    pr = A.primenit(c, Okr())
    assert [d['z'] for d in pr] == ['Z1'] and A.stroka_prinyatiya(pr[0]) == f'автоприём Z1 по PASS Z1-priemka, SHA {SHA}'
    assert _sost(c, 'Z1') == 'prinyata' and _sost(c, pz) == 'prinyata'      # основа принята кодом, её приёмку закрыл prinyat (s46b)
    assert c.execute("SELECT kto FROM sobytiya WHERE z='Z1' AND dejstvie='prinyata'").fetchone()['kto'] == 'avtopriem'


def test_korotkij_sha_verdikta_sovmestim():
    c = Q.otkryt()
    _sdana(c)
    _s5(c, sha=SHA[:8])
    assert _r(c)['reshenie'] == 'prinyat'


def test_sha_iz_zapisi_sdachi():
    assert A.sha_sdachi(f'сделано, SHA {SHA[:10]}') == (SHA[:10], '')
    assert A.sha_sdachi(f'готово {SHA[:10]} вот')[0] == SHA[:10]      # единственный hex-токен с буквой и цифрой
    assert A.sha_sdachi('готово, SHA не указан')[0] is None
    assert A.sha_sdachi(f'коммит {SHA[:9]} и коммит {MAIN[:9]}')[0] is None and 'несколько' in A.sha_sdachi(f'коммит {SHA[:9]} и коммит {MAIN[:9]}')[1]
    assert A.sha_sdachi(f'коммит {SHA[:9]}, SHA {SHA}')[0] == SHA      # короткая и длинная запись одного коммита — один SHA


# ---- (б) SHA сдачи не в main ----------------------------------------------------------------------------------------------------------------------------------------

def test_sha_sdachi_ne_v_main_ne_prinimat():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    d = _r(c, Okr(predok=False))
    assert d['reshenie'] == 'gotova' and 'не предок origin/main' in d['prichina']      # s53: проверена, можно вливать — но не принята
    d2 = _r(c, Okr(predok=None))      # проверить не удалось — тоже не принимать, причина «не удалось»
    assert d2['reshenie'] == 'vedushchij' and 'не удалось проверить, предок' in d2['prichina']


# ---- (в) SHA вердикта ≠ SHA сдачи -------------------------------------------------------------------------------------------------------------------------------------

def test_sha_verdikta_ne_raven_sha_sdachi():
    c = Q.otkryt()
    _sdana(c)
    _s5(c, sha=MAIN)      # «верх main» не годится
    d = _r(c)
    assert d['reshenie'] == 'vedushchij' and 'SHA вердикта' in d['prichina']


def test_s3_pass_bez_sha_ili_s_chuzhim_sha():
    c = Q.otkryt()
    _sdana(c)
    _s3(c, rezultat='PASS: всё хорошо')
    assert _r(c)['reshenie'] == 'vedushchij'
    c2 = Q.otkryt(os.environ['OCHERED_DB'] + '2')
    _sdana(c2)
    _s3(c2, rezultat=f'PASS: проверено на {MAIN[:9]}')
    assert _r(c2)['reshenie'] == 'vedushchij'


# ---- (г) вердикт на прошлую версию ------------------------------------------------------------------------------------------------------------------------------------

def test_verdikt_na_proshluyu_versiyu_s5():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)      # PASS на первую сдачу
    Q.vernut(c, 'Z1', 'c1', 'доработать')
    Q.vzyat_z(c, 'a1', 'Z1', teper=2000)
    Q.sdat(c, 'Z1', 'a1', f'СДАНО повторно коммит {SHA}', teper=2100)
    d = _r(c)
    assert d['reshenie'] == 'zhdet' and 'прошлую версию' in d['prichina']


def test_verdikt_na_proshluyu_versiyu_s3():
    c = Q.otkryt()
    _sdana(c)
    _s3(c)
    Q.vernut(c, 'Z1', 'c1', 'доработать')
    Q.vzyat_z(c, 'a1', 'Z1', teper=2000)
    Q.sdat(c, 'Z1', 'a1', f'СДАНО повторно коммит {SHA}', teper=2100)
    d = _r(c)
    assert d['reshenie'] == 'zhdet' and 'прошлую версию' in d['prichina']


def test_bez_verdikta_zhdet():
    c = Q.otkryt()
    _sdana(c)
    d = _r(c)
    assert d['reshenie'] == 'zhdet' and d['prichina'] == 'вердикта ещё нет'


# ---- (д) CR ---------------------------------------------------------------------------------------------------------------------------------------------------------

def test_cr_ne_prinimat():
    c = Q.otkryt()
    _sdana(c)
    _s5(c, itog='CHANGES')
    assert _r(c)['reshenie'] == 'vedushchij' and 'CHANGES' in _r(c)['prichina']


def test_pass_i_changes_vmeste_ne_prinimat():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    _s5(c, itog='CHANGES')
    assert _r(c)['reshenie'] == 'vedushchij'
    c2 = Q.otkryt(os.environ['OCHERED_DB'] + '2')
    _sdana(c2)
    _s3(c2, rezultat=f'CHANGES REQUIRED: дефект {SHA[:9]}')
    assert _r(c2)['reshenie'] == 'vedushchij'


# ---- CI -------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_ci_ne_zelenyj_ne_prinimat():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    assert _r(c, Okr(ci=False))['reshenie'] == 'vedushchij' and 'CI gate' in _r(c, Okr(ci=False))['prichina']
    d3 = _r(c, Okr(ci=None))
    assert d3['reshenie'] == 'vedushchij' and 'не удалось проверить CI' in d3['prichina']


def test_git_i_ci_zovutsya_tolko_dlya_kandidatov_s_pass():
    c = Q.otkryt()
    _sdana(c)
    okr = Okr()
    A.razbor(c, okr)
    assert okr.vyzovy == []      # вердикта нет — ssh на pakardev не нужен
    _s5(c)
    A.razbor(c, okr)
    assert okr.vyzovy == [('predok', [SHA]), ('ci', [SHA])]


# ---- ключ, режимы, приёмки ------------------------------------------------------------------------------------------------------------------------------------------------

def test_klyuch_vykl_po_umolchaniyu_primenit_otkaz():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    assert not A.klyuch_vkl()
    with pytest.raises(Q.OcheredError, match='выключено'):
        A.primenit(c, Okr())
    assert _sost(c, 'Z1') == 'na_priemke'
    A.klyuch_postavit(True)
    assert A.klyuch_vkl()
    A.klyuch_postavit(False)
    assert not A.klyuch_vkl()


def test_cli_suho_ne_menyaet_i_pokazyvaet_prichiny(monkeypatch, capsys):
    monkeypatch.setattr(A, 'Udalennoe', lambda: Okr())
    c = Q.otkryt()
    _sdana(c, 'Z1')
    _s5(c, 'Z1')
    _sdana(c, 'Z2')
    _s5(c, 'Z2', sha=MAIN)
    _sdana(c, 'Z3')
    A.klyuch_postavit(True)      # даже при включённом ключе без --primenit — сухо
    assert Q.main(['avtopriem']) == 0
    out = capsys.readouterr().out
    assert 'на приёмке основных задач: 3 · можно принять кодом 1 · проверены, ждут вливания 0 · нужен ведущий 1 · ждут вердикта 1 · ключ ВКЛ' in out and 'нужен ведущий: Z2 — SHA вердикта' in out and 'сухо: принял бы Z1' in out
    assert [_sost(c, z) for z in ('Z1', 'Z2', 'Z3')] == ['na_priemke'] * 3


def test_cli_primenit_bez_klyucha_otkaz_s_klyuchom_prinimaet(monkeypatch, capsys):
    monkeypatch.setattr(A, 'Udalennoe', lambda: Okr())
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    assert Q.main(['avtopriem', '--primenit']) == 4 and _sost(c, 'Z1') == 'na_priemke'
    assert Q.main(['avtopriem-klyuch', 'on', '--kto', 'direktor']) == 0 and A.klyuch_vkl()
    capsys.readouterr()
    assert Q.main(['avtopriem', '--primenit']) == 0
    assert f'строка в ХОД: автоприём Z1 по PASS проверка b2, SHA {SHA}' in capsys.readouterr().out and _sost(c, 'Z1') == 'prinyata'


def test_priemki_i_chuzhie_sostoyaniya_ne_razbirayutsya():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    pz = _s3(c)
    rz = {d['z'] for d in A.razbor(c, Okr())}
    assert rz == {'Z1'} and pz not in rz      # «Z1-priemka» автопринятию не подлежит
