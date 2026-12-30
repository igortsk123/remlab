"""Z518-s6: ПОЛНЫЙ КРУГ режима Salad «задание → узел → сверка → свод» на подмене, без сети, без Salad и без видеокарты (код Z497).
В отличие от `test_maska_salad.py` (кусок за куском) здесь узел — НАСТОЯЩАЯ `maska_salad.uzel` (подменены только сеть, видеокарта и веса), её ответы
кладутся туда, куда положил бы `salad_recount`, и идут дальше настоящими `svesti` → `maska` → `cutout_sync`. Случаи: всё хорошо; отказы узла (сбой сети,
фото сменилось, чужие веса); нет машины — стоп; повтор не дублирует; подключение к `cutout_sync._salad_paket`."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import types

import pytest
from PIL import Image

from tools.scout.konveyer import maska_salad as MS

OTP = 'f' * 64


def _foto(n, size=(8, 6)):
    b = io.BytesIO()
    Image.new('RGB', size, (10 + n, 20, 30)).save(b, 'PNG')
    return b.getvalue()


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _pravila_tmp(tmp_path, **kw):
    """Правила-подмена в tmp: stop-файл и счётчик — там же, где у `_pr`; `maska()` и `stop_postavit(pravila())` читают именно их."""
    put = tmp_path / 'r_umolch.json'
    put.write_text(json.dumps(dict({'stop_file': str(tmp_path / 'stop'), 'schetchik_file': str(tmp_path / 'sch.json')}, **kw)), encoding='utf-8')
    return str(put)


@pytest.fixture(autouse=True)
def _chisto(monkeypatch, tmp_path):
    """Z1658 (замечание приёмки Z1649): тест не видит НАСТОЯЩИХ правил и stop-файла (`~/scout-scenes/maska-salad.stop`) — пока тот стоял, `MS.maska()` без своих правил
    читала `rules/maska-salad.json` с путём в `~`, и 2 теста из 6 краснели. Теперь правила по умолчанию — tmp-файл (`MASKA_SALAD_RULES`), а `~` — пустая папка в tmp (HOME):
    даже путь с `~`, не попавший в подмену, ведёт в tmp. Тест, ставящий свои правила, перекрывает `MASKA_SALAD_RULES` сам."""
    MS.MASKI.clear()
    monkeypatch.delenv('MASKA_SALAD', raising=False)
    monkeypatch.delenv('MASKA_SALAD_APPLY', raising=False)
    dom = tmp_path / 'dom'
    dom.mkdir()
    monkeypatch.setenv('HOME', str(dom))
    monkeypatch.setenv('MASKA_SALAD_RULES', _pravila_tmp(tmp_path))
    yield
    MS.MASKI.clear()


def _pr(tmp_path, **kw):
    return dict(MS.UMOLCHANIYA, vklyucheno=True, foto_v_zadanii=2, stop_file=str(tmp_path / 'stop'), schetchik_file=str(tmp_path / 'sch.json'), **kw)


class Set:
    """Подмена мира узла: адрес → ответ магазина; считает обращения. `moved` — адрес отдаёт другие байты, `net` — сбой сети, `chuzhie_vesa` — узел считает не теми весами."""

    def __init__(self, monkeypatch, fotki: dict, moved=(), net=(), chuzhie_vesa=()):
        import cutout_one as CO1
        import vyrezka_salad as VS
        self.fotki, self.moved, self.net, self.chuzhie, self.zaprosy = fotki, set(moved), set(net), set(chuzhie_vesa), []
        monkeypatch.setattr(VS, 'postavit', lambda gpu: 1.5)
        monkeypatch.setattr(VS, 'na_karte', lambda: None)
        me = self

        def mask_net(img):
            out = img.convert('RGBA')
            out.putalpha(Image.new('L', img.size, 200))
            raw_sha = _sha(me._poslednee)
            return out, 'birefnet-full-gpu-fp32', ('a' * 64 if raw_sha in me.chuzhie else OTP)
        monkeypatch.setattr(CO1, 'mask_net', mask_net)

        class Otvet:
            def __init__(self, b):
                self.b = b

            def read(self):
                return self.b

        def urlopen(req, timeout):
            u = req.full_url
            me.zaprosy.append(u)
            if u in me.net:
                raise OSError('нет сети')
            raw = _foto(99) if u in me.moved else me.fotki[u]
            me._poslednee = raw
            return Otvet(raw)
        monkeypatch.setattr(MS.urllib.request, 'urlopen', urlopen)
        self._poslednee = b''

    def zapusk(self, calls=None, kod=0):
        """Подмена `zapusk_recount`: узел отрабатывает каждое задание спецификации настоящей `uzel`, ответы — в `out/maski/<id>` (как собрал бы `salad_recount`)."""
        def z(spec_put, out, p, cap):
            if calls is not None:
                calls.append((spec_put, out, cap))
            spec = json.load(open(spec_put, encoding='utf-8'))
            for j in spec['jobs']:
                if j['id'] == 'kontrol':
                    continue
                dpath = os.path.join(os.path.dirname(spec_put), j['id'] + '.data.json')
                json.dump(j['data'], open(dpath, 'w', encoding='utf-8'))
                MS.uzel(dpath)
                shutil.copytree(j['data']['kuda'], os.path.join(out, 'maski', j['id']), dirs_exist_ok=True)
            return kod
        return z


def _mir(n=5, **kw):
    """n разных фото по адресам http://x/<i>.png и работы cutout_sync (sku, роль, адрес, sha) + дубль первого фото у другого товара."""
    raws = [_foto(i) for i in range(n)]
    fotki = {f'http://x/{i}.png': raws[i] for i in range(n)}
    jobs = [(f'1:{i}', 'диван', f'http://x/{i}.png', _sha(raws[i])) for i in range(n)] + [('1:dup', 'диван', 'http://x/0.png', _sha(raws[0]))]
    return fotki, jobs, raws


