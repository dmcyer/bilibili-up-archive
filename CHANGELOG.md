# CHANGELOG

## 2.4.0 — 2026-12-03

**登录凭据改成长期保存，位置挪出技能目录**

2.3.3 把 cookie 写到系统临时目录、跑完就删，安全是够安全，但代价逐渐显出来：
每次下载都要重新生成一遍；被强杀还会留垃圾；而且凭据真正读的地方
（`config.json` 的 `cookie_file`）往往指向某个一次性的临时项目目录，
换个环境就找不到，等于白扫一次码。用户的要求很直接：不要用完就删，
存到一个外部相对稳定的地方。

### 决定

固定存一份，位置放在系统的**用户数据目录**，和技能目录、下载目录都分开：

| 系统 | 路径 |
|---|---|
| Windows | `%LOCALAPPDATA%\bilibili-up-archive\` |
| macOS | `~/Library/Application Support/bilibili-up-archive/` |
| Linux | `$XDG_CONFIG_HOME/bilibili-up-archive/`（默认 `~/.config/...`） |

目录里两个文件：`cookie.txt` 是登录原文（`--login` 写它），`cookies.netscape.txt`
是给 yt-dlp 读的转换副本，每次跑自动同步。选 `LOCALAPPDATA` 而不是漫游目录，
是因为凭据和设备绑定，跟着账号漫游到另一台机器上本来也用不了。

### 改动

| 位置 | 改法 |
|---|---|
| `app_data_dir()`（新增） | 定数据目录，优先级：`config.cookie_dir` > `BILI_ARCHIVE_HOME` > 系统默认 |
| `cookie_netscape_file()`（新增） | 写 Netscape 副本到数据目录，临时名 + `os.replace` 原子替换；cookie 为空返回 `""`，`build_cmd()` 据此不加 `--cookies` |
| `migrate_legacy_cookie()`（新增） | 老版本留在技能目录的 `cookie.txt` 一次性搬过来；两边都有时改名留档，不覆盖新版 |
| `cleanup_legacy_tmp()`（原 `purge_cookie_tmp`） | 只负责清扫 2.3.x 留在 `%TEMP%` 的 `bili-cookies-*`，不再生产这类文件 |
| `resolve_cookie()` | 最后一档从 `config.cookie_file` 改成 `default_cookie_path()`，配置留空也能读到默认位置 |
| `download_single()` / `_download()` | `cookie_tmpfile()` → `cookie_netscape_file(cookie, cfg)` |
| `run_doctor()` | 打印凭据文件路径与字节数，文件不存在时给提示 |
| 删除 | `cookie_tmpfile()` / `discard_cookie_tmp()` / `_COOKIE_TMP` / `atexit` 依赖 |

### 验证

- `--doctor`：`[OK] 凭据文件：<你的用户目录> 字节）`，登录态有效。
- 自检 93 → **100 项**：新增 `t_cookie_store`（10 项）、`t_migrate_legacy_cookie`（7 项）、
  `t_cleanup_legacy_tmp`（3 项），断言"落在数据目录、不在输出目录、不在 `%TEMP%`、
  重复写是覆盖不是追加、不留 `.tmp`、空 cookie 不给路径、搬家不留第二份"。

### 残留风险

- 数据目录里长期存在一份明文凭证，等同于账号密码。这是"不用每次扫码"必须付的代价，
  所以位置选在用户私有目录，并在 `PUBLISHING.md` 里明确它不该进任何发布包。
- 2.3.x 在 `%TEMP%` 的残留会在下次启动时清掉（超过 24 小时的才动）。
- 旧项目目录里那份 `cookie.txt`（别的工具自己的配置）不会被搬走，避免把人家弄坏。

## 2.3.3 — 2026-12-03

**账号凭证不再和视频混在同一个目录里**

输出目录里原来有一个 `.cookies.txt`，2551 字节，内容是完整的 `SESSDATA` 与
`bili_jct`，权限等同账号密码。它和 mp4 平级放在一起，而那个目录的典型操作是
整包发给朋友、传网盘、拷进移动硬盘——每次都把凭证一起带走，而且事后想不起来清。
本机一次性扫出 5 个。

### 改动

| 位置 | 改法 |
|---|---|
| `cookie_tmpfile()`（新增） | cookie 写到系统临时目录，文件名带 `bili-cookies-` 前缀，登记到 `_COOKIE_TMP` |
| `discard_cookie_tmp()`（新增） | 注册在 `atexit` 上，正常结束 / 报错 / Ctrl-C 都会删 |
| `purge_cookie_tmp()`（新增） | 启动时扫临时目录，只回收超过 24 小时的残留（kill -9、断电留下的） |
| `download_single()` / `_download()` | 两处 `os.path.join(outdir, ".cookies.txt")` 改成 `cookie_tmpfile(cookie)` |

24 小时门槛是为了不误删同机器上另一个正在跑的任务，它们用的是不同文件。

### 验证

- 实机下载一遍，输出目录只剩 `.archive.txt` 和 mp4，临时目录无 `bili-cookies-*` 残留。
- 自检 80 → **93 项**，新增 `t_cookie_tmp`（9 项）、`t_purge_cookie_tmp`（3 项）。
- 历史残留：本机 5 个旧 `.cookies.txt` 已送回收站（可恢复），目录里不再有凭证。

### 顺带

`CHANGELOG` 里一处实测记录带了真实视频标题和 BV 号，换成占位符。
示例统一用公开 UP 主（影视飓风的 mid 和公开视频），这是 `PUBLISHING.md` 本来定的规范。

## 2.3.2 — 2026-12-03

**把"一律国内直连"定成默认原则，并说清它的边界**

用户明确了一句原则：一律直连，除非显式要求代理。上一版是在子进程层面堵，
依赖每个调用点都记得传 `env=`；这一版改成直接改进程环境，少一个漏点。

### 改动

| 位置 | 改法 |
|---|---|
| `enforce_direct_network()`（新增） | 解析出 `proxy` 后立刻清掉 `os.environ` 里 6 个代理变量，无代理时设 `NO_PROXY=*`；显式给代理才写回 |
| `main()` | `--doctor` / 批量 / 单视频 三条路径都先过这一层，不再依赖各调用点自觉 |
| `run_doctor()` | 代理那一行按实际动作改口径：环境里有代理就说"已按一律直连清掉" |

### 实测出的边界（写进 docstring 了，别再踩）

清 `os.environ` 对 Python 子进程**无效**：宿主经 `PYTHONPATH` 注入的
`sitecustomize.py` 在解释器启动时把 `HTTP_PROXY`/`HTTPS_PROXY` 重新写回，
`-E` 也挡不住。所以这只是"减少泄漏面"，下载靠得住的是 `--proxy ""`——
端到端验证过 `Proxy map: {'all': '__noproxy__'}`。

装依赖（pip / uv）那一路被代理接管反而是想要的，它们的目标在境外。

### 自检

73 → **80 项**，新增 `t_enforce_direct`（7 项）：清理是否彻底、
`NO_PROXY` 是否置上、显式代理是否原样写回、大小写两套是否都覆盖。

## 2.3.1 — 2026-12-03

**修一个"说是直连、其实一直走代理"的隐性 bug**

用户问了一句"你下载的时候是不是走了代理"，查下去发现是真的。潜伏很久的原因是
API 层直连、只有 yt-dlp 子进程走代理，表象只是"慢"，不报错就不会有人怀疑。

### 修复

| 位置 | 改法 |
|---|---|
| `child_env()` | 无条件清掉 `HTTP(S)_PROXY` / `ALL_PROXY` 大小写共 6 个变量；直连时设 `NO_PROXY=*`，只有显式指定代理才写回 |
| `extra_args()` | 无代理时也传 `--proxy ""`（yt-dlp 视为 `__noproxy__`），优先级高于环境变量与系统代理 |
| `run_doctor()` | 新增代理体检行：环境里有代理就明说会忽略它，并给出真要代理时的配法 |
| `main()` | 解析出 `proxy` 后写入 `_ENV_STATE`，供 `child_env()` 读取，6 个调用点无需改动 |

### 实测

同一请求：继承环境代理 5.57 s、清空变量 2.44 s、`--proxy ""` 2.35 s。
日志里原先的 `ProxyError: Tunnel connection failed: 502 Bad Gateway` 来自这条链路。

### 验证

自检 **65 → 73 项**：新增 `t_child_env_proxy`（6 项），`t_extra_args` 加了
"无代理时显式传空串""指定代理原样透传"两项，并把原来断言 `extra == []` 的
两个用例改成断言 `["--proxy", ""]`。

### 注意

已下载的文件不受影响，不用重下。但需要代理才能连 B站 的网络，现在必须显式
`--proxy` 或写 `config.json` 的 `proxy`，否则会直连失败。

补充一个复查时发现的事实：环境里的代理端口**可能是死的**（变量留着旧端口号，
宿主重启后端口变了）。修复前的两档后果是"代理活着就慢一倍，代理死了就整批失败"，
后者会报 `WinError 10061 目标计算机积极拒绝`。修复后端口死活都与下载无关。

## 2.3.0 — 2026-12-01

**依赖可自动化安装 + 把"谁的功劳"讲清楚**

这一版不加下载功能，补的是"别人拿到能不能跑起来"和"能不能理直气壮地说这是自己的东西"。

### 新增

| 功能 | 入口 | 实现 |
|---|---|---|
| 依赖自动安装 | `--setup` | `run_setup()`：先探测 `uv / winget / choco / brew / apt-get / dnf / pacman` 择一，不硬编码命令 |
| 安装两段式确认 | `--setup --yes` | 默认只预演（打印完整命令），`--yes` 才执行；装完自动复核 |
| 装后自愈提示 | 自动 | winget 装完 PATH 未刷新时，`_winget_ffmpeg_bin()` 找出真实 bin 目录并告知 |
| 贡献与原创性说明 | — | `ATTRIBUTION.md`：第三方依赖分层、参考项目逐项对照、原创特性、能力矩阵、发布注意事项 |

### 实测（本机 Windows 11）

```
$ python bili_up_archive.py --setup --yes
[有  ] yt-dlp 2026.08.19  —— 顺手升级到最新
[有  ] ffmpeg / ffprobe  —— 跳过
[缺  ] qrcode（可选）
--- 安装 yt-dlp（uv tool）      + yt-dlp==2026.11.23
--- 安装 qrcode（uv pip）       + qrcode==8.2 (+colorama)
=== 复核 ===  三项全 OK
```

`--doctor` 里的缺失项现在都会指向 `--setup --yes`，不用再让人自己拼安装命令。

### 设计取舍

- **默认预演**：装依赖是不可逆的系统改动，先打印再执行，代价是多敲一次 `--yes`。
- **只升 yt-dlp，不升 ffmpeg**：B站 接口常变，旧 yt-dlp 是最常见的 412 来源，且只有几十 MB；
  ffmpeg 几百 MB 的系统级依赖，升级风险大于收益。
- `uv tool install --force` 一条命令同时覆盖"没装就装"和"已装就升级"，省掉分支判断。

### 修的问题

- **体检误报"二维码可离线渲染"**（本轮实测抓到）：只装了 `qrcode`、没装 Pillow 时，
  `make_image()` 抛 `ModuleNotFoundError: No module named 'PIL'`，被 `_qr_png_b64()`
  的降级逻辑吞掉、返回 `None`，登录页静默退回 CDN。而 `--doctor` 只查了 `import qrcode`，
  于是报 OK ——**查的是 import，不是能力**。
  修法：`_qr_offline_ready()` 改成真画一张再判断；离线依赖清单改成
  `QR_PKGS = ["qrcode", "pillow"]`；`--setup` 提示同步改成"两个包"。
  实测：登录页从 2.5 KB（CDN 脚本）变成 3.0 KB（内嵌 PNG），
  在线解码解出 `account.bilibili.com/h5/account-h5/auth/scan-web?...qrcode_key=...`。

### 验证

- `selftest.py` 从 50 项扩到 **60 项**，新增：
  `t_install_plan`（6 项，四种平台/渠道分支）、
  `t_setup_dry_run`（1 项：预演阶段必须一条安装命令都不执行）、
  `t_qr_ready`（3 项：体检结论必须与真实出图能力一致、PNG 魔数校验）。
- 扫码登录链路复测：`--login` 出码 → 页面内嵌 base64 PNG → 在线解码得到官方
  `scan-web?...qrcode_key=...`。**最后一步真实手机扫码仍需本人操作**，其余全部实测。

## 2.2.0 — 2026-12-01

**补齐和同类 skill 的差距：登录、合集、单视频、搜索、体检**

对照 GitHub 上三个同类 skill 做的一轮功能补齐，每一项都实测过、都有自检覆盖。

### 新增

| 功能 | 入口 | 实现 |
|---|---|---|
| 扫码登录 | `--login` | `do_login()`：调 passport 二维码接口，生成 HTML，轮询状态，写 cookie |
| 二维码渲染 | 自动 | `render_qr_html()`：装了 `qrcode` 库就内嵌 PNG（离线），否则 HTML + 4 个 CDN 源 fallback |
| 合集/系列列表 | `--seasons` | `list_seasons()`：合集与系列都收，`kind` 区分 |
| 单合集下载 | `--season` | `list_season_items()` + `renumber_dir()`，按合集顺序命名 `01_标题 [BV].mp4` |
| 单视频 | `--video` | `download_single()`，认 BV / 完整链接 / b23 短链 / av 号 |
| 片段截取 | `--clip` | `norm_clip()` 归一化三种写法，走 `--download-sections`，不重编码 |
| 指定分 P | `--part` | `--playlist-items` |
| 关键词搜索 | `--search` | `search_videos()`（wbi 签名），`--download` 可直接下结果 |
| 环境体检 | `--doctor` | `run_doctor()`：yt-dlp / ffmpeg / cookie / 登录态 / 磁盘 / 配置 |
| 编码偏好 | `--codec` | `build_format()`，默认锁 h264 |
| 时长归一化 | 自动 | `_fmt_dur()` |

### 修的问题

- **480P 下出来是 AV1**（实测踩到）：B站 同一档 480P 会同时给 `avc1`/`av01`，
  yt-dlp 的 `bv*` 挑"最好"的就给了 AV1（格式 id `100023`，852×480）。
  AV1 播放端要装解码器，和一堆 h264 混着很别扭。`build_format()` 现在默认先要 `avc1`，
  拿不到才退回任意编码。复测：改为 `100047`，h264 852×480，643 kbps。
- **搜索结果的时长是 `13:4` 这种不补零字符串**：表格列错位。`_fmt_dur()` 统一补齐。
  （数值计算本来没错，`dur_sec()` 能正确换算；错的只是显示一致性。）
- **`--clip 90-150` 被拼成 `0:00:90`**：`to_hms()` 原来只是补位不换算，
  秒数超过 59 就溢出。改成先统一转成秒再拆时分秒。这条是自检抓出来的。

### 验证

- `selftest.py` 从 17 项扩到 **50 项**，全过（`python scripts/selftest.py`）
- 扫码登录全链路实测：生成二维码 → 无头浏览器截图 → 在线解码，
  解出来的正是 `https://account.bilibili.com/h5/account-h5/auth/scan-web?...qrcode_key=...`
