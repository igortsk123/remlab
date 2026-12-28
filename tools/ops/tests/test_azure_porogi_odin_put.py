"""Z181 (директор 28.12): ОДИН файл порогов во всём коде — `/etc/remlab-guard.d/porogi.json`.

Причина: бот ключа читал и писал `/etc/remlab-guard-porogi/porogi.json`, сторож, контроллер, ворота GPT и сводка — `/etc/remlab-guard.d/porogi.json`;
ссылка между ними превратилась в два разных файла (потолок GPT «из 30» при 100, cpu 600 против 800). Теперь:
  1. старый путь не встречается ни в одном файле кода (кроме двух мест, где он — папка, на которую указывает ссылка: юнит бота и тесты юнита);
  2. все, кто читает пороги, названы одним и тем же путём;
  3. бот пишет в файл ПО ссылке (ссылка цела, второго файла не появляется)."""
import os
import re
import subprocess
import sys

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'bot'))
import klyuch_bot as B  # noqa: E402

ODIN_PUT = '/etc/remlab-guard.d/porogi.json'
STARYJ = '/etc/remlab-guard' + '-porogi'                       # склеено: этот файл сам не должен совпасть с запретным текстом
SUFFIKSY = ('.py', '.sh', '.ts', '.tsx', '.js', '.mjs', '.service', '.conf', '.timer', '.json', '.yml', '.yaml')
# где старая папка законна: она — цель ссылки, юнит бота обязан иметь на неё право записи (ReadWritePaths); тесты юнита это проверяют
RAZRESHENO = {
    'infra/azure-guard/remlab-guard-bot.service': 1,
    'tools/ops/tests/test_azure_bot_klyuch.py': 3,
}
SAM = 'tools/ops/tests/test_azure_porogi_odin_put.py'


def otslezhivaemye():
    out = subprocess.run(['git', '-C', KORNI, 'ls-files', '-z'], capture_output=True, check=True).stdout.decode('utf-8')
    return [p for p in out.split('\0') if p.endswith(SUFFIKSY)]


def test_staryj_put_porogov_nigde_v_kode():
    nashli = {}
    for p in otslezhivaemye():
        if p == SAM:
            continue
        try:
            t = open(os.path.join(KORNI, p), encoding='utf-8').read()
        except (OSError, UnicodeDecodeError):
            continue
        n = t.count(STARYJ)
        if n:
            nashli[p] = n
    assert nashli == RAZRESHENO, f'старый путь порогов {STARYJ} найден не там, где разрешено: {nashli}'


def test_vse_chitayut_odin_put():
    """Читатели порогов: бот, ворота GPT, сводка (отправка и подсчёт), юниты сторожа (основной и drop-in)."""
    def iz(p, rx):
        return re.findall(rx, open(os.path.join(KORNI, p), encoding='utf-8').read(), re.M)
    assert B.POROGI_FILE == ODIN_PUT
    for p in ('tools/azure/storozh/gpt_vorota.py', 'tools/azure/svodka/svodka_otpravit.py', 'tools/azure/svodka/svodka_sutki.py'):
        assert iz(p, r"^POROGI = '([^']+)'") == [ODIN_PUT], p
    for p in ('infra/azure-guard/remlab-guard.service', 'infra/azure-guard/remlab-guard.service.d/chtenie.conf'):
        assert iz(p, r'--porogi (\S+)') == [ODIN_PUT], p


def test_bot_pishet_v_fajl_po_ssylke_ssylka_cela(tmp_path):
    cel = tmp_path / 'papka-bota'
    cel.mkdir()
    fajl = cel / 'porogi.json'
    fajl.write_text('{"chas": 1}', encoding='utf-8')
    d = tmp_path / 'remlab-guard.d'
    d.mkdir()
    ssylka = d / 'porogi.json'
    ssylka.symlink_to(fajl)
    B.zapisat_porogi(str(ssylka), {'chas': 8})
    assert ssylka.is_symlink() and os.path.realpath(ssylka) == str(fajl), 'ссылка заменена обычным файлом — снова два файла'
    assert fajl.read_text(encoding='utf-8') == '{"chas": 8}'
    assert sorted(p.name for p in d.iterdir()) == ['porogi.json'] and sorted(p.name for p in cel.iterdir()) == ['porogi.json']   # временного файла нет
    assert (fajl.stat().st_mode & 0o777) == 0o644


def test_bot_pishet_obychnyj_fajl_kak_ran_she(tmp_path):
    f = tmp_path / 'porogi.json'
    B.zapisat_porogi(str(f), {'chas': 3})
    assert f.read_text(encoding='utf-8') == '{"chas": 3}' and [p.name for p in tmp_path.iterdir()] == ['porogi.json']
