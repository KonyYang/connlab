# 第 6 章统一导入 · LLCR 和 CR

[方案 B](ui3c_results_worksheet.md)沿用[统一来源、集中确认与恢复](ui3d1a_measurement_import.md)。两个第 6 章入口共用一个工作区。Workbench 只导航，Matrix 决定适用范围，Word 的更新和交付仍走原流程。

## 从工作簿到结果

1. 用 Import data 或步骤内的 Import for step 选择 XLSX。受保护文件按当前项目在内存中读取。单步入口只筛选视图，切回全部步骤可继续处理同一来源。按内容复用已解析数据，同一项目改名可以保留来源别名。带有其他项目号的文件需单独核对。
2. 按 Group、完整步骤和阶段核对自动建议。多个类别合并到同一阶段，原始标签和坐标逐条保留。若缺阶段，先看未映射提示。重名、后缀不明或来源竞争需明确说明或有依据地排除，不能按行号补造测点。
3. 展开 Review 查看 Matrix 测点、试验条件、样品、判据和来源。先核对确认版的步骤选点，再使用适用的既有确认档案。只有数量、没有测点身份时不能证明完整。组合样品须选择分配段并核对 SN。相同组别、方法、条件、测点和实测样品的其他阶段可主动复用分配，判定仍逐项计算。
4. 在 Section 6 preview 和 Appendix preview 核对正文与统计。Compare workbook statistics 展示工作簿缓存及复算值。View readings 按需读取本阶段，可本地过滤、翻页、检查原始位置和计算过程。待核对的数值仅供查错。
5. 确认选中的有效项，或用 Save for later 先保存。复测和超限单独核对。确认使用本机 Project Leader，保留逐项签认和独立版本。只更新空白或该功能管理的草稿，人工文字单独保留。不会启动 Office、更新正式报告或标记执行完成。

## 判定与换版

- [解析](../../backend/domain/resistance_import.py)按表头、原始读数区、修正区和统计区的相对位置识别工作表。原值保留来源单位，计算统一使用 mΩ。LLCR 逐条减去适用的本体平均电阻。读取多个阶段不意味着每个后续阶段都计算 ΔR。After 的绝对上限仍是绝对电阻判据。
- ΔR 绑定同一本原件、同组、同类别、同样品与同测点的唯一有效初测。初测可先签认或同批签认。单步视图若看不到未确认的初测，切到 All steps 一起核对。改动初测草稿时，表格会立即提示对应 ΔR 待核对。初测事实改变、分配不一致、初测失效或被排除时，受影响的差值须复核。独立绝对阶段不引用初测数值。
- CR 按适用类别核对实测电流，用修正后的电压除以实际电流。缺少有效电流证据、样品不明或只有规定电流的记录保留待核对。温升共用原件时按同一来源身份读取，温升处理留给 3D-1D。
- [判定](../../backend/domain/resistance_review.py)按未舍入的逐点值比较，复算最小、最大、平均与样本标准差，单点标准差按现有口径为零。按原有统计精度核对缓存。缓存全空时只使用可追溯原始值复算，部分缺失或冲突须核对。当前预览统一显示三位小数，历史发行版显示位数可不同。
- 已确认 Matrix、可用旧 LLCR Dataset、已有报告映射及手工草稿分别核对。旧 Dataset 占用的步骤不能再产生独立有效签认。历史判定和原始文件保留，未触发迁移、回填或改写。专业预览不替代正式 Word 的 Coverage 或审核状态。

- 明确写出处理条件时，须同时核对阶段、完整 Step 和处理条件。比如同为 Final，热冲击后与湿热后不能互认。历史表头只写 Initial LLCR 或 Final LLCR 时仍按步骤和阶段核对。标签无法对应时先查原件与 Matrix，不能凭顺序或相同限值替代。
- [复合备注](../../backend/domain/measurement_facts.py)按组、步骤、专业和阶段分辨明确的失败、未测、中止及复测。ΔR、∆R 和 Delta R 均可作为语句开头的专业主语，多个中间阶段按原始阶段名和处理条件消歧，语句排列顺序不改变归属。初测正常而终测失败时仅终测待核对。初测异常还会阻断依赖它的 ΔR。范围不清的相关候选保留核对，原稿、人工文字和历史签认保留。草稿中的 Pass 文字不能证明签认当前有效。

## 存储与复验

