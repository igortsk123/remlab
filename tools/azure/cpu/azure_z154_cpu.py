#!/usr/bin/env python3
"""Z154 п.3 · CPU-машина Azure для тяжёлых прогонов (владелец TG 6380: тяжёлое — с pakardev в Azure). Лист: cpu-z154.sh <команда>.
    proba      только чтение: квота, размер, цена, what-if и validate шаблона; ничего не создаёт
    sozdat     создать машину remlab-cpu1 (D8as_v5, 8 ядер, 32 ГБ, обычная цена, диск 200 ГБ, свой IP; ssh только с нашего адреса) + самоостановка через ZHIZN_CH ч
    status     состояние, адрес, сколько работает, сколько потрачено сегодня по прикидке
    start      запустить остановленную
    stop       остановить и освободить (deallocate): за вычисления платить перестаём, диск остаётся (копейки)
    dostup     поменять разрешённый адрес для ssh на нынешний адрес pakardev (если он сменился)
    sinhr <sha> [<папка-git>]   залить репо на машину на нужном SHA (bundle по ssh)
Предел трат на CPU — 5 долл./сутки (владелец, ❓407): 0,368 долл./ч × ZHIZN_CH(11 по умолчанию) = 4,05 + диск и адрес ≈ 0,5. Ничего не удаляется. Секреты не печатаются."""
from __future__ import annotations

import base64
import datetime
import json
import os
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import azure_sozdat as S  # noqa: E402
import azure_z154 as Z  # noqa: E402

IMYA = 'remlab-cpu1'
SKU = 'Standard_D8as_v5'
DISK_GB = 200
ZHIZN_CH = float(os.environ.get('ZHIZN_CH', '11'))
SUTKI_USD = 5.0
KLYUCH = os.path.expanduser('~/.ssh/remlab_azure')
REPO = '/home/remlab/repo'
VENV = '/home/remlab/venv-scout'


def teg_cpu(do: datetime.datetime | None = None) -> dict:
    t = Z.tegi('cpu', 'cpu-z154', '2:cpu-mashina')
    if do:
        t['remlab-do'] = S.utc_iso(do)
        t['remlab-start'] = S.utc_iso(datetime.datetime.now(datetime.timezone.utc))
    return t


def moj_ip() -> str:
    return urllib.request.urlopen('https://api.ipify.org', timeout=15).read().decode().strip()


def cloud_init() -> str:
    fr = open(os.environ.get('SCOUT_FREEZE') or '/tmp/claude-1000/s/513769738095/scratchpad/scout-freeze.txt', encoding='utf-8').read()
    fr = ''.join(x for x in fr.splitlines(True) if not x.startswith(('torch==', 'torchvision==')))
    b64 = base64.b64encode(fr.encode()).decode()
    ust = ('#!/bin/bash\nset -x\ncd /home/remlab\n'
           'curl -LsSf https://astral.sh/uv/install.sh | sh\nexport PATH=$HOME/.local/bin:$PATH\n'
           f'uv venv --python 3.14 {VENV}\n'
           f'uv pip install --python {VENV}/bin/python --index-url https://download.pytorch.org/whl/cpu torch torchvision\n'
           f'uv pip install --python {VENV}/bin/python -r /home/remlab/scout-freeze.txt\n'
           f'{VENV}/bin/python -c "import torch, numpy, scipy, cv2, trimesh, pytest; print(torch.__version__)"\n'
           'echo gotovo > /home/remlab/ustanovka.gotovo\n')
    ub = base64.b64encode(ust.encode()).decode()
    return ('#cloud-config\npackage_update: true\npackages: [git, jq, curl, unzip, tar, build-essential, libgl1, libglib2.0-0, rsync, tmux, postgresql-client, htop]\n'
            'write_files:\n'
            f' - {{path: /home/remlab/scout-freeze.txt, encoding: b64, content: {b64}, defer: true}}\n'
            f' - {{path: /home/remlab/ustanovka.sh, encoding: b64, permissions: "0755", content: {ub}, defer: true}}\n'
            'runcmd:\n'
            ' - [bash, -c, "chown -R remlab:remlab /home/remlab; su remlab -c \'bash /home/remlab/ustanovka.sh\' > /var/log/z154-ustanovka.log 2>&1"]\n')


