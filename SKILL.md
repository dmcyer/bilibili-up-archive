---
name: bilibili-up-archive
description: >-
  B站 归档工具：扫码登录、把一个 UP 主的投稿批量缓存到本地（按发布时间从新到旧、
  清晰度上限默认 480P、断点续传、多 P 展开），按合集分目录并按顺序编号，
  也能下单个视频、只截取其中一段、按关键词搜索后直接下载。
  支持 UP 主名 / UID / 空间页链接 / b23.tv 短链 / BV 号。
  触发词：缓存这个 UP 的所有视频、把这个 UP 主视频全下下来、批量下载 UP 主投稿、
  UP 主 480P 全量、按时间下前 N 小时、下某个合集、下载这个视频的第 10 到 20 分钟、
  扫 B站 二维码登录、B站 cookie 过期了。
  不适用：番剧/课程（走 BiliBiliBangumi/Cheese）、只取元数据不下载（用 --list-only）。
agent_created: true
---

# B站 归档工具

一个 UP 主动辄几千个投稿，网页端一个个点不现实。这套工具干的事：
**扫码登录 → 枚举清单 → 按清晰度上限批量下 → 断点续传 → 完事给一份归档台账**。

## 它能做什么

| 能力 | 命令 |
|---|---|
| 扫码登录，cookie 自动落盘 | `--login` |
| UP 主全量投稿 | `--up <名字/UID/链接>` |
| 列出该 UP 的合集与系列 | `--up <x> --seasons` |
| 下某个合集（分目录 + 顺序编号） | `--up <x> --season <id或名字>` |
| 单个视频 | `--video BV1xxxxxxxxx` |
| 只截视频里的一段 | `--video BV... --clip 00:01:00-00:03:00` |
| 多 P 只下第 N P | `--video BV... --part 3` |
| 关键词搜索（可顺手下载） | `--search "关键词"` / 加 `--download` |
| 环境体检 | `--doctor` |
| 看进度 / 中途停 / 清临时文件 | `--status` / `--stop` / `--clean-temp` |

## 为什么不直接用 you-get

`you-get` 对 B站 的空间页/分P支持一直不稳定，2023 年后基本没跟 B站 的接口变动。
`yt-dlp` 内置专门的 `BilibiliSpaceVideo` 提取器，能直接吃
`https://space.bilibili.com/<mid>/video`，且活跃维护。
所以这个 skill 用 yt-dlp 当引擎——功能等价，稳定性高一个量级。

## 前置条件

1. **yt-dlp**：默认找 `~/.local/bin/yt-dlp.exe`，没有就 `uv tool install --force yt-dlp`。
2. **ffmpeg**：B站 480P 及以上是 DASH 音视频分离流，必须 ffmpeg 合并。
   合并走 `-c copy`（不转码），CPU/内存开销极低，不需要 GPU。
3. **B站 cookie（带 SESSDATA）**：空间接口对未登录请求直接 412/352 拦。

**这三样都能自动装**，一条命令：

```bash
python bili_up_archive.py --setup          # 预演：只打印将执行什么，不动系统
python bili_up_archive.py --setup --yes    # 真装
```

它会先探测 `uv / winget / choco / brew / apt-get / dnf / pacman` 谁在就用谁，
缺 yt-dlp 就装、已有就顺手升级（B站 接口常变，旧版最容易吃 412），
ffmpeg 只在缺失时装（体积大不折腾升级），可选装 `qrcode` 让二维码完全离线。
装完自动复核；winget 装完 PATH 还没刷新时，会把真实 bin 目录找出来告诉你。

装完想再确认一遍就体检（只读，不改任何东西）：

```bash
python bili_up_archive.py --doctor
```

## 登录：扫码，不用装浏览器插件

cookie 过期了直接：

```bash
python bili_up_archive.py --login
```

