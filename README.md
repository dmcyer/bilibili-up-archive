# B站 UP 主投稿归档工具（bilibili-up-archive）

把一个 UP 主几千个投稿，按发布时间从新到旧批量存到本地，480P 起步、断点续传、
随时可停可续。也可以只下某个合集、单个视频、或视频里的一段。

单文件 Python（只用标准库），Windows / macOS / Linux 都能跑。不需要 GPU，串行下载不吃内存。

---

## 30 秒上手

### 方式一：解压后一条命令（推荐，需要联网）

```bash
# 1. 确认环境（只看不改）
python scripts/bili_up_archive.py --doctor

# 2. 缺什么自动装（先预演，确认后加 --yes）
python scripts/bili_up_archive.py --setup
python scripts/bili_up_archive.py --setup --yes

# 3. 扫码登录（浏览器会弹二维码，手机 B站 App 扫）
python scripts/bili_up_archive.py --login

# 4. 开跑
python scripts/bili_up_archive.py --up "某UP主" --quality 480 --max-hours 150
```

### 方式二：离线便携包（不联网，解压即用）

如果压缩包里带 `vendor/` 目录（内含 `yt-dlp.exe`、`ffmpeg.exe`），脚本会自动优先使用它，
不需要装任何东西：

```bash
python scripts/bili_up_archive.py --doctor     # 会显示 yt-dlp / ffmpeg 来自 vendor/
```

只有 `--login` 需要联网（要连 B站 服务器），这一步没法离线。

### 方式三：作为 WorkBuddy / Claude 技能安装

把整个目录放进 `~/.workbuddy/skills/`（或对应宿主的 skills 目录），
之后直接用自然语言触发："把这个 UP 主的视频缓存下来，480P，按时间从新到旧"。

---

## 它到底能干什么

| 想做的事 | 命令 |
|---|---|
| 存一个 UP 的全部投稿 | `--up <名字/UID/空间页链接>` |
| 只存最新的、累计时长封顶 | `--up <x> --max-hours 150` |
| 只存最新 N 个 | `--up <x> --limit 20` |
| 看看有哪些合集/系列 | `--up <x> --seasons` |
| 只存某个合集 | `--up <x> --season <id或名字>` |
| 存单个视频 | `--video BV1xxxxxxxxx` |
| 只截视频里的一段 | `--video BV... --clip 00:01:00-00:03:00` |
| 只下多 P 的第 3 P | `--video BV... --part 3` |
| 搜关键词再下 | `--search "关键词" --download` |
| 看进度 | `--status <目录>` |
| 优雅停下（不产生失败记录） | `--stop <目录>` |
| 接着上次继续 | 原文重跑，自动跳过已完成的 |

完整参数表见 [`SKILL.md`](SKILL.md)。

---

## 功能特色：和"写个循环调 yt-dlp"差在哪

底层引擎没变，变的是**范围控制、状态、中断、失败校正**这四件事。
直接 `yt-dlp` 一把梭当然能下，但下到第 300 条出问题时你会发现：
不知道下到哪了、不知道哪些是真失败、kill 一下整批全废、下多了没法退。

### 1. 按"累计时长"截断，不是按条数
`--max-hours 150`：从最新往旧累加每条的 `duration`，越过 150 小时就停。
动机很实际——一个 UP 3925 条 / 849 小时 / 约 200 GB，全下没意义，
"最近 150 小时"就够用了。按条数截断会严重失真：一条 3 分钟和一条 2 小时等权。

### 2. 双写状态：机器读 JSON，人读 Markdown
`state.json` 给程序和自动化用，`PROGRESS.md` 给人看，每完成一条写一次。
中途断电、关窗口、强退，都不丢已完成记录；原文重跑自动跳过已完成的。

### 3. 优雅停止 `--stop`，不产生一条失败记录
kill 进程会把"整批 40 条"全判成失败，还得清孤儿进程。
`--stop` 只是放一个标记文件，下载进程在"当前这条下完、下一条还没开始"的边界退出，
返回独立返回码。实测停完 `FAILED.txt` 是空的。

