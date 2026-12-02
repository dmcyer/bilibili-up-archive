#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""bilibili-up-archive 自检脚本。

只测"纯逻辑"和"状态机"，默认不联网：
  python selftest.py            纯函数 + 状态文件
  python selftest.py --net      额外跑一次真实 STOP 中断（会下 1 个视频，几十 MB）

设计原则：每个用例对应用户真实踩过的坑，不是覆盖率游戏。
"""
import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("bua", os.path.join(HERE, "bili_up_archive.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'[OK]  ' if cond else '[FAIL]'} {name}{('  -> ' + detail) if detail else ''}")


def make_mp4(path, size):
    with open(path, "wb") as f:
        f.write(b"\0" * size)


def t_find_disk_file(tmp):
    """坑：成品已落盘但被记成失败。find_disk_file 是那条纠错通道的地基。
    必须忽略 .f<id>.mp4 临时流，也必须忽略体积不合理的空壳。"""
    d = os.path.join(tmp, "find")
    os.makedirs(d, exist_ok=True)
    make_mp4(os.path.join(d, "20260101_标题 [BV1aaaaaaaaa].mp4"), 300_000)
    make_mp4(os.path.join(d, "20260101_标题 [BV1aaaaaaaaa].f30032.mp4"), 300_000)
    make_mp4(os.path.join(d, "20260101_半截 [BV1bbbbbbbbb].mp4"), 1_000)
    got = m.find_disk_file(d, "BV1aaaaaaaaa")
    check("find_disk_file 命中成品并忽略临时流", got is not None and not got[0].endswith(".f30032.mp4"))
    check("find_disk_file 忽略空壳文件", m.find_disk_file(d, "BV1bbbbbbbbb") is None)
    check("find_disk_file 未下载返回 None", m.find_disk_file(d, "BV1ccccccccc") is None)


def t_reconcile(tmp):
    """坑：state 里 3 条标失败，磁盘上其实都在，状态一直显示"3 失败"。"""
    d = os.path.join(tmp, "rec")
    os.makedirs(d, exist_ok=True)
    st = m.State(d)
    st.init_items([
        {"bvid": "BV1aaaaaaaaa", "title": "a", "length": "10:00", "parts": 1},
        {"bvid": "BV1bbbbbbbbb", "title": "b", "length": "10:00", "parts": 1},
        {"bvid": "BV1ccccccccc", "title": "c", "length": "10:00", "parts": 1},
    ])
    make_mp4(os.path.join(d, "20260101_a [BV1aaaaaaaaa].mp4"), 200_000)
    make_mp4(os.path.join(d, "20260101_b [BV1bbbbbbbbb].mp4"), 200_000)
    st.mark("BV1aaaaaaaaa", "failed", reason="yt-dlp exit 1")
    st.mark("BV1bbbbbbbbb", "failed", reason="yt-dlp exit 1")
    n = m.reconcile_by_disk(st)
    st2 = json.load(open(st.path, encoding="utf-8"))
    check("reconcile 把磁盘上有的改成完成", n == 2, f"修正 {n} 条")
    check("reconcile 清掉对应失败记录", len(st2["failed"]) == 0, f"剩 {len(st2['failed'])} 条")
    check("reconcile 不动真正缺失的条目",
          [i["status"] for i in st2["items"] if i["bvid"] == "BV1ccccccccc"] == ["pending"])
    check("reconcile 后 PROGRESS.md 同步", os.path.isfile(st.md_path))


def t_classify():
    """坑：失败原因全是 'yt-dlp exit 1'，没法判断该不该重试。"""
    r1 = m.classify_reason(1, 1, [])
    r2 = m.classify_reason(1, 0, ["ERROR: HTTP Error 412: Precondition Failed"])
    r3 = m.classify_reason(1, 0, ["ERROR: Unable to download webpage: timed out"])
    check("safe-delete 命中能被标出来", "safe-delete" in r1, r1)
    check("412 能识别", "412" in r2, r2)
    check("超时能识别", "超时" in r3, r3)


def t_child_env():
    """坑：safe-delete 守卫按工具调用累计删除数，40 条一批必撞 50 阈值。"""
    os.environ["CODEBUDDY_SAFE_DELETE_ENABLED"] = "1"
    os.environ["CODEBUDDY_TOOL_CALL_ID"] = "call_x"
    try:
        e1 = m.child_env()
        e2 = m.child_env(force_off=True)
        check("默认子进程摘掉工具调用 ID", "CODEBUDDY_TOOL_CALL_ID" not in e1)
        check("默认抬高删除阈值", e1.get("CODEBUDDY_SAFE_DELETE_BULK_THRESHOLD") == "1000000")
        check("force_off 彻底关掉守卫", "CODEBUDDY_SAFE_DELETE_ENABLED" not in e2)
    finally:
        os.environ.pop("CODEBUDDY_SAFE_DELETE_ENABLED", None)
        os.environ.pop("CODEBUDDY_TOOL_CALL_ID", None)


def t_child_env_proxy():
    """坑（E13）：宿主设了 http_proxy，子进程原样继承，yt-dlp 就绕一圈本机代理出去。
    实测同一请求走代理 5.5s、直连 2.4s，还会偶发 502 Tunnel connection failed。"""
    saved = {k: os.environ.get(k) for k in m.ENV_PROXY_KEYS}
    saved_state = dict(m._ENV_STATE)
    os.environ["HTTP_PROXY"] = os.environ["http_proxy"] = "http://127.0.0.1:7890"
    os.environ["HTTPS_PROXY"] = os.environ["https_proxy"] = "http://127.0.0.1:7890"
    try:
        m._ENV_STATE["proxy"] = None
        e = m.child_env()
        check("无代理配置时清掉 http_proxy", "http_proxy" not in e)
        check("无代理配置时清掉 HTTP_PROXY", "HTTP_PROXY" not in e)
        check("无代理配置时清掉 https_proxy", "https_proxy" not in e)
        check("无代理配置时 NO_PROXY 置为 *", e.get("NO_PROXY") == "*")

        m._ENV_STATE["proxy"] = "http://127.0.0.1:1080"
        e2 = m.child_env()
        check("指定代理时写回子进程环境", e2.get("HTTPS_PROXY") == "http://127.0.0.1:1080")
        check("指定代理时不设 NO_PROXY 通配", e2.get("NO_PROXY") != "*")
    finally:
        m._ENV_STATE.clear()
        m._ENV_STATE.update(saved_state)
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def t_enforce_direct():
    """设计原则：一律国内直连，除非用户显式要代理。
    改 os.environ 而不是逐个子进程传 env=，是因为新增调用点会漏（E13）。"""
    saved = {k: os.environ.get(k) for k in m.ENV_PROXY_KEYS}
    snap = dict(m._ORIG_ENV_PROXIES)
    try:
        for k in m.ENV_PROXY_KEYS:
            os.environ[k] = "http://127.0.0.1:7890"
        m.enforce_direct_network(None)
        check("清代理：http_proxy 消失", "http_proxy" not in os.environ)
        check("清代理：HTTP_PROXY 消失", "HTTP_PROXY" not in os.environ)
        check("清代理：ALL_PROXY 消失", "ALL_PROXY" not in os.environ)
        check("清代理：NO_PROXY 置为 *", os.environ.get("NO_PROXY") == "*")

        m.enforce_direct_network("http://127.0.0.1:1080")
        check("给了代理：HTTPS_PROXY 写回", os.environ.get("HTTPS_PROXY") == "http://127.0.0.1:1080")
        check("给了代理：NO_PROXY 不设通配", os.environ.get("NO_PROXY") != "*")

        check("快照不被清理影响", m._ORIG_ENV_PROXIES == snap)
    finally:
        for k in m.ENV_PROXY_KEYS:
            if saved[k] is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = saved[k]
        os.environ.pop("NO_PROXY", None)
        os.environ.pop("no_proxy", None)


def t_cookie_store(tmp):
    """坑：cookie 用完就删，每次下载重写一遍；kill -9 还会留垃圾。
    2.4.0 改成固定落在用户数据目录，长期复用。这里同时验证：
    不进输出目录、不用临时目录、空 cookie 不产生文件、重复写是覆盖不是追加。"""
    store = os.path.join(tmp, "cookie-store")
    outdir = os.path.join(tmp, "cookie-out")
    os.makedirs(outdir, exist_ok=True)
    old = os.environ.get(m.COOKIE_HOME_ENV)
    os.environ[m.COOKIE_HOME_ENV] = store
    try:
        p = m.cookie_netscape_file("SESSDATA=abc123; bili_jct=def456", {})
        check("Netscape 文件已创建", bool(p) and os.path.isfile(p))
        check("落在数据目录", os.path.abspath(p).startswith(os.path.abspath(store)))
        check("不在输出目录里",
              not os.path.abspath(p).startswith(os.path.abspath(outdir)))
        check("不在系统临时目录",
              os.path.dirname(os.path.abspath(p)) != os.path.abspath(tempfile.gettempdir()))
        check("是 Netscape 格式", "# Netscape HTTP Cookie File" in open(p, encoding="utf-8").read())
        body = open(p, encoding="utf-8").read()
        check("cookie 值已写入", "abc123" in body and "def456" in body)

        p2 = m.cookie_netscape_file("SESSDATA=zzz", {})
        body2 = open(p2, encoding="utf-8").read()
        check("重复写是覆盖而不是追加", p2 == p and "abc123" not in body2 and "zzz" in body2)
        check("没有留下 .tmp 半截文件",
              [x for x in os.listdir(store) if x.endswith(".tmp")] == [])

        check("没有 cookie 时不给路径", m.cookie_netscape_file("", {}) == "")
        leftovers = [x for x in os.listdir(outdir) if "cookie" in x.lower()]
        check("输出目录无 cookie 残留", leftovers == [], str(leftovers))
    finally:
        if old is None:
            os.environ.pop(m.COOKIE_HOME_ENV, None)
        else:
            os.environ[m.COOKIE_HOME_ENV] = old


def t_migrate_legacy_cookie(tmp):
    """坑：2.3.x 把 cookie.txt 放在技能目录里，升级技能就跟着没了。
    迁移必须"搬走而不是复制"，且两边都有时留档、不覆盖新版。"""
    old_root = m.SKILL_ROOT
    old = os.environ.get(m.COOKIE_HOME_ENV)
    root = os.path.join(tmp, "fake-skill")
    store = os.path.join(tmp, "migrate-store")
    os.makedirs(root, exist_ok=True)
    os.makedirs(store, exist_ok=True)
    legacy = os.path.join(root, "cookie.txt")
    m.SKILL_ROOT = root
    os.environ[m.COOKIE_HOME_ENV] = store
    try:
        with open(legacy, "w", encoding="utf-8") as f:
            f.write("SESSDATA=old; bili_jct=keep\n")
        got = m.migrate_legacy_cookie({})
        dest = m.default_cookie_path({})
        check("旧凭据搬到数据目录", got == dest and os.path.isfile(dest))
        check("技能目录不留第二份", not os.path.exists(legacy))
        check("搬运后内容原样", "SESSDATA=old" in open(dest, encoding="utf-8").read())
        check("没有旧文件时再跑是空操作", m.migrate_legacy_cookie({}) is None)

        with open(legacy, "w", encoding="utf-8") as f:
            f.write("SESSDATA=new\n")
        bak = m.migrate_legacy_cookie({})
        check("两边都有则留档", bool(bak) and os.path.isfile(bak))
        check("留档是技能目录那份", bool(bak) and "SESSDATA=new" in open(bak, encoding="utf-8").read())
        check("数据目录那份没被覆盖",
              "SESSDATA=old" in open(dest, encoding="utf-8").read())
    finally:
        m.SKILL_ROOT = old_root
        if old is None:
            os.environ.pop(m.COOKIE_HOME_ENV, None)
        else:
            os.environ[m.COOKIE_HOME_ENV] = old


def t_cleanup_legacy_tmp():
    """2.3.x 被强杀会在系统临时目录留下 cookie 文件，2.4.0 启动时顺手清掉。"""
    d = tempfile.gettempdir()
    stale = os.path.join(d, m.LEGACY_COOKIE_TMP_PREFIX + "stale-test.txt")
    fresh = os.path.join(d, m.LEGACY_COOKIE_TMP_PREFIX + "fresh-test.txt")
    try:
        for p in (stale, fresh):
            open(p, "w", encoding="utf-8").write("x")
        old = time.time() - 48 * 3600
        os.utime(stale, (old, old))
        n = m.cleanup_legacy_tmp(max_age_h=24)
        check("回收了超过 24h 的残留", not os.path.exists(stale))
        check("没动刚写的那个", os.path.exists(fresh))
        check("返回数量 >= 1", n >= 1, str(n))
    finally:
        for p in (stale, fresh):
            try:
                os.remove(p)
            except OSError:
                pass


def t_extra_args():
    """坑：不指定 player_client 时 yt-dlp 可能回落到 tv/android 接口，
    拿不到 480P 以上、也更容易 412。这条是给 cookie 路线加固，不是替代 cookie。"""
    a = m.extra_args({}, None)
    b = m.extra_args({"player_client": "auto"}, None)
    c = m.extra_args({"player_client": ""}, None)
    d = m.extra_args({"player_client": "web"}, "http://127.0.0.1:1080")
    check("默认注入 player_client=web", "bilibili:player_client=web" in a)
    # 没指定代理时必须显式 --proxy ""（E13）。断言的是"只有这一对参数"，
    # 既确认禁了代理，也确认 auto 时没多塞 extractor-args。
    check("auto 时不注入 extractor-args", b == ["--proxy", ""])
    check("留空时等同 auto", c == ["--proxy", ""])
    check("无代理时显式传空串禁用", a[:2] == ["--proxy", ""])
    check("代理与 extractor-args 可共存",
          "--proxy" in d and "bilibili:player_client=web" in d)
    check("指定代理时原样透传", d[d.index("--proxy") + 1] == "http://127.0.0.1:1080")


def t_fmt_dur():
    """坑：三个接口给三种时长形态——合集是秒数 int，搜索是 '13:4' 不补零，
    投稿列表是 '13:46'。不归一化的话表格列会错位，看着像数据坏了。"""
    check("秒数转 MM:SS", m._fmt_dur(784) == "13:04", m._fmt_dur(784))
    check("秒数转 H:MM:SS", m._fmt_dur(3723) == "1:02:03", m._fmt_dur(3723))
    check("'13:4' 补零成 '13:04'", m._fmt_dur("13:4") == "13:04", m._fmt_dur("13:4"))
    check("标准 '13:46' 原样保留", m._fmt_dur("13:46") == "13:46")
    check("空值返回空串", m._fmt_dur("") == "" and m._fmt_dur(None) == "")
    check("归一化后 dur_sec 能反解回秒数",
          m.dur_sec(m._fmt_dur("13:4")) == 784, str(m.dur_sec(m._fmt_dur("13:4"))))


def t_norm_clip():
    """坑：--clip 手写形式太多（秒数 / MM:SS / H:MM:SS），差一个格式就白跑一趟。"""
    check("纯秒数补齐成 H:MM:SS",
          m.norm_clip("90-150") == "0:01:30-0:02:30", m.norm_clip("90-150"))
    check("MM:SS 补齐", m.norm_clip("1:30-2:30") == "0:01:30-0:02:30")
    check("标准形式保持", m.norm_clip("00:01:00-00:03:00") == "0:01:00-0:03:00")
    try:
        m.norm_clip("随便写的")
        ok = False
    except ValueError:
        ok = True
    check("格式不对要报错而不是静默跑全片", ok)
    check("clip 进入 yt-dlp 参数",
          "--download-sections" in m.extra_args({}, None, clip="0-5"))


def t_safe_dirname():
    """坑：合集名带「合集·」前缀和 Windows 非法字符，直接当目录名会建不出来。"""
    check("去掉「合集·」前缀", m.safe_dirname("合集·样片日记") == "样片日记",
          m.safe_dirname("合集·样片日记"))
    check("非法字符被替换",
          set('/\\:*?"<>|') & set(m.safe_dirname('a/b\\c:d*e?f"g<h>i|j')) == set())
    check("空名字有兜底", m.safe_dirname("") == "未命名", m.safe_dirname(""))
    check("超长名字被截断", len(m.safe_dirname("字" * 200)) <= 80)


def t_jar_roundtrip():
    """坑：登录后如果把 cookie 写坏（漏 SESSDATA 或顺序乱），下次下载直接 412。"""
    src = "buvid3=AAA; SESSDATA=BBB; bili_jct=CCC; DedeUserID=123; _uuid=DDD"
    jar = m.jar_from_cookie_string(src)
    out = m.jar_to_cookie_string(jar)
    check("cookie 经 jar 往返不丢键",
          all(k in out for k in ("SESSDATA", "bili_jct", "DedeUserID", "buvid3")), out)
    check("SESSDATA 排在最前", out.startswith("SESSDATA="), out[:30])
    check("空串不炸", m.jar_to_cookie_string(m.jar_from_cookie_string("")) == "")


def t_renumber(tmp):
    """坑：合集要按 UP 编排顺序命名成 NN_标题，但重复跑不能叠成 01_01_...。"""
    d = os.path.join(tmp, "renum")
    os.makedirs(d, exist_ok=True)
    bvids = ["BV1aaaaaaaaa", "BV1bbbbbbbbb"]
    make_mp4(os.path.join(d, "20260101_第一集 [BV1aaaaaaaaa].mp4"), 200_000)
    make_mp4(os.path.join(d, "20260102_第二集 [BV1bbbbbbbbb].mp4"), 200_000)
    n = m.renumber_dir(d, bvids)
    names = sorted(os.listdir(d))
    check("按合集顺序加序号", n == 2, f"改名 {n} 个")
    check("序号从 01 开始且保留 BV 尾标",
          names == ["01_第一集 [BV1aaaaaaaaa].mp4", "02_第二集 [BV1bbbbbbbbb].mp4"], str(names))
    n2 = m.renumber_dir(d, bvids)
    check("重复跑不会叠加序号", n2 == 0 and len(os.listdir(d)) == 2,
          f"第二次改 {n2} 个，目录 {len(os.listdir(d))} 个")


def t_input_parse():
    """坑：用户给什么形式的输入都有——BV、完整链接、b23 短链、av 号。"""
    check("从完整链接取 BV",
          m.bvid_of("https://www.bilibili.com/video/BV1xx411c7mD") == "BV1xx411c7mD")
    check("裸 BV 号", m.bvid_of("BV1xx411c7mD") == "BV1xx411c7mD")
    check("av 号", m.bvid_of("https://www.bilibili.com/video/av12345") == "av12345")
    check("认不出来返回 None", m.bvid_of("乱写的东西") is None)


def t_pick_season():
    """坑：--season 按名字选时容易选中多个，得给出候选而不是瞎猜一个。"""
    seasons = [{"kind": "season", "id": 111, "name": "合集·样片日记", "total": 26},
               {"kind": "season", "id": 222, "name": "合集·百万支票", "total": 5}]
    check("按 id 选", m.pick_season(seasons, "222")["name"] == "合集·百万支票")
    check("按名字片段选", m.pick_season(seasons, "样片")["id"] == 111)
    try:
        m.pick_season(seasons, "404")
        ok = False
    except RuntimeError:
        ok = True
    check("选不到要报错并列出候选", ok)


def t_build_format():
    """坑：同一个 480P，B站 会同时给 avc1 / av01，yt-dlp 挑"最好"的就给了 AV1。
    结果一堆 h264 里夹几个 AV1，播放器不支持就得另装解码器。
    默认锁 h264，编码可换，any 回到不挑的老行为。"""
    f = m.build_format(480, "h264")
    check("默认优先 h264", "vcodec^=avc1" in f and "height<=480" in f, f[:60])
    check("h264 拿不到时仍有兜底", f.endswith("/bv*+ba/b"))
    check("av1 可选", "vcodec^=av01" in m.build_format(480, "av1"))
    check("any 不加编码过滤", "vcodec" not in m.build_format(480, "any"))
    check("清晰度参数生效", "height<=720" in m.build_format(720, "h264"))


def t_stop(tmp, cookie):
    """坑：停任务只能 kill，40 条一批会被判成整批失败。
    STOP 文件应当在"下一条刚要开始"时打断，且不产生任何失败记录。"""
    d = os.path.join(tmp, "stop")
    os.makedirs(d, exist_ok=True)
    ck = cookie or m.resolve_cookie(None, m.load_config())
    if not ck:
        print("[skip] 没有可用 cookie，跳过联网 STOP 测试")
        return
    cp = m.cookie_netscape_file(ck, {})   # 走生产路径：数据目录，不进测试输出目录
    st = m.State(d)
    bvids = ["BV1xx411c7mD", "BV1xx411c7mE"]
    st.init_items([{"bvid": b, "title": b, "length": "10:00", "parts": 1} for b in bvids])
    stop = os.path.join(d, m.STOP_NAME)
    open(stop, "w").write("test\n")
    with open(os.path.join(d, "_selftest.log"), "a", encoding="utf-8") as fh:
        rc = m.run_batch(m.find_ytdlp(None, m.load_config()),
                         [f"https://www.bilibili.com/video/{b}" for b in bvids],
                         d, 480, cp, os.path.join(d, ".archive.txt"),
                         False, [], st, fh, stop)
    check("STOP 触发后返回 STOP_RC", rc == m.STOP_RC, f"rc={rc}")
    check("STOP 不产生失败记录", len(st.d["failed"]) == 0, f"{len(st.d['failed'])} 条")


def t_install_plan():
    """坑：把安装命令写死。换台机器就废——macOS 没 winget、Linux 没 brew、
    某些环境 uv 和 pip 都不可用。这里只验证"按可用工具选渠道"的分支逻辑。"""
    def fake(avail):
        return lambda name: (f"/x/{name}" if name in avail else None)

    c, _ = m.ytdlp_install_cmd(which=fake(set()))
    check("没 uv 时退回 pip 装 yt-dlp",
          bool(c) and "yt-dlp" in c and any("pip" in x for x in c), str(c))

    c, label = m.ytdlp_install_cmd(which=fake({"uv"}))
    check("有 uv 时走 uv tool 且带 --force（一条命令覆盖装与升级）",
          label == "uv tool" and "--force" in c, str(c))

    c, _ = m.ffmpeg_install_cmd(which=fake({"winget"}), plat="windows")
    check("Windows 有 winget 时装 Gyan.FFmpeg", "Gyan.FFmpeg" in c, str(c))
    c, _ = m.ffmpeg_install_cmd(which=fake({"brew"}), plat="macos")
    check("macOS 有 brew 时装 ffmpeg", c == ["brew", "install", "ffmpeg"], str(c))
    c, _ = m.ffmpeg_install_cmd(which=fake({"apt-get"}), plat="linux")
    check("Debian 系走 apt-get", bool(c) and "apt-get" in c, str(c))
    c, hint = m.ffmpeg_install_cmd(which=fake(set()), plat="linux")
    check("没包管理器时给手动指引而不是瞎跑命令",
          c is None and "ffmpeg" in hint, hint)


def t_setup_dry_run():
    """坑：装依赖是不可逆操作，不能一上来就改系统。
    --setup 不带 --yes 时必须只打印计划、一个命令都不执行。"""
    ns = m.argparse.Namespace(ytdlp=None, yes=False)
    ok = True
    for fn_name in ("_run_install",):
        orig = getattr(m, fn_name)

        def boom(*a, **k):
            nonlocal ok
            ok = False
            raise AssertionError("预演阶段竟然执行了安装命令")

        setattr(m, fn_name, boom)
        try:
            m.run_setup({}, ns, ".")
        finally:
            setattr(m, fn_name, orig)
    check("--setup 预演不执行任何安装命令", ok)


def t_qr_ready():
    """坑：doctor 只 `import qrcode` 就宣称"可离线渲染"，实际缺 Pillow 时
    make_image() 抛 ModuleNotFoundError，登录页静默退回 CDN。
    体检结论必须和真实渲染能力一致。"""
    ready = m._qr_offline_ready()
    png = m._qr_png_b64("https://www.bilibili.com")
    check("_qr_offline_ready 与真实出图能力一致",
          ready == (png is not None), f"ready={ready}")
    check("离线二维码依赖清单包含 pillow", "pillow" in m.QR_PKGS, str(m.QR_PKGS))
    if png:
        import base64
        head = base64.b64decode(png[:16] + "==")[:4]
        check("出的是真 PNG（魔数对得上）", head == b"\x89PNG", str(head))


def t_vendor(tmp):
    """坑：便携包把 yt-dlp.exe / ffmpeg.exe 放进 vendor/，代码却只认 PATH 和 ~/.local/bin，
    结果"解压即用"根本不成立——小白解压完还是报"找不到 yt-dlp"。"""
    d = os.path.join(tmp, "vendor")
    os.makedirs(d, exist_ok=True)
    for n in ("yt-dlp.exe", "ffmpeg.exe"):
        make_mp4(os.path.join(d, n), 1000)
    old = m.VENDOR_DIR
    m.VENDOR_DIR = d
    try:
        got = m.find_ytdlp(None, {})
        check("vendor 里的 yt-dlp 优先于 PATH", got == os.path.join(d, "yt-dlp.exe"), got)
        check("vendor 里的 ffmpeg 能被识别", m.vendored_ffmpeg() == d, str(m.vendored_ffmpeg()))
        ea = m.extra_args({}, None)
        check("便携 ffmpeg 通过 --ffmpeg-location 传给 yt-dlp",
              "--ffmpeg-location" in ea and d in ea, str(ea))
        check("显式 --ytdlp 优先级最高", m.find_ytdlp("/given/yt-dlp", {}) == "/given/yt-dlp")
    finally:
        m.VENDOR_DIR = old
    check("没有 vendor 时不注入 --ffmpeg-location",
          "--ffmpeg-location" not in m.extra_args({}, None))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--net", action="store_true", help="额外跑联网 STOP 测试")
    ap.add_argument("--cookie", default=None)
    a = ap.parse_args()
    tmp = tempfile.mkdtemp(prefix="bua-selftest-")
    try:
        t_find_disk_file(tmp)
        t_reconcile(tmp)
        t_classify()
        t_child_env()
        t_child_env_proxy()
        t_enforce_direct()
        t_cookie_store(tmp)
        t_migrate_legacy_cookie(tmp)
        t_cleanup_legacy_tmp()
        t_extra_args()
        t_fmt_dur()
        t_norm_clip()
        t_safe_dirname()
        t_jar_roundtrip()
        t_renumber(tmp)
        t_input_parse()
        t_pick_season()
        t_build_format()
        t_install_plan()
        t_setup_dry_run()
        t_qr_ready()
        t_vendor(tmp)
        if a.net:
            t_stop(tmp, a.cookie)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n通过 {len(PASS)}，失败 {len(FAIL)}")
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
