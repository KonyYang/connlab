# 第 6 章统一导入 · IR 和 DWV

本阶段落实[方案 B](ui3c_results_worksheet.md)的专业测量入口。工作台不管理结果。两种第 6 章入口均使用 [MeasurementImport](../../frontend/src/features/report-workspace/MeasurementImport.tsx)。无正式 Word 时可核对、保存和签认。

## 工程师操作

1. 在第 6 章选择 Import data，或从电气步骤进入 Import for step。选择项目目录中扫描到的候选、一个或多个 XLSX、已有报告来源。一次读取整本，单元格入口只限制初始视图。未映射时切回 All steps。
2. 以工作表、区域、测量类型核对 Group 与完整步骤。展开 Review 查看矩阵条件、样品、测点、原文、单位、比较符号和来源单元格。多个可能步骤必须指定对应关系，必要时说明依据。只有当前可见且适用的映射才能共用理由。
3. 按实际测试范围核对样品及条件。组合数量先在 Review 中选 Sample allocation，核对分配段和实测 SN。可主动应用到当前可见、同组同类、判据与条件相同且样品和测点相同的后续步骤。仅复制分配段与 SN，逐块保存，仍需核对覆盖与条件。改派或排除会清除分配。DWV 缺少必要观察时，在实际观察一致的可见范围内主动声明，或单独记录击穿。泄漏电流合格不能证明无击穿。未经核对、样品缺失、竞争来源、条件或项目号矛盾不会进入正常集中签认。明确失败必须单项核对并说明原因。
4. Save for later 保存核对状态。Confirm 只签认明确范围内的有效项，使用当前本机 Project Leader。独立行冲突跳过并显示原因，公共项目身份、Matrix、Word 或确认人变化要求重新核对。关闭前确认保存成功。临时冲突对照不会跨会话保留。
5. 回到六列表格查看 Measured 或 Review data。签认可更新空白或此前自动生成的 Result、Comment 草稿。独立保留已有人工作品。Save report、交付审核和 Group Completed 沿用原有流程。这里不会发布 Word、附录、Coverage 或测试执行完成状态。

## 核对异常与换版

- 组合数量不规定测试项目与各段的对应顺序。例如 07-013 的 Rev_A 第 3 页明确 Group 2 的 3 件用于 LLCR，2 件用于 IR/DWV。该项目的电气表为 #4、#5，使用 3+2 计划时应按依据选第二段。原始 Matrix 如只写 3，仍需单独核对依据，不能按测得两件倒推计划。其他项目不得直接套用这项分配。
- 通过 Source details 查看[表单事实](../../backend/domain/measurement_facts.py)。开始、结束日期、设备、适用备注、复测或替代依据改变时，受影响区域需重新核对。共用事实同时约束两项，单项事实只约束本项。明确失败、异常或互相矛盾的记录不能用正常声明解除。复测或替代需要依据和独立确认，无法澄清的项目保持待核对。
- 观察缺失和已经明确的测量越限同时显示。标准为 ≤ 1 mA 时，1.2 mA 已经超限，不能作正常建议。还没有击穿观察时保持待核对。补足观察后单独核对 Fail。仅知 < 1.2 mA 无法证明已经超限，也不能确认满足要求。
- 工作表统计区、表尾及独立备注页的明确失败、击穿、闪络、复测和替代记录也需核对。按表单、组别和测量类型限定影响。无法定位时查看提示的工作表和单元格，核实涉及范围。表外正常说明不能代替 DWV 观察。
- 解析版本升级为 `worksheet.ir-dwv.v3`，新的签认绑定对应数据块的事实指纹。工作表摘要使用同一指纹。旧版解析缺少完整依据，保留历史和原稿并提示重新导入核对，不把旧签认显示为当前有效结果。重新选择同一原件可按新版解析，无需删除旧版来源。

## 权威和冲突

