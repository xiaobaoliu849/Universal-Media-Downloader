import os
import re
import logging
import json
import traceback
import urllib.parse
import shutil
import platform
import subprocess
from flask import Blueprint, request, jsonify, Response
import config
from service.tasks.manager import get_task_manager
from service.utils.common import validate_url, _safe_get_json
from service.utils.windows_dialogs import choose_folder_native
from service.utils.cache import LRUCache, _get_inflight, _create_inflight, _publish_and_cleanup_inflight, _force_cleanup_inflight

logger = logging.getLogger(__name__)

api_bp = Blueprint('api', __name__, url_prefix='/api')

# 全局 LRU 缓存实例：缓存容量为 100，生存周期 10 分钟 (600秒)
info_lru_cache = LRUCache(max_size=100, ttl=600)


def _is_storyboard_format(fmt: dict) -> bool:
    format_id = str(fmt.get('format_id') or '').lower()
    ext = str(fmt.get('ext') or '').lower()
    protocol = str(fmt.get('protocol') or '').lower()
    format_note = str(fmt.get('format_note') or '').lower()
    vcodec = str(fmt.get('vcodec') or '').lower()
    return (
        format_id.startswith('sb')
        or ext == 'mhtml'
        or protocol == 'mhtml'
        or 'storyboard' in format_note
        or vcodec == 'images'
    )


def _is_playable_video_format(fmt: dict) -> bool:
    if _is_storyboard_format(fmt):
        return False
    vcodec = str(fmt.get('vcodec') or '').lower()
    return bool(vcodec and vcodec != 'none')


def _video_format_score(fmt: dict) -> tuple:
    """Prefer higher-bitrate video-only streams for per-height pairing."""
    acodec = fmt.get('acodec')
    protocol = (fmt.get('protocol') or '').lower()
    ext = (fmt.get('ext') or '').lower()
    dynamic_range = (fmt.get('dynamic_range') or '').lower()
    return (
        1 if acodec == 'none' else 0,
        1 if protocol in ('https', 'http', 'dash', 'http_dash_segments') else 0,
        1 if dynamic_range not in ('hdr', 'dv') else 0,
        1 if ext == 'mp4' else 0,
        float(fmt.get('tbr') or fmt.get('vbr') or 0),
        int(fmt.get('fps') or 0),
    )


def _open_path_in_file_manager(path: str) -> None:
    startfile = getattr(os, 'startfile', None)
    if callable(startfile):
        startfile(path)
        return
    raise RuntimeError('open_download_dir is only supported on Windows')

@api_bp.route('/tasks', methods=['GET'])
def list_tasks():
    tm = get_task_manager()
    if not tm:
        return jsonify([])
    return jsonify(tm.list_tasks())

@api_bp.route('/tasks', methods=['POST'])
def add_task():
    tm = get_task_manager()
    if not tm:
        return jsonify({'error': 'Task manager not initialized'}), 500

    data = _safe_get_json(request)
    url = data.get('url')
    if not url or not validate_url(url):
        return jsonify({'error': 'Invalid URL'}), 400

    task = tm.add_task(**data)
    return jsonify(task.to_dict())

@api_bp.route('/tasks/<task_id>/cancel', methods=['POST'])
def cancel_task_route(task_id):
    from service.tasks.manager import cancel_task as tm_cancel
    if tm_cancel(task_id):
        return jsonify({'message': 'Task canceled'})
    return jsonify({'error': 'Task not found or already finished'}), 404

@api_bp.route('/tasks/cleanup', methods=['POST'])
def cleanup_tasks():
    tm = get_task_manager()
    if not tm:
        return jsonify({'error': 'Task manager not initialized'}), 500
    count = tm.cleanup_finished_tasks()
    return jsonify({'message': f'Cleaned up {count} tasks'})

def _is_wechat_channels(url: str) -> bool:
    lower_url = (url or '').lower()
    return 'findermp.video.qq.com' in lower_url or 'decodekey=' in lower_url or 'decode_key=' in lower_url

def _sanitize_url(raw_url: str) -> str:
    if not raw_url:
        return ''
    raw_url = raw_url.strip()
    if validate_url(raw_url):
        return raw_url
    match = re.search(r'https?://[^\s\'"<>]+', raw_url)
    if match and validate_url(match.group(0)):
        return match.group(0)
    return raw_url

