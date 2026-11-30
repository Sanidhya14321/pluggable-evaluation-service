import type { Metadata } from "next";

import { PageHeader } from "@/components/ui/primitives";
import styles from "./architecture.module.css";

export const metadata: Metadata = {
  title: "Architecture",
  description: "Data-flow diagrams for the deployed EvalCore platform and its evaluation pipeline.",
};

const runtimeFlows = [
  ["Review a report", "Reviewer → Vercel → Render", "GitHub signs the reviewer in. Vercel forwards report requests with a short-lived role token and renders the returned evidence."],
  ["Run an evaluation", "Render → Caddy → target", "A connector sends each case to an allowlisted HTTPS target with a service key. The response and timing go back to the evaluator."],
  ["Use the playground", "Vercel → Caddy → assistant", "The server-side proxy sends messages to the assistant and retrieves turn traces. The browser never receives the service key."],
  ["Store results and traces", "Render and assistant → Neon", "Render reads test sets and writes reports to the evalcore schema. The assistant stores sessions and traces in its own schema."],
] as const;

function Node({ x, y, width, kind, title, detail }: {
  x: number; y: number; width: number; kind: "entity" | "process" | "store"; title: string; detail: string;
}) {
  return (
    <g transform={`translate(${x} ${y})`} className={styles[kind]}>
      <rect width={width} height="78" rx={kind === "process" ? 16 : 3} />
      {kind === "store" && <path d="M13 0v78" />}
      <text x={width / 2} y="34" textAnchor="middle" className={styles.nodeTitle}>{title}</text>
      <text x={width / 2} y="56" textAnchor="middle" className={styles.nodeDetail}>{detail}</text>
    </g>
  );
}

function RuntimeDiagram() {
  return (
    <figure className={styles.figure}>
      <svg className={styles.diagram} role="img" aria-labelledby="runtime-title runtime-description" viewBox="0 0 1120 510">
        <title id="runtime-title">Deployment topology and runtime data flow</title>
        <desc id="runtime-description">The reviewer uses Vercel, which exchanges authenticated reports with Render and proxies playground messages to the EC2 assistant. Render exchanges test inputs and observations with the targets. Render and the assistant persist data in separate Neon schemas. Evaluators and targets call the model provider.</desc>
        <defs>
          <marker id="dfd-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
            <path d="M0 1 8 5 0 9" fill="none" stroke="context-stroke" strokeWidth="1.6" strokeLinejoin="round" />
          </marker>
          <pattern id="dfd-grid" width="20" height="20" patternUnits="userSpaceOnUse">
            <circle cx="1" cy="1" r="1" className={styles.gridDot} />
          </pattern>
        </defs>
        <rect width="1120" height="510" fill="url(#dfd-grid)" />
        <rect x="225" y="38" width="881" height="232" rx="20" className={styles.boundary} />
        <text x="249" y="66" className={styles.groupLabel}>EVALCORE RUNTIME</text>
        <text x="27" y="129" className={styles.groupLabel}>EXTERNAL ACTOR</text>
        <text x="26" y="369" className={styles.groupLabel}>DATA AND MODEL SERVICES</text>

        <g className={styles.flow} markerEnd="url(#dfd-arrow)" markerStart="url(#dfd-arrow)">
          <path d="M154 183H251" />
          <path d="M449 183H562" />
          <path d="M760 183H873" />
          <path d="M350 144V103Q350 95 358 95H964Q972 95 972 103V144" className={styles.proxy} />
          <path d="M597 222V296Q597 305 588 305H368Q359 305 359 314V392" />
          <path d="M704 222V392" />
          <path d="M904 222V308Q904 316 896 316H776Q768 316 768 324V392" />
          <path d="M1007 222V392" />
        </g>

        <g className={styles.edgeLabel} textAnchor="middle">
          <text x="202" y="172">Requests</text><text x="202" y="204">Evidence</text>
          <text x="505" y="172">Scoped requests</text><text x="505" y="204">Report JSON</text>
          <text x="816" y="172">Case inputs</text><text x="816" y="204">Observations</text>
          <text x="661" y="85">Playground messages and turn traces</text>
          <text x="474" y="293">Test sets and run evidence</text>
          <text x="655" y="283">Evaluator</text><text x="655" y="300">model calls</text>
          <text x="844" y="305">Target model calls</text>
          <text x="1053" y="302">Sessions</text><text x="1053" y="319">and traces</text>
        </g>

        <Node x={24} y={144} width={130} kind="entity" title="Reviewer" detail="Browser" />
        <Node x={251} y={144} width={198} kind="process" title="Web interface" detail="Vercel · Next.js" />
        <Node x={562} y={144} width={198} kind="process" title="Evaluator API" detail="Render · Core + plugins" />
        <Node x={873} y={144} width={198} kind="process" title="Target services" detail="AWS EC2 · Caddy" />
        <Node x={245} y={392} width={228} kind="store" title="Evaluation records" detail="Neon · evalcore schema" />
        <Node x={633} y={392} width={174} kind="entity" title="Model provider" detail="Prompts and responses" />
        <Node x={892} y={392} width={204} kind="store" title="Assistant traces" detail="Neon · assistant schema" />
      </svg>
      <figcaption className={styles.legend}>
        <span><i className={styles.entityKey} aria-hidden="true" /> External actor or service</span>
        <span><i className={styles.processKey} aria-hidden="true" /> Runtime process</span>
        <span><i className={styles.storeKey} aria-hidden="true" /> Data store</span>
        <span><i className={styles.proxyKey} aria-hidden="true" /> Playground route</span>
      </figcaption>
      <dl className={styles.flowSummary}>
        {runtimeFlows.map(([name, route, detail]) => (
          <div key={name}><dt>{name}<span>{route}</span></dt><dd>{detail}</dd></div>
        ))}
      </dl>
    </figure>
  );
}

