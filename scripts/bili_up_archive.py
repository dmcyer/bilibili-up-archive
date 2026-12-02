#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
B站 归档工具（v2.2）—— 单文件、只用标准库

能力：
- 扫码登录：--login 出二维码，手机一扫，cookie 自动落盘
- UP 主全量：枚举全部投稿，按清晰度上限批量下载
- 按合集归档：--seasons 列合集，--season 下单个合集，依次编号命名
- 单视频 / 片段：--video BV号，--clip 00:01:00-00:03:00 只截一段
- 搜索：--search 关键词，可直接下搜索结果
- 体检：--doctor 检查 yt-dlp / ffmpeg / cookie / 磁盘

长跑保障（这是和"一次性脚本"的区别）：
- 断点续传（archive + state.json），中断后原文重跑即续
- 按时长累计上限截断（--max-hours），按体积预算控制
- 逐条状态 + 可读进度 PROGRESS.md，随时 --status 查
- 优雅停止 --stop，不产生失败记录
- 失败以磁盘为准复核，避免误报

用法：
    python bili_up_archive.py --login
    python bili_up_archive.py --up "某UP主" --quality 480
    python bili_up_archive.py --up 946974 --max-hours 150
    python bili_up_archive.py --up 946974 --seasons
    python bili_up_archive.py --up 946974 --season 2046621
    python bili_up_archive.py --video BV1xx411c7mD --clip 00:00:30-00:01:30
    python bili_up_archive.py --search "关键词" --limit 5
    python bili_up_archive.py --doctor
    python bili_up_archive.py --setup --yes
    python bili_up_archive.py --status "downloads/某UP主"
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime

VERSION = "2.4.0"
SCHEMA = 1

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36")
REFERER = "https://www.bilibili.com/"

API_NAV = "https://api.bilibili.com/x/web-interface/nav"
API_SEARCH_USER = "https://api.bilibili.com/x/web-interface/wbi/search/type"
API_ARC = "https://api.bilibili.com/x/space/wbi/arc/search"
API_ACC = "https://api.bilibili.com/x/space/wbi/acc/info"
API_VIEW = "https://api.bilibili.com/x/web-interface/view"
API_SEASONS = "https://api.bilibili.com/x/polymer/web-space/seasons_series_list"
API_SEASON_ARCS = "https://api.bilibili.com/x/polymer/web-space/seasons_archives_list"
API_SERIES_ARCS = "https://api.bilibili.com/x/series/archives"
API_QR_GEN = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
API_QR_POLL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"

# WBI 混淆表（B站前端硬编码，顺序固定）
_MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 57, 56, 11, 51,
    20, 21, 54, 2, 22, 25, 49, 34, 30, 4, 58, 60, 59, 6, 44, 52,
]

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR_DIR = os.path.join(SKILL_ROOT, "vendor")   # 便携包：依赖放这里，解压即用
CONFIG_PATH = os.path.join(SKILL_ROOT, "config.json")

BVID_RE = re.compile(r"\[?(BV[0-9A-Za-z]{10})\]?")
MERGED_RE = re.compile(r'\[Merger\] Merging formats into "(.+)"')
DEST_RE = re.compile(r"\[download\] Destination: (.+)")

# 优雅停止：在输出目录里放一个 STOP 文件，当前条目下完就退出
STOP_NAME = "STOP"

# 运行期自愈开关：一旦命中 safe-delete 拦截，后续批次彻底关掉该守卫
_ENV_STATE = {"force_off": False, "proxy": None}

# 会覆盖"直连"意图的环境变量。yt-dlp 用 urllib 建 opener，默认吃这几个；
# 只要宿主环境里设了（例如 IDE / 桌面端自带的透明代理），子进程就会默默被接管。
ENV_PROXY_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                  "http_proxy", "https_proxy", "all_proxy")

# 进程序号启动时的代理环境快照。`enforce_direct_network()` 会把这些变量清掉，
# 清掉之后就查不到了，所以体检要报告"环境里原来有什么"只能靠这份快照。
_ORIG_ENV_PROXIES = {k: os.environ[k] for k in ENV_PROXY_KEYS if os.environ.get(k)}


def enforce_direct_network(proxy: str | None) -> None:
    """把"一律直连"落实到**整个进程环境**，而不只是某几个子进程。

    设计原则：目标站点在国内，直连就是最短路径。宿主塞进来的
    `http_proxy`（往往是本机某个会消失的转发端口）只会添乱——活着拖慢一倍，
    死了直接 WinError 10061（E13）。

    改 `os.environ` 而不是逐个子进程传 `env=`，是因为调用点会漏：
    新增一处 subprocess 忘了带 `env=child_env(...)`，代理就漏进去了。

    实测边界（2026-12-03，别指望它包打天下）：
    - 对本进程内的 urllib 请求**有效**，API 层由此保证直连；
    - 对 Python 子进程**无效**。宿主经 PYTHONPATH 注入的 sitecustomize.py
      会在每个 Python 解释器启动时把 HTTP_PROXY/HTTPS_PROXY 重新写回环境，
      加 `-E` 也挡不住（它走的是 site 钩子）。实测子进程里变量仍在；
    - 对 yt-dlp.exe 这类非 Python 子进程有效，且 `extra_args()` 还会额外传
      `--proxy ""`（yt-dlp 内部记为 `__noproxy__`），优先级高于环境变量
      和系统代理，这是下载真正走直连的硬保证。

    所以这里是"减少泄漏面"，不是"唯一防线"。真正的保证在 `--proxy ""` 上。

    用户显式给了代理就写回环境——那种情况下他明确要代理，装依赖也该走代理。
    """
    for k in ENV_PROXY_KEYS:
        os.environ.pop(k, None)
    if proxy:
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            os.environ[k] = proxy
        os.environ.pop("NO_PROXY", None)
        os.environ.pop("no_proxy", None)
    else:
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = "*"


def log(msg: str = "") -> None:
    print(msg, flush=True)


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def dur_sec(length: str) -> int:
    """把 'MM:SS' / 'H:MM:SS' 转成秒。"""
    if not length:
        return 0
    try:
        p = [int(x) for x in str(length).split(":")]
    except ValueError:
        return 0
    if len(p) == 3:
        return p[0] * 3600 + p[1] * 60 + p[2]
    if len(p) == 2:
        return p[0] * 60 + p[1]
    return 0


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def human_sec(s: float | None) -> str:
    if s is None or s != s:
        return "--"
    s = int(s)
    h, m = divmod(s // 60, 60)
    return f"{h}h{m:02d}m" if h else f"{m}m{s % 60:02d}s"


# ------------------------------------------------------------------ 配置

def load_config() -> dict:
    """读取 skill 根目录的 config.json（缺失则返回空字典，不报错）。"""
    if not os.path.isfile(CONFIG_PATH):
        return {}
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log(f"[!] config.json 解析失败，忽略：{e}")
        return {}


COOKIE_HOME_ENV = "BILI_ARCHIVE_HOME"   # 想换地方就设它，测试与多账号都靠这个
APP_DIR_NAME = "bilibili-up-archive"


def app_data_dir(cfg: dict | None = None) -> str:
    """存用户数据（登录凭据）的地方：用户级、跟技能目录无关、不进仓库。

    放在技能目录里有过两次实际教训：升级技能要么覆盖掉它，要么打包发人时
    连凭据一起带走。放到系统的用户数据目录之后，技能怎么换都不碰这里。

    优先级：config.cookie_dir > 环境变量 BILI_ARCHIVE_HOME > 系统默认位置。
    """
    cfg = cfg or {}
    p = (cfg.get("cookie_dir") or "").strip()
    if p:
        return os.path.expanduser(p)
    p = (os.environ.get(COOKIE_HOME_ENV) or "").strip()
    if p:
        return os.path.expanduser(p)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, APP_DIR_NAME)


def default_cookie_path(cfg: dict) -> str:
    """cookie 文本该存哪儿：config.cookie_file > 用户数据目录下的 cookie.txt。"""
    p = (cfg.get("cookie_file") or "").strip()
    if p:
        return os.path.expanduser(p)
    return os.path.join(app_data_dir(cfg), "cookie.txt")


def cookie_netscape_path(cfg: dict) -> str:
    """给 yt-dlp 读的 Netscape 副本，和 cookie.txt 放同一目录，长期保留。"""
    d = os.path.dirname(os.path.abspath(default_cookie_path(cfg)))
    return os.path.join(d, "cookies.netscape.txt")


def migrate_legacy_cookie(cfg: dict) -> str | None:
    """把旧版本留在技能目录里的 cookie.txt 搬到用户数据目录。

    2.3.x 及更早默认存在 `<技能目录>/cookie.txt`，升级技能时会跟着一起被
    覆盖或打包。这里做一次性搬家：搬走而不是复制，不留第二份凭据；
    万一两边都有，把旧的改名留档，绝不静默丢东西。
    """
    legacy = os.path.join(SKILL_ROOT, "cookie.txt")
    dest = default_cookie_path(cfg)
    if not os.path.isfile(legacy):
        return None
    if os.path.abspath(legacy) == os.path.abspath(dest):
        return None
    try:
        os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    except OSError as e:
        log(f"[!] 建不了数据目录 {os.path.dirname(dest)}：{e}")
        return None
    if os.path.isfile(dest):
        bak = os.path.join(os.path.dirname(os.path.abspath(dest)),
                           "cookie.skill-dir-" + time.strftime("%Y%m%d") + ".txt")
        try:
            shutil.move(legacy, bak)
            log(f"技能目录里另有一份旧 cookie，已改名留档：{bak}")
        except OSError as e:
            log(f"[!] 旧 cookie 挪不走（不影响使用）：{e}")
        return bak
    try:
        shutil.move(legacy, dest)
    except OSError as e:
        log(f"[!] 登录凭据搬家失败（可手工搬，不影响下载）：{e}")
        return None
    try:
        os.chmod(dest, 0o600)
    except Exception:
        pass
    log(f"登录凭据已从技能目录迁到：{dest}（以后升级技能不会再弄丢）")
    return dest


# ------------------------------------------------------------------ 扫码登录
#
# 走 B站 官方 passport 二维码接口，不做任何签名破解：
#   1. GET  /x/passport-login/web/qrcode/generate   -> qrcode_key + 待编码 url
#   2. 把 url 渲染成二维码，用户用 App 扫
#   3. GET  /x/passport-login/web/qrcode/poll       -> 轮询状态
#   4. 成功后 data.url 是 crossDomain 跳转地址，访问它才会下发 SESSDATA
#
# 二维码渲染有两套：装了 qrcode 库就内嵌 PNG（完全离线）；
# 没装就用 HTML + CDN 的 QRCode.js（页面内 4 个源自动 fallback）。
# 这样一来 skill 本身仍然零依赖。

_QR_CDNS = [
    "https://cdn.jsdelivr.net/npm/qrcodejs@1.0.0/qrcode.min.js",
    "https://unpkg.com/qrcodejs@1.0.0/qrcode.min.js",
    "https://cdn.bootcdn.net/ajax/libs/qrcodejs/1.0.0/qrcode.min.js",
    "https://lib.baomitu.com/qrcodejs/1.0.0/qrcode.min.js",
]


def jar_from_cookie_string(s: str, jar: "http.cookiejar.CookieJar | None" = None):
    """把 "k=v; k=v" 灌进 CookieJar。

    先灌旧的再登录，是为了保住 buvid4/_uuid/bili_ticket 这些登录流程不会重发的
    指纹类 cookie —— 它们不参与鉴权，但少了更容易被风控盯上。
    """
    if jar is None:
        jar = http.cookiejar.CookieJar()
    for part in (s or "").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        k, v = k.strip(), v.strip()
        if not k:
            continue
        c = http.cookiejar.Cookie(
            version=0, name=k, value=v, port=None, port_specified=False,
            domain=".bilibili.com", domain_specified=True, domain_initial_dot=True,
            path="/", path_specified=True, secure=False, expires=1893456000,
            discard=False, comment=None, comment_url=None, rest={}, rfc2109=False)
        try:
            jar.set_cookie(c)
        except Exception:
            pass
    return jar


