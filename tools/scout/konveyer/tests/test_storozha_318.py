"""Сторожа четырёх P1 совета 318 (директор 13.12): по боевому пути — шаг → паспорт → итог → страница → код выхода.

Проверки самих функций — у авторов правок (test_k2_brak, test_partii_75, test_stranica_konvejerov_etapy); здесь — что звенья не разошлись между собой:
подменены только чужие машины и платные шаги, а шаг, о котором речь, оркестратор и страница — настоящие."""
import json
import os
import struct
import subprocess
import time

import pytest
from PIL import Image

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import pasport as P
from tools.scout.konveyer import run as R
from tools.scout.konveyer import shag_cvet as SC
from tools.scout.konveyer import shag_forma_post as FP
from tools.scout.konveyer import stranica as S
from tools.scout.konveyer import stranica_konvejerov as SK

N = '112923:10000000000000000001'
TUT = os.path.dirname(os.path.abspath(R.__file__))
VYHODY = {'put': 'rgba', 'gen': 'glb_syroy', 'forma': 'glb_forma', 'shvy': 'glb_shvy', 'cvet': 'glb_cvet', 'upak': 'glb', 'list': 'list'}


def _glb(put, **lishnee):
    """Настоящий заголовок GLB: без картинок и цвета вершин — голая форма генератора. Больше 5 КБ: меньшее страница моделью не считает."""
    j = json.dumps(dict({"asset": {"version": "2.0", "extras": "x" * 6000}, 'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}]}, **lishnee)).encode()
    j += b' ' * (-len(j) % 4)
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'wb') as f:
        f.write(struct.pack('<4sII', b'glTF', 2, 20 + len(j)) + struct.pack('<I4s', len(j), b'JSON') + j)
    return str(put)


def _kartinka(put):
    Image.new("RGBA", (8, 8), (90, 60, 40, 255)).save(put)
    return put


def _konvejer(papka, shagi, nastoyashchie):
    """Один товар через настоящий оркестратор и настоящий файл шагов конвейера; шаги вне `nastoyashchie` — заглушки «прошла». → (паспорт, сколько раз звали gen)."""
    cfg = R.zagruzit_konfig(os.path.join(TUT, shagi))
    zvali = []

    def zaglushka(imya):
        def f(t, k):
            zvali.append(imya)
            vyhod = VYHODY.get(imya)
            if not vyhod:
                return K.Rezultat("proshla")
            put = t.novyj_put(vyhod)
            os.makedirs(os.path.dirname(put), exist_ok=True)
            return K.Rezultat("proshla", vyhod={vyhod: _kartinka(put) if vyhod == "rgba" else _glb(put)})
        return f

    podmena = {im: (nastoyashchie.get(im) or zaglushka(im), '1') for im in cfg['poryadok']}
    kontekst = K.Kontekst(papka_progona=str(papka), versiya_koda='test', potolok=3.0, dop={'zamok_tovarov': False})
    R.vypolnit([N], kontekst, cfg, podmena, log=lambda *a, **kw: None)
    return P.Pasport.otkryt(K.papka_tovara(str(papka), N), N).d, zvali.count('gen')


def _na_stranice(papka, klyuch, out, byli=None, **istochniki):
    """Товар на странице конвейеров по настоящей записи вкладки из konvejery.json; источники заменены временными. → (товар, показанные версии)."""
    with open(os.path.join(TUT, 'konvejery.json'), encoding='utf-8') as f:
        k = next(x for x in json.load(f)['konvejery'] if x['klyuch'] == klyuch)
    svoi = ('progony', 'modeli', 'itogi', 'pereschet', 'komnata', 'ne_brat')      # пути DEV (/mnt/hdd, ~/remlab-logs) тест не читает и не пишет
    k = dict({a: z for a, z in k.items() if a not in svoi}, progony=[str(papka)], **istochniki)
    t = SK.tovary_konvejera(k, {}, SK.Otpechatki({}), byli or {}, {}, str(out))[N]
    return t, SK.pokazat(t)


@pytest.mark.parametrize('postanovka,brak', [
    ({'status': 'godna', 'glazom': ['наклон на глаз'], 'prichiny': []}, False),
    ({'status': 'ne_provereno', 'ne_provereno': ['мерка не считается'], 'prichiny': []}, False),
    ({'status': 'brak', 'prichiny': [{'kod': 'dyra', 'tekst': 'дыра'}]}, True),
], ids=['glazom', 'ne_provereno', 'brak'])
def test_k2_reshaet_glaz_na_proverke_a_ne_brak(tmp_path, monkeypatch, postanovka, brak):
    """P1 №1: что пишет настоящий шаг формы к2, то и читают итог и обе страницы; «брак» остаётся браком."""
    monkeypatch.setattr(FP.KD, 'est', lambda t: False)
    monkeypatch.setattr(FP.F, 'kartochka', lambda t, k: {'role': 'sofa', 'name': 'x', 'card_cm': [200, 80, 90], 'params': {}})
    monkeypatch.setattr(FP.PS, 'postanovka', lambda *a, **kw: dict(postanovka))
    monkeypatch.setattr(FP, 'postavit', lambda src, dst, h, card: _glb(dst) and {})
    monkeypatch.setattr(FP, 'proverki_formy', lambda *a: {'itog': 'ok', 'prichiny': [], 'ne_provereno': []})
    d, gen = _konvejer(tmp_path / 'progon', 'shagi-k2.json', {'forma': FP.run})
    assert (d['itog']['status'] == 'ne_gotovo') is brak, d['itog']
    assert (S.razobrat(d)[0] == 'forma') is brak, S.razobrat(d)
    vid = SK.vid_tovara(_na_stranice(tmp_path / 'progon', 'k2', tmp_path / 'out')[1])
    assert vid == ('brak' if brak else 'proverka'), vid
    if not brak:
        assert gen == 1, 'не брак — платную генерацию не повторяем'


@pytest.mark.parametrize('shagi', ['shagi-k3.json', 'shagi-k4.json'])
def test_cvet_bez_chastej_ne_daet_goden(tmp_path, shagi):
    """P1 №2: настоящий шаг цвета под настоящими настройками конвейера без меток частей → товар не «готово»."""
    assert _konvejer(tmp_path / 'kontrol', shagi, {})[0]['itog']['status'] == 'gotovo', 'сторож не пустой: с пройденным цветом товар «готово»'
    d, _ = _konvejer(tmp_path / 'progon', shagi, {'cvet': SC.run})
    cvet = next(z for z in d['shagi'] if z['imya'] == 'cvet')
    assert cvet['status'] == 'ne_provereno' and 'нет меток частей' in cvet['prichina'], cvet
    assert d['itog']['status'] != 'gotovo', d['itog']
    assert S.razobrat(d)[0] != 'gotovo'


@pytest.mark.parametrize('klyuch,shagi', [('k3', 'shagi-k3.json'), ('k4', 'shagi-k4.json')])
def test_stranica_ne_pokazyvaet_goluyu_formu_ni_iz_odnogo_istochnika(tmp_path, monkeypatch, klyuch, shagi):
    """P1 №3: голая форма не попадает на вкладку ни из паспорта, ни из папки моделей, ни из памяти прежней страницы."""
    monkeypatch.setattr(SK.ZP, "razmery", lambda *a, **kw: (80.0, 45.0, 40.0))       # размеры карточки есть, как у товара
    _konvejer(tmp_path / 'progon', shagi, {})                                  # все GLB заглушек — голые
    out = tmp_path / 'out'
    iz_papki = _glb(tmp_path / 'modeli' / f'{N.replace(":", "_")}.glb', scene=0)
    staroe = time.time() - SK.MOLODOJ - 60
    os.utime(iz_papki, (staroe, staroe))
    _glb(out / 'm' / 'staraya.glb', scenes=[])
    pamyat = SK.versiya(SK.pustoj_tovar(), iz_papki, 'staraya')
    byli = {N: {'staraya': dict(pamyat, fajl='m/staraya.glb', src='')}}
    modeli = [str(tmp_path / 'modeli' / '*.glb')]

    kontrol, _ = _na_stranice(tmp_path / 'progon', 'k1', out, byli, modeli=modeli)
    assert len(kontrol['versii']) == 3, 'сторож не пустой: без запрета все три источника дают по голой модели'
    t, vidimye = _na_stranice(tmp_path / 'progon', klyuch, out, byli, modeli=modeli)
    assert vidimye and all(v.get('zapas') and not SK.golaya(v, str(out)) for v in vidimye), vidimye
    assert all(v.get('zapas') for v in t['versii'].values()), 'голых не осталось и среди скрытых версий'
    assert SK.vid_tovara(vidimye) == 'proverka' and vidimye[0]['pochemu'].startswith('Не дошёл: покраска')


def _git(repo, *a):
    subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *a],
                   check=True, capture_output=True)