@api_bp.route('/info', methods=['POST'])
def api_info():
    """获取视频详细信息 (用于前端解析格式)"""
    tm = get_task_manager()
    if not tm:
        return jsonify({'error': 'Task manager not initialized'}), 500

    data = _safe_get_json(request)
    url = _sanitize_url(data.get('url'))
    if not url or not validate_url(url):
        return jsonify({'error': 'Invalid URL'}), 400

    if _is_wechat_channels(url):
        info = {
            'title': '微信视频号加密视频 (WeChat Channel Video)',
            'extractor': 'wechat_channels',
            'extractor_key': 'WechatChannels',
            'webpage_url': url,
            'formats': [
                {
                    'format_id': 'best',
                    'height': 1080,
                    'ext': 'mp4',
                    'vcodec': 'h264',
                    'acodec': 'aac',
                }
            ],
            'quality_pairs': {
                '1080': {
                    'video': 'best',
                    'audio': 'best'
                }
            },
            'max_height': 1080
        }
        return jsonify(info)


    # 1. 优先从 LRU 缓存获取已探测的视频信息
    cached_info = info_lru_cache.get(url)
    if cached_info:
        logger.info(f"[API_INFO] 命中 LRU 缓存: {url}")
        return jsonify(cached_info)

    # 2. 尝试从 In-flight 队列中获取正在并发探测的相同请求，合并请求
    inf = _get_inflight(url)
    if inf:
        logger.info(f"[API_INFO] 命中 In-flight 合并并发探测请求: {url}")
        inf.waiters += 1
        
        # 探测超时时间，根据 URL 选择
        from service.tasks.downloader import PROBE_TIMEOUT_DEFAULT, PROBE_TIMEOUT_TWITTER, PROBE_TIMEOUT_MISSAV
        lower_url = url.lower()
        is_missav = 'missav' in lower_url
        is_twitter = 'twitter.com' in lower_url or 'x.com' in lower_url
        timeout = PROBE_TIMEOUT_TWITTER if is_twitter else (PROBE_TIMEOUT_MISSAV if is_missav else PROBE_TIMEOUT_DEFAULT)
        
        # 阻塞等待前一个探测任务完成
        finished = inf.event.wait(timeout=timeout)
        if not finished:
            return jsonify({'error': 'Probe request timed out due to concurrent wait'}), 504
        if inf.error:
            return jsonify(inf.error), 500
        if inf.result:
            return jsonify(inf.result)
        return jsonify({'error': 'Concurrent request failed without details'}), 500

    # 3. 未命中缓存且无并发请求，创建新的 In-flight 探测任务
    inf = _create_inflight(url)
    from service.tasks.downloader import _probe_info, is_likely_playlist_url, probe_playlist, detect_bbc_series_url
    from service.tasks.models import Task

    # 剧集 / 播放列表快速探测（如 BBC iPlayer 系列页、YouTube 播放列表）
    if is_likely_playlist_url(url):
        try:
            pl_info = probe_playlist(tm, url)
            if pl_info and pl_info.get('is_playlist'):
                info_lru_cache.set(url, pl_info)
                inf.result = pl_info
                _publish_and_cleanup_inflight(url, inf)
                return jsonify(pl_info)
        except Exception as pe:
            logger.warning(f"[API_INFO] 播放列表快速探测失败，将回退单集探测: {pe}")

    # 临时创建一个 Task 对象用于探测
    temp_task = Task(id='temp-probe', url=url)
    try:
        info = _probe_info(tm, temp_task)
        
        # 生成 quality_pairs 用于前端显示
        quality_pairs = {}
        if 'formats' in info and isinstance(info['formats'], list):
            # 收集视频和音频格式
            video_formats = {}  # height -> best format dict
            audio_formats = []  # 音频格式列表
            all_heights = []
            
            for fmt in info['formats']:
                # 视频格式
                if _is_playable_video_format(fmt):
                    height = fmt.get('height')
                    if height and isinstance(height, int) and height > 0:
                        all_heights.append(height)
                        best_existing = video_formats.get(height)
                        if best_existing is None or _video_format_score(fmt) > _video_format_score(best_existing):
                            video_formats[height] = fmt
                
                # 音频格式
                if fmt.get('acodec') and fmt.get('acodec') != 'none' and not _is_playable_video_format(fmt):
                    audio_formats.append(fmt)
            
            # 选择最佳音频格式
            best_audio = None
            if audio_formats:
                # 按 abr (audio bitrate) 排序，选择最高的
                audio_formats.sort(key=lambda f: f.get('abr', 0) or 0, reverse=True)
                best_audio = audio_formats[0]['format_id']
            
            # 生成 quality_pairs
            for height, video_fmt in video_formats.items():
                if best_audio:
                    quality_pairs[str(height)] = {
                        'video': video_fmt['format_id'],
                        'audio': best_audio
                    }
            if all_heights:
                info['max_height'] = max(all_heights)
                if info['max_height'] <= 360 and ('youtube.com' in url or 'youtu.be' in url):
                    info['quality_warning'] = 'YouTube 当前只返回到 360p；这通常不是界面限制，而是账号 cookies、IP 或 PO Token 限制导致。'
            logger.info(f"[API_INFO] playable_heights={sorted(set(all_heights), reverse=True)} quality_pairs={sorted(quality_pairs.keys(), key=int, reverse=True) if quality_pairs else []}")
        
        info['quality_pairs'] = quality_pairs

        # 若是 BBC iPlayer 单集链接，尝试探测所属剧集系列页，便于前端一键切到整季字幕电子书
        if 'bbc.co.uk/iplayer/episode/' in url.lower() and not info.get('series_url'):
            series_url = detect_bbc_series_url(url)
            if series_url:
                info['series_url'] = series_url
                logger.info(f"[API_INFO] 检测到 BBC 所属剧集页: {series_url}")
        
        # 缓存探测结果，并更新并发请求的状态，最后发布广播并自动清理
        info_lru_cache.set(url, info)
        inf.result = info
        _publish_and_cleanup_inflight(url, inf)
        return jsonify(info)
    except Exception as e:
        import traceback
        traceback.print_exc()
        logger.error(f"Probe failed: {e}")
        
        # 并发请求的异常结果同样进行广播并自动清理
        err_payload = {'error': str(e)}
        inf.error = err_payload
        _publish_and_cleanup_inflight(url, inf)
        return jsonify(err_payload), 500