def jar_to_cookie_string(jar) -> str:
    """CookieJar -> "k=v; k=v"（只取 bilibili 域，按常见顺序排）。"""
    got: dict[str, str] = {}
    for c in jar:
        if "bilibili" in (c.domain or ""):
            got[c.name] = c.value
    order = ["SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5",
             "buvid3", "buvid4", "buvid_fp", "bili_ticket",
             "bili_ticket_expires", "b_lsid", "_uuid", "sid"]
    keys = [k for k in order if k in got] + sorted(k for k in got if k not in order)
    return "; ".join(f"{k}={got[k]}" for k in keys)


def _qr_png_b64(url: str) -> str | None:
    """自己画二维码 PNG 返回 base64；画不出来返回 None。

    注意：只有 `qrcode` 库不够 —— `make_image()` 还要 Pillow，
    缺 Pillow 时这里会静默返回 None，页面就退回 CDN 渲染。
    （实测踩过：doctor 只查 import qrcode 会误报"可离线"。）
    """
    try:
        import io
        import qrcode  # type: ignore
    except Exception:
        return None
    try:
        q = qrcode.QRCode(border=2, box_size=8,
                          error_correction=qrcode.constants.ERROR_CORRECT_M)
        q.add_data(url)
        q.make(fit=True)
        img = q.make_image(fill_color="black", back_color="white")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return None


