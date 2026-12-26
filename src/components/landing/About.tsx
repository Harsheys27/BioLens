import { useEffect, useRef } from "react";
import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import "./about.css";

gsap.registerPlugin(ScrollTrigger);

const PRINCIPLES = [
  ["01", "Explore relationships", "Inspect how biological entities are connected in the knowledge graph."],
  ["02", "Follow the evidence", "Use graph relationships as starting points for research questions and further investigation."],
  ["03", "Stay curious", "Navigate diseases, genes, proteins, pathways and drugs without treating a graph connection as a clinical conclusion."],
];

export default function About() {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const ctx = gsap.context(() => {
      gsap.fromTo(el.querySelectorAll("[data-about-reveal]"), { y: 26, autoAlpha: 0 }, {
        y: 0, autoAlpha: 1, duration: .85, stagger: .12, ease: "power3.out",
        scrollTrigger: { trigger: el, start: "top 76%", once: true },
      });
    }, el);
    return () => ctx.revert();
  }, []);

  return <section ref={ref} id="about" className="bl-about" aria-labelledby="bl-about-title">
    <div className="bl-about__shell">
      <div className="bl-about__top" data-about-reveal>
        <p className="bl-about__eyebrow"><span /> ABOUT BIOLENS</p>
        <span className="bl-about__index">A RESEARCH EXPLORATION TOOL / 01—03</span>
      </div>
      <div className="bl-about__hero">
        <h2 id="bl-about-title" data-about-reveal>Biology is<br /><em>connected.</em></h2>
        <div className="bl-about__intro" data-about-reveal>
          <span className="bl-about__asterisk" aria-hidden="true">✳</span>
          <p>BioLens is a biomedical knowledge graph experience for exploring relationships between diseases, genes, proteins, pathways and drugs.</p>
        </div>
      </div>
      <div className="bl-about__rule" />
      <div className="bl-about__grid">
        <div className="bl-about__manifesto" data-about-reveal>
          <p className="bl-about__label">THE IDEA</p>
          <p className="bl-about__statement">Make complex biological connections easier to <span>navigate, inspect and question.</span></p>
          <a href="#disease-search" className="bl-about__link">START EXPLORING <span aria-hidden="true">↗</span></a>
        </div>
        <div className="bl-about__principles">
          {PRINCIPLES.map(([number, title, body]) => <article className="bl-about__principle" key={number} data-about-reveal>
            <span className="bl-about__number">{number}</span>
            <div><h3>{title}</h3><p>{body}</p></div>
            <span className="bl-about__plus" aria-hidden="true">+</span>
          </article>)}
        </div>
      </div>
      <div className="bl-about__disclaimer" data-about-reveal>
        <span className="bl-about__disclaimer-mark">!</span>
        <p>BioLens is intended for research and educational exploration only. Knowledge-graph relationships are not proof of causation, clinical validity or treatment efficacy. This project does not provide medical advice.</p>
      </div>
    </div>
  </section>;
}
