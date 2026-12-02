# B站 UP 主投稿归档工具

**类型**：技能包（Skill）· **宿主**：WorkBuddy / Claude · **许可**：MIT · **版本**：2.4.0

这个仓库是一个技能包，不是普通的 Python 项目。入口是 [`SKILL.md`](SKILL.md)：
文件开头的 YAML 里写了技能名、适用场景和触发词，宿主读到这段，就知道什么时候该调用它；
后面才是用法说明，`scripts/` 放实现。装成技能之后可以只用嘴说，不装也能直接敲命令。

这个工具把一个 UP 主的投稿批量存到本地。队列按发布时间从新到旧排，可以给它一个时长上限，
累计到上限就停；中途随时能停，下次接着下，已经存过的不再重复下。

只用一个 Python 文件，不装第三方库，Windows、macOS、Linux 都能跑。
下载是串行的，跑起来占的 CPU 和内存都很少，后台挂着的时候机器还能干别的。

如果只是想存某几个视频、某个合集、或者视频里的一段，它也能做，命令都在下面。

---

## 先跑起来

下面四条命令都在解压出来的目录里执行，路径 `scripts/bili_up_archive.py` 是相对这个目录写的。
机器上还没有 Python 的话，先去 python.org 装 3.8 以上版本，安装时把 "Add Python to PATH" 勾上，
否则命令行里敲 `python` 会提示找不到。

### 有 Python、有网络

```bash
# 1. 看看缺什么（只检查，不改东西）
python scripts/bili_up_archive.py --doctor

# 2. 缺什么自动装（先打印要执行的命令，确认后加 --yes 才真装）
python scripts/bili_up_archive.py --setup
python scripts/bili_up_archive.py --setup --yes

# 3. 扫码登录（浏览器打开二维码，手机 B站 App 扫）
python scripts/bili_up_archive.py --login

# 4. 开始下
python scripts/bili_up_archive.py --up "某UP主" --quality 480 --max-hours 150
```

第 4 步默认把视频存到当前目录下的 `downloads/<UP主名>/`，想换地方就加 `--out D:/某个目录`。
`--quality` 填的是清晰度的上限，按高度算，可以写 360、480、720、1080，默认 480；
填 1080 时如果这个视频最高只有 720，就拿到 720，不会失败。

### 用离线便携包

如果压缩包里带 `vendor/` 目录，里面放了 `yt-dlp.exe` 和 `ffmpeg.exe`，脚本会优先用这两个，
不用再装别的东西：

```bash
python scripts/bili_up_archive.py --doctor     # 输出里会显示 yt-dlp 和 ffmpeg 来自 vendor/
```

`--login` 仍然要联网，因为这一步要和 B站 的服务器换二维码状态，没有离线办法。

### 装进 WorkBuddy / Claude 当技能

把整个目录放进 `~/.workbuddy/skills/`（或者对应宿主的 skills 目录），目录名保持 `bilibili-up-archive`，
和 `SKILL.md` 里的 `name` 一致，改过名有的宿主会认不到。
放好之后重开一次会话，问一句"你能看到 bilibili-up-archive 这个技能吗"，或者看宿主的技能列表；
能列出来就说明识别成功了，之后可以直接说：

> 把这个 UP 主的视频缓存下来，480P，按时间从新到旧

技能只是把命令包起来，所以下面这些命令它在内部用的还是同一套。
反过来说，不装成技能也不影响使用，当普通命令行工具敲就行。

---

## 能做什么

| 想做的事 | 命令 |
|---|---|
| 存一个 UP 的全部投稿 | `--up <名字/UID/空间页链接>` |
| 存到别的盘或别的目录 | `--out D:/某个目录`（默认是当前目录下的 `downloads/`） |
| 从最新开始，累计时长封顶 | `--up <x> --max-hours 150` |
| 只存最新 N 个 | `--up <x> --limit 20` |
| 看看有哪些合集/系列 | `--up <x> --seasons` |
| 只存某个合集 | `--up <x> --season <id或名字>` |
| 存单个视频 | `--video BV1xxxxxxxxx` |
| 只截视频里的一段 | `--video BV... --clip 00:01:00-00:03:00` |
| 只下多 P 里的第 3 P | `--video BV... --part 3` |
| 搜关键词，直接下结果 | `--search "关键词" --download` |
| 看进度 | `--status <目录>` |
| 优雅停下（不留失败记录） | `--stop <目录>` |
| 接着上次继续 | 原命令再跑一次，已完成的自动跳过 |

