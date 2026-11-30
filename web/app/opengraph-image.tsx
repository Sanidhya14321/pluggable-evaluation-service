import { ImageResponse } from "next/og";

// Sharing card. Words only: a number here could not stay true, so live numbers stay on the page.
export const alt = "evalcore: certify AI applications with honest verdicts";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpengraphImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
          padding: 80,
          background: "#0b0f14",
          color: "#f3f5f7",
          fontFamily: "sans-serif",
        }}
      >
        <div style={{ fontSize: 34, opacity: 0.7 }}>evalcore</div>
        <div style={{ fontSize: 68, fontWeight: 700, marginTop: 16, lineHeight: 1.1 }}>
          Is this AI release good enough to ship?
        </div>
        <div style={{ fontSize: 32, marginTop: 28, opacity: 0.85 }}>
          Frozen test sets · pass / fail / N/A / error · 95% intervals · two clicks to the failing case
        </div>
      </div>
    ),
    size,
  );
}
