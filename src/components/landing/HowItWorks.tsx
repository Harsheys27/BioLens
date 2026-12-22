import { useEffect, useRef, useState } from "react";
import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import "./how-it-works.css";

gsap.registerPlugin(ScrollTrigger);

const STEPS = [
  {
    number: "01",
    name: "Disease",
    eyebrow: "START WITH A QUESTION",
    title: "Begin with a disease.",
    description:
      "Choose a disease to explore the biological entities and relationships represented in the BioLens knowledge graph.",
    node: "D",
    detail: "A starting point for exploration",
    color: "disease",
  },
  {
    number: "02",
    name: "Gene",
    eyebrow: "TRACE THE ASSOCIATION",
    title: "Find connected genes.",
    description:
      "Explore gene associations linked to the selected disease, then follow the relationships represented in the graph.",
    node: "G",
    detail: "Gene associations",
    color: "gene",
  },
  {
    number: "03",
    name: "Protein",
    eyebrow: "FOLLOW THE BIOLOGY",
    title: "Move from gene to protein.",
    description:
      "Explore proteins associated with genes and inspect how molecular entities connect across the knowledge graph.",
    node: "P",
    detail: "Protein relationships",
    color: "protein",
  },
  {
    number: "04",
    name: "Pathway",
    eyebrow: "SEE THE BIGGER PICTURE",
    title: "Discover connected pathways.",
    description:
      "Use pathway relationships to place individual molecular entities in a broader biological context.",
    node: "↗",
    detail: "Pathway connections",
    color: "pathway",
  },
  {
    number: "05",
    name: "Drug",
    eyebrow: "EXPLORE CANDIDATES",
    title: "Investigate connected drugs.",
    description:
      "Explore drug entities connected in the graph. Connections are research leads to investigate, not treatment recommendations.",
    node: "Rx",
    detail: "Drug entities in the graph",
    color: "drug",
  },
] as const;

function RelationshipGraphic({ active }: { active: number }) {
  return (
    <div className={`hiw-graphic hiw-graphic--${STEPS[active].color}`} aria-label="Illustrative five-stage relationship diagram">
      <div className="hiw-graphic__grid" />
      <svg className="hiw-graphic__links" viewBox="0 0 600 300" role="img" aria-label="Five connected conceptual nodes">
        <defs>
          <linearGradient id="hiw-line" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor="#BBFD6A" />
            <stop offset="1" stopColor="#034739" />
          </linearGradient>
        </defs>
        <path className="hiw-link hiw-link--base" d="M60 150 C145 150 145 72 240 72 S355 150 420 150 S510 230 550 150" />
        <path className="hiw-link hiw-link--active" pathLength="1" d="M60 150 C145 150 145 72 240 72 S355 150 420 150 S510 230 550 150" />
      </svg>
      {STEPS.map((step, index) => {
        const positions = ["node-a", "node-b", "node-c", "node-d", "node-e"];
        return (
          <div
            key={step.name}
            className={`hiw-node ${positions[index]} ${index === active ? "is-active" : ""} ${index < active ? "is-visited" : ""}`}
            aria-hidden="true"
          >
            <span className="hiw-node__halo" />
            <span className="hiw-node__core">{step.node}</span>
            <span className="hiw-node__label">{step.name}</span>
          </div>
        );
      })}
      <div className="hiw-graphic__caption">
        <span className="hiw-caption-dot" />
        CONCEPTUAL RELATIONSHIP MAP
      </div>
    </div>
  );
}

export default function HowItWorks() {
  const [active, setActive] = useState(0);
  const sectionRef = useRef<HTMLElement>(null);
  const copyRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const section = sectionRef.current;
    const copy = copyRef.current;
    if (!section || !copy) return;

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) return;

    const ctx = gsap.context(() => {
      gsap.fromTo(
        section.querySelectorAll("[data-hiw-reveal]"),
        { y: 28, autoAlpha: 0 },
        {
          y: 0,
          autoAlpha: 1,
          duration: 0.85,
          stagger: 0.12,
          ease: "power3.out",
          scrollTrigger: {
            trigger: section,
            start: "top 78%",
            once: true,
          },
        },
      );
    }, section);

    return () => ctx.revert();
  }, []);

  useEffect(() => {
    const copy = copyRef.current;
    if (!copy || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    gsap.fromTo(
      copy,
      { y: 10, autoAlpha: 0.55 },
      { y: 0, autoAlpha: 1, duration: 0.38, ease: "power2.out", overwrite: true },
    );
  }, [active]);

  const current = STEPS[active];

  return (
    <section ref={sectionRef} id="how-it-works" className="hiw-section" aria-labelledby="hiw-title">
      <div className="hiw-shell">
        <div className="hiw-heading" data-hiw-reveal>
          <p className="hiw-eyebrow"><span /> THE EXPLORATION METHOD</p>
          <div className="hiw-heading__row">
            <h2 id="hiw-title">One question.<br /><em>Connected biology.</em></h2>
            <p className="hiw-intro">
              Move through a connected view of biological knowledge — from a disease to the entities and pathways around it.
            </p>
          </div>
        </div>

        <div className="hiw-experience" data-hiw-reveal>
          <div className="hiw-step-list" role="tablist" aria-label="Explore the five stages">
            {STEPS.map((step, index) => (
              <button
                key={step.name}
                type="button"
                role="tab"
                id={`hiw-tab-${index}`}
                aria-selected={active === index}
                aria-controls="hiw-panel"
                className={`hiw-step ${active === index ? "is-active" : ""}`}
                onClick={() => setActive(index)}
              >
                <span className="hiw-step__number">{step.number}</span>
                <span className="hiw-step__name">{step.name}</span>
                <span className="hiw-step__arrow" aria-hidden="true">↗</span>
              </button>
            ))}
          </div>

          <div className="hiw-content">
            <RelationshipGraphic active={active} />
            <div className="hiw-copy" id="hiw-panel" role="tabpanel" aria-labelledby={`hiw-tab-${active}`}>
              <div ref={copyRef}>
                <p className="hiw-copy__eyebrow">{current.eyebrow}</p>
                <p className="hiw-copy__index">{current.number} <span>/ 05</span></p>
                <h3>{current.title}</h3>
                <p className="hiw-copy__description">{current.description}</p>
                <div className="hiw-detail">
                  <span className="hiw-detail__icon">✳</span>
                  <span>{current.detail}</span>
                </div>
              </div>
              <div className="hiw-controls">
                <button type="button" className="hiw-control hiw-control--quiet" onClick={() => setActive((active + 4) % 5)} aria-label="Previous stage">←</button>
                <span>{String(active + 1).padStart(2, "0")} <i>/ 05</i></span>
                <button type="button" className="hiw-control" onClick={() => setActive((active + 1) % 5)} aria-label="Next stage">→</button>
              </div>
            </div>
          </div>
        </div>

        <div className="hiw-bottom" data-hiw-reveal>
          <p>FROM ENTITY TO ENTITY, FOLLOW THE CONNECTIONS.</p>
          <a href="#disease-search">TRY THE EXPLORER <span aria-hidden="true">↗</span></a>
        </div>
        <p className="hiw-disclaimer">
          BioLens is a research and educational tool. Graph relationships are for exploration and are not medical advice or treatment recommendations.
        </p>
      </div>
    </section>
  );
}