def shablon_cpu(ip_nash: str, par: dict) -> tuple[dict, dict]:
    api_n, api_c = '2024-05-01', '2024-07-01'
    vnet, nsg, pip, nic = IMYA + '-vnet', IMYA + '-nsg', IMYA + '-ip', IMYA + '-nic'
    tg = "[parameters('tegi')]"
    res = [
        {'type': 'Microsoft.Network/networkSecurityGroups', 'apiVersion': api_n, 'name': nsg, 'location': S.REGION, 'tags': tg,
         'properties': {'securityRules': [
             {'name': 'ssh-tolko-nash-adres', 'properties': {'priority': 100, 'direction': 'Inbound', 'access': 'Allow', 'protocol': 'Tcp', 'sourcePortRange': '*',
                                                             'destinationPortRange': '22', 'sourceAddressPrefix': ip_nash + '/32', 'destinationAddressPrefix': '*'}},
             {'name': 'zapretit-ostalnoe-vhodyashchee', 'properties': {'priority': 4000, 'direction': 'Inbound', 'access': 'Deny', 'protocol': '*', 'sourcePortRange': '*',
                                                                       'destinationPortRange': '*', 'sourceAddressPrefix': '*', 'destinationAddressPrefix': '*'}}]}},
        {'type': 'Microsoft.Network/virtualNetworks', 'apiVersion': api_n, 'name': vnet, 'location': S.REGION, 'tags': tg,
         'dependsOn': [f"[resourceId('Microsoft.Network/networkSecurityGroups', '{nsg}')]"],
         'properties': {'addressSpace': {'addressPrefixes': ['10.78.0.0/24']},
                        'subnets': [{'name': 'cpu', 'properties': {'addressPrefix': '10.78.0.0/24', 'networkSecurityGroup': {'id': f"[resourceId('Microsoft.Network/networkSecurityGroups', '{nsg}')]"}}}]}},
        {'type': 'Microsoft.Network/publicIPAddresses', 'apiVersion': api_n, 'name': pip, 'location': S.REGION, 'tags': tg, 'sku': {'name': 'Standard'},
         'properties': {'publicIPAllocationMethod': 'Static'}},
        {'type': 'Microsoft.Network/networkInterfaces', 'apiVersion': api_n, 'name': nic, 'location': S.REGION, 'tags': tg,
         'dependsOn': [f"[resourceId('Microsoft.Network/virtualNetworks', '{vnet}')]", f"[resourceId('Microsoft.Network/publicIPAddresses', '{pip}')]"],
         'properties': {'ipConfigurations': [{'name': 'ip1', 'properties': {
             'privateIPAllocationMethod': 'Dynamic',
             'subnet': {'id': f"[resourceId('Microsoft.Network/virtualNetworks/subnets', '{vnet}', 'cpu')]"},
             'publicIPAddress': {'id': f"[resourceId('Microsoft.Network/publicIPAddresses', '{pip}')]", 'properties': {'deleteOption': 'Delete'}}}}]}},
        {'type': 'Microsoft.Compute/virtualMachines', 'apiVersion': api_c, 'name': IMYA, 'location': S.REGION, 'tags': tg,
         'dependsOn': [f"[resourceId('Microsoft.Network/networkInterfaces', '{nic}')]"],
         'properties': {
             'hardwareProfile': {'vmSize': SKU}, 'priority': 'Regular',
             'storageProfile': {'imageReference': dict(S.OBRAZY['2404'], publisher='Canonical', version='latest'),
                                'osDisk': {'createOption': 'FromImage', 'diskSizeGB': DISK_GB, 'managedDisk': {'storageAccountType': 'StandardSSD_LRS'}, 'deleteOption': 'Delete'}},
             'osProfile': {'computerName': 'remlab-cpu1', 'adminUsername': 'remlab', 'customData': "[parameters('customData')]",
                           'linuxConfiguration': {'disablePasswordAuthentication': True, 'ssh': {'publicKeys': [{'path': '/home/remlab/.ssh/authorized_keys', 'keyData': "[parameters('sshKey')]"}]}}},
             'networkProfile': {'networkInterfaces': [{'id': f"[resourceId('Microsoft.Network/networkInterfaces', '{nic}')]", 'properties': {'deleteOption': 'Delete'}}]}}},
    ]
    return S.shablon(res, par), par