完整参数表在 [`SKILL.md`](SKILL.md)。

---

## 几个地方为什么这么设计

### 停下来不会留下失败记录

跑到一半想停，直接 kill 进程会出事：正在跑的一批 40 条会全部被记成失败，
之后还得自己挑出哪些文件其实是好的。所以这里改成放一个标记文件，
下载进程把手上的这一条下完，看到标记就在下一条开始前退出，退出码是一个单独的值，不写失败记录。
实测停完之后 `FAILED.txt` 是空的。

### 报失败的先看磁盘

下载器的退出码不为 0，说明的是进程没有正常走完，不代表文件不能用。
实际遇到过三回：文件已经合并完整，只是合并之后删临时流那一步报错。
所以判断失败之前先看磁盘，文件存在并且大于 100 KB 才算下好了；不到这个数的是空壳，播不了。
失败清单也会按磁盘现状清理，不会越跑越长。

### 拿累计时长当上限

一个 UP 主 3925 条投稿，480P 存下来大约 849 小时、200 GB，全下没有意义。
`--max-hours 150` 的做法是从最新一条开始，把每条的时长往上加，超过 150 小时就停，
所以一次跑完就能落在边界附近，不用估算。按条数截断不行：
一条 3 分钟和一条 2 小时算成一样多，最后拿到多少内容全看运气。
磁盘占用按每小时 0.2 GB 估，实测 135 小时存了 27 GB 左右，开跑前看一眼余量。

### 状态写两份

每下完一条，同时写 `state.json` 和 `PROGRESS.md`。
前者是 JSON，程序下次启动读它，决定哪些要跳过；后者是 Markdown，随时打开能看见下到第几条、花了多少时间。
两份都在磁盘上，断电或者关掉窗口都不会丢已经完成的部分。

### 480P 默认给 h264

同一档 480P，B站 会同时给 `avc1` 和 `av01` 两条流，yt-dlp 默认挑码率更好的那条，
拿到的常常是 AV1。AV1 体积确实小，但老播放器、剪辑软件、电视盒子解不了，文件存好了打不开。
所以默认锁 `avc1`；要更小的体积，用 `--codec av1` 换回来。

### 登录只走扫码

空间接口对没登录的请求直接返回 412 或 352，所以必须先登录。
`--login` 用 B站 官方的二维码接口，手机上确认之后把 cookie 存一份到本地，往后每次都读它。
存的位置不在项目里，而在系统的用户数据目录（Windows 是
`%LOCALAPPDATA%\bilibili-up-archive\`），跟技能目录、下载目录都分开：
升级技能不会覆盖它，整包发视频也不会带上它，扫一次能用一个月，不用每次重扫。

原先它是"临时文件、跑完就删"，问题在于删了下次还得重新生成，中途被强杀还会留垃圾。
现在固定放一份在那里，只在 cookie 变了的时候覆盖，多出的一点点代价是磁盘上多一份凭证——
所以位置选在用户私有目录，不是 `%TEMP%`，也不是任何会被打包的地方。

存之前会先把旧 cookie 读进来，保住 `buvid3`、`buvid4` 这类设备标识，免得每次登录都被当成新设备。
签名破解、代理池、模拟客户端这些都不做。

### 下载一律走国内直连，不吃系统代理

很多开发工具和桌面端会在环境里设 `http_proxy`，指向本机某个端口做流量中转。
这些变量一旦被子进程继承，yt-dlp 就会跟着走代理，请求绕一圈才出去。

这个问题藏得比较深：脚本自己调接口查清单是直连的，只有下载用的那个子进程会中招，
所以体检和枚举都正常，纯粹表现为"比预期慢"，不报错就没人会怀疑。
更麻烦的是那个端口可能已经死了：宿主重启后端口号会变，变量还留着旧值，
照着旧端口去连就是 `WinError 10061 目标计算机积极拒绝`，整批下载直接失败。

现在的处理分两层，因为只做一层不够：

程序启动后先把整个进程环境里的六个代理变量清掉，直连时设 `NO_PROXY=*`；
然后给 yt-dlp 一个空的 `--proxy ""`。这个写法在 yt-dlp 里等价于 `__noproxy__`，
优先级比环境变量和系统代理都高。**下载能不能直连，取决于后者**——
清环境变量这步在小工具里可能不彻底：宿主经 `PYTHONPATH` 注入的启动钩子
会在每个 Python 解释器启动时把 `HTTP_PROXY` 重新写回，加 `-E` 也挡不住。

所以如果哪天你要确认它到底走哪条路，别猜，让它自己报：

```bash
yt-dlp --simulate --verbose --proxy "" <视频地址> 2>&1 | grep "Proxy map"
# [debug] Proxy map: {'all': '__noproxy__'}
```

同一个元数据请求实测：走代理 5.6 秒，直连 2.4 秒。这是小请求的差距，
来自 TLS 握手和隧道建立；真实下载 6 MiB/s 上下，两边都在噪声里——
瓶颈在服务端带宽。所以这件事的收益是稳定性，不是速度。

如果你的网络确实需要代理才能访问 B站（在海外，或公司内网只放行代理），
那就显式告诉它：`--proxy http://127.0.0.1:7890`，或者写进 `config.json` 的 `proxy`。
`--doctor` 会打印当前环境里的代理变量，并说明它会不会被使用，免得再猜。

