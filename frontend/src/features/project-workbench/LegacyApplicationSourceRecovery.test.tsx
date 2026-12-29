import {cleanup, render, screen} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {afterEach, expect, it, vi} from "vitest";
import {requestJson} from "../../api/client";
import {LegacyApplicationSourceRecovery} from "./LegacyApplicationSourceRecovery";

vi.mock("../../api/client", () => ({requestJson: vi.fn()}));
vi.mock("../../api/runtime", () => ({boundResourceUrl: (path: string) => path}));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it("reads historical evidence only on request and adopts only a reviewed timing hint", async () => {
  const request = vi.mocked(requestJson);
  request.mockResolvedValueOnce({source_name: "received.docx", transfer_time_hint: "≤45 s", review_token: "reviewed"});
  request.mockResolvedValueOnce({transfer_time_hint: "≤45 s"});
  const user = userEvent.setup();
  render(<LegacyApplicationSourceRecovery projectId="p1" disabled={false} />);

  expect(request).not.toHaveBeenCalled();
  await user.click(screen.getByText("Recover a legacy Application Form"));
  await screen.findByRole("link", {name: "Download received.docx"});
  expect(request).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole("button", {name: "Save timing hint"}));
  expect((await screen.findByRole("status")).textContent).toContain("Timing hint saved");
  expect(request.mock.calls[1][1]).toEqual({method: "POST", body: JSON.stringify({review_token: "reviewed"})});
});
