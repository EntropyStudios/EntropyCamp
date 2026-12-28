# EntropyCamp / 星营

一个无需构建、无需安装依赖的本地办公工具：提醒卡片、待办、上下班班次与工时统计、Codex 对话关联、日报导出、历史日历、多剪贴板、每日名钟、飞书通知与 iPhone 小组件。

英文名 **EntropyCamp**，中文 **星营**。Entropy 呼应信息、不确定性与秩序，Camp 是任务、模型与想法汇聚的营地。这是概念对应，不是把英文直译成「熵营」。

部门WBS入口：`http://127.0.0.1:8765/wbs.html`。支持项目/模块/父TASK、按需展开子Issue、接取与状态筛选、依赖图、剩余工期甘特及飞书任务确认关联与双向跳转。读取Linear镜像，不自动写入外部系统；更新及接口约定见 [docs/WBS_API.md](docs/WBS_API.md)。

## 位置与启动

程序根目录：`/mnt/mydisk/My_project/Entropy/EntropyCamp`。

开机自启由用户级 systemd 管理；已开启 Linger，服务可以未登录运行。图形登录后优先在 Zen 打开主页，系统默认浏览器仍可保留 Edge：

| 组件 | 路径 |
| --- | --- |
| 服务单元 | `~/.config/systemd/user/entropycamp.service` |
| 开机打开主页 | `~/.config/autostart/entropycamp.desktop` |
| 主页启动器 | `~/.local/bin/open-entropycamp-page` |

```bash
systemctl --user status entropycamp.service
systemctl --user restart entropycamp.service
journalctl --user -u entropycamp.service -n 80 --no-pager
```

也可以手动运行（服务已在跑时不要重复启动，否则会换端口或与 8003 冲突）：

```bash
python3 run.py          # 或双击 启动提醒卡片.sh
```

完整工具需要通过本地服务访问，不再把直接打开 `index.html` 当作业务数据保存模式。

## 端口

- `127.0.0.1:8765`：完整主页、静态文件与私有桥接 API。主页 `http://127.0.0.1:8765/?variant=A`。
- `127.0.0.1:8003`：脱敏只读 iPhone 小组件摘要，需 Bearer 令牌。
- `8002` 是另一个已有 Life 服务，不属于本项目。

静态文件返回 `Cache-Control: no-store`，改 JS / CSS 后刷新即可；只有后端改动才需要重启服务。

## 数据与隐私

- 卡片、班次、历史、剪贴板和待办的权威数据统一保存在 `~/.local/share/entropycamp/state.sqlite3`，所有浏览器通过本地 API 读取同一份。
- 事务写入、持久化落盘和三方合并保护并发修改；同一字段冲突明确拒绝，编辑内容不因失败自动关闭。
- Zen 旧数据已一次性导入：14 张卡片、13 条历史、1 条剪贴板与当前班次。原 localStorage 保留但不再作为业务主数据源。
- 沿用原有数据键和结构。天气、短句、钟面选择等缓存 / 界面偏好仍可保存在浏览器。
- 数据库目录 `0700`、文件 `0600`，位于网站目录之外。`private/` 凭据文件 `0600`、已排除 Git，并禁止 HTTP 静态读取；`.git/`、目录列表和后端源码也不提供。
- 本次仅统一后端存储，未实现自动备份、跨盘备份或备份管理界面；数据库不是备份。
- 小组件只公开 8003 的脱敏摘要，不给完整的 8765 开 Funnel。
- 日常测试打开主页请不要带 `widgetSource=claim`，否则会抢占 iPhone 小组件的主数据源。

详细数据位置、迁移规则与接口见 [存储说明](docs/SHARED_STORAGE.md)。启动脚本已纳入 `scripts/`；执行 `sh scripts/install-launchers.sh` 安装本机副本。旧 `codex-reminder-cards` 命令兼容转向新服务。

## 功能

