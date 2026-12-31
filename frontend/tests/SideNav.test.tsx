import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { SideNav } from "../src/components/SideNav";

test.each([
  [false, "Collapse menu", "«"],
  [true, "Expand menu", "»"],
])("collapsed=%s: an arrow-only button sits beside the business name", (collapsed, name, arrow) => {
  const toggle = vi.fn();
  render(
    <SideNav
      items={[]}
      current="dashboard"
      sector="hospital"
      business="Lifeline Hospital"
      sectorLabel="Hospital"
      collapsed={collapsed}
      onToggle={toggle}
    />,
  );
  const button = screen.getByRole("button", { name });
  expect(button.textContent).toBe(arrow);
  expect(button.parentElement?.textContent).toContain("Lifeline Hospital");
  button.click();
  expect(toggle).toHaveBeenCalled();
});