### 依赖能体检，也能自动装

缺 yt-dlp 或 ffmpeg 的时候，报错往往要等到下到一半才冒出来，前面下的时间都白等。
`--doctor` 是只读检查，一次把 Python、yt-dlp、ffmpeg、cookie 登录态、磁盘余量、配置文件过一遍，
缺什么就给出可以直接复制的安装命令。
`--setup` 会自己装，先看机器上有 uv、winget、choco、brew、apt、dnf、pacman 里的哪一个，有哪个用哪个，
不写死某个平台的命令。装依赖这件事没法撤销，所以默认只打印要执行什么，加 `--yes` 才真动手；
装完还会复核一遍，winget 装完之后 PATH 没刷新时，会把真实的 bin 目录找出来告诉你。

### 合集按顺序改名，重复跑不会叠

合集和"系列"是两套接口，两个都要认。合集下完之后统一改名成 `01_标题 [BV].mp4`，
顺序按 UP 主自己排的来。改名做成幂等的：同一个目录跑第二遍，已经是 `01_` 的不会再多一层 `01_01_`。

### 自检用例都是先出过事

`scripts/selftest.py` 有 100 项，几秒跑完，不联网。这些用例不是照覆盖率凑的：
`--clip 90-150` 曾经被拼成 `0:00:90`、搜索结果里的 `13:4` 忘了补零把时长统计算错、
二维码缺 Pillow 的时候静默退回到 CDN——每一条都是先坏一次，才补成用例。
改 `run_batch`、`reconcile_by_disk`、`build_format`、`child_env` 之前，先跑一遍。

---

## 和别的下载脚本比

GitHub 上能搜到的同类，多数是包一层 yt-dlp 的脚本。发布之前逐个看过一遍，
下面这几项在它们里面没找到（详细对照和"借鉴了什么、没抄什么"写在 [`ATTRIBUTION.md`](ATTRIBUTION.md)）：

| 能力 | 本工具 | 常见同类脚本 |
|---|---|---|
| 累计视频时长上限 | 有 | 没见到 |
| 机器可读状态 + 人可读进度 | 有 | 没见到 |
| 优雅停止，不留失败记录 | 有 | 没见到 |
| 失败按磁盘实际文件校正 | 有 | 没见到 |
| 依赖体检 + 自动安装 | 有 | 没见到 |
| Windows 原生可用 | 是 | 有的需要 WSL |

表里写"没见到"的地方，是调研时没有确证，不代表对方一定没有。

---

## 依赖和体积

| 组件 | 是否必需 | 体积 | 用来做什么 |
|---|---|---|---|
| Python 3.8+ | 必需 | 系统自带或几十 MB | 只用标准库，不需要 venv，也不需要 pip 装包 |
| yt-dlp | 必需 | 23.6 MB（官方独立版） | 解析页面、取流地址、下载 |
| ffmpeg | 必需 | 119 MB（压缩包） | B站 480P 是音视频分开的两条流，合并要用；只做 `-c copy`，不转码 |
| qrcode + pillow | 可选 | 约 5 MB | 只影响登录二维码能不能完全离线渲染 |

想要开箱能用，就得把 yt-dlp 和 ffmpeg 一起带上，下载量大约 143 MB；
这里算的是压缩包，ffmpeg 解压之后占的空间还会再大一些。
机器上已经有的话，用 `--setup` 或者 `--doctor` 检查一下就够，不必再放一份。
工具本身只有 330 KB 左右，几个 Markdown 加两个 Python 文件。

---

## 目录里有什么

