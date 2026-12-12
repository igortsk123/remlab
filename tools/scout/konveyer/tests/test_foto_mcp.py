"""Фото на странице конвейеров — оригинал из MCP каталога без уменьшения (TG 5432)."""
import io
import os

from PIL import Image

from tools.scout.konveyer import foto_mcp as FM
from tools.scout.konveyer import stranica_konvejerov as P

CDN = 'https://cdn.servicecdn.ru/@wmp-core/img/v1/'


def _png(w, h):
    b = io.BytesIO()
    Image.new('RGBA', (w, h), (120, 80, 60, 255)).save(b, 'PNG')
    return b.getvalue()


def test_adres_originala_bez_preobrazovanij():
    tovar = {'images': [CDN + 'rs:fit:1148:594/AAAA.jpg', 'https://kinescope.io/x', CDN + 'pd:0/rs:fill:1268:840/BBBB.jpg']}
    assert FM.adres_originala(tovar, CDN + 'rs:fit:800:600/BBBB.jpg') == CDN + 'BBBB.png'
    assert FM.adres_originala(tovar, None) == CDN + 'AAAA.png'
    assert FM.adres_originala({'images': []}, None) is None
    assert FM.slug_iz('https://go.example/?goto=https%3A%2F%2Fwww.divan.ru%2Fproduct%2Ftumba-x') == 'tumba-x'


def test_na_stranice_razmer_ne_menshe_originala(tmp_path):
    orig = _png(3890, 2593)
    zaprosy = []
    kesh, out = str(tmp_path / 'kesh'), str(tmp_path / 'out')
    n = FM.dokachat(['112923:1'], kesh, katalog=lambda ns: {'112923:1': ('https://www.divan.ru/product/tumba-x', None)},
                    mcp=lambda slug: zaprosy.append(slug) or {'images': [CDN + 'rs:fit:254:254/AAAA.jpg']},
                    kachat=lambda url: zaprosy.append(url) or orig)
    assert n == 1 and zaprosy == ['tumba-x', CDN + 'AAAA.png']
    prevyu, krupno = P.foto_na_stranitsu(None, '112923:1', out, FM.original('112923:1', kesh))
    assert open(os.path.join(out, krupno), 'rb').read() == orig
    assert Image.open(os.path.join(out, krupno)).size == (3890, 2593)
    assert max(Image.open(os.path.join(out, prevyu)).size) == P.PREVYU
    assert FM.dokachat(['112923:1'], kesh, katalog=None, mcp=None, kachat=None) == 0


def test_bez_originala_vyrezka_ne_uzhimaetsya(tmp_path):
    src = tmp_path / 'rgba.png'
    src.write_bytes(_png(2000, 1000))
    prevyu, krupno = P.foto_na_stranitsu(str(src), '112923:2', str(tmp_path / 'out'))
    assert prevyu == krupno and Image.open(tmp_path / 'out' / krupno).size == (2000, 1000)