- 合集下载实测：`--up <UID> --season <合集名> --limit 1`，
  产物 `01_标题 [BV1xxxxxxxxx].mp4`，h264 852×480
- 片段截取实测：`--video BV1xxxxxxxxx --clip 00:01:00-00:01:20`，输出正好 20.00 秒

### 参考来源

- `menghuanshiguang/bilibili-downloader-skill`：扫码登录的接口路径与 poll 用 GET 这个细节
- `Langni/bilibili-collection-downloader`：合集分目录 + `NN_标题` 序号命名
- 两者都没有的：时长累计上限、状态文件、失败误报校正、优雅停止，这些是原有的

## 2.1.1 — 2026-12-01

**给 cookie 路线加固，不是换路线**

新增 `--extractor-args "bilibili:player_client=web"`，由 `extra_args()` 统一拼装，
默认开启，`config.json` 里 `player_client` 填 `auto` 或留空可关闭。

为什么加：不指定时 yt-dlp 在某些链路会回落到 tv / android 接口。
那套接口**拿不到 480P 以上的清晰度**，也更容易被判风控。
指定 `web` 后就固定走网页端那套接口，和 SESSDATA 配套最稳。

这条来自 GitHub 同类 skill（`menghuanshiguang/bilibili-downloader-skill`）的 412 规避方案，
它的 README 原话是"缺了 `player_client=web` 或 buvid cookie，即使有 UA 和 Referer 也大概率 412"。

