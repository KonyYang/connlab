# Report B1 · 状态与写入边界

视觉和交互基准为 ConnLab R4-B0 Rev2.1。保留唯一完整 Report，Workspace 只做定位与摘要。B1 不提供全篇阅读器或第二种编辑模式。

## 采用和刷新

| 事实 | 依据和约束 |
| --- | --- |
| 建议、已保存、已撤销 | 读取 worksheet 行和历史。未签认的 Pass 只表示文字，旧 Word 值仍保留并标记待核对。 |
| 工程签认 | 已核实的 Pass、Fail、N/A 分开显示。Pending 不构成有效签认。专业结果依赖来源、初测、适用范围和版本，概览中的 linked 仅指有关联。 |
| 采用 | 当前输出父链上的签认回执、原文及步骤上下文一致才算 written。签认通过但未采用的专业证据仍由 Coverage 提示。 |
| 执行与发行 | 不由上述任何计数推导 Group Completed。交付核对通过不代表已发行。服务端统一给出 issued、protected、protection_reason、can_revise。当前正式发行或项目保护会锁定编辑和普通打开。只有符合条件的显式升版可建立后继。 |
| 失效 | 项目、Matrix、报告版次、原稿指纹、行身份和版本及结果签认共同约束采用。专业证据另参与核对版本，不授权普通写入。页面重用在途请求时以项目和运行实例隔离，结果变动丢弃旧请求。跨窗口通知仅用于失效，不能充当签认依据。 |

草稿及签认沿用既有写锁和快照。忙碌或有未保存输入时保留现场，提示重新加载。缺少跨窗口通知能力时须重新进入核对，服务端仍按当前版本拒绝过期请求。审核以当前有效事实为准，提交前再核实。旧的专业审核指纹可能要求重新核对，不能直接复用。

## 第 6 章写入契约

- 对已绑定的项目原稿，使用既有 worksheet/check 或 drafts 取得 adoption。GET worksheet/write-preview 传 matrix_id、token，返回 plan_id、源 output_id、revision、targets 及 excluded。仅按需调用。通过 [worksheet_publish.py](../../backend/application/report_authoring/worksheet_publish.py) 在内存中按同一组行构造并回读，禁止调用正式保存、恢复、同步或留存输出。plan_id 比较的是业务行和输入，不能将 DOCX 容器时间戳当成内容变化。
- POST worksheet/apply 沿用 matrix_id、token、request_id。预演后应带回 plan_id。重新计算计划和写入前核对仍不可省略。普通操作一次采用全报告全部 ready 行，明确显示所有目标，禁止按可见组或照片关联行悄悄截断。无目标不生成版本。回执包含输出身份和版本，丢失时重用同一请求，已经成功的结果不得重复签认。回执与读回不一致时暂停，重新读取最新版本。
- 人工 Word 默认保留。逐行实际核实后，与原文相同的签认走 verify。保存修改草稿不获得覆盖权。对基于当前原稿、未管理、已单独签认且内容不同的行，预演排除项提供 manual_review。显式选择该行重新预演并对照原文，单行授权提交必须同时带 manual_review 和该次的 plan_id。其他行保持不变。原稿留在既有版本链。原文变动、旧回执冲突或复杂结构须先人工处理，再重新读取核实。该流程供 B2-T 接入，现有普通按钮不能自动附加授权。
- 场景 10 的第 1、3 步均 ready 时，先保留照片调整，在当前图序下一次写入两步。恢复图组时根据实际文档计算 figure_remap，复用 [pending_references](../../backend/application/report_authoring/figure_receipts.py) 定位仍未采用且引用受影响的行。无关行即使新近就绪也不阻止恢复。实际保存照片时再校验，沿用原图身份、受保护引用及回执更新，不能按图号猜测。暂存操作界面留给后续，现有页面仍保护未保存照片。
- 首次创建沿用 creation_ticket 和原有模板准备流程，在目标表格出现后复用选行、构造和回读。未创建报告不得调用已有稿写入接口。客户版、审核和发行均为独立操作。

## B2-P1 衔接

用 003 新建及已有报告隔离副本验证真实 Word 排版。沿用 SamplePreview 临时资源管理，隔离模板准备，复用 compose、已有章节及图号规则。禁止调用正式 apply 生成预览。比较前后原稿摘要、项目库、输出链、签认、客户版及发行记录。核实占用、失败、超时、临时文件和 Office 进程释放。B2-T 可依据稳定契约独立接入。全篇未保存章节与图组合成留 P2，阅读器、定位、缓存与性能留 P3。

[隔离集成用例](../../tests/integration/test_worksheet_write_plan.py) 覆盖场景 10、人工授权、版本变化、重复写入和实际 DOCX 回读。[前端状态用例](../../frontend/src/features/report-workspace/worksheetState.test.ts) 覆盖签认、采用、下一步动作和回执校验。
