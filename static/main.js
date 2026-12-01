let currentVideoInfo = null;
let currentEventSource = null;
let currentTaskId = null;
let downloadStartTime = null;
const MAX_LOG_LINES = 500;
let isFetchingInfo = false;  // 防止重复请求
let lastFetchedUrl = '';     // 记录上次请求的URL

// 主题按钮的线条图标 (跟随 currentColor)
const SUN_ICON = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="3"/><path d="M8 1.5v1.5M8 13v1.5M1.5 8H3M13 8h1.5M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M3.4 12.6l1.1-1.1M11.5 4.5l1.1-1.1"/></svg>';
const MOON_ICON = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" aria-hidden="true"><path d="M13.5 9.6A5.5 5.5 0 0 1 6.4 2.5a5.5 5.5 0 1 0 7.1 7.1Z"/></svg>';

// --- Theme Toggle & Clean UI Helper Controllers ---
(function() {
    // 1. 初始化与切换主题
    const savedTheme = localStorage.getItem('theme') || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    document.documentElement.setAttribute('data-theme', savedTheme);

    function updateThemeBtn(theme) {
        const btn = document.getElementById('themeToggleBtn');
        if (btn) {
            btn.innerHTML = theme === 'dark' ? SUN_ICON : MOON_ICON;
            btn.setAttribute('aria-label', theme === 'dark' ? '切换到浅色' : '切换到深色');
        }
    }

    async function loadYtdlpVersion() {
        const verText = document.getElementById('ytdlpVerText');
        if (!verText) return;
        try {
            const resp = await fetch('/api/ytdlp/version');
            const data = await resp.json();
            if (data.version) {
                verText.textContent = `yt-dlp: ${data.version}`;
            } else {
                verText.textContent = 'yt-dlp: 未知版本';
            }
        } catch (e) {
            verText.textContent = 'yt-dlp';
        }
    }

    async function handleYtdlpUpdate() {
        const updateBtn = document.getElementById('ytdlpUpdateBtn');
        const verText = document.getElementById('ytdlpVerText');
        if (!updateBtn || updateBtn.disabled) return;
        updateBtn.disabled = true;
        const oldText = updateBtn.textContent;
        updateBtn.textContent = '更新中…';
        window.showToast('正在检查并更新 yt-dlp 内核，请稍候...', 'info');

        try {
            const resp = await fetch('/api/ytdlp/update', { method: 'POST' });
            const data = await resp.json();
            if (resp.ok && data.success) {
                window.showToast(data.message || 'yt-dlp 内核更新成功！', 'success');
                if (data.new_version && verText) {
                    verText.textContent = `yt-dlp: ${data.new_version}`;
                } else {
                    loadYtdlpVersion();
                }
            } else {
                window.showToast(data.message || '更新失败', 'error');
            }
        } catch (e) {
            window.showToast('更新请求异常: ' + e.message, 'error');
        } finally {
            updateBtn.disabled = false;
            updateBtn.textContent = oldText;
        }
    }

    // 2. 剪贴板与输入框辅助
    function setupInputControls() {
        const urlInput = document.getElementById('videoUrl');
        const clearBtn = document.getElementById('clearUrlBtn');
        const pasteBtn = document.getElementById('pasteUrlBtn');

        function updateClearBtn() {
            if (clearBtn && urlInput) {
                clearBtn.style.display = urlInput.value.trim() ? 'flex' : 'none';
            }
        }

        if (urlInput) {
            urlInput.addEventListener('input', updateClearBtn);
            urlInput.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    const val = urlInput.value.trim();
                    if (!val) return;
                    if (currentVideoInfo && lastFetchedUrl === val) {
                        downloadMedia();
                    } else {
                        fetchVideoInfo(val);
                    }
                }
            });
        }

        if (clearBtn && urlInput) {
            clearBtn.addEventListener('click', () => {
                urlInput.value = '';
                updateClearBtn();
                urlInput.focus();
                window.hideErrorMessage();
                hideVideoSections();
            });
        }

        if (pasteBtn && urlInput) {
            pasteBtn.addEventListener('click', async () => {
                try {
                    const text = await navigator.clipboard.readText();
                    if (text && text.trim()) {
                        urlInput.value = text.trim();
                        updateClearBtn();
                        fetchVideoInfo(text.trim());
                        window.showToast('已从剪贴板粘贴链接', 'info');
                    } else {
                        window.showToast('剪贴板中未发现内容', 'warning');
                    }
                } catch (err) {
                    // 若无权限，聚焦让用户 Ctrl+V
                    urlInput.focus();
                    window.showToast('请直接在输入框按 Ctrl+V 粘贴', 'info');
                }
            });
        }

        // 页面任意处粘贴 / 拖入链接，都填进链接框并解析
        function takeUrl(text) {
            const m = (text || '').match(/https?:\/\/\S+/);
            if (!m || !urlInput) return false;
            urlInput.value = m[0];
            updateClearBtn();
            urlInput.focus();
            fetchVideoInfo(m[0]);
            return true;
        }

        document.addEventListener('paste', (e) => {
            const t = e.target;
            if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
            const text = e.clipboardData && e.clipboardData.getData('text');
            if (takeUrl(text)) e.preventDefault();
        });

        let dragDepth = 0;
        const hasText = (e) => e.dataTransfer && Array.from(e.dataTransfer.types).some(x => x === 'text/uri-list' || x === 'text/plain');
        document.addEventListener('dragenter', (e) => {
            if (!hasText(e)) return;
            dragDepth++;
            document.body.classList.add('is-dragging');
        });
        document.addEventListener('dragleave', () => {
            dragDepth = Math.max(0, dragDepth - 1);
            if (!dragDepth) document.body.classList.remove('is-dragging');
        });
        document.addEventListener('dragover', (e) => {
            if (hasText(e)) e.preventDefault();
        });
        document.addEventListener('drop', (e) => {
            dragDepth = 0;
            document.body.classList.remove('is-dragging');
            if (!hasText(e)) return;
            e.preventDefault();
            const text = e.dataTransfer.getData('text/uri-list') || e.dataTransfer.getData('text/plain');
            if (!takeUrl(text)) window.showToast('没有在拖入的内容里找到链接', 'warning');
        });
    }

    document.addEventListener('DOMContentLoaded', () => {
        updateThemeBtn(savedTheme);
        loadYtdlpVersion();
        loadDownloadDir();
        setupInputControls();

        const updateBtn = document.getElementById('ytdlpUpdateBtn');
        if (updateBtn) {
            updateBtn.addEventListener('click', handleYtdlpUpdate);
        }
        const dirInput = document.getElementById('downloadDirInput');
        if (dirInput) {
            dirInput.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    dirInput.blur();
                }
            });
            dirInput.addEventListener('change', () => {
                saveDownloadDir();
            });
        }
        const btn = document.getElementById('themeToggleBtn');
        if (btn) {
            btn.addEventListener('click', () => {
                const currentTheme = document.documentElement.getAttribute('data-theme') || 'light';
                const newTheme = currentTheme === 'dark' ? 'light' : 'dark';
                document.documentElement.setAttribute('data-theme', newTheme);
                localStorage.setItem('theme', newTheme);
                updateThemeBtn(newTheme);
            });
        }
    });

    // 3. Toast 提示框系统 (带去重与防抖保护)
    let lastToastKey = '';
    let lastToastTime = 0;
    window.showToast = function(message, type = 'error') {
        const now = Date.now();
        const toastKey = `${type}:${message}`;
        if (toastKey === lastToastKey && (now - lastToastTime) < 2000) {
            return; // 2秒内相同消息忽略，防止重复提示
        }
        lastToastKey = toastKey;
        lastToastTime = now;

        let container = document.getElementById('toastContainer');
        if (!container) {
            container = document.createElement('div');
            container.id = 'toastContainer';
            container.className = 'toast-container';
            document.body.appendChild(container);
        }
        const toast = document.createElement('div');
        toast.className = `toast toast-${type}`;
        toast.innerHTML = `
            <span class="toast-message">${message}</span>
            <button class="toast-close-btn" aria-label="关闭">&times;</button>
        `;
        container.appendChild(toast);
        toast.querySelector('.toast-close-btn').addEventListener('click', () => {
            toast.classList.add('toast-leave');
            toast.addEventListener('transitionend', () => toast.remove());
        });
        setTimeout(() => { toast.classList.add('toast-enter-active'); }, 10);
        setTimeout(() => {
            if (toast.parentNode) {
                toast.classList.add('toast-leave');
                toast.addEventListener('transitionend', () => toast.remove());
            }
        }, 4000);
    };

    // 4. 标准可靠的动画显示/隐藏辅助函数
    window.showElement = function(el) {
        if (!el) return;
        el.style.display = 'block';
        el.offsetHeight; // trigger reflow
        el.classList.add('show');
    };

    window.hideElement = function(el) {
        if (!el) return;
        el.classList.remove('show');
        el.style.display = 'none';
    };

    window.showErrorMessage = function(msg) {
        const errEl = document.getElementById('error-message');
        if (!errEl) return;
        if (msg) {
            errEl.textContent = msg;
            window.showElement(errEl);
        } else {
            window.hideErrorMessage();
        }
    };

    window.hideErrorMessage = function() {
        const errEl = document.getElementById('error-message');
        if (!errEl) return;
        errEl.textContent = '';
        window.hideElement(errEl);
    };

    window.setDownloadBtnState = function(state, text) {
        const btn = document.getElementById('mainDownloadBtn') || document.querySelector('.download-btn');
        if (!btn) return;
        const label = btn.querySelector('.btn-label') || btn;
        if (state === 'loading') {
            btn.disabled = true;
            btn.classList.add('pulse-glow');
            if (text) label.textContent = text;
        } else if (state === 'disabled') {
            btn.disabled = true;
            btn.classList.remove('pulse-glow');
            if (text) label.textContent = text;
        } else {
            btn.disabled = false;
            btn.classList.remove('pulse-glow');
            label.textContent = text || '下载';
        }
    };
})();

