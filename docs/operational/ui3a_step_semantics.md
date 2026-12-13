# 3A 测试步骤与报告安全验收

## 计划与判定

- 按 Matrix 版本、Group、原始行、步骤序号及后缀关联记录。测试名称决定类型，人工填写的 Step Description、Requirement 包括明确留空优先用于输出。不要从 Word 显示标题反推类型。
- 第 4 章保留组别、步骤与样品数量，第 5 章保留原行条件和完整要求。第 6 章和 Test Record 展示当步适用的要求。Matrix Editor 的离线预览需要与后端投影同步回归。
- Initial、After、Final 描述时点。R 和未标 ΔR 的普通上限表示绝对电阻。专用工作簿按扣除本体电阻的读数统计。明确 ΔR、∆R 或 Delta R 才计算变化量，使用同一样品、同一测点的有效初测值。第一次出现的 After 或 Final 不能提供初测基准。旧数据字段 stage 中的 initial 兼容表示绝对量，实际时点看 stage_label。
- 多阈值、分通道或缺测不能自动选择首个值。确认专用工作簿前核对 Summary 与原始数据。专用导入每步只支持一组统计，多类别须按来源分别映射并人工复核。复杂文字无法解析时保留原文，由工程师核对原始依据和实际测量量。
- Mis-mating 保留为独立检查，不能关联插入力或拔出力。Mating / Withdraw 同时需要两向证据，单向通过不能使整步通过。已完成测试、已确认判定、报告已具备证据、已写入 Word 是不同状态。

## 已有项目的处理

1. 只读核对申请、适用规范及版次、附件和当前确认矩阵。报告一致性检查会提示结构化来源差异和可识别的 GS 附件名差异。文件名只能提供核查线索，程序不会读取规范条款裁定优先级。若有差异，先核实依据或记录经批准的偏离理由。
2. 旧版 Excel、Dataset 和 Word 保持原样。旧导入可能把试后绝对值当成变化量。先对比步骤、量、初测基准、原始读数与 Summary，冲突时使用当前计划的文件副本重新导入并确认。旧双向力值缺少方向归属时也需重新核对。不得为消除告警直接修改旧数据。
3. 新建报告的 Result、Comment 留空。旧初稿中的占位符、默认通过及默认观察不能充当新证据。历史版式仅借用布局。同项目原稿中可明确定位的人工结果可用于结论建议，建议不会写回或自动确认。没有旧初稿标记的人工文件仍需逐项核对来源。
4. 在副本中预览更新，核对正文与附录、保护区域和旧版本，再按原有确认、版本和交付审核流程操作。3A 不迁移历史内容，不扩大覆盖权限。

## 可重复验收

- 运行 `scripts/run_tests.ps1` 进行非 Office 回归与构建，安装了桌面 Office 时另运行 `scripts/run_tests.ps1 -Suite Office`。只用隔离测试库和文件副本。
- `tests/unit/test_step_report_safety.py` 用相同原始数据贯通 Excel、Dataset、第 6 章及 Appendix A。校正后从 0.18 到 0.40 mΩ，After ≤ 0.35 mΩ 时应为 Fail，ΔR ≤ 0.35 mΩ 时应以 0.22 mΩ 判 Pass。输入草稿字节不变。
- `tests/unit/test_report_force_semantics.py` 覆盖误插、单向、双向及旧证据。`tests/integration/test_report_chapter_edit.py` 覆盖同项目原稿、早期初稿、版式来源与只读结论预览。
- `frontend/src/features/matrix-editor/matrixStepSemantics.test.ts` 与 `tests/unit/test_step_semantics.py` 同步验证初测、试后、变化量和歧义输入。新增测试语法时要同时验证编辑预览、确认投影和文件输出。
