import {boundFetch} from "./runtime";

export type OfficeProgress = {
  case_id?: string;
  diagnostic_run_id?: string;
  status: "starting" | "running" | "passed" | "failed" | "cancelled" | "inconclusive" | "skipped" | "busy" | "complete";
  first_failure?: string;
  process_cleanup?: string;
  reason?: string;
  environment?: {git_commit?: string; pid: number; frozen: boolean; manifest_match?: boolean};
};

export async function runOfficeDiagnostics(body: FormData, receive: (item: OfficeProgress) => void) {
  const base = import.meta.env.VITE_API_BASE_URL ?? "";
  const response = await boundFetch(base + "/api/support/diagnostics/office", {
    method: "POST", body, headers: {"X-ConnLab-Office": "run"}
  });
  if (!response.ok || !response.body) {
    throw new Error(response.status === 422 ? "Choose a DOCX up to 12 MB." : "Cannot start Office checks.");
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  let complete = false;
  while (true) {
    const {done, value} = await reader.read();
    if (done) break;
    const lines = (pending + value).split("\n");
    pending = lines.pop()!;
    for (const line of lines) {
      const result: OfficeProgress = JSON.parse(line);
      if (result.status === "busy") throw new Error("Another Office check is running.");
      receive(result);
      complete = result.status === "complete";
    }
  }
  if (!complete) throw new Error("The connection ended early. Export diagnostics to inspect completed checks.");
}

export async function cancelOfficeDiagnostics(id: string) {
  const base = import.meta.env.VITE_API_BASE_URL ?? "";
  const response = await boundFetch(base + "/api/support/diagnostics/office/" + encodeURIComponent(id) + "/cancel", {
    method: "POST", headers: {"X-ConnLab-Office": "run"}
  });
  if (!response.ok && response.status !== 409) throw new Error("Could not cancel. Wait for the current check to finish.");
}
