import json
import os
import subprocess
import sys
import tempfile

DEFAULT_CONFIG = {
    "db_path": "data/lumina.db",
    "retention_days": 30,
    "max_rows": 0,
    "max_text_kb": 512,
    "max_image_mb": 64,
    "archive_files": True,
    "max_file_mb": 100,
    "hotkey_capture": "ctrl+alt+v",
    "hotkey_region": "ctrl+alt+s",
    "hotkey_panel": "alt+v",
    "capture_monitor": 1,
    "copy_screenshot_to_clipboard": True,
    "cleanup_interval_minutes": 60,
    "popup_enabled": True,
    "popup_seconds": 3.0,
    "panel_enabled": True,
    "panel_width": 1360,
    "panel_height": 840,
    "hide_panel_on_capture": False,
    "download_dir": "",
    "autostart": False,
    "alarm_enabled": False,
    "alarm_label": "闹钟",
    "alarm_date": "2026-12-31",
    "alarm_time": "09:00:00",
    "alarm_lead_minutes": 5,
    "alarm_repeat": "once",
    "alarm_style": "soft",
    "alarm_sound": True,
    "panel_split": 0.38,
    "alarm_snooze_minutes": 5,
}


def _exe_dir():
    return os.path.dirname(os.path.abspath(sys.executable))


def _database_base_dir(config_path):
    """Relative db_path is project-relative in source, exe-relative when frozen."""
    return _exe_dir() if getattr(sys, 'frozen', False) else os.path.dirname(config_path)


def default_config_path():
    if getattr(sys, 'frozen', False):
        # 打包版把内嵌 config.json 当只读初始模板；可写运行期设置与数据库
        # 一同放在 exe 同级的 data 目录。
        return os.path.join(_exe_dir(), 'data', 'config.json')
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.json')


def _resolve_db_path(cfg, config_path):
    raw = os.fspath(cfg['db_path'])
    result = dict(cfg)
    if raw != ':memory:' and not os.path.isabs(raw):
        result['db_path'] = os.path.abspath(os.path.join(_database_base_dir(config_path), raw))
    return result

AUTOSTART_VALUE = "Lumina"


def set_autostart(enabled, config_path):
    """Enable or disable Lumina for the current Windows user."""
    if os.name != "nt":
        raise OSError("开机自启仅支持 Windows")
    import winreg

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0,
                        winreg.KEY_SET_VALUE) as key:
        if not enabled:
            try:
                winreg.DeleteValue(key, AUTOSTART_VALUE)
            except FileNotFoundError:
                pass
            return

        config_path = os.path.abspath(config_path or default_config_path())
        if getattr(sys, "frozen", False):
            command = [sys.executable, "-c", config_path, "run"]
        else:
            script = os.path.abspath(sys.argv[0])
            executable = sys.executable
            if os.path.basename(executable).lower() == "python.exe":
                executable = os.path.join(os.path.dirname(executable), "pythonw.exe")
            command = [executable, script, "-c", config_path, "run"]
        winreg.SetValueEx(key, AUTOSTART_VALUE, 0, winreg.REG_SZ,
                          subprocess.list2cmdline(command))


def load_config(path=None):
    default_path = default_config_path()
    path = os.path.abspath(path or default_path)
    bootstrap = (getattr(sys, 'frozen', False)
                 and os.path.normcase(path) == os.path.normcase(default_path)
                 and not os.path.exists(path))
    source = path
    if bootstrap:
        bundle_dir = sys._MEIPASS
        # 首次启动使用 bundle 内嵌的 config.json，并在 data 下建立可写副本。
        source = os.path.join(bundle_dir, 'config.json')
        if not os.path.isfile(source):
            raise FileNotFoundError(
                f'安装包里没有内嵌配置: {os.path.join(bundle_dir, "config.json")}')
    elif (not os.path.exists(path)
            and os.path.normcase(path) == os.path.normcase(default_path)):
        # 源码版首次运行：config.json 不进仓库，按内置默认值生成一份。
        cfg = _resolve_db_path(dict(DEFAULT_CONFIG), path)
        save_config(cfg, path)
        return cfg
    with open(source, encoding='utf-8') as stream:
        cfg = json.load(stream)
    if not isinstance(cfg, dict):
        raise ValueError(f'配置文件必须是 JSON 对象: {source}')
    cfg = _resolve_db_path(cfg, path)
    if bootstrap:
        save_config(cfg, path)
    return cfg


def _relative_db_path(cfg, directory, db_base=None):
    """把落在数据库基准目录内的绝对 db_path 折回相对写法。

    ``load_config`` 会把相对路径解析成绝对路径（运行期必须），而 ``save_config``
    写回的是这份内存副本。不折回去的话，改一次设置（闹钟、面板尺寸、密匣口令）
    就会把仓库里的 ``"db_path": "data/lumina.db"`` 改成开发机的绝对路径，
    打包进 exe 后换台机器就指向不存在的盘符。源码版基准是配置目录，打包版基准
    是 exe 所在目录；指向基准目录之外的绝对路径（用户有意指定）保持原样。
    """
    raw = cfg.get("db_path")
    if not isinstance(raw, str) or raw == ":memory:" or not os.path.isabs(raw):
        return cfg
    try:
        relative = os.path.relpath(raw, db_base or directory)
    except ValueError:      # 跨盘符，折不了
        return cfg
    if os.path.isabs(relative) or relative.startswith(os.pardir):
        return cfg
    adjusted = dict(cfg)
    adjusted["db_path"] = relative.replace(os.sep, "/")
    return adjusted


def save_config(cfg, path=None):
    path = os.path.abspath(path or default_config_path())
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory,
                                         delete=False) as stream:
            temporary = stream.name
            json.dump(_relative_db_path(cfg, directory, _database_base_dir(path)), stream,
                      ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.remove(temporary)
