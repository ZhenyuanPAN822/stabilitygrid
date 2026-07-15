<div align="center">
  <h1>StabilityGrid</h1>
  <p>
    <img alt="Python 3.8+" src="https://img.shields.io/badge/Python-3.8%2B-07130f?style=flat-square">
    <img alt="30 项测试" src="https://img.shields.io/badge/tests-30%20passing-e7b72f?style=flat-square">
    <img alt="本地优先" src="https://img.shields.io/badge/local--first-BYOK-6fd0ac?style=flat-square">
  </p>
  <p><strong>AI 金融体系压力与传染实验室</strong></p>
  <p><a href="README.md">English README</a> · <a href="docs/METHODOLOGY.md">方法</a> · <a href="docs/API.md">API</a> · <a href="docs/SECURITY.md">安全</a></p>
</div>

## 问题

单家机构的静态比率无法说明压力如何跨越金融网络。一次资产损失可能继续变成存款流失、火售、交易对手违约与融资撤回。

## 为什么现有方式不够

单体压力计算器看不到双边和价格反馈；黑箱系统分数不解释节点为何失效；无约束 AI 可以讨论系统风险，却没有勾稽资产负债表和敞口。

## 这个项目做什么

StabilityGrid 把机构资产负债表、双边敞口网络和显式情景转成可复现的系统风险地图。本地确定性模块计算直接损失、流动性压力、火售、逐轮传染、网络诊断、逆向压力阈值和行动方案；可选 BYOK AI 只能解释保存后的结果。

## 核心功能

- 对贷款、证券和其他资产施加可配置损失冲击；
- 区分受保存款与未受保存款，模拟数字化挤兑、存款 beta 和短期批发融资收缩；
- 对全部机构的证券出售做同步固定点清算，避免结果依赖 CSV 机构行顺序；
- 逐轮传播借款人违约造成的交易对手损失，以及融资方违约造成的资金撤回；
- 计算有向网络密度、集中度、强连通分量、借贷中心性和损失传播排名；
- 先扫描 256 个严重度点并标记非单调区间，再对最早穿越做 24 轮局部二分；
- 提供网络图、级联时间线、资本 × 流动性矩阵、机构台账和 what-if 滑杆；
- 导出体系行动方案、决策记录和完整分析 JSON；
- 提供本地历史、恢复、进度、取消、错误分类、Provider 测试和 token 用量。
- 明确报告级联是否 `converged`、是否 `truncated` 以及尚未传播的违约。

## 演示

![StabilityGrid 完成后的区域 CRE 压力：体系状态、违约、损失、逆向阈值、有向传染图和资本流动性矩阵](docs/assets/stabilitygrid-overview.png)

![StabilityGrid 从数据装载、体系地图到行动指令的真实本地流程](docs/assets/stabilitygrid-demo.gif)

## 快速开始

```powershell
git clone https://github.com/ZhenyuanPAN822/stabilitygrid.git
cd stabilitygrid
python server.py
```