### 4. 失败是假设，磁盘是事实
下载器退出码非 0 只说明"进程不正常结束"，不代表文件不能用。
所以标记失败前先按磁盘复核（存在 + 大于 100 KB 才算成功），失败清单也随实况清理。
真实踩到的情形：3 条"失败"文件其实完好，是合并完成后删临时流那一步炸的。

### 5. 依赖体检 + 一键安装，跨平台
`--doctor` 只读体检，一次把 Python / yt-dlp / ffmpeg / cookie 登录态 / 磁盘余量 / 配置过一遍，
缺什么直接给可复制的安装命令。`--setup` 自动装，探测到
`uv / winget / choco / brew / apt / dnf / pacman` 谁在就用谁，不硬编码。
默认只**预演**，加 `--yes` 才动手——装依赖是不可逆操作，值得多敲一次。

### 6. 480P 默认锁 h264，不给你 AV1
同一档 480P，B站 会同时给 `avc1` 和 `av01`，yt-dlp 默认挑"最好"的，
于是你拿到 AV1——老播放器、剪辑软件、电视盒子直接播不了。
默认锁 `avc1`，想要小体积再 `--codec av1`。

### 7. 扫码登录，还保住设备指纹
`--login` 走 B站 官方二维码接口，手机扫完 cookie 自动落盘。
取 cookie 前先把旧 cookie 灌进去，保住 `buvid3/buvid4` 这类设备指纹，
避免"每次登录都像一台新设备"。立场明确：**cookie 是唯一凭证**，
不搞签名破解、代理池、模拟客户端。

### 8. 合集按顺序编号，且幂等
"合集"和"系列"是两套接口，两个都认。下完统一重命名成 `01_标题 [BV].mp4`，
重复跑不会叠成 `01_01_`。

### 9. 单文件、只用标准库、串行不吃内存
一个 `.py` 拷走就能跑，不需要 venv、不需要 `pip install`。
串行 + 限速是刻意的（`--sleep-requests 0.8`、批间随机 sleep），
既防风控，也不抢你机器的 CPU 和内存——后台挂着自己还能干别的。

### 10. 自检脚本的每个用例都对应一次真实事故
`scripts/selftest.py` 65 项、秒级、不联网。不是覆盖率游戏：
`--clip 90-150` 被拼成 `0:00:90`、搜索时长 `13:4` 不补零污染阈值、
二维码缺 Pillow 时静默退回 CDN——都是先炸一次，再写成用例的。

### 和同类项目比

| 能力 | 本工具 | 常见同类脚本 |
|---|---|---|
| 累计视频时长上限 | ✅ | ✗ |
| 机器可读状态 + 人可读进度 | ✅ | ✗ |
| 优雅停止（0 失败记录） | ✅ | ✗ |
| 失败按磁盘实际文件校正 | ✅ | ✗ |
| 依赖体检 + 自动安装 | ✅ | ✗ |
| Windows 原生可用（不需要 WSL） | ✅ | 部分需要 |

完整能力矩阵与"借鉴了什么 / 没抄什么"逐项写在 [`ATTRIBUTION.md`](ATTRIBUTION.md)。
`?` 是不确定就不下结论，不做猜测性断言。

---

## 依赖与体积（如实说明）

| 组件 | 是否必需 | 体积 | 说明 |
|---|---|---|---|
| Python 3.8+ | 必需 | 系统自带/几十 MB | 只用标准库，不需要 venv、不需要 pip 装包 |
| yt-dlp | 必需 | **23.6 MB**（官方独立版） | 解析和下载引擎 |
| ffmpeg | 必需 | **119 MB**（压缩包） | B站 480P 是音视频分离流，合并要用；`-c copy` 不转码 |
| qrcode + pillow | 可选 | ~5 MB | 只影响登录二维码能否完全离线渲染 |

**结论：想"解压即用"就得接受约 140 MB 的依赖包**，其中 ffmpeg 占绝大部分。
介意体积就用"解压后一条命令装依赖"的方式，装完占用一样，只是不随包分发。

技能本体本身只有 **约 330 KB**（几个 Markdown + 两个 Python 文件）。