@api_bp.route('/stream_task')
def stream_task():
    """SSE 增量推送任务状态与日志 - 同时支持通过 URL 参数创建任务"""
    tm = get_task_manager()
    if not tm:
        return "Task manager not initialized", 500

    # 从 URL 参数解析任务配置
    url = _sanitize_url(request.args.get('url'))
    if not url or not validate_url(url):
        def error_stream():
            yield f"data: {json.dumps({'error': 'Invalid URL'})}\n\n"
        return Response(error_stream(), mimetype="text/event-stream")

    # 解析任务参数
    mode = request.args.get('mode', 'merged')
    quality = request.args.get('quality', 'best')
    meta_mode = request.args.get('meta', None)
    skip_probe = request.args.get('skip_probe', '0') == '1'
    write_thumbnail = request.args.get('write_thumbnail', '0') == '1'
    video_format = request.args.get('video_format')
    audio_format = request.args.get('audio_format')
    geo_bypass = request.args.get('geo_bypass', '0') == '1'

    # 解析 info_cache
    info_cache = None
    info_cache_raw = request.args.get('info_cache')
    if info_cache_raw:
        try:
            import urllib.parse
            info_cache = json.loads(urllib.parse.unquote(info_cache_raw))
        except Exception:
            pass

    # 解析字幕参数
    subtitles_only = request.args.get('subtitles_only', '0') == '1'
    subtitles = []
    sub_langs = request.args.get('sub_langs')
    if sub_langs:
        subtitles = [s.strip() for s in sub_langs.split(',') if s.strip()]
    auto_subtitles = request.args.get('auto_subtitles', '0') == '1'

    # 构建任务参数
    task_kwargs = {
        'url': url,
        'mode': mode,
        'quality': quality,
        'skip_probe': skip_probe,
        'write_thumbnail': write_thumbnail,
        'geo_bypass': geo_bypass,
        'subtitles_only': subtitles_only,
        'subtitles': subtitles,
        'auto_subtitles': auto_subtitles,
    }
    if video_format:
        task_kwargs['video_format'] = video_format
    if audio_format:
        task_kwargs['audio_format'] = audio_format
    # 丰富 info_cache：若内存 LRU 缓存中有完整探测结果（如 formats / 抖音 play_addr），带上供 downloader 直接复用
    cached = info_lru_cache.get(url)
    if cached and isinstance(cached, dict):
        if not info_cache:
            task_kwargs['info_cache'] = cached
        elif isinstance(info_cache, dict):
            merged_cache = dict(cached)
            merged_cache.update(info_cache)
            task_kwargs['info_cache'] = merged_cache
    elif info_cache:
        task_kwargs['info_cache'] = info_cache
    if meta_mode is not None:
        task_kwargs['meta_mode'] = 'off' if meta_mode == '0' else meta_mode

    # 创建任务
    task = tm.add_task(**task_kwargs)
    task_id = task.id
    logger.info(f"[SSE] 创建任务 {task_id} for {url}")

    def event_stream():
        import time
        last_log_idx = 0
        yield f"data: {json.dumps({'task_id': task_id, 'type': 'init'})}\n\n"

        while True:
            t = tm.get_task(task_id)
            if not t:
                yield f"data: {json.dumps({'error': 'Task not found'})}\n\n"
                break

            # 发送新日志
            if len(t.log) > last_log_idx:
                for line in t.log[last_log_idx:]:
                    yield f"data: {json.dumps({'type': 'log', 'line': line})}\n\n"
                last_log_idx = len(t.log)

            # 发送状态更新
            status_data = {
                'type': 'status',
                'status': t.status,
                'stage': t.stage,
                'progress': t.progress,
                'speed': t.speed,
                'eta': t.eta,
                'title': t.title,
                'file_path': t.file_path,
                'error_message': t.error_message,
            }
            yield f"data: {json.dumps(status_data)}\n\n"

            # 终止条件
            if t.status in ('finished', 'error', 'canceled'):
                break

            time.sleep(0.5)

    return Response(event_stream(), mimetype="text/event-stream")