def test_platnaya_partiya_tolko_s_chistogo_main(tmp_path, monkeypatch, capsys):
    """P1 №4: одна команда с настоящей проверкой git (не подменённой) — из ветки или с правкой в коде партия из 10 не стартует."""
    for k in [k for k in os.environ if k.startswith('GIT_')]:
        monkeypatch.delenv(k)
    repo = tmp_path / 'repo'
    kod = repo / 'tools' / 'scout' / 'konveyer'
    kod.mkdir(parents=True)
    (kod / 'kontrakt.py').write_text('1\n', encoding='utf-8')
    _git(repo, 'init', '-q')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'a')
    _git(repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    with open(os.path.join(os.path.dirname(R.__file__), '..', 'rules', 'konvejery-75.json'), encoding='utf-8') as f:
        pravila = dict(json.load(f), schet_deneg=str(tmp_path / 'schet'))       # общий счёт денег — во временной папке
    (tmp_path / 'pravila.json').write_text(json.dumps(pravila), encoding='utf-8')
    (tmp_path / 'spisok.txt').write_text(''.join(f'112923:{10000000000000000000 + i}\n' for i in range(10)), encoding='utf-8')
    (tmp_path / 'dop.json').write_text('{"glaz": false}', encoding='utf-8')
    poshli = []
    monkeypatch.setattr(R, 'PRAVILA_PARTII', str(tmp_path / 'pravila.json'))
    monkeypatch.setattr(R.K, '__file__', str(kod / 'kontrakt.py'))              # «своя копия» кода = временный репозиторий
    monkeypatch.setattr(R, '_prichina_ne_main', lambda: R.K.ne_s_main())
    monkeypatch.setattr(R, '_vypolnit', lambda nomera, k, *a: poshli.append(k) or {'tovarov': 10, 'itogi': {}, 'potracheno': 0.0})

    def zapusk(papka):
        return R.main(['--spisok', str(tmp_path / 'spisok.txt'), '--papka', str(tmp_path / papka), '--dop', str(tmp_path / 'dop.json'),
                       '--shagi', os.path.join(TUT, 'shagi.json')])

    assert zapusk('s-main') == 0 and poshli[-1].dop['vorota'] is True, 'сторож не пустой: с чистого main партия идёт, и с воротами'
    (kod / 'kontrakt.py').write_text('2\n', encoding='utf-8')
    assert zapusk('pravka') == 5 and len(poshli) == 1 and 'kontrakt.py' in capsys.readouterr().err
    _git(repo, 'commit', '-qam', 'v-vetke')
    assert zapusk('vetka') == 5 and len(poshli) == 1 and 'origin/main' in capsys.readouterr().err
