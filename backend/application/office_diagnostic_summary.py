"""Derive support views from the existing rotating log, never from business files."""
from collections import Counter, OrderedDict, defaultdict
import json

from backend.shared.office_trace import environment


def _dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2)


def _chain(record):
    return record.get("case_id") or record.get("preview_id") or record.get("operation_id") or "unknown"


_OUTCOMES = {"passed": "通过", "completed": "完成", "failed": "失败", "inconclusive": "条件不足",
             "unavailable": "证据不足", "skipped": "跳过", "cancelled": "取消", "needs_input": "需补充输入"}
_CASE_LABELS = {
    "A1": "空白保存", "A2": "日期双密码参数", "A3": "五项回读", "A4": "历史参数",
    "A5": "当前参数", "A6": "简化参数", "A7": "换目录保存", "A8": "先退出再处理页眉",
    "P1": "空白导出", "P2": "已有报告", "P3": "保存计划", "P4": "相同候选重放",
    "P5": "换目录导出", "P6": "退出后等待",
}
_DAILY_LIMIT = 12
OFFICE_TRACE_CHANNELS = ("application_form", "report_preview", "report_migration", "report_generation")
_PHASES = {"generation", "write_back", "api_response", "report_content_transfer", "report_output_generation"}
_START_PHASES = _PHASES - {"api_response"}
_DISK_CHECKS = {"after_save", "after_close", "after_quit", "header_post_normalize"}


def _latest_call(rows):
    # A resumed operation can reuse its ID. A new working_copy alone is a retry
    # within the same call, so keep earlier attempts and their errors together.
    for i in range(len(rows) - 1, 0, -1):
        row = rows[i]
        if row["phase"] in ("request_received", "case_start") or (
                row["phase"] in _START_PHASES and row.get("status") == "started"):
            return rows[i:]
    return rows


def _outcome(rows):
    # A failed attempt can precede a successful retry. Conversely, a successful
    # Save or cleanup cannot stand in for a missing terminal event.
    terminal = {"case_result"} if rows[0].get("diagnostic_run_id") else _PHASES
    status = next((r.get("status") for r in reversed(_latest_call(rows)) if r["phase"] in terminal), None)
    if status not in _OUTCOMES:
        status = "unavailable"
    return f"{_OUTCOMES[status]} {status.upper()}"


def _totals(groups):
    counts = Counter(_outcome(rows).split()[0] for rows in groups)
    return "，".join(f"{key} {n}" for key, n in counts.items()) or "无记录"


def _findings(rows):
    first = next((r for r in rows if r.get("status") == "failed"), None)
    mismatch = next((r for r in rows if r["phase"] in _DISK_CHECKS and any(
        isinstance(obj, dict) and set(obj.get("lab_fields", {}).values()) & {"missing", "mismatch"}
        for obj in r.values())), None)
    parts = []
    for label, row in (("首个失败", first), ("首次字段不符", mismatch)):
        if row:
            attempt = row.get("attempt_id")
            parts.append(label + " " + row["phase"] + (f" ({attempt[:8]})" if attempt else ""))
    if any(r["phase"] in ("cleanup", "com_cleanup", "close", "quit") and r.get("status") == "failed"
           for r in rows):
        parts.append("清理异常")
    return parts


def _sessions(rows, *, compact=False):
    ids = dict.fromkeys(r["word_session_id"] for r in rows if r.get("word_session_id"))
    if not ids:
        return ""
    visible = [value[:8] if compact else value for value in list(ids)[:4]]
    return " word_session_id=" + ",".join(visible) + (" 等" if len(ids) > 4 else "")


def _attempts(rows):
    by_attempt = defaultdict(list)
    for row in rows:
        by_attempt[row.get("attempt_id")].append(row)
    outer = by_attempt.pop(None, [])
    attempts = list(by_attempt.items())
    lines = []
    for index, (attempt, batch) in enumerate(attempts, 1):
        if 2 < index < len(attempts):
            if index == 3:
                lines.append(f"  另有 {len(attempts) - 3} 次尝试，见附录")
            continue
        parts = [f"  第 {index} 次 attempt_id={attempt}" + _sessions(batch)]
        if any(r.get("recopy") is True for r in batch):
            parts.append("重新复制")
        skipped = next((r["skipped"] for r in batch if r["phase"] == "working_copy" and r.get("skipped")), None)
        if skipped:
            parts.append(f"跳过 {skipped}")
        write = next((r.get("status") for r in reversed(batch)
                      if r["phase"] == "write_form" and r.get("status") in ("passed", "failed")), None)
        if write:
            parts.append("写入" + _OUTCOMES[write])
        if len(attempts) > 1:
            parts.extend(_findings(batch))
        lines.append(" · ".join(parts))
    if sessions := _sessions(outer):
        lines.append("  操作级" + sessions)
    return lines


