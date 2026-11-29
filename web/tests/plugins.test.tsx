/** Plugin views: fallback for unknown plugins, and untrusted text stays text. */
import { render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { generic } from "@/components/plugins/generic";
import { hasCustomViews, viewsFor } from "@/components/plugins/registry";
import { CaseDetail, type CaseDetail as CaseDetailT } from "@/lib/schemas";

const fx = (name: string) => JSON.parse(readFileSync(join(__dirname, "fixtures", name), "utf8"));

function ragDetail(answer: string, citations: string[]): CaseDetailT {
  const d = CaseDetail.parse(fx("case-rag.json"));
  const out = d.observation!.output as Record<string, unknown>;
  return { ...d, observation: { ...d.observation!, output: { ...out, answer, citations } } };
}

describe("registry", () => {
  it("an unknown plugin renders with the generic views (no frontend change needed)", () => {
    expect(hasCustomViews("brand-new-plugin")).toBe(false);
    expect(viewsFor("brand-new-plugin")).toEqual(generic);
  });

  it("known plugins override only what they improve", () => {
    expect(viewsFor("ml").CaseOutput).toBe(generic.CaseOutput);
    expect(viewsFor("rag").CaseOutput).not.toBe(generic.CaseOutput);
  });
});

describe("RAG answer", () => {
  it("links a citation to its retrieved chunk and highlights the gold chunk", () => {
    const d = ragDetail("Alcohol is not reimbursable [POL-002#s5].", ["POL-002#s5"]);
    const { CaseOutput } = viewsFor("rag");
    render(<CaseOutput detail={d} />);
    const link = screen.getByRole("link", { name: "[POL-002#s5]" });
    expect(link.getAttribute("href")).toMatch(/^#chunk-q24-POL-002_s5$/);
    expect(document.getElementById("chunk-q24-POL-002_s5")).not.toBeNull();
    expect(screen.getByText("gold chunk")).toBeInTheDocument();
  });

  it("an id in brackets that was not cited is not linked", () => {
    const d = ragDetail("See [POL-002#s5].", []);
    const { CaseOutput } = viewsFor("rag");
    render(<CaseOutput detail={d} />);
    expect(screen.queryByRole("link", { name: "[POL-002#s5]" })).toBeNull();
  });

  it("HTML in an LLM answer is shown as text, never parsed", () => {
    const evil = '<img src=x onerror="alert(1)"><script>alert(2)</script>';
    const { container } = render(<>{viewsFor("rag").CaseOutput({ detail: ragDetail(evil, []) })}</>);
    expect(container.querySelector("img, script")).toBeNull();
    expect(container.textContent).toContain(evil);
  });
});

describe("chat transcript", () => {
  it("shows each turn as text with its judge label and TTFT", () => {
    const d = CaseDetail.parse(fx("case-chat.json"));
    render(<>{viewsFor("chat").CaseOutput({ detail: d })}</>);
    expect(screen.getByRole("list", { name: "Conversation transcript" })).toBeInTheDocument();
    expect(screen.getByText("still waiting on my new card")).toBeInTheDocument();
    expect(screen.getAllByText(/TTFT/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/\(by judge\)/).length).toBeGreaterThan(0);
  });
});
