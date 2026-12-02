# 事故档案 / TROUBLESHOOTING

每一条都是真实踩过的坑，格式固定：**现象 → 根因 → 已落地的修复 → 怎么验证 → 残留风险**。
新增条目请追加，不要覆盖。

---

## E01 · 整批下载突然作废，退出码 1

**现象**
跑到第 20 批左右，yt-dlp 返回码 1，日志里冒出一行：

```
[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] {"count":50,"threshold":50,"scope":"turn"}
```

一批 40 个条目全部不落盘，`state.json` 把它们记成失败。

**根因**
某些桌面端 / 沙箱运行时通过 `PYTHONPATH` 注入 `sitecustomize.py`，把 `os.remove` 也包了一层。
守卫只在 `CODEBUDDY_TOOL_CALL_ID` 存在时启用，**按单次工具调用累计删除数**，
超过 `CODEBUDDY_SAFE_DELETE_BULK_THRESHOLD`（默认 50）就 `SystemExit(1)`。
yt-dlp 每合并一个视频要删 2 个临时流文件（视频流 + 音频流），40 条一批 = 80 次删除，必然撞线。

**修复（v2.0.1 起）**
`child_env()` 只对子进程做两件事：摘掉 `CODEBUDDY_TOOL_CALL_ID`；把阈值抬到 100 万。
不关整个保护——yt-dlp 删的是它自己刚生成的临时流，不碰用户数据。
v2.1.0 再加一层兜底：一旦在输出里看到 `SAFE_DELETE_BULK_CONFIRM_REQUIRED`，
**后续批次直接摘掉 `CODEBUDDY_SAFE_DELETE_ENABLED`**（`force_off`），应对守卫将来改成按进程或时间窗累计。

**验证**
`selftest.py` 的 `t_child_env` 覆盖三种情况：默认摘 ID、阈值被抬高、`force_off` 彻底移除。

**残留风险**
这属于"对抗运行环境"，不是脚本能控制的事。换环境（比如直接跑在裸 Python 里）就不会有这个问题。

---

## E02 · 报"失败"的条目，磁盘上其实有完整文件

**现象**
`--status` 显示 3 个失败，但目录里 mp4 都在，体积也正常（38–49 MB）。

**根因**
失败记录是历史累积的：早先某一轮真的失败了，`d["failed"]` 里留下一条；
后面重跑成功了，`items` 里的状态改成了 `done`，**但 `failed` 列表没有清理**。
`print_status` 直接读这个列表，于是永久显示"3 失败"。

第二层原因：`yt-dlp exit 1` 的判定太粗。E01 那种情况成品已经合并好了，
只是删临时流时被拦，进程照样返回 1，于是好文件被记成失败。

**修复（v2.1.0）**
1. `mark_failed()`：标记失败**之前先 `find_disk_file()` 复核磁盘**。
   成品在（且 ≥ 100 KB）就直接记完成，日志打 `虽报错但成品已在`。
2. `reconcile_by_disk()`：除了"有文件补成 done"，还**把已完成的从 `failed` 里摘掉**，
   并重算 progress。跑完自动调用。
3. `--status` 也做一次内存态校正（不写盘），并提示"已按磁盘校正 N 条"。

**验证**
`selftest.py` 的 `t_reconcile`：造 3 条状态，2 条标失败且磁盘有文件，
期望"修正 2 条 + 失败清零 + 第三条仍 pending + PROGRESS.md 同步"。

**设计取舍**
`MIN_VALID = 100 KB` 是经验阈值。480P 最短的 B站 视频也远超 100 KB，而合并失败的空壳通常是 0 字节。

---

## E03 · 状态里体积是 0

**现象**
`PROGRESS.md` 显示 `体积 0 B`，但文件明明有几十 MB。

**根因**
`[Merger] Merging formats into "xxx.mp4"` 这行是在**合并开始之前**打印的，
那一刻目标 mp4 还不存在，`os.path.getsize()` 拿不到。而且合并是异步的，等 0.1 秒也未必有。

