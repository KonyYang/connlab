import { render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MatrixAutoGrowTextarea } from "./MatrixAutoGrowTextarea";

function grid(value: string) {
  return ["A", "B", "C"].map((group) => (
    <MatrixAutoGrowTextarea
      key={group}
      ariaLabel={group}
      value={group === "A" ? value : ""}
      onChange={() => {}}
    />
  ));
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("does not force layout for each mounted or edited cell on native auto-sizing browsers", async () => {
  const reads = vi.spyOn(Element.prototype, "scrollHeight", "get");
  vi.stubGlobal("CSS", { supports: () => true });
  const { rerender } = render(<>{grid("")}</>);
  rerender(<>{grid("line 1\nline 2")}</>);
  await Promise.resolve();
  expect(reads).not.toHaveBeenCalled();
});

it("measures legacy cells together and only refits the edited cell on input", async () => {
  vi.stubGlobal("CSS", { supports: () => false });
  const readOrder: string[] = [];
  const reads = vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(() => {
    readOrder.push(document.querySelector("textarea")?.style.height ?? "");
    return 36;
  });
  const { rerender, container } = render(<>{grid("")}</>);
  await Promise.resolve();
  const [first, second] = container.querySelectorAll("textarea");
  expect(readOrder).toEqual(["auto", "auto", "auto"]);
  expect(first.style.height).toBe("40px");
  reads.mockClear().mockReturnValue(80);
  rerender(<>{grid("line 1\nline 2")}</>);
  await Promise.resolve();
  expect(reads).toHaveBeenCalledTimes(1);
  expect(first.style.height).toBe("84px");
  expect(second.style.height).toBe("40px");
});
