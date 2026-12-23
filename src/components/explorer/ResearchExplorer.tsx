import type { ReactNode } from "react";
import "./explorer.css";

interface ExplorerProps {
  query: string;
  disease: string | null;
  diseases: string[];
  loading: boolean;
  error: string | null;
  stats: {
    diseases?: number;
    genes?: number;
    drugs?: number;
    relationships?: number;
  } | null;
  onQueryChange: (value: string) => void;
  onSearch: (disease?: string) => void;
  onPatientTwin: () => void;
  onDrugInteraction: () => void;
  onResearchAgent: () => void;
  dnaSearch: ReactNode;
  graph: ReactNode;
  results: ReactNode;
}

function ToolIcon({ type }: { type: string }) {
  return (
    <svg
      width="28"
      height="28"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {type === "twin" ? (
        <>
          <circle cx="12" cy="6" r="3" />
          <path d="M5 21v-4a7 7 0 0 1 14 0v4M12 12v9M8 16h8" />
        </>
      ) : type === "drug" ? (
        <>
          <path d="M5 19a5 5 0 0 1 0-7l7-7a5 5 0 0 1 7 7l-7 7a5 5 0 0 1-7 0Z" />
          <path d="m8.5 8.5 7 7" />
        </>
      ) : (
        <>
          <circle cx="12" cy="12" r="3" />
          <circle cx="4" cy="5" r="2" />
          <circle cx="20" cy="5" r="2" />
          <circle cx="4" cy="19" r="2" />
          <circle cx="20" cy="19" r="2" />
          <path d="m6 7 4 3m8-3-4 3m-8 7 4-3m8 3-4-3" />
        </>
      )}
    </svg>
  );
}

function EmptyGraph() {
  const nodes = [
    [160, 40], [340, 40], [80, 140],
    [420, 140], [160, 240], [340, 240],
  ];

  return (
    <div className="bx-empty">
      <svg viewBox="0 0 500 280" aria-hidden="true">
        {nodes.map(([x, y], i) => (
          <line
            key={i}
            x1="250"
            y1="140"
            x2={x}
            y2={y}
            stroke="#b6c9b5"
            strokeDasharray="4 5"
          />
        ))}
        {nodes.map(([x, y], i) => (
          <circle
            key={i}
            cx={x}
            cy={y}
            r={i % 2 ? 10 : 15}
            fill="#dce9d3"
            stroke="#83a66c"
          />
        ))}
        <circle cx="250" cy="140" r="38" fill="none" stroke="#a8c19b" strokeDasharray="3 6" />
        <circle cx="250" cy="140" r="25" fill="#034739" />
        <circle cx="250" cy="140" r="8" fill="#BBFD6A" />
      </svg>
      <h3>Every discovery starts with a question.</h3>
      <p>Search for a disease to explore its biological relationships.</p>
      <small>Illustrative network · no query data loaded</small>
    </div>
  );
}

export default function ResearchExplorer(p: ExplorerProps) {
  const tools = [
    {
      type: "twin",
      title: "Patient digital twin",
      description: "Explore computational patient models.",
      action: p.onPatientTwin,
    },
    {
      type: "drug",
      title: "Drug interactions",
      description: "Investigate potential drug interactions.",
      action: p.onDrugInteraction,
    },
    {
      type: "agent",
      title: "Research agent",
      description: "Access AI-assisted research tools.",
      action: p.onResearchAgent,
    },
  ];

  const metrics = [
    ["Diseases", p.stats?.diseases],
    ["Genes", p.stats?.genes],
    ["Drugs", p.stats?.drugs],
    ["Relationships", p.stats?.relationships],
  ] as const;

  return (
    <section id="disease-search" className="bx-explorer">
      <div className="bx-shell">
        <header className="bx-top">
          <span>BIOLENS / RESEARCH WORKSPACE</span>
          <span>01 — EXPLORER</span>
        </header>

        <div className="bx-intro">
          <div className="bx-eyebrow">
            <span className="bx-dot" />
            THE CONNECTED BIOLOGY PROJECT
          </div>
          <h2>Explore the<br /><em>connections.</em></h2>
          <p>
            Investigate relationships across diseases, genes,
            proteins, pathways and drugs through the biomedical
            knowledge graph.
          </p>
        </div>

        <form
          className="bx-search"
          onSubmit={(e) => {
            e.preventDefault();
            p.onSearch();
          }}
        >
          <svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
            <circle cx="10.5" cy="10.5" r="6.5" />
            <path d="m16 16 5 5" />
          </svg>
          <input
            aria-label="Disease name"
            value={p.query}
            onChange={(e) => p.onQueryChange(e.target.value)}
            placeholder="Search a disease..."
            disabled={p.loading}
          />
          <button
            type="submit"
            disabled={p.loading || !p.query.trim()}
          >
            {p.loading ? "Searching…" : "Explore"}
            <span aria-hidden="true">↗</span>
          </button>
        </form>

        <div className="bx-suggestions">
          <span>TRY A QUERY</span>
          {p.diseases.map((d) => (
            <button
              key={d}
              type="button"
              disabled={p.loading}
              onClick={() => p.onSearch(d)}
            >
              {d}
            </button>
          ))}
        </div>

        {p.loading && (
          <div className="bx-feedback" role="status">
            <span className="bx-spinner" />
            Retrieving biomedical knowledge graph data…
          </div>
        )}

        {p.error && (
          <div className="bx-error" role="alert">
            <strong>Unable to complete the query.</strong>
            <p>{p.error}</p>
          </div>
        )}

        <div className="bx-section-label">
          <span>01 / RESEARCH INSTRUMENTS</span>
        </div>

        <div className="bx-tools">
          {tools.map((tool) => (
            <button
              className="bx-tool"
              type="button"
              key={tool.type}
              onClick={tool.action}
            >
              <div className="bx-tool-top">
                <ToolIcon type={tool.type} />
                <span aria-hidden="true">↗</span>
              </div>
              <h3>{tool.title}</h3>
              <p>{tool.description}</p>
            </button>
          ))}
        </div>

        <div className="bx-section-label">
          <span>02 / MOLECULAR SEARCH</span>
        </div>

        <div className="bx-legacy-panel">
          {p.dnaSearch}
        </div>

        <div id="graph-section" className="bx-graph">
          <div className="bx-graph-header">
            <div>
              <span className="bx-eyebrow">03 / KNOWLEDGE GRAPH</span>
              <h3>{p.disease || "Knowledge graph"}</h3>
            </div>
            <span className="bx-status">
              <span className="bx-dot" />
              {p.loading
                ? "Retrieving data"
                : p.disease
                  ? "Query loaded"
                  : "Awaiting query"}
            </span>
          </div>

          <div className="bx-metrics">
            {metrics.map(([label, value]) => (
              <div key={label}>
                <span>{label}</span>
                <strong>{value?.toLocaleString() ?? "—"}</strong>
              </div>
            ))}
          </div>

          <div className="bx-graph-body" aria-busy={p.loading}>
            {p.disease ? p.graph : <EmptyGraph />}
          </div>
        </div>

        {p.results}

        <div className="bx-disclaimer">
          Research and education only. Not medical advice.
        </div>
      </div>
    </section>
  );
}
