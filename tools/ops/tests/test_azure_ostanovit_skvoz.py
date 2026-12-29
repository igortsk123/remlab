"""Z182-n12 (celi-napr6 п.3, ведущая №6 29.12): «Остановить сервис» → «Подтвердить» реально останавливает ТОЛЬКО выбранный сервис, остальное и прод-сайт не трогает.
Сквозной путь на заглушках: кнопки бота (поддельный Telegram) пишут файл порогов → тот же файл читает сторож с поддельным Azure (боевая остановка по флагу `boevoj_ostanovka`).
Живых вызовов нет; в тесте флаг включается прямо в файле — в жизни его включает владелец кнопкой. Тест лежит поверх Z182-n3/n9/n10 (test_azure_storozh_ostanovka, test_azure_statistika_bot)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import test_azure_bot_klyuch as T  # noqa: E402
from test_azure_storozh_boevoj import G, OBL, s, sv_stend, vmid  # noqa: E402,F401  (фикстура s — стенд сторожа)
from test_azure_storozh_ostanovka import cpu1, flag, log_ostanovok, posle, zapisi  # noqa: E402

PG_PROD = dict(tegi={'remlab-servis': '12:remlab-pg-prod', 'remlab-zashchita': 'prod-sajt'})


def stend_bez_flaga(s):
    """Группа: база (сервис 12), вторая база с меткой защиты (прод), blob-хранилище (5), простаивающая видеокарта и cpu1 (метка 2)."""
    sv_stend(s, 12, ras=1.0)                                                                       # remlab-pg-uk — выбираемая
    s.fa.servis('Microsoft.DBforPostgreSQL/flexibleServers', 'remlab-pg-prod', 12, kind=None, **PG_PROD)
    s.fa.servis('Microsoft.Storage/storageAccounts', 'remlabblobhot', 5, kind='StorageV2')
    s.fa.vm('vm-gpu', tag='z113-1', sku='Standard_NC24ads_A100_v4', cpu=0.5)
    cpu1(s, cpu=1.0)


def knopka_ostanovit(tmp_path, kluch):
    """Владелец жмёт «Остановить сервис» → сервис → «Подтвердить»; возвращает файл порогов бота (после вопроса он ещё НЕ тронут)."""
    mir = T.Mir()
    papka = tmp_path / 'bot'
    papka.mkdir()
    b, pf, _zh = T.bot_porogi(papka, mir)
    do = pf.read_text()
    b.obrabotat(T.cb('ostanovit'))
    b.obrabotat(T.cb('sv:' + kluch, n=2))
    assert pf.read_text() == do and json.loads(pf.read_text()).get('servisy_vkl', {}) == {}       # вопрос показан — файл цел
    b.obrabotat(T.cb('pg_da:' + T.zapros_id(mir), n=3))
    assert json.loads(pf.read_text())['servisy_vkl'] == {kluch: False}
    assert T.vne_telegram(mir) == []                                                               # бот сам Azure не трогает
    return pf


def peredat_storozhu(s, pf):
    """В жизни файл порогов один (ссылка на общий); в тесте — копия записи бота + флаг боевой остановки."""
    s.porogi.write_text(pf.read_text())
    flag(s, boevoj_ostanovka=True)


def test_postgres_podtverzhden_gasitsya_tolko_ona_ostalnoe_i_prod_cely(s, tmp_path):
    stend_bez_flaga(s)
    pf = knopka_ostanovit(tmp_path, 'postgres')
    s.tik('chitat')
    assert s.fa.zapisi() == []                                                                     # файл у сторожа ещё без остановки — тишина
    peredat_storozhu(s, pf)
    s.tik('chitat', posle(s, 2))
    s.tik('chitat', posle(s, 5))
    z = s.fa.zapisi()
    assert len(z) == 1 and z[0][0] == 'POST' and z[0][1].split('?')[0].endswith('/remlab-pg-uk/stop'), z   # одна запись в Azure — «стоп» выбранной базы
    assert not any('remlab-pg-prod' in u or 'remlabblobhot' in u or 'vm-gpu' in u or 'remlab-cpu1' in u for _, u in z)
    assert s.fa.vms[vmid('vm-gpu')]['run'] is True and s.fa.vms[vmid('remlab-cpu1')]['run'] is True
    lg = log_ostanovok(s)
    assert [x['resurs'] for x in lg] == ['remlab-pg-uk']
    t = ' '.join(s.outbox())
    assert 'remlab-pg-prod' not in t.split('⛔ Остановка')[1].split('\n')[0]                        # прод-базу в «остановил» не называли


def test_vybran_drugoj_servis_postgres_ne_trogaem(s, tmp_path):
    stend_bez_flaga(s)
    pf = knopka_ostanovit(tmp_path, 'gpt')                                                          # выбрали GPT; в группе GPT-ресурсов нет
    peredat_storozhu(s, pf)
    s.tik('chitat')
    s.tik('chitat', posle(s, 2))
    assert s.fa.zapisi() == [] and log_ostanovok(s) == []


def test_prod_baza_s_metkoj_zashchity_ne_gasitsya_dazhe_kogda_vybran_ee_servis(s, tmp_path):
    sv_stend(s, 12, ras=1.0, tegi=PG_PROD['tegi'])                                                  # в группе ТОЛЬКО прод-база (метка защиты)
    pf = knopka_ostanovit(tmp_path, 'postgres')
    peredat_storozhu(s, pf)
    for k in range(4):
        s.tik('chitat', posle(s, 2 * k))
    assert s.fa.zapisi() == [] and log_ostanovok(s) == []


def test_bez_podtverzhdeniya_storozh_ne_dvigaetsya(s, tmp_path):
    """Нажали «Остановить сервис» → вопрос, но не «Подтвердить»: файл не тронут, сторож (даже с флагом) ничего не гасит."""
    stend_bez_flaga(s)
    mir = T.Mir()
    papka = tmp_path / 'bot'
    papka.mkdir()
    b, pf, _zh = T.bot_porogi(papka, mir)
    b.obrabotat(T.cb('ostanovit'))
    b.obrabotat(T.cb('sv:postgres', n=2))
    b.obrabotat(T.cb('pg_net:' + T.zapros_id(mir), n=3))                                            # «Отмена»
    assert json.loads(pf.read_text()).get('servisy_vkl', {}) == {}
    peredat_storozhu(s, pf)
    s.tik('chitat')
    s.tik('chitat', posle(s, 2))
    assert s.fa.zapisi() == [] and log_ostanovok(s) == []
