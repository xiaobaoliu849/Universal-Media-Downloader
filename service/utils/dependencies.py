import os
import sys
import logging
import subprocess
import shutil
import threading
try:
    import config
except ImportError:
    # 尝试添加根目录到 sys.path
    sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    import config

logger = logging.getLogger(__name__)

# 定义一个全局的、只在Windows上生效的创建标志，用于隐藏子进程窗口
CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0

_ffmpeg_path_cache = None

def get_ffmpeg_path():
    """返回 ffmpeg 可执行文件路径。"""
    global _ffmpeg_path_cache
    if _ffmpeg_path_cache not in (None, False):
        return _ffmpeg_path_cache

    candidates = []
    # 1) 配置中解析的打包路径
    candidates.append(config.FFMPEG_BUNDLED_PATH)
    # 2) 与可执行文件同级目录下的 ffmpeg/bin/ffmpeg.exe (处理 resource_path 失效或目录被复制走的情况)
    try:
        if getattr(sys, 'frozen', False):
            exe_dir = os.path.dirname(sys.executable)
        else:
            main_mod = sys.modules.get('__main__')
            main_file = getattr(main_mod, '__file__', None)
            if isinstance(main_file, str) and main_file:
                exe_dir = os.path.dirname(os.path.abspath(main_file))
            else:
                exe_dir = os.path.dirname(sys.executable)
        candidates.append(os.path.join(exe_dir, 'ffmpeg', 'bin', 'ffmpeg.exe'))
        candidates.append(os.path.join(exe_dir, 'ffmpeg', 'ffmpeg.exe'))
    except Exception:
        pass
    # 3) 尝试 _MEIPASS 路径 (one-file 解包)
    if hasattr(sys, '_MEIPASS'):
        mp = getattr(sys, '_MEIPASS')
        if isinstance(mp, str) and mp:
            candidates.append(os.path.join(mp, 'ffmpeg', 'bin', 'ffmpeg.exe'))
    # 4) PATH 中的 ffmpeg
    candidates.append(config.FFMPEG_SYSTEM_PATH)

    checked = []
    for cand in candidates:
        if not cand or cand in checked:
            continue
        checked.append(cand)
        if not os.path.exists(cand):
            continue
        try:
            r = subprocess.run([cand, '-version'], capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=4)
            if r.returncode == 0:
                _ffmpeg_path_cache = cand
                logger.info(f"[FFMPEG] 选用: {cand}")
                return cand
        except Exception:
            continue
    logger.warning(f"[FFMPEG] 未找到可用 ffmpeg (已检查 {len(candidates)} 个候选)")
    _ffmpeg_path_cache = False
    return None

def detect_aria2c() -> str | None:
    """自动检测 aria2c 可执行文件路径"""
    # 允许通过环境变量显式禁用，避免在某些环境弹出额外窗口
    if os.environ.get('LUMINA_DISABLE_ARIA2C','').lower() in ('1','true','yes'):
        return None
    # 优先使用环境变量指定路径
    p = os.environ.get('ARIA2C_PATH')
    if p and os.path.exists(p):
        return p
    # 尝试常见的打包路径
    try:
        # 假设在项目根目录下有 aria2 文件夹
        basedir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        bundled = os.path.join(basedir, 'aria2', 'aria2-1.36.0-win-64bit-build1', 'aria2c.exe')
        if os.path.exists(bundled):
            return bundled
            
        # 针对打包后的情况
        if getattr(sys, 'frozen', False):
            exe_dir = os.path.dirname(sys.executable)
            bundled = os.path.join(exe_dir, 'aria2', 'aria2-1.36.0-win-64bit-build1', 'aria2c.exe')
            if os.path.exists(bundled):
                return bundled
    except Exception:
        pass
        
    # 尝试 PATH 中的可执行文件
    w = shutil.which('aria2c') or shutil.which('aria2c.exe')
    if w:
        return w
    return None

def get_ytdlp_version():
    """获取当前 yt-dlp 版本"""
    try:
        result = subprocess.run([config.YTDLP_PATH, '--version'], capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW, timeout=10)
        if result.returncode == 0:
            version = result.stdout.strip()
            logger.info(f"当前 yt-dlp 版本: {version}")
            return version
        else:
            logger.warning("无法获取 yt-dlp 版本")
            return None
    except Exception as e:
        logger.error(f"获取 yt-dlp 版本失败: {e}")
        return None

_ytdlp_update_lock = threading.Lock()

def _get_update_proxy_args() -> list[str]:
    proxy_url = os.environ.get('LUMINA_PROXY') or os.environ.get('UMD_PROXY') or getattr(config, 'PROXY_URL', '')
    if not proxy_url:
        return []
    import socket
    from urllib.parse import urlparse
    try:
        parsed = urlparse(proxy_url)
        host = parsed.hostname or ''
        port = parsed.port
        if host in ('127.0.0.1', 'localhost', '::1') and port:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.4)
            res = s.connect_ex((host, port))
            s.close()
            if res != 0:
                return []
    except Exception:
        pass
    return ['--proxy', proxy_url]

