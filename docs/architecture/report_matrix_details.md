# Matrix 与 Report Editor 的计划和执行明细

工程师在报告里改一次计划，Matrix 及第 4、5、6 章使用同一份已确认数据。只有实际执行需要分行时才展开第 6 章。Word 预览和生成读取当前投影，已有输出不参加联动。

## 工程师的入口

| 工作 | 操作 | 生效范围 |
| --- | --- | --- |
| 普通外观检查 | 一行录入或接受建议，勾选 Done | 沿用自动保存，照片可选 |
| 增加计划测试 | 第 6 章行旁的 ＋ → Insert test step，选位置和项目，Apply | 当前组重新编号，更新计划和三个章节 |
| 调整组内顺序 | 第 4 章的组别单元格打开计划操作，或输入可确定的顺序调整后按 Enter | 确认具体插入、移动或移除，复杂歧义回 Matrix 处理 |
| 改标准、条件或要求 | 第 5 章 Edit plan，确认范围后 Apply | 本步骤、本组、已选或全部相关步骤，跨组需要主动选择 |
| 修改报告措辞 | 直接改第 5 章表格 | 保留人工文字。数字、单位和可识别的 EIA-364 编号冲突需纠正或改计划 |
| 仅细分执行 | 第 6 章 ＋ → Add execution detail | 只在该父步骤下增加一层，计划及费用粒度不变 |

已有普通结果首次展开时，用 Keep existing result in 选一个空明细。结果、Comment 和 Done 只带到这一行，再按其要求重新检查。单独的观察、测量签认、已留档专业数据或复测不能按普通结果搬移。有数据的明细要先明确清掉其结果及引用才能删除。全部移除后恢复普通行，不恢复拆分前的 Done。

Duplicate 和 Copy from step 仅复用结构。Paste rows 接受 Excel 的制表符分隔列，依次为 Test、Requirement、Step Description、Condition。复制不继承读数、判定、Done、豁免或证据。

## 读写边界

1. [计划入口](../../backend/api/routes_report_plan_steps.py) 的 GET 返回当前 Matrix 和报告坐标。POST 持有当前计划写入权后再次检查两者、项目状态和未确认草稿。[计划调整](../../backend/application/report_plan_steps.py) 复用 Matrix 草稿与确认事务。应用前检查新章节投影，防止已撰写的单元格丢失。任一环节失败即回滚。
2. 每个计划步骤按 `step_id` 识别，测试条件和证据依赖 `execution_scope_id`。显式来源随调整传递。同名、同号和相邻位置都不能替代身份。改号后重新定位照片、结果与费用配置，历史回执保留原貌。纠错保留读数供重新确认，重新测试从空结果开始。
3. [执行明细](../../backend/application/report_authoring/execution_details.py) 保存在父步骤的现有工作表修订中。每条有独立 `detail_id`，显示号按父序号和明细顺序生成。用请求标识、Matrix 修订、工作表版本和原 Done 防止重复或过时写入。两窗竞争时保留输入。仅在同一执行范围、原结构可核对时提供合并新增行和已存结果的操作。
4. [引用](../../backend/application/report_authoring/detail_references.py) 按项目内保留来源、照片来源、当前测量或唯一的去号表题和表格内容解析。阶段单独保存。改号只更新可确定的系统引用。来源失效、重名歧义或手打旧编号需复核，避免把无关保存当成核对。自由文字中的所有语义无法自动识别。
5. [输出](../../backend/application/report_authoring/current_projection.py) 基于同一份候选内容展开六列结果并核对回读。第 4、5 章保留父步骤，第 6 章有明细时只输出明细。普通编辑不写已有 Word。空白 E-036 默认按计划输出，选中 Expand in Test Record 才在匹配当前计划的生成路径中展开。计划视图仍显示父步骤，旧记录和报告的子号不互相匹配。
6. 入口面向单份当前 Matrix 和可追踪的模板表格。已签发、已有正文结果、自定义布局、旧格式及不可判定的单元格保留保护。项目库导入核对身份与明细归属。没有新增独立执行库或历史版本选择器，含明细项目应使用支持明细的客户端继续编辑。

## 专业测量和签认

独立的压降步骤使用计划指定的电流和电压限值。以本例为例，确认 CR 表中的实测电流为 75 A，把 V 或 mV 换算成 mV 后，按未舍入的各点读数与 15 mV 比较。仅标称电流、电流不符或无法确定单位时需要复核。换算电阻另列，曲线引用和 LLCR 均不提供这一步的判定。

需要改序时，先改计划再签认。专业确认记录绑定当前计划和结果表上下文，改号或条件调整涉及签认时保留原计划并提示具体步骤。在同一份自动生成的空白结果表上补脚注，保留已核对的专业读数。含明细时统一使用当前报告的预览和生成入口，阻止旧的独立工作表写回破坏原表结构。

## 完成与判定

[明细规则](../../backend/application/report_authoring/detail_outcomes.py) 将 Done、完成和合格分开。父步骤在工作台计一次，显示已完成明细数和适用总数。

- 有效 Pass、Acceptable、Fail 和有依据的 Ref. 或 Refer 计完成。Fail 保留失败，引用不算合格。只记录曲线的行使用引用，独立限值项目单独判定。
- Pending、进行中、缺读数、单位或判定冲突、无效引用不能计完成。工作稿不输出未确认或待核对的读数。
- N/A 需要原因并从适用数中剔除。全部不适用时保留复核。原因、内部来源标识及客户豁免不进入报告正文。修改读数后重新核对客户副本资格。

## P0–P5 回归清单

在隔离项目和模板副本上复现 DL-2026-04-015 的结构。表中读数为验证用例，不能当作原报告签认。

| 阶段 | 操作与预期 |
| --- | --- |
| P0 | 普通行只需一次 Done，重开和工作台一致。以相同数据比较普通读取、保存和完成的耗时及查询数 |
| P1 | 两次同名测试互换、移回及重复插入，原读数与照片跟随正确步骤。过时请求无权覆盖新内容 |
| P2 | Group 7 的 Step 2 后插入 Visual Examination，外观检查变成 1,3,6。原 3-1 至 3-3 变成 4-1 至 4-3。只改 Group 8 的 LLCR 要求时 Group 7 保持原值 |
| P3 | 插入前 Group 7 有 5 项计划和 7 行输出。MFG、温升 12.6°C @ 75 A、压降曲线分别占 3-1 至 3-3。Step 4 的 13.8 mV @ 75 A 按 15 mV 独立判定。插入后输出 8 行 |
| P4 | Group 8 有 5 项计划和 9 行输出。Step 3 展开温升、压降曲线、初始稳态、循环、循环后稳态。两次稳态的 12.8°C 和 13.2°C 共用 Table 6，区分 Initial 和 After cycling |
| P5 | 核对两窗写入、草稿、保护、重新打开、项目库恢复、工作台、客户副本、预览与真实 Word 分页。检查已生成文件的内容不随后续编辑变化 |

定向回归入口为 [计划](../../tests/integration/test_report_plan_steps.py)、[明细](../../tests/integration/test_report_execution_details.py)、[压降和签认](../../tests/integration/test_report_voltage_drop.py)、[引用](../../tests/unit/test_report_detail_references.py)、[客户副本](../../tests/integration/test_current_workspace_customer.py) 和 [前端操作](../../frontend/src/features/report-workspace/ReportStepWorkflow.test.tsx)。完整验证按仓库测试脚本依次运行 Python、Frontend 和 Office 套件，Office 需要安装桌面版。