def _krug(monkeypatch, tmp_path, p=None, slot='s', **kw):
    fotki, jobs, raws = _mir(**{k: v for k, v in kw.items() if k == 'n'})
    mir = Set(monkeypatch, fotki, **{k: v for k, v in kw.items() if k != 'n'})
    calls = []
    p = p or _pr(tmp_path)
    kontrol = lambda d: os.makedirs(d, exist_ok=True)  # noqa: E731
    gotovye, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc123', OTP, mir.zapusk(calls), p, slot=slot, kontrol=kontrol)
    return mir, jobs, raws, gotovye, why, calls, p


def test_krug_vse_horosho(monkeypatch, tmp_path):
    mir, jobs, raws, gotovye, why, calls, p = _krug(monkeypatch, tmp_path)
    assert why is None and gotovye == jobs                                   # все шесть работ (дубль фото — тоже), порядок прежний
    assert len(calls) == 1 and calls[0][2] == 0.5                            # один запуск, одна группа, потолок шага
    spec = json.load(open(tmp_path / 'w' / 'spec.json', encoding='utf-8'))
    zad = [j for j in spec['jobs'] if j['id'] != 'kontrol']
    assert [len(j['data']['fotki']) for j in zad] == [2, 2, 1] and spec['procs'] == 1       # 5 разных фото по 2 в задании
    assert len(mir.zaprosy) == 5 and len(set(mir.zaprosy)) == 5              # узел скачал каждое фото один раз (дубль не считается)
    assert set(MS.MASKI) == {_sha(r) for r in raws}
    rgba = MS.maska(raws[1])                                                 # свод: RGBA — цвета фото + альфа узла
    assert rgba.mode == 'RGBA' and rgba.getpixel((0, 0)) == (11, 20, 30, 200)
    s = MS.schetchik(p)
    assert s['podryad'] == 0 and s['vsego_otkazov'] == 0 and s['potracheno_verh'] == 0.5 and not MS.stop_est(p)


def test_krug_otkazy_uzla(monkeypatch, tmp_path):
    # фото 1 — сбой сети, фото 2 — сменилось (sha не тот), фото 3 — узел посчитал чужими весами
    fotki, _j, raws = _mir()
    sha3 = _sha(raws[3])
    mir, jobs, raws, gotovye, why, calls, p = _krug(monkeypatch, tmp_path, p=_pr(tmp_path, otkazov_podryad_max=99),
                                                    net={'http://x/1.png'}, moved={'http://x/2.png'}, chuzhie_vesa={sha3})
    ok = {_sha(raws[0]), _sha(raws[4])}
    assert set(MS.MASKI) == ok                                               # принято только годное и с нашими весами
    assert [j[0] for j in gotovye] == ['1:0', '1:4', '1:dup'] and why is None
    s = MS.schetchik(p)
    assert s['vsego_otkazov'] == 3 and s['podryad'] == 0   # 3 отказа, последнее фото удачное → подряд обнулилось
    with pytest.raises(MS.MaskaNeDoshla):                                    # свод: маски нет — отказ ОДНОГО фото, прогон не встаёт
        MS.maska(raws[1])
    assert not MS.stop_est(p)