// 当URL输入框失去焦点时，获取视频信息
document.getElementById('videoUrl').addEventListener('blur', function () {
    const url = this.value.trim();
    if (url && url !== lastFetchedUrl) {
        fetchVideoInfo(url);
    }
});

// 当输入框内容变化时，也尝试获取信息（可选）
document.getElementById('videoUrl').addEventListener('input', function () {
    const url = this.value.trim();
    // 如果URL看起来是完整的（包含http/https），立即获取信息
    if (url && (url.startsWith('http://') || url.startsWith('https://')) && url !== lastFetchedUrl) {
        // 延迟一点时间，避免输入过程中频繁请求
        clearTimeout(this.inputTimeout);
        this.inputTimeout = setTimeout(() => {
            fetchVideoInfo(url);
        }, 800);
    }
});

// 当下载模式改变时，统一更新表单与质量选项
document.querySelectorAll('input[name="downloadMode"]').forEach(radio => {
    radio.addEventListener('change', function () {
        const mode = this.value;
        // 切到“仅字幕”时，如果字幕下拉框当前为“不下载字幕”，自动选中第一个可用语言
        if (mode === 'subtitles') {
            const subSelect = document.getElementById('subtitles');
            if (subSelect && !subSelect.value) {
                const firstValid = Array.from(subSelect.options).find(o => o.value);
                if (firstValid) subSelect.value = firstValid.value;
            }
        }
        if (currentVideoInfo && !isPlaylistMode()) {
            updateQualityOptions(currentVideoInfo.formats || [], currentVideoInfo.quality_pairs || {});
        }
        syncUnifiedFormUI();
    });
});

let probeStatusTimer = null;

function showProbeStatus(url) {
    const banner = document.getElementById('probeStatusBanner');
    const textEl = document.getElementById('probeStatusText');
    const dlBtn = document.getElementById('mainDownloadBtn');
    const dlLabel = dlBtn ? dlBtn.querySelector('.btn-label') : null;
    const low = (url || '').toLowerCase();
    const isBbcSingle = low.includes('bbc.co.uk/iplayer/episode/');
    const isPlaylist = low.includes('bbc.co.uk/iplayer/episodes/') || low.includes('youtube.com/playlist') || low.includes('bilibili.com/bangumi/play/ss');

    const startMs = Date.now();
    const renderMsg = () => {
        if (!textEl) return;
        const sec = Math.max(0, Math.floor((Date.now() - startMs) / 1000));
        const elapsed = sec > 0 ? `（已用 ${sec}s）` : '';
        if (isBbcSingle) {
            textEl.textContent = `正在解析 BBC iPlayer 单集与字幕，首次解析约需 20–40 秒${elapsed}… 提示：直接粘贴剧集主页 /episodes/ 仅需 2 秒`;
        } else if (isPlaylist) {
            textEl.textContent = `正在拉取剧集 / 播放列表分集信息${elapsed}…`;
        } else {
            textEl.textContent = `正在解析视频、清晰度与字幕信息${elapsed}…`;
        }
    };

    if (probeStatusTimer) {
        clearInterval(probeStatusTimer);
        probeStatusTimer = null;
    }
    renderMsg();
    if (banner) banner.style.display = 'flex';
    probeStatusTimer = setInterval(renderMsg, 1000);

    if (dlBtn) {
        dlBtn.disabled = true;
        if (dlLabel) {
            if (!dlBtn.dataset.origLabel) dlBtn.dataset.origLabel = dlLabel.textContent;
            dlLabel.textContent = '正在解析链接…';
        }
    }
}

function hideProbeStatus() {
    if (probeStatusTimer) {
        clearInterval(probeStatusTimer);
        probeStatusTimer = null;
    }
    const banner = document.getElementById('probeStatusBanner');
    if (banner) banner.style.display = 'none';
    const dlBtn = document.getElementById('mainDownloadBtn');
    const dlLabel = dlBtn ? dlBtn.querySelector('.btn-label') : null;
    if (dlBtn) {
        dlBtn.disabled = false;
        if (dlLabel && dlBtn.dataset.origLabel) {
            dlLabel.textContent = dlBtn.dataset.origLabel;
        }
    }
    if (typeof syncUnifiedFormUI === 'function') {
        syncUnifiedFormUI();
    }
}

async function fetchVideoInfo(url) {
    if (!url) {
        return;
    }

    // 防止重复请求
    if (isFetchingInfo) {
        console.log('已有请求进行中，跳过');
        return;
    }
    if (url === lastFetchedUrl && currentVideoInfo) {
        console.log('URL相同且已有缓存，跳过');
        return;
    }

    isFetchingInfo = true;

    // 切换新链接时先清理上一条视频/剧集的旧状态，避免探测失败或切换时残留旧数据
    if (url !== lastFetchedUrl) {
        hideVideoSections();
    }

    // 显示加载状态 & 清理旧错误
    const inputField = document.getElementById('videoUrl');
    const originalPlaceholder = inputField.placeholder;
    const errorMessage = document.getElementById('error-message');
    inputField.placeholder = '正在获取视频信息...';
    errorMessage.style.display = 'none';
    errorMessage.textContent = '';
    showProbeStatus(url);

    try {
        const response = await fetch('/api/info', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({ url: url })
        });
        const data = await response.json();

        if (data.error) {
            console.error('获取视频信息失败:', data.error);
            errorMessage.textContent = '获取视频信息失败: ' + data.error;
            errorMessage.style.display = 'block';
            hideVideoSections();
            return;
        }

        currentVideoInfo = data;
        lastFetchedUrl = url;  // 记录成功获取信息的URL

        // 剧集 / 播放列表分支
        if (data.is_playlist && Array.isArray(data.entries) && data.entries.length > 0) {
            updateSeriesSwitchBar(null);
            try {
                displayVideoInfo(data);
            } catch (e) {
                console.error('displayVideoInfo 出错:', e);
            }
            renderPlaylistPanel(data);
            showVideoSections();
            return;
        } else {
            hidePlaylistPanel();
            updateSeriesSwitchBar(data.series_url || null);
        }

        // 分别处理各个步骤，防止某一步失败导致状态不一致
        let hasError = false;
        let stepError = '';

        // 显示视频信息
        try {
            displayVideoInfo(data);
        } catch (e) {
            console.error('displayVideoInfo 出错:', e);
            stepError += 'displayVideoInfo: ' + e.message + '; ';
            hasError = true;
        }

        // 更新质量选项
        try {
            updateQualityOptions(data.formats || [], data.quality_pairs || {});
        } catch (e) {
            console.error('updateQualityOptions 出错:', e);
            stepError += 'updateQualityOptions: ' + e.message + '; ';
            hasError = true;
        }

        // 更新字幕选项
        try {
            updateSubtitleOptions(data.subtitles || [], data.auto_subtitles || data.automatic_captions || []);
        } catch (e) {
            console.error('updateSubtitleOptions 出错:', e);
            stepError += 'updateSubtitleOptions: ' + e.message + '; ';
            hasError = true;
        }

        // 显示质量和字幕部分（同时清除错误消息）
        showVideoSections();
        syncUnifiedFormUI();

        // 如果有非致命错误，在控制台记录但不阻止使用
        if (hasError) {
            console.warn('部分处理出错但仍可使用: ', stepError);
        }
    } catch (error) {
        console.error('获取视频信息出错:', error);
        errorMessage.textContent = '获取视频信息出错，请检查网络或链接。';
        errorMessage.style.display = 'block';
        hideVideoSections();
    } finally {
        isFetchingInfo = false;
        hideProbeStatus();
        inputField.placeholder = originalPlaceholder;
    }
}