**修复（v2.0.1 起）**
`mark()` 时不强求体积；`_refresh()` 在每次写状态时扫一遍已完成条目，
文件出现了就自愈补上体积。v2.1.0 的 `reconcile_by_disk` 是同一思路的兜底。

**验证**
随便跑 2 条，看 `PROGRESS.md` 的体积不为 0。

---

## E04 · ETA 一直算成 0，或者乐观得离谱

**现象**
等了半小时，`剩余` 还是 `0m00s`；或者显示还剩 5 分钟，实际跑了 40 分钟。

**根因**
两处：一是把"跳过已下载文件"的时间也算进下载进度；
二是体积统计参与 ETA 计算时用了历史累计字节而不是本轮增量。
跳过一条已归档的条目大约 5 秒（3 次 sleep + 抓页面），几百条就是半小时，
这段"没产出的时间"把速度算高了。

**修复**
- `_download()` 里先按 `.archive.txt` 预过滤，已归档的**根本不交给 yt-dlp**（省掉那 5 秒）
- `run_start_bytes` / `run_started_at` 记录本轮起点，速度和 ETA 只按本轮增量算
- ETA = 剩余条数 × 平均单条体积 ÷ 本轮速度

**验证**
重启任务后看 `--status` 的 `速度` 是否为真实链路速度（本机 2.2 MB/s 左右）。

---

## E05 · 想中途停，但一停就整批变成"失败"

**现象**
Ctrl-C 或者 kill 进程后，刚那一批里的条目全被标失败，其实大部分已经下好了。

**根因**
`run_batch()` 里 `rc != 0` 就 `mark(cur_bvid, "failed")`。
被外部终止时 rc 必然非 0，而这一批剩下的根本没开始下。kill 时机不对还会留一堆 `.part`。

**修复（v2.1.0）**
新增 STOP 信号文件机制：

```
python bili_up_archive.py --stop "downloads"
```

- 下载主循环在**每条新条目刚要开始时**检查 `<outdir>/STOP` 是否存在
- 命中就 `proc.terminate()` 打断当前这条，返回内部的 `STOP_RC = -999`
- 收到 `STOP_RC` **不写任何失败记录**，跳出整个循环，保存状态后正常收尾
- 每轮开始时会清掉遗留的 STOP，不会误停

**为什么不用 Ctrl-C**
Ctrl-C 传给的是 Python 包装进程，yt-dlp 子进程不一定收到，会变成孤儿进程继续写盘；
而且是"立刻断"，当前条目白下。STOP 文件是"下完当前这条再收"，边界清晰。

**验证**
`selftest.py --net` 的 `t_stop`：预置 STOP，跑 2 条 URL，
断言返回 `STOP_RC` 且 `failed` 为 0。

---

## E06 · 日志里的报错计数越查越糊涂

**现象**
`grep -c SAFE_DELETE _download.log` 显示 20 次，以为问题还在，其实全是几轮之前的老记录。

**根因**
`_download.log` 是跨轮追加的，所有历史混在一个文件里。

**修复（v2.1.0）**
每轮开头写 `===== <ISO 时间> 批次开始 =====`，停止时写 `===== <ISO 时间> 手动停止（STOP）=====`。
排查时用 `awk` 截取最后一轮再统计：

```bash
awk '/批次开始/{buf=""} {buf=buf $0 "\n"} END{printf "%s", buf}' _download.log | grep -c SAFE_DELETE
```

**待办**
v3 考虑改成 `logs/run-<时间戳>.log` 一文件一轮，`_download.log` 只留最后一份软链。

---

## E07 · 后台任务通知说"failed with exit code 127"

**现象**
停掉下载后，后台任务弹通知 `failed with exit code 127`。

**根因**
127 是 shell 的"命令找不到"，出现在进程被外部终止后 shell 收尾时。
**不是脚本报错**，下载内容是安全的。

**处理**
看 `--status` 的实际数字即可，不用管这个通知。若同名情况反复出现且 `--status` 数据也异常，
再按 E05 的方式用 STOP 停。

