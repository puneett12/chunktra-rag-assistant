import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { Logo } from "@/components/logo";

it("is named, leads home by a full page load, and replays when pointed at", () => {
  const { container } = render(<Logo />);
  const link = screen.getByRole("link", { name: "Chunktra home" });
  expect(link).toHaveAttribute("href", "/");
  // nothing steps in, so the browser itself loads the page (a <Link> would cancel this)
  let cancelled = true;
  const look = (e: Event) => {
    cancelled = e.defaultPrevented;
    e.preventDefault();
  };
  window.addEventListener("click", look, { once: true });
  fireEvent.click(link);
  expect(cancelled).toBe(false);
  const before = container.querySelector(".logo-trace");
  fireEvent.pointerEnter(link);
  expect(container.querySelector(".logo-trace")).not.toBe(before);
});
