"""Derive support views from the existing rotating log, never from business files."""
from collections import defaultdict
import json

from backend.shared.office_trace import environment


def _dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2)


def _chain(record):
    return record.get("case_id") or record.get("preview_id") or record.get("operation_id") or "unknown"


def _details(records):
    first_failure = next((r for r in records if r.get("status") == "failed"), None)
    mismatch = None
    output = []
    for row in records:
        name = row["phase"]
        status = row.get("status", "observed")
        if status == "started":
            continue
        parts = []
        for key in ("field", "field_key", "error", "hresult", "winerror", "page_count", "output_state",
                    "restored", "exited", "matched", "read_only", "save_method", "call_style",
                    "body_changed", "process_cleanup", "verification", "changed", "unchanged", "skipped", "background_saves", "owned_pid"):
            if key in row:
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
                if not mismatch and name in ("after_save", "after_close", "after_quit", "header_post_normalize") and (
                        set(obj["lab_fields"].values()) & {"missing", "mismatch"}):
                    mismatch = name
            if "pdf_header" in obj:
                parts.append(f"PDF={obj['pdf_header']} bytes={obj.get('size_bytes')}")
            if not obj["readable"]:
                parts.append(f"{key} unavailable ({obj.get('error', 'unknown')})")
        if parts or status != "observed":
            output.append(f"  {name}  {status.upper()}  " + " ".join(parts))
    if first_failure:
        output.insert(0, "  首个失败阶段 " + first_failure["phase"])
    if mismatch:
        output.insert(0, "  最早观察到字段不匹配 " + mismatch + "，请结合后续回读判断")
    return output


def write_office_views(archive, records, warnings):
    runtime = environment()
    cases, fingerprints, groups = [], [], defaultdict(list)
    words = {}
    channels = {"application_form": [], "report_preview": []}
    for row in records:
        if row.get("word_version"):
            words[row["word_version"]] = {k: v for k, v in row.items() if k in (
                "word_version", "word_build", "word_bits")}
        channel = row.get("channel")
        if channel in channels:
            channels[channel].append(row)
            groups[(channel, row.get("diagnostic_run_id"), _chain(row))].append(row)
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
    lines = [
        "ConnLab Office 诊断", "当前后端 PID " + str(runtime["pid"]),
        "本次启动 " + str(runtime.get("backend_id", "未知")),
        "版本 " + str(runtime.get("git_commit", "开发版或无法确认")),
        "EXE SHA-256 " + str(runtime.get("exe_sha256", "无法取得")),
        "清单匹配 " + str(runtime.get("manifest_match")),
        "Windows " + str(runtime.get("windows")) + "  Word " + str(list(words.values()) or "未取得"),
        *warnings, "", "独立对照仅在临时副本上运行，不发布或替换原件。",
        "PASSED 通过，FAILED 失败，SKIPPED 未执行，CANCELLED 已取消，INCONCLUSIVE 或 UNAVAILABLE 证据不足，清理失败请查看 cleanup。",
        "未记录的步骤不能视为通过。对比前请核对同一份输入的完整指纹。",
        "A1 空白保存。A2、A6 只写收样日期并比较双密码与简化参数。A3 写五个字段。",
        "A4、A5 比较历史与当前打开方式。A7 切换目录。A8 先退出再处理页眉。",
        "P1 空白 PDF。P2 已有报告。P3 统一保存计划。P4 重放。P5 切换目录。P6 退出后等待。",
        "缺少候选时 P5、P6 用 P1 的样本。例行预览请按 preview_id 追踪。",
        "出现不一致请核对 memory_result、after_save、after_close、after_quit 和最终发布核验。",
        "诊断不能证明公司策略是否拦截。旧文件恢复请核对 after_rollback 的 restored。",
    ]
    if not cases:
        lines.append("日志范围内没有已结束的独立对照。")
    for row in cases:
        lines.append(f"{row.get('timestamp_utc', '')[:19]} UTC {row['diagnostic_run_id'][:8]} {row['case_id']} {row['status'].upper()} "
                     f"{row.get('reason', '')} {row.get('first_failure', '')} "
                     f"{row.get('working_dir_policy', '')} {row.get('open_password_mode', '')} "
                     f"{row.get('word_lifecycle_policy', '')} {row.get('preview_composition_mode', '')} "
                     f"{row.get('preview_output_policy', '')}  Word 退出核实 {row.get('process_cleanup', '未记录')}")
    for (channel, run, key), rows in reversed(groups.items()):
        lines.extend(["", f"{channel}  {run or ''}  {key}  {rows[0].get('timestamp_utc', '')}  "
                         + ("本次启动" if rows[0].get("backend_id") == runtime.get("backend_id") else "历史记录"), *_details(rows)])
        if (channel == "report_preview" and rows[0].get("operation") not in ("report_save", "validate_preview")
                and not any(r["phase"] == "export" for r in rows)):
            lines.append("  未记录 PDF 导出调用")
        if channel == "application_form" and not any(r["phase"] == "publish" for r in rows):
            lines.append("  未记录正式发布")
    archive.writestr("summary.txt", "\n".join(lines).encode("utf-8-sig"))
