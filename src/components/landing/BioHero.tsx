import { lazy, Suspense, useEffect, useRef } from "react";
import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import Lenis from "lenis";
import "./hero.css";

const HelixScene = lazy(() => import("./HelixScene"));
gsap.registerPlugin(ScrollTrigger);

function MoleculeOrbit() {
  return (
    <svg className="bl-molecule bl-molecule--orbit" viewBox="0 0 260 260" fill="none" aria-hidden="true">
      <g className="bl-molecule__orbit">
        <ellipse cx="130" cy="130" rx="102" ry="42" transform="rotate(-34 130 130)" />
        <ellipse cx="130" cy="130" rx="102" ry="42" transform="rotate(34 130 130)" />
        <ellipse cx="130" cy="130" rx="102" ry="42" transform="rotate(90 130 130)" />
      </g>
      <g className="bl-molecule__bonds">
        <path d="M130 130 67 78 46 145 130 130 190 65 211 148 130 130 177 205 94 215 130 130" />
      </g>
      <g className="bl-molecule__nodes">
        <circle cx="130" cy="130" r="9" />
        <circle cx="67" cy="78" r="6" />
        <circle cx="46" cy="145" r="5" />
        <circle cx="190" cy="65" r="7" />
        <circle cx="211" cy="148" r="5" />
        <circle cx="177" cy="205" r="6" />
        <circle cx="94" cy="215" r="4" />
      </g>
    </svg>
  );
}

function FloatingGlyphs() {
  return (
    <div className="bl-glyphs" aria-hidden="true">
      <span className="bl-glyph bl-glyph--a">+</span>
      <span className="bl-glyph bl-glyph--b">·</span>
      <span className="bl-glyph bl-glyph--c">✳</span>
      <span className="bl-glyph bl-glyph--d">○</span>
      <MoleculeOrbit />
    </div>
  );
}

export default function BioHero() {
  const journey = useRef<HTMLElement>(null);
  const progress = useRef({ value: 0 });

  useEffect(() => {
    const root = journey.current;
    if (!root) return;

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let lenis: Lenis | null = null;
    let update: (() => void) | null = null;
    let tick: ((time: number) => void) | null = null;

    const ctx = gsap.context(() => {
      const heroCopy = root.querySelector(".bl-copy--hero");
      const chapters = gsap.utils.toArray<HTMLElement>(".bl-chapter", root);
      const bar = root.querySelector<HTMLElement>(".bl-progress span");
      const revealItems = root.querySelectorAll<HTMLElement>("[data-bl-reveal]");

      if (reduced) {
        revealItems.forEach((item) => {
          item.style.opacity = "1";
          item.style.transform = "none";
        });
        return;
      }

      gsap.fromTo(
        revealItems,
        { y: 26, autoAlpha: 0 },
        {
          y: 0,
          autoAlpha: 1,
          duration: 1.05,
          stagger: 0.12,
          ease: "power3.out",
          delay: 0.12,
          clearProps: "transform,opacity,visibility",
        },
      );

      lenis = new Lenis({ smoothWheel: true, lerp: 0.085 });
      update = () => ScrollTrigger.update();
      tick = (time: number) => lenis?.raf(time * 1000);
      lenis.on("scroll", update);
      gsap.ticker.add(tick);
      gsap.ticker.lagSmoothing(0);

      const timeline = gsap.timeline({
        scrollTrigger: {
          trigger: root,
          start: "top top",
          end: "bottom bottom",
          scrub: 1,
        },
      });

      timeline.to(progress.current, { value: 1, ease: "none" }, 0);
      if (heroCopy) timeline.to(heroCopy, { autoAlpha: 0, y: -28, ease: "none" }, 0.13);
      chapters.forEach((chapter, index) => {
        const at = 0.2 + index * 0.245;
        timeline.fromTo(
          chapter,
          { autoAlpha: 0, y: 28 },
          { autoAlpha: 1, y: 0, duration: 0.13, ease: "none" },
          at,
        );
        timeline.to(chapter, { autoAlpha: 0, y: -18, duration: 0.1, ease: "none" }, at + 0.17);
      });
      if (bar) timeline.to(bar, { scaleX: 1, ease: "none" }, 0);
    }, root);

    return () => {
      ctx.revert();
      if (lenis && update) lenis.off("scroll", update);
      if (tick) gsap.ticker.remove(tick);
      lenis?.destroy();
    };
  }, []);

  return (
    <section ref={journey} className="bl-journey" id="home" aria-label="BioLens molecular journey">
      <div className="bl-journey__pin">
        <div className="bl-journey__art" aria-hidden="true">
          <Suspense fallback={<div className="bl-scene-fallback" />}>
            <HelixScene progress={progress} />
          </Suspense>
        </div>

        <FloatingGlyphs />

        <header className="bl-header">
          <a className="bl-logo" href="#home" aria-label="BioLens home">
            bio<span>lens</span><sup>✳</sup>
          </a>
          <span className="bl-index">
            INDEPENDENT RESEARCH PROJECT<br />
            BIOMEDICAL KNOWLEDGE GRAPH
          </span>
          <nav className="bl-nav" aria-label="Main navigation">
            <a className="bl-nav__link" href="#how-it-works">How it works</a>
            <a className="bl-menu" href="#disease-search">
              Open explorer <span aria-hidden="true">↗</span>
            </a>
          </nav>
        </header>

        <div className="bl-copy bl-copy--hero">
          <p className="bl-kicker" data-bl-reveal>
            <span className="bl-kicker__dot" /> 01 / THE CONNECTED BIOLOGY PROJECT
          </p>
          <h1 data-bl-reveal>
            See the<br />
            <em>connections.</em>
          </h1>
          <p className="bl-hero-note" data-bl-reveal>
            A new perspective on the relationships shaping biology.
          </p>
          <span className="bl-figure">
            FIG. 01 — MOLECULAR STUDY<br />
            PROCEDURAL ILLUSTRATION
          </span>
        </div>

        <div className="bl-chapter bl-chapter--one">
          <p className="bl-kicker"><span className="bl-kicker__dot" /> 02 / DISINTEGRATION</p>
          <h2>Nothing exists<br /><em>in isolation.</em></h2>
          <p>Biological structures are made of relationships at every scale.</p>
        </div>
        <div className="bl-chapter bl-chapter--two">
          <p className="bl-kicker"><span className="bl-kicker__dot" /> 03 / RECONNECTION</p>
          <h2>Biology is<br /><em>a network.</em></h2>
          <p>Follow the connections between molecular entities.</p>
        </div>
        <div className="bl-chapter bl-chapter--three">
          <p className="bl-kicker"><span className="bl-kicker__dot" /> 04 / DISCOVERY</p>
          <h2>Discover<br /><em>what connects.</em></h2>
          <p>Disease <i>→</i> gene <i>→</i> protein <i>→</i> pathway <i>→</i> drug.</p>
          <a className="bl-enter" href="#disease-search">Enter the explorer <span aria-hidden="true">↗</span></a>
        </div>

        <div className="bl-bottomline">
          <span>SCROLL TO EXPLORE <span aria-hidden="true">↓</span></span>
          <span>01 — 04</span>
        </div>
        <div className="bl-progress" aria-hidden="true"><span /></div>
        <div className="bl-foot">
          <a href="https://github.com/Harsheys27/BioLens" target="_blank" rel="noreferrer">SOURCE ↗</a>
          <p>Research and education only.<br />Not medical advice.</p>
        </div>
      </div>
    </section>
  );
}
