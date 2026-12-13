import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { ActionBar, ActionButton, IconButton } from "./Actions";

it("keeps secondary and busy actions from submitting a form", async () => {
  const user = userEvent.setup();
  const open = vi.fn();
  const submit = vi.fn();
  render(
    <form onSubmit={event => { event.preventDefault(); submit(); }}>
      <ActionBar label="File actions">
        <IconButton icon="folder" label="Open folder for Project A" onClick={open} />
        <ActionButton busy type="submit" icon="file">Saving</ActionButton>
        <ActionButton type="submit" variant="primary" icon="search">Search</ActionButton>
      </ActionBar>
    </form>
  );

  await user.tab();
  const folder = screen.getByRole("button", { name: "Open folder for Project A" });
  expect(document.activeElement).toBe(folder);
  await user.keyboard("{Enter}");
  expect(open).toHaveBeenCalledOnce();

  const saving = screen.getByRole("button", { name: "Saving", busy: true });
  expect(saving).toHaveProperty("disabled", true);
  await user.click(saving);
  expect(submit).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Search" }));
  expect(submit).toHaveBeenCalledOnce();
});
