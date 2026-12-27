# Workspace Test Status 与执行进度

W1-A/B 更新了[原组别完成设计](architecture/group_completion.md)中的操作与汇总口径。旧的 Completed 勾选入口已从 Workspace 移除，已保存的人工完成事件、签名、时间和管理备注继续保留。Report 第 6 章是唯一录入 Tested 和报告正文的页面。组别管理备注只在 Test Status 详情中编辑，不参与 Word 内容或报告输入指纹。

[UX-02 工作表与步骤状态](operational/ux02.md)补充了明确勾选时的受控确认、执行单独登记和步骤图例。已测待核使用 ◐，只有本轮有效的核实通过才使用绿色 ✓。组头完成标志仍按组别执行事实计算。

## 数据来源与边界

- Report 的 worksheet/tested 和 Workspace 的 group-completion 共用 [执行快照](../backend/application/report_authoring/step_execution.py)。以项目、当前确认版 Matrix、组、行、完整 token 定位，逐版回放已有执行事件。同一行的首末检、后缀步骤分别处理。没有可靠记录时为 Unknown，取消后为 Not tested，均不推断运行时间。
- [进度规则](../backend/domain/group_progress.py)分别统计 Matrix 总步骤、适用步骤与允许批量操作的步骤。只有当版仍有效的 N/A 签认或覆盖整步的有效专业 N/A 可减少适用数。正文双栏尚未写全可以单独待核，原文被改写而失效的排除须回到分母。样品覆盖或循环等实际执行限制继续计入分母。整组只变化可操作的行，范围改变则拒绝旧命令。迟到的 N/A 保留既有执行历史，撤销或依据过期后要求重新核实旧勾选。Undo 恢复实际变更前的事实和时间。
- [组别汇总](../backend/application/group_completion_service.py)要求身份可核实、适用数大于零、全部适用步骤有效已测。全 N/A 单列。历史人工完成只能在 lineage、签名和连续版本均匹配且没有反证时补充组完成，永不补造逐步记录。备注追加沿用原签认版次，并校验最近事件 ID。旧版本明确取消的事实可否定更早的人工完成，不向新版继承 Tested。
- [工程核验](../backend/application/report_authoring/status_evidence.py)按步骤分别识别有效工程判定、明确的人工失败、既往失效依据、专业来源和 Word 写入。复用原观察签认、测量复核、有效 LLCR 数据集和已保留结果的校验。多项失败按步骤去重，部分待核可与失败并存。只有动态完成、全部适用步骤均核实通过且无遗留问题时才显示 Pass。Accept. 单独待核。
- 第 5 章合并列出初测与 ΔR 判据、第 6 章按阶段列出时，沿用 [Report 的正文核对](../backend/application/report_authoring/worksheet_adoption.py)。目标唯一且原文或回执核对通过后，人工 Fail 在草稿阶段就显示 Fail reported。写入数只看当前 Word 非空正文。判据仍须复核，正文不会产生工程签认或改变 Tested。目标歧义或原文冲突时，不能用旧回执恢复人工失败。
- 汇总输入缺少某一步草稿时，只有当前正文回执与 Matrix、目标行、上下文和原格内容完全对应，且差异仅在判据时，才能按回执恢复该步的正文事实。只识别回执明确记录为人工写入的列。已有草稿仍按原流程检查冲突及撤销。复验时分别传入全部草稿、仅 54 步普通草稿及空草稿集，保存后的 84 步应得到相同的人工失败数和写入数。
- [项目列表](../backend/infrastructure/storage/repositories/progress_reads.py)批量读必要 Matrix、草稿和历史。仅有当前 N/A 候选时按需复核原文和相应专业来源，不逐项目构建 Word 或运行完整 Coverage。有外部依据或专业资料尚未核实时显示待核，具体失败和定位以当前 Workspace 为准。受保护的历史文档若无法安全读取表格，Workspace 统一提示到 Report 查看原件。列表仅用执行计数表示测试进度，原项目生命周期不变。
- 页面只读派生汇总。通过变更通知、焦点恢复和重新打开更新，按项目、Matrix 和请求代次隔离响应。没有新增数据库、定时轮询、自动关闭或发行。输入、勾选和浏览不请求 Office 渲染。项目入库时的自动可移植快照仍属于原写入流程。

## 风险与复验

使用临时库和独立文件副本。保持报告原件、已发布交付物和 Dev 冒烟数据不变。

1. 打开 003，核对 17 sets、3 步，同一行首末检分别勾选。全选后取消和 Undo，返回 Workspace 检查计数和原定位。历史 Word 的 Pass 不增加 Tested。
2. 004 全选 84 步且零签认，应为 12/12 组完成、工程待核。混合样本中分别筛选 Failed、Reported failures、Open groups，检查分母不随搜索改变。点组详情进入对应 Report 步骤。
3. 对照七步中有效 N/A、部分执行和未知三种情形，分别应为 6/6、6/7、6/7。核验执行矛盾、过期排除、整组操作和撤销范围。仅当简单连续序列可确认下一待测步骤时给出 Next。
4. 历史组补录后取消，编辑或清空备注、刷新、换版和项目库恢复均不得复活旧完成。两窗口同时改备注时，落后窗口保留输入供比较。关闭、提交和发行保护继续生效。
5. 修改 Tested 后复核预览仍有效，保存 Word 后核对 Tested 未变，管理备注未出现在文档中。更换专业来源、初测基准或手改 Word 时，检查受影响的结果进入复核且文件未被改写。
6. 在 004 隔离副本中为全部 84 步录入 Review sample 和 Fail。保存前后 Reported failures 均应列出 84 步，Word 写入数从 0 变为 84，30 步保留判据复核，工程签认为 0。分别用空结论和成功结论复验，再从筛选结果定位第 1 组第 2 步。

回归入口包括 [汇总](../tests/integration/test_workspace_progress.py)、[专业证据](../tests/integration/test_status_evidence.py)、[历史连续性](../tests/integration/test_group_completion_api.py)、[项目库恢复](../tests/integration/test_project_library_step_execution.py)和 [Report 执行](../tests/integration/test_worksheet_tested.py)。完整测试入口见 [README](../README.md#verify)。

暂停、中止、恢复与补测详见[组别管理与恢复](operational/workspace_group_exceptions.md)。W2 处理计划、运行时间与 Clarizen ECD。W3 处理 Excel Test Status。当前 Est. 仍是项目预计日期。
