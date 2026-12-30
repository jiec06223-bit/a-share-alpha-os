# A-Share Alpha OS · 云端 24/7 无人值守自动运行与自进化部署指南

本系统已完整改造为 **「云端 24/7 免服务器全自动架构（GitHub Actions + GitHub Pages + 双擎自进化 + 微信推送）」**。部署完成后，**哪怕你的本地电脑彻底关机**，云端也会在每个交易日准点完成：

1. **`09:40`（北京时间）早盘 T+1 盯盘**：自动检查模拟仓持仓是否触发紧止损、动态移动止盈或目标止盈，执行模拟卖出并推送微信预警。
2. **`14:35`（北京时间）尾盘实盘决策**：自动拉取全市场 5500+ 股实时宽度、情绪温度、主力资金与候选池，由**大模型 + 量化双擎**自动模拟买入/卖出/空仓（严格 T+1、100 股整数手、万 2.5 佣金 + 千 0.5 印花税），记录影子观察并推送**微信尾盘操作卡**。
3. **`15:20`（北京时间）收盘复盘与自我进化**：
   - 自动结算当日净值与跑赢沪深 300 幅度，核验此前空仓是「避险成功」还是「踏空预警」；
   - **引擎 1（滚动遗传算法锦标赛）**：基于最新 6 个月 + 近 35 日近期行情高权重滚动测试 12 组突变参数子代（含防过拟合样本外回撤守卫），自动寻优更适应当下市场风格的止损、仓位、准入阈值与因子权重；
   - **引擎 2（云端大模型深度反思）**：若配置了任一大模型 API Key（DeepSeek / Gemini / 通义千问 / OpenAI），自动结合今日实盘得失与遗传锦标赛结论，**完全自由改写下一代 `ACTIVE_PROMPT.md` 与 `active_strategy.json`（`Gen N → Gen N+1`）** 并撰写复盘日记（未配 API Key 时由引擎 1 100% 独立完成进化与日记生成，零费用永不中断！）；
   - 自动将进化后的新大脑提交回 Git 历史留档、推送**微信收盘进化日报**，并自动更新 **GitHub Pages 在线看板**。
4. **手机/电脑随时打开在线看板**：不仅能看到最新净值曲线、模拟成交与 `Gen 1 → Gen N` 提示词进化树 Diff，**浏览器打开时还会自动直连腾讯实时行情 CDN，盘中每 20 秒实时跳动大盘指数与模拟持仓浮盈！**

---

## 方式一：一键脚本部署（最省事，3 分钟搞定）

在 Windows PowerShell 中直接运行：

```powershell
powershell -ExecutionPolicy Bypass -File "E:\A-Share-Alpha-OS\deploy_to_github.ps1"
```

脚本会自动帮你检查安装 `git` / `gh`、网页扫码登录 GitHub、创建仓库、推送 `E:\A-Share-Alpha-OS` 全部代码与已预进化好的 `Gen 3+` 状态、引导填写可选密钥、开启 GitHub Pages 并触发首次云端运行。

---

## 方式二：纯网页手动上传（无需本地敲命令行）

1. 打开 [github.com/new](https://github.com/new) 新建一个 **Public** 仓库（例如 `a-share-alpha-os`）。
2. 将 `E:\A-Share-Alpha-OS` 目录下的所有文件上传到该仓库 `main` 分支（注意包含隐藏文件夹 `.github/workflows/autonomous_trader.yml`）。
3. 进入仓库 **Settings → Pages**，在 **Build and deployment → Source** 下拉选择 **`GitHub Actions`**。
4. （可选）进入仓库 **Settings → Secrets and variables → Actions → New repository secret** 添加：
   - **大模型双擎（任选其一，不填也能靠纯量化遗传算法自动进化）**：
     - `DEEPSEEK_API_KEY`：DeepSeek 开放平台 API Key（中文量化推理性价比极高，一天几分钱）
     - 或 `GEMINI_API_KEY`：Google AI Studio 免费/付费 Gemini API Key
     - 或 `DASHSCOPE_API_KEY`：阿里云百炼通义千问 API Key
   - **微信实时推送（任选其一）**：
     - `PUSHPLUS_TOKEN`：打开 [pushplus.plus](https://www.pushplus.plus/) 微信扫码即领免费一对一推送 Token
     - 或 `SERVERCHAN_SENDKEY`：Server酱 SendKey
     - 或 `WECHAT_WORK_WEBHOOK`：企业微信群机器人 Webhook 地址
5. 点击仓库顶部 **Actions → A-Share Alpha OS · 24/7 Cloud Autonomous Trader & Self-Evolution → Run workflow**（周末测试把 `force` 选为 `true`），1 分钟后即可在 **`https://<你的GitHub用户名>.github.io/<仓库名>/`** 打开你的专属云端实时进化终端！