- [来源](../../backend/application/report_authoring/measurement_sources.py)按项目、SHA-256 和解析版本复用。保留上传、目录或既有来源身份。源文件同名换版会记录新版本和增删改数量。重选历史内容复用读数。别名仍指向旧内容时可能存在两个有效来源，需处理竞争。文件使用时校验保留的副本，外部文件变化需重新选择。
- [解析](../../backend/domain/measurement_import.py)与[判据](../../backend/domain/measurement_import_rules.py)按原始读数逐项核对，保留不等号和单位，未识别条件保守处理。组合数量需明确核对适用样品。IR/DWV 联合工作簿可分别签认独立步骤。一个步骤本身含多类判据时暂不拆分签认。
- [映射](../../backend/application/report_authoring/measurement_targets.py)保留项目、已确认 Matrix、Group、Row 和完整 token。缺少阶段或后缀时不按表格次序替代。清空步骤或无理由改派不会解除旧冲突。明确排除需说明原因。跨项目资料沿用关联报告流程。
- [核对](../../backend/application/report_authoring/measurement_review.py)用临时校验令牌绑定预览。服务重启后重新打开核对。签认时复算适用性，核对版本、人工稿和来源。只在同一来源连续版本、相同区域完整数据与适用上下文未变时保留原签认。判据、项目身份、草稿、原稿或有效映射变化时需复核。Matrix 换版不移植旧签认。
- [恢复摘要](../../backend/application/report_authoring/measurement_summary.py)只取索引、记录和版本。Workbench 使用 overview 轻读，不解析 Word 或打开专业原件。第 6 章另校验签认来源，前端与已读取的 Word 基准比对。已失去来源的旧自动草稿明确提示复核。
- 第 4、5 章共用页内稿与这里的独立事务分开。既有专业导入和 Tools ZIP 编制路径保留。此处可检查 Tools 包，其他类型仍从完整 Report 处理。暂不扩展 LLCR、CR、机械力、温升、图片或正式写入。

## 持久化和故障恢复

- [两张追加表](../../backend/infrastructure/storage/models_report_authoring.py)通过现有初始化增量建表。measurement_source_revisions 按项目保存原件元数据、解析索引、读数及来源关系。measurement_review_revisions 按项目和 Matrix 保存命令、逐块修订、签认人和时间、签认依据与跳过项。工作表文字沿用 results_worksheet_revisions。旧报告和旧数据不回填。
- [写入口](../../backend/api/routes_measurement_import.py)共用项目写锁。一次导入、保存或集中确认各自一次事务，入库项目每次有效写入一次完整快照。命令重复提交用同一请求 ID 和原始参数。数据库操作失败整体回滚。已提交而快照失败时只重试快照，禁止重新签认。跨窗口冲突按提示重载再核对。
- 原件经既有 report_authoring_assets 保存，受保护工作簿仅在内存解密。[项目库](../../backend/infrastructure/project_library/portability.py)包含原件和两表，校验历史引用和来源完整性。旧快照按原格式校验后兼容空表。升级前应有可恢复的库和资产副本。需要回退时在隔离目录恢复同版数据库和对应资产，验证签认、文件哈希和外键，避免旧客户端写入新版库。
- 复测入口见[领域](../../tests/unit/test_measurement_import.py)、[接口](../../tests/integration/test_measurement_api.py)、[移植与恢复](../../tests/integration/test_measurement_storage.py)和[双入口交互](../../frontend/src/features/report-workspace/MeasurementImport.test.tsx)。真实工程验证只用隔离副本。样本包括 07-013 的三块 IR 和五块 DWV、001 的带条件 DWV、分离来源、原稿变化、冲突与重开。区分真实资料差异与模拟正例，分开计时解析、请求、快照和浏览器交互。


## 3D-1E 性能复验

沿用已入库的 002 隔离副本和 07-013 工作簿的三轮测量条件，分别统计首次导入、重选原件的传输、来源完整性校验、接口、快照与界面可用时间。3D-1A 首次导入端到端中位数 4.39 秒，逐轮扣除快照后 1.10～1.15 秒，重选约 1.30 秒。后续以同规模独立完整快照作对照，验证额外耗时 P95 ≤ 500 ms。重选相同有效内容仍须零重复解析、零重复签认、零新增完整快照。保留原件校验、写锁、版本历史和恢复验证。