def chasti() -> dict:
    do = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=ZHIZN_CH, minutes=10)
    return {'tegi': teg_cpu(), 'sshKey': open(KLYUCH + '.pub', encoding='utf-8').read().strip(),
            'customData': base64.b64encode(cloud_init().encode()).decode()}


def vm_url() -> str:
    return f'{S.put_resurs_prefiks()}/providers/Microsoft.Compute/virtualMachines/{IMYA}'


def adres() -> str:
    st, b, hd = S.call('GET', f'{S.put_resurs_prefiks()}/providers/Microsoft.Network/publicIPAddresses/{IMYA}-ip', api='2024-05-01')
    return (b.get('properties') or {}).get('ipAddress', '') if st == 200 else ''


def pitanie() -> str:
    st, v, hd = S.call('GET', vm_url() + '?$expand=instanceView', api='2024-07-01')
    if st != 200:
        return 'нет машины' if st == 404 else f'не читается (HTTP {st})'
    pw = [s.get('displayStatus') for s in (v['properties'].get('instanceView') or {}).get('statuses', []) if str(s.get('code', '')).startswith('PowerState')]
    return pw[0] if pw else '?'


def samoostanovka(chasov: float) -> None:
    sh = os.environ.get('SOZDAT_SH')
    if not sh:
        S.fail('SOZDAT_SH не задан (запускать через cpu-z154.sh)')
    r = subprocess.run(['systemd-run', '--user', f'--on-active={int(chasov * 60)}m', f'--unit=z154-cpu-stop-{int(time.time())}', '/bin/bash', sh, 'stop'], capture_output=True, text=True)
    if r.returncode != 0:
        S.fail('таймер самоостановки не поставлен: ' + (r.stderr or r.stdout).strip()[:200])
    S.log('таймер самоостановки через %.1f ч: %s' % (chasov, (r.stderr or r.stdout).strip().splitlines()[-1][:100]))


def proba() -> None:
    ip = moj_ip()
    S.log(f'машина {IMYA}: {SKU} (8 ядер, 32 ГБ), обычная цена (Spot не дают), {S.REGION}, Ubuntu 24.04, диск {DISK_GB} ГБ, свой IP; ssh только с {ip}')
    tsena, ist = S.tsena_chasa()
    log_ = tsena * ZHIZN_CH + DISK_GB * 0.0001 * 24 + 0.12
    S.log(f'деньги: {tsena:.3f} долл./ч ({ist}) × {ZHIZN_CH:g} ч = {tsena * ZHIZN_CH:.2f} + диск и адрес ≈ {DISK_GB * 0.0001 * 24 + 0.12:.2f} → до {log_:.2f} долл./сутки; предел CPU {SUTKI_USD:g} долл./сутки')
    if log_ > SUTKI_USD:
        S.fail(f'прикидка {log_:.2f} > {SUTKI_USD:g}: уменьшить ZHIZN_CH')
    S.politiki()
    st, u, hd = S.call('GET', f'/subscriptions/{S.sub()}/providers/Microsoft.Compute/locations/{S.REGION}/usages', api='2024-07-01')
    for v in (u.get('value', []) if st == 200 else []):
        n = (v.get('name') or {}).get('value')
        if n in ('cores', S.SEMEJSTVO):
            S.log(f"квота {n}: занято {v.get('currentValue')} из {v.get('limit')}")
    S.log('размер ' + SKU + ': ' + ('открыт подписке' if S.proverit_razmer() else 'ЗАКРЫТ/не найден'))
    tmpl, par = shablon_cpu(ip, chasti())
    S.pokazat_izmeneniya(S.what_if('z154-cpu-proba', tmpl, par))
    S.validate('z154-cpu-proba', tmpl, par)
    S.log('=== proba чиста: ничего не создано')


def sozdat() -> None:
    Z.trebovat()
    if pitanie() != 'нет машины':
        S.fail('машина уже есть: status/start')
    ip = moj_ip()
    tmpl, par = shablon_cpu(ip, chasti())
    S.pokazat_izmeneniya(S.what_if('z154-cpu-pered', tmpl, par))
    S.razvernut('z154-cpu-' + time.strftime('%y%m%d%H%M', time.gmtime()), tmpl, par)
    if os.environ.get("SAMOOSTANOVKA") == "da":
        samoostanovka(ZHIZN_CH)
    else:
        S.log('самоостановка НЕ ставится (слово владельца TG 6389: машину не гасить); включить — SAMOOSTANOVKA=da')
    S.log(f'создано: {IMYA}, адрес {adres()}. Установка venv и пакетов идёт на машине (~5–10 мин): status покажет «готово»')