- 新建提醒卡片，设置标签与提醒间隔；点击整张卡片从点击时刻开始倒计时，时间到后卡片亮起，点击后熄灭并重新计时
- 已有或新建卡片可关联 Codex 对话，支持本机与已配置的 SSH 主机；远程卡片显示来源标签，SSH 断线时本机卡片不受影响
- 关联后增量监听 Codex 对话，新回复完成后实时亮起
- 上班后清零本班计数，从 `00:00:00` 记录工作时长，并统计所有已关联 Codex 对话的完成次数；下班后冻结计数与时长并暂停监听，刷新页面仍保留班次状态
- 日报记录页可选择本班关联过的 Codex 对话，导出 Markdown 或 JSON；聚合同一线程的全部追加式 rollout 分片，兼容新旧消息格式，只解析班次时间窗口并缓存未变化的结果
- 历史日历记录班次、工作时长、完成次数、心情与备注，支持按班次时间范围补选历史对话
- 多剪贴板页保存多条 TXT 原文或 Markdown，支持阅读 / 源码双模式、搜索、格式筛选、复制、编辑、置顶和删除
- 本机 Claude Code（含 CloudCLI）及已登录的 CC Desk Tunnel（ccdt）支持提醒、完成计数、下班保存、历史、日报和任务同步；来源标注及边界见 [Claude Code 接入](docs/CLAUDE_CODE_SESSIONS.md)
- 提醒主页默认使用卡片：新回复突出、次要提醒紧凑收纳，不创建 WebGL 场景；星际实验展示保留在 `/?view=cosmos`。
- 主页提供紧凑待办条，可快速添加和直接完成；独立待办页分为未完成与历史，支持优先级、截止时间、备注、排序、恢复与删除
- 任务同步页按“上次点击至本次点击”的窗口冻结所选 Codex 对话；复制分析请求到统管对话，AI 通过本地 API 回写建议。人工勾选、编辑并保存确认后，再复制执行请求；进度与结果通过 API 返回，网页不直接修改外部系统。接口见 [任务同步 API](docs/TASK_SYNC_API.md)
- 页面使用实时事件连接（SSE），并在重新聚焦时补查；60 秒低频同步防止休眠漏报
- 运控任务页连接树莓派飞书任务 API，提供记忆筛选、全部结果连续浏览和实时只读详情；本机后端保存密钥，轮询复用卡片避免闪烁，见 [运控任务浏览](docs/PERFORMANCE_TASKS.md)
- 飞书通知：提醒到期、Codex 完成、上下班等事件，带签名、持久化 outbox 与去重
- iPhone Scriptable 小组件显示上班状态、工作时长、完成次数和前四项提醒
- 左上角「每日名钟」按北京时间日期稳定轮换，也可点击右上角按钮当天手动切换

### 每日名钟

- **Corpus Clock 圣体钟**：60 齿逃逸轮每秒顺时针前进一齿，两只擒纵足交替锁止；钟面包含 60 秒槽、60 分槽、48 个小时 / 刻钟槽，并模拟 Chronophage 的摆动、眨眼、整分咬合与五分钟归准
- **Big Ben / 伊丽莎白塔**：普鲁士蓝、金色与乳白玻璃方案；时分针按真实重力擒纵每 2 秒跳进，不添加秒针；每刻钟用无声金色光波模拟 Westminster Quarters，并借用 Ayrton Light 表示上班中
- **Prague Orloj / 布拉格天文钟**：两扇哥特使徒窗、四个上盘活动人偶、偏心黄道天文盘、Mánes 式历盘与四尊下盘木雕；月相、恒星时、巴比伦不等时与旧捷克时保留布拉格天文结构
- **Bern Zytglogge / 伯尔尼时钟塔**：黑金双头指针主盘、较小的红蓝天文盘与右侧人物阁；整点前依次模拟三次雄鸡、七熊队、小丑、Chronos、金狮和塔内击钟

**所有可读钟面统一显示北京时间（`Asia/Shanghai`）**，不依赖浏览器或系统时区。

### 提醒关系图

主视图是 Three.js 的单太阳任务系统：中央太阳按北京时间 `08:00–24:00` 逐渐膨胀并红化，提醒卡片由 11 个《星际拓荒》天体按洗牌轮次分配，每轮内部不重复。待机任务按游戏半径 `1.5×` 低亮度运行；Codex 正在处理或普通提醒倒计时时平滑放大到 `2.25×`（相对待机 `1.5×`），并显示太阳到行星的呼吸数据链。深巨星和陌生者因视觉体量过大，在所有状态额外采用 `0.75×` 显示修正。Codex 完成或倒计时到点后，行星会变成 `1.875×` 的双层熔岩碎片云：外层保留原模型红色三角碎片，内层以 4,200 个小型实体碎片填充。右键云团会被鼠标黑洞吸收、标记已读并从白洞以新行星重生，且多个回收可连续进行。下班会触发红巨星、坍缩和超新星终局并炸毁所有行星；下次上班播放时间回溯并重新随机分配天体。视角使用无极点锁定的轨迹球控制；黑洞、白洞与太阳通过同一个屏幕空间透镜通道影响已经渲染的星场与天体。界面不绘制轨道线；WebGL 或本地模型不可用时降级为二维列表或低面占位模型。

