"""Z180-ochered-s53 (r14): доработка автоприёма s46 — 5 дефектов аудита Астры (§2) + разделение «проверена, можно вливать» / «принята» + периодический запуск в обходе.
(1) независимость проверяющего: не исполнитель задачи (все, имена нормализованы); (2) гонка: версия/вердикт/CR/статус перечитываются в транзакции prinyat; (3) точная версия сдачи и полный SHA;
(4) свежая база (fetch) и CI на потомке в истории main; неизвестный CI — не принимать; (5) обход: ключ выкл — ничего, ключ вкл — принимает; (6) gotova: событие один раз, задача не принята.
git/gh — подставной Okr/_ssh; боевая очередь не трогается (OCHERED_DB)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import avtopriem as A  # noqa: E402
import obhod_rabochie as O  # noqa: E402

SHA = '19982c1b888e83d5d654b154a792a07aa486f088'
MAIN = 'e98ce3b16efb26cead7251dc93237f06b035dbd1'
SHA2 = '19982c1b888e83d5d654b154a792a07aa486f099'      # другой коммит с тем же началом (короткий SHA неоднозначен)


class Okr:
    def __init__(self, predok=True, ci=True, fetch=True, polnye=None, pered_ci=None):
        self.p, self.g, self.f, self.pol, self.pered_ci, self.vyzovy = predok, ci, fetch, polnye, pered_ci, []

    def obnovit(self):
        self.vyzovy.append('fetch')
        return self.f

    def polnyj(self, shas):
        if self.pol is not None:
            return {s: self.pol.get(s) for s in shas}
        return {s: next((f for f in (SHA, MAIN) if f.startswith(s)), None) for s in shas}

    def predok(self, shas):
        self.vyzovy.append('predok')
        return {s: self.p for s in shas}

    def ci(self, shas):
        self.vyzovy.append('ci')
        if self.pered_ci:
            self.pered_ci()      # между проверкой git/CI и принятием в базе что-то меняется (гонка)
        return {s: self.g for s in shas}


@pytest.fixture(autouse=True)
def sreda(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('AVTOPRIEM_KLYUCH', str(tmp_path / 'klyuch'))


def _sdana(c, z='Z1', tekst=f'СДАНО коммит {SHA}', kto='a1', ot=1000):
    Q.dobavit(c, z, 1, kto='c2', tekst='суть', teper=ot)
    Q.vzyat_z(c, kto, z, teper=ot + 100)
    Q.sdat(c, z, kto, tekst, teper=ot + 200)


def _s5(c, z='Z1', itog='PASS', sha=SHA, kto='b2', versiya=None):
    v = Q._versiya_sdachi(c, z)[0] if versiya is None else versiya
    c.execute("INSERT INTO priemka_proverka (z, versiya, proveryayushchij, vzyata_t, priznak_t, status, zakryta_t, verdikt) VALUES (?,?,?,?,?,'zakryta',?,?)",
              (z, v, kto, 1, 1, 2, json.dumps(dict(itog=itog, sha=sha, punkty={}, prichina='x'))))


def _sost(c, z):
    return c.execute('SELECT sost FROM zadachi WHERE z=?', (z,)).fetchone()['sost']


def _r(c, okr=None, z='Z1'):
    return {d['z']: d for d in A.razbor(c, okr or Okr())}[z]


# ---- (1) независимость проверяющего ---------------------------------------------------------------------------------------------------------------------------------

def test_avtor_sam_sebe_ne_prinimat():
    c = Q.otkryt()
    _sdana(c, kto='a1')
    _s5(c, kto='a1')
    d = _r(c)
    assert d['reshenie'] == 'vedushchij' and 'не независимым' in d['prichina'] and 'a1' in d['prichina']


@pytest.mark.parametrize('imya', ['A1', 'remlab-a1', 'work:remlab-a1'])
def test_avtor_pod_drugim_napisaniem_ne_nezavisim(imya):
    c = Q.otkryt()
    _sdana(c, kto='a1')
    _s5(c, kto=imya)
    assert _r(c)['reshenie'] == 'vedushchij'


def test_ranshe_brav_zadachu_ne_nezavisim():
    """a2 брал Z1 до возврата (соисполнитель по журналу), сдал a1 — вердикт a2 независимым не считается; вердикт чужого b2 — да."""
    c = Q.otkryt()
    Q.dobavit(c, 'Z1', 1, kto='c2', tekst='суть', teper=1000)
    Q.vzyat_z(c, 'a2', 'Z1', teper=1100)
    Q.osvobodit(c, 'Z1', 'a2', 'не успел', teper=1150)
    Q.vzyat_z(c, 'a1', 'Z1', teper=1200)
    Q.sdat(c, 'Z1', 'a1', f'СДАНО коммит {SHA}', teper=1300)
    _s5(c, kto='a2')
    assert _r(c)['reshenie'] == 'vedushchij'
    _s5(c, kto='b2')      # второй PASS — независимого
    assert _r(c)['reshenie'] == 'prinyat'


def test_pass_nezavisimogo_i_neodnogo_avtora_hvatit():
    c = Q.otkryt()
    _sdana(c, kto='a1')
    _s5(c, kto='a1')
    _s5(c, kto='b2')
    d = _r(c)
    assert d['reshenie'] == 'prinyat' and d['istochnik'] == 'проверка b2'


def test_proveryayushchij_bez_imeni_ne_nezavisim():
    c = Q.otkryt()
    _sdana(c)
    _s5(c, kto='')
    assert _r(c)['reshenie'] == 'vedushchij'


# ---- (2) гонка ---------------------------------------------------------------------------------------------------------------------------------------------------

def test_gonka_pozdnij_cr_mezhdu_git_i_prinyatiem():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    A.klyuch_postavit(True)
    propusk = []
    pr = A.primenit(c, Okr(pered_ci=lambda: _s5(c, itog='CHANGES', kto='b3')), propushcheno=propusk)
    assert pr == [] and _sost(c, 'Z1') == 'na_priemke'
    assert [d['z'] for d in propusk] == ['Z1'] and 'изменились версия сдачи, вердикты' in propusk[0]['prichina']
    assert c.execute("SELECT COUNT(*) AS n FROM sobytiya WHERE z='Z1' AND dejstvie='prinyata'").fetchone()['n'] == 0


def test_gonka_novaya_versiya_sdachi_mezhdu_git_i_prinyatiem():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    A.klyuch_postavit(True)

    def vernuli_i_sdali_zanovo():
        Q.vernut(c, 'Z1', 'c1', 'доработать', teper=1500)
        Q.vzyat_z(c, 'a1', 'Z1', teper=1600)
        Q.sdat(c, 'Z1', 'a1', f'СДАНО повторно коммит {SHA}', teper=1700)
    propusk = []
    assert A.primenit(c, Okr(pered_ci=vernuli_i_sdali_zanovo), propushcheno=propusk) == [] and _sost(c, 'Z1') == 'na_priemke' and len(propusk) == 1


def test_gonka_izmenilsya_nabor_verdiktov_strogo_otkaz():
    """Пока шли git/CI, пришёл ещё один PASS (CR нет, версия та же): набор вердиктов не равен снимку разбора — осторожно не принимаем, следующий круг обхода разберёт заново."""
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    A.klyuch_postavit(True)
    propusk = []
    assert A.primenit(c, Okr(pered_ci=lambda: _s5(c, kto='b3')), propushcheno=propusk) == [] and _sost(c, 'Z1') == 'na_priemke' and len(propusk) == 1
    assert [d['z'] for d in A.primenit(c, Okr())] == ['Z1'] and _sost(c, 'Z1') == 'prinyata'      # на следующем круге принимается


def test_gonka_zadacha_uzhe_ne_na_priemke():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    A.klyuch_postavit(True)
    pr = A.primenit(c, Okr(pered_ci=lambda: Q.vernut(c, 'Z1', 'c1', 'вернули', teper=1500)))
    assert pr == [] and _sost(c, 'Z1') != 'prinyata'


def test_bez_gonki_prinimaet_i_proverka_vnutri_tranzakcii():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    A.klyuch_postavit(True)
    vidno = []
    nast = Q.prinyat

    def obertka(c_, z, kto, teper=None, proverka=None):
        vidno.append(proverka is not None)
        return nast(c_, z, kto, teper=teper, proverka=proverka)
    Q.prinyat = obertka
    try:
        pr = A.primenit(c, Okr())
    finally:
        Q.prinyat = nast
    assert [d['z'] for d in pr] == ['Z1'] and vidno == [True] and _sost(c, 'Z1') == 'prinyata'


def test_prinyat_proverka_otkazyvaet_otkat():
    c = Q.otkryt()
    _sdana(c)

    def net(c_, r):
        raise Q.OcheredError('нет')
    with pytest.raises(Q.OcheredError):
        Q.prinyat(c, 'Z1', 'c1', proverka=net)
    assert _sost(c, 'Z1') == 'na_priemke'
    Q.prinyat(c, 'Z1', 'c1')      # без проверки — как раньше
    assert _sost(c, 'Z1') == 'prinyata'


# ---- (3) точная версия и полный SHA ---------------------------------------------------------------------------------------------------------------------------------

def test_versiya_proverki_tolko_tochnaya():
    c = Q.otkryt()
    _sdana(c)
    _s5(c, versiya=Q._versiya_sdachi(c, 'Z1')[0] + 1)      # «≥» раньше принимало такую
    d = _r(c)
    assert d['reshenie'] == 'zhdet' and 'прошлую версию' in d['prichina']      # проверка «следующей» версии за актуальную не считается


def test_polnyj_sha_v_stroke_i_neodnoznachnyj_korotkij_otkaz():
    c = Q.otkryt()
    _sdana(c, tekst=f'СДАНО коммит {SHA[:8]}')
    _s5(c, sha=SHA[:10])
    d = _r(c)      # короткий приведён к полному
    assert d['reshenie'] == 'prinyat' and d['sha'] == SHA and A.stroka_prinyatiya(d).endswith(SHA)
    d2 = _r(c, Okr(polnye={}))      # неоднозначный/неизвестный — не принимать
    assert d2['reshenie'] == 'vedushchij' and 'не привести к полному' in d2['prichina']


def test_sha_sdachi_i_verdikta_raznye_polnye_kommity():
    c = Q.otkryt()
    _sdana(c, tekst=f'СДАНО коммит {SHA[:9]}')
    _s5(c, sha=SHA[:9])
    d = _r(c, Okr(polnye={SHA[:9]: SHA}))
    assert d['reshenie'] == 'prinyat'
    c2 = Q.otkryt(os.environ['OCHERED_DB'] + '2')
    _sdana(c2, tekst=f'СДАНО коммит {SHA[:9]}')
    _s5(c2, sha=SHA2)      # одно начало (≥ 7 знаков), но на pakardev это два разных коммита
    assert _r(c2, Okr(polnye={SHA[:9]: SHA, SHA2: SHA2}))['reshenie'] == 'vedushchij'


def test_s3_priemka_zavedena_do_novoj_sdachi_ne_aktualna():
    """Приёмка заведена на v1, Z1 вернули и сдали v2, приёмку сдали PASS уже после v2: она проверяла (могла проверять) v1 — на v2 вердикта нет."""
    c = Q.otkryt()
    _sdana(c)
    pz = 'Z1-priemka'
    Q.dobavit(c, pz, 1, kto='obhod', tekst='[приёмка] принять Z1', teper=1300)
    Q.vernut(c, 'Z1', 'c1', 'доработать', teper=1400)
    Q.vzyat_z(c, 'a1', 'Z1', teper=1500)
    Q.sdat(c, 'Z1', 'a1', f'СДАНО повторно коммит {SHA}', teper=1600)
    Q.vzyat_z(c, 'b3', pz, teper=1700)
    Q.sdat(c, pz, 'b3', f'PASS: проверено на {SHA[:9]}', teper=1800)
    d = _r(c)
    assert d['reshenie'] == 'zhdet' and 'прошлую версию' in d['prichina']


# ---- (4) свежая база, CI -------------------------------------------------------------------------------------------------------------------------------------------

def test_fetch_ne_udalsya_ne_prinimat():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    okr = Okr(fetch=False)
    d = _r(c, okr)
    assert d['reshenie'] == 'vedushchij' and 'git fetch' in d['prichina'] and okr.vyzovy == ['fetch']


def test_fetch_pered_predkom_i_ci():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    okr = Okr()
    _r(c, okr)
    assert okr.vyzovy == ['fetch', 'predok', 'ci']


def test_sha_net_v_repozitorii_pakardev():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    d = _r(c, Okr(predok='net'))
    assert d['reshenie'] == 'vedushchij' and 'нет в репозитории' in d['prichina']


def test_ci_neizvestnyj_ne_prinimat():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    d = _r(c, Okr(ci=None))
    assert d['reshenie'] == 'vedushchij' and 'не удалось проверить CI' in d['prichina']


class _Ssh(A.Udalennoe):
    """Подставной ssh: пары (команда → (rc, вывод)) по порядку вызовов."""

    def __init__(self, otvety):
        super().__init__()
        self.otvety, self.skripty = list(otvety), []

    def _ssh(self, skript):
        self.skripty.append(skript)
        return self.otvety.pop(0)


H1, H2, H3 = 'a' * 40, 'b' * 40, 'c' * 40


def _ci(runs, pary):
    return _Ssh([(0, json.dumps(runs)), (0, '\n'.join(pary))]).ci([SHA])[SHA]


def test_ci_zelenyj_na_potomke_v_istorii_main():
    assert _ci([dict(headSha=H1, conclusion='success', status='completed')], [f'{SHA} {H1}']) is True


def test_ci_zelenyj_no_ne_potomok_v_istorii_main_neizvestno():
    """Зелёный прогон есть, но его коммит не потомок SHA / не лежит в origin/main (другая ветка) — на потомке прогона нет."""
    assert _ci([dict(headSha=H1, conclusion='success', status='completed')], []) is None


def test_ci_krasnyj_i_idyot():
    assert _ci([dict(headSha=H1, conclusion='failure', status='completed')], [f'{SHA} {H1}']) is False
    assert _ci([dict(headSha=H1, conclusion='', status='in_progress')], [f'{SHA} {H1}']) is None
    assert _ci([dict(headSha=H1, conclusion='failure', status='completed'), dict(headSha=H2, conclusion='success', status='completed')], [f'{SHA} {H1}', f'{SHA} {H2}']) is True


def test_ci_gh_ne_otvetil_ili_pusto():
    assert _Ssh([(1, '')]).ci([SHA]) == {SHA: None}
    assert _Ssh([(0, 'не json')]).ci([SHA]) == {SHA: None}
    assert _Ssh([(0, '[]')]).ci([SHA]) == {SHA: None}
    assert _Ssh([(0, json.dumps([dict(headSha=H1, conclusion='success', status='completed')])), (255, '')]).ci([SHA]) == {SHA: None}


def test_udalennoe_obnovit_polnyj_predok_razbor_vyvoda():
    assert _Ssh([(0, '')]).obnovit() is True and _Ssh([(128, '')]).obnovit() is False
    assert _Ssh([(0, f'{SHA[:9]} {SHA}\nabcdef1 -\n')]).polnyj([SHA[:9], 'abcdef1']) == {SHA[:9]: SHA, 'abcdef1': None}
    assert _Ssh([(0, f'{SHA} 1\n{MAIN} 0\n{H1} n\n')]).predok([SHA, MAIN, H1]) == {SHA: True, MAIN: False, H1: 'net'}
    ssh = _Ssh([(0, '')])
    ssh.obnovit()
    assert 'git fetch -q origin main' in ssh.skripty[0]


# ---- (5) «проверена, можно вливать» ≠ «принята» ------------------------------------------------------------------------------------------------------------------

def test_gotova_ne_prinyata_sobytie_odin_raz():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    d = _r(c, Okr(predok=False))
    assert d['reshenie'] == 'gotova' and d['sha'] == SHA
    A.klyuch_postavit(True)
    otm = []
    assert A.primenit(c, Okr(predok=False), otmecheno=otm) == [] and [x['z'] for x in otm] == ['Z1'] and _sost(c, 'Z1') == 'na_priemke'
    otm2 = []
    A.primenit(c, Okr(predok=False), otmecheno=otm2)
    assert otm2 == [] and c.execute("SELECT COUNT(*) AS n FROM sobytiya WHERE z='Z1' AND dejstvie=?", (A.DEJSTVIE_GOTOVA,)).fetchone()['n'] == 1
    A.primenit(c, Okr())      # влили, CI зелёный — теперь принята
    assert _sost(c, 'Z1') == 'prinyata'


def test_cli_suho_pokazyvaet_gotovu(monkeypatch, capsys):
    monkeypatch.setattr(A, 'Udalennoe', lambda: Okr(predok=False))
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    assert Q.main(['avtopriem']) == 0
    out = capsys.readouterr().out
    assert 'проверены, ждут вливания 1' in out and 'готова к вливанию: Z1' in out and _sost(c, 'Z1') == 'na_priemke'
    assert c.execute("SELECT COUNT(*) AS n FROM sobytiya WHERE dejstvie=?", (A.DEJSTVIE_GOTOVA,)).fetchone()['n'] == 0      # сухой режим ничего не пишет


# ---- (6) обход ---------------------------------------------------------------------------------------------------------------------------------------------------

def test_obhod_klyuch_vykl_nichego_ne_delaet():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    okr = Okr()
    assert O.avtopriem_obhoda(1700, okr=okr) == ([], None) and okr.vyzovy == [] and _sost(c, 'Z1') == 'na_priemke'      # даже по ssh не ходит


def test_obhod_suho_nichego_ne_delaet_dazhe_s_klyuchom():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    A.klyuch_postavit(True)
    assert O.avtopriem_obhoda(1700, suho=True, okr=Okr()) == ([], None) and _sost(c, 'Z1') == 'na_priemke'


def test_obhod_klyuch_vkl_prinimaet_i_pishet_stroku():
    c = Q.otkryt()
    _sdana(c, 'Z1')
    _s5(c, 'Z1')
    _sdana(c, 'Z2', ot=2000)
    _s5(c, 'Z2', kto='a1')      # Z2 проверил автор — не принять
    A.klyuch_postavit(True)
    rows, osh = O.avtopriem_obhoda(3000, okr=Okr())
    assert osh is None and rows == [f'автоприём Z1 по PASS проверка b2, SHA {SHA}']
    assert _sost(c, 'Z1') == 'prinyata' and _sost(c, 'Z2') == 'na_priemke'


def test_obhod_sboj_ssh_v_stroku_ne_padaet():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    A.klyuch_postavit(True)

    class Slomano(Okr):
        def obnovit(self):
            raise RuntimeError('ssh упал')
    rows, osh = O.avtopriem_obhoda(3000, okr=Slomano())
    assert rows == [] and 'RuntimeError' in osh and _sost(c, 'Z1') == 'na_priemke'
