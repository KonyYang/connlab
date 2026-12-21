# B3-B　内部报告阶段性创建、联合保存与预演

适用 `TASK_UI_3DR4B3B_INCREMENTAL_REPORT_SAVE`。承接 [B3-A 计划](report_b3a.md)、[B1 签认与采用](report_b1_contract.md)、[P2 隔离构造](report_b2_p2.md)。本页说明接入后的日常路径。旧方案中先存照片、再存某个章节、最后单独写入结果的操作顺序已被替代。

## B3-B.0 / B3-B.1　正文与工程依据分开

本次业务决定取代 B3-A、B1 及第一轮原型中“只有签认结果能进入内部 Word”“未签认文字只列在文档外”及“专业手输值须先有证据才可预览”的约束。历史样件保留作差异对照。单一 Preview、Create、Save 继续共用同一个候选。客户稿与发行不沿用内部正文的写入资格。

| 对象 | 唯一来源和影响 |
| --- | --- |
| 内部正文 | 工程师输入、粘贴、主动选用、明确填充后的 Result 和 Comment 各自按原文写入。未动的字段保留绑定的原文。主动清空只作用于相应字段。新建时无实际数据的目标留空。专业数值、Fail、N/A、Accept.、Pending 均可作为文字。 |
| 执行进度 | 只读取对应 Matrix 的 Tested 显式操作历史。没有记录时为 Unknown，不从文字、签认、Word 或 Group Completed 推导。 |
| 工程依据 | 有效签认、专业来源和原有采用回执单独核对。正文改变使该步原有依据待核。初测的真实依赖继续沿用专业模块。写入文字不创建判定、来源或已确认的执行事实。 |
| 正式交付 | 保留章节结论检查、客户转换、Interim、Final、送审、签发及项目关闭的独立约束。已有成功结论保留原文，证据缺口须提示，不用单元格 Pass 填补。 |

1. [工作表草稿](../../backend/application/report_authoring/worksheet_drafts.py) 在原不可变版本中记录字段意图。缺键为未动，set 为实际输入，clear 为明确清空。灰色建议、未采用的测量候选不进入缓冲值。旧记录只在有可靠的原输入与空基准时接续，原文非空的模糊历史删除不自动执行。撤销签认保留已写正文和历史。
2. 一个明确的预览或保存动作先完成编辑队列，核实输入法、请求和行版本。行版本清单与已存记录比对，计划仍绑定项目、Matrix、Word 原件、编辑、照片及证据。输入过期时重新核对，不沿用旧预演授权。仅浏览不生成建议草稿。
3. [保存选行](../../backend/application/report_authoring/save_results.py) 检查当前项目、Matrix、组、行、完整步骤后缀、唯一的六列目标及原格基准。第 5 章合并要求与分阶段判据不等时，不放宽工程判据。第 6 章身份无误的文字可进入内部稿。重号、结构不明、原文冲突、缺图引用等按实际影响排除。图号变更须跟随原照片身份。仅对本项目已绑定且可核实的普通格进行续改。受保护文件、外部改稿和同名原件保护不变。
4. [统一构造](../../backend/application/report_authoring/save_plan.py) 在隔离候选回读后区分正文回执 worksheet_body 和签认采用 worksheet_rows。沿真实输出父链逐步找最近回执。正文记录不含签名，不供结论采信。只在工程师明确核实之后才可对相同正文 verify，避免重写原件。普通已填内容须通过原有批量核对和原文检查，不能批量覆盖撤回、独立观察、异常、专业步骤或未经核对的人工原稿。
5. 工程提示归入 body_review，计入正式核对，不计入正文未写数。实际内容遗漏看 excluded。保存回执只对应当次输入，后续编辑优先显示 Unsaved changes。

## 操作及边界

两个入口都进入完整 Report。首次由模板准备可编辑的内部底稿，工程师点击 Create report 才生成项目文件。续改使用 Save report。眼睛按钮或 Alt+P 可选，不要求预览后才允许保存。用户明确发起的模板替换、同名原件替换、人工结果接管、结论核实、升版、客户版、送审与发行仍各用原有专门流程，不授予普通保存这些权限。