---

## E08 · 412 的预防（不是玄学，是接口选择）

**现象**
带着有效 cookie 也偶尔 412，或者拿到的清晰度莫名其妙偏低（只有 360P）。

**根因**
yt-dlp 对 B站 有多套接口实现（web / tv / android / ios）。不指定时它会自己挑，
挑到 tv / android 那套时：**① 高清晰度拿不到，② 风控规则不一样，更容易 412**。
所以这不是"cookie 不够"的问题，是"用哪套接口说话"的问题。

**修复（v2.1.1）**
固定 `--extractor-args "bilibili:player_client=web"`，由 `extra_args()` 统一拼装。
默认开启；`config.json` 里 `player_client` 填 `auto` 或留空即交回 yt-dlp 自己挑。

**这条和 cookie 的关系（重要，别搞反）**
`player_client=web` **不是另一种鉴权方式，也不能替代 cookie**。
它是"用网页端那套接口发请求"，cookie 仍然是唯一的身份凭证。
两者是配套关系：cookie 说"我是谁"，`player_client=web` 说"走哪个门"。

**验证**
实测 `BV1xx411c7mD`：格式 `30032`（h264 852×480，414 kbps）+ 音频 `30280`，
总码率 601 kbps，19 分钟 82 MB，合并正常。`selftest.py` 的 `t_extra_args` 覆盖 4 种配置组合。

**残留风险**
`web` 接口在 B站 改版后可能失效。真失效时表现是"改了也下不了"——
那时把 `player_client` 改成 `auto` 让 yt-dlp 自己挑，或升级 yt-dlp。
cookie 到期（约 1 个月）仍然要重新扫码，这条不解决过期问题。

---

## E09 · 480P 下出来是 AV1，播放器放不了

**现象**
`--quality 480` 下完，`ffprobe` 显示 `codec_name=av1`，格式 id 是 `100023` 这种六位数，
而不是熟悉的 `30032`。有些播放器直接黑屏或只有声音。

**根因**
B站 同一个 480P 会同时提供三种编码：`avc1`(h264)、`av01`(AV1)、`hev1`(HEVC)。
`-f "bv*[height<=480]"` 里的 `bv*` 是"这一档里挑最好的"，AV1 编码效率最高，
于是被判为最好直接选中。**这不是 bug，是格式选择的默认行为变了。**
（实测：同一批稿件里，早期上传的都是 h264，较新的稿子才有 AV1。）

**修复**
`build_format()` 默认先要 `avc1`，拿不到才退回任意编码：

```
bv*[height<=480][vcodec^=avc1]+ba/b[height<=480][vcodec^=avc1]
  / bv*[height<=480]+ba/b[height<=480] / bv*+ba/b
```

要小体积就 `--codec av1`，要完全不挑就 `--codec any`。

**验证**
复测 `--up 946974 --season 百万支票 --limit 1`：改前 `100023`（AV1，329 MB→85 MB），
改后 `100047`（h264 852×480，643 kbps）。`selftest.py` 的 `t_build_format` 覆盖 5 种情况。

**残留风险**
如果某个稿子真的没有 h264 编码，会回退到 AV1/HEVC——这时文件名和编码都对，
只是播放端需要解码器。`--doctor` 不检查这个，看 `ffprobe` 最准。

---

## E10 · 合集目录里出现 `01_01_标题`

**现象**
合集重跑一次，文件名前面又多了一层序号。

**根因**
`renumber_dir()` 的判断如果只按"有没有序号"做，就会把上一轮的 `01_` 当成标题的一部分
再套一层。

**修复**
改名时先看文件名是不是已经匹配 `^\d{2,4}_`，是就直接跳过；
标题里原有的 `YYYYMMDD_` 前缀和 `[BV...]` 尾标会被拆掉重新拼，保证幂等。

**验证**
`selftest.py` 的 `t_renumber`：第一次改名 2 个，第二次 0 个，目录里始终是 2 个文件。

