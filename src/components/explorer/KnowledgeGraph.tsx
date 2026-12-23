
import { useEffect, useMemo, useState } from "react";
import {
  forceCenter,
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from "d3-force";

type NodeType = "disease" | "gene" | "protein" | "drug" | "pathway" | "other";

interface GraphNode extends SimulationNodeDatum {
  id: string;
  label: string;
  type: NodeType;
}

interface GraphLink extends SimulationLinkDatum<GraphNode> {
  source: string | GraphNode;
  target: string | GraphNode;
  label?: string;
}

interface Props {
  disease: string;
  apiData: any;
  onSelectDrug: (name: string) => void;
  selectedDrug: string | null;
  onSelectGene?: (name: string) => void;
}

const COLORS: Record<NodeType, string> = {
  disease: "#034739",
  gene: "#BBFD6A",
  protein: "#8CCBBA",
  drug: "#D49A43",
  pathway: "#8C91A3",
  other: "#A6ADA6",
};

function normalizeType(value: unknown): NodeType {
  const type = String(value ?? "").toLowerCase();

  if (type.includes("disease")) return "disease";
  if (type.includes("gene")) return "gene";
  if (type.includes("protein")) return "protein";
  if (type.includes("drug")) return "drug";
  if (type.includes("pathway")) return "pathway";

  return "other";
}

function makeGraph(data: any) {
  const rawNodes = Array.isArray(data?.nodes) ? data.nodes : [];
  const rawEdges = Array.isArray(data?.edges) ? data.edges : [];

  const nodes: GraphNode[] = rawNodes
    .filter((node: any) => node?.id != null)
    .map((node: any) => ({
      id: String(node.id),
      label: String(node.name ?? node.label ?? node.id),
      type: normalizeType(node.type),
    }));

  const ids = new Set(nodes.map((node) => node.id));

  const links: GraphLink[] = rawEdges
    .filter((edge: any) =>
      ids.has(String(edge.source)) &&
      ids.has(String(edge.target))
    )
    .map((edge: any) => ({
      source: String(edge.source),
      target: String(edge.target),
      label: edge.type ?? edge.relationship ?? "",
    }));

  return { nodes, links };
}

export default function KnowledgeGraph({
  disease,
  apiData,
  onSelectDrug,
  selectedDrug,
  onSelectGene,
}: Props) {
  const graph = useMemo(
    () => makeGraph(apiData),
    [apiData]
  );

  const [nodes, setNodes] = useState<GraphNode[]>([]);
  const [hovered, setHovered] = useState<string | null>(null);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [filter, setFilter] = useState<NodeType | "all">("all");

  useEffect(() => {
    const simulationNodes = graph.nodes.map((node) => ({ ...node }));
    const simulationLinks = graph.links.map((link) => ({ ...link }));

    if (!simulationNodes.length) {
      setNodes([]);
      return;
    }

    const simulation = forceSimulation<GraphNode>(simulationNodes)
      .force(
        "link",
        forceLink<GraphNode, GraphLink>(simulationLinks)
          .id((node) => node.id)
          .distance(105)
          .strength(0.55)
      )
      .force("charge", forceManyBody().strength(-260))
      .force("center", forceCenter(0, 0))
      .force("collision", forceCollide<GraphNode>(27))
      .alphaDecay(0.035);

    simulation.on("tick", () => {
      setNodes(simulationNodes.map((node) => ({ ...node })));
    });

    return () => {
      simulation.stop();
    };
  }, [graph]);

  const visibleNodes = nodes.filter(
    (node) => filter === "all" || node.type === filter
  );

  const visibleIds = new Set(visibleNodes.map((node) => node.id));

  const visibleLinks = graph.links.filter((link) => {
    const source = typeof link.source === "string"
      ? link.source
      : link.source.id;

    const target = typeof link.target === "string"
      ? link.target
      : link.target.id;

    return visibleIds.has(source) && visibleIds.has(target);
  });

  const getPosition = (id: string) =>
    nodes.find((node) => node.id === id);

  const selectNode = (node: GraphNode) => {
    setSelected(node);

    if (node.type === "drug") {
      onSelectDrug(node.label);
    }

    if (
      (node.type === "gene" || node.type === "protein") &&
      onSelectGene
    ) {
      onSelectGene(node.label);
    }
  };

  const filters: Array<{ label: string; value: NodeType | "all" }> = [
    { label: "All entities", value: "all" },
    { label: "Diseases", value: "disease" },
    { label: "Genes", value: "gene" },
    { label: "Proteins", value: "protein" },
    { label: "Drugs", value: "drug" },
    { label: "Pathways", value: "pathway" },
  ];

  return (
    <section className="overflow-hidden rounded-3xl border border-[#034739]/15 bg-[#F8F8F2] text-[#183B32]">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#034739]/10 px-5 py-5">
        <div>
          <p className="font-mono text-[10px] tracking-[0.2em] text-[#668176]">
            BIOLENS / KNOWLEDGE GRAPH
          </p>
          <h3 className="mt-1 text-xl font-semibold">
            {disease}
          </h3>
        </div>

        <div className="flex gap-4 text-xs text-[#668176]">
          <span>{nodes.length} entities</span>
          <span>{graph.links.length} relationships</span>
        </div>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-[#034739]/10 px-5 py-3">
        {filters.map((item) => (
          <button
            key={item.value}
            onClick={() => setFilter(item.value)}
            className={`rounded-full border px-3 py-1.5 text-xs transition-colors ${
              filter === item.value
                ? "border-[#034739] bg-[#034739] text-white"
                : "border-[#034739]/15 bg-white text-[#48665A] hover:border-[#034739]"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      <div className="grid lg:grid-cols-[1fr_260px]">
        <div className="relative min-h-[460px] overflow-hidden bg-[#F3F4EC]">
          <svg
            viewBox="-450 -260 900 520"
            className="h-full min-h-[460px] w-full"
            role="img"
            aria-label={`Biomedical knowledge graph for ${disease}`}
          >
            <defs>
              <pattern
                id="bl-graph-grid"
                width="24"
                height="24"
                patternUnits="userSpaceOnUse"
              >
                <circle cx="1" cy="1" r="1" fill="#034739" opacity=".12" />
              </pattern>
            </defs>

            <rect
              x="-450"
              y="-260"
              width="900"
              height="520"
              fill="url(#bl-graph-grid)"
            />

            {visibleLinks.map((link, index) => {
              const sourceId = typeof link.source === "string"
                ? link.source
                : link.source.id;

              const targetId = typeof link.target === "string"
                ? link.target
                : link.target.id;

              const source = getPosition(sourceId);
              const target = getPosition(targetId);

              if (
                !source ||
                !target ||
                source.x == null ||
                source.y == null ||
                target.x == null ||
                target.y == null
              ) return null;

              return (
                <line
                  key={`${sourceId}-${targetId}-${index}`}
                  x1={source.x}
                  y1={source.y}
                  x2={target.x}
                  y2={target.y}
                  stroke="#668176"
                  strokeWidth="1.2"
                  opacity=".4"
                />
              );
            })}

            {visibleNodes.map((node) => {
              const color = COLORS[node.type];
              const active = hovered === node.id;
              const isSelected = selected?.id === node.id ||
                (node.type === "drug" && selectedDrug === node.label);

              return (
                <g
                  key={node.id}
                  transform={`translate(${node.x ?? 0},${node.y ?? 0})`}
                  className="cursor-pointer"
                  onMouseEnter={() => setHovered(node.id)}
                  onMouseLeave={() => setHovered(null)}
                  onClick={() => selectNode(node)}
                  tabIndex={0}
                  role="button"
                  aria-label={`Inspect ${node.type}: ${node.label}`}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      selectNode(node);
                    }
                  }}
                >
                  {isSelected && (
                    <circle
                      r="21"
                      fill="none"
                      stroke="#034739"
                      strokeWidth="1.5"
                      strokeDasharray="4 4"
                    />
                  )}

                  <circle
                    r={node.type === "disease" ? 13 : 8}
                    fill={color}
                    stroke={node.type === "gene" ? "#034739" : "#FFFFFF"}
                    strokeWidth="2"
                    style={{
                      transform: active ? "scale(1.35)" : "scale(1)",
                      transformOrigin: "center",
                      transition: "transform .2s ease",
                    }}
                  />

                  {(active || node.type === "disease" || isSelected) && (
                    <text
                      y="-17"
                      textAnchor="middle"
                      fill="#183B32"
                      fontSize="10"
                      fontWeight="600"
                    >
                      {node.label}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>

          {nodes.length === 0 && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 p-6 text-center">
              <p className="text-lg font-semibold">No graph data available</p>
              <p className="max-w-sm text-sm text-[#668176]">
                The backend returned no entities for this query.
                Try another disease or check the database connection.
              </p>
            </div>
          )}
        </div>

        <aside className="border-t border-[#034739]/10 bg-white p-5 lg:border-l lg:border-t-0">
          <p className="font-mono text-[10px] tracking-widest text-[#668176]">
            ENTITY INSPECTOR
          </p>

          {selected ? (
            <div className="mt-5">
              <span
                className="inline-block rounded-full px-3 py-1 text-xs font-medium"
                style={{
                  background: `${COLORS[selected.type]}30`,
                  color: "#034739",
                }}
              >
                {selected.type.toUpperCase()}
              </span>

              <h4 className="mt-4 break-words text-xl font-semibold">
                {selected.label}
              </h4>

              <p className="mt-2 break-all text-xs text-[#668176]">
                ID: {selected.id}
              </p>

              <p className="mt-5 text-sm leading-relaxed text-[#668176]">
                Select connected entities in the graph to explore
                their relationships.
              </p>
            </div>
          ) : (
            <p className="mt-5 text-sm leading-relaxed text-[#668176]">
              Select a node to inspect its entity information and
              explore the available connections.
            </p>
          )}

          <div className="mt-8 space-y-3 border-t border-[#034739]/10 pt-5">
            {Object.entries(COLORS)
              .filter(([type]) => type !== "other")
              .map(([type, color]) => (
                <div key={type} className="flex items-center gap-2 text-xs">
                  <span
                    className="h-2.5 w-2.5 rounded-full"
                    style={{ background: color }}
                  />
                  <span className="capitalize text-[#668176]">{type}</span>
                </div>
              ))}
          </div>
        </aside>
      </div>
    </section>
  );
}