- [ReportContentEditor](../../frontend/src/features/report-workspace/ReportContentEditor.tsx) 从 [previewScope](../../frontend/src/features/report-workspace/previewScope.ts) 收集整份报告的编辑。当前焦点不决定写入范围。输入法组字、操作在途、不可安全关联的原件等保留保护。已有同名或替换目标时使用显式核对路径。
- [reportDrafts](../../frontend/src/features/report-workspace/reportDrafts.ts) 在浏览器本地保存章节文字、表格及初版修订编辑，按项目、Matrix、报告版本、输出及摘要核对。台账选择仍沿用设备编辑器。当前未上传的文件在本次编辑中保留，刷新后文件名只提示重选。不同窗口或来源不匹配保留差异供核对。浏览器存储被清理或写入失败时不保证恢复，不能把本地缓存当作服务器备份。
- 工作表仍使用原逐行版本、签认、撤销及独立自动保存。未送达的内容在提交时参与排除与引用检查。不根据已有文字补造工程判定。建议、主动清空、未确认、撤回、Pending、未核实的专业证据均不产生新的有效 Pass，保留既有人工 Word。Fail 和 N/A 按现有签认与证据规则处理。无法核实的旧值不作为发行依据。
- [useReportSave](../../frontend/src/features/report-workspace/useReportSave.tsx) 核对请求、项目、版本、计划和文件回执。[reportReceipt](../../frontend/src/features/report-workspace/reportReceipt.ts) 按章节、块、图组及实物槽位回填未采用的部分。一个请求可以同时有已写入与排除项。无法唯一映射时保留早期草稿供核对，不能用新文档的位置猜测原稿身份。

## B3-B.1-R　预览后继续编写

- Preview report 只供查看。保存先等工作表队列落定，带上本页自预览起收到的逐行草稿回执。切章保留这些回执。加载别人的草稿、确认或刷新不能代替本页编辑。
- [save_replan](../../backend/application/report_authoring/save_replan.py) 复核原预览摘要、项目、来源、目标、Matrix、原稿、照片及专业依据。逐条从已有不可变历史核对请求、步骤及连续版本。新计划只能增加有当前输入依据的正文目标，不能扩大未动项目的采用范围。原稿变动、换版及来历不明的输入保留待核，不会清除限制自动重试。直接保存不运行 PDF 排版。
- Draft saved 仅表示工作表草稿已存。继续编辑显示 Unsaved changes，提交中显示 Saving report。Report saved 与 Engineering review 分开。Partially saved 展开未写入项并定位，No changes written 不承诺写入成功。明确拒绝显示 Save failed。回执不明用 Check receipt 核对原请求，未核清不重复写入。
- 第 6 章明确 Fail 与第 2 章成功表述矛盾时，核对实际候选或上次已读 Word，提示可回到两个位置。人工文字仍可保存，不增加判定、不替换结论，不代替正式交付检查。

### 隔离冒烟

仅使用副本。004 的 Group 9 第 2 步先输入并直接保存，再预览、关窗、更改 Result 和 Comment，直接保存。重开核对两格与 Word。试清空一格及输入后马上保存。单独加入存在错误的表格标记时核对未写入的具体章节。外部修改或另一窗口换版时先对照原稿，不重复提交。

004 本次样本 84 步均无普通建议，包含 LLCR 30、CR 2、力值 3 和其他 49。当前组不能批量签认，没有可撤销的普通确认操作。003 历史样本第 1、3 步待 Check Word，第 2 步已有签认。前述 B3-B.1 不以整组签认、签认 Undo 或撤回真实签认为验收条件。

## B3-B.2　逐步执行进度

在同一完整 Report 的第 6 章，最右列 Tested 仅回答该步骤是否已经完成测试。未知执行史和明确取消分别显示 Unknown、Not tested。初检、末检可能共用行号，读取与写入都绑定项目、当前 Matrix 版本、组 ID、行 ID、含后缀的完整 step token。换版不猜测重新映射。保留旧版记录，新版无明确记录时从 Unknown 开始。

