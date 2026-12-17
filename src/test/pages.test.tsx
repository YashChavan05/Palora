import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AnimatedAvatar } from "@/components/CompanionAvatar";
import { TEMPLATES } from "@/lib/api";

describe("companion extras", () => {
  it("templates are complete starting points", () => {
    expect(TEMPLATES.length).toBeGreaterThanOrEqual(5);
    for (const t of TEMPLATES) expect(t.data.relationship && t.data.description).toBeTruthy();
  });
  it("animated avatar announces speaking state", () => {
    const { rerender } = render(<AnimatedAvatar name="Maya" />);
    expect(screen.getByRole("img", { name: "Maya" })).toBeTruthy();
    rerender(<AnimatedAvatar name="Maya" speaking level={0.5} />);
    expect(screen.getByRole("img", { name: "Maya speaking" })).toBeTruthy();
  });
});