function displayVideoInfo(data) {
    const videoInfo = document.getElementById('videoInfo');
    const title = document.getElementById('videoTitle');
    const uploader = document.getElementById('videoUploader');
    const extractor = document.getElementById('videoExtractor');
    const maxRes = document.getElementById('videoMaxRes');
    const durationBadge = document.getElementById('durationBadge');
    const thumbImg = document.getElementById('videoThumb');
    const thumbFallback = document.getElementById('thumbFallback');
    const extraNote = document.getElementById('videoExtraNote');

    if (title) title.textContent = data.title || '未知媒体标题';
    if (uploader) uploader.textContent = data.uploader || data.channel || data.creator || '未知作者';
    if (extractor) extractor.textContent = data.extractor_key || data.extractor || '通用媒体';
    if (maxRes) {
        maxRes.textContent = data.max_height ? `最高 ${data.max_height}p` : '';
    }
    if (durationBadge) {
        durationBadge.textContent = formatDuration(data.duration);
        durationBadge.style.display = data.duration ? '' : 'none';
    }

    if (thumbImg && thumbFallback) {
        if (data.thumbnail && typeof data.thumbnail === 'string' && (data.thumbnail.startsWith('http://') || data.thumbnail.startsWith('https://') || data.thumbnail.startsWith('/static/'))) {
            thumbImg.src = data.thumbnail;
            thumbImg.style.display = 'block';
            thumbFallback.style.display = 'none';
            thumbImg.onerror = () => {
                thumbImg.style.display = 'none';
                thumbFallback.style.display = 'flex';
            };
        } else {
            thumbImg.style.display = 'none';
            thumbFallback.style.display = 'flex';
        }
    }

    if (extraNote) {
        if (data.quality_warning) {
            extraNote.textContent = data.quality_warning;
            extraNote.style.display = 'block';
        } else {
            extraNote.textContent = '';
            extraNote.style.display = 'none';
        }
    }

    if (videoInfo) {
        window.showElement(videoInfo);
    }
}