---

## 目录里都有什么

```
bilibili-up-archive/
├── SKILL.md              用法与参数全表（技能入口）
├── README.md             你正在看的这个
├── ATTRIBUTION.md        谁的功劳：第三方依赖 / 参考项目 / 原创特性
├── TROUBLESHOOTING.md    事故档案：每条坑的现象、根因、修复
├── FEATURES.md           功能清单与设计取舍
├── CHANGELOG.md          版本记录
├── PUBLISHING.md         发布前脱敏清单（想二次分发时看）
├── LICENSE               MIT
├── config.example.json   配置模板
├── scripts/
│   ├── bili_up_archive.py   主程序（单文件）
│   └── selftest.py          自检（65 项，秒级，不联网）
└── vendor/                （可选）便携依赖：yt-dlp.exe / ffmpeg.exe
```

跑起来之后，输出目录里会多出：

```
downloads/<UP主名>/
├── 20261201_标题 [BV1xxxxxxxxx].mp4
├── state.json        机器可读状态
├── PROGRESS.md       人可读进度
├── FAILED.txt        失败清单（有失败才生成）
├── .archive.txt      断点续传台账
└── _download.log     运行日志
```

---

## 几个容易踩的点（先说，省得你排查）

- **412 / 352**：cookie 过期了。重新 `--login` 扫码。
- **想停下**：用 `--stop <目录>`，别直接 kill 进程——kill 会把整批判成失败。
- **显示"失败"但文件在**：退出码只说明进程不正常结束，不代表文件没用。
  下次跑会自动按磁盘校正，也可以 `--sync-state` 手动触发。
- **480P 下出来是 AV1**：默认已锁 h264（`--codec h264`），想更小用 `--codec av1`。
- **二维码扫不出来**：页面会把登录链接原文打出来，复制到手机浏览器也能登。

更多见 [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md)。

---

## 待办（TODO）

按优先级，越靠前越想做。欢迎 PR。

### 打包与分发

- [ ] **真·便携离线包**（解压双击即用，不需要系统装 Python）
      方案已定：嵌入式 Python（约 15 MB 压缩） + `vendor/yt-dlp.exe` + `vendor/ffmpeg.exe`
      + `run.cmd` 启动器。因为本项目只依赖标准库，嵌入式 Python 不需要 pip，正好够用。
      预估体积 **约 150 MB**（其中 ffmpeg 占大头），压缩后 ~140 MB。
      卡住的地方：素材下载中途暂停了；`run.cmd` 必须 CRLF 行尾 + 纯 ASCII；
      还要实测 `python.exe scripts\bili_up_archive.py --doctor` 在嵌入式环境下能否直连 HTTPS。
      → 相关代码支持**已就绪**：`vendor/` 查表在 `find_ytdlp()` / `vendored_ffmpeg()`，
      便携包里放好 exe 就会被自动识别，还会给 yt-dlp 传 `--ffmpeg-location`。
- [ ] **依赖体积实测并写死进文档**：已量到 yt-dlp 独立版 23.6 MB、
      ffmpeg essentials 压缩包 119 MB、BtbN LGPL 版 171 MB；
      还缺"解压后 ffmpeg.exe 单体大小"和"整包 zip 实际大小"两个数。
- [x] 脱敏发布包：`_build.py` 一键产出，白名单复制 + 正则脱敏 + 泄露自检（命中即不出包）。
      当前产出 `bilibili-up-archive-2.3.0-lite.zip`，实测 **0.08 MB**。
- [x] **GitHub 发布**：<https://github.com/dmcyer/bilibili-up-archive>（MIT）。
      发布前已按 `PUBLISHING.md` 脱敏、跑过泄露自检和 65 项自检。
- [ ] **技能市场 / 社区作品上传**：脱敏包已就绪，渠道待定。
      上传前再复核一遍 `ATTRIBUTION.md` 里第三方项目的维护状态。

### 功能

见 [`FEATURES.md`](FEATURES.md) 的"待办（v3 候选）"：番剧/课程、增量更新、
封面+弹幕归档、任务队列、收藏夹作为输入、登录过期前主动提醒等。
其中**并发下载**是刻意不做的（防风控），不要当 bug 提。

