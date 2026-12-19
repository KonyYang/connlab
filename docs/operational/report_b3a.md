# B3-A 全报告保存计划与隔离构造

适用任务 `TASK_UI_3DR4B3A_UNIFIED_REPORT_SAVE_PLAN`。在 [B1](report_b1_contract.md)、[P1](report_b2_p1.md)、[P2](report_b2_p2.md) 和 [B2-T](report_b2_t.md) 上增加只读应用服务。没有路由、数据库迁移、签认、正式文件替换或输出链登记。界面仍走原路径。本文件定义 B3-B 接入前的边界。

## 现状和差异

- ReportWorkspace → ReportContentEditor → ResultsWorksheet。当前底栏优先处理照片，其次处理可写工作表，再处理当前章节或创建。ReportPreview 的 previewInputs 收集输入，previewScope 复现底栏范围。设备和修订独立操作，暂存章节、未送达的行及局部冲突可能挡住当前操作。
- P2 report_composition 按 working / write 合成。正式 worksheet_publish.for_creation 在有签认票据且完全没有匹配行时拒绝创建。新计划只排除无法采用的结果。生产限制仍在，B3-B 须同时切换创建、更新和已有预览，不能只改按钮。
- 沿用 live 与 first_report 识别项目文件或准备稿。B1 Comparison、_scope、compose 负责原文、签认、匹配与回读。专业校验来自 measurement_summary、现有证据及 Coverage。chapter_projection、figure_receipts 及原有章节写入器负责私有副本。正式 delivery、submission 和无报告例外不消费本计划。

## 接口和时序

[save_plan.py](../../backend/application/report_authoring/save_plan.py) 中 ReportSavePlanner(open_preparation).compose(project_id, editor, expected_plan_id=None) 返回 (DOCX 字节或 None, 计划)。open_preparation 每次提供独立只读会话内的 WorkingReportPreparation。单会话 plan_report 供隔离验证。输入沿用经过校验的 P2 章节请求与工作表缓冲，禁止使用客户端提供的可采用标志。

1. 冻结 expected_revision、可选的 matrix_id / output_id / output_sha256、chapters 和 worksheet。接入编辑器时必须带上已读到的基准，包括明确为空的值。工作表只传尚未落库的变化，含完整键、version、basis、result、comment。已持久化输入以服务端恢复为准。当前编辑、清空、在途请求及版本失效均不能回退采用同一行的旧签认。
2. [save_inputs.py](../../backend/application/report_authoring/save_inputs.py) 在构造前后核对 input_id，含项目和目标目录身份、模板或原稿、上下文、工作表版本、签认、专业来源、结论依据、输入文本、外部资料与选图顺序、内容。丢失文件、过期章节和未完成输入须明确提交状态或 missing_photos，不以文件名恢复。某章节的素材不可读时保留该请求的排除信息。
3. [save_results.py](../../backend/application/report_authoring/save_results.py) 按 Matrix、Group、Row、完整 Step token 匹配。跨组汇总可写及原文一致待核实项。未确认建议、普通人工草稿和主动清空不入 Word。撤销保留历史原文。无判定不等于撤销。已签 Fail、N/A 依 B1 原判定处理。专业签认不等于已采用，不通过普通通道代写。
4. [save_chapters.py](../../backend/application/report_authoring/save_chapters.py) 在同一隔离文档链上构造，每个请求在私有候选上验证成功后才推进。文字先行、图组从后向前，沿用 XML 块和照片槽位映射，不靠图号猜身份。局部失败回退该请求和它的待应用映射。只返回一个最终候选。若第 4、5 章变动影响选行，剔除受影响项并从原始基准重构。已写入旧值保留，失效依据提示核对。重新核实六格中的结果、判定和 Figure 引用。结论按现有有效证据保守检查，不给尚未落库的候选发回执。
5. plan_id 绑定输入和选择范围，document_sha256 标识本次构造的实际文件。压缩包时间戳不作为业务变更。重复请求不产生版本。跨会话 validate 复核输入和原稿，预览后提交必须传原计划标识，变化则拒绝旧计划。用户允许直接保存时可不预览。计划没有写权限，不能以客户端回传的目标或文件代替服务端复核。