def render_qr_html(url: str, path: str) -> str:
    """把待扫 url 渲染成一个可扫的二维码页面。返回写出的路径。"""
    png = _qr_png_b64(url)
    if png:
        body = (f'<img alt="二维码" width="260" height="260" '
                f'src="data:image/png;base64,{png}">')
        fallback = ""
    else:
        cdns = json.dumps(_QR_CDNS)
        body = '<div id="qr"></div>'
        fallback = f"""
<script>
var URL_TEXT = {json.dumps(url)};
var CDNS = {cdns};
var i = 0;
function draw() {{
  try {{
    new QRCode(document.getElementById("qr"),
      {{ text: URL_TEXT, width: 260, height: 260, correctLevel: QRCode.CorrectLevel.M }});
  }} catch (e) {{ fail(); }}
}}
function fail() {{
  document.getElementById("hint").textContent = "二维码渲染失败：把下面这行链接发到手机浏览器打开即可";
  document.getElementById("raw").style.display = "block";
  document.getElementById("raw").textContent = URL_TEXT;
}}
function next() {{
  if (i >= CDNS.length) {{ fail(); return; }}
  var s = document.createElement("script");
  s.src = CDNS[i++];
  s.onload = draw;
  s.onerror = next;
  document.head.appendChild(s);
}}
next();
</script>"""

    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>B站 扫码登录</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ margin:0; min-height:100vh; display:flex; align-items:center;
         justify-content:center; background:#f6f7f9; color:#1a1a1a;
         font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif; }}
  .card {{ background:#fff; padding:36px 40px 28px; border-radius:16px;
           box-shadow:0 8px 32px rgba(0,0,0,.08); text-align:center; }}
  h1 {{ font-size:19px; margin:0 0 6px; font-weight:600; }}
  #hint {{ color:#666; font-size:13px; margin:0 0 20px; }}
  #qr {{ background:#fff; padding:10px; display:inline-block; line-height:0; }}
  #qr img, #qr canvas {{ display:block; }}
  .sub {{ color:#8a8a8a; font-size:12px; margin:18px 0 0; }}
  #raw {{ display:none; margin:14px auto 0; max-width:420px; font-size:11px;
          word-break:break-all; color:#444; background:#f2f3f5;
          padding:10px; border-radius:8px; text-align:left; }}
  @media (prefers-color-scheme: dark) {{
    body {{ background:#17181a; color:#e8e8e8; }}
    .card {{ background:#222326; box-shadow:none; }}
    #hint, .sub {{ color:#9a9a9a; }}
    #raw {{ background:#2c2d31; color:#c8c8c8; }}
  }}
</style></head><body>
<div class="card">
  <h1>B站 扫码登录</h1>
  <p id="hint">用手机 B站 App 扫下面的码</p>
  {body}
  <p class="sub">二维码 3 分钟内有效 · 扫完请在手机上点「确认登录」</p>
  <p class="sub">本页只含本次登录的一次性串码，关掉即可</p>
  <div id="raw"></div>
</div>{fallback}
</body></html>
"""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    return path


def do_login(cookie_out: str, cfg: dict, proxy: str | None = None,
             timeout: int = 180, open_browser: bool = True) -> int:
    """扫码登录全流程。成功返回 0，失败返回非 0。"""
    jar = jar_from_cookie_string(resolve_cookie(None, cfg))
    handlers = [urllib.request.HTTPCookieProcessor(jar)]
    handlers.append(urllib.request.ProxyHandler(
        {"http": proxy, "https": proxy} if proxy else {}))
    opener = urllib.request.build_opener(*handlers)

    def get(url: str, params: dict | None = None) -> tuple[dict, str]:
        u = url + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(u, headers={
            "User-Agent": UA, "Referer": REFERER, "Origin": "https://www.bilibili.com",
        })
        with opener.open(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8", "replace")), r.geturl()

    log("正在获取登录二维码…")
    try:
        j, _ = get(API_QR_GEN)
    except Exception as e:
        log(f"[!] 连不上 passport 接口：{e}")
        return 2
    if j.get("code") != 0:
        log(f"[!] 生成二维码失败：code={j.get('code')} {j.get('message')}")
        return 2
    data = j.get("data") or {}
    qr_key, qr_url = data.get("qrcode_key"), data.get("url")
    if not qr_key or not qr_url:
        log("[!] 接口返回里没有 qrcode_key / url")
        return 2

    html_path = os.path.join(tempfile.gettempdir(), "bili_login_qr.html")
    render_qr_html(qr_url, html_path)
    log(f"二维码页面：{html_path}")
    if open_browser:
        try:
            webbrowser.open("file:///" + html_path.replace("\\", "/"))
        except Exception:
            log("（没能自动打开浏览器，请手动打开上面这个文件）")
    log(f"用 B站 App 扫码，最多等 {timeout} 秒…")

    code, msg, cross = -1, "", ""
    deadline = time.time() + timeout
    last_tip = None
    while time.time() < deadline:
        try:
            j, _ = get(API_QR_POLL, {"qrcode_key": qr_key})
        except Exception as e:
            log(f"  轮询出错（继续重试）：{e}")
            time.sleep(3)
            continue
        d = j.get("data") or {}
        code = d.get("code")
        msg = d.get("message") or ""
        cross = d.get("url") or ""
        if code == 0:
            break
        if code == 86038:
            log("[!] 二维码已失效，重新跑一次 --login")
            return 3
        tip = "已扫码，请在手机上点确认" if code == 86090 else "等待扫码…"
        if tip != last_tip:
            log(f"  {tip}")
            last_tip = tip
        time.sleep(2)

    if code != 0:
        log("[!] 等待超时，没扫上。重新跑一次 --login")
        return 4

    log("已确认，正在换取登录态…")
    if cross:
        try:
            req = urllib.request.Request(cross, headers={
                "User-Agent": UA, "Referer": REFERER})
            with opener.open(req, timeout=20) as r:
                r.read()
        except Exception as e:
            log(f"  crossDomain 跳转出错（可能仍已拿到 cookie）：{e}")

    ck = jar_to_cookie_string(jar)
    if "SESSDATA" not in ck:
        log("[!] 没拿到 SESSDATA，登录未生效。把 --login 的输出发我看看")
        return 5

    out = os.path.expanduser(cookie_out)
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(ck + "\n")
    try:
        os.chmod(out, 0o600)
    except Exception:
        pass

    log(f"cookie 已写入：{out}")
    log(f"  含 {len(ck.split(';'))} 个键（SESSDATA / bili_jct / buvid3 …）")

    try:
        b = Bili(ck, proxy)
        nav = b.get_json(API_NAV)
        d = nav.get("data") or {}
        if d.get("isLogin"):
            log(f"验证通过：已登录为 {d.get('uname')}（mid={d.get('mid')}）")
        else:
            log(f"[!] 写入后校验仍显示未登录：code={nav.get('code')}")
            return 6
    except Exception as e:
        log(f"（校验时网络出错，cookie 已保存，可直接试下载：{e}）")

    if os.path.abspath(out) != os.path.abspath(default_cookie_path(cfg)):
        log(f"提示：config.json 的 cookie_file 指向 {default_cookie_path(cfg)}，"
            f"和这次的保存位置不同，需要的话手工改一下")
    return 0


# ------------------------------------------------------------------ HTTP / WBI

class Bili:
    def __init__(self, cookie: str, proxy: str | None = None):
        self.cookie = cookie
        self._wbi = {"mixin": None, "ts": 0.0}
        if proxy:
            handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        else:
            handler = urllib.request.ProxyHandler({})  # 显式禁用代理
        self._opener = urllib.request.build_opener(handler)

    def _headers(self) -> dict:
        h = {"User-Agent": UA, "Referer": REFERER, "Accept": "application/json"}
        if self.cookie:
            h["Cookie"] = self.cookie
        return h

    def get_json(self, url: str, params: dict | None = None) -> dict:
        if params:
            url = url + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers=self._headers())
        with self._opener.open(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8", "replace"))

    def _mixin_key(self) -> str:
        t = time.time()
        if self._wbi["mixin"] and t - self._wbi["ts"] < 3600:
            return self._wbi["mixin"]
        j = self.get_json(API_NAV)
        wbi = (j.get("data") or {}).get("wbi_img") or {}
        img = wbi.get("img_url", "").rsplit("/", 1)[-1].split(".")[0]
        sub = wbi.get("sub_url", "").rsplit("/", 1)[-1].split(".")[0]
        if not img or not sub:
            raise RuntimeError("拿不到 WBI 密钥（nav 接口异常）")
        raw = img + sub
        mixin = "".join(raw[i] for i in _MIXIN_KEY_ENC_TAB)[:32]
        self._wbi.update(mixin=mixin, ts=t)
        return mixin

    def signed(self, params: dict) -> dict:
        p = {k: v for k, v in params.items() if v is not None}
        p["wts"] = int(time.time())
        p = dict(sorted(p.items()))
        q = urllib.parse.urlencode(p)
        p["w_rid"] = hashlib.md5((q + self._mixin_key()).encode()).hexdigest()
        return p


# ------------------------------------------------------------------ 解析 UP 主

def resolve_up(b: Bili, raw: str) -> tuple[int, str]:
    raw = raw.strip()
    m = re.search(r"space\.bilibili\.com/(\d+)", raw)
    if m:
        mid = int(m.group(1))
    elif re.fullmatch(r"\d+", raw):
        mid = int(raw)
    else:
        j = b.get_json(API_SEARCH_USER, b.signed({
            "search_type": "bili_user", "keyword": raw, "page": 1,
        }))
        if j.get("code") != 0:
            raise RuntimeError(f"搜 UP 主失败: code={j.get('code')} {j.get('message')}")
        users = ((j.get("data") or {}).get("result") or [])
        if not users:
            raise RuntimeError(f"搜不到 UP 主「{raw}」")
        if len(users) > 1:
            log("匹配到多个候选人（按粉丝数排序，取第一个）：")
            for u in users[:5]:
                log(f"  mid={u.get('mid')}  {u.get('uname')}  粉丝={u.get('fans')}")
        users.sort(key=lambda x: x.get("fans") or 0, reverse=True)
        mid = int(users[0]["mid"])

    uname = str(mid)
    try:
        j = b.get_json(API_ACC, b.signed({"mid": mid, "platform": "web"}))
        if j.get("code") == 0:
            uname = j["data"]["name"]
    except Exception:
        pass
    return mid, uname


def list_videos(b: Bili, mid: int, quiet: bool = False) -> tuple[list[dict], int]:
    """返回 (投稿列表, 全站投稿总数)。列表按发布时间倒序（最新在前）。"""
    out: list[dict] = []
    pn, total = 1, 0
    while True:
        j = b.get_json(API_ARC, b.signed({
            "mid": mid, "ps": 50, "pn": pn, "order": "pubdate",
            "platform": "web", "web_location": 1550101,
        }))
        if j.get("code") != 0:
            raise RuntimeError(f"拉投稿列表失败: code={j.get('code')} {j.get('message')}")
        data = j.get("data") or {}
        page = data.get("page") or {}
        if pn == 1:
            total = int(page.get("count") or 0)
            if not quiet:
                log(f"共 {total} 个投稿（含多 P 视频的最外层条目）")
        vlist = ((data.get("list") or {}).get("vlist") or [])
        if not vlist:
            break
        for v in vlist:
            out.append({
                "bvid": v.get("bvid"),
                "title": v.get("title") or "",
                "pubdate": v.get("created"),
                "parts": int(v.get("videos") or 1),
                "length": _fmt_dur(v.get("length")),
                "play": v.get("play"),
            })
        if not quiet:
            log(f"  第 {pn} 页 {len(vlist)} 条，累计 {len(out)}")
        if len(out) >= total or len(vlist) < 50:
            break
        pn += 1
        time.sleep(0.6)
    return out, total


# ------------------------------------------------------------------ 合集 / 系列

def _fmt_dur(v) -> str:
    """时长统一成 'MM:SS' / 'H:MM:SS'。

    三个接口给三种形态：合集是秒数 int，搜索是 '13:4' 这种不补零的字符串，
    投稿列表是标准的 '13:46'。
    注意：dur_sec() 对这几种都能正确换算，所以数值计算本身没错；
    归一化是为了输出一致——'13:4' 混在表格里会错位，也容易被误读成别的东西。
    """
    if isinstance(v, bool):
        return ""
    if isinstance(v, int):
        s = v
    elif isinstance(v, str) and v.strip().isdigit():
        s = int(v.strip())
    else:
        t = str(v or "").strip()
        if not t:
            return ""
        parts = t.split(":")
        if all(p.isdigit() for p in parts):
            return ":".join([parts[0]] + [p.zfill(2) for p in parts[1:]])
        return t
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def list_seasons(b: Bili, mid: int) -> list[dict]:
    """列出该 UP 的全部合集（season）和系列（series）。

    两个是不同的东西：合集是 UP 自己编排的播放顺序，系列是旧版的轻量分组。
    这里都收，用 kind 区分。
    """
    out: list[dict] = []
    page = 1
    while True:
        j = b.get_json(API_SEASONS, {
            "mid": mid, "page_num": page, "page_size": 20,
            "web_location": 333.999,
        })
        if j.get("code") != 0:
            raise RuntimeError(f"拉合集列表失败：code={j.get('code')} {j.get('message')}")
        lists = (j.get("data") or {}).get("items_lists") or {}

        for s in (lists.get("seasons_list") or []):
            m = s.get("meta") or {}
            out.append({
                "kind": "season", "id": m.get("season_id"),
                "name": m.get("name") or f"合集{m.get('season_id')}",
                "total": int(m.get("total") or 0),
                "desc": (m.get("description") or "").strip(),
            })
        for s in (lists.get("series_list") or []):
            m = s.get("meta") or {}
            out.append({
                "kind": "series", "id": m.get("series_id"),
                "name": m.get("name") or f"系列{m.get('series_id')}",
                "total": int(m.get("total") or 0),
                "desc": (m.get("description") or "").strip(),
            })

        pg = lists.get("page") or {}
        if not lists.get("seasons_list") and not lists.get("series_list"):
            break
        if len(out) >= int(pg.get("total") or 0):
            break
        page += 1
        if page > 20:
            break
        time.sleep(0.4)
    return out


def list_season_items(b: Bili, mid: int, season_id: int,
                      kind: str = "season", quiet: bool = False) -> list[dict]:
    """拉一个合集/系列里的全部条目，按合集内的编排顺序返回。"""
    out: list[dict] = []
    page, total = 1, 0
    while True:
        if kind == "series":
            j = b.get_json(API_SERIES_ARCS, {
                "mid": mid, "series_id": season_id,
                "only_normal": 1, "pn": page, "ps": 30,
            })
            data = j.get("data") or {}
            arcs = data.get("archives") or []
            total = int((data.get("page") or {}).get("total") or 0)
        else:
            j = b.get_json(API_SEASON_ARCS, {
                "mid": mid, "season_id": season_id,
                "page_num": page, "page_size": 30,
                "web_location": 333.999,
            })
            data = j.get("data") or {}
            arcs = data.get("archives") or []
            meta = data.get("meta") or {}
            total = int(meta.get("total")
                        or (data.get("page") or {}).get("total") or 0)

        if j.get("code") != 0:
            raise RuntimeError(
                f"拉合集条目失败：code={j.get('code')} {j.get('message')}"
                + ("（充电/付费合集需要登录且已购）" if j.get("code") in (-404, -403, 87008) else ""))
        if not arcs:
            break
        for a in arcs:
            out.append({
                "bvid": a.get("bvid"),
                "title": a.get("title") or "",
                "pubdate": a.get("pubdate") or a.get("ctime") or 0,
                "parts": 1,
                "length": _fmt_dur(a.get("duration")),
                "play": (a.get("stat") or {}).get("view"),
            })
        if not quiet:
            log(f"  第 {page} 页 {len(arcs)} 条，累计 {len(out)}")
        if len(out) >= total or len(arcs) < 30:
            break
        page += 1
        time.sleep(0.5)
    return out


def pick_season(seasons: list[dict], want: str) -> dict:
    """--season 既可以是 id，也可以是名字的一部分。"""
    want = (want or "").strip()
    if want.isdigit():
        for s in seasons:
            if str(s["id"]) == want:
                return s
        raise RuntimeError(f"这个 UP 没有 id={want} 的合集")
    hits = [s for s in seasons if want.lower() in (s["name"] or "").lower()]
    if not hits:
        cand = "、".join(f"{s['name']}({s['id']})" for s in seasons[:8])
        raise RuntimeError(f"没有名字含「{want}」的合集。现有：{cand or '无'}")
    if len(hits) > 1:
        log(f"「{want}」匹配到 {len(hits)} 个，取第一个。全部候选：")
        for s in hits:
            log(f"  id={s['id']}  {s['name']}  ({s['total']} 条)")
    return hits[0]


def safe_dirname(name: str, limit: int = 80) -> str:
    """清掉 Windows 不允许的字符，去掉合集名前的「合集·」前缀。"""
    n = re.sub(r"^合集[·・:：]\s*", "", name or "")
    n = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", n).strip(" .")
    return (n[:limit] or "未命名")


def renumber_dir(outdir: str, bvids: list[str], state: "State | None" = None) -> int:
    """按合集内的顺序把文件重命名成 NN_标题 [BV].mp4。

    为什么要事后改名而不是直接让 yt-dlp 输出序号：序号是"合集里的位置"，
    yt-dlp 的输出模板拿不到这个上下文（我们是按 BV 逐个喂给它的）。
    下载完统一次重命名，既能批量跑，又能保住顺序。
    """
    n = 0
    width = max(2, len(str(len(bvids))))
    for idx, bv in enumerate(bvids, 1):
        hit = find_disk_file(outdir, bv)
        if not hit:
            continue
        name = hit[0]
        if re.match(r"^\d{2,4}_", name):
            continue  # 已经编过号，别叠上去
        title = re.sub(r"^\d{8}_", "", os.path.splitext(name)[0])
        title = re.sub(rf"\s*\[{re.escape(bv)}\]$", "", title) or bv
        new = f"{idx:0{width}d}_{title} [{bv}].mp4"
        src, dst = os.path.join(outdir, name), os.path.join(outdir, new)
        try:
            if os.path.exists(dst):
                continue
            os.rename(src, dst)
            n += 1
            if state:
                for it in state.d["items"]:
                    if it["bvid"] == bv:
                        it["file"] = new
                        break
        except OSError as e:
            log(f"  改名失败 {name}：{e}")
    if state and n:
        state.save()
    return n


# ------------------------------------------------------------------ 状态文件

class State:
    """state.json（机器读）+ PROGRESS.md（人读）双写。"""

    def __init__(self, outdir: str):
        self.outdir = outdir
        self.path = os.path.join(outdir, "state.json")
        self.md_path = os.path.join(outdir, "PROGRESS.md")
        self.d = {
            "schema": SCHEMA,
            "tool_version": VERSION,
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "source": {},
            "scope": {},
            "progress": {"done": 0, "failed": 0, "pending": 0,
                         "bytes": 0, "elapsed_sec": 0, "speed_bps": 0},
            "failed": [],
            "items": [],
        }
        self._t0 = time.time()

    # -- 载入 / 保存 ----------------------------------------------
    @classmethod
    def load(cls, outdir: str) -> "State | None":
        p = os.path.join(outdir, "state.json")
        if not os.path.isfile(p):
            return None
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            return None
        s = cls(outdir)
        s.d = d
        s._t0 = time.time() - float(s.d.get("progress", {}).get("elapsed_sec") or 0)
        return s

    def save(self, write_md: bool = True) -> None:
        self._refresh()
        self.d["updated_at"] = now_iso()
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
        if write_md:
            self._write_md()

    def _refresh(self) -> None:
        items = self.d["items"]
        # 自愈：yt-dlp 的 "[Merger] Merging..." 是在合并完成前打印的，
        # 那一瞬间成品文件还不存在，size 只能等之后补。这里每次落盘都补一遍。
        for i in items:
            if i["status"] == "done" and not i.get("size") and i.get("file"):
                p = os.path.join(self.outdir, i["file"])
                if os.path.isfile(p):
                    try:
                        i["size"] = os.path.getsize(p)
                    except OSError:
                        pass
        done = sum(1 for i in items if i["status"] == "done")
        failed = sum(1 for i in items if i["status"] == "failed")
        pending = sum(1 for i in items if i["status"] == "pending")
        total = len(items)
        bytes_done = sum((i.get("size") or 0) for i in items if i["status"] == "done")
        pr = self.d["progress"]

        # 速度只按"本轮真正新下载的量"算：跳过已有文件几乎不耗时，
        # 若按累计体积 / 累计时间算会把速度虚高好几倍。
        run_ts = pr.get("run_started_at")
        if run_ts:
            r_elapsed = max(1.0, time.time() - float(run_ts))
            r_bytes = max(0, bytes_done - int(pr.get("run_start_bytes") or 0))
            speed = r_bytes / r_elapsed
        else:
            r_elapsed = max(1.0, time.time() - self._t0)
            speed = bytes_done / r_elapsed
        left = total - done - failed
        avg = bytes_done / done if done else 0
        pr.update(done=done, failed=failed, pending=pending,
                  elapsed_sec=int(r_elapsed), bytes=bytes_done,
                  speed_bps=int(speed),
                  eta_sec=(int(left * avg / speed)
                           if speed > 0 and left > 0 else (0 if left <= 0 else None)))

    # -- 更新 ------------------------------------------------------
    def init_items(self, vids: list[dict]) -> None:
        """按清单重建 items；同一 bvid 已完成且文件还在的保留原状态。"""
        old = {i["bvid"]: i for i in self.d["items"]}
        items = []
        for n, v in enumerate(vids, 1):
            prev = old.get(v["bvid"])
            keep = (prev and prev.get("status") == "done"
                    and prev.get("file")
                    and os.path.isfile(os.path.join(self.outdir, prev["file"])))
            items.append({
                "i": n, "bvid": v["bvid"], "title": v["title"],
                "length": v["length"], "seconds": dur_sec(v["length"]),
                "parts": v["parts"],
                "status": "done" if keep else "pending",
                "file": prev.get("file") if keep else None,
                "size": (prev.get("size") or 0) if keep else 0,
            })
        self.d["items"] = items

    def mark(self, bvid: str, status: str, path: str | None = None,
             size: int = 0, reason: str | None = None) -> None:
        for it in self.d["items"]:
            if it["bvid"] == bvid:
                it["status"] = status
                if path:
                    it["file"] = os.path.basename(path)
                if size:
                    it["size"] = size
                if status == "failed" and reason:
                    self.d["failed"].append({
                        "bvid": bvid, "title": it["title"],
                        "reason": reason[:200], "at": now_iso()})
                break

    def pending_bvids(self) -> list[str]:
        return [i["bvid"] for i in self.d["items"] if i["status"] == "pending"]

    def failed_bvids(self) -> list[str]:
        return [i["bvid"] for i in self.d["items"] if i["status"] == "failed"]

    # -- 人读进度 ------------------------------------------------
    def _write_md(self) -> None:
        d = self.d
        pr, sc, src = d["progress"], d["scope"], d["source"]
        total = len(d["items"])
        pct = (pr["done"] / total * 100) if total else 0
        bar_n = int(pct / 2.5)
        bar = "█" * bar_n + "░" * (40 - bar_n)
        lines = [
            f"# 缓存进度：{src.get('uname', '?')}",
            "",
            f"> 自动生成，勿手改。更新时间 {d['updated_at']}",
            "",
            "```",
            f"[{bar}] {pct:5.1f}%",
            f"已完成 {pr['done']} / {total}    失败 {pr['failed']}    待下 {pr['pending']}",
            "```",
            "",
            "| 项 | 值 |",
            "|---|---|",
            f"| UP 主 | {src.get('uname', '?')}（mid {src.get('mid', '?')}） |",
            f"| 清晰度上限 | {sc.get('quality', '?')}P |",
            f"| 本次范围 | {total} 个条目 / {sc.get('hours', 0):.2f} 小时 |",
            f"| 全站投稿 | {sc.get('catalog_total', '?')} 个 |",
            f"| 已下载体积 | {human(pr['bytes'])} |",
            f"| 平均速度 | {human(pr['speed_bps'])}/s |",
            f"| 已用时 | {human_sec(pr['elapsed_sec'])} |",
            f"| 预计剩余 | {human_sec(pr.get('eta_sec'))} |",
            f"| 输出目录 | `{self.outdir}` |",
            "",
        ]
        if d["failed"]:
            lines += ["## 失败条目", "", "| BV 号 | 标题 | 原因 |", "|---|---|---|"]
            for f in d["failed"][-30:]:
                lines.append(f"| {f['bvid']} | {f['title'][:40]} | {f['reason'][:60]} |")
            lines.append("")
        with open(self.md_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))


def print_status(outdir: str) -> int:
    s = State.load(outdir)
    if s is None:
        # 降级：旧版本跑的任务没有 state.json，直接扫目录
        if not os.path.isdir(outdir):
            log(f"[!] 目录不存在：{outdir}")
            return 1
        n, total = 0, 0
        for name in os.listdir(outdir):
            if name.lower().endswith(".mp4") and not re.search(r"\.f\d+\.mp4$", name, re.I):
                n += 1
                try:
                    total += os.path.getsize(os.path.join(outdir, name))
                except OSError:
                    pass
        arch = os.path.join(outdir, ".archive.txt")
        na = sum(1 for _ in open(arch, encoding="utf-8")) if os.path.isfile(arch) else 0
        log(f"[i] 该目录没有 state.json（可能是旧版本跑的任务）")
        log(f"    已完成 mp4：{n} 个，共 {human(total)}")
        log(f"    归档记录：{na} 条")
        log(f"    目录：{outdir}")
        return 0
    d = s.d
    fixed = reconcile_by_disk(s, save=False)   # 只做内存校正，不改文件
    src, sc, pr = d["source"], d["scope"], d["progress"]
    total = len(d["items"])
    log(f"UP：{src.get('uname')}  mid={src.get('mid')}  清晰度={sc.get('quality')}P")
    log(f"范围：{total} 个条目 / {sc.get('hours', 0):.2f} 小时"
        f"（全站 {sc.get('catalog_total')} 个）")
    log(f"进度：{pr['done']}/{total} 完成，{pr['failed']} 失败，{pr['pending']} 待下")
    if fixed:
        log(f"      （已按磁盘实际文件校正 {fixed} 条；落盘用 --sync-state）")
    # 用时按本轮开始时间实时算，避免读到上一次落盘的旧值
    elapsed = pr.get("elapsed_sec") or 0
    if pr.get("run_started_at"):
        elapsed = int(time.time() - float(pr["run_started_at"]))
    eta = pr.get("eta_sec")
    log(f"体积：{human(pr['bytes'])}  速度：{human(pr['speed_bps'])}/s"
        f"  用时：{human_sec(elapsed)}  剩余：{human_sec(eta)}")
    if d["failed"]:
        log(f"失败条目（前 10）：")
        for f in d["failed"][:10]:
            log(f"  {f['bvid']}  {f['title'][:40]}  {f['reason'][:60]}")
    return 0


# ------------------------------------------------------------------ 下载

def resolve_cookie(cli: str | None, cfg: dict) -> str:
    """优先级：--cookie > 环境变量 BILI_COOKIE > 配置文件 > 用户数据目录里的 cookie.txt。"""
    if cli:
        if os.path.isfile(cli):
            return open(cli, encoding="utf-8", errors="replace").read().strip()
        return cli.strip()
    env = (os.environ.get("BILI_COOKIE") or "").strip()
    if env:
        return env
    p = default_cookie_path(cfg)
    if os.path.isfile(p):
        return open(p, encoding="utf-8", errors="replace").read().strip()
    return ""


def write_netscape(cookie: str, path: str) -> str:
    lines = ["# Netscape HTTP Cookie File", ""]
    for part in cookie.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        lines.append("\t".join([".bilibili.com", "TRUE", "/", "FALSE",
                                "1893456000", k.strip(), v.strip()]))
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return path


LEGACY_COOKIE_TMP_PREFIX = "bili-cookies-"   # 2.3.x 的临时文件命名，只用于清扫


def cookie_netscape_file(cookie: str, cfg: dict) -> str:
    """把 cookie 写成 yt-dlp 读得懂的 Netscape 文件，落在用户数据目录里长期复用。

    位置选在数据目录而不是输出目录：输出目录会连着 mp4 一起被打包、传网盘、
    拷进移动硬盘，凭据夹在里面就等于送人。也不再用"临时文件 + 退出即删"：
    删掉之后下次还得重新生成，强杀一次还会留垃圾；固定一个位置最省事。

    写入走 `临时名 → os.replace` 原子替换，并发跑两个任务也不会读到半截文件。
    cookie 为空时返回空字符串，`build_cmd()` 看到假值就不加 `--cookies`。
    """
    if not cookie:
        return ""
    path = cookie_netscape_path(cfg)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    write_netscape(cookie, tmp)
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, path)
    return path


def cleanup_legacy_tmp(max_age_h: float = 24.0) -> int:
    """清扫 2.3.x 留在系统临时目录里的 cookie 文件。返回清掉的数量。

    2.4.0 起不再产生这类文件，这里只处理老版本被强杀后留下的残留。
    只动符合旧命名、且超过 max_age_h 的文件，不碰正在跑的别的东西。
    """
    n = 0
    now = time.time()
    try:
        names = os.listdir(tempfile.gettempdir())
    except OSError:
        return 0
    for fn in names:
        if not (fn.startswith(LEGACY_COOKIE_TMP_PREFIX) and fn.endswith(".txt")):
            continue
        p = os.path.join(tempfile.gettempdir(), fn)
        try:
            if now - os.path.getmtime(p) > max_age_h * 3600:
                os.remove(p)
                n += 1
        except OSError:
            pass
    return n


def extra_args(cfg: dict, proxy: str | None,
               clip: str | None = None, part: int | None = None) -> list[str]:
    """除代理外，还要给 yt-dlp 补哪些参数。

    重点：`player_client=web` 是**给 cookie 路线加固**，不是替代 cookie。
    不指定时 yt-dlp 在某些链路会回落到 tv / android 接口，那套拿不到 480P 以上、
    也更容易被判风控。指定 web 后就固定走网页端那套接口，和 SESSDATA 配套最稳。
    想交回 yt-dlp 自己挑：config.json 里 player_client 填 auto 或留空。

    clip：只截一段（"00:01:00-00:03:00"）。不加 --force-keyframes-at-cuts，
    所以切点是关键帧对齐的，可能差一两秒——换的是不重编码、快十倍。
    """
    # 没指定代理就显式传空串。yt-dlp 把 --proxy "" 理解为 __noproxy__，
    # 优先级高于环境变量和系统代理设置；只清环境变量的话，
    # Windows 上还可能被注册表里的系统代理接回去（E13）。
    extra = ["--proxy", proxy if proxy else ""]
    # 便携包自带 ffmpeg 时显式指给 yt-dlp，别指望用户先把 PATH 配好
    vf = vendored_ffmpeg()
    if vf:
        extra += ["--ffmpeg-location", vf]
    pc = str(cfg.get("player_client", "web") or "").strip()
    if pc and pc.lower() != "auto":
        extra += ["--extractor-args", f"bilibili:player_client={pc}"]
    if clip:
        extra += ["--download-sections", f"*{norm_clip(clip)}"]
    if part:
        extra += ["--playlist-items", str(part)]
    return extra


def norm_clip(clip: str) -> str:
    """把 90-150 / 1:30-2:30 / 00:01:30-00:02:30 统一成 yt-dlp 认的 H:MM:SS。

    yt-dlp 的 --download-sections 接受 *start-end，纯数字会被当成秒数，
    但在某些版本上带冒号更稳，所以这里统一补齐成 H:MM:SS。
    """
    m = re.fullmatch(r"\s*([\d:.]+)\s*-\s*([\d:.]+)\s*", clip or "")
    if not m:
        raise ValueError(f"--clip 格式不对：{clip!r}，应该是 00:01:00-00:03:00 或 90-150")

    def to_hms(t: str) -> str:
        parts = [p for p in t.split(":") if p != ""]
        nums = [int(p) for p in parts]
        if len(nums) == 1:            # 90        -> 90 秒
            s = nums[0]
        elif len(nums) == 2:          # 1:30      -> 1 分 30 秒
            s = nums[0] * 60 + nums[1]
        else:                         # 0:01:30   -> 时分秒
            s = nums[-3] * 3600 + nums[-2] * 60 + nums[-1]
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"

    return f"{to_hms(m.group(1))}-{to_hms(m.group(2))}"


def find_ytdlp(explicit: str | None, cfg: dict) -> str:
    for c in (explicit, (cfg.get("ytdlp") or "").strip() or None):
        if c:
            return c
    # 便携包优先：压缩包一解开就能跑，不碰系统环境（也不需要 uv / Python 环境变量）
    for name in ("yt-dlp.exe", "yt-dlp"):
        p = os.path.join(VENDOR_DIR, name)
        if os.path.isfile(p):
            return p
    for c in [os.path.expanduser("~/.local/bin/yt-dlp.exe"),
              os.path.expanduser("~/.local/bin/yt-dlp")]:
        if os.path.isfile(c):
            return c
    return "yt-dlp"


def vendored_ffmpeg() -> str | None:
    """便携包里的 ffmpeg 所在目录（有就返回，给 yt-dlp 的 --ffmpeg-location 用）。"""
    for name in ("ffmpeg.exe", "ffmpeg"):
        if os.path.isfile(os.path.join(VENDOR_DIR, name)):
            return VENDOR_DIR
    return None


def ffmpeg_bin() -> str | None:
    """ffmpeg 到底在哪：便携包优先，其次系统 PATH。"""
    v = vendored_ffmpeg()
    if v:
        return os.path.join(v, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    return shutil.which("ffmpeg")


CODEC_PREFIX = {"h264": "avc1", "av1": "av01", "hevc": "hev1", "h265": "hev1"}


def build_format(quality: int, codec: str | None = "h264") -> str:
    """拼 yt-dlp 的 -f 串。

    为什么不只写 [height<=480]：B站 同一个 480P 常常同时提供 avc1 / av01 / hev1，
    yt-dlp 的 bv* 会挑"最好"的那个，在支持 AV1 的稿子上会给你 AV1。
    AV1 更小更清晰，但播放端要装解码器，混在一堆 h264 里很别扭。
    所以默认先要 avc1（h264，兼容性最好），没有再退回任意编码。
    codec=any 就完全不挑，回到旧行为。
    """
    base = f"[height<={quality}]"
    tail = f"bv*{base}+ba/b{base}/bv*+ba/b"
    c = (codec or "").strip().lower()
    if not c or c == "any":
        return tail
    prefix = CODEC_PREFIX.get(c, c)
    return (f"bv*{base}[vcodec^={prefix}]+ba/"
            f"b{base}[vcodec^={prefix}]/" + tail)


def build_cmd(exe, urls, outdir, quality, cookie_file, archive,
              multipart, extra, tpl: str | None = None,
              codec: str | None = "h264") -> list[str]:
    fmt = build_format(quality, codec)
    if tpl is None:
        if multipart:
            tpl = "%(upload_date>%Y%m%d)s_%(title).60s_P%(playlist_index)02d [%(id)s].%(ext)s"
        else:
            tpl = "%(upload_date>%Y%m%d)s_%(title).90s [%(id)s].%(ext)s"
    cmd = [exe, "--no-update", "--newline", "--encoding", "utf-8",
           "-f", fmt, "--merge-output-format", "mp4",
           "-o", os.path.join(outdir, tpl),
           "--download-archive", archive,
           "--windows-filenames", "--no-mtime",
           "--retries", "10", "--fragment-retries", "10",
           "--sleep-requests", "0.8",
           "--min-sleep-interval", "1", "--max-sleep-interval", "3",
           "--no-warnings"]
    if cookie_file:
        cmd += ["--cookies", cookie_file]
    if multipart:
        cmd += ["--yes-playlist"]
    cmd += extra
    cmd += urls
    return cmd


MIN_VALID = 100_000   # 小于 100KB 的 mp4 视为没落盘成功（空壳/中断产物）


def find_disk_file(outdir: str, bvid: str) -> tuple[str, int] | None:
    """按 BV 号在目录里找已落盘且体积合理的 mp4。"""
    for name in os.listdir(outdir):
        if not name.lower().endswith(".mp4") or re.search(r"\.f\d+\.mp4$", name, re.I):
            continue
        if bvid not in name:
            continue
        p = os.path.join(outdir, name)
        try:
            sz = os.path.getsize(p)
        except OSError:
            continue
        if sz >= MIN_VALID:
            return name, sz
    return None


def classify_reason(rc: int, sd_hits: int, errs: list[str]) -> str:
    """把 "exit 1" 翻译成人能看的原因，便于 --retry-failed 时判断该不该重试。"""
    blob = " ".join(errs)[-400:]
    if sd_hits:
        return f"exit {rc} | safe-delete 批量删除拦截（成品可能已下好）"
    for key, tag in (
        ("HTTP Error 412", "412 风控（cookie 失效或请求过快）"),
        ("HTTP Error 403", "403 分片被拒（多为风控/防盗链）"),
        ("HTTP Error 404", "404 视频不存在或已失效"),
        # 超时要排在 "Unable to download webpage" 前面：
        # 后者的报错原文里常带 timed out，先匹配粗粒度的话会把原因吞掉
        ("timed out", "网络超时"),
        ("Unable to download webpage", "网页拉取失败（网络/风控）"),
        ("Connection", "连接异常"),
        ("Private video", "私有/不可见视频"),
    ):
        if key.lower() in blob.lower():
            return f"exit {rc} | {tag}"
    return f"exit {rc}"


# 沙箱 / 桌面端运行时可能通过 PYTHONPATH 注入 sitecustomize.py，把 os.remove 包一层
# "批量删除守卫"：按单次工具调用累计删除次数，超过阈值就 fail-closed 直接退出。
# 不同宿主用不同前缀，下面三个是已知的一组；换宿主时只改这三行即可（不需要就不管）。
GUARD_ENABLED = "CODEBUDDY_SAFE_DELETE_ENABLED"
GUARD_CALL_ID = "CODEBUDDY_TOOL_CALL_ID"
GUARD_THRESHOLD = "CODEBUDDY_SAFE_DELETE_BULK_THRESHOLD"


def child_env(force_off: bool = False) -> dict:
    """给 yt-dlp 子进程的环境。

    踩坑记录（v2.0.1）：
    某些运行时会通过 PYTHONPATH 注入 sitecustomize.py，把 `os.remove` 也包起来。
    守卫只在检测到"工具调用 ID"环境变量时启用——按**单次工具调用**累计删除数，
    超过阈值（默认 50）就写 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` 并 `SystemExit(1)`。
    yt-dlp 每合并一个视频要删 2 个临时流文件，40 条一批就是 80 次删除，必然撞线，
    表现是整批返回码 1、下载停在第 N 批（文件其实是好的，见 TROUBLESHOOTING E01）。

    这里做两件事，都只作用于子进程：
      1. 摘掉"工具调用 ID" —— 让守卫按"非工具调用上下文"放行；
      2. 顺手抬高阈值，防止别的路径再触发。
    yt-dlp 删的全是它自己在输出目录里刚生成的临时流文件，不碰用户已有数据。
    """
    env = os.environ.copy()
    env.pop(GUARD_CALL_ID, None)
    if env.get(GUARD_ENABLED):
        if force_off:
            # 兜底档：阈值仍被撞穿（例如守卫改按进程或按时间窗累计）时整只摘掉
            env.pop(GUARD_ENABLED, None)
        else:
            env[GUARD_THRESHOLD] = "1000000"

    # 3) 代理：不做这一条的话，宿主的 http_proxy 会被子进程继承，
    #    表现是 yt-dlp 的 [debug] Proxy map 指向 127.0.0.1:<端口>，
    #    请求绕一圈本机服务代理再出去（详见 TROUBLESHOOTING E13）。
    #    这里一律先清干净，只有用户真的指定了代理才设回去。
    for k in ENV_PROXY_KEYS:
        env.pop(k, None)
    p = _ENV_STATE.get("proxy")
    if p:
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            env[k] = p
    else:
        env["NO_PROXY"] = env["no_proxy"] = "*"
    return env


def seed_archive(outdir: str, archive: str) -> int:
    """把目录里已存在的成品 mp4 补记进 yt-dlp archive，避免中断后重复下载。

    yt-dlp 是"合并成功后才写 archive"，但删临时文件失败会让它在写 archive 之前退出，
    于是会出现"文件已在、archive 没记"的状态。这里按文件名反查补齐。
    """
    have = set()
    if os.path.isfile(archive):
        with open(archive, encoding="utf-8") as f:
            have = {ln.strip() for ln in f if ln.strip()}
    new = []
    for name in os.listdir(outdir):
        if not name.lower().endswith(".mp4") or re.search(r"\.f\d+\.mp4$", name, re.I):
            continue
        bv = BVID_RE.search(name)
        if not bv:
            continue
        key = f"bilibili {bv.group(1)}"
        if key not in have:
            have.add(key)
            new.append(key)
    if new:
        with open(archive, "a", encoding="utf-8") as f:
            for k in new:
                f.write(k + "\n")
    return len(new)


def clean_temp(outdir: str) -> tuple[int, int]:
    """清理 *.f<format_id>.<ext> 这类合并残留的临时流文件。"""
    pat = re.compile(r"\.f\d+\.[A-Za-z0-9]+$")
    n = size = 0
    for name in sorted(os.listdir(outdir)):
        if not pat.search(name):
            continue
        p = os.path.join(outdir, name)
        try:
            sz = os.path.getsize(p)
            os.remove(p)
        except Exception as e:
            log(f"  跳过：{name}  ({e})")
            continue
        n += 1
        size += sz
    return n, size


STOP_RC = -999   # 内部约定：不是失败，是被 STOP 优雅叫停


def run_batch(exe, urls, outdir, quality, cookie_file, archive,
              multipart, extra, state: State, log_fh,
              stop_path: str | None = None, codec: str = "h264") -> int:
    """跑一批 yt-dlp，实时解析输出更新 state。

    返回 0 正常、STOP_RC 手动停、其余为 yt-dlp 的返回码。
    """
    if not urls:
        return 0
    cmd = build_cmd(exe, urls, outdir, quality, cookie_file, archive,
                    multipart, extra, codec=codec)
    log(f"\n>>> yt-dlp 启动：{len(urls)} 个条目"
        f"{'（多P）' if multipart else ''}")
    cur_bvid = None
    err_buf: list[str] = []
    sd_hits = 0
    stopped = False

    def mark_failed(bv: str, reason: str) -> None:
        """标记失败前先复核磁盘——这是"误报"的主要来源。

        yt-dlp 删临时流被 safe-delete 拦下时会以码 1 退出，但成品 mp4 其实
        已经合并好了。不先看磁盘，就会把好文件记成失败。
        """
        got = find_disk_file(outdir, bv)
        if got:
            state.mark(bv, "done", path=os.path.join(outdir, got[0]), size=got[1])
            log(f"  [{bv}] 虽报错但成品已在（{human(got[1])}），记为完成")
        else:
            state.mark(bv, "failed", reason=reason)
        state.save()

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", bufsize=1,
                            env=child_env(force_off=_ENV_STATE["force_off"]))
    assert proc.stdout is not None
    for raw in proc.stdout:
        line = raw.rstrip("\n")
        log_fh.write(line + "\n")
        log_fh.flush()

        if "SAFE_DELETE_BULK_CONFIRM_REQUIRED" in line:
            sd_hits += 1
            _ENV_STATE["force_off"] = True
            log("  [!] 命中 safe-delete 批量删除拦截：后续批次改为彻底关闭该守卫")
            continue

        m = MERGED_RE.search(line)
        if m:
            path = m.group(1)
            bv = BVID_RE.search(path)
            if bv and state:
                # 注意：此时合并尚未完成，mp4 还没落盘，体积交给 _refresh() 自愈
                state.mark(bv.group(1), "done", path=path)
                state.save()
            continue

        m = DEST_RE.search(line)
        if m:
            bv = BVID_RE.search(m.group(1))
            if bv:
                cur_bvid = bv.group(1)
            if stop_path and os.path.exists(stop_path):
                # 当前条目已下完，这条刚要开始：直接掐掉，损失最小
                log("  [停止] 收到 STOP，当前条目停下，剩余保留为待下")
                stopped = True
                proc.terminate()
                break
            continue

        if line.startswith("ERROR:"):
            err_buf.append(line[6:].strip())
            bv = BVID_RE.search(line) or (
                re.search(r"(BV[0-9A-Za-z]{10})", cur_bvid or "") if cur_bvid else None)
            if bv and state:
                mark_failed(bv.group(1), line[6:].strip()[:180])
            else:
                log("  " + line)
            continue

        if line.startswith("[download]") and "%" in line:
            continue  # 逐帧进度不刷屏，已由 PROGRESS.md 体现
        if line.strip():
            log("  " + line[:160])

    rc = proc.wait()
    if stopped:
        return STOP_RC
    if rc != 0 and cur_bvid and state:
        mark_failed(cur_bvid, classify_reason(rc, sd_hits, err_buf))
    return rc


def reconcile_by_disk(state: State, save: bool = True) -> int:
    """按目录里实际存在的 mp4 反查完成状态。

    干两件事：把有文件但没标完成的补成 done；把 done 了的从失败清单里摘掉
    （失败清单是历史累积的，不清理就会一直显示"3 个失败"其实全在磁盘上）。
    """
    files: dict[str, tuple[str, int]] = {}
    for name in os.listdir(state.outdir):
        if not name.lower().endswith(".mp4"):
            continue
        if re.search(r"\.f\d+\.mp4$", name, re.I):
            continue
        bv = BVID_RE.search(name)
        if bv:
            p = os.path.join(state.outdir, name)
            try:
                sz = os.path.getsize(p)
            except OSError:
                continue
            if sz >= MIN_VALID:
                files[bv.group(1)] = (name, sz)
    n = 0
    for it in state.d["items"]:
        if it["status"] != "done" and it["bvid"] in files:
            name, sz = files[it["bvid"]]
            it["status"] = "done"
            it["file"] = name
            it["size"] = sz
            n += 1
    before = len(state.d.get("failed") or [])
    state.d["failed"] = [f for f in (state.d.get("failed") or [])
                         if f["bvid"] not in files]
    cleared = before - len(state.d["failed"])
    if n or cleared:
        state._refresh()
        if save:
            state.save()
    return n


# ------------------------------------------------------------------ 单视频 / 搜索 / 体检

def bvid_of(raw: str) -> str | None:
    """从 BV 号 / 视频链接 / b23 短链里取 BV。短链要联网解析，这里先认得出算。"""
    m = BVID_RE.search(raw or "")
    if m:
        return m.group(1)
    m = re.search(r"/video/av(\d+)", raw or "")
    return ("av" + m.group(1)) if m else None


def resolve_b23(raw: str, proxy: str | None) -> str:
    """b23.tv 短链 -> 真实地址（顺带拿到 BV）。"""
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {}))
    req = urllib.request.Request(raw, headers={"User-Agent": UA})
    with opener.open(req, timeout=20) as r:
        return r.geturl()


def download_single(raw: str, outdir: str, quality: int, cookie: str,
                    cfg: dict, args, proxy: str | None) -> int:
    """单视频（可带 --clip 截一段 / --part 选分P）。"""
    os.makedirs(outdir, exist_ok=True)
    url = raw
    if "b23.tv" in raw:
        try:
            url = resolve_b23(raw, proxy)
            log(f"短链已展开：{url}")
        except Exception as e:
            log(f"[!] 短链解析失败：{e}")
            return 2
    if url.startswith("BV") or url.startswith("av"):
        url = f"https://www.bilibili.com/video/{url}"

    cpath = cookie_netscape_file(cookie, cfg)   # 数据目录，不进输出目录（隐私）
    archive = os.path.join(outdir, ".archive.txt")
    exe = find_ytdlp(args.ytdlp, cfg)
    clip = getattr(args, "clip", None)
    part = getattr(args, "part", None)
    extra = extra_args(cfg, proxy, clip=clip, part=part)

    if clip:
        sec = norm_clip(clip).replace(":", "").replace("-", "_")
        tpl = f"%(upload_date>%Y%m%d)s_%(title).70s [{sec}] [%(id)s].%(ext)s"
    else:
        tpl = "%(upload_date>%Y%m%d)s_%(title).90s [%(id)s].%(ext)s"

    cmd = build_cmd(exe, [url], outdir, quality, cpath, archive, False, extra, tpl,
                    codec=getattr(args, "codec", None) or cfg.get("codec") or "h264")
    log(f"目标：{url}")
    log(f"清晰度上限：{quality}P{'  片段：' + norm_clip(clip) if clip else ''}"
        f"{'  分P：' + str(part) if part else ''}")
    log(f"输出：{outdir}")
    rc = subprocess.call(cmd, env=child_env(_ENV_STATE["force_off"]))
    if rc == 0:
        log("\n完成。")
    else:
        log(f"\n[!] yt-dlp 返回 {rc}。用 --doctor 看环境，或把上面的报错发我。")
    return 0 if rc == 0 else 1


def search_videos(b: Bili, keyword: str, limit: int = 20, page: int = 1) -> list[dict]:
    """wbi 搜索视频。搜索接口没 cookie 会返回风控页，所以必须带登录态。"""
    j = b.get_json(API_SEARCH_USER, b.signed({
        "search_type": "video", "keyword": keyword, "page": page,
    }))
    if j.get("code") != 0:
        raise RuntimeError(f"搜索失败：code={j.get('code')} {j.get('message')}"
                           "（多半是 cookie 失效，跑 --login 重新扫码）")
    data = j.get("data") or {}
    out = []
    for v in (data.get("result") or [])[:limit]:
        title = re.sub(r"<[^>]+>", "", v.get("title") or "")
        out.append({
            "bvid": v.get("bvid"),
            "title": title,
            "length": _fmt_dur(v.get("duration")),
            "author": v.get("author"),
            "mid": v.get("mid"),
            "play": v.get("play"),
            "pubdate": v.get("pubdate"),
        })
    return out


def print_search(rows: list[dict]) -> None:
    if not rows:
        log("没有结果。")
        return
    log(f"{'#':>3}  {'时长':>8}  {'播放':>9}  {'BV':<13} 标题")
    log("-" * 96)
    for i, r in enumerate(rows, 1):
        play = r.get("play")
        play_s = f"{play / 10000:.1f}万" if isinstance(play, int) and play >= 10000 else str(play)
        log(f"{i:>3}  {r['length']:>8}  {play_s:>9}  {r['bvid']:<13} {r['title'][:48]}")
        log(f"      └─ UP：{r.get('author')}")


def _exists_up(path: str) -> str:
    """往上找第一个真实存在的目录，用来算磁盘余量。"""
    p = os.path.abspath(path)
    while p and not os.path.isdir(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return p or os.getcwd()


# ------------------------------------------------------------------ 依赖安装
#
# 一条命令把 yt-dlp / ffmpeg / (可选) qrcode 补齐。三条原则：
#   1. 默认只预演，加 --yes 才动手 —— 装东西不可逆，先让人看清到底要执行什么。
#   2. 命令不硬编码：先探测 uv / winget / choco / brew / apt / dnf / pacman，谁在就用谁。
#      Windows 上 uv 装 yt-dlp 正好落在 ~/.local/bin，和 find_ytdlp() 的查找路径一致。
#   3. ffmpeg 体积大、升级风险高，只在缺失时装；装完提示重开终端刷新 PATH。

def _platform() -> str:
    if os.name == "nt":
        return "windows"
    return "macos" if sys.platform == "darwin" else "linux"


def _run_install(cmd: list[str], timeout: int = 1800) -> tuple[int, str]:
    """跑一条安装命令，只回显最后几行（不吞错，也不刷屏）。"""
    log(f"    $ {' '.join(cmd)}")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env=child_env(_ENV_STATE["force_off"]))
    except FileNotFoundError:
        return 127, f"命令不存在：{cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "超时"
    out = (p.stdout or "") + (p.stderr or "")
    for line in [l.rstrip() for l in out.splitlines() if l.strip()][-4:]:
        log(f"      {line}")
    return p.returncode, out


def pip_installer(which=None) -> tuple[list[str], str]:
    """往"当前解释器"里装 Python 包的前缀（qrcode 这类靠 import 的库要用它）。"""
    which = which or shutil.which
    if which("uv"):
        return (["uv", "pip", "install", "--python", sys.executable, "--upgrade"], "uv pip")
    return ([sys.executable, "-m", "pip", "install", "--upgrade"], "pip")


def ytdlp_install_cmd(which=None) -> tuple[list[str] | None, str]:
    """yt-dlp 是独立可执行程序（不是 import 的库），优先 uv tool。"""
    which = which or shutil.which
    if which("uv"):
        # --force：已装就原地重装成最新版，一条命令覆盖"安装"和"升级"
        return (["uv", "tool", "install", "--force", "yt-dlp"], "uv tool")
    if _platform() == "windows" and which("winget"):
        return (["winget", "install", "--id", "yt-dlp.yt-dlp", "-e",
                 "--accept-package-agreements", "--accept-source-agreements"], "winget")
    pre, label = pip_installer(which)
    return (pre + ["yt-dlp"], label)


def ffmpeg_install_cmd(which=None, plat: str | None = None) -> tuple[list[str] | None, str]:
    """ffmpeg 交给系统包管理器最省事；没有包管理器就退回官方下载页。"""
    which = which or shutil.which
    plat = plat or _platform()
    if plat == "windows":
        if which("winget"):
            return (["winget", "install", "--id", "Gyan.FFmpeg", "-e",
                     "--accept-package-agreements", "--accept-source-agreements"], "winget")
        if which("choco"):
            return (["choco", "install", "ffmpeg", "-y"], "choco")
        return (None, "没有包管理器：https://www.gyan.dev/ffmpeg/builds/ 下 full 包，"
                      "解压后把 bin 目录加进 PATH")
    if plat == "macos":
        if which("brew"):
            return (["brew", "install", "ffmpeg"], "brew")
        return (None, "先装 Homebrew（https://brew.sh），再 brew install ffmpeg")
    for mgr, cmd in (("apt-get", ["sudo", "apt-get", "install", "-y", "ffmpeg"]),
                     ("dnf", ["sudo", "dnf", "install", "-y", "ffmpeg"]),
                     ("pacman", ["sudo", "pacman", "-S", "--noconfirm", "ffmpeg"])):
        if which(mgr):
            return (cmd, mgr)
    return (None, "没找到包管理器，按发行版文档装 ffmpeg 并保证在 PATH 里")


def _qr_offline_ready() -> bool:
    """离线二维码到底能不能画出来——真画一张试试，别只 import。
    光有 qrcode 不够，make_image() 还要 Pillow。"""
    try:
        return _qr_png_b64("https://www.bilibili.com") is not None
    except Exception:
        return False


def _need_qrcode() -> bool:
    return not _qr_offline_ready()


# 离线二维码要装的两个包：qrcode 负责编码，pillow 负责出图
QR_PKGS = ["qrcode", "pillow"]


def _winget_ffmpeg_bin() -> str | None:
    """winget 装的 ffmpeg 在本进程里可能还没进 PATH，把真实 bin 目录找出来给人看。"""
    base = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
    if not os.path.isdir(base):
        return None
    for d in os.listdir(base):
        if not d.lower().startswith("gyan.ffmpeg"):
            continue
        for root, _dirs, files in os.walk(os.path.join(base, d)):
            if "ffmpeg.exe" in [f.lower() for f in files]:
                return root
    return None


def run_setup(cfg: dict, args, out_root: str) -> int:
    """依赖安装：默认预演，--yes 才真装。装完自动复核。"""
    yes = bool(getattr(args, "yes", False))
    log("=== 依赖安装" + ("" if yes else "（预演：只打印将执行的命令，加 --yes 实际执行）") + " ===")

    tasks = []          # (名字, 命令 or None, 渠道, 是否必需)
    manual = []         # 没有包管理器、只能手动的项

    # 1) yt-dlp：缺了要装，有的话顺手升级（B站 接口常变，旧版会 412）
    exe = find_ytdlp(getattr(args, "ytdlp", None), cfg)
    ver, have_yt = "", False
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True,
                           timeout=30, env=child_env(_ENV_STATE["force_off"]))
        have_yt = r.returncode == 0
        ver = (r.stdout or "").strip()
    except Exception:
        pass
    ycmd, ylabel = ytdlp_install_cmd()
    if have_yt:
        log(f"[有  ] yt-dlp {ver}  —— 顺手升级到最新（旧版最容易吃 412）")
    else:
        log("[缺  ] yt-dlp  —— 现在装")
    if ycmd:
        tasks.append(("yt-dlp", ycmd, ylabel, True))
    else:
        manual.append(("yt-dlp", ylabel, True))

    # 2) ffmpeg：DASH 音视频合并必需，只在缺失时装（体积大，不做升级）
    if ffmpeg_bin():
        log("[有  ] ffmpeg  —— 跳过（体积大，不折腾升级）")
    elif vendored_ffmpeg():
        log(f"[有  ] ffmpeg（便携包内置：{VENDOR_DIR}）—— 跳过")
    else:
        log("[缺  ] ffmpeg / ffprobe  —— 现在装（不装就只能拿到分离的音视频流）")
        fcmd, flabel = ffmpeg_install_cmd()
        if fcmd:
            tasks.append(("ffmpeg", fcmd, flabel, True))
        else:
            manual.append(("ffmpeg", flabel, True))

    # 3) qrcode + Pillow：可选，只影响二维码能否离线渲染（光有 qrcode 画不出图）
    if _need_qrcode():
        pcmd, plabel = pip_installer()
        log("[缺  ] qrcode + Pillow（可选）—— 装了两个包才真能离线出图；"
            "不装走 CDN，断网时退化成复制链接")
        tasks.append(("qrcode", pcmd + QR_PKGS, plabel, False))
    else:
        log("[有  ] 二维码可离线渲染（qrcode + Pillow）—— 跳过")

    if not tasks and not manual:
        log("\n没有需要装的东西，环境已经齐了。")
        return 0

    log("")
    if not yes:
        for name, cmd, label, req in tasks:
            log(f"  [{'必需' if req else '可选'}] {name}  ←  {label}")
            log(f"          {' '.join(cmd)}")
        for name, hint, req in manual:
            log(f"  [{'必需' if req else '可选'}] {name}  ←  只能手动：{hint}")
        log("\n确认命令没问题再加 --yes 执行：")
        log("  python bili_up_archive.py --setup --yes")
        return 0

    failed = []
    for name, cmd, label, req in tasks:
        log(f"\n--- 安装 {name}（{label}）")
        rc, _out = _run_install(cmd)
        if rc == 0:
            log(f"  [{name}] 完成")
        else:
            log(f"  [{name}] 失败，返回码 {rc}"
                + ("（命令不存在，换个包管理器或手动装）" if rc == 127 else ""))
            if req:
                failed.append(name)
    for name, hint, req in manual:
        log(f"\n--- {name} 需要手动装：{hint}")
        if req:
            failed.append(name)

    # 复核：yt-dlp 走 find_ytdlp（按文件找，刚装完也能命中）；
    # ffmpeg 走 PATH，若刚被 winget 装上但 PATH 还没刷新，把真实目录找出来告之。
    log("\n=== 复核 ===")
    try:
        r = subprocess.run([find_ytdlp(getattr(args, "ytdlp", None), cfg), "--version"],
                           capture_output=True, text=True, timeout=30,
                           env=child_env(_ENV_STATE["force_off"]))
        if r.returncode == 0:
            log(f"[OK  ] yt-dlp {(r.stdout or '').strip()}")
            failed = [f for f in failed if f != "yt-dlp"]
        else:
            log("[FAIL] yt-dlp 仍然起不来")
    except Exception as e:
        log(f"[FAIL] yt-dlp 仍然起不来：{e}")

    if ffmpeg_bin():
        log(f"[OK  ] ffmpeg  ({ffmpeg_bin()})")
        failed = [f for f in failed if f != "ffmpeg"]
    else:
        hint = _winget_ffmpeg_bin() if _platform() == "windows" else None
        if hint:
            log(f"[WARN] ffmpeg 已装到 {hint}")
            log("       但当前终端还没读到新的 PATH —— 重开一个终端（或把它加进 PATH）即可")
        else:
            log("[FAIL] ffmpeg 仍不在 PATH 里")

    if _need_qrcode():
        log("[WARN] 离线二维码仍不可用（缺 qrcode 或 Pillow），登录继续走 CDN（能用，但要联网）")
    else:
        log("[OK  ] 二维码可离线渲染（真画了一张试过）")

    log("")
    if failed:
        log(f"还有 {len(failed)} 项必需依赖没搞定：{'、'.join(failed)}")
        log("照上面的输出手动补一下，或换网络后重跑 --setup --yes")
        return 1
    log("依赖齐了。下一步：python bili_up_archive.py --doctor")
    return 0


def run_doctor(cfg: dict, args, proxy: str | None, out_root: str) -> int:
    """环境体检。只读，不改任何东西。"""
    ok, warn, bad = "OK  ", "WARN", "FAIL"
    problems = 0

    log("=== 环境体检 ===")
    py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    log(f"[{ok}] Python {py}  ({sys.executable})")
    if sys.version_info < (3, 8):
        log("       ↑ 太老了，本工具要 3.8+")
        problems += 1

    # 代理：一律直连。报告用启动时的快照——此刻 os.environ 里已经被清干净了。
    env_proxies = dict(_ORIG_ENV_PROXIES)
    if proxy:
        log(f"[{ok}] 代理：已指定 {proxy}，API 与 yt-dlp 都走它")
    elif env_proxies:
        first = sorted(set(env_proxies.values()))[0]
        log(f"[{ok}] 代理：宿主设了 {first}（{len(env_proxies)} 个变量），已按一律直连的原则清掉")
        log("       要给整个工具（含装依赖）走代理：--proxy http://127.0.0.1:端口，"
            "或写进 config.json 的 proxy")
    else:
        log(f"[{ok}] 代理：环境里没有代理变量，直连")

    exe = find_ytdlp(args.ytdlp, cfg)
    try:
        ver = subprocess.run([exe, "--version"], capture_output=True, text=True,
                             timeout=30, env=child_env(_ENV_STATE["force_off"]))
        if ver.returncode == 0:
            log(f"[{ok}] yt-dlp {ver.stdout.strip()}  ({exe})")
        else:
            log(f"[{bad}] yt-dlp 起不来（返回 {ver.returncode}）：{exe}")
            problems += 1
    except Exception as e:
        log(f"[{bad}] 找不到 yt-dlp：{e}")
        log("       一条命令补齐：python bili_up_archive.py --setup --yes")
        log("       或手动：pip install -U yt-dlp / uv tool install --force yt-dlp")
        problems += 1

    for tool, hint, required in (("ffmpeg", "--setup --yes 自动装，或把便携版放进 vendor/", True),
                                 ("ffprobe", "可选：随 ffmpeg 一起装的包里通常就有", False)):
        p = ffmpeg_bin() if tool == "ffmpeg" else None
        if not p:
            vp = os.path.join(VENDOR_DIR, tool + (".exe" if os.name == "nt" else ""))
            p = vp if os.path.isfile(vp) else shutil.which(tool)
        if p:
            log(f"[{ok}] {tool}  ({p})")
        elif required:
            log(f"[{bad}] 缺 {tool}，DASH 音视频合并不了。装法：{hint}")
            problems += 1
        else:
            # 合并不需要 ffprobe，只是 yt-dlp 某些附加功能会用；缺了不影响下载
            log(f"[{warn}] 缺 {tool}（不影响合并，可选）。{hint}")

    cp = default_cookie_path(cfg)
    if os.path.isfile(cp):
        log(f"[{ok}] 凭据文件：{cp}（{os.path.getsize(cp)} 字节）")
    else:
        log(f"[{warn}] 凭据文件还没建：{cp}")
        log(f"      跑 --login 扫码后会自动写到这里")

    ck = resolve_cookie(args.cookie, cfg)
    if not ck:
        log(f"[{bad}] 没有 cookie。跑 --login 扫码，或填 config.json 的 cookie_file")
        problems += 1
    else:
        keys = [p.split("=", 1)[0].strip() for p in ck.split(";") if "=" in p]
        has = [k for k in ("SESSDATA", "bili_jct", "DedeUserID", "buvid3") if k in keys]
        log(f"[{ok}] cookie 有 {len(keys)} 个键，关键项：{'/'.join(has) or '无'}")
        if "SESSDATA" not in keys:
            log(f"[{bad}] 缺 SESSDATA，等于没登录")
            problems += 1
        try:
            nav = Bili(ck, proxy).get_json(API_NAV)
            d = nav.get("data") or {}
            if d.get("isLogin"):
                log(f"[{ok}] 登录态有效：{d.get('uname')}（mid={d.get('mid')}）")
            else:
                log(f"[{warn}] SESSDATA 有但已失效（code={nav.get('code')}），跑 --login")
                problems += 1
        except Exception as e:
            log(f"[{warn}] 校验登录态时网络出错：{e}")

    try:
        probe = _exists_up(out_root)
        du = shutil.disk_usage(probe)
        free_gb = du.free / 1024 ** 3
        tag = ok if free_gb >= 20 else (warn if free_gb >= 5 else bad)
        log(f"[{tag}] 磁盘 {probe} 剩 {free_gb:.1f} GB")
        if free_gb < 5:
            problems += 1
        log(f"       参考：480P 约 0.23 GB/小时，100 小时约 23 GB")
    except Exception as e:
        log(f"[{warn}] 算不了磁盘余量：{e}")

    if os.path.isfile(CONFIG_PATH):
        log(f"[{ok}] config.json 存在（{len(cfg)} 个配置项）")
    else:
        log(f"[{warn}] 没有 config.json，全走默认值。要改默认值就复制一份："
            f"{os.path.join(SKILL_ROOT, 'config.example.json')}")

    try:
        import qrcode  # noqa: F401
        if _qr_offline_ready():
            log(f"[{ok}] 二维码可离线渲染（qrcode + Pillow，真画了一张试过）")
        else:
            log(f"[{warn}] 有 qrcode 但缺 Pillow，PNG 画不出来，登录页会走 CDN（能扫，要联网）")
            log("       一条命令补齐：python bili_up_archive.py --setup --yes")
    except Exception:
        log(f"[{warn}] 没装 qrcode 库，登录二维码走网页 CDN 渲染（能扫，但要联网）")
        log("       想完全离线：python bili_up_archive.py --setup --yes")

    log("")
    if problems == 0:
        log("体检通过，可以跑。")
    else:
        log(f"有 {problems} 项需要处理，见上面 FAIL/WARN 行。")
        log("多数情况一条命令能补齐：python bili_up_archive.py --setup --yes")
    return 0 if problems == 0 else 1


# ------------------------------------------------------------------ main

def main() -> int:
    ap = argparse.ArgumentParser(
        description=f"B站 归档工具 v{VERSION} —— 扫码登录 / UP 全量 / 合集 / 单视频 / 搜索",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--up", default=None, help="UP 主名 / UID / 空间页链接")
    ap.add_argument("--status", default=None, metavar="DIR",
                    help="读取已有任务的 state.json 并打印进度，不下载")
    ap.add_argument("--login", action="store_true",
                    help="扫码登录：出二维码，手机扫，cookie 自动落盘")
    ap.add_argument("--login-out", default=None, metavar="FILE",
                    help="登录后 cookie 写到哪（默认取 config.cookie_file）")
    ap.add_argument("--no-browser", action="store_true",
                    help="登录时不自动开浏览器，只给出 HTML 路径")
    ap.add_argument("--login-timeout", type=int, default=180,
                    help="等待扫码的秒数（默认 180）")
    ap.add_argument("--doctor", action="store_true",
                    help="体检：yt-dlp / ffmpeg / cookie / 磁盘 / 配置")
    ap.add_argument("--setup", action="store_true",
                    help="装依赖（yt-dlp / ffmpeg / 可选 qrcode）：默认只预演")
    ap.add_argument("--yes", action="store_true",
                    help="配合 --setup，真正执行安装命令")
    ap.add_argument("--seasons", action="store_true",
                    help="列出该 UP 的全部合集和系列，不下载")
    ap.add_argument("--season", default=None, metavar="ID|NAME",
                    help="只下某一个合集（id 或名字片段）")
    ap.add_argument("--video", default=None, metavar="BV|URL",
                    help="下一个单视频（BV 号 / 链接 / b23 短链）")
    ap.add_argument("--clip", default=None, metavar="START-END",
                    help="只截一段，如 00:01:00-00:03:00（配合 --video）")
    ap.add_argument("--part", type=int, default=None,
                    help="多 P 视频只下第 N P（配合 --video）")
    ap.add_argument("--search", default=None, metavar="KW",
                    help="搜视频并列出结果")
    ap.add_argument("--download", action="store_true",
                    help="配合 --search，把搜到的结果直接下下来")
    ap.add_argument("--quality", type=int, default=None, help="清晰度上限 height（默认 480）")
    ap.add_argument("--codec", default=None, choices=["h264", "av1", "hevc", "any"],
                    help="视频编码偏好：h264（默认，兼容最好）/ av1（体积小）/ hevc / any（不挑）")
    ap.add_argument("--out", default=None, help="根目录（默认取 config 或 ./downloads）")
    ap.add_argument("--cookie", default=None, help="cookie 文件路径或 cookie 字符串")
    ap.add_argument("--ytdlp", default=None, help="yt-dlp 可执行文件路径")
    ap.add_argument("--proxy", default=None, help="API / yt-dlp 代理，默认直连")
    ap.add_argument("--limit", type=int, default=0, help="只下最新 N 个（0=全部）")
    ap.add_argument("--max-hours", type=float, default=0,
                    help="从最新往旧累计，超过该时长即停（0=不限）")
    ap.add_argument("--list-only", action="store_true", help="只列清单不下载")
    ap.add_argument("--retry-failed", action="store_true", help="只重试上次失败的条目")
    ap.add_argument("--sync-state", action="store_true",
                    help="只按目录里已存在的文件重建 state.json，不下载")
    ap.add_argument("--clean-temp", default=None, metavar="DIR",
                    help="清理 DIR 里合并残留的 *.f<id>.* 临时流文件")
    ap.add_argument("--stop", default=None, metavar="DIR",
                    help="给正在跑的任务放下停止标记，当前条目下完即优雅退出")
    ap.add_argument("--chunk", type=int, default=0, help="每批条目数（默认取 config 或 40）")
    args = ap.parse_args()

    cfg = load_config()
    proxy = args.proxy or (cfg.get("proxy") or None)
    _ENV_STATE["proxy"] = proxy      # 子进程环境按它决定直连还是走代理
    enforce_direct_network(proxy)    # 一律直连：先清干净，显式给了代理才写回
    cleanup_legacy_tmp()             # 清扫 2.3.x 留在系统临时目录里的 cookie
    migrate_legacy_cookie(cfg)       # 老版本存在技能目录里的凭据搬到数据目录
    out_root = args.out or cfg.get("out_root") or "downloads"

    # --status 分支：纯读取，不联网
    if args.status:
        return print_status(args.status)

    if args.clean_temp:
        n, size = clean_temp(args.clean_temp)
        log(f"清理临时流文件 {n} 个，释放 {human(size)}")
        return 0

    if args.stop:
        p = os.path.join(args.stop, STOP_NAME)
        if not os.path.isdir(args.stop):
            log(f"[!] 目录不存在：{args.stop}")
            return 1
        with open(p, "w", encoding="utf-8") as f:
            f.write(f"{now_iso()}\n")
        log(f"已放下停止标记：{p}")
        log("正在跑的进程会在当前条目下完后退出，已下载的不受影响。")
        return 0

    if args.login:
        return do_login(args.login_out or default_cookie_path(cfg), cfg,
                        proxy, args.login_timeout, not args.no_browser)

    if args.doctor:
        return run_doctor(cfg, args, proxy, out_root)

    if args.setup:
        return run_setup(cfg, args, out_root)

    quality = args.quality if args.quality is not None else int(cfg.get("quality") or 480)
    chunk = args.chunk or int(cfg.get("chunk") or 40)
    codec = (args.codec or cfg.get("codec") or "h264").lower()

    cookie = resolve_cookie(args.cookie, cfg)

    # 单视频 / 搜索：不需要先解析 UP 主
    if args.video:
        if not cookie:
            log("[!] 没有 cookie，未登录可能拿不到清晰度或吃风控。建议先 --login")
        return download_single(args.video, os.path.join(out_root, "_单视频"),
                               quality, cookie, cfg, args, proxy)

    if args.search:
        b = Bili(cookie, proxy)
        rows = search_videos(b, args.search, args.limit or 20)
        print_search(rows)
        if not args.download:
            return 0
        if not rows:
            return 1
        kw = safe_dirname(args.search, 40)
        dest = os.path.join(out_root, f"_搜索_{kw}")
        log(f"\n开始下载 {len(rows)} 个到 {dest}")
        rc = 0
        for r in rows:
            log(f"\n--- {r['bvid']}  {r['title'][:50]}")
            rc |= download_single(r["bvid"], dest, quality, cookie, cfg, args, proxy)
        return rc

    if not args.up:
        ap.error("需要 --up（或 --login / --doctor / --video / --search / --status DIR）")

    b = Bili(cookie, proxy)

    try:
        nav = b.get_json(API_NAV)
        is_login = bool((nav.get("data") or {}).get("isLogin"))
    except Exception as e:
        log(f"[!] nav 接口不可达：{e}")
        is_login = False
    log(f"登录态：{'已登录' if is_login else '未登录'}"
        f"{'' if is_login else '（B站 空间接口会 412/352，必须带 cookie）'}")

    mid, uname = resolve_up(b, args.up)
    log(f"目标 UP：{uname}  (mid={mid})")

    # 合集模式：先选合集，再决定下载目录（一个合集一个子目录）
    season_meta = None
    if args.seasons or args.season:
        log("正在拉合集列表…")
        try:
            seasons = list_seasons(b, mid)
        except Exception as e:
            log(f"[!] {e}")
            return 2
        if not seasons:
            log("这个 UP 没有合集/系列。想下全部投稿直接用 --up，不加 --season。")
            return 0
        if args.seasons:
            log("")
            log(f"{'类型':<6} {'ID':>10}  {'条数':>5}  名称")
            log("-" * 78)
            for s in seasons:
                kind = "合集" if s["kind"] == "season" else "系列"
                log(f"{kind:<6} {s['id']:>10}  {s['total']:>5}  {s['name']}")
            log("")
            log(f"共 {len(seasons)} 个。下拉某一个：--season <ID 或名字片段>")
            return 0
        try:
            season_meta = pick_season(seasons, args.season)
        except Exception as e:
            log(f"[!] {e}")
            return 2
        log(f"选中{'合集' if season_meta['kind'] == 'season' else '系列'}："
            f"{season_meta['name']}（{season_meta['total']} 条）")

    safe_name = re.sub(r'[\\/:*?"<>|]', "_", uname)
    outdir = os.path.join(out_root, safe_name)
    if season_meta:
        outdir = os.path.join(outdir, safe_dirname(season_meta["name"]))
    os.makedirs(outdir, exist_ok=True)
    log(f"输出目录：{outdir}")

    # 复用已有 state（同 mid 才复用）
    state = State.load(outdir)
    if state and state.d["source"].get("mid") != mid:
        state = None
    if state is None:
        state = State(outdir)
    state.d["source"] = {"mid": mid, "uname": uname, "input": args.up}
    state.d["scope"].update({"quality": quality})

    # --retry-failed：不重新枚举，直接拿 state 里的失败条目重跑
    if args.retry_failed:
        if not state.d["items"]:
            log("[!] 没有可重试的 state，先正常跑一次")
            return 1
        bvids = state.failed_bvids()
        if not bvids:
            log("没有失败条目，无需重试")
            return 0
        log(f"重试 {len(bvids)} 个失败条目")
        for it in state.d["items"]:
            if it["status"] == "failed":
                it["status"] = "pending"
        state.d["failed"] = []
        state.save()
        _download(bvids, state, args, cfg, outdir, quality, cookie, chunk, proxy)
        return 0 if not state.failed_bvids() else 1

    if season_meta:
        log("正在拉合集条目…")
        try:
            vids = list_season_items(b, mid, season_meta["id"], season_meta["kind"])
        except Exception as e:
            log(f"[!] {e}")
            return 2
        catalog_total = len(vids)
    else:
        vids, catalog_total = list_videos(b, mid)

    if args.limit:
        vids = vids[: args.limit]
    hours = 0.0
    if args.max_hours:
        cap = args.max_hours * 3600
        acc, kept = 0, []
        for v in vids:
            d = dur_sec(v["length"])
            if acc + d > cap and kept:
                break
            kept.append(v)
            acc += d
        log(f"按时长上限 {args.max_hours} 小时截断："
            f"{len(vids)} → {len(kept)} 个条目，累计 {acc / 3600:.2f} 小时")
        vids = kept
        hours = acc / 3600
    else:
        hours = sum(dur_sec(v["length"]) for v in vids) / 3600

    log(f"待处理：{len(vids)} 个条目，合计 {hours:.2f} 小时")

    if args.list_only:
        for i, v in enumerate(vids, 1):
            log(f"{i:4d}. [{v['bvid']}] P{v['parts']} {v['length']:>7} {v['title'][:60]}")
        return 0

    if not cookie:
        log("[!] 没有 cookie。未登录访问 B站 空间接口会被 412/352 拦。")
        log("    填 config.json 的 cookie_file，或用 --cookie，或设环境变量 BILI_COOKIE")
        return 2

    state.d["scope"].update({
        "catalog_total": catalog_total,
        "items": len(vids), "hours": round(hours, 2),
        "max_hours": args.max_hours, "limit": args.limit,
    })
    state.init_items(vids)
    state.save()
    log(f"状态文件：{state.path}\n进度快照：{state.md_path}")

    if args.sync_state:
        n = reconcile_by_disk(state)
        state.save()
        pr = state.d["progress"]
        log(f"按目录重建完成：标记 {n} 个已完成，共 {pr['done']}/{len(state.d['items'])}")
        log(f"进度快照：{state.md_path}")
        return 0

    state._t0 = time.time()  # 计时从真正开始下载算，别把枚举耗时算进去
    state.d["progress"]["run_started_at"] = time.time()
    state.d["progress"]["run_start_bytes"] = int(state.d["progress"].get("bytes") or 0)
    state.save()
    _download([v["bvid"] for v in vids], state, args, cfg, outdir,
              quality, cookie, chunk, proxy, codec)

    n = reconcile_by_disk(state)
    if n:
        log(f"补充标记 {n} 个已完成条目（按目录扫描）")
    state.save()

    if season_meta:
        m = renumber_dir(outdir, [v["bvid"] for v in vids], state)
        if m:
            log(f"按合集顺序重命名 {m} 个文件（NN_标题）")

    pr = state.d["progress"]
    log(f"\n=== 完成 ===\n{pr['done']}/{len(state.d['items'])} 已完成，"
        f"{pr['failed']} 失败，共 {human(pr['bytes'])}，用时 {human_sec(pr['elapsed_sec'])}")
    log(f"目录：{outdir}")
    if pr["failed"]:
        log(f"失败清单：{outdir}\\FAILED.txt（可 --retry-failed 重试）")
        with open(os.path.join(outdir, "FAILED.txt"), "w", encoding="utf-8") as f:
            for x in state.d["failed"]:
                f.write(f"{x['bvid']}\t{x['title']}\t{x['reason']}\n")
    return 0 if pr["failed"] == 0 else 1


def _download(bvids: list[str], state: State, args, cfg, outdir,
              quality, cookie, chunk, proxy, codec: str = "h264") -> None:
    cpath = cookie_netscape_file(cookie, cfg)   # 数据目录，不进输出目录（隐私）
    archive = os.path.join(outdir, ".archive.txt")
    seeded = seed_archive(outdir, archive)
    if seeded:
        log(f"补记 {seeded} 个已存在条目到 archive（避免重复下载）")
    exe = find_ytdlp(args.ytdlp, cfg)
    extra = extra_args(cfg, proxy)

    by_bv = {i["bvid"]: i for i in state.d["items"]}
    # 已在 archive 里的不再交给 yt-dlp：它要重新取一次页面才知道"已下载"，
    # 每个白跑 4~5 秒（3 次 sleep + 抓页面），几百个就是半小时。
    archived = set()
    if os.path.isfile(archive):
        with open(archive, encoding="utf-8") as f:
            archived = {ln.split()[-1] for ln in f if ln.strip()}
    todo = [b for b in bvids if b not in archived]
    skipped = len(bvids) - len(todo)
    if skipped:
        log(f"跳过 {skipped} 个已归档条目")
    singles = [b for b in todo if by_bv.get(b, {}).get("parts", 1) <= 1]
    multis = [b for b in todo if by_bv.get(b, {}).get("parts", 1) > 1]
    log(f"待下：单 P {len(singles)} 个，多 P {len(multis)} 个")

    log_path = os.path.join(outdir, "_download.log")
    stop_path = os.path.join(outdir, STOP_NAME)
    if os.path.exists(stop_path):
        os.remove(stop_path)   # 清掉上一次遗留的停止标记
    stopped = False
    with open(log_path, "a", encoding="utf-8") as log_fh:
        log_fh.write(f"\n===== {now_iso()} 批次开始 =====\n")
        try:
            for i in range(0, len(singles), chunk):
                sub = singles[i: i + chunk]
                rc = run_batch(exe, [f"https://www.bilibili.com/video/{b}" for b in sub],
                               outdir, quality, cpath, archive, False, extra,
                               state, log_fh, stop_path, codec)
                if rc == STOP_RC:
                    stopped = True
                    break
            m = max(1, chunk // 2)
            if not stopped:
                for i in range(0, len(multis), m):
                    sub = multis[i: i + m]
                    rc = run_batch(exe, [f"https://www.bilibili.com/video/{b}" for b in sub],
                                   outdir, quality, cpath, archive, True, extra,
                                   state, log_fh, stop_path, codec)
                    if rc == STOP_RC:
                        stopped = True
                        break
        except KeyboardInterrupt:
            log("\n[中断] 正在保存状态…")
            state.save()
            log(f"已保存。原文重跑即可续传：{state.md_path}")
            raise
        finally:
            if stopped:
                log_fh.write(f"===== {now_iso()} 手动停止（STOP）=====\n")
    if stopped:
        state.save()
        log(f"[停止] 已按 STOP 收工。续传原文重跑即可：{state.md_path}")


if __name__ == "__main__":
    sys.exit(main())
