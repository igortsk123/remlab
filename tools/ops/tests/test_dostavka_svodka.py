"""Z150-n7: «дорога сдач» — этап каждой готовой сдачи одной строкой для владельца (tools/direktor/dostavka_svodka.py) и подключение к сводке AD2.
Подставные данные: временный git (origin + копия), журнал доставки, состояние стенда (applied.json, last_result.json, zelenyj/), прод и zadachi.tsv — временные файлы; сеть, docker и стенд не трогаем.
Проверяем: этапы очередь → main → тест-сайт → «тест зелёный» → основной; застрявшая — ❗ с причиной (очередь > 2 ч, main → тест > 30 мин, нет отметки > 30 мин, красный Г1);
в строках нет SHA, названия — из zadachi.tsv; блок ≤ 7 строк; --svodka не шлёт тревог и не ставит «сообщено»; файл блока читает сводка AD2."""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools' / 'direktor'))
sys.path.insert(0, str(ROOT / 'tools' / 'direktor' / 'ad2'))
import dostavka_storozh as DS  # noqa: E402
import dostavka_svodka as DSV  # noqa: E402

NOW = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
ENV = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
SHA_RX = re.compile(r'\b[0-9a-f]{9,40}\b')


def g(cwd, *a):
    return subprocess.run(['git', '-C', str(cwd), *a], capture_output=True, text=True, check=True, env=ENV).stdout.strip()


@pytest.fixture(autouse=True)
def _izolyaciya(tmp_path, monkeypatch):
    """Живые журнал, очередь, стенд, прод и файл блока тесты не видят и не пишут."""
    monkeypatch.setenv('DOSTAVKA_ZHURNAL', str(tmp_path / 'zhivoj-dz.json'))
    monkeypatch.setenv('DOSTAVKA_STEND', str(tmp_path / 'net-stenda'))
    monkeypatch.setenv('DOSTAVKA_STEND_STATE', str(tmp_path / 'net-sostoyaniya'))
    monkeypatch.setenv('PUSH_OCHERED', str(tmp_path / 'net-ocheredi.json'))
    monkeypatch.setenv('AD2_DOSTAVKA_SVODKA', str(tmp_path / 'blok.json'))
    monkeypatch.setenv('DOSTAVKA_PROD_URL', 'file:///net-takogo-sajta')
    monkeypatch.setenv('DOSTAVKA_ZADACHI', str(tmp_path / 'net-zadach.tsv'))
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)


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


def kommit(w, imya, zagolovok='правка'):
    (w / imya).write_text(imya + '\n')
    g(w, 'add', '.')
    g(w, 'commit', '-q', '-m', zagolovok)
    return g(w, 'rev-parse', 'HEAD')


def v_main(w):
    g(w, 'push', '-q', 'origin', 'HEAD:main')
    g(w, 'fetch', '-q', 'origin')


def hod(sha, z, minut_nazad):
    t = NOW - timedelta(minutes=minut_nazad)
    return (t, 'hod.txt', f'Mon 28.12 {t:%H:%M} {z} a1: READY {sha}', [sha], z)


@pytest.fixture
def zh(tmp_path):
    return DS.Zhurnal(str(tmp_path / 'dz.json'))


def sostoyanie_stenda(tmp_path, sha, at=NOW - timedelta(minutes=50), itog=None, zelenye=()):
    """Папка состояния стенда: applied.json, last_result.json, zelenyj/<digest>.json(.sig)."""
    p = tmp_path / 'net-sostoyaniya'
    (p / 'zelenyj').mkdir(parents=True, exist_ok=True)
    (p / 'applied.json').write_text(json.dumps(dict(sha=sha, image='x@sha256:1', at=at.isoformat())))
    if itog is not None:
        (p / 'last_result.json').write_text(json.dumps(itog))
    for i, (zsha, podpis) in enumerate(zelenye):
        f = p / 'zelenyj' / f'{i:064x}.json'
        f.write_text(json.dumps(dict(zelenyj=True, sha=zsha, at=(at + timedelta(minutes=5)).isoformat(), digest=f'sha256:{i:064x}')))
        if podpis:
            Path(str(f) + '.sig').write_text('sig')


# ── этап одной сдачи (чистая функция) ──

def S(**kw):
    s = dict(sha='1' * 40, z='Z1', ready=(NOW - timedelta(hours=3)).isoformat(), v_main=False, main_ts=None, ochered='', och_nomer=0, och_prichina='', na_stende=None, stend_ts=None, stop='')
    s.update(kw)
    return s


