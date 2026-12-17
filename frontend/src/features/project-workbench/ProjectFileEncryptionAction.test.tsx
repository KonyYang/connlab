import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  executeProjectFileEncryption,
  openLocalProjectFolder,
  previewProjectFileEncryption,
  type ProjectFileEncryptionPreview,
  type ProjectFileEncryptionItem,
} from "../../api/client";
import { ProjectFileEncryptionAction } from "./ProjectFileEncryptionAction";

vi.mock("../../api/client", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../api/client")>(),
  previewProjectFileEncryption: vi.fn(),
  executeProjectFileEncryption: vi.fn(),
  openLocalProjectFolder: vi.fn(),
}));

const preview = vi.mocked(previewProjectFileEncryption);
const execute = vi.mocked(executeProjectFileEncryption);
const record: ProjectFileEncryptionItem = {
  file_name: "record.docx", target_file_name: "record_Secured.docx", location: "test_results", office_kind: "word",
  mode: "secured_copy", conflict: true,
};
const report: ProjectFileEncryptionItem = {
  file_name: "report.docx", target_file_name: "report.docx", location: "official_root", office_kind: "word",
  mode: "replace_in_place", conflict: false,
};
const plan: ProjectFileEncryptionPreview = {
  project_id: "P1", status: "conflict", plan_token: "initial", conflict_count: 1,
  items: [report, record], blockers: [], warnings: [],
};
const initialResult = {
  project_id: "P1", encrypted_count: 1, skipped_count: 1, failed_count: 0,
  items: [
    { file_name: "report.docx", location: "official_root", status: "encrypted", message: "" },
    { file_name: "record.docx", location: "test_results", status: "skipped", message: "" },
  ],
} as const;
const encryptButton = () => screen.getByRole("button", { name: "Encrypt project files" });
const reviewButton = () => screen.getByRole("button", { name: /review skipped copies/i });

