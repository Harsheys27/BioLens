
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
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

interface ViewTransform {
  x: number;
  y: number;
  k: number;
}

const COLORS: Record<NodeType, string> = {
  disease: "#034739",
  gene: "#BBFD6A",
  protein: "#8CCBBA",
  drug: "#D49A43",
  pathway: "#8C91A3",
  other: "#A6ADA6",
};

const INITIAL_VIEW: ViewTransform = { x: 0, y: 0, k: 1 };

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
    .filter(
      (edge: any) =>
        ids.has(String(edge.source)) &&
        ids.has(String(edge.target)),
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
  const graph = useMemo(() => makeGraph(apiData), [apiData]);

  const svgRef = useRef<SVGSVGElement>(null);
  const simulationRef = useRef<ReturnType<typeof forceSimulation<GraphNode>> | null>(null);
  const nodesRef = useRef<GraphNode[]>([]);
  const viewRef = useRef<ViewTransform>(INITIAL_VIEW);
  const panRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
  } | null>(null);
  const dragRef = useRef<{
    nodeId: string;
    pointerId: number;
  } | null>(null);

  const [nodes, setNodes] = useState<GraphNode[]>([]);
  const [hovered, setHovered] = useState<string | null>(null);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [filter, setFilter] = useState<NodeType | "all">("all");
  const [search, setSearch] = useState("");
  const [view, setView] = useState<ViewTransform>(INITIAL_VIEW);
  const [dragging, setDragging] = useState(false);

  const updateView = useCallback((next: ViewTransform) => {
    viewRef.current = next;
    setView(next);
  }, []);

  const getSvgPoint = useCallback((event: React.PointerEvent | React.WheelEvent) => {
    const svg = svgRef.current;
    if (!svg) return { x: 0, y: 0 };

    const point = svg.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;

    const matrix = svg.getScreenCTM();
    if (!matrix) return { x: 0, y: 0 };

    const result = point.matrixTransform(matrix.inverse());
    return { x: result.x, y: result.y };
  }, []);

  useEffect(() => {
    const simulationNodes = graph.nodes.map((node) => ({ ...node }));
    const simulationLinks = graph.links.map((link) => ({ ...link }));

    if (!simulationNodes.length) {
      nodesRef.current = [];
      setNodes([]);
      return;
    }

    const simulation = forceSimulation<GraphNode>(simulationNodes)
      .force(
        "link",
        forceLink<GraphNode, GraphLink>(simulationLinks)
          .id((node) => node.id)
          .distance(105)
          .strength(0.55),
      )
      .force("charge", forceManyBody().strength(-260))
      .force("center", forceCenter(0, 0))
      .force("collision", forceCollide<GraphNode>(27))
      .alphaDecay(0.035);

    simulationRef.current = simulation;
    nodesRef.current = simulationNodes;

    simulation.on("tick", () => {
      setNodes([...simulationNodes]);
    });

    return () => {
      simulation.stop();
      simulationRef.current = null;
    };
  }, [graph]);

  useEffect(() => {
    if (!selectedDrug) return;

    const match = graph.nodes.find(
      (node) => node.type === "drug" && node.label === selectedDrug,
    );

    if (match) setSelected(match);
  }, [selectedDrug, graph]);

  const visibleNodes = nodes.filter(
    (node) => filter === "all" || node.type === filter,
  );

  const visibleIds = new Set(visibleNodes.map((node) => node.id));

  const query = search.trim().toLowerCase();

  const matchingIds = new Set(
    visibleNodes
      .filter(
        (node) =>
          query.length > 0 &&
          (node.label.toLowerCase().includes(query) ||
            node.id.toLowerCase().includes(query)),
      )
      .map((node) => node.id),
  );

  const hasSearch = query.length > 0;
  const highlightedIds = new Set(matchingIds);

  const visibleLinks = graph.links.filter((link) => {
    const source = typeof link.source === "string"
      ? link.source
      : link.source.id;

    const target = typeof link.target === "string"
      ? link.target
      : link.target.id;

    return visibleIds.has(source) && visibleIds.has(target);
  });

  const connectedIds = new Set<string>();

  if (selected) {
    connectedIds.add(selected.id);

    visibleLinks.forEach((link) => {
      const source = typeof link.source === "string" ? link.source : link.source.id;
      const target = typeof link.target === "string" ? link.target : link.target.id;

      if (source === selected.id) connectedIds.add(target);
      if (target === selected.id) connectedIds.add(source);
    });
  }

  const getPosition = (id: string) =>
    nodes.find((node) => node.id === id);

  const selectNode = (node: GraphNode) => {
    setSelected(node);

    if (node.type === "drug") onSelectDrug(node.label);

    if (
      (node.type === "gene" || node.type === "protein") &&
      onSelectGene
    ) {
      onSelectGene(node.label);
    }
  };

  const startPan = (event: React.PointerEvent<SVGSVGElement>) => {
    if (event.button !== 0 || dragRef.current) return;

    const point = getSvgPoint(event);

    panRef.current = {
      pointerId: event.pointerId,
      startX: point.x,
      startY: point.y,
      originX: viewRef.current.x,
      originY: viewRef.current.y,
    };

    event.currentTarget.setPointerCapture(event.pointerId);
    setDragging(true);
  };

  const movePointer = (event: React.PointerEvent<SVGSVGElement>) => {
    const point = getSvgPoint(event);

    if (dragRef.current) {
      const node = nodesRef.current.find(
        (item) => item.id === dragRef.current?.nodeId,
      );

      if (node) {
        const transform = viewRef.current;
        node.fx = (point.x - transform.x) / transform.k;
        node.fy = (point.y - transform.y) / transform.k;
        simulationRef.current?.alpha(0.2).restart();
      }

      return;
    }

    if (panRef.current?.pointerId === event.pointerId) {
      const pan = panRef.current;

      updateView({
        ...viewRef.current,
        x: pan.originX + point.x - pan.startX,
        y: pan.originY + point.y - pan.startY,
      });
    }
  };

  const endPointer = (event: React.PointerEvent<SVGSVGElement>) => {
    if (dragRef.current?.pointerId === event.pointerId) {
      const node = nodesRef.current.find(
        (item) => item.id === dragRef.current?.nodeId,
      );

      if (node) {
        node.fx = null;
        node.fy = null;
        simulationRef.current?.alpha(0.12).restart();
      }

      dragRef.current = null;
    }

    if (panRef.current?.pointerId === event.pointerId) {
      panRef.current = null;
      setDragging(false);
    }
  };

  const startNodeDrag = (
    event: React.PointerEvent<SVGGElement>,
    node: GraphNode,
  ) => {
    if (event.button !== 0) return;

    event.stopPropagation();
    event.preventDefault();

    const point = getSvgPoint(event);
    const transform = viewRef.current;

    dragRef.current = {
      nodeId: node.id,
      pointerId: event.pointerId,
    };

    node.fx = (point.x - transform.x) / transform.k;
    node.fy = (point.y - transform.y) / transform.k;

    simulationRef.current?.alphaTarget(0.25).restart();
    setDragging(true);
  };

  const zoomGraph = (event: React.WheelEvent<SVGSVGElement>) => {
    event.preventDefault();

    const point = getSvgPoint(event);
    const current = viewRef.current;
    const factor = event.deltaY < 0 ? 1.12 : 1 / 1.12;
    const k = Math.min(3, Math.max(0.45, current.k * factor));

    const ratio = k / current.k;

    updateView({
      k,
      x: point.x - (point.x - current.x) * ratio,
      y: point.y - (point.y - current.y) * ratio,
    });
  };

  const resetView = () => {
    updateView(INITIAL_VIEW);
  };

  const focusSearchResult = () => {
    if (!matchingIds.size) return;

    const node = nodes.find((item) => matchingIds.has(item.id));
    if (!node || node.x == null || node.y == null) return;

    updateView({
      k: 1.5,
      x: -node.x * 1.5,
      y: -node.y * 1.5,
    });

    selectNode(node);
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
          <h3 className="mt-1 text-xl font-semibold">{disease}</h3>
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

      <div className="flex flex-wrap items-center gap-3 border-b border-[#034739]/10 bg-white px-5 py-3">
        <div className="flex min-w-[200px] flex-1 items-center gap-2 rounded-xl border border-[#034739]/15 bg-[#F8F8F2] px-3 py-2">
          <span className="text-[#668176]">⌕</span>
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") focusSearchResult();
              if (event.key === "Escape") setSearch("");
            }}
            placeholder="Find a gene, disease, drug..."
            aria-label="Search graph entities"
            className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-[#91A198]"
          />
          {search && (
            <button
              onClick={() => setSearch("")}
              aria-label="Clear search"
              className="text-xs text-[#668176] hover:text-[#034739]"
            >
              Clear
            </button>
          )}
        </div>

        <span className="text-xs text-[#668176]">
          {hasSearch
            ? `${matchingIds.size} matches`
            : "Scroll to zoom · Drag to move"}
        </span>

        <button
          onClick={focusSearchResult}
          disabled={!matchingIds.size}
          className="rounded-lg bg-[#034739] px-3 py-2 text-xs font-medium text-white transition hover:bg-[#05634F] disabled:cursor-not-allowed disabled:opacity-40"
        >
          Find
        </button>

        <button
          onClick={resetView}
          className="rounded-lg border border-[#034739]/15 px-3 py-2 text-xs text-[#48665A] transition hover:bg-[#F3F4EC]"
        >
          Reset view
        </button>
      </div>

      <div className="grid lg:grid-cols-[1fr_260px]">
        <div className="relative min-h-[460px] overflow-hidden bg-[#F3F4EC]">
          <svg
            ref={svgRef}
            viewBox="-450 -260 900 520"
            className={`h-full min-h-[460px] w-full touch-none ${
              dragging ? "cursor-grabbing" : "cursor-grab"
            }`}
            role="img"
            aria-label={`Biomedical knowledge graph for ${disease}`}
            onPointerDown={startPan}
            onPointerMove={movePointer}
            onPointerUp={endPointer}
            onPointerCancel={endPointer}
            onWheel={zoomGraph}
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
              x="-10000"
              y="-10000"
              width="20000"
              height="20000"
              fill="url(#bl-graph-grid)"
            />

            <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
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

                const connected = selected
                  ? connectedIds.has(sourceId) && connectedIds.has(targetId)
                  : false;

                const searchMatch = !hasSearch ||
                  matchingIds.has(sourceId) ||
                  matchingIds.has(targetId);

                return (
                  <line
                    key={`${sourceId}-${targetId}-${index}`}
                    x1={source.x}
                    y1={source.y}
                    x2={target.x}
                    y2={target.y}
                    stroke={connected ? "#034739" : "#668176"}
                    strokeWidth={connected ? 2.4 : 1.2}
                    opacity={searchMatch ? (connected ? 0.9 : 0.4) : 0.1}
                  />
                );
              })}

              {visibleNodes.map((node) => {
                const color = COLORS[node.type];
                const active = hovered === node.id;
                const isSelected = selected?.id === node.id ||
                  (node.type === "drug" && selectedDrug === node.label);
                const searchMatch = matchingIds.has(node.id);
                const connected = connectedIds.has(node.id);
                const dimmed = hasSearch && !searchMatch && !connected;

                return (
                  <g
                    key={node.id}
                    transform={`translate(${node.x ?? 0},${node.y ?? 0})`}
                    className="cursor-pointer"
                    style={{ opacity: dimmed ? 0.16 : 1 }}
                    onPointerDown={(event) => startNodeDrag(event, node)}
                    onPointerEnter={() => setHovered(node.id)}
                    onPointerLeave={() => setHovered(null)}
                    onClick={(event) => {
                      event.stopPropagation();
                      if (!dragRef.current) selectNode(node);
                    }}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        selectNode(node);
                      }
                    }}
                    tabIndex={0}
                    role="button"
                    aria-label={`Inspect ${node.type}: ${node.label}`}
                  >
                    {(isSelected || searchMatch) && (
                      <circle
                        r="21"
                        fill="none"
                        stroke={searchMatch ? "#D49A43" : "#034739"}
                        strokeWidth="1.5"
                        strokeDasharray="4 4"
                      />
                    )}

                    {connected && !isSelected && (
                      <circle
                        r="16"
                        fill="none"
                        stroke="#034739"
                        strokeWidth="1"
                        opacity=".45"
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

                    {(active || node.type === "disease" || isSelected || searchMatch) && (
                      <text
                        y="-17"
                        textAnchor="middle"
                        fill="#183B32"
                        fontSize="10"
                        fontWeight="600"
                        pointerEvents="none"
                      >
                        {node.label}
                      </text>
                    )}
                  </g>
                );
              })}
            </g>
          </svg>

          <div className="absolute bottom-4 left-4 rounded-lg border border-[#034739]/10 bg-white/90 px-3 py-2 text-[10px] text-[#668176] backdrop-blur">
            {Math.round(view.k * 100)}% zoom
          </div>

          {nodes.length === 0 && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 p-6 text-center">
              <p className="text-lg font-semibold">No graph data available</p>
              <p className="max-w-sm text-sm text-[#668176]">
                The backend returned no entities for this query.
                Try another disease or check the database connection.
              </p>
            </div>
          )}

          {hasSearch && matchingIds.size === 0 && nodes.length > 0 && (
            <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 rounded-xl border border-[#034739]/10 bg-white/95 px-5 py-3 text-sm text-[#668176] shadow-sm">
              No matching entities found.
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

              <div className="mt-5 border-t border-[#034739]/10 pt-4">
                <p className="font-mono text-[10px] tracking-widest text-[#668176]">
                  CONNECTED ENTITIES
                </p>
                <p className="mt-2 text-2xl font-semibold text-[#034739]">
                  {Math.max(0, connectedIds.size - 1)}
                </p>
              </div>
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
