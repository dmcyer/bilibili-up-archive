# 功能清单（v2.4.0）

维护用说明。改功能先改这张表，再改代码，版本号同步到 `scripts/bili_up_archive.py` 的 `VERSION`。

## 已实现

| # | 功能 | 入口 | 落点 |
|---|---|---|---|
| F1 | UP 主识别：名字 / UID / 空间页链接 | `--up` | `resolve_up()` |
| F2 | WBI 签名（新版接口必需） | 内部 | `Bili.signed()` |
| F3 | 全站投稿枚举，发布时间倒序 | 内部 | `list_videos()` |
| F4 | 按时长上限截断（从最新往旧累计） | `--max-hours` | `main()` |
| F5 | 条目数上限 | `--limit` | `main()` |
| F6 | 清晰度上限（按 height 卡） | `--quality` | `build_cmd()` |
| F7 | DASH 音视频合并为 mp4（`-c copy` 不转码） | 内部 | `build_cmd()` |
| F8 | 断点续传：yt-dlp archive | 内部 | `.archive.txt` |
| F9 | 多 P 视频展开为全部 P | 内部 | `--yes-playlist` |
| F10 | 机器可读状态文件 | 自动 | `state.json` |
| F11 | 人可读进度快照（进度条 + 体积 + 速度 + ETA） | 自动 | `PROGRESS.md` |
| F12 | 只查进度不下载 | `--status DIR` | `print_status()` |
| F13 | 失败条目落盘并可单独重试 | `--retry-failed` | `FAILED.txt` |
| F14 | 只列清单不下载 | `--list-only` | `main()` |
| F15 | 目录反查补全完成状态 | 自动 | `reconcile_by_disk()` |
| F16 | 参数/路径外置配置 | — | `config.json` |
| F17 | 代理开关，默认直连 | `--proxy` | `Bili.__init__` |
| F18 | Ctrl-C 优雅退出并落盘状态 | — | `_download()` |
| F19 | 按目录成品文件补记 archive，防重复下载 | 自动 | `seed_archive()` |
| F20 | 清理合并残留的临时流文件 | `--clean-temp DIR` | `clean_temp()` |
| F21 | 按目录重建 state（不下载） | `--sync-state` | `reconcile_by_disk()` |
| F22 | 子进程剥离批量删除守卫 | 自动 | `child_env()` |
| F23 | 停止信号：当前条目下完即优雅退出 | `--stop DIR` | `run_batch()` + `STOP_RC` |
| F24 | 标记失败前按磁盘复核，消除误报 | 自动 | `mark_failed()` |
| F25 | 失败清单随磁盘实况清理 | 自动 | `reconcile_by_disk()` |
| F26 | 失败原因分类（412/403/超时/拦截） | 自动 | `classify_reason()` |
| F27 | 空壳文件识别（< 100 KB 不算完成） | 自动 | `MIN_VALID` |
| F28 | 自检脚本，22 组 / 100 项，每项对应一次真实事故 | `scripts/selftest.py` | — |
| F29 | 日志按轮分隔，历史轮次不污染排查 | 自动 | `_download()` |
| F30 | 固定网页端接口，降低 412 与降档概率 | 自动（`player_client` 可关） | `extra_args()` |
| F31 | 扫码登录：出二维码、轮询、cookie 落盘 | `--login` | `do_login()` |
| F50 | 凭据存在用户数据目录，长期复用、不随技能升级丢 | 自动（`cookie_dir` 可改） | `app_data_dir()` + `cookie_netscape_file()` |
| F51 | 老版本留在技能目录的 `cookie.txt` 自动搬家（两边都有则留档） | 自动 | `migrate_legacy_cookie()` |
| F32 | 二维码渲染：内嵌 PNG（离线，需 qrcode+pillow）或 CDN JS 双路 | 自动 | `render_qr_html()` + `_qr_offline_ready()` |
| F33 | 登录前先灌旧 cookie，保住 buvid4 等指纹 | 自动 | `jar_from_cookie_string()` |
| F34 | 合集列表（合集 + 系列两种） | `--seasons` | `list_seasons()` |
| F35 | 单合集下载，按合集顺序编号命名 | `--season` | `list_season_items()` + `renumber_dir()` |
| F36 | 单视频下载（BV / 链接 / b23 短链） | `--video` | `download_single()` |
| F37 | 片段截取，不重编码 | `--clip` | `norm_clip()` + `--download-sections` |
| F38 | 多 P 只下指定分 P | `--part` | `extra_args()` |
| F39 | 关键词搜索，可顺手下载 | `--search` `--download` | `search_videos()` |
| F40 | 环境体检（依赖/登录态/磁盘/配置） | `--doctor` | `run_doctor()` |
| F41 | 编码偏好，默认锁 h264 保兼容 | `--codec` | `build_format()` |
| F42 | 时长格式归一化（三个接口三种写法） | 自动 | `_fmt_dur()` |
| F43 | 依赖自动安装：探测 uv/winget/choco/brew/apt/dnf/pacman 择一 | `--setup` | `run_setup()` + `*_install_cmd()` |
| F44 | 安装两段式：默认预演，`--yes` 才执行；装完自动复核 | `--setup --yes` | `run_setup()` |
| F45 | 贡献与原创性说明（第三方依赖 / 借鉴 / 原创逐项对照） | — | `ATTRIBUTION.md` |
| F46 | 强制直连：清掉子进程继承的 6 个代理变量 + `--proxy ""` 双保险 | 默认 | `child_env()` + `extra_args()` |
| F47 | 代理体检：环境里有代理就明说会忽略，并给出真要代理的配法 | `--doctor` | `run_doctor()` |
| F48 | 进程级直连：`os.environ` 统一清理，不依赖每个调用点记得传 `env=` | 默认 | `enforce_direct_network()` |