def _business_summary(history):
    rows = _latest_call(history)
    head = rows[0]
    if head["channel"] == "application_form":
        title = "申请单"
    elif head["channel"] == "report_migration":
        title = "报告迁移"
    elif head["channel"] == "report_generation":
        title = "报告生成"
    else:
        title = {"report_save": "报告保存", "validate_preview": "预览复核"}.get(
            str(head.get("operation")), "报告预览")
    identifier = "preview_id" if head.get("preview_id") else "operation_id"
    result = [title, _outcome(rows), f"{identifier}={_chain(head)}"]
    result.extend(_findings(rows))
    for row in rows:
        if row["phase"] == "published_verify" and row.get("status") == "passed":
            result.append("正式件回读通过")
        if row["phase"] == "after_rollback" and row.get("restored") is True:
            result.append("旧件已恢复")
        if row["phase"] == "pdf_readback" and row.get("page_count"):
            result.append(f"PDF {row['page_count']} 页")
    if title == "报告预览" and not any(r["phase"] == "export" for r in rows):
        result.append("未记录 PDF 导出")
    if rows is not history and any(r["phase"] in _PHASES and r.get("status") for r in history[:-len(rows)]):
        result.append("同一编号已续做，前次见附录")
    return [" · ".join(result), *_attempts(rows)]


def _summary(groups, latest_run, runtime, warnings, words):
    daily = [rows for (_, _, run, _), rows in groups.items() if not run]
    checks = [rows for (backend, _, run, _), rows in groups.items()
              if run and (backend, run) == latest_run]
    recent = daily[-_DAILY_LIMIT:]
    where = _origin(checks[0][0], runtime) if checks else "日志范围内"
    lines = ["ConnLab Office 诊断", f"近期业务（含历史）  {_totals(recent)}",
             f"最近独立对照（{where}）  {_totals(checks)}", "", f"版本 {runtime.get('git_commit', '未知')} · PID {runtime['pid']}",
             f"本次启动 {runtime.get('backend_id', '未知')} · 清单匹配 {runtime.get('manifest_match')}",
             f"Windows {runtime.get('windows')} · Word {', '.join(words) or '未取得'}",
             f"EXE SHA-256 {runtime.get('exe_sha256', '未取得')}", *warnings,
             "完整轨迹见 office-details.txt。首个失败可能来自早期尝试，请以操作终态为准。", "",
             f"最近业务操作（显示 {min(len(daily), _DAILY_LIMIT)}/{len(daily)}）"]
    for rows in reversed(recent):
        block = _business_summary(rows)
        block[0] = _origin(_latest_call(rows)[0], runtime) + " · " + block[0]
        lines.extend(block)
    if not latest_run:
        return lines
    backend, run = latest_run
    origin = _origin(checks[0][0] if checks else dict(backend_id=backend), runtime)
    lines.extend(["", f"最近独立对照 · {origin} · diagnostic_run_id={run}（下列标识显示前 8 位）"])
    if not checks:
        lines.append("暂无用例记录。")
    for history in checks:
        rows = _latest_call(history)
        terminal = next((r for r in reversed(rows) if r["phase"] == "case_result"), {})
        case = rows[0].get("case_id")
        parts = [f"{case} {_CASE_LABELS.get(case, '未知')}", _outcome(rows)]
        parts.extend(str(terminal[k]) for k in ("reason", "first_failure") if terminal.get(k))
        if case == "A6":
            parts.append("打开方式 " + str(terminal.get("open_password_mode", "未知")))
        if terminal.get("process_cleanup"):
            parts.append("Word 退出核实 " + str(terminal["process_cleanup"]))
        if attempt := rows[0].get("attempt_id"):
            parts.append(f"attempt_id={attempt[:8]}" + _sessions(rows, compact=True))
        lines.append(" · ".join(parts))
    return lines


def _origin(row, runtime):
    stamp = row.get("timestamp_utc", "")[:19].replace("T", " ")
    origin = "启动身份未知"
    if row.get("backend_id") and runtime.get("backend_id"):
        origin = "本次启动" if row["backend_id"] == runtime["backend_id"] else "历史记录"
    return f"{origin} {stamp} UTC" if stamp else origin