function formatDuration(seconds) {
    if (!seconds) return '未知';
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const secs = seconds % 60;
    if (hours > 0) {
        return `${hours}:${minutes.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
    }
    return `${minutes}:${secs.toString().padStart(2, '0')}`;
}

// 将像素高度转换为清晰度标签。每个高度对应唯一标签，
// 避免 1440p / 800p 等非标准高度被归入 "1080P"/"720P" 导致出现重复选项。
function qualityLabel(h) {
    if (h === 4320) return '8K';
    if (h === 2160) return '4K';
    if (h === 1440) return '2K';
    if (h < 360) return `${h}P (低清)`;
    return `${h}P`;
}

function updateQualityOptions(formats, qualityPairs) {
    const qualityContainer = document.querySelector('#qualitySection .radio-group');
    const downloadMode = document.querySelector('input[name="downloadMode"]:checked').value;

    // 记录之前的选择 (若尚未记录则读取当前已选或默认 best)
    const prevSelection = window._lastQualitySelection || document.querySelector('#qualitySection input[name="quality"]:checked')?.value || 'best';

    // 清空现有选项
    qualityContainer.innerHTML = '';

    // 总是添加自动推荐选项
    const bestOption = document.createElement('div');
    bestOption.className = 'radio-option';
    bestOption.innerHTML = `
                <input type="radio" id="best" name="quality" value="best" checked>
                <label for="best">自动</label>
            `;
    qualityContainer.appendChild(bestOption);

    let usedPairs = false;
    if (qualityPairs && Object.keys(qualityPairs).length > 0 && downloadMode !== 'audio') {
        const heights = Object.keys(qualityPairs).filter(k => k !== 'default_best').map(h => parseInt(h)).filter(h => !isNaN(h));
        if (heights.length > 0) {
            heights.sort((a, b) => b - a);
            heights.forEach(h => {
                const pair = qualityPairs[h];
                if (!pair || !pair.video || !pair.audio) return;
                const option = document.createElement('div');
                option.className = 'radio-option';
                const labelTxt = qualityLabel(h);
                option.innerHTML = `
                            <input type="radio" id="q${h}" name="quality" value="${h}" data-vfmt="${pair.video}" data-afmt="${pair.audio}">
                            <label for="q${h}">${labelTxt}</label>
                        `;
                qualityContainer.appendChild(option);
            });
            usedPairs = true;
        }
    }

    if (!usedPairs && downloadMode === 'audio') {
        // 收集音频格式，使用Map来确保唯一性
        const audioFormats = new Map();
        formats.forEach(format => {
            if (format.acodec && format.acodec !== 'none') {
                const quality = format.abr || format.audio_quality || '未知';
                if (quality !== '未知' && !audioFormats.has(quality)) {
                    audioFormats.set(quality, quality);
                }
            }
        });

        // 如果没有找到音频格式，添加默认选项
        if (audioFormats.size === 0) {
            ['320k', '256k', '192k', '128k', '96k', '64k'].forEach(quality => {
                const option = document.createElement('div');
                option.className = 'radio-option';
                option.innerHTML = `
                            <input type="radio" id="audio_${quality}" name="quality" value="${quality}">
                            <label for="audio_${quality}">${quality}</label>
                        `;
                qualityContainer.appendChild(option);
            });
        } else {
            // 排序并添加音频质量选项
            Array.from(audioFormats.keys()).sort((a, b) => {
                const aNum = parseInt(a);
                const bNum = parseInt(b);
                return bNum - aNum;
            }).forEach(quality => {
                const option = document.createElement('div');
                option.className = 'radio-option';
                option.innerHTML = `
                            <input type="radio" id="audio_${quality}" name="quality" value="${quality}">
                            <label for="audio_${quality}">${quality}</label>
                        `;
                qualityContainer.appendChild(option);
            });
        }
    } else if (!usedPairs && downloadMode !== 'audio') {
        // 视频模式：收集所有可用的有效高度，使用Map确保唯一性
        const heights = new Map();
        formats.forEach(format => {
            const height = format.effective_height || format.height;
            if (height && height > 0) {  // 显示所有可用质量
                if (!heights.has(height)) {
                    heights.set(height, height);
                }
            }
        });

        // 排序并添加选项（不再添加默认选项）
        Array.from(heights.keys()).sort((a, b) => b - a).forEach(height => {
            const option = document.createElement('div');
            option.className = 'radio-option';
            const label = qualityLabel(height);

            option.innerHTML = `
                        <input type="radio" id="q${height}" name="quality" value="${height}">
                        <label for="q${height}">${label}</label>
                    `;
            qualityContainer.appendChild(option);
        });

        // 没有可选清晰度时只保留“自动”
    }

    // 恢复之前的选择
    const radios = qualityContainer.querySelectorAll('input[name="quality"]');
    let restored = false;
    radios.forEach(r => {
        if (r.value === prevSelection) {
            r.checked = true;
            restored = true;
        }
    });
    if (!restored) {
        // 如果之前的选项不存在，保留 best
        const bestRadio = qualityContainer.querySelector('input[value="best"]');
        if (bestRadio) bestRadio.checked = true;
    }

    // 添加监听保存新的选择
    radios.forEach(r => {
        r.addEventListener('change', () => {
            if (r.checked) {
                window._lastQualitySelection = r.value;
            }
        });
    });
    // 初次生成立即保存当前有效选择
    window._lastQualitySelection = qualityContainer.querySelector('input[name="quality"]:checked')?.value || 'best';

    // 质量选项更新成功后，清除任何错误消息
    const errorMessage = document.getElementById('error-message');
    if (errorMessage && qualityContainer.children.length > 1) {
        // 如果质量选项多于1个（不只有"自动推荐"），说明信息获取成功，清除错误
        errorMessage.style.display = 'none';
        errorMessage.textContent = '';
    }
}

function addLog(message, type = 'info') {
    const logContainer = document.getElementById('logContainer');
    const logStats = document.getElementById('logStats');
    if (!logContainer) return;
    const timestamp = new Date().toLocaleTimeString();

    // 创建安全无注入风险的日志条目
    const logEntry = document.createElement('div');
    logEntry.className = `log-entry log-${type}`;

    const timeSpan = document.createElement('span');
    timeSpan.className = 'log-time';
    timeSpan.textContent = `[${timestamp}] `;

    const msgSpan = document.createElement('span');
    msgSpan.className = 'log-message';
    msgSpan.textContent = String(message || '');

    logEntry.appendChild(timeSpan);
    logEntry.appendChild(msgSpan);

    // 添加到日志容器
    logContainer.appendChild(logEntry);
    // 截断过长日志
    while (logContainer.children.length > MAX_LOG_LINES) {
        logContainer.removeChild(logContainer.firstChild);
    }
    logContainer.scrollTop = logContainer.scrollHeight;

    // 更新日志统计
    const entryCount = logContainer.children.length;
    const errorCount = logContainer.querySelectorAll('.log-error').length;
    const warningCount = logContainer.querySelectorAll('.log-warning').length;

    let statsText = `共 ${entryCount} 条`;
    if (errorCount > 0) statsText += `, 错误 ${errorCount}`;
    if (warningCount > 0) statsText += `, 警告 ${warningCount}`;

    logStats.textContent = statsText;
}

function clearLogs() {
    // 清理日志内容
    document.getElementById('logContainer').textContent = '';

    // 清理下载状态显示
    const statusText = document.getElementById('statusText');
    const progressPercent = document.getElementById('progressPercent');
    const remainingTime = document.getElementById('remainingTime');

    // 重置为初始状态
    statusText.textContent = '等待中';
    progressPercent.textContent = '0.0%';
    remainingTime.textContent = '--:--';

    // 隐藏进度条
    const progressContainer = document.getElementById('progress');
    progressContainer.style.display = 'none';

    // 重置进度条
    const progressBar = document.querySelector('.progress-fill');
    progressBar.style.width = '0%';

    // 重置下载按钮状态
    window.setDownloadBtnState('idle');

    // 清理字幕按钮状态
    const subtitleButton = document.querySelector('.subtitle-btn');
    if (subtitleButton) {
        subtitleButton.disabled = false;
        subtitleButton.textContent = '下载字幕';
    }

    // 清理视频信息与输入
    hideVideoSections();
    currentVideoInfo = null;
    lastFetchedUrl = '';

    const videoUrlInput = document.getElementById('videoUrl');
    if (videoUrlInput) {
        videoUrlInput.value = '';
    }
    const clearBtn = document.getElementById('clearUrlBtn');
    if (clearBtn) clearBtn.style.display = 'none';

    // 清理日志统计
    const logStats = document.getElementById('logStats');
    if (logStats) {
        logStats.textContent = '暂无记录';
    }

    // 关闭可能存在的下载连接
    if (currentEventSource) {
        currentEventSource.close();
        currentEventSource = null;
    }

    downloadStartTime = null;
    addLog('已清理所有下载记录和状态');
}

function toggleLogVisibility() {
    const logContainer = document.getElementById('logContainer');
    const toggleBtn = document.getElementById('toggleLogBtn');
    if (logContainer.style.display === 'none') {
        logContainer.style.display = 'block';
        toggleBtn.textContent = '隐藏日志';
    } else {
        logContainer.style.display = 'none';
        toggleBtn.textContent = '显示日志';
    }
}

function _normalizeSubtitleList(raw) {
    if (!raw) return [];
    if (Array.isArray(raw)) {
        return raw.filter(s => s && s.lang).map(s => ({ lang: s.lang, name: s.name || '' }));
    }
    if (typeof raw === 'object') {
        return Object.keys(raw)
            .filter(lang => lang && lang !== 'live_chat')
            .map(lang => {
                const items = raw[lang];
                const firstName = Array.isArray(items) && items[0] && items[0].name ? items[0].name : '';
                return { lang, name: firstName };
            });
    }
    return [];
}

function _syncSubtitleButtonState() {
    const subtitleSelect = document.getElementById('subtitles');
    const btn = document.getElementById('downloadSubtitleBtn') || document.querySelector('.subtitle-btn');
    if (!btn || !subtitleSelect) return;
    const hasSelection = Boolean(subtitleSelect.value);
    btn.disabled = !hasSelection;
    btn.title = hasSelection ? '仅下载当前选中的字幕文件 (.srt)' : '请先解析包含字幕的视频并选择语言';
}

function updateSubtitleOptions(subtitles, autoSubtitles) {
    const subtitleSelect = document.getElementById('subtitles');
    const subtitlesLabel = document.getElementById('subtitlesLabel');
    const subtitleBadge = document.getElementById('subtitleBadge');
    const manualList = _normalizeSubtitleList(subtitles);
    const autoList = _normalizeSubtitleList(autoSubtitles);
    const totalCount = manualList.length + autoList.length;
    const hasSubtitles = totalCount > 0;

    // 重置UI状态
    subtitleSelect.innerHTML = '';
    if (subtitlesLabel) subtitlesLabel.style.color = '';

    if (subtitleBadge) {
        subtitleBadge.className = 'subtitle-badge is-visible' + (hasSubtitles ? '' : ' is-empty');
        subtitleBadge.textContent = hasSubtitles ? `已检测到 ${totalCount} 种字幕` : '暂无可用字幕';
    }

    if (!hasSubtitles) {
        const emptyOpt = document.createElement('option');
        emptyOpt.value = '';
        emptyOpt.textContent = '该视频暂无可用字幕';
        subtitleSelect.appendChild(emptyOpt);
        _syncSubtitleButtonState();
        return;
    }

    if (subtitlesLabel) subtitlesLabel.style.color = 'var(--accent)';

    const formatLabel = (sub, tag) => {
        const namePart = sub.name && sub.name !== sub.lang ? ` · ${sub.name}` : '';
        return `${sub.lang}${namePart} (${tag})`;
    };

    // 填充人工字幕
    manualList.forEach(sub => {
        const opt = document.createElement('option');
        opt.value = sub.lang;
        opt.textContent = formatLabel(sub, '官方/人工');
        subtitleSelect.appendChild(opt);
    });

    // 填充自动字幕
    autoList.forEach(sub => {
        const opt = document.createElement('option');
        opt.value = sub.lang;
        opt.textContent = formatLabel(sub, '自动生成');
        subtitleSelect.appendChild(opt);
    });

    const noneOpt = document.createElement('option');
    noneOpt.value = '';
    noneOpt.textContent = '不下载字幕';
    subtitleSelect.appendChild(noneOpt);

    // 默认选中最佳字幕语言（优先英文/中文或首个官方字幕），方便一键下载
    const preferredOrder = ['en', 'en-GB', 'en-US', 'zh', 'zh-Hans', 'zh-CN', 'zh-Hant'];
    const allSubs = manualList.concat(autoList);
    let defaultLang = manualList.length > 0 ? manualList[0].lang : allSubs[0].lang;
    for (const pref of preferredOrder) {
        const match = manualList.find(s => s.lang.toLowerCase() === pref.toLowerCase())
            || allSubs.find(s => s.lang.toLowerCase() === pref.toLowerCase());
        if (match) {
            defaultLang = match.lang;
            break;
        }
    }
    subtitleSelect.value = defaultLang;
    subtitleSelect.onchange = _syncSubtitleButtonState;
    _syncSubtitleButtonState();
}

function showVideoSections() {
    const videoInfo = document.getElementById('videoInfo');
    const qualitySection = document.getElementById('qualitySection');
    if (videoInfo) window.showElement(videoInfo);
    if (qualitySection) qualitySection.style.display = '';
    window.hideErrorMessage();
}

function hideVideoSections() {
    currentVideoInfo = null;
    lastFetchedUrl = '';

    const videoInfo = document.getElementById('videoInfo');
    if (videoInfo) window.hideElement(videoInfo);
    hidePlaylistPanel();
    updateSeriesSwitchBar(null);

    // 重置质量选项为默认状态（只保留"自动推荐"）
    const qualityContainer = document.querySelector('#qualitySection .radio-group');
    if (qualityContainer) {
        qualityContainer.innerHTML = `
            <div class="radio-option">
                <input type="radio" id="best" name="quality" value="best" checked>
                <label for="best">自动</label>
            </div>
        `;
    }

    // 重置字幕选项
    const subtitleSelect = document.getElementById('subtitles');
    if (subtitleSelect) {
        subtitleSelect.innerHTML = '<option value="">粘贴链接后自动检测字幕</option>';
    }

    const subtitleBadge = document.getElementById('subtitleBadge');
    if (subtitleBadge) {
        subtitleBadge.className = 'subtitle-badge';
        subtitleBadge.textContent = '';
    }

    // 重置字幕标签颜色
    const subtitlesLabel = document.getElementById('subtitlesLabel');
    if (subtitlesLabel) {
        subtitlesLabel.style.color = '';
    }
    _syncSubtitleButtonState();
}

function mapQualityForBackend(raw) {
    if (!raw) return 'best';
    if (/^\d+$/.test(raw)) return `height<=${raw}`;
    const val = raw.toLowerCase();
    if (val === '4k') return 'best4k';
    if (val === '8k') return 'best8k';
    return val;
}

function closeCurrentEventSource() {
    if (currentEventSource) {
        try { currentEventSource.close(); } catch (e) { }
        currentEventSource = null;
    }
}

function resetProgressUI() {
    const bar = document.querySelector('.progress-fill');
    if (bar) {
        bar.style.width = '0%';
        bar.classList.remove('finished');
    }
    const percent = document.getElementById('progressPercent');
    if (percent) percent.textContent = '0.0%';
    const speed = document.getElementById('downloadSpeed');
    if (speed) speed.textContent = '--';
    const eta = document.getElementById('remainingTime');
    if (eta) eta.textContent = '--:--';
    updateStageStatus('queued');
}

function updateStageStatus(stage, status) {
    const statusText = document.getElementById('statusText');
    if (!statusText) return;
    let label = stage || status || '';
    statusText.className = 'stage-tag';
    switch (label) {
        case 'queued':
            label = '队列中';
            statusText.classList.add('tag-queued');
            break;
        case 'downloading':
            label = '正在下载';
            statusText.classList.add('tag-downloading');
            break;
        case 'merging':
            label = '合并处理中';
            statusText.classList.add('tag-merging');
            break;
        case 'finished':
            label = '下载完成';
            statusText.classList.add('tag-finished');
            break;
        case 'error':
            label = '任务出错';
            statusText.classList.add('tag-error');
            break;
        default:
            statusText.classList.add('tag-queued');
            break;
    }
    statusText.textContent = label;
}

function downloadMedia() {
    if (isPlaylistMode()) {
        return startPlaylistDownload();
    }

    const videoUrl = document.getElementById('videoUrl').value.trim();
    if (!videoUrl) {
        window.showErrorMessage('请输入视频链接');
        return;
    }
    const modeRaw = getSelectedDownloadMode();

    // 统一“仅字幕”分支：单集同样支持 SRT / EPUB / Markdown
    if (modeRaw === 'subtitles') {
        const subFormats = getSelectedSubtitleFormats();
        if (subFormats.length === 0) {
            window.showToast('请至少选择一种输出格式（SRT、EPUB 或 Markdown）', 'warning');
            return;
        }
        const wantsEbook = subFormats.includes('epub') || subFormats.includes('md');
        if (wantsEbook) {
            return startSingleVideoEbookDownload(videoUrl, subFormats);
        }
        return downloadSubtitles();
    }

    let mode;
    if (modeRaw === 'video') mode = 'video_only';
    else if (modeRaw === 'audio') mode = 'audio_only';
    else if (modeRaw === 'thumbnail') mode = 'thumbnail_only';
    else mode = 'merged';
    const qualityEl = document.querySelector('input[name="quality"]:checked');
    const qualityRaw = qualityEl.value;
    const quality = mapQualityForBackend(qualityRaw);
    const vfmt = qualityEl.getAttribute('data-vfmt');
    const afmt = qualityEl.getAttribute('data-afmt');
    const subtitles = document.getElementById('subtitles').value;
    const progressContainer = document.getElementById('progress');
    const progressBar = document.querySelector('.progress-fill');
    const progressPercent = document.getElementById('progressPercent');
    const remainingTime = document.getElementById('remainingTime');
    const downloadSpeed = document.getElementById('downloadSpeed');
    const progressTitle = document.getElementById('progressTitle');
    const progressUrl = document.getElementById('progressUrl');

    window.hideErrorMessage();
    closeCurrentEventSource();
    resetProgressUI();
    if (progressContainer) window.showElement(progressContainer);
    window.setDownloadBtnState('loading', '准备中…');
    if (progressTitle) progressTitle.textContent = currentVideoInfo?.title ? '下载中: ' + currentVideoInfo.title : '下载任务';
    if (progressUrl) progressUrl.textContent = videoUrl;
    addLog(`创建任务: mode=${mode} quality=${quality}`);

    const params = new URLSearchParams();
    params.set('url', videoUrl);
    params.set('mode', mode);
    params.set('quality', quality);
    if (subtitles) params.set('sub_langs', subtitles);
    const metaToggle = document.getElementById('metaToggle');
    if (metaToggle) {
        params.set('meta', metaToggle.checked ? '1' : '0');
    }
    const fastStart = document.getElementById('fastStartToggle');
    if (fastStart && fastStart.checked) {
        if (currentVideoInfo && currentVideoInfo.title) {
            try {
                const minimalInfo = {
                    title: currentVideoInfo.title,
                    id: currentVideoInfo.id || currentVideoInfo.video_id || undefined,
                    duration: currentVideoInfo.duration || undefined,
                    max_height: currentVideoInfo.max_height || undefined
                };
                Object.keys(minimalInfo).forEach(k => minimalInfo[k] === undefined && delete minimalInfo[k]);
                params.set('skip_probe', '1');
                params.set('info_cache', encodeURIComponent(JSON.stringify(minimalInfo)));
                addLog('启用快速启动 fast-path');
            } catch (e) {
                addLog('快速启动 JSON 序列化失败: ' + e, 'error');
            }
        }
    }
    const thumbnailToggle = document.getElementById('thumbnailToggle');
    if (thumbnailToggle && thumbnailToggle.checked) {
        params.set('write_thumbnail', '1');
        addLog('启用封面图下载');
    }
    if (vfmt && afmt && qualityRaw !== 'best') {
        params.set('video_format', vfmt);
        params.set('audio_format', afmt);
        addLog(`使用直选格式: v=${vfmt} a=${afmt}`);
    }

    const sseUrl = `/api/stream_task?${params.toString()}`;
    downloadStartTime = Date.now();
    currentTaskId = null;
    currentEventSource = new EventSource(sseUrl);

    currentEventSource.onmessage = (ev) => {
        if (!ev.data) return;
        let data;
        try { data = JSON.parse(ev.data); } catch (e) { return; }
        if (data.error) {
            addLog('任务出错: ' + data.error, 'error');
            window.showErrorMessage('任务出错: ' + data.error);
            updateStageStatus('error');
            window.setDownloadBtnState('idle');
            closeCurrentEventSource();
            return;
        }
        if (data.task_id && !currentTaskId) {
            currentTaskId = data.task_id;
            addLog(`任务ID: ${currentTaskId}`);
            // 任务已进入后台队列：按钮立即恢复，可以继续添加下一个
            window.setDownloadBtnState('idle');
            window.showToast('已加入下载队列', 'info');
            if (window.refreshQueue) window.refreshQueue();
        }
        if (data.type === 'log') {
            addLog(data.line);
        } else if (data.type === 'status') {
            updateStageStatus(data.stage, data.status);
            if (data.speed && downloadSpeed) {
                downloadSpeed.textContent = data.speed.trim();
            }
            if (typeof data.progress === 'number') {
                const pct = Math.min(100, Math.max(0, data.progress));
                const currentBar = progressBar || document.querySelector('.progress-fill');
                if (currentBar) {
                    currentBar.style.width = pct + '%';
                }
                if (progressPercent) progressPercent.textContent = pct.toFixed(1) + '%';
                
                if (data.eta && data.eta !== 'Unknown' && data.eta.trim()) {
                    if (remainingTime) remainingTime.textContent = data.eta.trim();
                } else {
                    const elapsed = (Date.now() - downloadStartTime) / 1000;
                    if (pct > 0 && pct < 100) {
                        const remaining = elapsed * (100 - pct) / pct;
                        const m = Math.floor(remaining / 60);
                        const s = Math.floor(remaining % 60);
                        if (remainingTime) {
                            if (m >= 60) {
                                const h = Math.floor(m / 60);
                                const remM = m % 60;
                                remainingTime.textContent = `${h.toString().padStart(2, '0')}:${remM.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
                            } else {
                                remainingTime.textContent = `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
                            }
                        }
                    } else if (pct >= 100) {
                        if (remainingTime) remainingTime.textContent = '00:00';
                    }
                }
            }
            if (data.status === 'finished') {
                addLog('任务完成: ' + (data.file_path || ''));
                const currentBar = progressBar || document.querySelector('.progress-fill');
                if (currentBar) {
                    currentBar.style.width = '100%';
                    currentBar.classList.add('finished');
                }
                if (progressPercent) progressPercent.textContent = '100%';
                if (downloadSpeed) downloadSpeed.textContent = '完成';
                updateStageStatus('finished');
                if (remainingTime) remainingTime.textContent = '00:00';
                window.setDownloadBtnState('idle');
                closeCurrentEventSource();
            } else if (data.status === 'error') {
                addLog('任务失败', 'error');
                window.setDownloadBtnState('idle');
                updateStageStatus('error');
                closeCurrentEventSource();
            }
        } else if (data.event === 'end') {
            closeCurrentEventSource();
            window.setDownloadBtnState('idle');
        }
    };

    currentEventSource.onerror = () => {
        addLog('SSE 连接出错或中断', 'error');
        window.showErrorMessage('与服务器的连接中断，请检查后端服务是否仍在运行。');
        window.setDownloadBtnState('idle');
        updateStageStatus('error');
        closeCurrentEventSource();
    };
}

async function cancelDownload() {
    if (currentTaskId) {
        try {
            const resp = await fetch(`/api/tasks/${currentTaskId}/cancel`, { method: 'POST' });
            const d = await resp.json();
            addLog('取消请求: ' + JSON.stringify(d));
        } catch (e) {
            addLog('取消请求失败: ' + e, 'error');
        }
    }
    closeCurrentEventSource();
    window.setDownloadBtnState('idle');
    updateStageStatus('error', '已取消');
    const pct = document.getElementById('progressPercent');
    if (pct) pct.textContent = '已取消';
    const eta = document.getElementById('remainingTime');
    if (eta) eta.textContent = '--:--';
    const spd = document.getElementById('downloadSpeed');
    if (spd) spd.textContent = '--';
    window.showToast('已取消下载任务', 'info');
}

function downloadSubtitles() {
    const videoUrl = document.getElementById('videoUrl').value.trim();
    const subtitles = document.getElementById('subtitles').value;
    const btn = document.querySelector('.subtitle-btn');

    if (!videoUrl) {
        window.showErrorMessage('请输入视频链接');
        return;
    }
    if (!subtitles) {
        window.showErrorMessage('请选择字幕语言');
        return;
    }
    window.hideErrorMessage();
    closeCurrentEventSource();
    resetProgressUI();
    const progressContainer = document.getElementById('progress');
    if (progressContainer) window.showElement(progressContainer);
    if (btn) {
        btn.disabled = true;
        btn.textContent = '下载字幕中…';
    }
    const params = new URLSearchParams();
    params.set('url', videoUrl);
    params.set('mode', 'merged');
    params.set('sub_langs', subtitles);
    params.set('subtitles_only', '1');
    params.set('quality', 'best');
    if (document.getElementById('playlistAutoSubs')?.checked) {
        params.set('auto_subtitles', '1');
    }

    const sseUrl = `/api/stream_task?${params.toString()}`;
    downloadStartTime = Date.now();
    currentEventSource = new EventSource(sseUrl);
    addLog('创建字幕任务: ' + subtitles);

    let subTaskNotified = false;
    currentEventSource.onmessage = (ev) => {
        if (!ev.data) return;
        let data;
        try { data = JSON.parse(ev.data); } catch (e) { return; }
        if (data.task_id && !subTaskNotified) {
            subTaskNotified = true;
            window.showToast('已加入下载队列（字幕）', 'info');
            if (window.refreshQueue) window.refreshQueue();
        }
        if (data.error) {
            addLog('字幕任务出错: ' + data.error, 'error');
            window.showErrorMessage('字幕任务出错: ' + data.error);
            if (btn) {
                btn.disabled = false;
                btn.textContent = '下载字幕';
            }
            closeCurrentEventSource();
            return;
        }
        if (data.type === 'log') { addLog(data.line); return; }
        if (data.type === 'status') {
            updateStageStatus(data.stage, data.status);
            if (typeof data.progress === 'number') {
                const pct = Math.min(100, Math.max(0, data.progress));
                const bar = document.querySelector('.progress-fill');
                if (bar) bar.style.width = pct + '%';
                const percent = document.getElementById('progressPercent');
                if (percent) percent.textContent = pct.toFixed(1) + '%';
                if (pct >= 100) {
                    if (btn) {
                        btn.disabled = false;
                        btn.textContent = '下载字幕';
                    }
                    window.showToast('字幕下载完成！', 'success');
                    closeCurrentEventSource();
                }
            }
        } else if (data.event === 'end') {
            if (btn) {
                btn.disabled = false;
                btn.textContent = '下载字幕';
            }
            closeCurrentEventSource();
        }
    };

    currentEventSource.onerror = () => {
        addLog('字幕 SSE 连接出错', 'error');
        window.showErrorMessage('与服务器的连接中断，请检查后端服务是否仍在运行。');
        if (btn) {
            btn.disabled = false;
            btn.textContent = '下载字幕';
        }
        closeCurrentEventSource();
    };
}

async function openDownloadDir() {
    try {
        const r = await fetch('/api/open_download_dir', { method: 'POST' });
        const d = await r.json();
        if (!d.success) {
            addLog('打开目录失败: ' + (d.error || '未知'), 'error');
            window.showToast('打开目录失败: ' + (d.error || '未知'), 'error');
        } else {
            addLog('已请求打开目录: ' + d.path);
        }
    } catch (e) {
        addLog('打开目录异常: ' + e, 'error');
    }
}

async function revealLastFile() {
    const btn = document.getElementById('revealLastBtn');
    if (btn) btn.disabled = true;
    try {
        const r = await fetch('/api/last_finished_file');
        const d = await r.json();
        if (!d.found) {
            addLog('没有已完成的任务文件');
            window.showToast('暂无最近下载的文件', 'info');
            return;
        }
        const name = d.file.split(/[/\\]/).pop();
        const post = await fetch('/api/reveal_file', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path: d.file, name: name })
        });
        const pr = await post.json();
        if (!pr.success) {
            addLog('定位文件失败: ' + (pr.error || '未知'), 'error');
            window.showToast('定位文件失败: ' + (pr.error || '未知'), 'error');
        } else {
            addLog('已在资源管理器中定位: ' + name);
        }
    } catch (e) {
        addLog('定位最近文件异常: ' + e, 'error');
    } finally {
        if (btn) btn.disabled = false;
    }
}

// --- 下载保存目录管理 ---
function updateDiskSpaceUI(freeGb) {
    const space = document.getElementById('diskFreeSpace');
    if (!space) return;
    if (typeof freeGb === 'number') {
        space.textContent = `可用 ${freeGb} GB`;
        space.className = 'dir-disk-space ' + (freeGb > 20 ? 'space-safe' : (freeGb > 5 ? 'space-warning' : 'space-danger'));
    } else {
        space.textContent = '';
        space.className = 'dir-disk-space space-safe';
    }
}

async function loadDownloadDir() {
    const input = document.getElementById('downloadDirInput');
    if (!input) return;
    try {
        const resp = await fetch('/api/download_dir');
        const data = await resp.json();
        if (data.success && data.path) {
            input.value = data.path;
            updateDiskSpaceUI(data.free_gb);
        }
    } catch (e) {
        console.error('加载保存目录失败', e);
    }
}

async function chooseDownloadDir() {
    const btn = document.getElementById('chooseDirBtn');
    const input = document.getElementById('downloadDirInput');
    if (btn) {
        btn.disabled = true;
        btn.textContent = '选择中…';
    }
    try {
        const resp = await fetch('/api/choose_download_dir', { method: 'POST' });
        const data = await resp.json();
        if (data.success && data.path) {
            if (input) input.value = data.path;
            updateDiskSpaceUI(data.free_gb);
            window.showToast(data.message || `下载目录已更新为: ${data.path}`, 'success');
            addLog(`已切换下载目录: ${data.path}`);
        } else if (!data.canceled) {
            window.showToast(data.error || '选择目录失败', 'error');
        }
    } catch (e) {
        window.showToast('请求选择目录异常: ' + (e.message || e), 'error');
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = '更改';
        }
    }
}

async function saveDownloadDir(customPath) {
    const input = document.getElementById('downloadDirInput');
    const targetPath = (customPath !== undefined ? customPath : (input ? input.value : '')).trim();
    if (!targetPath) {
        window.showToast('请输入有效的目录路径', 'warning');
        return;
    }
    try {
        const resp = await fetch('/api/download_dir', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path: targetPath })
        });
        const data = await resp.json();
        if (resp.ok && data.success) {
            if (input) input.value = data.path;
            updateDiskSpaceUI(data.free_gb);
            window.showToast(data.message || `下载目录已保存: ${data.path}`, 'success');
            addLog(`保存下载目录: ${data.path}`);
        } else {
            window.showToast(data.error || '保存下载目录失败', 'error');
            loadDownloadDir();
        }
    } catch (e) {
        window.showToast('保存目录网络异常: ' + (e.message || e), 'error');
        loadDownloadDir();
    }
}

// --- Playlist / Series Subtitle -> eBook Panel ---
function updateSeriesSwitchBar(seriesUrl) {
    const bar = document.getElementById('seriesSwitchBar');
    const btn = document.getElementById('seriesSwitchBtn');
    if (!bar || !btn) return;
    if (!seriesUrl) {
        bar.style.display = 'none';
        btn.onclick = null;
        return;
    }
    bar.style.display = 'flex';
    btn.onclick = () => {
        try {
            if (isFetchingInfo) {
                window.showToast && window.showToast('正在解析中，请稍候再试', 'info');
                return;
            }
            const input = document.getElementById('videoUrl');
            if (input) input.value = seriesUrl;
            const clearBtn = document.getElementById('clearUrlBtn');
            if (clearBtn) clearBtn.style.display = 'flex';
            bar.style.display = 'none';
            lastFetchedUrl = '';
            currentVideoInfo = null;
            fetchVideoInfo(seriesUrl);
        } catch (e) {
            console.error('切换整季剧集失败:', e);
            window.showToast && window.showToast('切换整季剧集失败: ' + (e.message || e), 'error');
        }
    };
}

function isPlaylistMode() {
    return Boolean(currentVideoInfo && currentVideoInfo.is_playlist && Array.isArray(currentVideoInfo.entries) && currentVideoInfo.entries.length > 0);
}

function getSelectedDownloadMode() {
    const checked = document.querySelector('input[name="downloadMode"]:checked');
    return checked ? checked.value : 'merged';
}

function getSelectedSubtitleFormats() {
    const fmts = [];
    if (document.getElementById('subFmtSrt')?.checked) fmts.push('srt');
    if (document.getElementById('subFmtEpub')?.checked) fmts.push('epub');
    if (document.getElementById('subFmtMd')?.checked) fmts.push('md');
    return fmts;
}

function populatePlaylistQualityChips() {
    const qualityContainer = document.querySelector('#qualitySection .radio-group');
    if (!qualityContainer) return;
    const prev = document.querySelector('#qualitySection input[name="quality"]:checked')?.value || 'best';
    const presets = [
        { value: 'best', label: '自动' },
        { value: '1080', label: '1080P' },
        { value: '720', label: '720P' },
        { value: '480', label: '480P' },
    ];
    qualityContainer.innerHTML = '';
    presets.forEach((p) => {
        const div = document.createElement('div');
        div.className = 'radio-option';
        const id = p.value === 'best' ? 'best' : `q${p.value}`;
        const checked = (prev === p.value || (prev === 'best' && p.value === 'best')) ? ' checked' : '';
        div.innerHTML = `<input type="radio" id="${id}" name="quality" value="${p.value}"${checked}><label for="${id}">${p.label}</label>`;
        qualityContainer.appendChild(div);
    });
    if (!qualityContainer.querySelector('input[name="quality"]:checked')) {
        const first = qualityContainer.querySelector('input[value="best"]');
        if (first) first.checked = true;
    }
}

function populatePlaylistSubtitleOptions() {
    const subtitleSelect = document.getElementById('subtitles');
    const subtitleBadge = document.getElementById('subtitleBadge');
    const subtitlesLabel = document.getElementById('subtitlesLabel');
    if (!subtitleSelect) return;

    const prevVal = subtitleSelect.value;
    const opts = [
        { value: 'en.*', label: '英语 (en.*)' },
        { value: 'zh.*,zh-Hans,zh-Hant', label: '中文 (zh.*)' },
        { value: 'en.*,zh.*', label: '英语 + 中文' },
        { value: 'all', label: '全部可用字幕' },
        { value: '', label: '不下载字幕' },
    ];
    subtitleSelect.innerHTML = '';
    opts.forEach((o) => {
        const opt = document.createElement('option');
        opt.value = o.value;
        opt.textContent = o.label;
        subtitleSelect.appendChild(opt);
    });

    const mode = getSelectedDownloadMode();
    if (prevVal && opts.some(o => o.value === prevVal)) {
        subtitleSelect.value = prevVal;
    } else {
        subtitleSelect.value = mode === 'subtitles' ? 'en.*' : '';
    }

    if (subtitleBadge) {
        subtitleBadge.className = 'subtitle-badge is-visible';
        subtitleBadge.textContent = '支持整季批量字幕 / EPUB';
    }
    if (subtitlesLabel) {
        subtitlesLabel.style.color = 'var(--accent)';
    }
}

function syncUnifiedFormUI() {
    const isPl = isPlaylistMode();
    let mode = getSelectedDownloadMode();

    // 剧集模式下隐藏“仅封面”，若当前选中则切回“视频 + 音频”
    const thumbModeOpt = document.getElementById('thumbnailModeOption');
    if (thumbModeOpt) {
        thumbModeOpt.style.display = isPl ? 'none' : '';
    }
    if (isPl && mode === 'thumbnail') {
        const mergedRadio = document.getElementById('merged');
        if (mergedRadio) mergedRadio.checked = true;
        mode = 'merged';
    }

    const isVideoMode = mode === 'merged' || mode === 'video';
    const isAudioMode = mode === 'audio';
    const isSubMode = mode === 'subtitles';
    const isThumbMode = mode === 'thumbnail';

    // 清晰度区：视频模式始终显示；音频模式仅单集显示；字幕/封面隐藏
    const qualitySection = document.getElementById('qualitySection');
    if (qualitySection) {
        qualitySection.style.display = (isVideoMode || (isAudioMode && !isPl)) ? '' : 'none';
    }

    // 字幕区：视频模式（可选附带字幕）与仅字幕模式显示；音频/封面隐藏
    const subtitleSection = document.getElementById('subtitleSection');
    if (subtitleSection) {
        subtitleSection.style.display = (isVideoMode || isSubMode) ? '' : 'none';
    }

    // 字幕输出格式区（SRT / EPUB / Markdown / 自动字幕）：仅在“仅字幕”模式下显示，单集与剧集完全一致
    const subtitleFormatBox = document.getElementById('subtitleFormatBox');
    if (subtitleFormatBox) {
        subtitleFormatBox.style.display = isSubMode ? 'flex' : 'none';
    }

    // 更多选项中的上下文开关
    const alsoAudioSwitch = document.getElementById('playlistAlsoAudioSwitch');
    const fastStartSwitch = document.getElementById('fastStartSwitch');
    const thumbnailSwitch = document.getElementById('thumbnailSwitch');
    const metaSwitch = document.getElementById('metaSwitch');

    if (alsoAudioSwitch) alsoAudioSwitch.style.display = (isPl && isVideoMode) ? '' : 'none';
    if (fastStartSwitch) fastStartSwitch.style.display = (!isPl && !isSubMode && !isThumbMode) ? '' : 'none';
    if (thumbnailSwitch) thumbnailSwitch.style.display = (!isPl && !isSubMode && !isThumbMode) ? '' : 'none';
    if (metaSwitch) metaSwitch.style.display = (!isPl && !isSubMode && !isThumbMode) ? '' : 'none';

    // 更新统一主按钮文字和状态
    const mainBtn = document.getElementById('mainDownloadBtn');
    if (mainBtn && !isFetchingInfo) {
        const labelEl = mainBtn.querySelector('.btn-label') || mainBtn;
        const fmts = getSelectedSubtitleFormats();
        const fmtTag = fmts.map(f => f.toUpperCase()).join(' + ');
        const wantsEbook = fmts.includes('epub') || fmts.includes('md');

        if (isPl) {
            const count = _getSelectedPlaylistItems().length;
            const alsoAudio = Boolean(document.getElementById('playlistAlsoAudio')?.checked);
            mainBtn.disabled = count === 0;
            const nTxt = count > 0 ? ` ${count} 集` : '';
            if (isSubMode) {
                if (fmts.length === 0) {
                    mainBtn.disabled = true;
                    labelEl.textContent = '请选择至少一种字幕格式';
                } else {
                    labelEl.textContent = wantsEbook
                        ? `批量下载${nTxt}字幕 → ${fmtTag}`
                        : `批量下载${nTxt}字幕 (SRT)`;
                }
            } else if (isAudioMode) {
                labelEl.textContent = `批量下载${nTxt}（仅音频）`;
            } else if (mode === 'video') {
                labelEl.textContent = alsoAudio
                    ? `批量下载${nTxt}（纯视频 + 音频）`
                    : `批量下载${nTxt}（仅视频）`;
            } else {
                labelEl.textContent = alsoAudio
                    ? `批量下载${nTxt}（视频 + 另存音频）`
                    : `批量下载${nTxt}（视频 + 音频）`;
            }
        } else {
            mainBtn.disabled = false;
            if (isSubMode) {
                if (fmts.length === 0) {
                    mainBtn.disabled = true;
                    labelEl.textContent = '请选择至少一种字幕格式';
                } else {
                    labelEl.textContent = wantsEbook
                        ? `生成字幕电子书 (${fmtTag})`
                        : '下载字幕';
                }
            } else if (isAudioMode) {
                labelEl.textContent = '下载音频';
            } else if (mode === 'video') {
                labelEl.textContent = '下载纯视频';
            } else if (isThumbMode) {
                labelEl.textContent = '下载封面';
            } else {
                labelEl.textContent = '下载';
            }
        }
        mainBtn.dataset.origLabel = labelEl.textContent;
    }
}

(function bindUnifiedFormEvents() {
    const bind = () => {
        ['subFmtSrt', 'subFmtEpub', 'subFmtMd', 'playlistAlsoAudio'].forEach((id) => {
            const el = document.getElementById(id);
            if (el) el.addEventListener('change', syncUnifiedFormUI);
        });
        syncUnifiedFormUI();
    };
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', bind);
    } else {
        bind();
    }
})();

function hidePlaylistPanel() {
    const sec = document.getElementById('playlistEbookSection');
    const chipsEl = document.getElementById('playlistSeasonChips');
    const listEl = document.getElementById('playlistEpisodeList');
    const countEl = document.getElementById('playlistSelectedCount');
    if (sec) sec.style.display = 'none';
    if (chipsEl) chipsEl.innerHTML = '';
    if (listEl) listEl.innerHTML = '';
    if (countEl) countEl.textContent = '已选 0 集';
    syncUnifiedFormUI();
}

function renderPlaylistPanel(data) {
    const sec = document.getElementById('playlistEbookSection');
    const chipsEl = document.getElementById('playlistSeasonChips');
    const listEl = document.getElementById('playlistEpisodeList');
    if (!sec || !chipsEl || !listEl) return;

    const entries = data.entries || [];
    const seasons = data.seasons || [];

    // 更新标题卡片里的额外说明
    const extraNote = document.getElementById('videoExtraNote');
    if (extraNote) {
        extraNote.textContent = `检测到剧集/播放列表，共 ${entries.length} 集，勾选分集后可在下方统一选择视频、音频或字幕/电子书`;
        extraNote.style.display = 'block';
    }
    const durationBadge = document.getElementById('durationBadge');
    if (durationBadge) {
        durationBadge.textContent = `${entries.length} 集`;
        durationBadge.style.display = '';
    }

    // 渲染快捷筛选按钮
    chipsEl.innerHTML = '';
    const addChip = (label, handler) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'playlist-chip';
        btn.textContent = label;
        btn.addEventListener('click', handler);
        chipsEl.appendChild(btn);
    };
    addChip('全选', () => selectPlaylistSeason('all'));
    seasons.forEach((s) => {
        addChip(`仅 Series ${s}`, () => selectPlaylistSeason(s));
    });
    addChip('全不选', () => selectPlaylistSeason('none'));

    // 渲染剧集勾选列表
    listEl.innerHTML = '';
    entries.forEach((ep, idx) => {
        const label = document.createElement('label');
        label.className = 'playlist-ep-item';
        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.className = 'playlist-ep-cb';
        cb.checked = true;
        cb.dataset.index = String(idx);
        if (ep.season != null) cb.dataset.season = String(ep.season);
        cb.addEventListener('change', updatePlaylistSelectedCount);

        const tag = document.createElement('span');
        tag.className = 'playlist-ep-tag';
        if (ep.season != null && ep.episode != null) {
            tag.textContent = `S${String(ep.season).padStart(2, '0')}E${String(ep.episode).padStart(2, '0')}`;
        } else {
            tag.textContent = `#${String(ep.index || idx + 1).padStart(2, '0')}`;
        }

        const titleSpan = document.createElement('span');
        titleSpan.className = 'playlist-ep-title';
        titleSpan.textContent = ep.title || ep.raw_title || `Episode ${idx + 1}`;
        titleSpan.title = ep.raw_title || ep.title || '';

        label.appendChild(cb);
        label.appendChild(tag);
        label.appendChild(titleSpan);
        listEl.appendChild(label);
    });

    populatePlaylistQualityChips();
    populatePlaylistSubtitleOptions();
    sec.style.display = 'block';
    updatePlaylistSelectedCount();
}

