"""Z181 (директор 28.12): сторож следит, что /etc/remlab-guard.d/porogi.json — ссылка на /etc/remlab-guard-porogi/porogi.json (там пишет бот).
Причина: 28.12 15:26 `sed -i` по ссылке сделал из неё обычный файл — бот писал в одну копию, сторож и контроллер читали другую («из 30» при 100, cpu 600 против 800).
Стенд (поддельный Azure) — из test_azure_storozh_boevoj; реальные /etc не трогаем: пути подменяются на временные."""
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_storozh_boevoj import G, T0, s  # noqa: E402,F401  (фикстура s — из стенда)

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))


def stend_s_celyu(s, monkeypatch, tmp_path):
    """Боевым путём порогов считаем файл стенда; «папка бота» — отдельная временная."""
    cel = tmp_path / 'papka-bota' / 'porogi.json'
    cel.parent.mkdir()
    cel.write_text(s.porogi.read_text(encoding='utf-8'), encoding='utf-8')
    monkeypatch.setattr(G, 'POROGI_ETC', str(s.porogi))
    monkeypatch.setattr(G, 'POROGI_CEL', str(cel))
    return cel


def sdelat_ssylku(put, cel):
    tmp = str(put) + '.novaya'
    os.symlink(cel, tmp)
    os.replace(tmp, put)                                      # ссылка на месте обычного файла (то, что делает `sudo ln -sfn`)


def soobshcheniya(s, chast='файл порогов'):
    return [t for t in s.outbox() if chast in t]


def test_obychnyj_fajl_vmesto_ssylki_dayot_odnu_trevogu_potom_raz_v_6_chasov_potom_snova_ssylka(s, monkeypatch, tmp_path):
    cel = stend_s_celyu(s, monkeypatch, tmp_path)
    s.tik('boevoj', now=T0)                                   # s.porogi — обычный файл: ссылка «сломана»
    ob = soobshcheniya(s)
    assert len(ob) == 1 and '❗' in ob[0] and 'обычный файл' in ob[0] and str(cel) in ob[0] and 'sed -i' in ob[0], ob
    assert any('файл порогов' in x and 'обычный файл' in x for x in s.zhurnal())                 # и в историю тревог
    s.tik('boevoj', now=T0 + timedelta(minutes=5))
    s.tik('boevoj', now=T0 + timedelta(hours=5))
    assert len(soobshcheniya(s)) == 1                                                            # не чаще раза в 6 часов
    s.tik('boevoj', now=T0 + timedelta(hours=6, minutes=1))
    assert len(soobshcheniya(s)) == 2
    sdelat_ssylku(s.porogi, cel)                                                                 # директор вернул ссылку
    s.tik('boevoj', now=T0 + timedelta(hours=6, minutes=10))
    vse = soobshcheniya(s)
    assert len(vse) == 3 and any('снова ссылка' in t for t in vse), vse
    s.tik('boevoj', now=T0 + timedelta(hours=7))
    s.tik('boevoj', now=T0 + timedelta(hours=14))
    assert len(soobshcheniya(s)) == 3                                                            # цела — тишина


def test_ssylka_na_chuzhoj_fajl_tozhe_trevoga(s, monkeypatch, tmp_path):
    stend_s_celyu(s, monkeypatch, tmp_path)
    chuzhoj = tmp_path / 'drugoj.json'
    chuzhoj.write_text(s.porogi.read_text(encoding='utf-8'), encoding='utf-8')
    sdelat_ssylku(s.porogi, chuzhoj)
    s.tik('boevoj', now=T0)
    ob = soobshcheniya(s)
    assert len(ob) == 1 and 'ведёт не туда' in ob[0] and str(chuzhoj) in ob[0], ob


def test_cela_ssylka_tishina(s, monkeypatch, tmp_path):
    cel = stend_s_celyu(s, monkeypatch, tmp_path)
    sdelat_ssylku(s.porogi, cel)
    for k in range(3):
        s.tik('boevoj', now=T0 + timedelta(hours=7 * k))
    assert soobshcheniya(s) == [] and not any('файл порогов' in x for x in s.zhurnal())


def test_ne_boevoj_put_ne_proveryaetsya(s):
    """Пробы и прочие тесты читают свои файлы — чужой путь порогов тревогу не даёт (проверяется только /etc/remlab-guard.d/porogi.json)."""
    s.tik('boevoj', now=T0)
    assert soobshcheniya(s) == []


def test_funkciya_prichiny(tmp_path):
    cel = tmp_path / 'cel.json'
    cel.write_text('{}')
    put = tmp_path / 'put.json'
    assert 'файла нет' in G.porogi_ssylka_ne_cela(str(put), str(cel))
    put.write_text('{}')
    assert 'обычный файл' in G.porogi_ssylka_ne_cela(str(put), str(cel))
    put.unlink()
    put.symlink_to(cel)
    assert G.porogi_ssylka_ne_cela(str(put), str(cel)) is None


def test_boevye_puti_i_dokument():
    assert G.POROGI_ETC == '/etc/remlab-guard.d/porogi.json' and G.POROGI_CEL == '/etc/remlab-guard-porogi/porogi.json'
    yunit = open(os.path.join(KORNI, 'infra', 'azure-guard', 'remlab-guard-bot.service'), encoding='utf-8').read()
    assert f'-{os.path.dirname(G.POROGI_CEL)}' in yunit                                          # бот вправе писать именно в папку цели
    dok = open(os.path.join(KORNI, 'infra', 'azure-guard', 'sudo-ustanovka.md'), encoding='utf-8').read()
    assert 'ТОЛЬКО в /etc/remlab-guard-porogi/porogi.json' in dok and 'sed -i' in dok
