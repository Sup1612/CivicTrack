import { describe, expect, it } from "vitest";
import { parse } from "./qr";

describe("parse (what a scanned CivicTrack QR carries)", () => {
  it("reads signed sticker links, dots included", () => {
    expect(parse("http://192.168.1.5:5173/r/ct1.tdbzKBt0vHfBYbDVCB6jh.l5OcjGWooq0")).toEqual({
      token: "ct1.tdbzKBt0vHfBYbDVCB6jh.l5OcjGWooq0",
    });
    expect(parse(" https://x.org/r/ct1.AbC.dEf9?utm=1 ")).toEqual({ token: "ct1.AbC.dEf9" });
  });
  it("reads typed short codes", () => {
    expect(parse("7nsxex")).toEqual({ code: "7NSXEX" });
  });
  it("rejects other QR content", () => {
    expect(parse("https://example.com/menu")).toBeNull();
    expect(parse("WIFI:S:home;T:WPA;P:secret;;")).toBeNull();
  });
});