def F(**kw):
    f = dict(stend='a' * 40, stend_at=NOW - timedelta(minutes=5), itog=None, otmetka=lambda sha: None, na_prode=lambda sha: False)
    f.update(kw)
    return f


def mins(m):
    return (NOW - timedelta(minutes=m)).isoformat()


def test_ochered_do_2_chasov_ne_trevoga_potom_trevoga():
    e = DSV.etap_sdachi(S(ready=mins(60), ochered='zhdet', och_nomer=2), F(), NOW)
    assert e['etap'] == 'ochered' and e['tekst'] == 'в очереди пуша №2' and e['zastryla'] == ''
    e = DSV.etap_sdachi(S(ready=mins(190), ochered='zhdet', och_nomer=2), F(), NOW)
    assert e['zastryla'].startswith('в очереди №2 уже 3 ч')


def test_ne_v_ocheredi_5_min_potom_trevoga():
    assert DSV.etap_sdachi(S(ready=mins(3)), F(), NOW)['zastryla'] == ''
    e = DSV.etap_sdachi(S(ready=mins(20)), F(), NOW)
    assert e['tekst'] == 'не поставлена в очередь' and 'в очередь пуша не поставлено' in e['zastryla']


@pytest.mark.parametrize('status,slovo', [('konflikt', 'конфликт'), ('ne_chist', 'не чисто'), ('ne_proshel', 'push не прошёл')])
def test_ochered_ostanovilas_srazu(status, slovo):
    e = DSV.etap_sdachi(S(ready=mins(8), ochered=status, och_prichina='rebase упал'), F(), NOW)
    assert e['zastryla'].startswith('очередь остановилась') and slovo in e['zastryla'] and 'rebase упал' in e['zastryla']


def test_main_potom_na_stende_30_min():
    kw = dict(v_main=True, na_stende=False)
    assert DSV.etap_sdachi(S(main_ts=mins(10), **kw), F(), NOW)['zastryla'] == ''
    e = DSV.etap_sdachi(S(main_ts=mins(45), **kw), F(), NOW)
    assert e['etap'] == 'main' and 'в main уже 45 мин' in e['zastryla'] and 'стенд стоит на более старой версии' in e['zastryla'] and 'обновлялся в 14:55' in e['zastryla']


def test_stend_ne_otvechaet_ne_vydaem_za_staruyu_versiyu():
    e = DSV.etap_sdachi(S(v_main=True, na_stende=None, main_ts=mins(45)), F(stend=None), NOW)
    assert 'стенд не отвечает — версия не проверена' in e['zastryla']
    assert DSV.etap_sdachi(S(v_main=True, na_stende=None, main_ts=mins(5)), F(stend=None), NOW)['zastryla'] == ''


def test_na_stende_otmetka_zelenyj_i_zhdet_knopki():
    zel = dict(sha='a' * 40, at=NOW, podpis=True)
    e = DSV.etap_sdachi(S(v_main=True, na_stende=True, main_ts=mins(60), stend_ts=mins(50)), F(otmetka=lambda sha: zel), NOW)
    assert e['etap'] == 'zelenyj' and e['tekst'] == 'тест зелёный' and e['zastryla'] == ''                    # прод — только кнопкой владельца: не тревога
    e = DSV.etap_sdachi(S(v_main=True, na_stende=True, main_ts=mins(60), stend_ts=mins(50)), F(otmetka=lambda sha: dict(zel, podpis=False)), NOW)
    assert 'файла подписи нет' in e['zastryla']


def test_na_stende_bez_otmetki_30_min():
    kw = dict(v_main=True, na_stende=True, main_ts=mins(60))
    assert DSV.etap_sdachi(S(stend_ts=mins(10), **kw), F(), NOW)['zastryla'] == ''
    e = DSV.etap_sdachi(S(stend_ts=mins(40), **kw), F(), NOW)
    assert e['etap'] == 'stend' and 'на тест-сайте 40 мин, а отметки «тест зелёный» нет' in e['zastryla']


def test_krasnyj_g1_srazu_s_prichinoj():
    itog = dict(zeleny=False, sha='a' * 40, line='Тест красный (Г1): версия aaaaaaaaaaaa, g1_ustanovka: файлы Г1 в /opt не от этой версии (4 из 19); стенд на этой версии, подпись НЕ поставлена — ворота этот digest не примут')
    e = DSV.etap_sdachi(S(v_main=True, na_stende=True, main_ts=mins(20), stend_ts=mins(5)), F(itog=itog), NOW)
    assert e['tekst'] == 'на тест-сайте, тест красный'
    assert e['zastryla'] == 'на тест-сайте, но тест красный: g1_ustanovka: файлы Г1 в /opt не от этой версии (4 из 19)'