页面生命周期内只创建一个 Canvas 和 WebGL renderer。阶段、计时、强度与标题变化原位更新；节点结构变化会释放旧场景对象后在同一上下文重建。页面隐藏时暂停动画，真正离开时释放 GPU 对象并主动结束上下文。详见 [WebGL 生命周期说明](docs/WEBGL_LIFECYCLE.md)。

> 生命周期已通过多节点浏览器压力测试；太阳系视觉仍会继续迭代，详见 `docs/HANDOFF_TO_CLAUDE.md`。

## 技术

原生 HTML / CSS / JavaScript + Python 标准库服务。没有 React / Vite / npm 构建步骤，也没有 `package.json`。可选的 CCDT 会话读取使用 ccdt 自带的 Node，其他功能无需 Node 运行时。

服务解释器是 `/usr/bin/python3`（3.10.12）；交互 shell 的 `python3` 可能是另一套 3.11 环境，不要默认两者相同。

| 文件 | 职责 |
| --- | --- |
| `index.html` | 主页结构、名钟 SVG、编辑和下班反思对话框 |
| `app.js` | 工作班次 / 计数、Codex 同步、飞书 / 小组件、图谱投影和挂载 |
| `state_store.py`, `state-client.js` | 后端 SQLite、事务与并发合并、前端启动加载与跨浏览器同步 |
| `styles.css` | 主页、旧卡片和二维降级、图谱 Canvas / 投影文字 / 详情浮层 |
| `graph-3d.js` | Three.js 恒星 / 行星 / 彗星 renderer |
| `assets/vendor/three.module.js`, `three.core.js` | 本地 Three.js r186，必须同时存在 |
| `card-order-core.js` | 状态排序：处理 / 倒计时优先，保持关注后置 |
| `codex_monitor.py` | 本地 SQLite + rollout 增量监听，模型、effort、阶段 |
| `run.py` | HTTP API / SSE、Codex app-server、SSH 桥接、日报窗口读取 |
| `feishu_notify.py` | 飞书签名、持久化 outbox、去重与发送 |
| `work-log.html`, `work-log.js` | 当前班次对话选择、MD / JSON 日报导出 |
| `history.*`, `work-history-core.js` | 班次日历、工作时长 / 次数、心情备注、补选对话归档 |
| `clipboard.*`, `clipboard-core.js` | 多剪贴板 TXT / MD，含 Markdown 表格渲染 |
| `todo.*`, `todo-core.js` | 今日待办条、独立待办页、分类 / 优先级 / 截止时间与排序 |
| `task-sync.*`, `task_sync.py` | Codex 增量对话归档、任务同步分析、人工审核与执行回传 |
| `runtime.*`, `runtime_monitor.py` | 本机 CPU / 内存、当前用户进程、TCP / UDP 监听端口，只读排查测试服务 |
| `widget_service.py`, `scriptable/*`, `scripts/*widget*` | iPhone 只读摘要、Scriptable 与令牌脚本 |
| `test_run.py` | unittest，部分测试通过 Node 执行 JS |

## 测试

### 本机 AI 对话来源

DeepSeek 来源支持本机 DeepSeek Harness 的 v4 会话文件：`~/.dsh/sessions/*/*/session.v4.jsonl` 或 `.jsonl.zstd`，可用 `DSH_HOME` 调整目录。压缩读取使用系统 `zstd`，按文件签名缓存；只读日志，不读取 provider 配置、账号信息或网页浏览器数据。正常完成且有用户输入与助手文本的回合用于计数，工具调用、内部上下文、思考内容、中断与报错不作为独立完成回合。界面使用 DeepSeek 标签和浅紫色，自动发现、7 天隐藏、日报/历史和任务同步复用同一来源引用。运行状态反映日志中的最近状态，不等同于检查远端模型服务是否仍在线；不支持直接读取 DeepSeek 官方网站或手机 App 的云端历史。

本机 AI 提醒现在由后台自动发现，每 30 秒扫描 Codex 状态索引与 Claude Code 主会话日志。已有卡片复用 ID、名称、已读状态及计数；近 7 天活动的其他主会话自动加入，内部子代理排除。连续 7 天没有活动后从当前提醒隐藏，再次活动后恢复原卡片。隐藏与重复会话合并展示不会删除数据库卡片、班次或已保存历史；定时提醒仍手动管理。