describe("ProjectFileEncryptionAction", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    preview.mockResolvedValue(plan);
    execute.mockResolvedValue({ ...initialResult, items: [...initialResult.items] });
    vi.mocked(openLocalProjectFolder).mockResolvedValue({ project_id: "P1", status: "opened", message: "", local_official_folder_path: null });
  });

  it("processes available files in one click, skips existing secured copies and reports outcomes", async () => {
    const user = userEvent.setup();
    render(<ProjectFileEncryptionAction projectId="P1" available folderPath="D:/isolated/P1" />);
    expect(screen.queryByText(/Source Book/)).toBeNull();
    const lock = encryptButton();
    expect(lock.title).toContain("D:/isolated/P1");
    expect(lock.title).toContain("Source Book");
    expect(screen.getAllByRole("button")).toEqual([lock]);
    expect(openLocalProjectFolder).not.toHaveBeenCalled();
    await user.tab();
    expect(document.activeElement).toBe(lock);
    await user.keyboard("{Enter}");

    expect(preview).toHaveBeenCalledWith("P1");
    expect(execute).toHaveBeenCalledExactlyOnceWith("P1", {
      expected_plan_token: "initial", conflict_action: "skip",
    });
    expect((await screen.findByRole("status")).textContent).toMatch(/encrypted 1.*skipped 1.*failed 0/i);
    expect(screen.getByRole("dialog", {name: "Encrypt project files"})).toBeTruthy();
    expect(screen.getByText(/skipped originals remain in test results/i)).toBeTruthy();
    expect(reviewButton()).toBeTruthy();
    expect(openLocalProjectFolder).toHaveBeenCalledExactlyOnceWith("P1");
  });

  it("lists each failure with its file and reason, alongside successful files", async () => {
    const user = userEvent.setup();
    preview.mockResolvedValue({ ...plan, status: "ready", conflict_count: 0, items: [report] });
    execute.mockResolvedValue({
      project_id: "P1", encrypted_count: 1, skipped_count: 0, failed_count: 2,
      items: [
        initialResult.items[0],
        { file_name: "file.docx", location: "official_root", status: "failed", message: "Close this file." },
        { file_name: "sheet.xlsx", location: "test_results", status: "failed", message: "Source Book is unavailable." },
      ],
    });
    render(<ProjectFileEncryptionAction projectId="P1" available />);
    await user.click(encryptButton());

    expect((await screen.findByRole("status")).textContent).toMatch(/encrypted 1.*failed 2/i);
    const failures = within(screen.getByRole("alert"));
    expect(failures.getByText(/file\.docx.*Close this file/)).toBeTruthy();
    expect(failures.getByText(/sheet\.xlsx.*Source Book is unavailable/)).toBeTruthy();
    expect(openLocalProjectFolder).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /review skipped copies/i })).toBeNull();
  });

  it("reviews only existing copies, allows cancellation, and uses the freshly confirmed plan", async () => {
    const user = userEvent.setup();
    preview.mockResolvedValueOnce(plan)
      .mockResolvedValueOnce({ ...plan, plan_token: "cancelled" })
      .mockResolvedValueOnce({ ...plan, plan_token: "reviewed" });
    render(<ProjectFileEncryptionAction projectId="P1" available />);
    await user.click(encryptButton());
    await user.click(reviewButton());

    const dialog = within(await screen.findByRole("dialog", { name: /replace secured copies/i }));
    expect(dialog.getByText(/record_Secured\.docx/)).toBeTruthy();
    expect(dialog.queryByText(/report\.docx/)).toBeNull();
    const cancel = dialog.getByRole("button", { name: "Cancel" });
    expect(document.activeElement).toBe(cancel);
    await user.click(cancel);
    expect(screen.getByRole("dialog", {name: "Encrypt project files"})).toBeTruthy();
    expect(screen.queryByRole("dialog", {name: /replace secured copies/i})).toBeNull();
    expect(document.activeElement).toBe(reviewButton());
    expect(execute).toHaveBeenCalledTimes(1);

    execute.mockResolvedValueOnce({
      project_id: "P1", encrypted_count: 1, skipped_count: 0, failed_count: 0,
      items: [{ ...initialResult.items[1], status: "encrypted" }],
    });
    await user.click(reviewButton());
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: /replace copies/i }));
    expect(execute).toHaveBeenNthCalledWith(2, "P1", {
      expected_plan_token: "reviewed", conflict_action: "overwrite", conflicts_only: true,
    });
    expect(await screen.findByText(/replaced 1.*failed 0/i)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /review skipped copies/i })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close" }));
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(document.activeElement).toBe(encryptButton());
  });

  it("requests a new safe run when a previously unskipped secured copy appears", async () => {
    const user = userEvent.setup();
    preview.mockResolvedValueOnce(plan).mockResolvedValueOnce({
      ...plan, plan_token: "changed", conflict_count: 2,
      items: [record, { ...record, file_name: "new.docx", target_file_name: "new_Secured.docx" }],
    });
    render(<ProjectFileEncryptionAction projectId="P1" available />);
    await user.click(encryptButton());
    await user.click(reviewButton());
    expect(await screen.findByText(/select the lock button/i)).toBeTruthy();
    expect(screen.getByRole("dialog", {name: "Encrypt project files"})).toBeTruthy();
    expect(execute).toHaveBeenCalledTimes(1);
  });

  it.each(["empty", "blocked"] as const)("explains a %s scan without executing it", async (status) => {
    const user = userEvent.setup();
    preview.mockResolvedValue({ ...plan, status, items: [], conflict_count: 0,
      blockers: status === "blocked" ? ["Create the local Source Book."] : [] });
    render(<ProjectFileEncryptionAction projectId="P1" available />);
    await user.click(encryptButton());
    expect((await screen.findByRole(status === "blocked" ? "alert" : "status")).textContent)
      .toMatch(status === "blocked" ? /Create the local Source Book/ : /no .*files/i);
    expect(execute).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog", {name: "Encrypt project files"})).toBeTruthy();
  });

  it("disables repeat clicks and drops an unfinished preview when the project changes", async () => {
    const user = userEvent.setup();
    let resolvePreview!: (value: ProjectFileEncryptionPreview) => void;
    preview.mockReturnValueOnce(new Promise(resolve => { resolvePreview = resolve; }));
    const view = render(<ProjectFileEncryptionAction projectId="P1" available />);
    await user.click(encryptButton());
    expect(encryptButton()).toHaveProperty("disabled", true);
    expect(encryptButton().getAttribute("aria-busy")).toBe("true");
    expect(screen.getByRole("status").textContent).toBe("Working…");

    view.rerender(<ProjectFileEncryptionAction projectId="P2" available />);
    await act(async () => { resolvePreview(plan); });
    expect(execute).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect((encryptButton() as HTMLButtonElement).disabled).toBe(false);
  });

  it("explains unavailable and read-only encryption in a dialog without executing", async () => {
    const user = userEvent.setup();
    const view = render(<ProjectFileEncryptionAction projectId="P1" available={false} />);
    expect(encryptButton().title).toMatch(/create the local project folder/i);
    await user.click(encryptButton());
    expect(screen.getByRole("alert").textContent).toMatch(/create the local project folder/i);
    await user.click(screen.getByRole("button", {name: "Close"}));
    view.rerender(<ProjectFileEncryptionAction projectId="P1" available readonlyReason="Project is closed." />);
    await user.click(encryptButton());
    expect(screen.getByRole("alert").textContent).toBe("Project is closed.");
    expect(openLocalProjectFolder).not.toHaveBeenCalled();
    expect(preview).not.toHaveBeenCalled();
  });

  it("reports an unavailable opener without misreporting encryption or running it again", async () => {
    const user = userEvent.setup();
    vi.mocked(openLocalProjectFolder).mockResolvedValueOnce({
      project_id: "P1", status: "blocked", message: "Reconnect the drive.", local_official_folder_path: null,
    });
    render(<ProjectFileEncryptionAction projectId="P1" available />);
    await user.click(encryptButton());
    expect((await screen.findByRole("alert")).textContent).toMatch(/Files were encrypted.*Reconnect the drive/);
    expect(screen.getByText(/Encrypted 1 · skipped 1/)).toBeTruthy();
    expect(execute).toHaveBeenCalledTimes(1);
  });
});