它会生成一个二维码页面并**自动用浏览器打开**，手机 B站 App 扫一下、点确认，
cookie 就写进用户数据目录里的 `cookie.txt`（Windows 是
`%LOCALAPPDATA%\bilibili-up-archive\`，macOS 是 `~/Library/Application Support/bilibili-up-archive/`）。
这个位置和技能目录无关，升级、重装、删掉技能目录都不会丢；也可以在 `config.json`
里用 `cookie_dir` / `cookie_file` 指到别处。

- 页面是本地 HTML，二维码用 CDN 的 QRCode.js 渲染；**装了 `qrcode` + `pillow`
  （两个都要）就改成内嵌 PNG，完全离线**，体检会真画一张来确认能不能离线
- 不想自动开浏览器：`--no-browser`，它会打印页面路径
- 扫码前就超时（默认 180 秒）：`--login-timeout 300` 给多点时间
- 二维码 3 分钟有效，过期重跑一次就行

取 cookie 的优先级（从高到低）：`--cookie` > 环境变量 `BILI_COOKIE` > `config.json` 的
`cookie_file` > 用户数据目录里的 `cookie.txt`。

**cookie 是唯一的身份凭证，这个设计不改。** 扫码登录走的是 B站 官方 passport 接口，
不涉及签名破解、代理池、模拟客户端这类手段。脚本额外固定 `player_client=web`
（网页端接口），作用是避开会降档、更容易被风控的 tv/android 接口——这是给 cookie
路线加固，两者是配套关系：cookie 说"我是谁"，`player_client` 说"走哪个门"。

## 怎么跑

```bash
cd ~/.workbuddy/skills/bilibili-up-archive/scripts

# 先看清单（不下载），确认 UP 主对不对、量多大
python bili_up_archive.py --up "某UP主" --list-only

# 全量 480P，按发布时间从新到旧
python bili_up_archive.py --up <UID或空间页> --quality 480 --out "downloads"

# 只下最新的，累计视频时长封顶 150 小时
python bili_up_archive.py --up <UID或空间页> --quality 480 --max-hours 150
```

### 按合集归档

```bash
# 先看有哪些合集/系列
python bili_up_archive.py --up 946974 --seasons

# 下某一个（id 或名字片段都行）
python bili_up_archive.py --up 946974 --season 百万支票
```

合集和系列是两个东西：**合集**是 UP 自己编排的播放顺序，**系列**是旧版轻量分组，
工具两个都认。下下来会按合集内顺序命名成 `01_标题 [BV].mp4`，一个合集一个目录，
各自带独立的 `state.json`，可以单独停、单独续。

### 单视频 / 只要一段

```bash
# 整个视频
python bili_up_archive.py --video BV1xx411c7mD

# 只要 1:00 到 1:20 这 20 秒
python bili_up_archive.py --video BV1xx411c7mD --clip 00:01:00-00:01:20