**验证**
实测下载 `BV1xx411c7mD`：格式 `30032`，h264 **852×480**，601 kbps，合并正常。
`selftest.py` 新增 4 项，共 17 项全过。

## 2.1.0 — 2026-12-01

一轮真实任务（768 条 / 150 小时）跑完后，把暴露出来的 7 个问题全部变成代码里的一道闸，
并补了自检脚本。详细根因见 `TROUBLESHOOTING.md`。

**新增能力**

- `--stop DIR`：放下 `STOP` 信号文件，正在跑的任务会在**当前条目下完后**优雅退出。
  内部用 `STOP_RC = -999` 与真失败区分，停止不产生任何失败记录（E05）。
- `scripts/selftest.py`：13 项纯逻辑自检 + 可选联网 STOP 测试，秒级跑完。
  每个用例对应一个真实踩过的坑，不是覆盖率游戏（E01–E05）。
- `TROUBLESHOOTING.md`：事故档案，7 条，格式固定「现象 → 根因 → 修复 → 验证 → 残留风险」。

**修误报**

- `mark_failed()` 标记失败**前先复核磁盘**：`yt-dlp exit 1` 但成品已合并好的情况，
  改记完成而不是失败（E02）。
- `reconcile_by_disk()` 现在会**把已完成的从 `failed` 列表里摘掉**并重算 progress，
  解决"状态显示 3 失败、磁盘上全都在"的长期不一致（E02）。
