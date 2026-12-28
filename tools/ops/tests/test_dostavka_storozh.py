"""Z150-n5: сторож доставки READY → main → стенд (tools/direktor/dostavka_storozh.py) и SHA в очереди пушей (push_ochered.py).
Настоящий git во временном репозитории (origin + копия); hod, очередь и журнал — временные файлы; сеть, CI и push — подставные. Проверяем: искусственно потерянный READY находится;
перезапуск/смена директора не теряют запись; повторная сдача с другим SHA не затирает прежнюю молча; конфликт — сразу; отказ отправки — запись остаётся; «ушло» только если SHA в origin/main;
заголовок коммита доставкой не считается."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools' / 'direktor'))
import dostavka_storozh as DS  # noqa: E402
import push_ochered as PO  # noqa: E402

NOW = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)


def g(cwd, *a):
    return subprocess.run(['git', '-C', str(cwd), *a], capture_output=True, text=True, check=True,
                          env=dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    org = tmp_path / 'origin.git'
    subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(org)], check=True)
    w = tmp_path / 'w'
    subprocess.run(['git', 'clone', '-q', str(org), str(w)], check=True, capture_output=True)
    (w / 'a.txt').write_text('a\n')
    g(w, 'add', '.')
    g(w, 'commit', '-q', '-m', 'база')
    g(w, 'push', '-q', 'origin', 'HEAD:main')
    g(w, 'fetch', '-q', 'origin')
    return w


def kommit(w, imya, tekst, zagolovok):
    (w / imya).write_text(tekst)
    g(w, 'add', '.')
    g(w, 'commit', '-q', '-m', zagolovok)
    return g(w, 'rev-parse', 'HEAD')


def hod_sobytie(sha, z='Z144', minut_nazad=180, tekst='READY'):
    t = NOW - timedelta(minutes=minut_nazad)
    return (t, 'hod.txt', f'Mon 28.12 {t:%H:%M} {z} a1: {tekst} {sha}', [sha], z)


@pytest.fixture(autouse=True)
def _izolyaciya(tmp_path, monkeypatch):
    """Живой журнал, очередь и файл стенда тесты не видят и не пишут."""
    monkeypatch.setenv('DOSTAVKA_ZHURNAL', str(tmp_path / 'zhivoj-dz.json'))
    monkeypatch.setenv('DOSTAVKA_STEND', str(tmp_path / 'net-stenda'))
    monkeypatch.setenv('PUSH_OCHERED', str(tmp_path / 'net-ocheredi.json'))
    monkeypatch.setenv('SDACHI_WT', str(tmp_path / 'net-kopij'))                  # поиск SHA по отдельным копиям — не по живым ~/remlab-wt
    monkeypatch.setenv('DOSTAVKA_STEND_STATE', str(tmp_path / 'net-sostoyaniya'))             # Z150-n7: состояние стенда на диске pakardev тесты не читают
    monkeypatch.setenv('AD2_DOSTAVKA_SVODKA', str(tmp_path / 'blok.json'))


@pytest.fixture
def zh(tmp_path):
    return DS.Zhurnal(str(tmp_path / 'dz.json'))


def pr(zh, repo, hod, now=NOW, **kw):
    return DS.obnovit(zh, repo=str(repo), now=now, hod=hod, ochered=kw.pop('ochered', {}), stend=kw.pop('stend', None), **kw)


def test_poteryannyj_ready_nahoditsya(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: правка «Админ»')
    out = pr(zh, repo, [hod_sobytie(sha)])
    assert any('готово, но не в main' in m and sha[:9] in m for m in out)
    assert DS.stroka_obhoda(zh, NOW).startswith('❗ готово, но не в main: 1 (' + sha[:9])


def test_v_main_ne_trevoga(repo, zh):
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: правка')
    g(repo, 'push', '-q', 'origin', 'HEAD:main')
    g(repo, 'fetch', '-q', 'origin')
    assert pr(zh, repo, [hod_sobytie(sha)]) == []
    assert DS.stroka_obhoda(zh, NOW) == ''


def test_zagolovok_ne_schitaetsya_dostavkoj(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: одинаковый заголовок')
    g(repo, 'checkout', '-q', 'main')
    kommit(repo, 'c.txt', 'c\n', 'Z144: одинаковый заголовок')                    # другой коммит с тем же заголовком — в main
    g(repo, 'push', '-q', 'origin', 'HEAD:main')
    g(repo, 'fetch', '-q', 'origin')
    assert DS.v_main(str(repo), sha) is False


def test_patch_cherry_pick_v_main(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: правка')
    g(repo, 'checkout', '-q', 'main')
    g(repo, 'cherry-pick', sha)
    g(repo, 'push', '-q', 'origin', 'HEAD:main')
    g(repo, 'fetch', '-q', 'origin')
    assert DS.v_main(str(repo), sha) is True


def test_ready_menshe_5_min_molchit_potom_net_ocheredi(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z1')
    ev = [hod_sobytie(sha, minut_nazad=3)]
    assert pr(zh, repo, ev) == []
    out = pr(zh, repo, ev, now=NOW + timedelta(minutes=5))                      # запись помнит первое время READY: прошло 8 мин
    assert len(out) == 1 and 'без очереди' in out[0]


def test_bez_resheniya_15_min_pri_nalichii_ocheredi(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z1')
    och = {sha: ('zhdet', '')}
    ev = [hod_sobytie(sha, minut_nazad=10)]
    assert pr(zh, repo, ev, ochered=och) == []
    out = pr(zh, repo, ev, now=NOW + timedelta(minutes=10), ochered=och)
    assert len(out) == 1 and 'без решения' in out[0]


def test_konflikt_ocheredi_srazu(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z1')
    out = pr(zh, repo, [hod_sobytie(sha, minut_nazad=6)], ochered={sha: ('konflikt', 'rebase с конфликтом')})
    assert any('очередь: konflikt' in m for m in out)


def test_pometka_zamenen_gasit(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z1')
    assert pr(zh, repo, [hod_sobytie(sha)])                                      # сперва тревога
    assert DS.pomet(zh, sha[:9], 'zamenen', 'другим SHA') == sha
    assert DS.stroka_obhoda(zh, NOW) == ''
    assert pr(zh, repo, [hod_sobytie(sha, minut_nazad=600)]) == []


def test_slovo_zamenen_v_stroke_ready(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z1')
    assert pr(zh, repo, [hod_sobytie(sha, tekst='READY (заменён новым)')]) == []


def test_perezapusk_zhurnal_perezhivaet_povtor_ne_chashche_3_ch(repo, tmp_path):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z1')
    put = str(tmp_path / 'dz.json')
    ev = [hod_sobytie(sha)]
    assert DS.obnovit(DS.Zhurnal(put), repo=str(repo), now=NOW, hod=ev, ochered={}, stend=None)
    assert DS.obnovit(DS.Zhurnal(put), repo=str(repo), now=NOW + timedelta(hours=1), hod=ev, ochered={}, stend=None) == []     # «смена директора»: новый объект, тот же файл
    assert DS.obnovit(DS.Zhurnal(put), repo=str(repo), now=NOW + timedelta(hours=4), hod=ev, ochered={}, stend=None)            # через 3 ч — снова


def test_otkaz_otpravki_zapis_ne_teryaetsya(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z1')
    ev = [hod_sobytie(sha)]
    assert pr(zh, repo, ev, otpr=lambda m: 'нет окна директора') == []           # не доставлено — не запомнено
    assert pr(zh, repo, ev, otpr=lambda m: (_ for _ in ()).throw(OSError('api'))) == []
    out = pr(zh, repo, ev, otpr=lambda m: '')                                     # API вернулся — тревога уходит
    assert out


def test_stend_ne_soderzhit_pravku(repo, zh):
    base = g(repo, 'rev-parse', 'HEAD')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144')
    g(repo, 'push', '-q', 'origin', 'HEAD:main')
    g(repo, 'fetch', '-q', 'origin')
    assert pr(zh, repo, [hod_sobytie(sha, minut_nazad=30)], stend=base) == []                      # впервые увидели в main — 15 мин ещё не прошло
    out = pr(zh, repo, [hod_sobytie(sha, minut_nazad=30)], now=NOW + timedelta(minutes=16), stend=base)
    assert any('не на стенде' in m for m in out)
    assert pr(zh, repo, [hod_sobytie(sha, minut_nazad=30)], now=NOW + timedelta(minutes=17), stend=sha) == []
    assert DS.stend_soderzhit(str(repo), sha, None) is None


def test_chitat_hod_tolko_ready_s_sha(tmp_path):
    d = tmp_path / 'T-20261226-z144'
    d.mkdir()
    (d / 'hod.txt').write_text('Sat 26.12 19:09 Z144 a1: READY 5c14f1b3e5d0\nSat 26.12 19:10 Z144 a1: делаю 5c14f1b3e5d0\nSat 19.12 10:00 Z1 a1: READY aaaaaaaa1111\n')
    ev = DS.chitat_hod([str(tmp_path)])
    assert len(ev) == 1 and ev[0][3] == ['5c14f1b3e5d0'] and ev[0][4] == 'Z144'


def test_neizvestnyj_sha_ne_valit_a_dayot_trevogu(repo, zh):
    out = pr(zh, repo, [hod_sobytie('deadbeef1234')])                              # Z172-n4: раньше молча терялся — теперь «не найден» (sdachi.py)
    assert len(out) == 1 and 'нет ни в репо, ни в копиях' in out[0]


# ── очередь пушей: SHA, повторная сдача, проверка origin/main ──

def test_ochered_hranit_sha_i_povtornaya_sdacha(repo, tmp_path):
    och = PO.Ochered(str(tmp_path / 'o.json'))
    sha1 = g(repo, 'rev-parse', 'HEAD')
    assert och.dobavit(str(repo)) is True
    assert och.zapisi()[0]['sha'] == sha1
    assert och.dobavit(str(repo)) is False                                        # тот же SHA — не дубль
    sha2 = kommit(repo, 'n.txt', 'n\n', 'новая правка')
    assert och.dobavit(str(repo)) is True                                         # другой SHA — повторная сдача
    z = och.zapisi()[0]
    assert z['sha'] == sha2 and z['status'] == PO.ZHDAT and z['proshlye'][0]['sha'] == sha1 and len(och.zapisi()) == 1


def test_ochered_perezapusk_sha_ostayotsya(repo, tmp_path):
    put = str(tmp_path / 'o.json')
    PO.Ochered(put).dobavit(str(repo))
    o2 = PO.Ochered(put)
    o2.otmetit(os.path.abspath(str(repo)), PO.V_RABOTE)
    o2.vosstanovit()
    assert o2.zapisi()[0]['sha'] == g(repo, 'rev-parse', 'HEAD') and o2.zapisi()[0]['status'] == PO.ZHDAT


def _idti(och, rc, proverit):
    return PO.idti(och, ci=lambda: 'zelenyj', nagruzka=lambda: '', rebase=lambda wt: True, push=lambda wt, c: (rc, ''), sleep=lambda s: None, chasov=0.01,
                   proverit=proverit, vyvod=lambda *a: None)


def test_ushlo_tolko_esli_sha_v_origin_main(repo, tmp_path):
    och = PO.Ochered(str(tmp_path / 'o.json'))
    och.dobavit(str(repo))
    z = _idti(och, 0, lambda wt, sha: False)[0]
    assert z['status'] == PO.NE_PROSHEL and 'нет в origin/main' in z['prichina'] and z['sha_posle']
    och2 = PO.Ochered(str(tmp_path / 'o2.json'))
    och2.dobavit(str(repo))
    assert _idti(och2, 0, lambda wt, sha: True)[0]['status'] == PO.USHLO
    och3 = PO.Ochered(str(tmp_path / 'o3.json'))
    och3.dobavit(str(repo))
    assert _idti(och3, 0, lambda wt, sha: None)[0]['status'] == PO.USHLO          # проверить нельзя — как раньше (не бракуем и не врём «нет»)


def test_kopiyu_sdvinuli_posle_sdachi_ne_pushim(repo, tmp_path):
    """Z172-n4: сдан SHA1, потом в копию добавили коммит — в push идёт только принятое: запись «нужна рука», push не вызывается."""
    och = PO.Ochered(str(tmp_path / 'o.json'))
    och.dobavit(str(repo))
    kommit(repo, 'dop.txt', 'не принято\n', 'правка после сдачи')
    vyzovy = []
    z = PO.idti(och, ci=lambda: 'zelenyj', nagruzka=lambda: '', rebase=lambda wt: vyzovy.append('rebase') or True, push=lambda wt, c: vyzovy.append('push') or (0, ''),
                sleep=lambda s: None, chasov=0.01, proverit=lambda wt, sha: True, vyvod=lambda *a: None)[0]
    assert z['status'] == PO.NE_CHIST and 'ветку сдвинули после сдачи' in z['prichina'] and vyzovy == []
    assert och.dobavit(str(repo)) is True                                          # поставить заново с новым SHA можно
    assert _idti(och, 0, lambda wt, sha: True)[0]['status'] == PO.USHLO


def test_posle_rebase_golova_ne_schitaetsya_sdvigom(repo, tmp_path):
    """Повтор после «CI красный»: HEAD уже = sha_posle (rebase прошёл) — это не сдвиг."""
    och = PO.Ochered(str(tmp_path / 'o.json'))
    och.dobavit(str(repo))
    sha = g(repo, 'rev-parse', 'HEAD')
    och.dop(os.path.abspath(str(repo)), sha_posle=kommit(repo, 'r.txt', 'r\n', 'после rebase'))
    assert _idti(och, 0, lambda wt, s: True)[0]['status'] == PO.USHLO and sha


def test_vetka_test_dostavleno_znachit_v_test(repo, zh, monkeypatch):
    """Z172-n5 (шаг 7): при REMLAB_VETKA=test «доставлено» — достижимо из origin/test; коммит в origin/main, но не в test, тревогу даёт; main при этом не считается основой."""
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: правка')
    g(repo, 'push', '-q', 'origin', 'HEAD:test')
    g(repo, 'fetch', '-q', 'origin')
    monkeypatch.delenv('REMLAB_VETKA', raising=False)
    assert DS.v_main(str(repo), sha) is False                                   # по умолчанию основа main — сдачи там нет
    monkeypatch.setenv('REMLAB_VETKA', 'test')
    assert DS.v_main(str(repo), sha) is True
    out = pr(zh, repo, [hod_sobytie(sha)])
    assert not any('готово, но не в main' in m for m in out)                    # в test она есть — тревоги нет
    monkeypatch.delenv('REMLAB_VETKA')
    out = pr(zh, repo, [hod_sobytie(sha, z='Z145')])
    assert any('готово, но не в main' in m and sha[:9] in m for m in out)       # основа main — потерянная


def test_v_origin_main_nastoyashchij(repo):
    sha = g(repo, 'rev-parse', 'HEAD')
    assert PO.v_origin_main(str(repo), sha) is True
    g(repo, 'checkout', '-q', '-b', 'rab')
    novyj = kommit(repo, 'x.txt', 'x\n', 'x')
    assert PO.v_origin_main(str(repo), novyj) is False
    assert PO.v_origin_main(str(repo), '') is None


def test_budilnik_podklyuchen_i_sbor_ne_ronyaet():
    s = (ROOT / 'tools/direktor/ad2/budilnik.py').read_text(encoding='utf-8')
    assert 'def dostavka_shag' in s and 'dostavka_prohod(now, otpravit)' in s and 'dostavka_storozh' in s
    assert s.index('dostavka_prohod(now, otpravit)') > s.index('def most_hoda')                     # боевой вход: сторож идёт вместе с мостом, но не зависит от него (finally)


@pytest.fixture
def budilnik(tmp_path, monkeypatch):
    """Настоящий ad2/budilnik.py: метка сторожа и ключ директора — во временной папке, живых нет."""
    monkeypatch.setenv('AD2_DOSTAVKA_METKA', str(tmp_path / 'metka'))
    monkeypatch.setenv('AD2_KLYUCH_DIREKTORA', str(tmp_path / 'net-klyucha'))
    monkeypatch.syspath_prepend(str(ROOT / 'tools' / 'direktor' / 'ad2'))
    import importlib
    import budilnik as b
    importlib.reload(b)
    return b


def test_budilnik_poteryannyj_ready_nahoditsya_i_idyot_direktoru(repo, zh, budilnik, tmp_path):
    """Z172-n5 шаг 5: искусственно потерянный READY (коммит только в рабочей ветке) через budilnik доходит строкой до директора."""
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: правка «Админ»')
    ushlo = []
    n = budilnik.dostavka_prohod(NOW, lambda m: ushlo.append(m) or '', metka=str(tmp_path / 'm1'), zh=zh, repo=str(repo),
                                 hod=[hod_sobytie(sha)], ochered={}, stend=None)
    assert n == len(ushlo) >= 1 and any('готово, но не в main' in m and sha[:9] in m for m in ushlo)


def test_budilnik_storozh_idyot_bez_klyucha_direktora(budilnik, monkeypatch):
    """Нет ключа директора → мост молчит (''), но сторож доставки всё равно вызван; сбой моста его не гасит."""
    zvali = []
    monkeypatch.setattr(budilnik, 'dostavka_prohod', lambda now, otpr, **kw: zvali.append(now))
    assert budilnik.most_hoda(NOW) == '' and zvali == [NOW]
    monkeypatch.setattr(budilnik, '_most_hoda', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('мост упал')))
    with pytest.raises(RuntimeError):
        budilnik.most_hoda(NOW)
    assert zvali == [NOW, NOW]                                                                    # сторож вызван и при упавшем мосте; ошибку моста ловит shag_zhurnala
    zvali.clear()
    monkeypatch.setattr(budilnik, '_most_hoda', lambda *a, **k: '')
    budilnik.most_hoda(NOW, korni=['/net/takoj'])                                                 # подставные папки тестов — живого сторожа не зовём
    assert zvali == []


def test_budilnik_storozh_svoj_otschyot_10_min_i_sboj_ne_valit(budilnik, tmp_path, monkeypatch):
    zvali = []
    monkeypatch.setattr(budilnik, 'dostavka_shag', lambda now, otpr, **kw: zvali.append(now) or 0)
    m = str(tmp_path / 'm2')
    assert budilnik.dostavka_prohod(NOW, None, metka=m) == 0 and len(zvali) == 1
    assert budilnik.dostavka_prohod(NOW + timedelta(minutes=9), None, metka=m) == -1 and len(zvali) == 1       # рано
    assert budilnik.dostavka_prohod(NOW + timedelta(minutes=10), None, metka=m) == 0 and len(zvali) == 2
    monkeypatch.setattr(budilnik, 'dostavka_shag', lambda now, otpr, **kw: (_ for _ in ()).throw(ValueError('сломан')))
    assert budilnik.dostavka_prohod(NOW + timedelta(minutes=30), None, metka=m) == -2                          # сбой наружу не идёт
    assert budilnik.dostavka_prohod(NOW + timedelta(minutes=31), None, metka=m) == -1                          # и сразу не повторяется: отсчёт поставлен до прохода


def test_zhurnal_json_validen_i_atomaren(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z1')
    pr(zh, repo, [hod_sobytie(sha)])
    d = json.load(open(zh.put, encoding='utf-8'))
    assert sha in d['zapisi'] and d['zapisi'][sha]['z'] == 'Z144'
    assert not [f for f in os.listdir(os.path.dirname(zh.put)) if f.startswith('.dz-')]
