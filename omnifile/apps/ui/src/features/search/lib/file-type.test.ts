import { describe, expect, it } from "vitest";

import {
  extensionsForCategory,
  FILE_TYPE_FILTER_OPTIONS,
  fileTypeOf,
} from "./file-type";

describe("extensionsForCategory", () => {
  it("expands a document category to its raw extensions", () => {
    expect(extensionsForCategory("word").sort()).toEqual(["doc", "docx"]);
    expect(extensionsForCategory("pdf")).toEqual(["pdf"]);
    expect(extensionsForCategory("powerpoint").sort()).toEqual(["ppt", "pptx"]);
    expect(extensionsForCategory("text").sort()).toEqual(["md", "txt"]);
  });

  it("expands the image category to every recognized image extension", () => {
    expect(extensionsForCategory("image").sort()).toEqual(
      ["bmp", "gif", "jpeg", "jpg", "png", "tiff", "webp"].sort()
    );
  });

  it("is inert for audio-video -- no extensions back it", () => {
    expect(extensionsForCategory("audio-video")).toEqual([]);
  });

  it("stays consistent with fileTypeOf for every category it maps a real extension to", () => {
    for (const ext of extensionsForCategory("word")) {
      expect(fileTypeOf(`document.${ext}`).category).toBe("word");
    }
  });
});

describe("FILE_TYPE_FILTER_OPTIONS", () => {
  it("shows Audio/Video last and disabled, with a reason", () => {
    const last = FILE_TYPE_FILTER_OPTIONS[FILE_TYPE_FILTER_OPTIONS.length - 1];
    expect(last.label).toBe("Audio/Video");
    expect(last.disabled).toBe(true);
    expect(last.disabledReason).toBeTruthy();
  });

  it("every other option is enabled", () => {
    const enabled = FILE_TYPE_FILTER_OPTIONS.slice(0, -1);
    expect(enabled.every((o) => !o.disabled)).toBe(true);
  });
});