def test_na_osnovnom():
    e = DSV.etap_sdachi(S(v_main=True, na_stende=True, main_ts=mins(600)), F(na_prode=lambda sha: True), NOW)
    assert e['etap'] == 'prod' and e['zastryla'] == ''


# ── блок целиком: настоящий git, журнал, состояние стенда ──

@pytest.fixture
def mir(repo, zh, tmp_path):
    """c1 (на проде), c2 (на тесте, тест зелёный), c3 (в main, на тест-сайт не доехала), потерянный Z4 и в очереди Z5 — после прохода сторожа в T0 = NOW − 40 мин."""
    c1 = kommit(repo, 'c1.txt')
    v_main(repo)
    c2 = kommit(repo, 'c2.txt')
    v_main(repo)
    c3 = kommit(repo, 'c3.txt')
    v_main(repo)
    g(repo, 'checkout', '-q', '-b', 'rab')
    c4 = kommit(repo, 'c4.txt')
    c5 = kommit(repo, 'c5.txt')
    sostoyanie_stenda(tmp_path, c2, itog=dict(zeleny=True, sha=c2, line='Тест зелёный', at=NOW.isoformat()), zelenye=[(c2, True)])
    sobytiya = [hod(c1, 'Z1', 300), hod(c2, 'Z2', 290), hod(c3, 'Z3', 280), hod(c4, 'Z4', 180 + 40), hod(c5, 'Z5', 10 + 40)]
    T0 = NOW - timedelta(minutes=40)
    DS.obnovit(zh, repo=str(repo), now=T0, hod=sobytiya, ochered={c5: ('zhdet', '')}, nomera={c5: 2}, stend=c2, trevogi=False)
    f = DSV.fakty(repo=str(repo), now=NOW, stend=c2, prod=c1, prod_sdelan=lambda: False)
    return dict(repo=repo, zh=zh, f=f, c=dict(c1=c1, c2=c2, c3=c3, c4=c4, c5=c5), T0=T0)


def test_blok_etapy_i_prichiny(mir):
    imena = {'Z1': 'Первая правка', 'Z2': 'Вторая правка', 'Z3': 'Третья правка (длинное пояснение)', 'Z4': '«Админ»: вход по номеру телефона как в кабинете партнёра', 'Z5': 'Пятая'}
    st = DSV.stroki(mir['zh'], NOW, mir['f'], imena)
    tekst = '\n'.join(st)
    assert 5 <= len(st) <= 7, tekst
    assert st[0].startswith('🚚 Дорога сдач за 48 ч: 5 · ещё не в main 2 · в main 1 · на тест-сайте 0 · тест зелёный 1 · на основном 1') and '❗ застряло 2' in st[0], st[0]
    assert any(x.startswith('❗ Z3 «Третья правка» — в main уже 40 мин, на тест-сайте его нет (стенд стоит на более старой версии') for x in st), tekst
    assert any(x.startswith('❗ Z4 «Админ') and 'в очередь пуша не поставлено' in x for x in st), tekst
    assert any(x.startswith('⏳ В пути:') and 'Z5 — в очереди пуша №2' in x and 'Z2 — тест зелёный' in x for x in st), tekst
    assert any(x.startswith('✅ На основном: 1 (Z1)') for x in st), tekst
    assert not SHA_RX.findall(tekst), tekst                                                                            # SHA в строках владельцу не бывает


def test_blok_ne_bolshe_semi_strok_i_esche_n(mir, tmp_path):
    for i in range(10):                                                   # много застрявших: блок всё равно ≤ 7 строк, остальное — «ещё N»
        g(mir['repo'], 'checkout', '-q', 'rab')
        c = kommit(mir['repo'], f'lost{i}.txt')
        DS.obnovit(mir['zh'], repo=str(mir['repo']), now=NOW - timedelta(hours=1), hod=[hod(c, f'Z9{i}', 600)], ochered={}, stend=mir['c']['c2'], trevogi=False)
    st = DSV.stroki(mir['zh'], NOW, mir['f'], {})
    assert len(st) <= 7 and any('… и ещё' in x and 'застряло' in x for x in st), st


def test_zamenennyj_i_povtornaya_sdacha(mir, repo):
    DS.pomet(mir['zh'], mir['c']['c4'][:9], 'zamenen', 'другим коммитом')
    st = DSV.stroki(mir['zh'], NOW, mir['f'], {})
    assert not any('Z4' in x for x in st) and st[0].startswith('🚚 Дорога сдач за 48 ч: 4 ·'), st
    c4b = kommit(repo, 'c4b.txt')                                         # та же задача сдана новым коммитом позже — считается последняя
    DS.obnovit(mir['zh'], repo=str(repo), now=NOW - timedelta(minutes=2), hod=[hod(c4b, 'Z5', 1)], ochered={c4b: ('zhdet', '')}, nomera={c4b: 1}, stend=mir['c']['c2'], trevogi=False)
    st = DSV.stroki(mir['zh'], NOW, mir['f'], {})
    assert any('Z5 — в очереди пуша №1' in x for x in st) and not any('Z5 — в очереди пуша №2' in x for x in st), st


