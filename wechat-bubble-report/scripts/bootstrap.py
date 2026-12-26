"""Windows and macOS dependency setup. Never open a chat window in the installer."""
from contextlib import contextmanager
from importlib import metadata
from pathlib import Path
import os
import platform
import re
import subprocess
import sys
import sysconfig
import time
import venv

HERE = Path(__file__).resolve().parent
FLAGS = ['-I', '-B', '-X', 'utf8']
MAC = sys.platform == 'darwin'
GROUPS = ['mac-render','mac'] if MAC else ['render', 'windows', 'ocr']
TITLES = {'render':'离线排版', 'windows':'窗口读取和排版', 'ocr':'备用中文识别',
          'mac-render':'Mac 离线排版', 'mac':'Mac 窗口读取、中文识别和排版'}

def note(*args):
    print(*args, flush=True)

def offline():
    return os.environ.get('WBR_OFFLINE') == '1'

def runtime_root():
    parent = Path.home() / 'Library/Application Support' if MAC else Path(os.environ['LOCALAPPDATA'])
    root = os.environ.get('WBR_HOME') or str(parent / 'WechatBubbleReport')
    path = Path(root).resolve()
    if path == HERE.parent or HERE.parent in path.parents:
        raise ValueError('运行环境请放在技能目录之外')
    return path

@contextmanager
def setup_lock(root):
    if MAC:
        import fcntl
    else:
        import msvcrt
    root.mkdir(parents=True, exist_ok=True,mode=0o700)
    with (root / 'setup.lock').open('a+b') as lock:
        limit = time.monotonic() + 600
        while True:
            try:
                lock.seek(0)
                if MAC:
                    fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > limit:
                    raise ValueError('另一份初始化尚未结束，请等它完成后再试') from None
                time.sleep(1)
        try:
            yield
        finally:
            lock.seek(0)
            if MAC:
                fcntl.flock(lock,fcntl.LOCK_UN)
            else:
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)

def call(py, *args, env=None, quiet=False, timeout=None):
    streams = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) if quiet else {}
    try:
        return subprocess.run([str(py), *FLAGS, *map(str,args)], env=env,
                              timeout=timeout, **streams).returncode
    except subprocess.TimeoutExpired:
        return 124

def interpreter(folder):
    # The marker prevents treating an existing arbitrary directory as our venv.
    marker = folder / '.bubble-runtime'
    if folder.exists() and not marker.is_file():
        raise ValueError('专用目录已被占用，请给 WBR_HOME 选择新的私有目录')
    folder.mkdir(exist_ok=True)
    if not marker.exists():
        marker.touch()
    py = folder / ('bin/python' if MAC else 'Scripts/python.exe')
    test = ("import sys, pathlib, pip; "
            "assert sys.prefix!=sys.base_prefix and pathlib.Path(sys.prefix).resolve()==pathlib.Path(sys.argv[1]); "
            "assert sys.version_info[:2]=="+repr(sys.version_info[:2]))
    if not py.is_file() or call(py, '-c', test, folder, quiet=True, timeout=20):
        note('正在创建专用 Python 环境，保留系统配置。')
        try:
            venv.EnvBuilder(with_pip=True, symlinks=MAC).create(folder)
        except (subprocess.SubprocessError, OSError) as exc:
            raise ValueError('无法创建专用环境。请核对目录写入权限或使用专用 Python。'+str(exc)) from None
        if call(py, '-c', test, folder, quiet=True, timeout=30):
            raise ValueError('专用 Python 隔离检查未通过，已停止安装')
    return py

def requirement(group):
    return HERE / ('requirements-'+group+'.txt')

def missing(folder, group):
    def key(s):
        return re.sub(r'[-_.]+', '-', s).lower()
    lib = f'lib/python{sys.version_info.major}.{sys.version_info.minor}' if MAC else 'Lib'
    installed = {key(p.name):p.version for p in metadata.distributions(
        path=[str(folder / lib / 'site-packages')]) if p.name}
    absent = []
    for g in GROUPS[:GROUPS.index(group)+1]:
        for line in requirement(g).read_text(encoding='utf-8').splitlines():
            if line and not line.startswith(('#', '-r ')):
                name, version = line.split()[0].split('==')
                if installed.get(key(name)) != version:
                    absent.append(name)
    return absent

def install(py, root, group, force=False):
    wheels = os.environ.get('WBR_WHEELS')
    if offline() and not wheels:
        raise ValueError('离线模式缺少'+TITLES[group]+'组件。联网后由 Codex 重试同一命令')
    source = ['--index-url','https://pypi.org/simple']
    if wheels:
        directory = Path(wheels).resolve(strict=True)
        if not directory.is_dir():
            raise ValueError('WBR_WHEELS 需要本地安装包目录')
        source = ['--no-index','--find-links',str(directory)]
    note('正在'+('修复' if force else '安装')+TITLES[group]+'组件，校验下载文件。')
    env = dict(os.environ, PIP_CONFIG_FILE=os.devnull)
    rc = call(py, '-m','pip','--isolated','--disable-pip-version-check','--require-virtualenv',
              '--no-input','--cache-dir',root/'pip-cache','install','--quiet',
              '--only-binary=:all:','--require-hashes','--retries','3','--timeout','60',
              *source, *(['--force-reinstall'] if force else []), '-r',requirement(group), env=env)
    if rc:
        raise ValueError('专用环境安装失败。检查网络、软件源、磁盘空间及上方错误后重试。不要跳过文件校验')