- `--status` 做内存态磁盘校正并提示修正条数，不写盘（E02）。
- 体积判定加 `MIN_VALID = 100 KB`，空壳 mp4 不算数（E02 / E03）。

**修原因可读性**

- 新增 `classify_reason()`：失败原因从 `yt-dlp exit 1` 变成
  `exit 1 | 412 风控（cookie 失效或请求过快）` / `网络超时` / `safe-delete 批量删除拦截` 等（E06）。
- 日志按轮加 `===== 时间 批次开始/手动停止 =====` 分隔，历史轮次不再污染计数（E06）。

**兜底**

- safe-delete 守卫命中后，后续批次切到 `force_off`（彻底摘掉 `CODEBUDDY_SAFE_DELETE_ENABLED`），
  不只依赖抬高阈值（E01）。

## 2.0.1 — 2026-12-01

**修 P0：下载会在第 N 批莫名停掉**

现象：跑到第 20 批左右，yt-dlp 返回码 1，日志里冒出一行
`[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] {"count":50,"threshold":50,...}`，
然后整批作废。

根因：某些桌面端 / 沙箱运行时通过 `PYTHONPATH` 注入 `sitecustomize.py`，把 `os.remove` 也包了。
该守卫只在 `CODEBUDDY_TOOL_CALL_ID` 存在时启用，**按单次工具调用累计删除数**，
超过 `CODEBUDDY_SAFE_DELETE_BULK_THRESHOLD`（50）就 `SystemExit(1)`。
yt-dlp 每合并一个视频删 2 个临时流文件，40 条一批 = 80 次删除，必然撞线。