## 设计取舍

- **为什么不用 you-get**：B站 空间页 + 分P 支持长期不稳，且改接口后无跟进。yt-dlp 有专用
  `BilibiliSpaceVideo` 提取器且活跃维护。两者都是"命令行下载器"，替换不损失功能。
- **为什么按 height 卡而不是按 format_id**：B站 的 `30032` 是 480P 的 AVC 档，但 HEVC 同档
  是 `30033`。按 `height<=480` 让 yt-dlp 自己挑，换编码也不用改代码。
- **为什么状态要落两份**：`state.json` 给程序和自动化读，`PROGRESS.md` 给人看。
  双写成本很低（每完成一个视频写一次，768 条约 150 KB）。
- **为什么统计体积用文件大小而不是 yt-dlp 的 reported_bytes**：流式下载里 reported 会重复计数
  （音频流 + 视频流各报一次），文件大小是唯一真值。
- **为什么默认显式禁代理**：本机 `http_proxy` 指向一个本地服务，连回环/直连都会被吃掉，
  会导致"接口明明通却报错"的误判。目标站点在国内，直连就是最短路径。
- **为什么直连要两道防线**：改 `os.environ` 能覆盖本进程和大多数子进程，但宿主经
  `PYTHONPATH` 注入的启动钩子会在 Python 子进程里把变量写回来。所以下载这条硬保证是
  `--proxy ""`（命令行参数，优先级高于环境变量和系统代理），清环境只是减少泄漏面。
- **为什么用 STOP 文件而不是信号停**：Ctrl-C 发给的是 Python 包装进程，yt-dlp 子进程收不到，
  容易变孤儿继续写盘；而且立刻断会让当前条目白下。文件信号能在"下一条刚要开始"的精确边界生效。
- **为什么失败要以磁盘为准**：下载器的退出码只能说明"进程不正常结束"，不能说明"文件没用"。
  合并完成后再删临时流出错，结果就是一个完好的 mp4 配一个非 0 退出码。
  所以"失败"是待验证的假设，磁盘才是事实。
