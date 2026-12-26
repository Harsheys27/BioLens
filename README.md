# BioLens

> Explore the connections behind human biology.

BioLens is an interactive biomedical knowledge graph and computational research platform connecting diseases, genes and drugs through source-backed evidence.

## Features

- Interactive D3.js knowledge graph
- Cinematic 3D molecular visualizations
- Biomedical research query engine
- Drug repurposing hypothesis exploration
- Drug-target similarity analysis
- Shared-target interaction exploration
- Evidence provenance and external references
- Responsive research interface

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, TanStack Start |
| Styling | Tailwind CSS |
| Visualization | Three.js, React Three Fiber, D3.js |
| Animation | GSAP, Lenis |
| Backend | Python, FastAPI |
| Database | Neo4j |
| Infrastructure | Docker Compose |
| Build | Vite |

## Knowledge Graph

Development database snapshot:

| Metric | Count |
|---|---:|
| Diseases | 897 |
| Genes | 278 |
| Drugs | 42 |
| Total relationships | 11,791 |
| Source-backed disease associations | 100 |
| Source-backed drug mechanisms | 28 |

Legacy relationships have not been independently validated.

## Evidence Sources

- [Open Targets](https://platform.opentargets.org/)
- [ChEMBL](https://www.ebi.ac.uk/chembl/)
- [UniProt](https://www.uniprot.org/)

## Architecture

React Interface → FastAPI → Neo4j Knowledge Graph

Open Targets and ChEMBL provide source-backed evidence through dedicated ingestion pipelines.

## Getting Started

Prerequisites: Node.js, npm, Docker and Docker Compose.

    git clone https://github.com/Harsheys27/BioLens.git
    cd BioLens
    npm install

Configure the required backend environment variables and Neo4j credentials.

    docker compose up -d --build neo4j backend
    npm run dev -- --port 3001

- Frontend: http://localhost:3001
- Backend: http://localhost:8000
- API documentation: http://localhost:8000/docs

Database initialization and evidence ingestion are separate operations.

## Validation

    npx tsc --noEmit
    npm run build
    curl http://localhost:8000/health

## Research Limitations

BioLens is a research prototype, not a clinical decision support system.

- Evidence coverage is limited.
- Cross-source identity validation is incomplete.
- Repurposing hypotheses do not establish clinical efficacy.
- Target similarity does not establish therapeutic equivalence.
- Clinical interaction safety is not assessed.
- Patient risk prediction is unavailable.
- GNN models remain untrained.
- Unsupported experimental endpoints are disabled.

Not intended for diagnosis, prescribing or treatment decisions.

## Author

**Harshit Chaturvedi**

Computer Science and Engineering

[GitHub](https://github.com/Harsheys27)