# 多 P 视频只要第 3 P
python bili_up_archive.py --video BV1xx411c7mD --part 3
```

`--clip` 支持 `90-150`、`1:30-2:30`、`00:01:30-00:02:30` 三种写法。
切点是**关键帧对齐**的，可能差一两秒——换来的是不重编码，快十倍以上。

### 搜索

```bash
python bili_up_archive.py --search "关键词" --limit 5
python bili_up_archive.py --search "关键词" --limit 3 --download
```

### 参数表

| 参数 | 作用 |
|---|---|
| `--up` | UP 主名 / UID / 空间页链接（短链先解析成 mid） |
| `--season` | 只下某个合集/系列，id 或名字片段 |
| `--seasons` | 列出全部合集与系列，不下载 |
| `--video` | 单视频（BV / 链接 / b23 短链） |
| `--clip` | 只截一段，配合 `--video` |
| `--part` | 多 P 只下第 N P，配合 `--video` |
| `--search` | 搜视频并列出结果 |
| `--download` | 配合 `--search`，把结果直接下下来 |
| `--quality` | 清晰度上限 height，默认 480 |
| `--codec` | 编码偏好：`h264`（默认，兼容最好）/ `av1` / `hevc` / `any` |
| `--max-hours` | 从最新往旧累计，超时即停 |
| `--limit` | 只下最新 N 个条目（搜索模式下是结果条数） |
| `--out` | 根目录，实际写到 `<out>/<UP主名>/` |
| `--list-only` | 只打印清单，不下载 |
| `--status DIR` | 读 `state.json` 打印进度，不联网不下载 |
| `--stop DIR` | 优雅停止：当前这条下完就退，不产生失败记录 |
| `--retry-failed` | 只重跑上次失败的条目，不重新枚举 |
| `--sync-state` | 按目录里已有的文件重建 `state.json` |
| `--clean-temp DIR` | 清掉合并残留的临时流文件 |
| `--doctor` | 体检：yt-dlp / ffmpeg / cookie / 磁盘 / 配置（只读） |
| `--setup` | 装依赖：yt-dlp / ffmpeg / 可选 qrcode，默认只预演 |
| `--yes` | 配合 `--setup`，真正执行安装 |
| `--login` | 扫码登录 |
| `--proxy` | 给 API 和 yt-dlp 用的代理。不给就**强制直连**：环境里的 `HTTP(S)_PROXY` 会被清掉，并给 yt-dlp 传 `--proxy ""`。海外或内网需要代理时必须显式给 |
| `--chunk` | 每批提交给 yt-dlp 的条目数，默认 40 |

## 编码：为什么默认锁 h264

B站 同一个 480P 常常同时给 `avc1`(h264)、`av01`(AV1)、`hev1`(HEVC) 三种编码。
yt-dlp 的 `bv*` 会挑"最好"的那个，在支持 AV1 的稿子上直接给你 AV1。

AV1 确实更小更清晰，但**播放端要装解码器**，混在一堆 h264 文件里很别扭。
所以默认先要 `avc1`，拿不到再退回任意编码。想要小体积就 `--codec av1`，
想完全不挑就 `--codec any`（这是旧行为）。

## 体量估算（先算再下，别把盘塞满）

B站 480P 实测 ≈ **0.23～0.35 GB/小时**（片子码率不同，波动在这里面）。
所以 150 小时大约 35～50 GB。下之前务必对一下目标盘剩余空间，`--doctor` 会报。

清晰度对照：`16`=360P、`32`=480P、`64`=720P、`80`=1080P。
**480P 匿名可下**；720P 及以上要大会员 cookie，脚本会打印 missing format 警告并自动降级。

## 产物结构

UP 主全量模式：

```
<out>/<UP主名>/
├── 20261201_标题前90字 [BV1xxxxxxxxx].mp4
├── state.json        # 机器可读状态：每条目的 bvid/标题/时长/状态/文件/体积
├── PROGRESS.md       # 人可读进度快照：进度条+体积+速度+ETA+失败表
├── FAILED.txt        # 失败清单（有失败才生成），可 --retry-failed 重试
├── .archive.txt      # yt-dlp 断点续传台账
└── _download.log     # 运行日志（追加写）
```

合集模式多一层目录，文件名按合集顺序编号：

```
<out>/<UP主名>/<合集名>/
├── 01_标题 [BV1xxxxxxxxx].mp4
├── 02_标题 [BV1xxxxxxxxx].mp4
└── （同上那套状态文件）
```

单视频 / 搜索产物落在 `<out>/_单视频/` 和 `<out>/_搜索_<关键词>/`。

多 P 视频命名带 `_P01`、`_P02` 后缀，自动展开成全部 P。

## 看进度

```bash
python bili_up_archive.py --status "downloads/<UP主名>"
```

输出完成数 / 失败数 / 已下体积 / 平均速度 / 已用时 / 预计剩余。
`state.json` 每完成一个视频就写一次，所以随时看都是准的。
目录是旧版本跑出来的（没有 `state.json`）时会自动降级成扫目录统计。

## 中断了怎么办

直接原文重跑。`.archive.txt` 里记着已完成的条目，会自动跳过。
不用删目录，不用加参数。

## 想中途停下

别 kill 进程（会被判成整批失败、还可能留孤儿 yt-dlp）。用停止信号：

```bash
python bili_up_archive.py --stop "downloads"
```

下载进程会在**当前这一条下完之后**退出：已经写完的不动，还没开始的保留为待下，
**不产生任何失败记录**。下次原文重跑即可接着下。

## 谁的功劳（别把别人的算成自己的）

- **引擎是 yt-dlp 的**：解析页面、拿流地址、分片下载全靠它（Unlicense）。
  换掉它这套流程照样成立，本工具不内嵌也不改造它。
- **合并是 ffmpeg 的**：只用 `-c copy` 流复制，不重编码。
- **扫码是 B站 官方 passport 接口**，不是逆向。WBI 签名是社区公开算法，
  yt-dlp 等开源实现里都有。
- **本工具原创的是编排层**：累计时长截断、双写状态、失败按磁盘校正、STOP 优雅中断、
  合集顺序编号、依赖体检与自动安装、事故档案 + 自检。GitHub 上同类项目（
  `bilibili-downloader-skill` / `bilibili-collection-downloader` / `bilibili-audio-skill` /
  已归档的 `BBDown`）**都没有**前四样。

分层、借鉴了谁什么、逐项能力对照表，都在 `ATTRIBUTION.md`。发布前必读。

## 目录里都有什么文件

| 文件 | 用途 | 能不能删 |
|---|---|---|
| `SKILL.md` | 技能说明（触发条件、用法） | 别删 |
| `ATTRIBUTION.md` | **谁的功劳**：第三方依赖、参考项目、原创特性对照 | 发布必读 |
| `FEATURES.md` | 功能清单 + 设计取舍 + 待办 | 维护用 |
| `TROUBLESHOOTING.md` | 事故档案：每条坑的根因与修复 | 排障先看这个 |
| `PUBLISHING.md` | 发布前脱敏清单 | 发布前照着做 |
| `CHANGELOG.md` | 版本记录 | 维护用 |
| `config.example.json` | 配置模板 | 别删 |
| `config.json` | 本机实际配置（含个人路径） | 不入库 |
| `cookie.txt` | **不在这里**：2.4.0 起在用户数据目录 `%LOCALAPPDATA%\bilibili-up-archive\` | 技能目录不该有它 |
| `scripts/bili_up_archive.py` | 主程序，单文件无依赖（只用标准库） | 别删 |
| `scripts/selftest.py` | 自检脚本，改完代码先跑它 | 维护用 |

## 改代码后先自检

```bash
python scripts/selftest.py          # 100 项，秒级，不联网
python scripts/selftest.py --net    # 额外验证 STOP 中断（会下 1 个视频）
```

每项对应用户真实踩过的坑，不是覆盖率游戏。改动 `run_batch` / `reconcile_by_disk` /
`child_env` / `build_format` / `norm_clip` 后必须跑。

## 临时文件（阶段产物）

yt-dlp 合并时会先生成 `xxx.f30032.mp4`（视频流）和 `xxx.f30280.m4a`（音频流），
合并成功后**自动删除**，正常情况不留东西。

只有在批次被中断时才可能残留这些 `*.f<数字>.*`。它们和成品的视频内容重复，属于纯浪费，
但不影响成品可用。想清就：

```bash
python bili_up_archive.py --clean-temp "downloads"
```

一条视频大约对应 36–47 MB 的临时流，残留几十个大概几百 MB。

## 已知坑

根因、修复、验证方法都在 `TROUBLESHOOTING.md`，这里只列症状索引。

- **下载慢一半，或日志里出现 `ProxyError` / `Tunnel connection failed: 502` /
  `WinError 10061`**：宿主的 `http_proxy` 被继承，绕一圈本机代理再出去；
  那个端口可能已经死了。2.3.1 起默认强制直连（硬保证是 `--proxy ""`），
  需要代理时显式 `--proxy`。→ E13
- **412 / 352**：cookie 过期或没带（现在直接 `--login` 重新扫码）。
  默认固定 `player_client=web` 能明显降低偶发 412，但**它不能替代 cookie**。→ E08
- **跑到第 N 批突然整批返回码 1**：撞上了运行时的 Python 批量删除守卫
  （`[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED]`）。→ E01
- **显示 N 个失败但文件都在**：失败清单是历史累积，`reconcile_by_disk()` 会清理。→ E02
- **体积显示 0 B**：`[Merger]` 日志打印时文件还没落盘，已自愈。→ E03
- **ETA 显示 0 或明显偏乐观**：已改成只按本轮增量算。→ E04
- **停任务把整批搞成失败**：用 `--stop`，别 kill。→ E05
- **日志里报错计数越查越乱**：日志跨轮追加，先按 `===== 批次开始 =====` 截断再看。→ E06
- **后台任务通知 exit code 127**：进程被终止后的 shell 收尾码，不是脚本报错。→ E07
- **480P 下出来是 AV1**：`--codec h264`（默认已经锁了）。→ E09
- **合集里出现 01_01_ 双重编号**：`renumber_dir` 遇到已编号的会跳过，不会叠。→ E10
- **二维码扫不出来**：页面是本地 HTML，CDN 拿不到 QRCode.js 时页面会直接把登录链接
  打出来，复制到手机浏览器打开也能登录。装 `qrcode` + `pillow`（**两个都要**）可完全离线渲染。→ E11
- **体检说"可离线渲染"却还在走 CDN**：只装了 `qrcode` 没装 Pillow，出图那步被静默吞了。
  现在体检改成真画一张再判断。→ E12
- **目录名带特殊字符**：脚本把 UP 主名、合集名里 `\ / : * ? " < > |` 换成 `_`，
  视频标题交给 yt-dlp 的 `--windows-filenames` 处理。
- **风控限速**：脚本默认 `--sleep-requests 0.8` + 批间随机 sleep 1~3 秒。
  几千个视频跑几个小时是正常速度，别把 batch 调太大。
- **磁盘写满**：跑之前用 `--doctor` 或 `df -h` 确认；跑到一半满盘会留下 `.part`，清掉重跑即可。