@api_bp.route('/diag/ytdlp_version')
def ytdlp_version():
    from service.utils.dependencies import get_ytdlp_version
    version = get_ytdlp_version()
    return jsonify({'version': version})

@api_bp.route('/open_download_dir', methods=['POST'])
def open_download_dir():
    from service.tasks.manager import get_task_manager
    tm = get_task_manager()
    if not tm: return jsonify({'success': False, 'error': 'not initialized'})
    try:
        os.makedirs(tm.download_dir, exist_ok=True)
        _open_path_in_file_manager(tm.download_dir)
        return jsonify({'success': True, 'path': tm.download_dir})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@api_bp.route('/last_finished_file', methods=['GET'])
def last_finished_file():
    from service.tasks.manager import get_task_manager
    tm = get_task_manager()
    if not tm: return jsonify({'found': False, 'error': 'not initialized'})
    
    # Search backwards through tasks by updated_at
    sorted_tasks = sorted(tm.tasks.values(), key=lambda t: t.updated_at, reverse=True)
    for task in sorted_tasks:
        if task.status == 'finished' and task.file_path and os.path.exists(task.file_path):
            return jsonify({'found': True, 'file': task.file_path})
            
    return jsonify({'found': False})

@api_bp.route('/reveal_file', methods=['POST'])
def reveal_file():
    data = _safe_get_json(request)
    name = data.get('name')
    raw_path = data.get('path')
    if not name and not raw_path:
        return jsonify({'success': False, 'error': 'no name'})
    
    import subprocess
    from service.tasks.manager import get_task_manager
    tm = get_task_manager()
    if not tm: return jsonify({'success': False, 'error': 'not initialized'})
    
    abs_dl_dir = os.path.abspath(tm.download_dir)
    target_path = None
    if raw_path:
        cand = os.path.abspath(raw_path)
        try:
            if os.path.commonpath([abs_dl_dir, cand]) == abs_dl_dir and os.path.exists(cand):
                target_path = cand
        except ValueError:
            target_path = None
    if not target_path and name:
        cand = os.path.abspath(os.path.join(abs_dl_dir, name))
        try:
            if os.path.commonpath([abs_dl_dir, cand]) == abs_dl_dir and os.path.exists(cand):
                target_path = cand
        except ValueError:
            target_path = None

    if target_path and os.path.exists(target_path):
        try:
            norm_target = os.path.normpath(target_path)
            creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
            # explorer 需要 /select,"路径" 这种写法；传列表会被整体加引号，路径含空格时 explorer 不认
            subprocess.Popen(f'explorer /select,"{norm_target}"', creationflags=creationflags)
            return jsonify({'success': True})
        except Exception as e:
            return jsonify({'success': False, 'error': str(e)})
    return jsonify({'success': False, 'error': 'file not found'})