```
bilibili-up-archive/
├── SKILL.md              用法与参数全表（技能入口）
├── README.md             这份说明
├── ATTRIBUTION.md        第三方依赖、参考过的项目、自己做的部分
├── TROUBLESHOOTING.md    事故档案：每条坑的现象、原因、改法
├── FEATURES.md           功能清单和设计取舍
├── CHANGELOG.md          版本记录
├── PUBLISHING.md         要二次分发时的脱敏清单
├── LICENSE               MIT
├── config.example.json   配置模板
├── scripts/
│   ├── bili_up_archive.py   主程序（单个文件）
│   └── selftest.py          自检（100 项，几秒，不联网）
└── vendor/               可选，放 yt-dlp.exe / ffmpeg.exe
```

下完之后，输出目录里是这样：

```
downloads/<UP主名>/
├── 20261201_标题 [BV1xxxxxxxxx].mp4
├── state.json        程序读的状态
├── PROGRESS.md       给人看的进度
├── FAILED.txt        失败清单（有失败才会生成）
├── .archive.txt      断点续传用的记录
└── _download.log     运行日志
```

目录里**没有** cookie 文件。yt-dlp 要一份 Netscape 格式的 cookie 才能下，
那份东西放在用户数据目录里，跟输出目录无关：

```
%LOCALAPPDATA%\bilibili-up-archive\
├── cookie.txt              登录凭据原文（k=v; k=v），--login 写它
└── cookies.netscape.txt    给 yt-dlp 读的副本，每次跑自动同步
```

早先它写在输出目录（`.cookies.txt`），等于把账号凭证和视频放在一起，分享 mp4、
传网盘、拷进移动硬盘时很容易一起带走。后来改成"临时目录 + 跑完即删"，
安全了但每次都得重写，被强杀还会留垃圾。现在固定一份在用户私有目录里，
既不会被打包带走，也不用反复生成。要换地方就设 `cookie_dir` 或环境变量
`BILI_ARCHIVE_HOME`；想确认当前用的是哪份，`--doctor` 会把路径和字节数打出来。

---

## 容易踩的坑，先看一眼

- **报 412 或 352**：cookie 过期了，重新跑 `--login` 扫码。
- **解析失败、或者清单里的条一直重试**：多半是 yt-dlp 太旧，B站 改过接口。
  `--setup --yes` 会顺手把它升到最新版，也可以自己 `pip install -U yt-dlp`。
- **想停下来**：用 `--stop <目录>`。直接 kill 会把正在跑的一批判成失败，还要清孤儿进程。
- **显示失败但文件在**：退出码只说明进程没正常结束，文件可能是好的。
  下次跑会自动按磁盘校正一遍，也可以用 `--sync-state` 手动触发。
- **480P 下出来是 AV1**：默认已经锁了 h264。想更小就用 `--codec av1`，
  但要先确认播放设备解得了。
- **二维码扫不出来**：登录页会把链接原文打出来，复制到手机浏览器也能登；
  装 `qrcode` 和 `pillow` 之后二维码可以完全离线渲染。

更多见 [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md)。

---

## 待办

按优先级排，越靠前越想做。欢迎 PR。

### 打包和分发

- [ ] **免装 Python 的便携包**（解压双击就能用）
      做法定了：嵌入式 Python（压缩后约 15 MB）+ `vendor/yt-dlp.exe` + `vendor/ffmpeg.exe` + 一个 `run.cmd` 启动器。
      这个项目只用标准库，所以嵌入式 Python 不需要 pip，正好够。
      整个包大约 150 MB，压缩后 140 MB 左右，ffmpeg 占大部分。
      卡住的地方：素材下载到一半暂停了；`run.cmd` 必须是 CRLF 行尾、内容用纯 ASCII；
      还要实测嵌入式环境里 `python.exe scripts\bili_up_archive.py --doctor` 能不能直连 HTTPS。
      代码这边已经准备好了：`find_ytdlp()` 和 `vendored_ffmpeg()` 会先查 `vendor/`，
      放好 exe 就自动认，也会给 yt-dlp 传 `--ffmpeg-location`。
- [ ] **把体积数字量全**：已经量到 yt-dlp 独立版 23.6 MB、ffmpeg essentials 压缩包 119 MB、BtbN LGPL 版 171 MB；
      还缺"ffmpeg.exe 解压后单体多大"和"整包压出来多大"两个数。
- [x] 脱敏发布包：`_build.py` 一键产出，白名单复制、正则脱敏、泄露自检（命中就不出包）。
      当前产物 `bilibili-up-archive-2.4.0-lite.zip`，0.10 MB。