def check_ytdlp_update(channel: str = 'stable'):
    """检查 yt-dlp 是否有更新"""
    try:
        current_version = get_ytdlp_version()
        if not current_version:
            return {'error': '无法获取当前版本'}

        ch = channel if channel in ('stable', 'nightly', 'master') else 'stable'
        cmd = [config.YTDLP_PATH, '--update-to', ch] + _get_update_proxy_args()
        result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW, timeout=30)

        if 'yt-dlp is up to date' in result.stdout:
            return {'status': 'up_to_date', 'current_version': current_version, 'channel': ch}
        elif 'Updated yt-dlp to' in result.stdout:
            new_version = get_ytdlp_version()
            return {'status': 'updated', 'old_version': current_version, 'new_version': new_version, 'channel': ch}
        else:
            return {'status': 'update_available', 'current_version': current_version, 'channel': ch}

    except Exception as e:
        logger.error(f"检查 yt-dlp 更新失败: {e}")
        return {'error': str(e)}

def update_ytdlp(channel: str = 'stable'):
    """强制更新 yt-dlp 到指定版本通道 (stable 或 nightly)"""
    if not _ytdlp_update_lock.acquire(blocking=False):
        return {'success': False, 'message': '当前已有更新进程在运行中，请勿重复操作'}
    try:
        # 检测是否有活跃的下载任务
        try:
            from ..tasks.manager import get_task_manager
            tm = get_task_manager()
            if tm and getattr(tm, 'procs', None) and len(tm.procs) > 0:
                return {'success': False, 'message': '当前有正在进行的下载任务，请在任务完成后再更新内核'}
        except Exception:
            pass

        ch = channel if channel in ('stable', 'nightly', 'master') else 'stable'
        logger.info(f"开始更新 yt-dlp 到通道: {ch}...")
        
        proxy_args = _get_update_proxy_args()
        cmd = [config.YTDLP_PATH, '--update-to', ch] + proxy_args
        result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW, timeout=90)

        # 若带代理失败，尝试无代理直连重试
        if result.returncode != 0 and proxy_args:
            logger.warning("带代理更新失败，尝试直连重试更新...")
            cmd_direct = [config.YTDLP_PATH, '--update-to', ch]
            result = subprocess.run(cmd_direct, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW, timeout=90)

        if result.returncode == 0:
            new_version = get_ytdlp_version() or '最新'
            if 'Updated yt-dlp to' in result.stdout:
                logger.info(f"yt-dlp 更新成功，新版本: {new_version}")
                return {'success': True, 'message': f'更新成功，当前版本: {new_version}', 'new_version': new_version}
            elif 'yt-dlp is up to date' in result.stdout:
                return {'success': True, 'message': f'当前已是最新版本 ({new_version})', 'current_version': new_version}
            else:
                return {'success': True, 'message': f'更新完成，当前版本: {new_version}', 'new_version': new_version}
        else:
            error_msg = (result.stderr or result.stdout or '未知错误').strip()
            logger.error(f"yt-dlp 更新失败: {error_msg}")
            return {'success': False, 'message': f'更新失败: {error_msg}'}

    except Exception as e:
        logger.error(f"yt-dlp 更新异常: {e}")
        return {'success': False, 'message': f'更新异常: {str(e)}'}
    finally:
        _ytdlp_update_lock.release()


def start_background_ytdlp_update_check(interval_seconds: int = 86400, delay_seconds: float = 5.0):
    """Run a non-blocking background yt-dlp update check at most once per interval_seconds."""
    if os.environ.get('UMD_AUTO_UPDATE_YTDLP', '1').lower() in ('0', 'false', 'no', 'off'):
        return

    def _worker():
        import time
        try:
            settings = config.load_user_settings() if hasattr(config, 'load_user_settings') else {}
            last_ts = float(settings.get('last_ytdlp_auto_update_ts') or 0)
            now = time.time()
            if (now - last_ts) < interval_seconds:
                return

            if delay_seconds > 0:
                time.sleep(delay_seconds)

            res = update_ytdlp(channel='stable')
            logger.info(f"[AUTO_UPDATE] yt-dlp 启动后台检查结果: {res.get('message', res)}")

            if hasattr(config, 'load_user_settings') and hasattr(config, 'save_user_settings'):
                try:
                    fresh = config.load_user_settings()
                    fresh['last_ytdlp_auto_update_ts'] = time.time()
                    config.save_user_settings(fresh)
                except Exception as se:
                    logger.debug(f"[AUTO_UPDATE] 保存检查时间戳失败: {se}")
        except Exception as e:
            logger.debug(f"[AUTO_UPDATE] 后台检查异常: {e}")

    t = threading.Thread(target=_worker, name='ytdlp-auto-update', daemon=True)
    t.start()