@api_bp.route('/ytdlp/version', methods=['GET'])
def api_ytdlp_version():
    """获取当前 yt-dlp 内核版本"""
    from service.utils.dependencies import get_ytdlp_version
    ver = get_ytdlp_version()
    return jsonify({
        'version': ver,
        'success': bool(ver)
    })

@api_bp.route('/ytdlp/update', methods=['POST'])
def api_ytdlp_update():
    """触发 yt-dlp 内核更新 (支持 stable / nightly)"""
    from service.utils.dependencies import update_ytdlp
    req_data = request.get_json(silent=True) or {}
    channel = request.args.get('channel') or req_data.get('channel') or 'stable'
    result = update_ytdlp(channel=channel)
    status_code = 200 if result.get('success') else 400
    return jsonify(result), status_code


@api_bp.route('/download_dir', methods=['GET'])
def api_get_download_dir():
    """获取当前下载保存路径及剩余可用磁盘空间"""
    tm = get_task_manager()
    current_dir = tm.download_dir if tm else getattr(config, 'DOWNLOAD_DIR', '')
    free_gb = None
    try:
        if current_dir and os.path.exists(current_dir):
            total, used, free = shutil.disk_usage(current_dir)
            free_gb = round(free / (1024 ** 3), 1)
        elif current_dir:
            drive = os.path.splitdrive(current_dir)[0] or os.path.dirname(current_dir)
            if drive and os.path.exists(drive):
                total, used, free = shutil.disk_usage(drive)
                free_gb = round(free / (1024 ** 3), 1)
    except Exception:
        pass
    return jsonify({
        'success': True,
        'path': current_dir,
        'free_gb': free_gb
    })


@api_bp.route('/download_dir', methods=['POST'])
def api_set_download_dir():
    """设置并持久化自定义下载保存路径"""
    data = _safe_get_json(request)
    new_path = (data.get('path') or '').strip()
    if not new_path:
        return jsonify({'success': False, 'error': '下载路径不能为空'}), 400

    new_path = os.path.abspath(os.path.expanduser(new_path))
    try:
        os.makedirs(new_path, exist_ok=True)
        test_file = os.path.join(new_path, f".umd_perm_test_{os.getpid()}")
        with open(test_file, 'w', encoding='utf-8') as f:
            f.write('ok')
        if os.path.exists(test_file):
            os.remove(test_file)
    except Exception as e:
        return jsonify({'success': False, 'error': f'无法使用该目录: {e}'}), 400

    tm = get_task_manager()
    if tm:
        tm.set_download_dir(new_path)
    config.DOWNLOAD_DIR = new_path

    try:
        settings = config.load_user_settings()
        settings['download_dir'] = new_path
        config.save_user_settings(settings)
    except Exception as e:
        logger.warning(f"保存 user_settings.json 异常: {e}")

    free_gb = None
    try:
        total, used, free = shutil.disk_usage(new_path)
        free_gb = round(free / (1024 ** 3), 1)
    except Exception:
        pass

    return jsonify({
        'success': True,
        'path': new_path,
        'free_gb': free_gb,
        'message': f'保存路径已更新为: {new_path}'
    })