function selectPlaylistSeason(mode) {
    const cbs = document.querySelectorAll('#playlistEpisodeList .playlist-ep-cb');
    cbs.forEach((cb) => {
        if (mode === 'all') {
            cb.checked = true;
        } else if (mode === 'none') {
            cb.checked = false;
        } else {
            cb.checked = String(cb.dataset.season) === String(mode);
        }
    });
    updatePlaylistSelectedCount();
}

function updatePlaylistSelectedCount() {
    const cbs = document.querySelectorAll('#playlistEpisodeList .playlist-ep-cb');
    let checked = 0;
    cbs.forEach((cb) => { if (cb.checked) checked++; });
    const countEl = document.getElementById('playlistSelectedCount');
    if (countEl) {
        countEl.textContent = `已选 ${checked} / ${cbs.length} 集`;
    }
    syncUnifiedFormUI();
}

function _getSelectedPlaylistItems() {
    if (!currentVideoInfo || !currentVideoInfo.is_playlist) return [];
    const entries = currentVideoInfo.entries || [];
    const cbs = document.querySelectorAll('#playlistEpisodeList .playlist-ep-cb');
    const selectedItems = [];
    cbs.forEach((cb) => {
        if (cb.checked) {
            const idx = parseInt(cb.dataset.index, 10);
            if (!isNaN(idx) && entries[idx]) {
                selectedItems.push(entries[idx]);
            }
        }
    });
    return selectedItems;
}

