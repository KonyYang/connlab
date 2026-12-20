# B3-B　内部报告阶段性创建、联合保存与预演

适用 `TASK_UI_3DR4B3B_INCREMENTAL_REPORT_SAVE`。承接 [B3-A 计划](report_b3a.md)、[B1 签认与采用](report_b1_contract.md)、[P2 隔离构造](report_b2_p2.md)。本页说明接入后的日常路径。旧方案中先存照片、再存某个章节、最后单独写入结果的操作顺序已被替代。

## 操作及边界

两个入口都进入完整 Report。首次由模板准备可编辑的内部底稿，工程师点击 Create report 才生成项目文件。续改使用 Save report。眼睛按钮或 Alt+P 可选，不要求预览后才允许保存。用户明确发起的模板替换、同名原件替换、人工结果接管、结论核实、升版、客户版、送审与发行仍各用原有专门流程，不授予普通保存这些权限。

- [ReportContentEditor](../../frontend/src/features/report-workspace/ReportContentEditor.tsx) 从 [previewScope](../../frontend/src/features/report-workspace/previewScope.ts) 收集整份报告的编辑。当前焦点不决定写入范围。输入法组字、操作在途、不可安全关联的原件等保留保护。已有同名或替换目标时使用显式核对路径。
- [reportDrafts](../../frontend/src/features/report-workspace/reportDrafts.ts) 在浏览器本地保存章节文字、表格及初版修订编辑，按项目、Matrix、报告版本、输出及摘要核对。台账选择仍沿用设备编辑器。当前未上传的文件在本次编辑中保留，刷新后文件名只提示重选。不同窗口或来源不匹配保留差异供核对。浏览器存储被清理或写入失败时不保证恢复，不能把本地缓存当作服务器备份。
- 工作表仍使用原逐行版本、签认、撤销及独立自动保存。未送达的内容在提交时参与排除与引用检查。不根据已有文字补造工程判定。建议、主动清空、未确认、撤回、Pending、未核实的专业证据均不产生新的有效 Pass，保留既有人工 Word。Fail 和 N/A 按现有签认与证据规则处理。无法核实的旧值不作为发行依据。
- [useReportSave](../../frontend/src/features/report-workspace/useReportSave.tsx) 核对请求、项目、版本、计划和文件回执。[reportReceipt](../../frontend/src/features/report-workspace/reportReceipt.ts) 按章节、块、图组及实物槽位回填未采用的部分。一个请求可以同时有已写入与排除项。无法唯一映射时保留早期草稿供核对，不能用新文档的位置猜测原稿身份。

## 一次构造和发布

1. [路由](../../backend/api/routes_report_preview.py) 的 `POST /preview` 和 `POST /save` 使用同一个 mode=save 请求结构。访问前缀为 `/api/projects/{project_id}/report-workspace/authoring`。预览只在临时副本排版。占用或保护状态下能安全读取时仅查看原稿。原稿查看不产生采用权限。
2. [save_inputs](../../backend/application/report_authoring/save_inputs.py) 核对关联、版本和外部资料。[save_plan](../../backend/application/report_authoring/save_plan.py) 统一选行，逐项尝试章节和依赖，再核对最终 Word。plan_id 绑定输入与可采用范围。工作表页面卸载不改变有效依据。有预览时重算必须匹配原计划，变化后需重新预演。直接保存时按当前输入计算。禁止接受客户端自行指定的有效结果清单。普通输入、切章、签认不启动 Word 排版。
3. [save_evidence](../../backend/application/report_authoring/save_evidence.py) 只向写入方交接最终候选的来源、映射、图号、签认、核实回调和所需回执。失败候选不进入下一轮重构。跨图组调整需追溯每个原图身份，受控引用和签认回执随同变化。严格尾部追加、原图不变且列表内全为既有编号时，保留原列表。复杂、受影响或不明确的引用仍需人工核对。
4. [incremental_save](../../backend/application/report_authoring/incremental_save.py) 在写锁内核实目标，保留不可变资产，预留下一数据库版本，独立读会话再核实已提交输入。[live](../../backend/application/report_authoring/live.py) 对同一个候选执行一次带原件指纹检查的安装，保留旧版，回读文件身份和完整字节。与已验证候选不同则不确认成功。
5. 请求标识绑定内容、计划、报告版本和工程依据。同一有效重试返回原回执，旧版、不同输入或不同依据不复用。失败前未安装时保留编辑重试。安装后事务被中断时，[incremental_recovery](../../backend/application/report_authoring/incremental_recovery.py) 使用对应版本的临时日志、文件身份、项目绑定、不可变资产及实际字节，在同步或重试时补交回执。不能核实则停止自动恢复，保留各版待核对。恢复不重复写文件或签认。文件已安装但事务中断时，Check receipt 只重放同一请求的已核实回执，不能创建新文件。旧版本未核对编辑与当前暂未采用的输入分开保留，需明确操作才丢弃旧稿。

| 结果 | 对项目文件的影响 |
| --- | --- |
| ready / partial | 有文件变化时仅安装已核实候选，局部排除仍须处理。建稿本身就是一次有效变化 |
| verify_only / 仅含核实及排除 | 保存采用依据，不改文件和输出标识。原人工结果仍受保护 |
| unchanged / pending_only | 不创建 Word 版本。后者有未采用输入 |
| blocked / protected / recovery_required | 全局保护或回执存疑，禁止将其当作成功。核对原稿、权限、文件占用或恢复后重试 |

## 验证及接续

- [接口回归](../../tests/integration/test_incremental_report_save.py) 和 [中断及并发](../../tests/integration/test_report_incremental_recovery.py) 使用隔离 SQLite、DOCX 以及实际接口。测试内使用录制渲染器检查候选解包内容，独立浏览器与安装版 Word 验证实际分页。发布前后继续回归 [跨章依赖](../../tests/integration/test_report_save_dependencies.py)、交付核对和已签发锁。
- 004 冻结准备稿中 30 条 LLCR 的 Word 方法表合并要求与当前阶段要求不同，8 条初测、22 条 ΔR。保留差异不自动采信。旧稿首存不自动修复人工排版。原有第 13 页修订表头与页脚重叠，应另用受控模板及显式排版治理复验。
- B3-C 接续多组照片持久恢复、旧稿接管及新签认引用新图。B2-P3 接续阅读器、定位及有效性缓存。当前预览打开期间定期核对会重复发送选中本地照片的内容，大批照片应复测开销并优化，实际提交仍须核对原图字节。B4 简化交互。B5 完善交付和身份核对。B6 经前端完整人工验收。内部保存始终独立于客户稿、Interim、送审、审批、正式发行和项目关闭。