def _details(records):
    context = None
    output = []
    for row in records:
        name = row["phase"]
        status = row.get("status", "observed")
        current = row.get("attempt_id"), row.get("word_session_id")
        if context != current:
            context = current
            batch = f"attempt_id={current[0]}" if current[0] else "操作级"
            session = f" word_session_id={current[1]}" if current[1] else ""
            output.append(f"  [{batch}{session}]")
        if status == "started":
            continue
        parts = []
        for key in ("reason", "recopy", "row", "skip_rows", "requested_read_only", "field", "field_key", "error", "hresult", "winerror", "page_count", "output_state",
                    "restored", "exited", "matched", "read_only", "call_style",
                    "open_password_mode", "working_dir_policy", "word_lifecycle_policy",
                    "preview_composition_mode", "preview_output_policy", "save_method",
                    "body_changed", "process_cleanup", "verification", "changed", "unchanged", "skipped", "background_saves", "owned_pid"):
            if key in row and (key not in ("open_password_mode", "working_dir_policy", "word_lifecycle_policy",
                                             "preview_composition_mode", "preview_output_policy", "save_method")
                               or name in ("case_result", "open_options", "save", "export")):
                parts.append(f"{key}={row[key]}")
        for key, obj in row.items():
            if not isinstance(obj, dict) or "readable" not in obj:
                continue
            if obj.get("error") and obj["readable"]:
                parts.append(f"{key} body unavailable ({obj['error']})")
            if obj.get("body_sha256"):
                parts.append(key + ".body=" + obj["body_sha256"][:12])
            if "lab_fields" in obj:
                parts.append(str(obj["lab_fields"]))
            if "pdf_header" in obj:
                parts.append(f"PDF={obj['pdf_header']} bytes={obj.get('size_bytes')}")
            if not obj["readable"]:
                parts.append(f"{key} unavailable ({obj.get('error', 'unknown')})")
        if parts or status != "observed":
            output.append(f"  {name}  {status.upper()}  " + " ".join(parts))
    return output


def write_office_views(archive, records, warnings):
    runtime = environment()
    cases, fingerprints, groups = [], [], OrderedDict()
    words = {}
    latest_run = None
    channels = {name: [] for name in OFFICE_TRACE_CHANNELS}
    for row in records:
        if row.get("word_version"):
            words[row["word_version"]] = {k: v for k, v in row.items() if k in (
                "word_version", "word_build", "word_bits")}
        channel = row.get("channel")
        backend, run = row.get("backend_id"), row.get("diagnostic_run_id")
        if run and (row["phase"] in ("diagnostics_start", "case_start", "case_result") or latest_run is None):
            latest_run = backend, run
        if channel in channels:
            channels[channel].append(row)
            identity = backend, channel, run, _chain(row)
            groups.setdefault(identity, []).append(row)
            if not run:
                groups.move_to_end(identity)
        if row.get("phase") == "case_result":
            cases.append(row)
        if any(isinstance(obj, dict) and "path_id" in obj for obj in row.values()):
            fingerprints.append(row)

    for channel, rows in channels.items():
        archive.writestr(channel.replace("_", "-") + "-trace.jsonl",
                         "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    archive.writestr("environment.json", _dump({"exporting_backend": runtime, "word": list(words.values()),
        "sessions": [r for r in records if r["phase"] in ("backend_started", "diagnostics_start")]}))
    archive.writestr("compatibility-results.json", _dump(cases))
    archive.writestr("artifact-fingerprints.json", _dump(fingerprints))
    brief = _summary(groups, latest_run, runtime, warnings, words)
    archive.writestr("summary.txt", "\n".join(brief).encode("utf-8-sig"))
    lines = [
        "ConnLab Office 诊断附录 · 同一操作内按日志顺序列出尝试和 Word 会话。",
        "未标明尝试的事件属于操作级，未记录的步骤不能视为通过。",
        "各操作的完整指纹和耗时见对应的 trace.jsonl 文件。",
        "A1 空白保存。A2、A6 只写收样日期并比较双密码与简化参数。A3 写五个字段。",
        "A4、A5 比较历史与当前打开方式。A7 切换目录。A8 先退出再处理页眉。",
        "P1 空白 PDF。P2 已有报告。P3 统一保存计划。P4 重放。P5 切换目录。P6 退出后等待。",
        "缺少候选时 P5、P6 用 P1 的样本。请先核对输入指纹。",
    ]
    for (backend, channel, run, key), rows in reversed(groups.items()):
        lines.extend(["", f"{channel}  {run or ''}  {key}  "
                      f"{_origin(rows[0], runtime)} backend_id={backend or '未知'}  {_outcome(rows)}",
                      *_details(rows)])
    archive.writestr("office-details.txt", "\n".join(lines).encode("utf-8-sig"))