async function startSingleVideoEbookDownload(videoUrl, subFormats) {
    const subLangVal = (document.getElementById('subtitles')?.value || 'en.*').trim() || 'en.*';
    const autoSubs = Boolean(document.getElementById('playlistAutoSubs')?.checked);
    const title = (currentVideoInfo?.title || 'Subtitles eBook').trim();
    const uploader = (currentVideoInfo?.uploader || currentVideoInfo?.channel || 'Universal Media Downloader').trim();

    const btn = document.getElementById('mainDownloadBtn');
    if (btn) btn.disabled = true;

    try {
        const resp = await fetch('/api/playlist_ebook', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                url: videoUrl,
                title: title,
                uploader: uploader,
                thumbnail: currentVideoInfo?.thumbnail || null,
                items: [{
                    index: 1,
                    id: currentVideoInfo?.id || 'ep1',
                    title: title,
                    url: videoUrl,
                }],
                sub_langs: subLangVal,
                ebook_formats: subFormats,
                auto_subtitles: autoSubs,
            }),
        });
        const data = await resp.json();
        if (!resp.ok || data.error) {
            window.showToast(data.error || '创建字幕电子书任务失败', 'error');
            return;
        }
        window.showToast(`已加入队列：${title}（${subFormats.join('+').toUpperCase()}）`, 'success');
        addLog(`已创建单集字幕电子书任务: ${title} (${subFormats.join('+')})`);
        if (window.refreshQueue) window.refreshQueue();
    } catch (e) {
        window.showToast('提交任务异常: ' + (e.message || e), 'error');
    } finally {
        syncUnifiedFormUI();
    }
}

