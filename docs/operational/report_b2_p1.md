# R4-B2-P1 · 真实 Word 隔离预览

依据 Rev2.1 与 [B1 写入契约](report_b1_contract.md)。P1 是应用层的全篇排版验证，覆盖持久化输入与可采用结果。完整 Report 仍为唯一编辑入口。本阶段没有阅读器、缓存、对外下载端点或自动预览。

## 调用和输出

[IsolatedReportPreview](../../backend/application/report_authoring/isolated_preview.py) 接受一个上下文管理器工厂。每次进入都使用当前实例的独立短会话，退出关闭会话，不提交、不运行 live/sync 或 live/begin。下面使用现有 API 依赖组装，调用者提供已隔离的 session_factory、settings、project_id 和可选 threading.Event。

```python
from contextlib import contextmanager
from backend.api.dependencies import get_report_authoring_service
from backend.api.routes_report_authoring import get_working_report_preparation
from backend.application.report_authoring.isolated_preview import IsolatedReportPreview

@contextmanager
def open_preparation():
    with session_factory() as session:
        service = get_report_authoring_service(session, settings)
        yield get_working_report_preparation(service)

preview = IsolatedReportPreview(open_preparation)
result = preview.render(project_id, cancel=cancel_event)
preview.validate(project_id, result['input_id'])  # 再次展示或准备采用前
```

返回内存 PDF、页数、文档摘要、draft 标志、mode、input_id、项目与版本、targets 和 excluded。PDF 保留 Word 实际版式。调用者应在阅读区域外标识草稿、范围与排除原因，不能将 PDF 上传为签认、发行或客户版凭证。未签建议、普通未确认草稿和专业未采用证据均不填入空白结果格。旧稿上已有的 Pass、撤销后残留的文字或人工原文仍然可见，不因此计为有效判定。

| 模式 | 数据及后续边界 |
| --- | --- |
| initial | 无输出且项目文件夹可安全新建。复用首次进入的冻结模板、自动选择、Matrix 表格和构造器，只在临时目录构造。可显示无 Word 时已经有效签认的匹配结果。没有真实 output_id 或创建授权。正式准备后重新核实。 |
| preparing | 读取留存内部草稿。按 [首次采用](../../backend/application/report_authoring/worksheet_publish.py) 的同一比较、受控选行、合成与回读逻辑展示。创建仍走现有 creation_review、worksheet_review 和完整校验。 |
| current | 已绑定且原稿一致。按 B1 全部 ready 计划构造。重新验证输入后向原业务请求传 matrix_id、token、plan_id 及独立 request_id。没有目标则呈现原稿。预览不授权覆盖人工格。 |
| source_only | 锁定、可稳定读取的占用稿、没有已确认 Matrix 的可读报告或无法创建的准备稿。附原因，只显示原有内容，不签发写入计划。 |

外部变化、无法稳定读取、来源不唯一、替换待决等场景先处理冲突。缺模板的新建稿明确失败，已有绑定稿不依赖重新准备模板。预览不执行自动恢复或同步。

## 失效和资源边界

- 在 Word 前后分别从短会话读取项目上下文、报告版本、输出身份和摘要、实际文件状态、Matrix 及签认、草稿版本、专业审核依赖和保护状态。新建需要同一模板及项目事实，留存稿在返回前再核实资产字节。发生变化丢弃 PDF，重新预览。input_id 只约束本次读取，不能替代提交时的写锁、计划重算与原文核对。
- [WordReportPreview](../../backend/infrastructure/office/report_authoring/visual_preview.py) 只接收内存内容，独占工作线程的临时文件。由网关启动私有只读 Word，禁用宏及链接更新。仅对已证实归属的句柄处理取消或超时。未取得归属证据时优先保护现有用户进程。超时覆盖渲染与 PDF 解析，项目准备和末次复核另计。取消是协作式的，阻塞的 COM 或解析调用可能晚于调用者返回才退出，释放前再次渲染会提示忙碌。
- [隔离集成用例](../../tests/integration/test_isolated_report_preview.py) 检查草稿、人工原文、输入失效、已占用及正式采用对照。[首稿测试](../../tests/integration/test_preview_template.py) 比较 word/ 部件。[渲染器测试](../../tests/unit/report_authoring/test_visual_preview.py) 检查进程归属、取消及恢复。自动用例的替身不替代安装版 Word 验证。

## 衔接

B2-T 继续消费 B1 的确认、采用及异常规则。B2-P2 再合成未保存章节、图组、Figure 及临时建议，失效条件需加入编辑代次和原图身份。B2-P3 承担阅读器、定位、过期响应丢弃、资源回收及按需复用。复用前验证项目实例、输入摘要、渲染环境和显示模式，过期即撤下。不要持久化第二份业务状态，也不要通过常驻共享用户 Word 进程换取速度。