def test_krug_otkazy_v_konce_stavyat_stop(monkeypatch, tmp_path):
    mir, jobs, raws, gotovye, why, calls, p = _krug(monkeypatch, tmp_path, p=_pr(tmp_path, otkazov_podryad_max=2),
                                                    net={'http://x/3.png', 'http://x/4.png'})
    assert len(gotovye) == 4 and MS.schetchik(p)['podryad'] == 2 and MS.stop_est(p)          # 2 отказа подряд в конце = порог
    gotovye2, why2 = MS.podgotovit(jobs, str(tmp_path / 'w2'), 'abc', OTP, mir.zapusk(calls), p, slot='s')
    assert gotovye2 == [] and 'stop-файл' in why2 and len(calls) == 1                         # дальше узел не зовётся, снимает только человек
    (tmp_path / 'r.json').write_text(json.dumps({'vklyucheno': True, 'stop_file': p['stop_file'], 'schetchik_file': p['schetchik_file']}), encoding='utf-8')
    monkeypatch.setenv('MASKA_SALAD_RULES', str(tmp_path / 'r.json'))      # maska() читает правила сама: те же stop-файл и счётчик
    with pytest.raises(MS.Stop):
        MS.maska(raws[0])


def test_krug_net_mashiny_stop(monkeypatch, tmp_path):
    fotki, jobs, raws = _mir(3)
    seen = []
    monkeypatch.setattr(MS.subprocess, 'run', lambda argv, check: seen.append(argv) or types.SimpleNamespace(returncode=75))     # salad_recount: машины нет
    p = _pr(tmp_path, otkazov_podryad_max=3)
    MS.zapusk_recount(str(tmp_path / 's.json'), str(tmp_path / 'o'), p, 0.5)
    a = seen[0]
    assert a[a.index('--silent-min') + 1] == '30' and a[a.index('--max-min') + 1] == '45' and a[a.index('--groups') + 1] == '1' and '--apply' not in a
    gotovye, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, lambda sp, out, pp, cap: MS.zapusk_recount(sp, out, pp, cap), p, slot='s',
                                 kontrol=lambda d: os.makedirs(d, exist_ok=True))
    assert gotovye == [] and 'масок Salad нет' in why and 'код 75' in why and 'в отказы фото не считаю' in why
    s = MS.schetchik(p)                                    # Z1648: машины нет = узел не запускался → не отказы фото, stop-файла нет (ложный стоп Z1637)
    assert not MS.stop_est(p) and s['podryad'] == 0 and s['ne_zapuskalsya'] == 3 and 'код 75' in s['prichina_ne_zapuska']
    zvali = []
    MS.podgotovit(jobs, str(tmp_path / 'w2'), 'abc', OTP, lambda *a: zvali.append(1) or 75, p, slot='s', kontrol=lambda d: os.makedirs(d, exist_ok=True))
    assert zvali == [1] and not MS.stop_est(p)                                                # стопа нет — следующий запуск идёт
    MS.stop_postavit(p, 'проба')
    assert MS.podgotovit(jobs, str(tmp_path / 'w3'), 'abc', OTP, lambda *a: 1 / 0, p, slot='s')[1].startswith('stop-файл')       # при stop-файле узел не зовётся


def test_krug_povtor_ne_dublirovat(monkeypatch, tmp_path):
    mir, jobs, raws, g1, w1, calls, p = _krug(monkeypatch, tmp_path)
    maski1 = set(MS.MASKI)
    files1 = sorted(os.listdir(tmp_path / 'w' / 'otvet' / 'maski' / 'm0000'))
    spec1 = json.load(open(tmp_path / 'w' / 'spec.json', encoding='utf-8'))
    g2, w2 = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc123', OTP, mir.zapusk(calls), p, slot='s', kontrol=lambda d: os.makedirs(d, exist_ok=True))
    assert w2 is None and g2 == g1 and set(MS.MASKI) == maski1 and len(MS.MASKI) == 5       # те же маски, не 10
    assert sorted(os.listdir(tmp_path / 'w' / 'otvet' / 'maski' / 'm0000')) == files1       # файлы перезаписаны, копий нет
    assert json.load(open(tmp_path / 'w' / 'spec.json', encoding='utf-8')) == spec1
    assert MS.svesti(str(tmp_path / 'w' / 'otvet'), OTP) == 5 and len(MS.MASKI) == 5         # повторная сверка тех же ответов — снова 5, словарь не растёт
    assert MS.schetchik(p)['potracheno_verh'] == 1.0                                          # деньги слота считаются за КАЖДЫЙ запуск (верхняя оценка)