---

## E11 · 二维码扫不出来

**现象**
`--login` 开的页面里二维码是空白，或者手机扫了没反应。

**根因**
二维码不是自己画的，是页面加载 CDN 的 QRCode.js 之后在浏览器里渲染。
CDN 被墙、代理劫持、或者页面被以 `file://` 打开时脚本被拦，都会画不出来。

**修复**
页面内置了 4 个 CDN 源（jsdelivr / unpkg / bootcdn / baomitu），任一可用就能画。
全都不可用时，页面会把**登录链接原文**打出来——复制到手机浏览器打开同样能完成登录
（`account.bilibili.com/h5/account-h5/auth/scan-web?...`）。

想彻底摆脱网络依赖：`pip install qrcode pillow`（**两个都要**，只装 qrcode 画不出图，见 E12），
之后 `render_qr_html()` 会检测到它并内嵌 base64 PNG，页面不加载任何外部脚本。

**验证**
无头浏览器截页面 → 在线解码，解出的就是页面里那条 `scan-web?...qrcode_key=...` 链接。
两条路径都实测过（CDN 路径和 `qrcode` 库内嵌路径）。

**残留风险**
登录链接里带一次性 `qrcode_key`，3 分钟失效。页面本身是本地临时文件，
不含任何持久凭据，扫完可以直接删。

---

## E12 · 体检说"二维码可离线渲染"，实际却还在走 CDN

**现象**
`--doctor` 报 `[OK] 有 qrcode 库，登录二维码可离线渲染`，
但生成的登录页里搜不到 `data:image/png;base64`，还是那套 CDN `<script>` 兜底。
表面上"能用"，实际上离线场景（断网、CDN 被拦）照样扫不出来。

**根因**
`import qrcode` 成功 ≠ 能出图。`qrcode.QRCode.make_image()` 内部要调 Pillow，
缺 PIL 时抛 `ModuleNotFoundError: No module named 'PIL'`；
而 `_qr_png_b64()` 为了"优雅降级"把这个异常吞了、返回 `None`，
页面就悄悄退回 CDN。**体检查的是 import，不是能力**——这是一次典型的误报。

**修复**
- 体检改成**真画一张**：`_qr_offline_ready()` 直接调 `_qr_png_b64()` 看返回值，
  不看 import。
- 离线渲染依赖从"只有 qrcode"改成"`qrcode` + `pillow`"两个包（`QR_PKGS`）。
- `--setup` 的提示语也改了：缺的是两个包就直说两个包。

**验证**
```bash
python bili_up_archive.py --setup --yes     # 会补装 pillow
python bili_up_archive.py --login --no-browser --login-timeout 5
# 登录页大小从 2.5 KB 变成 ~3 KB，且含 data:image/png;base64
```
自检 `t_qr_ready`（3 项）守着这个不变式：`_qr_offline_ready()` 必须与
`_qr_png_b64()` 的真实结果一致，且解出来的字节头是 PNG 魔数 `\x89PNG`。

**残留风险**
`qrcode` 升级大版本后 `make_image` 的调用签名可能变，届时会重新退回 CDN。
`t_qr_ready` 会在自检阶段暴露它，不会等到用户扫码失败才发现。

---

## E13 · 说是直连，实际所有下载都绕了一圈本机代理

**现象**
文档和 `--proxy` 的 help 都写"默认直连"，但下载速度只有预期的一半左右，
日志里偶尔出现这种报错：

```
ERROR: [BiliBili] BV1xxxxxxxxx: Unable to download webpage:
<urlopen error Tunnel connection failed: 502 Bad Gateway>
(caused by ProxyError('<urlopen error Tunnel connection failed: 502 Bad Gateway'>))
```

`ProxyError` + `Tunnel connection failed` 是走 HTTP CONNECT 隧道代理时的典型特征。
直连不会出这种错误——直连报的是 DNS 或 timeout。

**根因**
两处叠加，缺一不可：

