import "./footer.css";

export default function BioFooter() {
  return <footer className="bl-footer">
    <div className="bl-footer__shell">
      <div className="bl-footer__main">
        <div>
          <a className="bl-footer__brand" href="#home">bio<span>lens</span><sup>✳</sup></a>
          <p className="bl-footer__tagline">A closer look at connected biology.</p>
        </div>
        <nav className="bl-footer__nav" aria-label="Footer navigation">
          <a href="#home">BACK TO TOP <span aria-hidden="true">↑</span></a>
          <a href="#how-it-works">HOW IT WORKS <span aria-hidden="true">↗</span></a>
          <a href="#disease-search">OPEN EXPLORER <span aria-hidden="true">↗</span></a>
          <a href="https://github.com/Harsheys27/BioLens" target="_blank" rel="noreferrer">GITHUB <span aria-hidden="true">↗</span></a>
        </nav>
      </div>
      <div className="bl-footer__bottom">
        <span>© {new Date().getFullYear()} BIOLENS · OPEN-SOURCE RESEARCH PROJECT</span>
        <span>RESEARCH & EDUCATION ONLY · NOT MEDICAL ADVICE</span>
      </div>
    </div>
  </footer>;
}