- 表头操作仅限当前组。空框和半选补选适用行，全选时清除该组已测行。单行明确取消记为 Not tested。保留未碰过的 Unknown。不因结果文字或缺少来源禁用。当前有效的不适用记录、Matrix 所示的未完成和覆盖不足需核对，跳过批量标记并保留清除能力。
- 勾选后 Saving progress 期间不重复提交。Progress saved 表示数据库已经记录。Undo 只回退本窗口最近一次有效操作在当前组实际改变的行，恢复其各自的先前状态。另一窗口先提交后，旧版本不可覆盖，不自动重放。快照失败需单独 Retry backup。若回执丢失，仅原请求可重试。
- 选中一行，在表格下方 Review step 或导入、核对对应专业数据。普通工程确认、撤回和 Undo confirmation 独立操作。执行勾选无需填姓名，有可用 Project Leader 时留存。Workspace 读取同一历史，保留定位、筛选以及独立的组完成、工程判定和 Word 写入统计。
- [进度服务](../../backend/application/report_authoring/step_execution.py) 的 GET /worksheet/tested 和 POST /worksheet/tested 以原 authoring 为前缀。数据库启动按既有建表流程增建 step_execution_revisions，每次有效操作在项目写锁内追加一条含前后值的记录，按 Matrix 版本排序，使用项目内唯一请求 ID。提交后共享一次项目库快照。旧包先核对原签名再按空历史处理。禁止用旧版应用回存含新表的项目。回退前保留升级后库和快照，使用匹配版本恢复。
- [隔离接口验证](../../tests/integration/test_worksheet_tested.py) 和 [项目库往返](../../tests/integration/test_project_library_step_execution.py) 覆盖换版、错配、撤销、冲突、历史保护与预览有效性。人工验证请在副本中勾选 004 Group 9 Step 2，再点表头、Undo、全选、取消，返回并刷新。003 第 1 和 3 步分别操作，确认同一行互不干扰。修改正文后直接保存，进度保持原值。Tested 不触发文档构造、工程签认或交付。

## 一次构造和发布

1. [路由](../../backend/api/routes_report_preview.py) 的 `POST /preview` 和 `POST /save` 使用同一个 mode=save 请求结构。访问前缀为 `/api/projects/{project_id}/report-workspace/authoring`。预览只在临时副本排版。占用或保护状态下能安全读取时仅查看原稿。原稿查看不产生采用权限。
2. [save_inputs](../../backend/application/report_authoring/save_inputs.py) 核对关联、版本和外部资料。[save_plan](../../backend/application/report_authoring/save_plan.py) 统一选行，逐项尝试章节和依赖，再核对最终 Word。plan_id 绑定输入与可采用范围。工作表页面卸载不改变有效依据。未编辑时核实原预览计划。本页主动编辑正文后可直接保存最新输入，按下述边界重新计算。未预览时照常计算当前输入。禁止接受客户端自行指定的有效结果清单。普通输入、切章、签认不启动 Word 排版。
3. [save_evidence](../../backend/application/report_authoring/save_evidence.py) 只向写入方交接最终候选的来源、映射、图号、签认、核实回调和所需回执。失败候选不进入下一轮重构。跨图组调整需追溯每个原图身份，受控引用和签认回执随同变化。严格尾部追加、原图不变且列表内全为既有编号时，保留原列表。复杂、受影响或不明确的引用仍需人工核对。
4. [incremental_save](../../backend/application/report_authoring/incremental_save.py) 在写锁内核实目标，保留不可变资产，预留下一数据库版本，独立读会话再核实已提交输入。[live](../../backend/application/report_authoring/live.py) 对同一个候选执行一次带原件指纹检查的安装，保留旧版，回读文件身份和完整字节。与已验证候选不同则不确认成功。
5. 请求标识绑定内容、计划、报告版本和工程依据。同一有效重试返回原回执，旧版、不同输入或不同依据不复用。失败前未安装时保留编辑重试。安装后事务被中断时，[incremental_recovery](../../backend/application/report_authoring/incremental_recovery.py) 使用对应版本的临时日志、文件身份、项目绑定、不可变资产及实际字节，在同步或重试时补交回执。不能核实则停止自动恢复，保留各版待核对。恢复不重复写文件或签认。文件已安装但事务中断时，Check receipt 只重放同一请求的已核实回执，不能创建新文件。旧版本未核对编辑与当前暂未采用的输入分开保留，需明确操作才丢弃旧稿。

| 结果 | 对项目文件的影响 |
| --- | --- |
| ready / partial | 有文件变化时仅安装已核实候选，局部排除仍须处理。建稿本身就是一次有效变化 |
| verify_only / 仅含核实及排除 | 保存采用依据，不改文件和输出标识。原人工结果仍受保护 |
| unchanged / pending_only | 不创建 Word 版本。后者有未采用输入 |
| blocked / protected / recovery_required | 全局保护或回执存疑，禁止将其当作成功。核对原稿、权限、文件占用或恢复后重试 |

## B3-B.3　第 7 章设备核对

