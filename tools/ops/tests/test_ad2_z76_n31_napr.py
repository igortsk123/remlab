"""Z76-n31 (директор 27.12): в выпуске AD2 по направлению «покраска» «👷 router — 1», а красят окна algor remlab-a3/a5/a6/a7.
Причина 1 — rabochie_uzel.SHAPKA не знала нынешнюю шапку брифа директора «[директор → a1] Z167-n24 · …» (и окна aN/dN algor): вид 'papka' без номера,
lenta() приписывала окну номер ЧУЖОЙ задачи по папке из реестра. Причина 2 — iz_zhurnala_naznach при будильнике vkl брала Z, известную журналу, ТОЛЬКО из журнала
({Z167: {router: 1}}), окна той же Z на других машинах выбрасывались.
Здесь: разбор шапок (новые и старые формы) · lenta · объединение журнала и окон · сквозная сборка выпуска → строки направления по машинам."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, at  # noqa: E402  (AD2_BEZ_SETI, путь к ad2)
import nablyudeniya as nab  # noqa: E402,F401  (кладёт tools/direktor в путь — zhurnal_zadach оттуда)
import rabochie as R  # noqa: E402
import rabochie_uzel as U  # noqa: E402
import zhurnal_zadach as ZZ  # noqa: E402


# ── шапки: poruchenie() ──

def test_a_shapka_direktora_s_nomerom_brif_novoj_zadachi():
    assert U.poruchenie('[директор → a1] Z167-n24 · сделай правку') == ['brif', 'Z167', []]
    assert U.poruchenie('[директор -> d1] Z171 · задача') == ['brif', 'Z171', []]                  # стрелка латиницей
    assert U.poruchenie('[директор→a2] Z5 · без пробелов') == ['brif', 'Z5', []]


def test_a_shapka_direktora_bez_nomera_slovo_prezhnej_zadachi():
    assert U.poruchenie('[директор → a3] спасибо, дальше') == ['slovo', None, []]
    assert U.poruchenie('[директор → a3] ответ: Z167 дальше по плану') == ['slovo', None, []]    # номер не сразу за шапкой (до «:») — не новая задача


def test_a_rol_priyomka_i_pomoshch_pod_shapkoj_direktora():
    assert U.poruchenie('[директор → a4] Z171 · приёмка коммита')[0] == 'rol'
    assert U.poruchenie('[директор → a4] Z171 · помощь по тестам')[0] == 'rol'
    assert U.poruchenie('[директор → a4] Z171 · сделай, помощи не ждём')[0] == 'brif'            # «помощи» в теме — не роль (как у старых шапок)


@pytest.mark.parametrize('tekst, ozhid', [
    ('[рабочий 2 router] Z5 · сделай', ['brif', 'Z5', []]),
    ('[c6 pakardev] Z9 · сделай', ['brif', 'Z9', []]),
    ('[р3 common] Z7 · сделай', ['brif', 'Z7', []]),
    ('[rab2 pakardev] Z8 · сделай', ['brif', 'Z8', []]),
    ('[директор] стоп', ['slovo', None, []]),
    ('[директор] Z5 · продолжай', ['slovo', 'Z5', []]),                                          # простое «[директор]» — слово, даже с номером (как было)
    ('[a3 algor] Z167 · сделай', ['brif', 'Z167', []]),                                          # окна aN/dN algor
    ('[d1 algor] Z167 · сделай', ['brif', 'Z167', []]),
    ('[рабочий 2 router] Z5 · приёмка', ['rol', 'Z5', []]),
    ('просто текст', None),
])
def test_a_starye_formy_kak_ranshe(tekst, ozhid):
    assert U.poruchenie(tekst) == ozhid


def test_a_gruppy_shapki_ne_sdvinulis():
    m = U.SHAPKA_Z.search('[директор → a1] Z167-n24 · x')
    assert m[2] == '167' and m[1] == 'директор → a1'


def test_a_golova_pre_otsev_propuskaet_novye_shapki():
    for s in ('[директор → a1] Z1', '[a3 algor] Z1', '[d1 algor] Z1', '[r12 router] Z1', '[c6 pakardev] Z1', '[р3 common] Z1', '[с6 common] Z1'):
        assert U.GOLOVA_PRE.search(s.encode()), s
    assert not U.GOLOVA_PRE.search('просто текст без шапки'.encode())


def test_a_proverit_poruchenie_shapka_direktora_s_nomerom_brif():
    import poruchenie as P
    P.proverit_poruchenie('[директор → a1] Z167-n24 · сделай', 'Z167')                            # раньше «бриф без шапки»
    P.proverit_poruchenie('[директор → a3] спасибо, дальше', novoe=False)                         # слово директора окну идущей задачи — проходит, как «[директор] …»
    P.proverit_poruchenie('[директор] стоп', novoe=False)
    with pytest.raises(Exception):
        P.proverit_poruchenie('[директор → a1] без номера', novoe=True)


def test_a_povtor_stop_pod_shapkoj_direktora_s_strelkoj(tmp_path):
    """rabochie_povtor_uzel: «[директор → окно] стоп» — слово директора (событие «стоп»), а «[директор → окно] Zn · …» — бриф, не стоп."""
    import json
    src = os.path.join(os.path.dirname(R.__file__), 'rabochie_povtor_uzel.py')
    ns = {'UZEL': open(os.path.join(os.path.dirname(R.__file__), 'rabochie_uzel.py'), encoding='utf-8').read(), '__name__': 'povtor_test'}
    exec(compile(open(src, encoding='utf-8').read(), src, 'exec'), ns)      # noqa: S102 — код узла, как его запускает rabochie_povtor
    f = tmp_path / 's.jsonl'
    teksty = ['[директор → a3] стоп, до утра', '[директор → a3] Z167 · стоп-кадр задачи', '[директор] стоп', 'обычный ответ']
    f.write_text('\n'.join(json.dumps({'type': 'user', 'timestamp': f'2026-12-27T10:0{k}:00Z', 'message': {'content': t}}) for k, t in enumerate(teksty)), encoding='utf-8')
    v = [e for e in ns['sessiya'](str(f), '2026-12-27T00:00:00Z', '2026-12-27T23:00:00Z')['sob'] if e[1] == 'v']
    assert [(e[3], e[4]) for e in v] == [(1, 1), (0, 0), (1, 1), (0, 0)]       # (стоп, директор)


# ── lenta ──

def test_b_lenta_brif_direktora_posle_papki_menyaet_zadachu_okna():
    papki = {'T-20261226-pyatna': 'Z163'}                                                         # реестр: у папки — Z163 (прежняя задача окна)
    texty = [('2026-12-27T10:00:00Z', 'начни с ~/remlab-logs/T-20261226-pyatna/brif.md'),
             ('2026-12-27T11:00:00Z', '[директор → a6] Z167-n20 · покраска, читай ~/remlab-logs/T-20261226-pyatna/brif.md')]
    poruch = [[ts] + U.poruchenie(t) for ts, t in texty]
    len_ = R.lenta(poruch, papki)
    assert R.zadacha_v(len_, '2026-12-27T10:30:00Z')[0] == 'Z163'
    assert R.zadacha_v(len_, '2026-12-27T11:30:00Z') == ('Z167', 'nomer')                         # было: Z163 по папке


def test_b_lenta_slovo_direktora_bez_nomera_ne_menyaet_zadachu():
    poruch = [['2026-12-27T10:00:00Z'] + U.poruchenie('[директор → a6] Z167-n20 · бриф'),
              ['2026-12-27T11:00:00Z'] + U.poruchenie('[директор → a6] спасибо, дальше')]
    assert R.zadacha_v(R.lenta(poruch, {}), '2026-12-27T11:30:00Z') == ('Z167', 'prezhnee')


# ── журнал и окна ──

class _Zh:
    """Подмена zhurnal_zadach.sostoyanie: журнал знает Z167 — окно router/r13, статус ХОД."""
    @staticmethod
    def sostoyanie(d=None):
        return {'z': {'Z167': dict(status='HOD', okno='router/r13', ts='2026-12-27T10:00:00Z', prover_do=None),
                      'Z200': dict(status='ZAKRYTA', okno='common/рабочий 1', ts='2026-12-27T09:00:00Z', prover_do=None)}, 'dt_h': {}}, None


@pytest.fixture
def zhurnal(monkeypatch):
    monkeypatch.setattr(ZZ, 'sostoyanie', _Zh.sostoyanie)


def test_v_zhurnal_i_okna_ob_edinyayutsya(zhurnal):
    naz, _ = R.iz_zhurnala_naznach({'Z167': {'algor': 4}}, {})
    assert naz == {'Z167': {'router': 1, 'algor': 4}}                                             # было {Z167: {router: 1}}


def test_v_po_mashine_max_zhurnal_okna(zhurnal):
    naz, _ = R.iz_zhurnala_naznach({'Z167': {'router': 3, 'algor': 4}}, {})
    assert naz == {'Z167': {'router': 3, 'algor': 4}}                                             # окон на машине журнала больше, чем 1 — берётся большее
    naz, _ = R.iz_zhurnala_naznach({'Z167': {'router': 0}}, {})
    assert naz == {'Z167': {'router': 1}}                                                         # машина журнала — не меньше 1


def test_v_neizvestnaya_zhurnalu_z_kak_ranshe_i_zakrytaya_ne_idet(zhurnal):
    naz, _ = R.iz_zhurnala_naznach({'Z167': {'algor': 4}, 'Z300': {'common': 2}, 'Z200': {'common': 1}}, {})
    assert naz == {'Z167': {'router': 1, 'algor': 4}, 'Z300': {'common': 2}}                      # Z300 журналу неизвестна — окна; Z200 закрыта — как было, не оживает


# ── сквозное: окна → выпуск → строки направления ──

def ek(**k):
    return dict(dict(dialog=False, limit=False, pusto=False, esc=False), **k)


def okno(panel, imya, tekst_brifa, status='busy'):
    zapis = dict(poruch=[['t'] + U.poruchenie(tekst_brifa)], sob=[], vvod_ts=None, vopros_ts=None, otvet_ts=None, otvet_vopros=None, poz=100, propusk=False)
    return dict(panel=panel, okno=imya, sessiya='s1', status=status, status_ms=None, ekran=ek(), zapis=zapis)


def test_g_skvoznoj_pokraska_algor_4_i_router_1(tmp_path, monkeypatch, zhurnal):
    import json
    import store as s
    import svodka_shablon as shb
    f = tmp_path / 'rezhimy.json'
    f.write_text(json.dumps({'workers_v2': 'vkl'}), encoding='utf-8')
    monkeypatch.setenv('AD2_REZHIMY', str(f))
    monkeypatch.delenv('AD2_RABOCHIE', raising=False)
    monkeypatch.setattr(R, 'budilnik_vkl', lambda: True)
    akt, _ = aktivnaya(tmp_path, pokazano='')
    now = at('12:00')
    brif = '[директор → {}] Z167-n24 · покраска · читай ~/remlab-logs/T-20261226-pyatna/brif.md'
    otv = {'algor': dict(okna=[okno(f'%{n}', f'remlab-a{n}', brif.format(f'a{n}')) for n in (3, 5, 6, 7)], zhurnal=dict(est=True, sob=[], poz=0, propusk=False), oshibki=[]),
           'router': dict(okna=[okno('%1', 'r13', '[рабочий 13 router] Z167-r13-1 · покраска')], zhurnal=dict(est=True, sob=[], poz=0, propusk=False), oshibki=[])}
    R.obhod(str(akt), now, otvety=otv)
    d = R.dlya_svodki(str(akt), now)
    assert d['naznach'] == {'Z167': {'algor': 4, 'router': 1}}
    monkeypatch.setattr(shb, 'tsikl', lambda c, now: (None, True))
    with s.tx(str(akt), True) as c:
        assert shb.rabotniki_napravleniya(c, now, ['Z167']) == {'algor': 4, 'router': 1}