def dependencies(py, root, group):
    folder = py.parent.parent
    absent = missing(folder, group)
    if absent:
        install(py, root, group)
    # A new process reads pywin32's .pth and tests actual imports, including native DLLs.
    status = call(py, __file__, group, timeout=90)
    if status == 0 or (status == 21 and group == 'windows'):
        return status
    if not absent:
        install(py, root, group, force=True)
        status = call(py, __file__, group, timeout=90)
    if status != 0 and not (group == 'windows' and status == 21):
        raise ValueError(TITLES[group]+'组件自检失败。未启动微信采集')
    return status

def browser(py, root, env, custom):
    env['PLAYWRIGHT_BROWSERS_PATH'] = str(root / 'chromium')
    def ready():
        return call(py, __file__, 'browser', custom or '', env=env, timeout=55) == 0
    if ready():
        return
    if custom:
        raise ValueError('指定浏览器无法启动，请检查 --browser 或让工具自动选择浏览器')
    if env.get('WBR_BROWSER') != 'private':
        env['WBR_BROWSER'] = 'private'
        if ready():
            return
    if offline():
        raise ValueError('离线模式下没有可用的排版浏览器。联网后由 Codex 重试')
    note('未找到可用的 Chrome 或 Edge，正在安装专用无界面 Chromium。')
    clean = {k:v for k,v in env.items() if k not in (
        'PLAYWRIGHT_DOWNLOAD_HOST','PLAYWRIGHT_CHROMIUM_DOWNLOAD_HOST','PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD')}
    if call(py, '-m','playwright','install','chromium','--only-shell',env=clean) or not ready():
        raise ValueError('排版浏览器自检失败，请检查 Playwright 下载权限或指定已有浏览器')

def launch(args):
    if MAC:
        if (platform.machine() not in ('arm64','x86_64') or int(platform.mac_ver()[0].split('.')[0]) < 14
                or not (3,12) <= sys.version_info[:2] <= (3,14) or sysconfig.get_config_var('Py_GIL_DISABLED')):
            raise ValueError('需要 macOS 14 及以上，请用 /bin/bash scripts/start-mac.sh 自动选择解释器')
    elif sys.platform != 'win32' or sysconfig.get_platform() != 'win-amd64' or not (
            (3,12) <= sys.version_info[:2] <= (3,14)) or sysconfig.get_config_var('Py_GIL_DISABLED'):
        raise ValueError('Windows x64 自动配置请使用 scripts/start.ps1，其他平台可使用文件导入')
    root = runtime_root()
    tag = f'mac-{platform.machine()}-' if MAC else ''
    folder = root / f'env-{tag}{sys.version_info.major}{sys.version_info.minor}'
    if os.environ.get('_WBR_READY') == str(folder) and Path(sys.prefix).resolve() == folder:
        return
    capture = args.cmd in ('capture','doctor') or (args.cmd == 'setup' and not args.render_only)
    env = dict(os.environ, _WBR_READY=str(folder), WBR_HOME=str(root))
    with setup_lock(root):
        py = interpreter(folder)
        note('检查'+('窗口读取、中文识别和' if capture else '')+'排版环境。')
        status = dependencies(py, root, GROUPS[1 if capture else 0])
        if capture and MAC:
            note('Apple Vision 基础识别自检通过。中文和记录列表布局将在窗口预检时核对。')
        elif capture:
            if status == 21 or os.environ.get('WBR_OCR') == 'rapidocr':
                dependencies(py, root, 'ocr')
                env['WBR_OCR'] = 'rapidocr'
                note('已启用本地 RapidOCR 备用识别。')
            else:
                env['WBR_OCR'] = 'windows'
                note('Windows 中文识别可用。')
        browser(py, root, env, getattr(args,'browser',None))
    note('环境就绪，专用 Python',sys.version.split()[0])
    if args.cmd == 'setup':
        note('未读取微信窗口。')
        raise SystemExit(0)
    # Only the report process gets the command line containing the chosen name and dates.
    raise SystemExit(call(py, HERE/'report.py', *sys.argv[1:], env=env))

def probe(mode):
    sys.path.insert(0,str(HERE))
    if mode == 'browser':
        from playwright.sync_api import sync_playwright, Error
        from render import start_browser
        try:
            with sync_playwright() as pw:
                b = start_browser(pw,sys.argv[2] or None)
                try:
                    tab = b.new_page(offline=True)
                    if not tab.screenshot(type='jpeg').startswith(b'\xff\xd8'):
                        return 22
                finally:
                    b.close()
        except (Error,OSError,ValueError):
            return 22
        return 0
    if mode not in GROUPS:
        raise ValueError('未知检查项')
    from playwright.sync_api import sync_playwright
    if mode == 'mac':
        from mac_history import self_test
        self_test()
    elif mode not in ('render','mac-render'):
        from win_history import capture_modules, native_ocr, OCR
        capture_modules()
        if mode == 'windows' and not native_ocr():
            return 21
        os.environ['WBR_OCR'] = 'rapidocr' if mode == 'ocr' else 'windows'
        from PIL import Image
        try:
            engine = OCR()
            try:
                engine.lines(Image.new('RGB',(160,44),'white'))
            finally:
                engine.close()
        except (OSError, RuntimeError, ValueError, ImportError):
            if mode == 'windows':
                return 21
            raise
    return 0

if __name__ == '__main__':
    raise SystemExit(probe(sys.argv[1]))
