import {fireEvent, render, screen} from "@testing-library/react";
import {expect, it, vi} from "vitest";
import {listProjects, downloadSupportDiagnosticBundle} from "../api/client";
import {runOfficeDiagnostics} from "../api/officeDiagnostics";
import {SettingsDiagnostics} from "./SettingsDiagnostics";

vi.mock("../api/officeDiagnostics", () => ({runOfficeDiagnostics: vi.fn()}));
vi.mock("../api/client", () => ({listProjects: vi.fn(), downloadSupportDiagnosticBundle: vi.fn()}));

it("runs only on demand and reports missing samples and failed stages", async () => {
  vi.mocked(listProjects).mockResolvedValue([]);
  vi.mocked(runOfficeDiagnostics).mockImplementation(async (body, receive) => {
    expect(body.has("form")).toBe(false);
    receive({case_id: "A2", status: "skipped", reason: "select_form_copy"});
    receive({case_id: "A6", status: "inconclusive", reason: "simple_open_not_verified"});
    receive({case_id: "P1", status: "failed", first_failure: "process_identification"});
    receive({status: "complete"});
  });
  render(<SettingsDiagnostics />);
  expect(runOfficeDiagnostics).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", {name: "Run Office diagnostics"}));
  expect(await screen.findByText(/1 failed/)).toBeTruthy();
  expect(screen.getByText(/No form selected/)).toBeTruthy();
  expect(screen.getByText(/Simplified write open unconfirmed/)).toBeTruthy();
  expect(screen.getByText(/process_identification/)).toBeTruthy();
  vi.mocked(downloadSupportDiagnosticBundle).mockRejectedValue(new Error("No readable logs"));
  fireEvent.click(screen.getByRole("button", {name: "Export diagnostics"}));
  expect(await screen.findByText(/No readable logs/)).toBeTruthy();
});