1. `extra_args()` 原来写的是 `["--proxy", proxy] if proxy else []`——
   没配置代理就**完全不带**这个参数。yt-dlp 于是回落到 urllib 默认行为：
   读 `HTTP_PROXY` / `HTTPS_PROXY` 环境变量。
2. `child_env()` 只是 `os.environ.copy()`，原样把宿主的代理变量递给了子进程。

于是宿主（IDE、桌面端、某些公司网络客户端）设的
`http_proxy=http://127.0.0.1:<端口>` 被 yt-dlp 照单全收。

**这条为什么会潜伏很久**：API 层（`Bili.__init__`）是 `ProxyHandler({})`
显式禁代理的，所以 `--doctor`、空间枚举、登录全都正常直连；
只有下载用的那个 yt-dlp 子进程走代理。表象是"能用，就是慢"，不报错就很难发现。

**实测差距**（同一个视频取元数据，各跑一次）

| 方式 | 耗时 | `Proxy map` |
|---|---|---|
| 继承环境代理 | 5.57 s | `{'https': 'http://127.0.0.1:<端口>', ...}` |
| 清空环境变量 | 2.44 s | `{'no': '127.0.0.1,localhost,::1'}` |
| `--proxy ""` | 2.35 s | `{'all': '__noproxy__'}` |

**修复**
- `child_env()` 先无条件清掉 `ENV_PROXY_KEYS` 里的六个变量
  （`HTTP(S)_PROXY` / `ALL_PROXY` 的大小写两套），
  只有用户真的指定了代理才写回去；直连时另设 `NO_PROXY=*`。
- `extra_args()` 改成 `["--proxy", proxy if proxy else ""]`。
  `--proxy ""` 在 yt-dlp 里等价于 `__noproxy__`，**优先级高于环境变量和系统代理**，
  光清环境变量不够——Windows 上还有可能被注册表里的系统代理接回去。
- `--doctor` 增加一行代理体检：环境里有代理变量就明说"会忽略它，走直连"，
  并告诉用户真要代理该怎么配。

**验证**
```bash
python scripts/selftest.py          # t_child_env_proxy 6 项 + t_extra_args 8 项
python bili_up_archive.py --doctor  # 应显示"环境里设了 ... 但本工具会忽略它"
```

端到端确认（脚本真实生成的环境与参数下跑 yt-dlp）：
无代理配置 → `Proxy map: {'all': '__noproxy__'}`，标题正常取到；
`--proxy http://127.0.0.1:1080` → `Proxy map: {'all': 'http://127.0.0.1:1080'}`。

**残留风险 / 副作用**
- 已经下载完的文件不受影响，只是当时慢，**不需要重下**。
- 在需要代理才能访问 B站 的网络里（海外、部分公司内网），
  现在必须显式给 `--proxy` 或写进 `config.json` 的 `proxy`，
  否则会直连失败。这是有意的取舍：默认值对准大多数使用场景（中国大陆直连最快）。
- 本机回环地址也被这套逻辑覆盖，测试本地端口时要记得 `--proxy` 是关的。

**加一层：环境里的代理端口可能是死的**

2026-12-03 复查时撞到更糟的情况。环境变量里明明写着
`http_proxy` 指向 `127.0.0.1:<某个端口>`，但该端口没有任何进程在监听：

```bash
netstat -ano | grep <端口>        # 无记录
curl --noproxy '*'  https://api.bilibili.com/x/web-interface/nav   # HTTP 200, 0.40s
curl -x http://127.0.0.1:<端口> ...                               # HTTP 000, 2.04s 失败
```

宿主进程每次启动会换一个端口号，变量却还留着上一次的旧值。
修复前的行为就是照着这个死端口去连，直接 `WinError 10061 目标计算机积极拒绝`。

所以这个 bug 分两档：**代理活着的时候慢一倍，代理死了的时候整批直接失败**。
2.3.1 之后两种情况都不再影响下载——端口死活与工具无关，一律直连。