async function startPlaylistDownload() {
    const modeRaw = getSelectedDownloadMode();
    if (modeRaw === 'subtitles') {
        return startPlaylistEbookDownload();
    }

    if (!isPlaylistMode()) {
        window.showToast('请先粘贴剧集或播放列表链接', 'warning');
        return;
    }
    const selectedItems = _getSelectedPlaylistItems();
    if (selectedItems.length === 0) {
        window.showToast('请至少选择 1 集', 'warning');
        return;
    }

    let mode = 'merged';
    if (modeRaw === 'video') mode = 'video_only';
    else if (modeRaw === 'audio') mode = 'audio_only';

    const qualityEl = document.querySelector('#qualitySection input[name="quality"]:checked');
    const quality = mapQualityForBackend(qualityEl ? qualityEl.value : 'best');
    const alsoAudio = mode !== 'audio_only' && Boolean(document.getElementById('playlistAlsoAudio')?.checked);
    const subLangVal = mode !== 'audio_only' ? (document.getElementById('subtitles')?.value || '').trim() : '';

    const btn = document.getElementById('mainDownloadBtn');
    if (btn) btn.disabled = true;

    try {
        const resp = await fetch('/api/playlist_download', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                url: currentVideoInfo.webpage_url || document.getElementById('videoUrl')?.value?.trim() || '',
                title: currentVideoInfo.title || 'Playlist',
                uploader: currentVideoInfo.uploader || '',
                thumbnail: currentVideoInfo.thumbnail || null,
                items: selectedItems,
                mode: mode,
                quality: quality,
                also_audio: alsoAudio,
                sub_langs: subLangVal,
            }),
        });
        const data = await resp.json();
        if (!resp.ok || data.error) {
            window.showToast(data.error || '创建批量下载任务失败', 'error');
            return;
        }
        const modeText = mode === 'audio_only'
            ? '仅音频'
            : (mode === 'video_only' ? (alsoAudio ? '仅视频 + 独立音频' : '仅视频') : (alsoAudio ? '视频 + 另存纯音频' : '视频 + 音频'));
        window.showToast(`已将 ${data.count} 个任务加入队列：${currentVideoInfo.title}（${modeText}）`, 'success');
        addLog(`已创建剧集批量下载任务: ${currentVideoInfo.title} (${selectedItems.length} 集, ${modeText}, 共 ${data.count} 个队列任务)`);
        if (window.refreshQueue) {
            window.refreshQueue();
        }
    } catch (e) {
        window.showToast('提交批量下载任务异常: ' + (e.message || e), 'error');
    } finally {
        syncUnifiedFormUI();
    }
}