@api_bp.route('/choose_download_dir', methods=['POST'])
def api_choose_download_dir():
    """在 Windows 系统下弹出原生现代文件夹选择器 (零控制台黑框，微秒级响应)"""
    if platform.system().lower() != 'windows':
        return jsonify({'success': False, 'error': '该功能仅支持 Windows 系统'}), 400

    tm = get_task_manager()
    initial_dir = tm.download_dir if tm else getattr(config, 'DOWNLOAD_DIR', '')

    try:
        chosen = choose_folder_native(
            initial_dir=initial_dir,
            title='请选择视频下载保存目录 (建议选择剩余空间充足的分区，如 D盘、E盘)'
        )
    except Exception as e:
        logger.error(f"[ChooseDir] 弹出目录选择窗口失败: {e}")
        return jsonify({'success': False, 'error': f'启动系统目录选择失败: {e}'}), 500

    if chosen:
        chosen_abs = os.path.abspath(chosen)
        try:
            os.makedirs(chosen_abs, exist_ok=True)
            test_file = os.path.join(chosen_abs, f".umd_perm_test_{os.getpid()}")
            with open(test_file, 'w', encoding='utf-8') as f:
                f.write('ok')
            if os.path.exists(test_file):
                os.remove(test_file)
        except Exception as e:
            return jsonify({'success': False, 'error': f'所选目录无写入权限: {e}'}), 400

        tm = get_task_manager()
        if tm:
            tm.set_download_dir(chosen_abs)
        config.DOWNLOAD_DIR = chosen_abs

        try:
            settings = config.load_user_settings()
            settings['download_dir'] = chosen_abs
            config.save_user_settings(settings)
        except Exception as e:
            logger.warning(f"保存 user_settings.json 异常: {e}")

        free_gb = None
        try:
            total, used, free = shutil.disk_usage(chosen_abs)
            free_gb = round(free / (1024 ** 3), 1)
        except Exception:
            pass

        return jsonify({
            'success': True,
            'path': chosen_abs,
            'free_gb': free_gb,
            'message': f'下载目录已切换为: {chosen_abs}'
        })
    else:
        return jsonify({'success': False, 'canceled': True})


@api_bp.route('/playlist_info', methods=['POST'])
def api_playlist_info():
    """显式探测播放列表 / 剧集页面"""
    tm = get_task_manager()
    if not tm:
        return jsonify({'error': 'Task manager not initialized'}), 500
    data = _safe_get_json(request)
    url = _sanitize_url(data.get('url'))
    if not url or not validate_url(url):
        return jsonify({'error': 'Invalid URL'}), 400

    from service.tasks.downloader import probe_playlist
    pl_info = probe_playlist(tm, url)
    if not pl_info:
        return jsonify({'error': '未检测到可解析的播放列表或剧集'}), 404
    info_lru_cache.set(url, pl_info)
    return jsonify(pl_info)


@api_bp.route('/playlist_ebook', methods=['POST'])
def api_playlist_ebook():
    """创建批量下载字幕并生成 EPUB/Markdown 电子书的任务"""
    tm = get_task_manager()
    if not tm:
        return jsonify({'error': 'Task manager not initialized'}), 500

    data = _safe_get_json(request)
    url = _sanitize_url(data.get('url') or '')
    items = data.get('items') or []
    if not isinstance(items, list) or len(items) == 0:
        return jsonify({'error': '请至少选择 1 集再开始下载'}), 400

    title = (data.get('title') or 'Subtitles eBook').strip()
    uploader = (data.get('uploader') or 'BBC iPlayer').strip()
    sub_langs = data.get('sub_langs') or ['en.*']
    if isinstance(sub_langs, str):
        sub_langs = [s.strip() for s in sub_langs.split(',') if s.strip()] or ['en.*']
    ebook_formats = data.get('ebook_formats') or ['epub']
    if isinstance(ebook_formats, str):
        ebook_formats = [ebook_formats]
    auto_subtitles = bool(data.get('auto_subtitles', False))
    thumbnail = data.get('thumbnail')

    task = tm.add_task(
        url=url or (items[0].get('url') if isinstance(items[0], dict) else ''),
        mode='subtitle_ebook',
        quality='best',
        title=title,
        uploader=uploader,
        thumbnail=thumbnail,
        subtitles=sub_langs,
        auto_subtitles=auto_subtitles,
        subtitles_only=True,
        playlist_items=items,
        ebook_formats=ebook_formats,
        ebook_title=title,
        skip_probe=True,
    )
    return jsonify({'task_id': task.id, 'task': task.to_dict()})