## 计划的可观察输出

| 维度 | 解释 |
| --- | --- |
| action | create 涵盖空项目与 prepare_base，update 沿用当前文件，none 不提供可写候选 |
| ready / partial | 全部可采用，或有独立内容可采用但部分排除。首次创建本身可形成文件 |
| pending_only / unchanged | 有输入待处理但本次没有安全操作，或确实无改变。未采用输入不得显示全部成功 |
| verify_only | 原文相同，仍有需留痕的核实目标。word_changed 为假，不能丢弃目标 |
| blocked / protected / recovery_required | 身份或文件不安全、受保护或已签发、提交中断或回执异常。无可写候选 |
| targets / applied | 拟写入或核实的行、实际投影的章节输入索引与图号映射。不是已提交记录 |
| retained / excluded | 无变更、建议、空白、已有原文或已核实项，与本次确有输入且未采用的原因分别返回。没有请求的空章和待识别原文不虚构新变更 |
| measurements / warnings / issues | 专业依据、结论与手工核对提示。状态描述的是内部保存范围，不证明项目完整或可发行 |

## 安全和依赖

| 边界 | 处理 |
| --- | --- |
| 文件级 | 项目、版本、路径、原稿或替换对象不可靠，文件占用、模板不可用且无可续改稿，Word 文档限制编辑、带签名或压缩包条目歧义、已签发或中断待恢复，不交付可写候选。创建资料变动的 creation_review 必须由 B3-B 继续核对。密码容器在本计划保守拒绝，不影响现有专门流程。安全原稿可单独只读查看 |
| 局部 | 受书签或修订保护的行、缺章节、块歧义、重复目标、图源丢失、四五章与 Matrix 冲突、未经授权的人工旧值、未确认或无可匹配空行，保留原文和输入，不阻塞独立变更。一个章节请求内部保持原子性，不拆不明依赖 |
| 联动 | 同一照片移动与受控引用联合推进。未送达草稿仍有受影响引用时暂停相关移动。外部规范保留。初测缺失或尚有在途修改时，连同真正依赖它的 ΔR 一起核对，独立绝对值不受影响。设备沿用台账复核，修订仅允许可编辑首版记录，升版另走原流程。不得用空结果代替旧 Pass 或静默删除人工原文 |
| 正式流程 | 项目身份、完整性、有效签认、证据、结论、设备、修订、客户版、Word 指纹及批准状态沿用原核对。阶段稿不等于 Interim，不触发送审、审批、发行或 Group Completed |

## 隔离复验和接续

在仓库根目录的项目 Python 环境运行以下隔离回归。

```powershell
python -m pytest -q tests/integration/test_report_save_plan.py tests/integration/test_report_save_dependencies.py
```

隔离测试覆盖新建、续改、缺章、无 Matrix、未确认、撤销、部分采用、无匹配行、核实、跨会话变更、回执异常、初测依赖、跨组和图号。003 当前稿、批准样例及七图 QA 稿分开对照。004 使用准备稿，EK500 保留人工 Accept.，244 步仅作范围及耗时参照。真实项目副本与个人数据不入仓。

- B3-B 同步接入唯一保存及已有预览。保留文字表格草稿及明确清空，处理输入法、待提交队列、跨窗口版本冲突、锁内复核、request_id 幂等、一次替换与旧版备份、真实回读及事务回执。中断先核对日志和文件哈希再恢复，不重复覆盖。核实项留痕但不制造 Word 版本。复验新稿字体、段落、分页和命名。
- B3-C 接续多组图片来源跨会话恢复、历史原稿选择及明确授权。B2-P3 再接入单版阅读器和缓存。B4 处理准确数量的组确认、单行撤销及 Undo。B5 完善身份和交付检查。B6 由工程师独立进行全流程冒烟。已关闭任务不重开。