async function startPlaylistEbookDownload() {
    if (!isPlaylistMode()) {
        window.showToast('请先粘贴剧集或播放列表链接', 'warning');
        return;
    }
    const selectedItems = _getSelectedPlaylistItems();
    if (selectedItems.length === 0) {
        window.showToast('请至少选择 1 集', 'warning');
        return;
    }

    const subLangVal = (document.getElementById('subtitles')?.value || 'en.*').trim() || 'en.*';
    const ebookFormats = getSelectedSubtitleFormats();
    if (ebookFormats.length === 0) {
        window.showToast('请至少选择一种输出格式（SRT、EPUB 或 Markdown）', 'warning');
        return;
    }
    const autoSubs = Boolean(document.getElementById('playlistAutoSubs')?.checked);

    const btn = document.getElementById('mainDownloadBtn');
    if (btn) btn.disabled = true;

    try {
        const resp = await fetch('/api/playlist_ebook', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                url: currentVideoInfo.webpage_url || document.getElementById('videoUrl')?.value?.trim() || '',
                title: currentVideoInfo.title || 'Subtitles eBook',
                uploader: currentVideoInfo.uploader || 'BBC iPlayer',
                thumbnail: currentVideoInfo.thumbnail || null,
                items: selectedItems,
                sub_langs: subLangVal,
                ebook_formats: ebookFormats,
                auto_subtitles: autoSubs,
            }),
        });
        const data = await resp.json();
        if (!resp.ok || data.error) {
            window.showToast(data.error || '创建字幕任务失败', 'error');
            return;
        }
        window.showToast(`已加入队列：${currentVideoInfo.title}（${selectedItems.length} 集 → ${ebookFormats.join('+').toUpperCase()}）`, 'success');
        addLog(`已创建剧集字幕/电子书任务: ${currentVideoInfo.title} (${selectedItems.length} 集, ${ebookFormats.join('+')})`);
        if (window.refreshQueue) {
            window.refreshQueue();
        }
    } catch (e) {
        window.showToast('提交任务异常: ' + (e.message || e), 'error');
    } finally {
        syncUnifiedFormUI();
    }
}