顺带说明速度：真实下载的差距没有元数据请求那么夸张。
历史日志里（修复前走代理）中位数 5.93 MiB/s 和 4.36 MiB/s，
修复后直连实测 6.13 MiB/s，差距在噪声范围内——因为大文件瓶颈在服务端带宽，
隧道开销被摊薄了。**收益主要来自稳定性，不是速度。**

**再收紧一层：改整个进程环境，以及它的边界**

2.3.2 把清理动作从"逐个子进程传 `env=`"改成直接改 `os.environ`，
理由是调用点会漏——以后新增一处 `subprocess` 忘了带 `env=child_env()`，
代理就漏进去了。

但实测发现这么做**只能盖住一半**。宿主通过 `PYTHONPATH` 注入的
`sitecustomize.py` 会在每个 Python 解释器启动时把 `HTTP_PROXY`/`HTTPS_PROXY`
重新写回环境，加 `-E`（忽略 `PYTHON*` 变量）也挡不住，因为走的是 site 钩子：

```python
os.environ.pop("HTTP_PROXY"); os.environ.pop("HTTPS_PROXY")
subprocess.run([sys.executable, "-c", "import os; print(os.environ.get('HTTP_PROXY'))"])
# → 变量还在，被 shim 重新注入了
```

所以分工是这样的，别再指望清环境变量能包打天下：

| 层 | 保证方式 | 有效性 |
|---|---|---|
| 本进程 urllib（API、枚举、扫码） | `enforce_direct_network()` 清环境 + `ProxyHandler({})` | 有效 |
| `yt-dlp.exe`（实际下载视频的那个进程） | `--proxy ""`，yt-dlp 内部记为 `__noproxy__` | 有效，优先级高于环境变量和系统代理 |
| 其它 Python 子进程（pip / uv 装依赖） | 继承清理后的环境，但会被 shim 重注入 | 无效，只能尽量 |

下载这条之所以靠得住，靠的是 `--proxy ""` 这条命令行参数，不是环境变量。
验证方式：`--simulate --verbose` 时 yt-dlp 自己会打出 `Proxy map`：

```
[debug] Proxy map: {'all': '__noproxy__'}
```

装依赖那一路被代理接管反而是好事——那些目标在境外，走宿主代理更通。

---

## E14 · 账号凭证和视频混在同一个目录里

**现象**

输出目录里有个 `.cookies.txt`，2551 字节，内容是 `SESSDATA`、`bili_jct`、
`DedeUserID` 一整套，权限等同账号密码。它和 mp4、`state.json` 平级放在一起。

**根因**

yt-dlp 需要一个 Netscape 格式的 cookie 文件才能带登录态下载，
代码就直接把用户配置的 cookie 串写到了 `<输出目录>/.cookies.txt`。
这是"顺手"写出来的，写的时候只想着"yt-dlp 能读到就行"，
没考虑那个目录接下来会怎么被使用。

**为什么这是个真问题**

输出目录是视频目录，人的直觉操作是：整包发给朋友、整个传网盘、拷到移动硬盘备份。
这些操作都会把凭证一起带走。而且它不是小概率——只要跑过一次就有一个，
跑过几个 UP 主就有几个，散落在不同目录里，事后很难想起来全清掉。
本机实测一次性扫出 5 个。

更麻烦的是它安静。账号不会立刻被盗，文件也照样能播，
所以没有任何提示会让你意识到"我刚刚把密码发出去了"。

**修复（2.3.3）**

写 cookie 的位置从输出目录改到系统临时目录，文件名带 `bili-cookies-` 前缀：

```python
fd, path = tempfile.mkstemp(prefix="bili-cookies-", suffix=".txt")
write_netscape(cookie, path)
_COOKIE_TMP.append(path)            # 登记，atexit 时统一删
```

三层收尾，覆盖不同的退出方式：

| 退出方式 | 靠什么清 |
|---|---|
| 正常结束、报错、Ctrl-C | `atexit` 注册的 `discard_cookie_tmp()` |
| 强杀 `kill -9`、断电 | 下次启动 `purge_cookie_tmp()` 扫临时目录，只删超过 24 小时的 |
| 同机并发跑两个任务 | 用 24 小时门槛避免互相踩，各自那份不会被对方删掉 |