def mesh_tegi() -> None:
    do = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=ZHIZN_CH, minutes=10)
    st, b, hd = S.call('PATCH', vm_url() + '/providers/Microsoft.Resources/tags/default', {'operation': 'Merge', 'properties': {'tags': teg_cpu(do)}}, api='2021-04-01')
    if st not in (200, 201):
        S.log(f'метки remlab-do не обновились: HTTP {st}')


def start() -> None:
    """Подъём остановленной машины — любой рабочий перед прогоном (слово директора по TG 6410: рабочие поднимают сами; нужен только живой сторож). Ждёт ssh до 6 минут."""
    ok, t = S.storozh()
    S.log('сторож: ' + t)
    if not ok:
        S.fail('нет живого сторожа — не поднимаю')
    s = pitanie()
    if s == 'нет машины':
        S.fail('машины нет: sozdat')
    if 'running' not in s:
        st, b, hd = S.call('POST', vm_url() + '/start', {}, api='2024-07-01')
        if st not in (200, 202):
            S.fail(f'start: HTTP {st} {S.oshibka(b)}')
        pass                                   # срок remlab-do не ставим: машина постоянная (владелец TG 6420/6422), метка сорвала бы сторожа на ❗
        sost = chitat_sost()
        sost.update(prostoj_s=None, start_ts=iso_seichas())
        pisat_sost(sost)
    else:
        S.log('уже работает')
    konec = time.time() + 360
    while time.time() < konec:
        a = adres()
        if a and subprocess.run(['ssh', '-i', KLYUCH, '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=6', f'remlab@{a}', 'true'], capture_output=True).returncode == 0:
            S.log(f'машина готова: ssh -i {KLYUCH} remlab@{a}; репо /home/remlab/repo, venv /home/remlab/venv-scout (SHA обновить: cpu-z154.sh sinhr <sha>)')
            return
        time.sleep(10)
    S.fail('ssh не ответил за 6 минут: cpu-z154.sh status')


SOST_PUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cpu-z154-sostoyanie.json')
NE_GASIT_PUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cpu-z154-ne-gasit-do.txt')   # одна строка: время UTC «2026-12-27T00:00Z»; до него простой не гасит (слово директора: сегодня вечером не гасить)
PROSTOJ_MIN = 60
PROSTOJ_CPU_PCT = 5.0
# Z171-n8: цена часа и суточный потолок — НЕ числом здесь, а от фактического размера ВМ (читается через ARM) по ОДНОЙ таблице сторожа `remlab_guard.CPU_RAZMERY`
# (tools/azure/storozh/remlab_guard.py). Сменили размер — правят таблицу в одном месте, этот скрипт и сторож считают одинаково.
ZAPASNOJ_RAZMER = None   # таблицу не нашли или размер не прочитан → САМЫЙ ДОРОГОЙ размер таблицы (лучше лишний ❗/раньше погасить, чем недосчитать)


def _tablica():
    """Модуль сторожа с таблицей размеров: каталог — REMLAB_GUARD_DIR, иначе рядом с репозиторием (tools/azure/storozh)."""
    kand = [os.environ.get('REMLAB_GUARD_DIR', ''), os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'storozh'),
            '/home/pakar/igor/remlab/tools/azure/storozh']
    for d in [x for x in kand if x]:
        if os.path.isfile(os.path.join(d, 'remlab_guard.py')):
            if d not in sys.path:
                sys.path.insert(0, d)
            import remlab_guard as G
            return G
    raise ImportError('remlab_guard.py не найден (REMLAB_GUARD_DIR)')


def razmer_vm() -> str | None:
    """Фактический размер ВМ из ARM (hardwareProfile.vmSize); не прочитан — None."""
    st, v, hd = S.call('GET', vm_url(), api='2024-07-01')
    return ((v or {}).get('properties') or {}).get('hardwareProfile', {}).get('vmSize') if st == 200 else None