const evaluation = [
  ["Verify the input", "Read the published test set and confirm its checksum. A mismatch stops the run."],
  ["Call the target", "The plugin connector sends case inputs and records raw output, latency, and applicable streaming timings."],
  ["Run the checks", "Plugins score those observations. Each result is pass, fail, N/A, or error. N/A is excluded from rates."],
  ["Decide and persist", "The core applies configured thresholds and stores the verdict, evidence, and reproducibility metadata in Neon."],
] as const;

export default function Architecture() {
  return (
    <div className={styles.page}>
      <PageHeader title="Architecture" kicker="Follow the data from a reviewer’s request to the evidence saved for an evaluation." />

      <section id="runtime" aria-labelledby="runtime-heading" className={styles.section}>
        <div>
          <h2 id="runtime-heading">Runtime data flow</h2>
          <p className={styles.intro}>The web interface, evaluator, and targets are deployed independently. The diagram shows what each exchanges and where the data is stored.</p>
        </div>
        <RuntimeDiagram />
      </section>

      <section id="evaluation" aria-labelledby="evaluation-heading" className={styles.section}>
        <div>
          <h2 id="evaluation-heading">How an evaluation runs</h2>
          <p className={styles.intro}>The core owns the runner, certification rules, and report format. Plugins supply the connector and checks for each application.</p>
        </div>
        <ol className={styles.pipeline}>
          {evaluation.map(([name, detail], index) => (
            <li key={name}><span aria-hidden="true">{index + 1}</span><h3>{name}</h3><p>{detail}</p></li>
          ))}
        </ol>
        <p className={styles.note}>A required failure or error blocks certification. Reports link from the run to the check and then to the case evidence.</p>
      </section>

      <section id="deployment" aria-labelledby="deployment-heading" className={styles.section}>
        <div>
          <h2 id="deployment-heading">Deployment and access</h2>
          <p className={styles.intro}>GitHub Actions builds SHA-tagged images, applies Neon migrations, and rolls out the revision before running live certification.</p>
        </div>
        <dl className={styles.deployList}>
          <div><dt>Frontend</dt><dd>Vercel builds the Next.js site from the production branch.</dd></div>
          <div><dt>Evaluator</dt><dd>A Render deploy hook requests the same Git revision after the migration.</dd></div>
          <div><dt>Targets</dt><dd>GitHub Actions assumes an AWS role through OIDC, invokes Systems Manager, and rolls out the matching GHCR images behind Caddy.</dd></div>
          <div><dt>Access</dt><dd>GitHub OAuth authenticates people. Scoped runner credentials and server-side service keys secure machine requests.</dd></div>
        </dl>
      </section>
    </div>
  );
}