### 工程

- [ ] `selftest.py` 接入 pre-commit / CI，发布前自动跑
- [ ] 日志改成一文件一轮（`logs/run-<时间戳>.log`），`_download.log` 只留最近一份

---

## 免责声明

仅供**个人离线备份**（自己看、自己存档）。请遵守 B站 用户协议与著作权法：
不要用于二次分发、不要上传到公开网盘分享、不要绕过大会员等付费限制。
脚本刻意串行 + 限速（`--sleep-requests 0.8`、批间随机 sleep），既是防风控也是基本礼貌，
**不建议为了快而打开并发**。

本项目与哔哩哔哩（bilibili）官方无任何关联。

---

## 致谢

这个工具是站在别人肩膀上做出来的。分三层说清谁提供了什么，
完整版（含「借鉴了什么 / 没抄什么」逐项对照）见 [`ATTRIBUTION.md`](ATTRIBUTION.md)。

### 一、核心依赖：真正的重活是它们干的

| 项目 | 许可证 | 在本工具里干了什么 |
|---|---|---|
| [**yt-dlp**](https://github.com/yt-dlp/yt-dlp) | Unlicense（公有领域） | **下载引擎**：解析 B站 页面、取流地址、分片下载、断点续传。本仓库**没有**内嵌、改造或重打包它，只是拼参数、读日志、管状态 |
| [**FFmpeg**](https://ffmpeg.org/) | LGPL 2.1+ / GPL（视构建而定） | 把 DASH 的音、视频两条流合并成 mp4。只用 `-c copy` 流复制，不重编码 |
| [**python-qrcode**](https://github.com/lincolnloop/python-qrcode) | BSD | 可选：登录二维码在本地渲成 PNG，完全离线可用 |
| [**QRCode.js**](https://github.com/davidshimjs/qrcodejs) | MIT | 兜底：没装 `qrcode` 时走 CDN 渲染二维码 |

没有 yt-dlp，这个项目不存在。它在 B站 这类站点上的解析维护成本极高，
本项目省下的所有力气都来自它。

### 二、接口与协议

- **扫码登录**走 B站 官方 passport 二维码流程（`qrcode/generate` + `qrcode/poll`），
  不做签名破解、不伪造客户端。
- **投稿 / 合集 / 搜索接口**来自 B站 公开的 web API；**WBI 签名算法**是社区公开文档化的，
  本项目自行实现（yt-dlp 等也各有实现）。
- 感谢 B站 提供这些公开接口，也感谢社区把这些接口的细节记录下来。

### 三、调研阶段参考过的开源项目

决定自己写之前，把 GitHub 上能搜到的同类都过了一遍。
**只对照功能清单和交互设计，没有复制任何代码。**

| 项目 | 借鉴了什么 |
|---|---|
| [menghuanshiguang/bilibili-downloader-skill](https://github.com/menghuanshiguang/bilibili-downloader-skill) | **skill 的组织形态**：`SKILL.md` 写触发条件 + `scripts/` 放实现 + 参数表。本项目的骨架来自这里 |
| [Langni/bilibili-collection-downloader](https://github.com/Langni/bilibili-collection-downloader) | **"合集 ≠ 系列"**：新版合集和旧版系列是两套接口，工具得两个都认 |
| [shuolsure/bilibili-audio-skill](https://github.com/shuolsure/bilibili-audio-skill) | **"先体检再跑"**：依赖缺失在开跑前一次性报清，别下到一半才炸 |
| [nilaoda/BBDown](https://github.com/nilaoda/BBDown) | 只作能力对照（项目已归档，不再维护） |

### 四、还有

- [Python](https://www.python.org/) —— 只用标准库就能跑完，这是它敢做成单文件的前提。
- 以及所有在 issue 里报过 B站 风控变化的人：这个领域的地基一直在动，靠的是大家持续维护。

## 许可

代码以 MIT 许可发布，详见 [`LICENSE`](LICENSE)。
第三方组件不随本仓库分发，各自遵循其原许可。