- **为什么坚持用 cookie 做唯一身份凭证**（用户明确决策，不要擅自更换）：
  扫码拿 SESSDATA 是 B站 官方支持的路径，行为可预期、可解释；
  换签名破解、代理池、模拟客户端之类的手段看着"更强"，实际是拿稳定性换短期效果，
  而且一旦失效排查成本极高。`player_client=web` 只是选择接口，不改变这个决策。
  代价：cookie 约 1 个月过期，需要重新扫码——这个代价是认的。
- **为什么登录用本地 HTML 而不是终端字符画二维码**：终端二维码在不同字体、不同换行下
  经常被撑变形，扫不出来还得排查是码错了还是显示错了。HTML + 浏览器渲染零歧义。
  代价是多一步开浏览器，但 `webbrowser.open` 就搞定了。
- **为什么内嵌 PNG 与 CDN 双路**：内嵌（装了 `qrcode` 库）完全离线但引入可选依赖；
  CDN 零依赖但只要断网就画不出来。两条路都留着，哪条通走哪条。
  两路都没有时页面直接把登录链接打出来，复制到手机浏览器也能完成登录。
- **为什么合集要下载完再改名**：序号是"在合集里的位置"，而我们是按 BV 逐个喂给 yt-dlp 的，
  输出模板拿不到这个上下文。批量下完统一次重命名，既保住批量效率又不丢顺序。
- **为什么 `--setup` 默认只预演**：装依赖是**不可逆**的系统改动（改 PATH、装二进制、动系统包）。
  先打印"将要执行的完整命令"，人看一眼再 `--yes`，比事后解释"我为什么动了你的系统"便宜得多。
  代价是多敲一次 `--yes`，这个代价换的是可控性。
- **为什么安装命令不写死**：写死 `winget` 就废了 macOS，写死 `pip` 就废了 uv 环境。
  探测顺序是**优先用户已在用的工具**（uv > 系统包管理器 > pip），
  这样装出来的东西和用户既有习惯一致，不会出现"两个 yt-dlp 互相打架"。
  `uv tool install --force` 一条命令同时覆盖"没装就装"和"已装就升级"两种情形。
- **为什么 yt-dlp 存在也要升级、ffmpeg 却不动**：B站 接口变动频繁，旧版 yt-dlp 是最常见的
  412 来源，升级收益高、体积小（几十 MB）；ffmpeg 是几百 MB 的系统级依赖，升级风险大于收益，
  只在缺失时装。
- **为什么 `--clip` 不强制关键帧**（不加 `--force-keyframes-at-cuts`）：
  加了会整段重编码，一段 20 秒的剪辑能跑几十秒；不加是流复制，秒出，
  代价是切点对齐到最近的关键帧，可能偏一两秒。对"留个素材"这个场景，速度更值钱。

## 待办（v3 候选）

- [ ] 便携离线包：嵌入式 Python + `vendor/yt-dlp.exe` + `vendor/ffmpeg.exe` + `run.cmd`，
      解压双击即用（代码侧 vendor 查表已就绪，缺组装与实测）
- [ ] 番剧 / 课程（`BiliBiliBangumi`、`BilibiliCheese`）支持
- [ ] 并发下载（当前串行，为防风控刻意不加）
- [ ] 增量更新：只下比上次新发布的
- [ ] 封面 + 简介 + 弹幕一并归档
- [ ] 任务队列：多 UP 主一条命令排队跑
- [ ] 收藏夹 / 稍后再看列表作为输入
- [ ] 登录态过期前主动提醒（读 SESSDATA 里的时间戳）
- [ ] 日志改成一文件一轮（`logs/run-<时间戳>.log`），`_download.log` 只留最近一份
- [ ] `selftest.py` 接入 pre-commit / CI，发布前自动跑