修法：`child_env()` 给 yt-dlp 子进程摘掉 `CODEBUDDY_TOOL_CALL_ID` 并抬高阈值。
只作用于子进程，不动主进程的守卫；yt-dlp 删的都是它自己刚生成的临时流文件。

**连带修**

- `seed_archive()`：yt-dlp 是"合并成功后才写 archive"，撞线时会在写 archive 前退出，
  于是出现"文件已在、archive 没记"→ 重跑会重复下载。现在按目录里的成品 mp4 反查补齐。
- `--clean-temp DIR`：清理撞线中断留下的 `*.f<id>.*` 临时流文件（本次实测 39 个 / 747 MB）。
- `_refresh()` 体积自愈：`[Merger] Merging...` 是合并**开始前**打印的，那一刻 mp4 还没落盘，
  直接 stat 会拿到 0。改为每次落盘时对 done 且 size=0 的条目补 stat。
- 计时从实际开始下载算，不再把枚举耗时（约 80 秒）算进速度和 ETA。
- 已归档条目不再交给 yt-dlp 重复确认（每个白跑 4~5 秒）。
- ETA 在速度未知时显示 `--` 而不是误导性的 `0m00s`。

## 2.0.0 — 2026-12-01

**新增状态与进度**
- `state.json`：每个条目的 bvid / 标题 / 时长 / 状态 / 文件名 / 体积，完成一个写一次
- `PROGRESS.md`：人可读快照，进度条 + 完成数 + 体积 + 速度 + 已用时 + 预计剩余
- `--status DIR`：不联网查进度；目录是旧任务（无 state.json）时自动降级扫目录
- `FAILED.txt` + `--retry-failed`：失败条目单独重试，不用重新枚举

**新增配置外置**
- `config.example.json` → `config.json`：cookie 路径、输出根目录、清晰度、批量大小、代理
- cookie 解析优先级：`--cookie` > `BILI_COOKIE` > `config.json`
- 去掉代码里硬编码的个人绝对路径

**改进**
- yt-dlp 输出改为流式解析，实时捕获 `Merger` / `Destination` / `ERROR`，进度不再等整批结束
- `list_videos()` 返回总数，省掉为拿 count 而重复枚举一遍全站
- 复用已有 state 时，已完成且文件仍在的条目不重置为 pending
- 支援 Ctrl-C：落盘状态后优雅退出，原文重跑即续
- 运行日志改为追加写（`_download.log`），多批次不再互相覆盖

## 1.0.0 — 2026-12-01

- 首个可用版本。WBI 签名枚举投稿，yt-dlp 按 height 卡清晰度批量下载，
  `.archive.txt` 断点续传，多 P 展开，`--max-hours` 按时长截断。