@api_bp.route('/playlist_download', methods=['POST'])
def api_playlist_download():
    """批量将剧集 / 播放列表中所选分集加入下载队列（支持视频+音频、仅音频、仅视频，以及同时另存纯音频）"""
    tm = get_task_manager()
    if not tm:
        return jsonify({'error': 'Task manager not initialized'}), 500

    data = _safe_get_json(request)
    items = data.get('items') or []
    if not isinstance(items, list) or len(items) == 0:
        return jsonify({'error': '请至少选择 1 集再开始下载'}), 400

    raw_mode = str(data.get('mode') or 'merged').strip().lower()
    mode_map = {
        'merged': 'merged',
        'video_audio': 'merged',
        'video': 'video_only',
        'video_only': 'video_only',
        'audio': 'audio_only',
        'audio_only': 'audio_only',
    }
    if raw_mode not in mode_map:
        return jsonify({'error': f'不支持的批量下载模式: {raw_mode}'}), 400
    mode = mode_map[raw_mode]

    quality = str(data.get('quality') or 'best').strip() or 'best'
    also_audio = bool(data.get('also_audio', False)) and mode != 'audio_only'
    series_title = (data.get('title') or 'Playlist').strip()
    uploader = (data.get('uploader') or '').strip() or None
    series_thumb = data.get('thumbnail') or None

    raw_sub_langs = data.get('sub_langs')
    sub_langs = []
    if isinstance(raw_sub_langs, str):
        sub_langs = [s.strip() for s in raw_sub_langs.split(',') if s.strip()]
    elif isinstance(raw_sub_langs, list):
        sub_langs = [str(s).strip() for s in raw_sub_langs if str(s).strip()]
    auto_subtitles = bool(data.get('auto_subtitles', False))

    from service.tasks.downloader import _safe_filename
    series_folder = _safe_filename(series_title) or 'Playlist'
    audio_subdir = f"{series_folder}/audio" if also_audio else series_folder

    created_tasks = []
    skipped = 0
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            skipped += 1
            continue
        ep_url = _sanitize_url(item.get('url') or '')
        if not ep_url or not validate_url(ep_url):
            skipped += 1
            continue

        raw_ep_title = str(item.get('title') or item.get('raw_title') or f'Episode {idx}').strip()
        season = item.get('season')
        ep_num = item.get('episode')
        ep_index = item.get('index') or idx
        if season is not None and ep_num is not None:
            ep_display_title = f"S{int(season):02d}E{int(ep_num):02d} - {raw_ep_title}"
        else:
            ep_display_title = f"{int(ep_index):02d} - {raw_ep_title}"

        ep_id = str(item.get('id') or f'ep{idx}')
        ep_thumb = item.get('thumbnail') or series_thumb

        primary_task = tm.add_task(
            url=ep_url,
            mode=mode,
            quality='best' if mode == 'audio_only' else quality,
            title=ep_display_title,
            uploader=uploader,
            thumbnail=ep_thumb,
            subtitles=sub_langs if mode != 'audio_only' else [],
            auto_subtitles=auto_subtitles if mode != 'audio_only' else False,
            output_subdir=series_folder,
            skip_probe=True,
            info_cache={'title': ep_display_title, 'id': ep_id},
        )
        created_tasks.append(primary_task)

        if also_audio:
            audio_task = tm.add_task(
                url=ep_url,
                mode='audio_only',
                quality='best',
                title=f"{ep_display_title} (音频)",
                uploader=uploader,
                thumbnail=ep_thumb,
                output_subdir=audio_subdir,
                skip_probe=True,
                info_cache={'title': ep_display_title, 'id': ep_id},
            )
            created_tasks.append(audio_task)

    if not created_tasks:
        return jsonify({'error': '所选分集中没有有效的视频链接'}), 400

    return jsonify({
        'count': len(created_tasks),
        'skipped': skipped,
        'output_subdir': series_folder,
        'task_ids': [t.id for t in created_tasks],
        'tasks': [t.to_dict() for t in created_tasks],
    })



