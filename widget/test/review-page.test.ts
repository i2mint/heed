import { afterEach, expect, it, vi } from "vitest";
import source from "../../heed/static/review/review.js?raw";

// The review page's own script (heed/static/review/review.js), run against a fake API.
const PAGE = {
  id: "abc123",
  title: "Cut",
  note: null,
  created_at: "2026-01-02T03:04:05Z",
  updated_at: null as string | null,
  media: [
    { name: "still 1.png", kind: "image" },
    { name: "cut.mp4", kind: "video" },
  ],
};

async function open(page: typeof PAGE): Promise<string[]> {
  document.body.innerHTML = '<main id="review" data-api="/r"></main>';
  history.replaceState(null, "", `#${page.id}`); // no hashchange event, which reloads the page
  vi.stubGlobal("fetch", async (url: string) => {
    const body = url.includes("/threads/") ? { comments: [], can_moderate: false } : page;
    return { ok: true, status: 200, json: async () => body };
  });
  new Function(source)();
  await vi.waitFor(() => expect(document.querySelector("figure")).not.toBeNull());
  return [...document.querySelectorAll("figure img, figure video, a.download")].map((n) => n.getAttribute("src") ?? n.getAttribute("href")!);
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("gives a file published again a new address, and an unchanged one the same", async () => {
  vi.useFakeTimers({ toFake: ["setInterval"] });
  const first = await open(PAGE);
  expect(first[0]).toBe("/r/pages/abc123/media/still%201.png?v=2026-01-02T03%3A04%3A05Z");
  expect(first[1]).toBe("/r/pages/abc123/media/still%201.png?download=1&v=2026-01-02T03%3A04%3A05Z");
  expect(await open(PAGE)).toEqual(first);
  const second = await open({ ...PAGE, updated_at: "2026-01-02T04:00:00Z" });
  expect(second).toHaveLength(4);
  second.forEach((address, i) => expect(address).not.toBe(first[i]));
});