def test_starye_ne_v_main_otdelnoj_strokoj(repo, zh, tmp_path):
    g(repo, 'checkout', '-q', '-b', 'rab')
    c = kommit(repo, 'old.txt')
    DS.obnovit(zh, repo=str(repo), now=NOW, hod=[hod(c, 'Z144', 60 * 55)], ochered={}, stend=None, trevogi=False)
    st = DSV.stroki(zh, NOW, DSV.fakty(repo=str(repo), now=NOW, stend=None, prod='', prod_sdelan=lambda: None), {})
    assert any(x.startswith('❗ старше 48 ч и до сих пор не в main: 1 (Z144)') for x in st), st


def test_krasnyj_g1_v_bloke_s_prichinoj(repo, zh, tmp_path):
    c = kommit(repo, 'x.txt')
    v_main(repo)
    sostoyanie_stenda(tmp_path, c, at=NOW - timedelta(minutes=45), itog=dict(zeleny=False, sha=c, line='Тест красный (Г1): версия ' + c[:12] + ', g1_env: только на стенде: ADMIN_CODES; стенд на этой версии, подпись НЕ поставлена'))
    DS.obnovit(zh, repo=str(repo), now=NOW - timedelta(minutes=45), hod=[hod(c, 'Z8', 50)], ochered={}, stend=c, trevogi=False)
    st = DSV.stroki(zh, NOW, DSV.fakty(repo=str(repo), now=NOW, stend=c, prod='', prod_sdelan=lambda: False), {})
    assert any('Z8' in x and 'тест красный: g1_env: только на стенде: ADMIN_CODES' in x for x in st), st


def test_nichego_ne_bylo_blok_pustoj(repo, zh):
    assert DSV.stroki(zh, NOW, DSV.fakty(repo=str(repo), now=NOW, stend=None, prod='', prod_sdelan=lambda: None), {}) == []


def test_nazvaniya_iz_zadachi_tsv(tmp_path):
    p = tmp_path / 'z.tsv'
    p.write_text('Z150\tПроцесс\tДиск pakardev: автоочистка (архив журналов, чистые копии git) сама при свободном < 20 ГБ\t0\t—\t6010\n'
                 'Z144\tТест\t«Админ»: вход по номеру телефона как в кабинете партнёра и ещё много слов\t100\t—\n')
    im = DSV.imena_zadach(str(p))
    assert DSV.nazvanie('Z150-n6', im) == 'Z150-n6 «Диск pakardev: автоочистка»'
    assert DSV.nazvanie('Z144', im).startswith('Z144 «Админ: вход по номеру телефона') and DSV.nazvanie('Z144', im).endswith('…»')
    assert DSV.nazvanie('T-20261228-poteryannye', im) == 'T-20261228-poteryannye' and DSV.nazvanie('Z999', {}) == 'Z999'


# ── --svodka, журнал, файл блока и сводка AD2 ──

def test_trevogi_false_ne_shlyot_i_ne_gasit(repo, zh):
    g(repo, 'checkout', '-q', '-b', 'rab')
    c = kommit(repo, 'b.txt')
    poslano = []
    DS.obnovit(zh, repo=str(repo), now=NOW, hod=[hod(c, 'Z144', 180)], ochered={}, stend=None, trevogi=False, otpr=lambda m: poslano.append(m) or '')
    assert poslano == [] and zh.chitat()[c]['soobshcheno'] == {}
    out = DS.obnovit(zh, repo=str(repo), now=NOW, hod=[hod(c, 'Z144', 180)], ochered={}, stend=None, otpr=lambda m: poslano.append(m) or '')
    assert out and poslano                                                # обычный проход тревогу шлёт — «--svodka» её не съел


def test_nomer_v_ocheredi_iz_faila(tmp_path, monkeypatch):
    po = tmp_path / 'po.json'
    po.write_text(json.dumps(dict(v=1, zapisi=[dict(wt='/a', status='ushlo', sha='a' * 40), dict(wt='/b', status='zhdet', sha='b' * 40), dict(wt='/c', status='konflikt', sha='c' * 40),
                                                dict(wt='/d', status='zhdet_ci', sha='d' * 40, sha_posle='e' * 40)])))
    n = DS.nomera_ocheredi(str(po))
    assert n == {'b' * 40: 1, 'd' * 40: 2, 'e' * 40: 2}