任务同步通过 `/api/task-sync/candidates?since=...&until=...` 核对窗口中的真实回合，只列出有内容的本机会话。候选范围不受提醒卡片是否存在、是否隐藏影响；初次不默认全选，上次勾选与当前候选的交集自动勾选，新出现的对话由用户决定。改变起点重新筛选，读取失败禁用收集以免使用过期候选。查看候选是只读操作，只有用户点击生成分析请求才创建快照并推进收集时间。

新建提醒可通过“对话来源”筛选 Codex / Claude Code。Claude Code 读取本机 `~/.claude/projects`（或 `CLAUDE_CONFIG_DIR`）中的主会话日志，支持完成提醒、班次计数、下班勾选保存、历史补选及日报导出；不会把子代理日志作为独立对话，也不会导出内部思考内容。

当前工作区仅跟踪本机 AI：SSH 不再自动列举、轮询或显示在主页、当前日报和下班选择中。原 SSH 卡片与历史引用保留在数据库；历史日报仍可显式读取旧远端引用（主机可用时），不会删除历史记录。

任务同步的来源同样支持 Codex / Claude Code 筛选，来源选择独立于提醒卡片。新勾选的对话直接从原始日志补读同步起点后的已有回合，不以加入时间作为下限。每次收集将所选来源和对话窗口冻结到本机私有 JSON 文件，后续分析请求沿用这个快照。默认起点保持上一次收集时间（包含毫秒）；手动改动起点不会被页面刷新重置。选中日志缺失或读取失败时不推进起点，SSH 来源不再收集。分析统管对话仍使用本机 Codex，Claude 是可选的输入来源。

### 本机运行状态

主页的“运行状态”进入 `runtime.html`。默认显示开发 / 测试和监听端口的进程，支持按命令、目录、PID、端口搜索，以及按 CPU、RSS 内存、运行时长排序。详情可查看父进程、启动时间、工作目录和脱敏后的命令；端口页显示监听地址、访问范围和当前用户可见的进程归属。

此功能针对 Linux，直接读取 `/proc`，端口使用系统 `ss`（iproute2），不需安装 Python 依赖。可见页面每 5 秒采样，后端共享 2 秒缓存；关闭页面不继续主动采样。首个样本的 CPU 显示“采样中”。默认不保存采样历史，不提供结束进程接口，不通过小组件公开。

“开发 / 测试”和“运行超过 6 小时”仅供排查，不能判断是否遗留或可安全结束。进程 CPU 按单核 100% 计，整机 CPU 按所有核心合计 100% 计。RSS 含共享页，不能直接相加。其他用户和受保护进程的详情不可见，容器使用独立网络命名空间时，端口也不在此列表内。

### 自动检查

```bash
node --check app.js
node --check graph-3d.js
/usr/bin/python3 -m unittest discover -q
```

## 文档

- [交接说明](docs/HANDOFF_TO_CLAUDE.md)
- [WebGL 生命周期说明](docs/WEBGL_LIFECYCLE.md)
- [圣体钟规格](docs/corpus-clock-twin-spec.md)
- [Big Ben 规格](docs/big-ben-clock-spec.md)
- [Prague Orloj 规格](docs/prague-orloj-clock-spec.md)
- [Bern Zytglogge 规格](docs/bern-zytglogge-clock-spec.md)
- [iPhone / Funnel / SSH 部署](docs/IPHONE_WIDGET.md)
- [圣体钟素材授权](assets/corpus-clock/attribution.md)

## 资源来源

- `assets/corpus-clock/chronophage-*-v2.webp` 派生自 Wikimedia Commons `Chronophage pol.jpg`，原作者 Rror，授权 CC BY-SA 3.0；加工与授权信息见 `assets/corpus-clock/attribution.md`。
- 金色钟盘、波纹、擒纵齿和三圈光缝由页面程序生成，几何结构参考 Corpus Clock 专利 US8218400B2。
- `assets/corpus-clock-reference.jpg` 仅作开发期造型参考保留，当前页面不再加载整张照片。
- Big Ben 的建筑、钟面、哥特数字、分格与指针均由页面程序生成；依据见 `docs/big-ben-clock-spec.md`。
- 布拉格天文钟的立面、天文盘和人偶由页面 SVG 重建，历盘使用项目内生成的分层 SVG `assets/prague-orloj/calendar-dial-v1.svg`。
- 伯尔尼 Zytglogge 的双盘、壁画与人物机关均由页面 SVG 重建。

未来计划逐步加入《星际拓荒》（Outer Wilds）的元素作为设计方向，但保留当前办公工具的全部功能；这不等于获授权复制其游戏素材。