def test_krug_cherez_cutout_sync(monkeypatch, tmp_path):
    json.dump({'vklyucheno': True, 'stop_file': str(tmp_path / 'stop'), 'schetchik_file': str(tmp_path / 'sch.json'), 'foto_v_zadanii': 2},
              open(tmp_path / 'r.json', 'w'))
    monkeypatch.setenv('MASKA_SALAD_RULES', str(tmp_path / 'r.json'))
    monkeypatch.setenv('MASKA_SALAD_WORK', str(tmp_path / 'rab'))
    sys.path.insert(0, MS.SCOUT)
    import cutout_sync as CS
    ms = CS._ms()
    ms.MASKI.clear()
    monkeypatch.setitem(sys.modules, 'mask_cache', types.SimpleNamespace(gpu_rules=lambda: {'weights': OTP}))
    monkeypatch.setattr(CS.subprocess, 'run', lambda *a, **k: types.SimpleNamespace(stdout='abc123\n', returncode=0))
    fotki, jobs, raws = _mir(3)
    mir = Set(monkeypatch, fotki, net={'http://x/2.png'})
    import konveyer.na_uzle as NU
    monkeypatch.setattr(NU, 'kontrol', lambda d: os.makedirs(d, exist_ok=True))
    monkeypatch.setattr(ms, 'zapusk_recount', mir.zapusk())
    monkeypatch.setattr(CS, 'BACKEND', 'fal')
    assert CS._salad_paket(jobs) is jobs and not mir.zaprosy                                  # не Salad — список как был, узел не зовётся
    monkeypatch.setattr(CS, 'BACKEND', 'salad')
    out = CS._salad_paket(jobs)
    assert [j[0] for j in out] == ['1:0', '1:1', '1:dup']                                     # свод: в вырезку идут только работы с маской (фото 2 — отказ узла)
    assert CS.mask_salad(raws[0]).mode == 'RGBA'
    with pytest.raises(ms.MaskaNeDoshla):
        CS.mask_salad(raws[2])
    ms.stop_postavit(ms.pravila(), 'тест')
    with pytest.raises(CS.FatalBackend):                                                       # stop-файл останавливает весь прогон
        CS.mask_salad(raws[0])
    assert CS._salad_paket(jobs) == []                                                         # и новый пакет не запускается
    ms.MASKI.clear()


def test_nastoyashchij_stop_fajl_testam_ne_vidno(tmp_path):
    """Z1658, доказательство герметичности: в подставном HOME лежит НАСТОЯЩИЙ по виду stop-файл `~/scout-scenes/maska-salad.stop` (в настоящую папку не пишем).
    (1) контроль: без подмены правил он виден (`stop_est(pravila())`) — иначе доказывать нечего; (2) остальные тесты файла в этом HOME зелёные: фикстура `_chisto` его скрывает.
    Мутант «убрать подмену» (нет `MASKA_SALAD_RULES`/HOME в `_chisto`) → шаг (2) красный."""
    dom = tmp_path / 'nastoyashchij_dom'
    (dom / 'scout-scenes').mkdir(parents=True)
    (dom / 'scout-scenes' / 'maska-salad.stop').write_text('stop', encoding='utf-8')
    env = {k: v for k, v in os.environ.items() if k not in ('MASKA_SALAD_RULES', 'MASKA_SALAD', 'MASKA_SALAD_APPLY')}
    env['HOME'] = str(dom)
    koren = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', '..'))
    kontrol = subprocess.run([sys.executable, '-B', '-c', 'from tools.scout.konveyer import maska_salad as MS; print(MS.stop_est(MS.pravila()))'],
                             env=env, cwd=koren, capture_output=True, text=True, timeout=120)
    assert kontrol.stdout.strip() == 'True', kontrol.stdout + kontrol.stderr         # без подмены настоящий stop-файл виден
    r = subprocess.run([sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', os.path.abspath(__file__), '-k', 'not nastoyashchij'],
                       env=env, cwd=koren, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, (r.stdout + r.stderr)[-1500:]