def test_stend_iz_applied_json_kogda_otvet_molchit(tmp_path, monkeypatch):
    sostoyanie_stenda(tmp_path, 'f' * 40)
    assert DS.sostoyanie_stenda()['sha'] == 'f' * 40
    monkeypatch.setattr(DS, 'stend_iz_otveta', lambda *a, **k: None)
    assert DS.stend_tekushchij() == 'f' * 40


def test_zapisat_i_svodka_ad2_chitaet(mir, tmp_path, monkeypatch):
    import svodka_iz_bazy as sv
    st = DSV.zapisat(mir['zh'], NOW, f=mir['f'], put=str(tmp_path / 'b.json'))
    assert json.load(open(tmp_path / 'b.json', encoding='utf-8'))['stroki'] == st
    monkeypatch.setenv('AD2_DOSTAVKA_SVODKA', str(tmp_path / 'b.json'))
    assert sv.stroki_dostavki(NOW + timedelta(minutes=5)) == st
    star = sv.stroki_dostavki(NOW + timedelta(hours=2))                   # файл старше часа: «нет данных», а не старое под видом текущего
    assert len(star) == 1 and star[0].startswith('🚚 Дорога сдач: ? нет данных с ')
    monkeypatch.setenv('AD2_DOSTAVKA_SVODKA', str(tmp_path / 'net.json'))
    assert sv.stroki_dostavki(NOW) == []
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    monkeypatch.setenv('AD2_DOSTAVKA_SVODKA', str(tmp_path / 'b.json'))
    assert sv.stroki_dostavki(NOW + timedelta(minutes=5)) == []           # режим проверок без живых данных


def test_zapisat_bez_seti_nichego_ne_pishet(mir, tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    DSV.zapisat(mir['zh'], NOW, f=mir['f'], put=str(tmp_path / 'b2.json'))
    assert not (tmp_path / 'b2.json').exists()


def test_budilnik_pishet_blok_posle_obnovleniya(repo, tmp_path, monkeypatch):
    import budilnik as BU
    g(repo, 'checkout', '-q', '-b', 'rab')
    c = kommit(repo, 'b.txt')
    monkeypatch.setattr(DSV, 'sha_proda', lambda *a, **k: None)
    monkeypatch.setattr(DSV, 'prod_ne_pozadi', lambda *a, **k: None)
    monkeypatch.setattr(DS, 'stend_iz_otveta', lambda *a, **k: None)           # стенд.sh и docker в тестах не запускаем
    zh = DS.Zhurnal(str(tmp_path / 'dz2.json'))
    poslano = []
    n = BU.dostavka_shag(NOW, lambda m: poslano.append(m) or '', zh=zh, repo=str(repo), hod=[hod(c, 'Z144', 180)], ochered={}, stend=None, svodka_put=str(tmp_path / 'blok-b.json'))
    assert n >= 1 and poslano                                             # тревога про сдачу ушла
    d = json.load(open(tmp_path / 'blok-b.json', encoding='utf-8'))
    assert d['stroki'][0].startswith('🚚 Дорога сдач за 48 ч: 1') and any('Z144' in x and '❗' in x for x in d['stroki'])


def test_svodka_shablon_pokazyvaet_blok_i_bez_nego_ne_menyaetsya():
    import inspect
    import svodka_shablon as shb
    assert inspect.signature(shb.kratkaya).parameters['dostavka'].default == ()
    src = (ROOT / 'tools/direktor/ad2/svodka_shablon.py').read_text(encoding='utf-8')
    assert "if dostavka:" in src and src.index("if dostavka:") > src.index("'Ничего не мешает.'")           # блок идёт после «Что мешает работе», а не внутри
    sb = (ROOT / 'tools/direktor/ad2/svodka_iz_bazy.py').read_text(encoding='utf-8')
    assert 'dostavka = stroki_dostavki(now)' in sb and 'dostavka=dostavka' in sb


def test_cli_svodka_pechataet_blok_bez_trevog(repo, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(DS, 'stend_iz_otveta', lambda *a, **k: None)
    monkeypatch.setattr(DSV, 'prod_ne_pozadi', lambda *a, **k: None)
    monkeypatch.setattr(DSV, 'sha_proda', lambda *a, **k: None)
    monkeypatch.setattr(DS, 'chitat_hod', lambda korni, **k: [])
    assert DS.main(['--svodka']) == 0
    assert 'сдач за 48 ч нет' in capsys.readouterr().out