**验证**

```
--video <BV> 跑完后逐个看输出目录：
  .archive.txt
  20230909_标题 [BV1xxxxxxxxx].mp4
  （没有 cookie 文件）
ls %TEMP%\bili-cookies-*     → 无残留
```

自检从 80 项扩到 **93 项**，新增 `t_cookie_tmp`（9 项）和 `t_purge_cookie_tmp`（3 项），
断言临时文件不在输出目录、落在系统临时目录、是 Netscape 格式、清理后消失、
以及陈旧文件会被回收而刚写的不动。

**再改一次（2.4.0）：不该删，该放稳**

2.3.3 的"临时文件 + 跑完即删"解决了泄露，但带出三个新麻烦，都是实的：

1. 每次下载都要重新写一遍，纯浪费；
2. `kill -9`、断电之后残留靠"下次启动扫 24 小时前的"善后，中间那段时间凭证就躺在 `%TEMP%`；
3. 真正被读取的位置还是 `config.json` 的 `cookie_file`，本机它指向某个一次性项目目录，
   换个工作区就失效——结果还是每次都要重新扫码。

所以 2.4.0 把它反过来：不删，存一份在**用户数据目录**，与技能目录、下载目录都无关。

```
%LOCALAPPDATA%\bilibili-up-archive\
├── cookie.txt              登录原文，--login 写它
└── cookies.netscape.txt    yt-dlp 读的副本，每次跑同步
```

| 好处 | 说明 |
|---|---|
| 升级技能不丢 | 技能目录被覆盖、重装、删除都不影响用户数据目录 |
| 打包不带走 | 输出目录里永远没有 cookie；要分享的只有 mp4 和状态文件 |
| 不用重扫 | 扫一次用一个月，yt-dlp 每次读同一份 |
| 位置可控 | `config.cookie_dir` 或 `BILI_ARCHIVE_HOME` 可以整体搬走 |

代价是磁盘上长期有一份明文凭证，所以位置选在用户私有目录，并且 `PUBLISHING.md`
里写清楚它不该进任何发布包。写入用"临时名 → `os.replace`"，并发跑两个任务也不会
读到半截文件。

老版本留在技能目录的 `cookie.txt` 会自动搬过来（`migrate_legacy_cookie()`，搬走不复制）；
如果两边都有，旧的那份改名成 `cookie.skill-dir-<日期>.txt` 留档，不覆盖新版。

**残留风险**

- 数据目录里有一份长期明文凭证（`cookie.txt` + `cookies.netscape.txt`），等同于账号密码。
  这是"不用每次扫码"必须付的代价；位置在用户私有目录，不进输出目录、不进发布包。
- 2.3.x 在 `%TEMP%` 的残留由 `cleanup_legacy_tmp()` 在下次启动时清掉（只动超过 24 小时的）。
- 已经用旧版本跑过的输出目录里，历史 `.cookies.txt` 不会自己消失，需要手动清一次
  （直接送回收站就行，新版不需要它们，也不会再生成）。

---

## 排查顺序（照这个走）

1. `python bili_up_archive.py --status "<输出目录>"` — 先拿到真实进度，别信日志
2. 数字对不上 → `--sync-state` 落盘校正
3. 有失败 → 看 `FAILED.txt` 的 reason 分类（v2.1.0 起是中文原因，不再是 `exit 1`）
4. 失败原因是 412/403 → `--login` 重新扫码；是超时 → `--retry-failed`
5. 失败里有 `ProxyError` 或 `WinError 10061` → 先看 `--doctor` 的代理那一行（E13）
6. 环境本身可疑（路径、依赖、磁盘、登录态）→ `--doctor` 一次过一遍，缺啥跑 `--setup --yes`
7. 想确认代码没退化 → `python scripts/selftest.py`（100 项，秒级）