沿用两张追加表、项目库原件、事务、快照与恢复机制。新解析版本为 `worksheet.resistance.v3` 和 `worksheet.ir-dwv.v4`。对 v1/v2 电阻和 v3 IR/DWV，[读取时](../../backend/application/report_authoring/measurement_recheck.py)核验留存原件，按新规则只读复查并缓存有限的块指纹。原件、事实和适用性未变化的独立块可继续沿用签认。原件缺失或变化需先恢复，复查差异按提示重新选择原件并核对。更早的 IR/DWV 记录仍须重新导入。重选旧版原件时追加解析记录，不改写旧版。轻量恢复也核对初测依赖、计划和草稿版本。恢复前保留数据库、库及原件的同版副本，仅在隔离目录验证。使用旧客户端前先还原匹配的快照，避免旧版写入新记录。

补修复验覆盖[复合备注及换版](../../tests/integration/test_measurement_stage_notes.py)、[阶段与条件](../../tests/unit/test_resistance_phase.py)及[旧签认复核](../../tests/integration/test_measurement_revalidation.py)。

回归入口包括[解析](../../tests/unit/test_resistance_import.py)、[判定](../../tests/unit/test_resistance_review.py)、[导入与恢复](../../tests/integration/test_measurement_resistance.py)和[界面](../../frontend/src/features/report-workspace/ResistanceImport.test.tsx)。用 018 对照正文和附录，用 021 验证阶段冲突，用 07-013 对比两版原件、重复标签及双类别，用 031 核对规定电流。原始读数不足的项目不能作为通过样本。分别记录读表、复算、请求、快照和浏览器可用耗时，3D-1E 按相同口径继续评估。

## 2026-12-17 复合备注 P1 修订证据

以 07-013 Group 2 双类别四阶段工作簿的内存副本，在 `HP!B106` 使用 `Group 2 Final ∆R passed, ∆R After Thermal Shock failed`：

| 阶段 | 修复前异常顺序 | 修复后首次导入 | 集中签认及恢复后 |
| --- | --- | --- | --- |
| Initial LLCR | Pass，可保留签认 | Ready · Pass | Confirmed · pass |
| ∆R After Thermal Shock | 错误 Pass，可错误保留签认 | Review · pending | Review · pending |
| ∆R After Cyclic Temperature & Humidity | Pass，可保留签认 | Ready · Pass | Confirmed · pass |
| Final ∆R | 被错误归属 failed | Ready · Pass | Confirmed · pass |

交换语句顺序、使用 ΔR/∆R/Delta R、多个中间阶段、共享测试名及含连接词的阶段名均走相同归属规则。嵌套阶段名的两个独立出现按原始位置保留；不完整或未知处理条件使全部可能中间阶段复核。显式 Group 集合改变时清除上一组专业上下文；IR/DWV 后出现显式 ΔR 时，后续省略主语的 After 语句继承 ΔR，不回到 IR/DWV。

- 换版、重新打开、重选原件、第 6 章轻量恢复均检查逐阶段状态及未受影响签认时间。中间阶段覆盖 `failed`、`not tested`、`retest`，歧义候选不得保留有效 Pass。
- A→B 快照恢复使用真实 source/review/worksheet drafts，在另一隔离实例确认完整视图与轻量恢复均为 confirmed；签认人、时间、版本、原件 SHA 和 request receipt 保持一致，重复确认不新增修订。
- 隔离浏览器沿 Matrix → Workbench → 第 6 章统一入口完成上传、集中确认、返回及重开复用。最终截图：`C:\Users\White\.agent-browser\tmp\screenshots\screenshot-1797470098166.png`。后续跨 Group 状态机修复不改变该同组路径，由对应单元及集成回归覆盖。
- 最终相关测量回归为 `310 passed, 3 skipped`；跳过项是未配置可选真实资料环境。三轮独立只读审查后最终结论为 GO，无 P0/P1 阻断。
- 完整 `not office_integration` 门禁按 625 个测试文件分组完成，汇总为 `7071 passed, 66 failed, 17 skipped, 311 errors, 31 deselected`。在 `master` 基线上运行其中 7 个代表性失败文件得到 `28 failed, 114 errors`，失败类别相同，均集中在 Windows 文件锁/属性、环境变量隔离和既有报告文件夹具；测量、IR/DWV、签认换版及快照文件没有新增失败。