- 首次载入沿用 Word 原表，空表可从项目设备清单取得初始编号。完整 Report 内的 Check equipment 以当前行序 POST 到 `working-copy/equipment/review`，包括未保存编号和显式空清单。输入变化或新查询会取消旧响应。查询不写 Word，不改人工值。设备文件导入沿用去重及替换确认，粘贴保留重复项并提示处理。
- B3-B.3-R 按第 0 章首页 Dates Tested 的实际字段读取，未保存编辑优先，清空或只填一端不回退到旧 Word。旧调用省略日期时继续读取原稿。初始清单和手动清空的清单各自处理。查询绑定项目、版本、原稿、当前编号顺序及试验期，旧响应不能应用。已采用后重新改期，保留显示值并提示重新查询。跨章预览和保存都核对最新期间，后端复核页眉修改和实际合成稿，旧设备选择不能因日期修改被跳过而按原日期生效。
- 点击 Check equipment 时，手动新增、粘贴或在已有行换成另一设备后仅有编号的行，若台账返回唯一完整的适用记录且无警告，直接补入草稿，无需再点一次采用。批量粘贴逐项判断。自动加载、同一编号的原 Word 资料、导入清单、旧版草稿、已有人工字段、重复或不明编号不自动补全。证书冲突、缺日期或不能核实覆盖时提示核对。明确免校继续沿用旧规则。预览和保存仍需核对台账来源、完整日期对和报告版本。
- 需选择的候选显示在对应行下方。Keep current 保留当前字段。Use verified values 或 Use all verified 一次取同一条记录的五个字段，跳过保留项、重复项、冲突或缺资料的候选。切换设备不按原行号搬用字段。同一编号有多个校准周期时，设备身份一致且唯一周期完整覆盖试验期间才可采用。试验期间有效但今天已过期另行提示。L 系列免校、Q 系列日期及正式发行规则不变。
- 设备草稿在本机按项目与输出文件绑定。旧版只保存编号的草稿先保留，待核对或明确保留显示内容，不能沿用旧的全局替换授权。每行按来源保留原稿、人工或已采用台账五字段。手改证书任一日期先清掉另一旧日期，需成对录入。已采用的行转人工需明确操作，之后须按人工资料核实。台账不可用时仍可录入人工资料，未核实值不会变成已核实记录。
- 章节在前台、切章、刷新后均以同一 `equipmentInput` 提交。后端校验顺序、身份、原文和来源，依赖台账时复核文件指纹、试验期及整行。试验期或台账变化时重新查询并选择；不能确认的设备修改留在草稿，其他安全章节可以继续。仅 Save report 更新实际 Word。预览后编辑可直接保存，仍受原稿版本、签发、外部冲突及回读保护。
- 回归入口见 [编辑交互](../../frontend/src/features/report-workspace/ReportEquipmentEditor.test.tsx) 和 [隔离接口及文档验证](../../tests/integration/test_report_equipment_choices.py)。在副本上对照可见五字段、Preview、保存回读及重开，覆盖旧周期保留、未知编号、快速重查及台账变化。

## 验证及接续

- [接口回归](../../tests/integration/test_incremental_report_save.py) 和 [中断及并发](../../tests/integration/test_report_incremental_recovery.py) 使用隔离 SQLite、DOCX 以及实际接口。测试内使用录制渲染器检查候选解包内容，独立浏览器与安装版 Word 验证实际分页。发布前后继续回归 [跨章依赖](../../tests/integration/test_report_save_dependencies.py)、交付核对和已签发锁。
- 004 冻结准备稿中 30 条 LLCR 的 Word 方法表合并要求与当前阶段要求不同，8 条初测、22 条 ΔR。保留差异不自动采信。旧稿首存不自动修复人工排版。原有第 13 页修订表头与页脚重叠，应另用受控模板及显式排版治理复验。
- 004 人工冒烟直接更新 Word 约 11.74 秒，保留为正文保存性能基线，不能与独立勾选耗时混用。星号备注仍由 B3-B.4 处理。
- B3-B.6 联合验收复核 Workspace 将排除步骤显示为 Unknown 的表达差异。报告页状态文案精简留给 B4。
- B3-B.4 第 3～7 章自由备注覆盖符号、排序、撤销、清空和重开，明确组后备注、照片和章末备注顺序。B3-B.5～.6 接续跨窗口草稿、完整保存反馈、修改后直接保存及全流程人工验收。
- B3-C 接续多组照片持久恢复、旧稿接管及新签认引用新图。B2-P3 接续阅读器、定位及有效性缓存。当前预览打开期间定期核对会重复发送选中本地照片的内容，大批照片应复测开销并优化，实际提交仍须核对原图字节。B4 简化交互。B5 完善交付和身份核对。B6 经前端完整人工验收。内部保存始终独立于客户稿、Interim、送审、审批、正式发行和项目关闭。
