# 发布前脱敏清单

目标：把这份 skill 变成别人 clone 下来就能跑的公开版本。

## 必须处理

| 项 | 现状 | 处理 |
|---|---|---|
| `config.json` | 含本机绝对路径 `<你的用户目录>`、`downloads` | **不入库**（已在 `.gitignore`），发布包只带 `config.example.json` |
| `cookie.txt` | `--login` 默认落盘位置，等同账号密码 | **必须 gitignore**（已加），发布包里不能有 |
| `SKILL.md` | 正文里 `downloads` 这类示例路径 | 发布版换成 `./downloads/<UP主名>` |
| cookie 值 | 未写进任何代码文件 | ✅ 已确认无泄漏；运行时写的是用户数据目录下的 `cookie.txt` / `cookies.netscape.txt`（2.4.0 起），既不进输出目录也不进包 |
| 登录二维码页面 | 写到系统临时目录 `bili_login_qr.html`，含一次性 `qrcode_key` | 不随包发布；3 分钟自动失效，无持久凭据 |
| 默认输出路径 | 硬编码 `downloads` | 改成 `./downloads` 或读配置 |
| 运行产物 | `state.json` / `PROGRESS.md` / `*.mp4` | 已 gitignore |
| `TROUBLESHOOTING.md` E01 | 写了 WorkBuddy 专有的 `CODEBUDDY_*` 环境变量名 | 发布版改写成通用描述："某些运行时会注入 `os.remove` 包装（沙箱/安全插件），按工具调用累计删除数 fail-closed"，代码里的处理保留 |
| `TROUBLESHOOTING.md` E01/E06/E09 | 出现 `downloads`、真实 BV 号 | 换成 `./downloads/<UP主名>`、示例 BV |

## 检查命令

```bash
# 确认没有个人路径残留
grep -rniE "C:\\\\Users|[A-Z]:/bilibili|/home/|cookie=" --include="*.py" --include="*.md" --include="*.json" .

# 确认没有 BV 号 / UP 主名残留（示例数据要换成公开的）
grep -rniE "BV[0-9A-Za-z]{10}|示例|影视飓风" --include="*.md" --include="*.json" .
```

## 建议补充（发布版）

0. **`ATTRIBUTION.md` 必须一起发**：写清 yt-dlp / ffmpeg / qrcode 各是什么许可证、
   参考过哪几个 GitHub 项目（借鉴了什么、没抄什么）、哪些是原创。这不只是礼貌——
   发布后被人问"这不就是 yt-dlp 加个壳吗"，这份文件就是答案。
1. `README.md`：安装（`--setup --yes` 一条命令 / 手动 yt-dlp + ffmpeg）、`--login` 扫码、
   `--doctor` 体检、跑一条命令。
2. `LICENSE`：MIT。
3. 免责声明：仅供个人离线备份，遵守 B站 用户协议与著作权法；不用于转载或二次分发。
4. 示例用公开 UP 主（如 `影视飓风` mid 946974），不要用真实私人任务。
5. `--limit 3` 的冒烟测试写进 README，别人能一条命令验证环境通不通。
6. 可选依赖 `qrcode` 在 README 里说明：不装也能登录（走 CDN 渲染），装了可离线渲染二维码。

## 不建议发布的部分

- `config.json`（个人路径）
- `cookie.txt` / 任何 `*cookies*.txt`（登录态，等同密码）
- 任何跑出来的 `state.json` / `PROGRESS.md`（含 UP 主名、标题、体积）
- `_download.log`（含完整标题与 cookie 相关报错）
- 系统临时目录里的 `bili_login_qr.html`（一次性，但仍含 `qrcode_key`）