打开 [http://127.0.0.1:8000](http://127.0.0.1:8000)，选择一个内置情景，然后点击 **Run full system stress**。

运行测试与烟雾测试：

```powershell
python -m unittest discover -s tests -v
python scripts\smoke.py
```

## 输入 / 输出示例

### `institutions.csv`

必填列：

`id,name,type,total_assets,cash,liquid_assets,securities,loans,deposits,short_term_funding,long_term_debt,equity,rwa`

可选列：

`insured_deposit_share,deposit_beta,market_depth,notes`

所有金额必须使用同一个单位。内置案例使用 `USD mn`；产品不会自动换汇。

### `exposures.csv`

必填列：`lender_id,borrower_id,amount`

可选列：`lgd,secured_share,funding_dependency,instrument`

CSV 中的 `lender_id → borrower_id` 表示债权/融资方向。借款人违约时，损失反向传给贷款人；融资方违约时，依赖该融资方的借款人会遭遇资金撤回。

### `scenario.json`

主要参数包括：

- 资产冲击：`loan_loss_rate`、`securities_haircut`、`other_asset_loss_rate`、`type_shocks`；
- 融资冲击：`deposit_runoff_rate`、`uninsured_runoff_multiplier`、`rate_shock_pct`、`wholesale_funding_withdrawal`；
- 传染参数：`counterparty_lgd_multiplier`、`fire_sale_haircut`、`market_impact`、`max_rounds`；
- 阈值：`capital_threshold`、`default_capital_ratio`、`liquidity_default_gap_pct`；
- 逆向压力：`reverse_target_defaults`、`reverse_target_equity_loss_pct`、`reverse_max_severity`。

未知字段、重复机构 ID、自我敞口、无法对应的网络节点、非有限数值和越界比例都会被明确拒绝。

## 工作原理

```mermaid
flowchart LR
    A[机构资产负债表] --> D[通过校验的体系状态]
    B[双边敞口网络] --> D
    C[显式压力情景] --> D
    D --> E[直接资本与流动性损失]
    E --> F[火售价格反馈]
    F --> G[交易对手违约与融资撤回]
    G -->|新增阈值突破| F
    G --> H[网络诊断与级联时间线]
    D --> I[逆向压力搜索]
    H --> J[体系行动方案]
    I --> J
    J --> K[可选的证据约束 BYOK AI 解释]
```

直接损失由贷款损失、证券折价和其他资产损失组成，并乘以机构类型系数和复合 `severity`。存款流失根据受保比例、未受保存款倍数和存款 beta 计算，短期批发融资另外收缩。

现金与流动资产先吸收资金流出。如果仍有缺口，引擎出售可出售证券；折价随体系累计出售压力上升，并受机构 `market_depth` 调节。出售所得补充流动性，折价损失减少权益。当权益耗尽，或未弥补的流动性缺口超过资产比例阈值时，机构进入违约。

每一批新违约会启动下一轮：

1. 贷款人确认 `敞口 × LGD × 抵押回收调整`；
2. 依赖已违约融资方的借款人遭遇资金撤回；
3. 新现金缺口触发第二轮火售；
4. 新的资本或流动性违约成为下一轮传播源。

逆向压力测试保持情景结构不变，先扫描 256 个严重度点找最早穿越，再做 24 轮局部二分；检测到的非单调区间会被显式报告。输出是当前输入和假设下的确定性边界，不是概率或预测。方法细节见 [docs/METHODOLOGY.md](docs/METHODOLOGY.md)。

## 使用场景

- 金融稳定或机构内部的桌面压力演习；
- 银行流动性、存款挤兑和融资反馈研究；
- 网络传染与逆向压力测试教学；
- 检查哪些敞口网络缺口会改变行动方案。

## 五个真实感案例

| 案例 | 主要机制 |
|---|---|
| `regional_bank_web` | CRE 损失、未受保存款流失、区域银行与券商连接 |
| `digital_deposit_run` | 48 小时数字化挤兑、结算信用、货币基金 repo |
| `repo_market_freeze` | 券商融资冻结、CCP、养老金和 repo 网络 |
| `insurer_bank_loop` | 久期损失、再保险应收款、银行授信循环 |
| `resilient_diversified_core` | 无基准违约的多元化韧性对照组 |

所有机构和数字均为合成数据，不代表任何真实机构。

## BYOK AI

Provider 面板支持离线 mock、OpenAI-compatible（含 OpenAI、OpenRouter、DeepSeek 预设）、Anthropic Messages、Gemini 以及自定义 HTTPS / 本地 loopback 接口。

AI 提示词由后端严格白名单构造，调用前显示发送预览和指纹。原始机构行、双边边、CSV notes、导入文件、凭证和原始校验 warning 文本不会发送；warning 仅保留不含标识符的分类与计数。网络派生摘要需要用户显式同意，并锁定到已完成任务。Provider 响应必须通过规范化 JSON schema。AI 文本保存在确定性结果旁边，不会写入或覆盖模型字段。

API key 只在请求期间使用；任何持久化前都会按本次精确 key 对完整 Provider 结果递归脱敏，包括普通 text/model 字段中的回显。错误记录只保存安全白名单字段。自定义远程地址必须使用 HTTPS；DNS 解析会固定，私网/link-local/metadata 地址被拒绝，重定向被禁用，响应有大小上限。本地 loopback HTTP 可用于本机中继。设置 `STABILITYGRID_MOCK=1` 可强制使用离线 mock。

## 本地历史与取消

默认历史数据库位于 `~/.stabilitygrid/tasks.sqlite3`，可通过 `STABILITYGRID_DATA_DIR` 修改。恢复任务会还原输入文件和完整分析，但不会还原 API key：当前写入会移除凭证字段和精确 key 回显，启动迁移也会重洗旧版 `bundle_json` 与 `error_json`。

AI 解释在本地后台任务中运行。取消与结果采纳使用原子状态转换；已取消任务不会被迟到响应覆盖为完成。已建立的上游 socket 仍可能在远端完成，但结果不会被采纳。

所有本地写接口都要求进程级 CSRF token、loopback Host、同源请求，并在适用时要求 JSON。情景 override 会重新执行完整数值边界校验。

## 项目结构

```text
domain/ingest.py     三文件 schema 与质量校验
domain/engine.py     资本、流动性、火售与级联
domain/network.py    有向网络诊断
domain/reverse.py    24 轮阈值二分
domain/actions.py    行动方案与决策记录
app/                 HTTP、SQLite 任务、BYOK 网关
web/                 工业指挥图前端
fixtures/            五个合成体系案例
tests/               单元与端到端测试
```

## 路线图

后续可增加司法辖区资本口径、抵押品与衍生品、时间步管理动作、校准包，以及按用户配置费率计算的 Provider 成本估计。它们不是当前能力。

## 限制

- 这是静态资产负债表情景模型，不估计概率、市场价格或内生管理行为；
- 结果受上传敞口网络覆盖度约束；衍生品重置成本、日内流动性、保证金、担保和表外承诺需要由用户显式建模；
- 资本口径为权益/RWA，并非某一司法辖区的完整监管资本框架；
- 挤兑、LGD、融资撤回和折价均为情景假设，不是拟合预测；
- 系统重要性分数是排序信号，不是违约概率；
- 本工具用于研究与决策支持，不构成监管建议、正式申报或投资建议。

## 许可证

MIT，见 [LICENSE](LICENSE)。
