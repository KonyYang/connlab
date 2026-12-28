import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { requestJson } from "../../api/client";
import { ApplicationOriginal } from "./ApplicationOriginal";

vi.mock("../../api/client", () => ({requestJson: vi.fn()}));
vi.mock("../../api/runtime", () => ({boundResourceUrl: (url: string) => url}));
const request = vi.mocked(requestJson);
const inventory = {project_id: "p1", product: "Connector", ltr: "DL-001", forms: [], versions: []};
const review = {project_id: "p1", source_name: "r.docx", output_name: "request.docx",
  sha256: "digest", form_no: "E-3718", review_token: "only-after-review", document_ltr: ""};

afterEach(() => {cleanup(); vi.resetAllMocks();});

describe("Application Form originals", () => {
  it("previews an explicit upload and commits the reviewed bytes only on confirmation", async () => {
    const user = userEvent.setup();
    const refresh = vi.fn();
    request.mockResolvedValueOnce(inventory).mockResolvedValueOnce(review)
      .mockResolvedValueOnce({project_id: "p1", revision: 1, sha256: "digest"})
      .mockResolvedValueOnce({...inventory, versions: [{revision: 1, source_name: "r.docx", imported_at: "2026-12-29"}]});
    render(<ApplicationOriginal projectId="p1" disabled={false} onImported={refresh}/>);
    expect(request).not.toHaveBeenCalled();
    await user.click(screen.getByText("Application Form originals"));
    await screen.findByRole("button", {name: "Import Application Form"});
    const file = new File(["synthetic"], "r.docx");
    await user.upload(screen.getByLabelText("Application Form DOCX"), file);
    await screen.findByText(/No LTR was found/);
    expect(request.mock.calls[1][0]).toMatch(/originals\/preview$/);
    expect(refresh).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", {name: "Confirm import"}));
    await screen.findByRole("link", {name: /Download v1/});
    expect(refresh).toHaveBeenCalledOnce();
    const body = request.mock.calls[2][1]!.body as FormData;
    expect(body.get("review_token")).toBe("only-after-review");
    expect(body.get("file")).toBe(file);
    expect(screen.getByRole("button", {name: "Re-import Application Form"})).toBeTruthy();
  });

  it("cancels a preview without changing the version or generating a document", async () => {
    const user = userEvent.setup();
    const refresh = vi.fn();
    request.mockResolvedValueOnce(inventory).mockResolvedValueOnce(review);
    render(<ApplicationOriginal projectId="p1" disabled={false} onImported={refresh}/>);
    await user.click(screen.getByText("Application Form originals"));
    await user.upload(await screen.findByLabelText("Application Form DOCX"), new File(["test"], "r.docx"));
    await user.click(await screen.findByRole("button", {name: "Cancel import"}));
    expect(screen.queryByRole("button", {name: "Confirm import"})).toBeNull();
    expect(request).toHaveBeenCalledTimes(2);
    expect(refresh).not.toHaveBeenCalled();
  });
});