def cena_i_predel(razmer, tablica=None) -> tuple[float, float, float]:
    """(цена часа, потолок в сутки, потолок в неделю) для размера ВМ — по таблице сторожа; не прочитан/не в таблице — самый дорогой размер."""
    try:
        G = tablica or _tablica()
    except ImportError as e:               # таблицы нет — лучше недосчитать «в запас», чем упасть и не гасить простой: берём потолки самого дорогого размера (D32)
        S.log(f'таблица размеров не найдена ({e}) — считаю как для самого дорогого размера: 1,472 долл./ч, предел 40/сут, 260/неделю')
        return 1.472, 40.0, 260.0
    return G.cpu_cena_chasa(razmer), G.cpu_predel_sutki(razmer), G.cpu_predel_nedeli(razmer)
FON = frozenset({'sshd', 'sshd-session', 'bash', 'sh', 'dash', 'ps', 'awk', 'sleep', 'cat', 'grep', 'tmux: server', 'tmux: client', 'systemd', '(sd-pam)', 'dbus-daemon', 'tail', 'cut', 'head', 'sed', 'sort', 'uniq'})


def iso_seichas() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def chitat_sost() -> dict:
    try:
        return json.load(open(SOST_PUT, encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def pisat_sost(d: dict) -> None:
    tmp = SOST_PUT + '.tmp'
    json.dump(d, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False)
    os.replace(tmp, SOST_PUT)


def zanyato_na_mashine(a: str) -> tuple[bool | None, str]:
    """(занята?, пояснение). None — не удалось проверить (машину не гасим). Занята: нагрузка процессора ≥ 5 % за 6 секунд ИЛИ есть процессы пользователя remlab, кроме фоновых (sshd, оболочка, tmux)."""
    cmd = ("a=$(head -1 /proc/stat); sleep 6; b=$(head -1 /proc/stat); "
           "echo \"$a $b\" | awk '{t1=0;for(i=2;i<=11;i++)t1+=$i; t2=0;for(i=13;i<=22;i++)t2+=$i; i1=$5+$6; i2=$16+$17; d=t2-t1; printf \"CPU %.1f\\n\", (d>0)?100*(d-(i2-i1))/d:0}'; "
           "ps -u remlab -o comm= | sort | uniq -c | awk '{print \"PROC\", $2, $1}'")
    r = subprocess.run(['ssh', '-i', KLYUCH, '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=10', f'remlab@{a}', cmd], capture_output=True, text=True, timeout=60)
    if r.returncode != 0 or 'CPU ' not in r.stdout:
        return None, 'ssh/проверка не прошли: ' + (r.stderr.strip() or r.stdout.strip())[:100]
    cpu, proc = 0.0, []
    for ln in r.stdout.splitlines():
        c = ln.split()
        if c[:1] == ['CPU']:
            cpu = float(c[1])
        elif c[:1] == ['PROC'] and c[1] not in FON:
            proc.append(f'{c[1]}×{c[2]}')
    return (cpu >= PROSTOJ_CPU_PCT or bool(proc)), f'процессор {cpu:.1f} %, процессы рабочих: {", ".join(proc) or "нет"}'


def prostoj() -> None:
    """Вызывается раз в 5 минут (user-таймер z154-cpu-prostoj). Простой > 60 мин (процессор < 5 % и нет процессов рабочих) → deallocate. Сутки считаются по UTC: учёт минут работы для предела 10 долл."""
    now = datetime.datetime.now(datetime.timezone.utc)
    sost = chitat_sost()
    s = pitanie()
    if 'running' not in s:
        if sost.get('prostoj_s'):
            sost['prostoj_s'] = None
            pisat_sost(sost)
        S.log(f'{IMYA}: {s} — проверять нечего')
        return
    den = now.strftime('%Y-%m-%d')
    if sost.get('den') != den:
        sost.update(den=den, minut=0)
    sost['minut'] = int(sost.get('minut', 0)) + 5
    razmer = razmer_vm()
    CENA_CHASA, SUTKI_PREDEL, _ = cena_i_predel(razmer)
    traty = sost['minut'] / 60 * CENA_CHASA + 0.6
    if razmer is None:
        S.log(f'{IMYA}: размер машины не прочитан — считаю по самому дорогому размеру таблицы ({CENA_CHASA:g} долл./ч, предел {SUTKI_PREDEL:g})')
    a = adres()
    zan, pochemu = zanyato_na_mashine(a) if a else (None, 'нет адреса')
    zashchita = ''
    try:
        do = datetime.datetime.strptime(open(NE_GASIT_PUT, encoding='utf-8').read().strip(), '%Y-%m-%dT%H:%MZ').replace(tzinfo=datetime.timezone.utc)
        if now < do:
            zashchita = f'не гасить до {do:%Y-%m-%d %H:%M} UTC (слово директора)'
    except (OSError, ValueError):
        pass
    if zan is None:
        S.log(f'{IMYA}: работает; {pochemu} — простой не считаю')
    elif zan:
        sost['prostoj_s'] = None
        S.log(f'{IMYA}: занята ({pochemu}); сегодня около {traty:.2f} долл. из {SUTKI_PREDEL:g}')
    else:
        if not sost.get('prostoj_s'):
            sost['prostoj_s'] = iso_seichas()
        minut = int((now - datetime.datetime.strptime(sost['prostoj_s'], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc)).total_seconds() // 60)
        S.log(f'{IMYA}: простой {minut} мин ({pochemu}); сегодня около {traty:.2f} долл. из {SUTKI_PREDEL:g}' + (f'; {zashchita}' if zashchita else ''))
        if minut >= PROSTOJ_MIN and not zashchita:
            S.log(f'простой ≥ {PROSTOJ_MIN} мин — гашу (deallocate); поднять: cpu-z154.sh start')
            stop()
            sost['prostoj_s'] = None
    if traty >= SUTKI_PREDEL:                                # владелец TG 6418–6422: cpu1 работает постоянно, при деньгах — только ❗ (не гасим); владельцу тревогу даёт сторож по счёту Azure
        S.log(f'❗ прикидка трат за сутки {traty:.2f} ≥ предела {SUTKI_PREDEL:g} долл. — НЕ гашу (cpu1 работает постоянно, слово владельца); сторож денег скажет владельцу по счёту Azure')
    pisat_sost(sost)


def stop() -> None:
    st, b, hd = S.call('POST', vm_url() + '/deallocate', {}, api='2024-07-01')
    S.log('остановка (deallocate): HTTP %s' % st if st in (200, 202) else f'остановка не прошла: HTTP {st} {S.oshibka(b)}')
    if st not in (200, 202):
        sys.exit(2)


def dostup() -> None:
    ip = moj_ip()
    nsg = f'{S.put_resurs_prefiks()}/providers/Microsoft.Network/networkSecurityGroups/{IMYA}-nsg/securityRules/ssh-tolko-nash-adres'
    st, b, hd = S.call('GET', nsg, api='2024-05-01')
    if st != 200:
        S.fail(f'правило не читается: HTTP {st}')
    b['properties']['sourceAddressPrefix'] = ip + '/32'
    st, b, hd = S.call('PUT', nsg, b, api='2024-05-01')
    S.log(f'ssh разрешён с {ip}: HTTP {st}')


def status() -> None:
    s = pitanie()
    a = adres()
    S.log(f'{IMYA}: {s}; адрес {a or "нет"}')
    if a and 'running' in s:
        r = subprocess.run(['ssh', '-i', KLYUCH, '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=8', f'remlab@{a}', f'test -f /home/remlab/ustanovka.gotovo && echo venv_gotov || (echo venv_ustanavlivaetsya; tail -n 2 /var/log/z154-ustanovka.log 2>/dev/null | cut -c1-120)'],
                           capture_output=True, text=True)
        S.log('на машине: ' + (r.stdout.strip() or r.stderr.strip()[:150]))


def sinhr(sha: str, papka: str) -> None:
    print("ВНИМАНИЕ: sinhr кладёт код в ОДНУ общую папку (checkout -f) и затирает чужое. Для заданий рабочих — cpu_zadanie.py podgotovit (своя папка на задание).", file=sys.stderr)
    a = adres()
    if not a:
        S.fail('нет адреса')
    bundle = '/mnt/hdd/remlab-logs/z154-cpu.bundle'
    ref = 'refs/z154/cpu'                       # временная ссылка в своём пространстве имён: bundle строится по ссылке, не по голому SHA
    subprocess.run(['git', '-C', papka, 'update-ref', ref, sha], check=True)
    try:
        r = subprocess.run(['git', '-C', papka, 'bundle', 'create', bundle, ref], capture_output=True, text=True)
    finally:
        subprocess.run(['git', '-C', papka, 'update-ref', '-d', ref], capture_output=True, text=True)
    if r.returncode != 0:
        S.fail('bundle не собран: ' + r.stderr.strip()[:200])
    ssh = ['-i', KLYUCH, '-o', 'StrictHostKeyChecking=accept-new']
    subprocess.run(['scp', *ssh, bundle, f'remlab@{a}:/home/remlab/z154.bundle'], check=True)
    cmd = (f'set -e; mkdir -p {REPO}; cd {REPO}; [ -d .git ] || git init -q; git fetch -q /home/remlab/z154.bundle refs/z154/cpu:refs/z154/cpu; git checkout -q -f {sha}; git log -1 --oneline')
    r = subprocess.run(['ssh', *ssh, f'remlab@{a}', cmd], capture_output=True, text=True)
    S.log('репо на машине: ' + (r.stdout.strip() or r.stderr.strip()[:200]))


NACHALO_NEDELI = '2026-12-26'           # владелец TG 6420/6422: неделя пробы 26.12 → 02.01, итог 3 января
# недельный и суточный потолок — от фактического размера (cena_i_predel); было числом: 66 при D8, 130 при D16 (Z165, 27.12)


def nedelya() -> None:
    """Строка для сводки Azure: «CPU-машина: сегодня X, за неделю Y из 66 долл.; нагрузка Z ч». Расход — Cost Management по метке job=cpu-z154 (счёт отстаёт на часы:
    если сегодня ещё нет — добавляется оценка по часам работы × цену часа размера из таблицы сторожа); нагрузка — из записи машины zagruzka.tsv (процессор ≥ 5 % или есть процессы)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    telo = {'type': 'ActualCost', 'timeframe': 'Custom', 'timePeriod': {'from': NACHALO_NEDELI + 'T00:00:00Z', 'to': now.strftime('%Y-%m-%dT23:59:59Z')},
            'dataset': {'granularity': 'Daily', 'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}},
                        'filter': {'tags': {'name': 'job', 'operator': 'In', 'values': ['cpu-z154']}}}}
    st, d, hd = S.call('POST', f'/subscriptions/{S.sub()}/resourceGroups/{S.grp()}/providers/Microsoft.CostManagement/query', telo, api='2023-03-01')
    dni: dict[str, float] = {}
    kurs = 1.0
    if st == 200:
        sv = (d or {}).get('properties') or {}
        kol = [c.get('name') for c in sv.get('columns') or []]
        for r in sv.get('rows') or []:
            row = dict(zip(kol, r))
            den = str(row.get('UsageDate'))
            dni[f'{den[:4]}-{den[4:6]}-{den[6:]}'] = dni.get(f'{den[:4]}-{den[4:6]}-{den[6:]}', 0) + float(row.get('Cost', row.get('PreTaxCost', 0)) or 0)
    sego = now.strftime('%Y-%m-%d')
    itog = sum(dni.values()) * kurs
    CENA_CHASA, SUTKI_PREDEL, NEDELYA_PREDEL = cena_i_predel(razmer_vm())
    primech = '' if st == 200 else f' (счёт не прочитан: HTTP {st}; оценка по часам)'
    a = adres()
    chasov = nagruzka = None
    if a:
        r = subprocess.run(['ssh', '-i', KLYUCH, '-o', 'ConnectTimeout=10', f'remlab@{a}', 'cat /home/remlab/zagruzka.tsv 2>/dev/null'], capture_output=True, text=True)
        tiki = [x.split('\t') for x in r.stdout.splitlines() if x.count('\t') >= 1]
        if tiki:
            chasov = len(tiki) * 5 / 60
            nagruzka = sum(1 for x in tiki if float(x[1] or 0) >= 5 or (len(x) > 2 and x[2].strip())) * 5 / 60
    S.log(f'CPU-машина remlab-cpu1: сегодня {dni.get(sego, 0):.2f}, за неделю с {NACHALO_NEDELI} {itog:.2f} из {NEDELYA_PREDEL:g} долл. (потолок {SUTKI_PREDEL:g} в день)' + primech
          + (f'; записано {chasov:.1f} ч работы, загружена {nagruzka:.1f} ч' if chasov is not None else ''))


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    k = a[0] if a else ''
    if k == 'sinhr' and len(a) >= 2:
        sinhr(a[1], a[2] if len(a) > 2 else '/home/pakar/remlab-wt/c6-z113-k')
    elif k in ('proba', 'sozdat', 'status', 'start', 'stop', 'dostup', 'prostoj', 'nedelya'):
        globals()[k]()
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