- [x] **GitHub 发布**：<https://github.com/dmcyer/bilibili-up-archive>（MIT）。
      发布前按 `PUBLISHING.md` 脱敏，跑过泄露自检和 100 项自检。
- [ ] **传技能市场和社区作品**：包已经就绪，渠道还没定。
      上传前再核一遍 `ATTRIBUTION.md` 里第三方项目现在是什么状态。

### 功能

见 [`FEATURES.md`](FEATURES.md) 的"待办（v3 候选）"：番剧和课程、增量更新、封面和弹幕归档、
任务队列、收藏夹当输入、登录快过期时提醒等。
其中并发下载是有意不做的，为了不让请求太密；提需求之前先看这一条。

### 工程

- [ ] `selftest.py` 接进 pre-commit 或者 CI，发布前自动跑
- [ ] 日志改成一跑一个文件（`logs/run-<时间戳>.log`），`_download.log` 只留最近一份

---

## 免责声明

这个工具用于个人离线备份，存下来自己看、自己留档。用的时候请遵守 B站 的用户协议和著作权法：
不要拿去做二次分发，不要传到公开网盘分享，不要绕过大会员这类付费限制。

脚本是刻意串行的，批与批之间有随机等待，请求之间默认隔 0.8 秒。
这一方面是为了不触发风控，另一方面也是基本的礼貌，不建议为了快把并发打开。

本项目和哔哩哔哩官方没有关系，也不代表官方立场。

---

## 致谢

下载这件事本身，几乎全部是别人做好的东西。下面分行说明各自做了什么，
更完整的"借鉴了什么、没抄什么"在 [`ATTRIBUTION.md`](ATTRIBUTION.md)。

### 主要依赖

| 项目 | 许可证 | 在这里的作用 |
|---|---|---|
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | Unlicense（公有领域） | 解析 B站 页面、取流地址、分片下载、断点续传。本仓库没有内嵌也没有改造它，只是拼参数、读日志、管状态 |
| [FFmpeg](https://ffmpeg.org/) | LGPL 2.1+ 或 GPL（看构建方式） | 把 DASH 的音、视频两条流合并成 mp4，只用 `-c copy` 复制，不重新编码 |
| [python-qrcode](https://github.com/lincolnloop/python-qrcode) | BSD | 可选，把登录链接在本机渲成 PNG，这样二维码不联网也能显示 |
| [QRCode.js](https://github.com/davidshimjs/qrcodejs) | MIT | 没装 python-qrcode 时的兜底，从 CDN 加载来画二维码 |

在这个领域里维护 B站 的解析成本很高，接口和风控一直在变，是 yt-dlp 一直在跟。
这个工具省下的力气都来自它。

### 接口和协议

登录走 B站 官方的 passport 二维码流程（`qrcode/generate` 拿码，`qrcode/poll` 换状态），
没有做签名破解，也没有伪造客户端。
投稿、合集、搜索用的都是 B站 公开的 web 接口，WBI 签名算法由社区整理并公开过，这里是按文档自己实现的。
这些接口能一直用下去，要谢谢 B站，也要谢谢把细节记下来的那些人。

### 调研时参考过的项目

动手之前，把 GitHub 上能搜到的同类都看过一遍。只对照了功能清单和交互方式，没有复制代码。

| 项目 | 从它这里学到什么 |
|---|---|
| [menghuanshiguang/bilibili-downloader-skill](https://github.com/menghuanshiguang/bilibili-downloader-skill) | 技能包的组织方式：`SKILL.md` 写触发条件和用法，`scripts/` 放实现。这个项目的骨架照这个来 |
| [Langni/bilibili-collection-downloader](https://github.com/Langni/bilibili-collection-downloader) | 合集和系列是两套接口，工具得两个都认，只认一个会漏内容 |
| [shuolsure/bilibili-audio-skill](https://github.com/shuolsure/bilibili-audio-skill) | 开跑之前先体检，把依赖缺失一次性报清楚，别等下到一半才炸 |
| [nilaoda/BBDown](https://github.com/nilaoda/BBDown) | 只用来对照功能，项目已经归档，不再维护 |

### 还有

[Python](https://www.python.org/) 只用标准库就能写完整个工具，这是它能做成单文件的前提。

## 许可

代码以 MIT 发布，见 [`LICENSE`](LICENSE)。
第三方组件不随本仓库分发，各自遵循原来的许可。
