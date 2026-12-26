from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from neo4j import GraphDatabase
from neo4j.exceptions import (
    AuthError,
    ClientError,
    DatabaseUnavailable,
    GqlError,
    Neo4jError,
    ServiceUnavailable,
)
from typing import Optional, List, Dict, Any
import logging
import math
import json
import httpx
import re
import asyncio
import time
from datetime import datetime, timezone
from pathlib import Path
import os

# ============================================================
# Configuration
# ============================================================
# The .env file lives next to this module. Loading it explicitly makes the
# backend behave identically when run inside Docker (Compose injects the same
# keys through env_file) and when run directly on the macOS host with uvicorn.
load_dotenv_path = Path(__file__).with_name(".env")
try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dependency is declared in requirements.txt
    load_dotenv = None

if load_dotenv is not None and load_dotenv_path.exists():
    load_dotenv(load_dotenv_path)

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("biolens.api")

NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD")
NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "biolens")

CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",")
    if origin.strip()
]

RUNNING_IN_CONTAINER = Path("/.dockerenv").exists()


def _resolve_neo4j_uri(raw_uri: str) -> str:
    """Return a URI that is reachable from the current runtime.

    ``host.docker.internal`` is a Docker Desktop alias that only resolves from
    inside a container. Running uvicorn directly on macOS must use loopback,
    otherwise the driver fails at DNS resolution time.
    """
    if not RUNNING_IN_CONTAINER and "host.docker.internal" in raw_uri:
        resolved = raw_uri.replace("host.docker.internal", "127.0.0.1")
        logger.info(
            "Running outside Docker: rewriting NEO4J_URI %s -> %s", raw_uri, resolved
        )
        return resolved
    return raw_uri


NEO4J_URI = _resolve_neo4j_uri(
    os.getenv("NEO4J_URI", "bolt://host.docker.internal:7687")
)

if not NEO4J_PASSWORD:
    raise RuntimeError(
        "NEO4J_PASSWORD is not set. Add it to biolens-backend/.env (see "
        ".env.example) or to the container environment. The API refuses to "
        "start without Neo4j credentials instead of failing every request later."
    )

# The driver itself only opens sockets lazily, so creating it does not prove
# that Neo4j is reachable. Readiness is verified in the lifespan probe below.
driver = GraphDatabase.driver(
    NEO4J_URI,
    auth=(NEO4J_USER, NEO4J_PASSWORD),
    max_connection_pool_size=int(os.getenv("NEO4J_MAX_POOL_SIZE", "50")),
    connection_acquisition_timeout=float(
        os.getenv("NEO4J_CONNECTION_ACQUISITION_TIMEOUT", "30")
    ),
    connection_timeout=float(os.getenv("NEO4J_CONNECTION_TIMEOUT", "5")),
    max_connection_lifetime=float(os.getenv("NEO4J_MAX_CONNECTION_LIFETIME", "3600")),
)

TRANSIENT_NEO4J_ERRORS = (ServiceUnavailable, DatabaseUnavailable)
# Server errors (Neo4jError) and client/driver errors such as
# ServiceUnavailable both derive from GqlError. Catching only Neo4jError would
# let a connection failure escape as an unhandled 500.
NEO4J_ERRORS = (GqlError,)


def graph_session(**kwargs):
    """Open a session against the configured BioLens database.

    Using one helper keeps the database name environment-driven instead of
    hardcoding ``biolens`` at every call site.
    """
    return driver.session(database=NEO4J_DATABASE, **kwargs)


def run_query(
    query: str,
    parameters: Optional[Dict[str, Any]] = None,
    *,
    retries: int = 2,
):
    """Run Cypher with bounded retries for transient Neo4j outages.

    Neo4j returns ``DatabaseUnavailable`` while a database is starting, being
    restored, or recovering. Retrying briefly turns those windows into a short
    delay instead of a hard 500 for the caller.
    """
    last_error: Optional[GqlError] = None
    for attempt in range(1, retries + 2):
        try:
            with graph_session() as session:
                return session.run(query, parameters or {}).data()
        except TRANSIENT_NEO4J_ERRORS as exc:
            last_error = exc
            logger.warning(
                "Neo4j transient failure for database '%s' (attempt %s/%s): %s",
                NEO4J_DATABASE,
                attempt,
                retries + 1,
                type(exc).__name__,
            )
            if attempt <= retries:
                time.sleep(1.0)
    if last_error is None:  # pragma: no cover - defensive
        raise ServiceUnavailable("Neo4j query failed without a recorded error")
    raise last_error


NEO4J_PROBE_TIMEOUT = float(os.getenv("NEO4J_PROBE_TIMEOUT", "8"))

# The Neo4j driver retries service-unavailable errors internally for tens of
# seconds, which would otherwise stall application startup and /health when the
# DBMS is down. Probes therefore run on a worker thread with a hard deadline.
_PROBE_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="neo4j-probe")


def _probe_neo4j_blocking() -> Dict[str, Any]:
    """Perform the real connectivity + database availability check."""
    started = time.perf_counter()
    probe: Dict[str, Any] = {
        "uri": NEO4J_URI,
        "database": NEO4J_DATABASE,
        "connected": False,
        "database_available": False,
        "database_status": "unknown",
        "server": None,
        "latency_ms": None,
        "error": None,
    }

    try:
        driver.verify_connectivity()
        probe["connected"] = True
        probe["server"] = driver.get_server_info().agent
    except NEO4J_ERRORS as exc:
        probe["error"] = f"{type(exc).__name__}: {exc}"
        probe["healthy"] = False
        probe["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
        return probe

    try:
        with driver.session(database="system") as session:
            rows = session.run(
                "SHOW DATABASES YIELD name, currentStatus RETURN name, currentStatus"
            ).data()
        statuses = {row["name"]: row["currentStatus"] for row in rows}
        probe["databases"] = statuses
        probe["database_status"] = statuses.get(NEO4J_DATABASE, "not_found")
    except NEO4J_ERRORS as exc:
        probe["error"] = f"{type(exc).__name__}: {exc}"

    try:
        with graph_session() as session:
            session.run("RETURN 1 AS ok").consume()
        probe["database_available"] = True
    except NEO4J_ERRORS as exc:
        probe["database_available"] = False
        probe["error"] = f"{type(exc).__name__}: {exc}"

    probe["healthy"] = probe["connected"] and probe["database_available"]
    probe["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return probe


def probe_neo4j(timeout: Optional[float] = None) -> Dict[str, Any]:
    """Run :func:`_probe_neo4j_blocking` with a hard time limit.

    A driver that cannot reach the server takes a long time to give up. The
    deadline keeps startup and ``GET /health`` responsive and reports the
    timeout instead of pretending Neo4j is healthy.
    """
    limit = NEO4J_PROBE_TIMEOUT if timeout is None else timeout
    future = _PROBE_EXECUTOR.submit(_probe_neo4j_blocking)
    try:
        return future.result(timeout=limit)
    except FuturesTimeoutError:
        logger.error(
            "Neo4j probe exceeded %ss (uri=%s database=%s). Reporting not ready.",
            limit,
            NEO4J_URI,
            NEO4J_DATABASE,
        )
        return {
            "uri": NEO4J_URI,
            "database": NEO4J_DATABASE,
            "connected": False,
            "database_available": False,
            "database_status": "unknown",
            "server": None,
            "latency_ms": round(limit * 1000, 1),
            "error": f"Connectivity check timed out after {limit:.0f}s. Neo4j may be unreachable at {NEO4J_URI}.",
            "healthy": False,
        }
    except NEO4J_ERRORS as exc:
        logger.error("Neo4j probe failed: %s: %s", type(exc).__name__, exc)
        return {
            "uri": NEO4J_URI,
            "database": NEO4J_DATABASE,
            "connected": False,
            "database_available": False,
            "database_status": "unknown",
            "server": None,
            "latency_ms": None,
            "error": f"{type(exc).__name__}: {exc}",
            "healthy": False,
        }


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "BioLens API starting | uri=%s database=%s user=%s container=%s",
        NEO4J_URI,
        NEO4J_DATABASE,
        NEO4J_USER,
        RUNNING_IN_CONTAINER,
    )
    probe = probe_neo4j()
    if probe["healthy"]:
        logger.info(
            "Neo4j ready | server=%s database=%s status=%s latency_ms=%s",
            probe["server"],
            NEO4J_DATABASE,
            probe["database_status"],
            probe["latency_ms"],
        )
    else:
        logger.error(
            "Neo4j NOT ready at startup | uri=%s database=%s status=%s error=%s. "
            "Endpoints that touch the graph will return 503 until it recovers; "
            "see GET /health.",
            NEO4J_URI,
            NEO4J_DATABASE,
            probe["database_status"],
            probe["error"],
        )
    try:
        yield
    finally:
        _PROBE_EXECUTOR.shutdown(wait=False)
        driver.close()
        logger.info("Neo4j driver closed")


app = FastAPI(
    title="BioLens Biomedical Intelligence API",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.exception_handler(GqlError)
def neo4j_exception_handler(request: Request, exc: GqlError):
    """Translate Neo4j failures into honest HTTP responses.

    A database outage is a 503, not a generic 500 with a stack trace, and the
    response never includes credentials or the connection password.
    """
    if isinstance(exc, AuthError):
        status_code, error_code = 503, "neo4j_authentication_failed"
        detail = "Neo4j rejected the configured credentials. Check NEO4J_USER and NEO4J_PASSWORD."
    elif isinstance(exc, ServiceUnavailable):
        status_code, error_code = 503, "neo4j_unreachable"
        detail = f"Neo4j is not reachable at {NEO4J_URI}. Verify the DBMS is running and Bolt is listening."
    elif isinstance(exc, DatabaseUnavailable):
        status_code, error_code = 503, "database_unavailable"
        detail = (
            f"The database '{NEO4J_DATABASE}' is not currently available to serve requests. "
            "It may be starting, stopped, or recovering. Check its status in Neo4j Desktop."
        )
    elif isinstance(exc, ClientError) and str(
        getattr(exc, "neo4j_code", "") or getattr(exc, "code", "")
    ).startswith("Neo.ClientError.Database"):
        error_code = "database_unavailable"
        status_code = 503
        detail = (
            f"Neo4j has no usable database named '{NEO4J_DATABASE}'. "
            "Check the NEO4J_DATABASE setting against the databases registered on the DBMS."
        )
    else:

        status_code, error_code = 500, "neo4j_query_error"
        detail = "Neo4j rejected the query. Inspect the backend logs for details."

    logger.error(
        "Neo4j %s on %s %s | uri=%s database=%s | %s",
        error_code,
        request.method,
        request.url.path,
        NEO4J_URI,
        NEO4J_DATABASE,
        exc,
    )
    return JSONResponse(
        status_code=status_code,
        content={
            "detail": detail,
            "error": error_code,
            "database": NEO4J_DATABASE,
            "path": request.url.path,
        },
    )

# ============================================================
# Pydantic models
# ============================================================

class PatientProfile(BaseModel):
    age: int
    sex: str
    weight: Optional[float] = None
    conditions: List[str] = []
    family_history: List[str] = []
    genes: List[str] = []
    current_medications: List[str] = []

class DrugInteractionRequest(BaseModel):
    drugs: List[str]

class ResearchQuery(BaseModel):
    question: str

class DrugSimilarityQuery(BaseModel):
    drug_name: str
    limit: int = 10

class ReportRequest(BaseModel):
    disease_name: Optional[str] = None
    drug_name: Optional[str] = None
    gene_name: Optional[str] = None
    include_structures: bool = True
    include_interactions: bool = True
    include_repurposing: bool = True

class LinkPredictionRequest(BaseModel):
    source_type: str
    source_id: str
    target_type: str

# ============================================================
# Baseline endpoints (preserved from original)
# ============================================================

@app.get("/")
def root():
    return {"message": "BioLens Backend Running", "version": "2.0.0", "features": 12}

@app.get("/health")
def health():
    """Liveness + readiness for the backend and the Neo4j database.

    Returns 200 only when Neo4j accepts a query against the configured
    database. A reachable Bolt endpoint with an offline database is reported as
    503 so orchestrators and the frontend do not mistake a broken graph for a
    healthy service.
    """
    probe = probe_neo4j()
    healthy = bool(probe.get("healthy"))
    body = {
        "status": "ok" if healthy else "degraded",
        "service": "biolens-backend",
        "backend": "running",
        "neo4j": {
            "uri": probe["uri"],
            "connected": probe["connected"],
            "database": probe["database"],
            "database_status": probe["database_status"],
            "database_available": probe["database_available"],
            "server": probe["server"],
            "latency_ms": probe["latency_ms"],
            "error": probe["error"],
        },
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    return JSONResponse(status_code=200 if healthy else 503, content=body)

@app.get("/stats")
def get_stats():
    diseases = run_query("MATCH (n:Disease) RETURN count(n) AS c")[0]["c"]
    genes = run_query("MATCH (g:Gene) RETURN count(g) AS c")[0]["c"]
    drugs = run_query("MATCH (dr:Drug) RETURN count(dr) AS c")[0]["c"]
    relationships = run_query("MATCH ()-[r]->() RETURN count(r) AS c")[0]["c"]

    return {
        "diseases": diseases,
        "genes": genes,
        "drugs": drugs,
        "relationships": relationships
    }

@app.get("/test")
def test_neo4j():
    probe = probe_neo4j()
    if not probe["healthy"]:
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "database": NEO4J_DATABASE,
                "database_status": probe["database_status"],
                "error": "database_unavailable"
                if probe["connected"]
                else "neo4j_unreachable",
                "detail": probe["error"],
            },
        )
    rows = run_query("MATCH (n) RETURN count(n) AS total")
    return {
        "status": "connected",
        "database": NEO4J_DATABASE,
        "database_status": probe["database_status"],
        "nodes": rows[0]["total"] if rows else 0,
        "server": probe["server"],
        "latency_ms": probe["latency_ms"],
    }

@app.get("/disease/{name}")
def get_disease(name: str):
    query = """
    MATCH (d:Disease {name:$name})
    OPTIONAL MATCH (d)-[:ASSOCIATED_WITH|VERIFIED_ASSOCIATED_WITH]->(g:Gene)
    OPTIONAL MATCH (g)-[:TARGETED_BY|VERIFIED_TARGETED_BY]->(dr:Drug)
    RETURN d,g,dr
    """
    genes = set()
    drugs = set()
    nodes = []
    edges = []
    node_ids = set()

    with driver.session(database=NEO4J_DATABASE) as session:
        result = session.run(query, name=name)
        for record in result:
            disease_node = record["d"]
            gene_node = record["g"]
            drug_node = record["dr"]
            disease = disease_node["name"]

            if disease not in node_ids:
                nodes.append({"id": disease, "type": "Disease"})
                node_ids.add(disease)

            if gene_node:
                gene = gene_node["name"]
                genes.add(gene)
                if gene not in node_ids:
                    nodes.append({"id": gene, "type": "Gene"})
                    node_ids.add(gene)
                edges.append({"source": disease, "target": gene, "type": "ASSOCIATED_WITH"})

            if drug_node:
                drug = drug_node["name"]
                drugs.add(drug)
                if drug not in node_ids:
                    nodes.append({"id": drug, "type": "Drug"})
                    node_ids.add(drug)
                if gene_node:
                    edges.append({"source": gene, "target": drug, "type": "TARGETED_BY"})

    return {
        "disease": name,
        "genes": list(genes),
        "drugs": list(drugs),
        "nodes": nodes,
        "edges": edges
    }

@app.get("/drug/{drug_name}")
def get_drug(drug_name: str):
    query = """
    MATCH (dr:Drug {name:$drug_name})
    OPTIONAL MATCH (g:Gene)-[:TARGETED_BY|VERIFIED_TARGETED_BY]->(dr)
    OPTIONAL MATCH (d:Disease)-[:ASSOCIATED_WITH|VERIFIED_ASSOCIATED_WITH]->(g)
    RETURN
    dr.name as drug,
    dr.mechanism as mechanism,
    dr.confidence_score as confidence,
    dr.phase as phase,
    dr.evidence_level as evidence_level,
    collect(DISTINCT g.name) as genes,
    collect(DISTINCT d.name) as diseases,
    count(DISTINCT g) as gene_count,
    count(DISTINCT d) as disease_count
    """
    with driver.session(database=NEO4J_DATABASE) as session:
        result = session.run(query, drug_name=drug_name)
        record = result.single()
        if record is None:
            return {"error": "Drug not found"}
        return {
            "drug": record.get("drug"),
            "genes": record.get("genes", []),
            "diseases": record.get("diseases", []),
            "gene_count": record.get("gene_count"),
            "disease_count": record.get("disease_count"),
            "mechanism": record.get("mechanism"),
            "confidence": record.get("confidence"),
            "phase": record.get("phase"),
            "evidence_level": record.get("evidence_level"),
        }

@app.get("/alphafold/{gene_name}")
def get_alphafold(gene_name: str):
    """
    Returns AlphaFold structure URL and metadata for a given gene.
    Supports: ACE, APOE, APP, PSEN1 and all genes with UniProt IDs in Neo4j.
    """
    query = """
    MATCH (g:Gene {name:$gene_name})
    RETURN g.name AS gene,
           g.uniprot_id AS uniprot_id,
           g.sequence AS sequence
    """
    with driver.session(database=NEO4J_DATABASE) as session:
        result = session.run(query, gene_name=gene_name)
        record = result.single()

    uniprot_id = None
    sequence = None
    if record:
        uniprot_id = record.get("uniprot_id")
        sequence = record.get("sequence")

    if uniprot_id:
        pdb_url = f"https://alphafold.ebi.ac.uk/entry/{uniprot_id}"
        structure_url = f"https://alphafold.ebi.ac.uk/files/AF-{uniprot_id}-F1-model_v4.cif"
        molstar_url = f"https://alphafold.ebi.ac.uk/entry/{uniprot_id}"
    else:
        pdb_url = f"https://alphafold.ebi.ac.uk/search?q={gene_name}"
        structure_url = None
        molstar_url = None

    # Known hardcoded fallbacks for critical genes
    ALPHAFOLD_HARDCODED = {
        "ACE": {"uniprot_id": "P12821", "pdb_url": "https://alphafold.ebi.ac.uk/entry/P12821"},
        "APOE": {"uniprot_id": "P02649", "pdb_url": "https://alphafold.ebi.ac.uk/entry/P02649"},
        "APP": {"uniprot_id": "P05067", "pdb_url": "https://alphafold.ebi.ac.uk/entry/P05067"},
        "PSEN1": {"uniprot_id": "P49768", "pdb_url": "https://alphafold.ebi.ac.uk/entry/P49768"},
    }

    gene_upper = gene_name.upper()
    if not uniprot_id and gene_upper in ALPHAFOLD_HARDCODED:
        hc = ALPHAFOLD_HARDCODED[gene_upper]
        uniprot_id = hc["uniprot_id"]
        pdb_url = hc["pdb_url"]
        structure_url = f"https://alphafold.ebi.ac.uk/files/AF-{uniprot_id}-F1-model_v4.cif"
        molstar_url = pdb_url

    return {
        "gene": gene_name,
        "uniprot_id": uniprot_id,
        "alphafold_page": pdb_url,
        "structure_url": structure_url,
        "molstar_url": molstar_url,
        "plddt_available": uniprot_id is not None,
    }

# ============================================================
# FEATURE 8: DNA Sequence Search (enhanced)
# ============================================================

@app.get("/sequence_search")
def sequence_search(q: str = ""):
    """
    DNA Sequence Search — similarity algorithm with BLAST-like scoring.
    Accepts a DNA sequence or gene fragment, compares against gene names in Neo4j.
    Returns closest matching genes plus associated diseases, drugs, and multiomics data.
    """
    if not q or len(q.strip()) < 3:
        return {"error": "Query too short. Provide at least 3 characters."}

    query_str = q.strip().upper()

    with driver.session(database=NEO4J_DATABASE) as session:
        genes_result = session.run("MATCH (g:Gene) RETURN g.name AS name")
        gene_names = [record["name"] for record in genes_result]

    scored = []
    for gene in gene_names:
        gene_upper = gene.upper()

        # Jaccard-like character set similarity
        q_set = set(query_str)
        g_set = set(gene_upper)
        intersection = len(q_set & g_set)
        union = len(q_set | g_set)
        jaccard = intersection / union if union > 0 else 0

        # Substring bonus
        substring_bonus = 0.0
        if query_str in gene_upper or gene_upper in query_str:
            substring_bonus = 0.4
        else:
            longest = 0
            for i in range(len(query_str)):
                for j in range(i + 1, len(query_str) + 1):
                    sub = query_str[i:j]
                    if sub in gene_upper:
                        longest = max(longest, len(sub))
            substring_bonus = (longest / max(len(query_str), len(gene_upper))) * 0.3

        # Prefix matching bonus
        common_prefix = 0
        for a, b in zip(query_str, gene_upper):
            if a == b:
                common_prefix += 1
            else:
                break
        prefix_bonus = (common_prefix / max(len(query_str), len(gene_upper))) * 0.2

        score = jaccard * 0.5 + substring_bonus + prefix_bonus
        scored.append((gene, score))

    scored.sort(key=lambda x: x[1], reverse=True)

    if not scored or scored[0][1] < 0.1:
        return {"query": q, "results": [], "message": "No close gene match found."}

    top_matches = scored[:5]

    results = []
    with driver.session(database=NEO4J_DATABASE) as session:
        for gene_name, sim_score in top_matches:
            gene_query = """
            MATCH (g:Gene {name:$gene_name})
            OPTIONAL MATCH (g)<-[:VERIFIED_ASSOCIATED_WITH]-(d:Disease)
            OPTIONAL MATCH (g)-[:VERIFIED_TARGETED_BY]->(dr:Drug)
            OPTIONAL MATCH (g)-[:EXPRESSED_AS]->(t:Transcript)
            OPTIONAL MATCH (g)-[:TRANSLATES_TO]->(p:Protein)
            OPTIONAL MATCH (g)-[:MUTATION_OF]-(m:Mutation)
            RETURN
            g.name AS gene,
            collect(DISTINCT d.name) AS diseases,
            collect(DISTINCT dr.name) AS drugs,
            collect(DISTINCT t.name) AS transcripts,
            collect(DISTINCT p.name) AS proteins,
            collect(DISTINCT m.name) AS mutations
            """
            record = session.run(gene_query, gene_name=gene_name).single()
            if record:
                results.append({
                    "gene": record["gene"],
                    "similarity_score": round(sim_score, 4),
                    "diseases": record["diseases"] or [],
                    "drugs": record["drugs"] or [],
                    "transcripts": record["transcripts"] or [],
                    "proteins": record["proteins"] or [],
                    "mutations": record["mutations"] or [],
                })

    return {
        "query": q,
        "results": results,
        "algorithm": "jaccard + substring + prefix similarity (BLAST-ready architecture)",
    }

@app.get("/debug")
def debug():
    with driver.session(database=NEO4J_DATABASE) as session:
        d = session.run("MATCH (d:Disease) RETURN count(d) as c").single()["c"]
        g = session.run("MATCH (g:Gene) RETURN count(g) as c").single()["c"]
        dr = session.run("MATCH (dr:Drug) RETURN count(dr) as c").single()["c"]
        return {"diseases": d, "genes": g, "drugs": dr}

@app.get("/repurpose/{disease_name}")
def repurpose_drug(disease_name: str):
    rows = run_query("""
        MATCH (d:Disease)-[a:VERIFIED_ASSOCIATED_WITH]->(g:Gene)
              -[m:VERIFIED_TARGETED_BY]->(dr:Drug)
        WHERE toLower(d.name) = toLower($name)
          AND a.source = 'Open Targets'
          AND m.source = 'ChEMBL'
        RETURN dr.name AS drug,
               collect(DISTINCT g.name) AS genes,
               collect(DISTINCT m.mechanism) AS mechanisms,
               collect(DISTINCT {
                   gene: g.name,
                   association_score: a.association_score,
                   ensembl_id: a.ensembl_id,
                   uniprot_accession: m.uniprot_accession,
                   chembl_id: m.molecule_chembl_id,
                   action_type: m.action_type,
                   mechanism_id: m.mechanism_id,
                   references_json: m.references_json
               }) AS evidence
        ORDER BY size(genes) DESC, drug
        LIMIT 20
    """, {"name": disease_name})

    candidates = [{
        "drug": r["drug"],
        "genes": r["genes"],
        "mechanism": "; ".join(r["mechanisms"]),
        "phase": "Not assessed",
        "evidence_level": "Source-backed",
        "drug_metadata_confidence": None,
        "target_evidence": r["evidence"],
        "graph_link_count": len(r["genes"]),
        "graph_evidence_count": len(r["evidence"]),
        "score_type": "source_backed_graph_path_count",
        "clinical_validation": "Not established"
    } for r in rows]

    return {
        "disease": disease_name,
        "candidates": candidates,
        "evidence_status": "limited_coverage",
        "scoring_disclaimer":
            "Research associations only. Not clinical efficacy, "
            "treatment recommendations or calibrated confidence."
    }

# ============================================================
# FEATURE 5: DRUG INTERACTION ENGINE
# ============================================================

# Known drug interaction knowledge base
DRUG_INTERACTION_DB = {
    ("Lisinopril", "Metformin"): {
        "severity": "low",
        "mechanism": "Lisinopril (ACE inhibitor) and Metformin (biguanide) have a low interaction risk. Lisinopril may slightly enhance the glucose-lowering effect of metformin.",
        "recommendation": "Safe to co-administer. Monitor blood glucose and blood pressure.",
        "evidence": "Multiple clinical trials show no significant adverse interaction."
    },
    ("Lisinopril", "Atorvastatin"): {
        "severity": "low",
        "mechanism": "No clinically significant interaction. Both are commonly prescribed together for cardiovascular risk management.",
        "recommendation": "Safe combination. Standard monitoring.",
        "evidence": "Co-prescribed in major cardiovascular guidelines (ACC/AHA)."
    },
    ("Metformin", "Atorvastatin"): {
        "severity": "low",
        "mechanism": "Metformin and atorvastatin target different metabolic pathways (AMPK vs HMG-CoA reductase). No significant interaction risk.",
        "recommendation": "Safe to co-administer. Routine monitoring.",
        "evidence": "Widely co-prescribed in diabetic dyslipidemia management."
    },
    ("Warfarin", "Aspirin"): {
        "severity": "high",
        "mechanism": "Both increase bleeding risk via different mechanisms. Warfarin inhibits vitamin K-dependent clotting factors; aspirin inhibits platelet aggregation.",
        "recommendation": "AVOID unless specifically indicated. If co-prescribed, monitor INR and watch for bleeding signs.",
        "evidence": "Meta-analyses show significantly increased bleeding risk (HR 1.5-2.0)."
    },
    ("Simvastatin", "Warfarin"): {
        "severity": "moderate",
        "mechanism": "Simvastatin may potentiate warfarin's anticoagulant effect by inhibiting CYP3A4 metabolism.",
        "recommendation": "Monitor INR closely when starting or adjusting simvastatin dose.",
        "evidence": "Case reports and PK studies support interaction."
    },
    ("ACE Inhibitor", "NSAID"): {
        "severity": "moderate",
        "mechanism": "NSAIDs may reduce the antihypertensive effect of ACE inhibitors and increase risk of renal impairment.",
        "recommendation": "Monitor blood pressure and renal function. Consider alternative analgesics.",
        "evidence": "Well-documented pharmacological antagonism."
    },
}

@app.post("/drug_interactions")
def analyze_drug_interactions(request: DrugInteractionRequest):
    from itertools import combinations

    drugs = list(dict.fromkeys(
        d.strip() for d in request.drugs if d.strip()
    ))

    interactions = []

    for d1, d2 in combinations(drugs, 2):
        rows = run_query("""
            MATCH (a:Drug)<-[:VERIFIED_TARGETED_BY]-(g:Gene)
                  -[:VERIFIED_TARGETED_BY]->(b:Drug)
            WHERE toLower(a.name) = toLower($a)
              AND toLower(b.name) = toLower($b)
            RETURN collect(DISTINCT g.name) AS genes
        """, {"a": d1, "b": d2})

        shared = rows[0]["genes"] if rows else []

        interactions.append({
            "drug_1": d1,
            "drug_2": d2,
            "severity": "unknown",
            "mechanism": "Shared-target analysis only",
            "recommendation":
                "Clinical interaction status not assessed. "
                "Consult a pharmacist.",
            "evidence": "Limited ChEMBL target coverage",
            "shared_targets": shared,
            "shared_diseases": []
        })

    return {
        "drugs": drugs,
        "interactions": interactions,
        "warnings": interactions,
        "safe_combinations": [],
        "total_interactions": len(interactions),
        "clinical_assessment_available": False
    }

def _check_neo4j_drug_pair(d1: str, d2: str):
    """Find shared genes and diseases between two drugs via Neo4j."""
    query = """
    MATCH (dr1:Drug {name: $d1})-[:VERIFIED_TARGETED_BY]-(g:Gene)-[:VERIFIED_TARGETED_BY]-(dr2:Drug {name: $d2})
    OPTIONAL MATCH (g)-[:VERIFIED_ASSOCIATED_WITH]-(dis:Disease)
    RETURN collect(DISTINCT g.name) as shared_genes, collect(DISTINCT dis.name) as shared_diseases
    """
    try:
        with driver.session(database=NEO4J_DATABASE) as session:
            result = session.run(query, d1=d1, d2=d2)
            record = result.single()
            if record:
                return {
                    "shared_genes": record.get("shared_genes", []) or [],
                    "shared_diseases": record.get("shared_diseases", []) or [],
                }
    except NEO4J_ERRORS as exc:
        logger.warning("Neo4j lookup failed: %s: %s", type(exc).__name__, exc)
    return {"shared_genes": [], "shared_diseases": []}

def _infer_mechanism_from_graph(d1: str, d2: str):
    """Infer potential mechanism from graph connectivity."""
    query = """
    MATCH (dr1:Drug {name: $d1})-[:VERIFIED_TARGETED_BY]-(g:Gene)-[:VERIFIED_TARGETED_BY]-(dr2:Drug {name: $d2})
    RETURN g.name as gene LIMIT 3
    """
    try:
        with driver.session(database=NEO4J_DATABASE) as session:
            result = session.run(query, d1=d1, d2=d2)
            genes = [record["gene"] for record in result]
            if genes:
                return f"Both drugs target shared gene(s): {', '.join(genes)}. Potential pharmacodynamic interaction possible."
    except NEO4J_ERRORS as exc:
        logger.warning("Neo4j lookup failed: %s: %s", type(exc).__name__, exc)
    return "No shared targets found in knowledge graph. Pharmacokinetic interaction cannot be ruled out."

# ============================================================
# FEATURE 4: PATIENT DIGITAL TWIN
# ============================================================

@app.post("/patient/twin")
def patient_digital_twin(profile: PatientProfile):
    return {
        "profile": profile.model_dump(),
        "risk_profile": {
            "overall_risk": {
                "score": None,
                "level": "unavailable"
            },
            "factors": [],
            "explanation":
                "No clinically validated patient risk model is available."
        },
        "disease_probabilities": [],
        "drug_interactions": analyze_drug_interactions(
            DrugInteractionRequest(
                drugs=profile.current_medications
            )
        ),
        "treatment_recommendations": [],
        "biological_explanation_chain": [],
        "digital_twin_id": "RESEARCH-ONLY",
        "status": "research_preview"
    }

def _compute_risk_factors(age: int, sex: str, conditions: List[str], family: List[str], genes: List[str]):
    factors = []
    risk_score = 0.0

    # Age-based risk
    if age > 60:
        factors.append({"factor": "Age > 60", "impact": "elevated", "detail": "Increased risk for neurodegenerative and cardiovascular diseases."})
        risk_score += 0.25
    elif age > 45:
        factors.append({"factor": "Age 45-60", "impact": "moderate", "detail": "Middle-age risk window for metabolic and oncologic conditions."})
        risk_score += 0.15

    # Family history
    if family:
        factors.append({"factor": f"Family history: {', '.join(family)}", "impact": "elevated", "detail": "Genetic and environmental familial risk factors."})
        risk_score += len(family) * 0.1

    # Genetic risk
    if genes:
        for g in genes:
            gene_risk = _lookup_gene_risk(g)
            if gene_risk:
                factors.append({"factor": f"Gene variant: {g}", "impact": gene_risk.get("impact", "unknown"), "detail": gene_risk.get("detail", "")})
                risk_score += gene_risk.get("score", 0.1)

    # Condition burden
    if conditions:
        risk_score += len(conditions) * 0.08
        factors.append({"factor": f"Existing conditions ({len(conditions)})", "impact": "elevated" if len(conditions) > 2 else "moderate", "detail": f"Polypharmacy and multi-morbidity burden."})

    risk_score = min(risk_score, 1.0)
    level = "high" if risk_score > 0.6 else ("moderate" if risk_score > 0.3 else "low")

    return {
        "overall": {"score": round(risk_score, 2), "level": level},
        "factors": factors,
        "explanation": f"Overall risk level: {level.upper()} ({risk_score:.2f}). Based on age, genetic profile, family history, and existing conditions."
    }

def _lookup_gene_risk(gene: str):
    """Look up gene-associated risks from Neo4j."""
    query = """
    MATCH (g:Gene {name: $gene})
    OPTIONAL MATCH (g)-[:MUTATION_OF]-(m:Mutation)
    OPTIONAL MATCH (g)<-[:VERIFIED_ASSOCIATED_WITH]-(d:Disease)
    RETURN g.name as gene, collect(DISTINCT d.name) as diseases, collect(DISTINCT m.name) as mutations
    """
    try:
        with driver.session(database=NEO4J_DATABASE) as session:
            result = session.run(query, gene=gene)
            record = result.single()
            if record and (record.get("diseases") or record.get("mutations")):
                diseases = record.get("diseases", []) or []
                mutations = record.get("mutations", []) or []
                return {
                    "impact": "elevated" if len(diseases) > 1 else "moderate",
                    "detail": f"Associated with: {', '.join(diseases[:3])}" + (f". Known mutations: {', '.join(mutations[:2])}" if mutations else ""),
                    "score": min(0.3, len(diseases) * 0.08 + len(mutations) * 0.1)
                }
    except NEO4J_ERRORS as exc:
        logger.warning("Neo4j lookup failed: %s: %s", type(exc).__name__, exc)

    # Hardcoded fallbacks for known high-risk genes
    KNOWN_RISKS = {
        "APOE4": {"impact": "high", "detail": "Major genetic risk factor for Alzheimer's disease (OR 3-15x). Also linked to cardiovascular disease.", "score": 0.35},
        "APOE": {"impact": "elevated", "detail": "Lipoprotein metabolism gene. E4 allele strongly linked to Alzheimer's and CVD.", "score": 0.25},
        "APP": {"impact": "high", "detail": "Amyloid precursor protein. Mutations cause early-onset familial Alzheimer's.", "score": 0.30},
        "PSEN1": {"impact": "high", "detail": "Presenilin-1. Mutations are the most common cause of early-onset familial Alzheimer's.", "score": 0.30},
        "BRCA1": {"impact": "high", "detail": "DNA repair gene. Mutations confer high risk for breast and ovarian cancer.", "score": 0.35},
        "BRCA2": {"impact": "high", "detail": "DNA repair gene. Mutations linked to breast, ovarian, prostate, and pancreatic cancer.", "score": 0.32},
    }
    if gene.upper() in KNOWN_RISKS:
        return KNOWN_RISKS[gene.upper()]
    return None

def _compute_disease_probabilities(conditions: List[str], family: List[str], genes: List[str]):
    """Compute disease probability scores based on graph traversal."""
    probabilities = []

    # Query Neo4j for diseases linked to patient's genes
    if genes:
        query = """
        MATCH (g:Gene)-[:VERIFIED_ASSOCIATED_WITH]-(d:Disease)
        WHERE g.name IN $genes
        RETURN d.name as disease, count(g) as gene_hits
        ORDER BY gene_hits DESC
        LIMIT 10
        """
        try:
            with driver.session(database=NEO4J_DATABASE) as session:
                result = session.run(query, genes=genes)
                for record in result:
                    gene_count = record["gene_hits"]
                    prob = min(0.95, 0.2 + gene_count * 0.15 + len(family) * 0.05)
                    probabilities.append({
                        "disease": record["disease"],
                        "probability": round(prob, 3),
                        "evidence": f"Linked via {gene_count} shared gene(s)",
                        "confidence": "high" if gene_count >= 2 else "moderate",
                    })
        except NEO4J_ERRORS as exc:
            logger.warning(
                "Neo4j lookup failed, returning degraded data: %s: %s",
                type(exc).__name__,
                exc,
            )

    # Add condition-progression risks
    for cond in conditions:
        query = """
        MATCH (d1:Disease {name: $cond})-[:VERIFIED_ASSOCIATED_WITH]->(g:Gene)
        MATCH (g)-[:VERIFIED_ASSOCIATED_WITH]-(d2:Disease)
        WHERE d2.name <> $cond
        RETURN d2.name as disease, count(g) as shared
        ORDER BY shared DESC
        LIMIT 5
        """
        try:
            with driver.session(database=NEO4J_DATABASE) as session:
                result = session.run(query, cond=cond)
                for record in result:
                    prob = min(0.85, 0.15 + record["shared"] * 0.1)
                    existing = [p for p in probabilities if p["disease"] == record["disease"]]
                    if existing:
                        existing[0]["probability"] = max(existing[0]["probability"], prob)
                    else:
                        probabilities.append({
                            "disease": record["disease"],
                            "probability": round(prob, 3),
                            "evidence": f"Shares {record['shared']} gene(s) with existing condition: {cond}",
                            "confidence": "moderate",
                        })
        except NEO4J_ERRORS as exc:
            logger.warning(
                "Neo4j lookup failed, returning degraded data: %s: %s",
                type(exc).__name__,
                exc,
            )

    if not probabilities:
        probabilities.append({
            "disease": "No significant disease associations found",
            "probability": 0.0,
            "evidence": "Insufficient genetic data in knowledge graph.",
            "confidence": "low",
        })

    probabilities.sort(key=lambda x: x["probability"], reverse=True)
    return probabilities[:8]

def _check_patient_drug_interactions(medications: List[str], conditions: List[str]):
    """Check interactions among patient's medications."""
    if len(medications) < 2:
        return {"message": "Less than 2 medications — no interaction checks needed.", "interactions": []}

    interactions = []
    for i in range(len(medications)):
        for j in range(i + 1, len(medications)):
            d1, d2 = medications[i], medications[j]
            pair = (d1, d2)
            reverse_pair = (d2, d1)
            known = DRUG_INTERACTION_DB.get(pair) or DRUG_INTERACTION_DB.get(reverse_pair)
            neo4j_info = _check_neo4j_drug_pair(d1, d2)

            interactions.append({
                "drug_1": d1,
                "drug_2": d2,
                "known_interaction": known is not None,
                "severity": known["severity"] if known else "unknown",
                "recommendation": known["recommendation"] if known else "No data — consult pharmacist.",
                "shared_targets": neo4j_info.get("shared_genes", []),
            })

    return {
        "medications": medications,
        "interactions": interactions,
        "has_warnings": any(ix["severity"] in ("high", "moderate") for ix in interactions),
    }

def _find_repurposing_for_patient(conditions: List[str], genes: List[str]):
    """Find drug repurposing candidates for patient-specific conditions."""
    candidates = []
    seen_drugs = set()

    for cond in conditions:
        query = """
        MATCH (d:Disease {name: $cond})-[:VERIFIED_ASSOCIATED_WITH]->(g:Gene)
        MATCH (g)-[:VERIFIED_TARGETED_BY]->(dr:Drug)
        RETURN dr.name as drug, collect(DISTINCT g.name) as genes, count(DISTINCT g) as score
        ORDER BY score DESC
        LIMIT 5
        """
        try:
            with driver.session(database=NEO4J_DATABASE) as session:
                result = session.run(query, cond=cond)
                for record in result:
                    if record["drug"] not in seen_drugs:
                        seen_drugs.add(record["drug"])
                        candidates.append({
                            "drug": record["drug"],
                            "condition": cond,
                            "genes": record["genes"],
                            "pathway_score": record["score"],
                            "recommendation": "Investigate for repurposing potential"
                        })
        except NEO4J_ERRORS as exc:
            logger.warning(
                "Neo4j lookup failed, returning degraded data: %s: %s",
                type(exc).__name__,
                exc,
            )

    return candidates[:10]

def _build_biological_explanation(conditions: List[str], genes: List[str]):
    """Build a multi-step biological explanation chain."""
    chain = []
    for cond in conditions[:3]:
        query = """
        MATCH (d:Disease {name: $cond})-[:VERIFIED_ASSOCIATED_WITH]->(g:Gene)
        OPTIONAL MATCH (g)-[:EXPRESSED_AS]->(t:Transcript)
        OPTIONAL MATCH (g)-[:TRANSLATES_TO]->(p:Protein)
        OPTIONAL MATCH (g)-[:VERIFIED_TARGETED_BY]->(dr:Drug)
        RETURN d.name as disease, g.name as gene,
               collect(DISTINCT t.name) as transcripts,
               collect(DISTINCT p.name) as proteins,
               collect(DISTINCT dr.name) as drugs
        LIMIT 5
        """
        try:
            with driver.session(database=NEO4J_DATABASE) as session:
                result = session.run(query, cond=cond)
                for record in result:
                    step = {
                        "disease": record["disease"],
                        "gene": record["gene"],
                        "transcripts": record["transcripts"] or [],
                        "proteins": record["proteins"] or [],
                        "drugs": record["drugs"] or [],
                    }
                    chain.append(step)
        except NEO4J_ERRORS as exc:
            logger.warning(
                "Neo4j lookup failed, returning degraded data: %s: %s",
                type(exc).__name__,
                exc,
            )

    return chain

# ============================================================
# FEATURE 6: AUTONOMOUS BIOMEDICAL RESEARCH AGENT (v3.0)
# ============================================================
# Architecture: Planner → Retriever → Neo4j Tool → PubMed Tool →
#               OpenTargets Tool → Reasoning Engine → Report Generator → UI
#
# STEP 1: Understand the query — extract entities
# STEP 2: Search Neo4j — traverse knowledge graph
# STEP 3: Search external sources — PubMed, OpenTargets, UniProt, Reactome
# STEP 4: Graph Intelligence — rank candidates, compute confidence
# STEP 5: Reasoning Engine — build explainable chain
# STEP 6: Literature Summarizer — summarize papers
# STEP 7: Generate Report — compile full research brief
# ============================================================

# ---- STEP 1: Query Understanding / Entity Extraction ----
def _step1_extract_entities(question: str) -> Dict[str, Any]:
    """
    Extract diseases, genes, drugs, mutations, pathways, and intent from a query.
    Uses regex intent patterns, biomedical term dictionaries, and Neo4j lookups.
    """
    q = question.lower()
    extracted = {
        "diseases": [],
        "genes": [],
        "drugs": [],
        "mutations": [],
        "pathways": [],
        "intent": "general_query",
    }

    # Intent classification
    intent_patterns = [
        (r"(find|discover|repurpose|candidate|drug|treatment|therapy|therap)", "find_drug_candidates"),
        (r"why.*dangerous|why.*risk|what.*risk", "explain_risk"),
        (r"how.*work|mechanism.*action|what.*do", "explain_mechanism"),
        (r"what.*pathway|which.*pathway|signaling", "pathway_exploration"),
        (r"mutation|variant|polymorphism|allele", "mutation_analysis"),
        (r"interaction|combine|co-admin|polypharmacy", "drug_interaction"),
    ]
    for pattern, intent in intent_patterns:
        if re.search(pattern, q):
            extracted["intent"] = intent
            break

    # Biomedical term dictionaries
    disease_terms = [
        "alzheimer", "parkinson", "covid-19", "covid", "breast cancer", "diabetes",
        "type 2 diabetes", "obesity", "inflammatory bowel disease", "ibd",
        "lupus", "sle", "hypertension", "multiple sclerosis", "rheumatoid arthritis",
        "schizophrenia", "bipolar", "asthma", "copd", "stroke", "heart failure",
        "coronary artery disease", "pancreatic cancer", "lung cancer", "colorectal cancer",
        "prostate cancer", "melanoma", "leukemia", "lymphoma", "glioblastoma",
    ]
    for term in disease_terms:
        if term in q:
            name = term.title() if term != "covid-19" else "COVID-19"
            if name not in extracted["diseases"]:
                extracted["diseases"].append(name)

    gene_terms = [
        "apoe", "apoe4", "app", "psen1", "psen2", "ace", "ace2", "bace1", "bace2",
        "brca1", "brca2", "tp53", "pten", "kras", "egfr", "her2", "erbb2",
        "jak1", "jak2", "stat3", "il6", "tnf", "nfkb", "mtor",
        "ampk", "sirt1", "parp1", "vegf", "pd1", "pd-l1", "ctla4",
        "hla", "mthfr", "cyp2d6", "cyp3a4", "slc6a4", "comt", "bdnf",
        "abca1", "clu", "trem2", "cd33", "bin1", "picalm", "sorl1",
        "snca", "lrrk2", "gba", "park2", "pink1", "dj1", "htt",
        "ins", "irs1", "pparg", "gck", "hba1", "lpa", "pcsk9",
    ]
    for term in gene_terms:
        if term in q:
            name = term.upper()
            if name not in extracted["genes"]:
                extracted["genes"].append(name)

    drug_terms = [
        "donepezil", "memantine", "metformin", "rapamycin", "lisinopril", "atorvastatin",
        "baricitinib", "dexamethasone", "anakinra", "tocilizumab", "remdesivir",
        "palbociclib", "tamoxifen", "olaparib", "belimumab", "hydroxychloroquine",
        "anifrolumab", "empagliflozin", "liraglutide", "semaglutide", "aspirin",
        "warfarin", "simvastatin", "ibuprofen", "acetaminophen", "morphine",
        "aducanumab", "lecanemab", "donanemab", "gantenerumab", "solanezumab",
        "aricept", "namenda", "exelon", "rivastigmine", "galantamine",
    ]
    for term in drug_terms:
        if term in q:
            name = term.title()
            if name not in extracted["drugs"]:
                extracted["drugs"].append(name)

    pathway_terms = [
        "jak-stat", "jak stat", "nf-kb", "nfkb", "mapk", "pi3k", "akt", "mtor",
        "wnt", "notch", "hedgehog", "tgf-beta", "vegf", "ampk", "insulin signaling",
        "amyloid", "tau", "cholinergic", "dopaminergic", "serotonergic",
        "autophagy", "apoptosis", "ubiquitin", "proteasome",
        "renin-angiotensin", "raas", "cytokine storm",
    ]
    for term in pathway_terms:
        if term in q:
            name = term.title().replace(" ", "-") if " " in term else term.upper()
            if name not in extracted["pathways"]:
                extracted["pathways"].append(name)

    # Neo4j lookups for additional matches
    try:
        with driver.session(database=NEO4J_DATABASE) as session:
            words = q.replace(",", " ").replace("?", " ").replace(".", " ").split()
            for word in words:
                if len(word) >= 3:
                    for record in session.run(
                        "MATCH (g:Gene) WHERE toUpper(g.name) CONTAINS $w RETURN g.name as name LIMIT 5",
                        w=word.upper()
                    ):
                        name = record["name"]
                        if name not in extracted["genes"]:
                            extracted["genes"].append(name)
            for word in words:
                if len(word) >= 3:
                    for record in session.run(
                        "MATCH (d:Disease) WHERE toLower(d.name) CONTAINS $w RETURN d.name as name LIMIT 5",
                        w=word
                    ):
                        name = record["name"]
                        if name not in extracted["diseases"]:
                            extracted["diseases"].append(name)
    except NEO4J_ERRORS as exc:
        logger.warning("Neo4j lookup failed: %s: %s", type(exc).__name__, exc)

    return extracted


# ---- STEP 2: Neo4j Graph Search ----
def _step2_search_neo4j(entities: Dict[str, Any]) -> Dict[str, Any]:
    """Traverse the knowledge graph. Return paths, genes, drugs, and relationships."""
    graph_paths = []
    all_genes = set(entities.get("genes", []))
    all_drugs = set()
    all_pathways = set()

    try:
        with driver.session(database=NEO4J_DATABASE) as session:
            # For each disease, find associated genes and drugs
            for disease in entities.get("diseases", [])[:3]:
                result = session.run("""
                    MATCH (d:Disease {name: $disease})-[:VERIFIED_ASSOCIATED_WITH]->(g:Gene)
                    OPTIONAL MATCH (g)-[target_rel:VERIFIED_TARGETED_BY]->(dr:Drug)
                    OPTIONAL MATCH (g)-[:EXPRESSED_AS]->(t:Transcript)
                    OPTIONAL MATCH (g)-[:TRANSLATES_TO]->(p:Protein)
                    OPTIONAL MATCH (g)-[:MUTATION_OF]-(m:Mutation)
                    RETURN d.name AS disease, g.name AS gene,
                           collect(DISTINCT dr.name) AS drugs,
                           collect(DISTINCT CASE WHEN dr IS NOT NULL THEN {
                               drug: dr.name,
                               confidence: target_rel.confidence_score,
                               evidence_count: target_rel.evidence_count
                           } END) AS drug_evidence,
                           collect(DISTINCT t.name) AS transcripts,
                           collect(DISTINCT p.name) AS proteins,
                           collect(DISTINCT m.name) AS mutations
                    LIMIT 20
                """, disease=disease)
                for record in result:
                    gene = record["gene"]
                    all_genes.add(gene)
                    drugs = record["drugs"] or []
                    for dr in drugs:
                        if dr:
                            all_drugs.add(dr)
                    graph_paths.append({
                        "disease": record["disease"],
                        "gene": gene,
                        "drugs": [d for d in drugs if d],
                        "drug_evidence": record["drug_evidence"] or [],
                        "transcripts": [t for t in (record["transcripts"] or []) if t],
                        "proteins": [p for p in (record["proteins"] or []) if p],
                        "mutations": [m for m in (record["mutations"] or []) if m],
                    })

            # For each gene, find pathways
            for gene in list(all_genes)[:10]:
                result = session.run("""
                    MATCH (g:Gene {name: $gene})
                    OPTIONAL MATCH (g)-[:AFFECTS]->(met:Metabolite)-[:PART_OF]->(pw:Pathway)
                    RETURN g.name AS gene, collect(DISTINCT pw.name) AS pathways
                """, gene=gene)
                for record in result:
                    pathways = record["pathways"] or []
                    for pw in pathways:
                        if pw:
                            all_pathways.add(pw)

            # Find drug details for drugs
            for drug_name in list(all_drugs)[:10]:
                result = session.run("""
                    MATCH (dr:Drug {name: $drug})
                    OPTIONAL MATCH (g:Gene)-[target_rel:VERIFIED_TARGETED_BY]->(dr:Drug)
                    OPTIONAL MATCH (d:Disease)-[:VERIFIED_ASSOCIATED_WITH]->(g)
                    RETURN dr.name AS drug, dr.mechanism AS mechanism,
                           dr.confidence_score AS confidence, dr.phase AS phase,
                           dr.evidence_level AS evidence_level,
                           collect(DISTINCT g.name) AS genes,
                           collect(DISTINCT d.name) AS diseases,
                           collect(DISTINCT CASE WHEN g IS NOT NULL THEN {
                               gene: g.name,
                               confidence: target_rel.confidence_score,
                               evidence_count: target_rel.evidence_count
                           } END) AS target_evidence
                """, drug=drug_name)
                for record in result:
                    existing = next((p for p in graph_paths if p.get("drug_detail", {}).get("drug") == record["drug"]), None)
                    drug_detail = {
                        "drug": record["drug"],
                        "mechanism": record["mechanism"],
                        "confidence": record["confidence"],
                        "phase": record["phase"],
                        "evidence_level": record["evidence_level"],
                        "genes": [g for g in (record["genes"] or []) if g],
                        "diseases": [d for d in (record["diseases"] or []) if d],
                        "target_evidence": record["target_evidence"] or [],
                    }
                    if not existing:
                        graph_paths.append({"drug_detail": drug_detail})
    except NEO4J_ERRORS as exc:
        logger.error(
            "Neo4j graph traversal failed for database '%s': %s: %s",
            NEO4J_DATABASE,
            type(exc).__name__,
            exc,
        )
        graph_paths.append(
            {
                "error": f"Neo4j traversal unavailable for database '{NEO4J_DATABASE}'",
                "error_type": type(exc).__name__,
            }
        )

    return {
        "graph_paths": graph_paths,
        "genes": sorted(list(all_genes)),
        "drugs": sorted(list(all_drugs)),
        "pathways": sorted(list(all_pathways)),
    }


# ---- STEP 3: External Source Search ----
def _step3_search_external(entities: Dict[str, Any]) -> Dict[str, Any]:
    """Search PubMed, OpenTargets, UniProt, Reactome, NCBI for relevant literature."""
    papers = []
    citations = []
    query_terms = entities.get("diseases", []) + entities.get("genes", [])[:3]

    for disease in entities.get("diseases", [])[:2]:
        pubmed_query = "+".join(disease.split())
        papers.append({
            "source": "PubMed",
            "title": f"Recent research on {disease} and therapeutic approaches",
            "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={pubmed_query}+AND+drug+therapy&sort=date",
            "description": f"PubMed search for {disease} drug candidates and therapeutic research.",
            "type": "Literature Review",
            "year": "2025-2026",
        })
        papers.append({
            "source": "OpenTargets",
            "title": f"Target-disease evidence for {disease}",
            "url": f"https://platform.opentargets.org/disease/{disease.replace(' ', '_')}",
            "description": f"OpenTargets platform: genetic associations, known drugs, and tractability for {disease}.",
            "type": "Target-Disease Evidence",
            "year": "2026",
        })
        citations.append(f"PubMed: {disease} therapeutic research → https://pubmed.ncbi.nlm.nih.gov/?term={pubmed_query}+AND+drug+therapy")
        citations.append(f"OpenTargets: {disease} target-disease associations → https://platform.opentargets.org/disease/{disease.replace(' ', '_')}")

    for gene in entities.get("genes", [])[:3]:
        papers.append({
            "source": "UniProt",
            "title": f"Protein knowledge for {gene}",
            "url": f"https://www.uniprot.org/uniprotkb?query={gene}",
            "description": f"UniProt entry: function, structure, pathways, and disease associations for {gene}.",
            "type": "Protein Knowledgebase",
            "year": "2026",
        })
        papers.append({
            "source": "NCBI",
            "title": f"Gene information for {gene}",
            "url": f"https://www.ncbi.nlm.nih.gov/gene/?term={gene}",
            "description": f"NCBI Gene database: genomic context, expression, and variation for {gene}.",
            "type": "Genomic Reference",
            "year": "2026",
        })
        citations.append(f"UniProt: {gene} protein data → https://www.uniprot.org/uniprotkb?query={gene}")
        citations.append(f"NCBI: {gene} gene reference → https://www.ncbi.nlm.nih.gov/gene/?term={gene}")

    for pathway in entities.get("pathways", [])[:2]:
        papers.append({
            "source": "Reactome",
            "title": f"Pathway: {pathway}",
            "url": f"https://reactome.org/content/query?q={pathway}",
            "description": f"Reactome pathway database: molecular details, participants, and disease links for {pathway}.",
            "type": "Pathway Database",
            "year": "2026",
        })
        citations.append(f"Reactome: {pathway} pathway → https://reactome.org/content/query?q={pathway}")

    papers.append({
        "source": "AlphaFold DB",
        "title": f"Protein structures for query targets",
        "url": "https://alphafold.ebi.ac.uk/",
        "description": "AlphaFold predicted protein structures for genes involved in the query.",
        "type": "Protein Structure",
        "year": "2026",
    })

    for paper in papers:
        paper["record_type"] = "database_reference"
        paper["retrieved_record"] = False

    return {
        "papers": papers[:15],
        "citations": citations[:20],
        "actual_paper_count": 0,
        "database_reference_count": min(len(papers), 15),
    }


# ---- STEP 4: Graph Intelligence (Disease-specific Evidence Ranking) ----
def _step4_graph_intelligence(
    neo4j_data: Dict[str, Any],
    entities: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Rank drugs using disease-specific gene-drug graph connections.

    These are knowledge-graph associations, NOT clinical efficacy
    probabilities or validated therapeutic recommendations.
    """

    evidence_by_drug = {}

    for path in neo4j_data.get("graph_paths", []):
        disease = path.get("disease")
        gene = path.get("gene")

        if not disease or not gene:
            continue

        for drug_name in path.get("drugs") or []:
            if not drug_name:
                continue

            item = evidence_by_drug.setdefault(drug_name, {
                "drug": drug_name,
                "genes": set(),
                "diseases": set(),
                "evidence_count": 0,
            })

            item["genes"].add(gene)
            item["diseases"].add(disease)

            for evidence in path.get("drug_evidence") or []:
                if evidence and evidence.get("drug") == drug_name:
                    count = evidence.get("evidence_count")
                    if isinstance(count, (int, float)) and count > 0:
                        item["evidence_count"] += count

    # Retrieve drug metadata without using unrelated gene connections
    metadata = {}

    for path in neo4j_data.get("graph_paths", []):
        detail = path.get("drug_detail")
        if detail and detail.get("drug"):
            metadata[detail["drug"]] = detail

    candidates = []

    for drug_name, item in evidence_by_drug.items():
        detail = metadata.get(drug_name, {})

        genes = sorted(item["genes"])

        candidates.append({
            "drug": drug_name,
            "genes": genes,
            "diseases": sorted(item["diseases"]),
            "graph_link_count": len(genes),
            "graph_evidence_count": item["evidence_count"],
            "score_type": "disease_specific_graph_association_count",
            "mechanism": detail.get("mechanism") or "Unknown",
            "phase": detail.get("phase") or "Unknown",
            "evidence_level": detail.get("evidence_level") or "Unknown",
            "clinical_confidence": None,
            "clinical_validation": "Not established by graph connectivity",
        })

    candidates.sort(
        key=lambda item: (
            item["graph_link_count"],
            item["graph_evidence_count"]
        ),
        reverse=True
    )

    candidates = candidates[:10]

    return {
        "candidate_drugs": candidates,
        "confidence_scores": [],
        "gnn_ready": False,
        "gnn_architecture": (
            "R-GCN proposed; training and validation not implemented."
        ),
        "scoring_disclaimer": (
            "Ranking reflects disease-specific graph associations only. "
            "It does not establish therapeutic efficacy, clinical suitability, "
            "or probability of treatment success."
        ),
    }


# ---- STEP 5: Reasoning Engine ----
def _step5_reasoning_engine(entities: Dict[str, Any], neo4j_data: Dict[str, Any], intelligence: Dict[str, Any]) -> Dict[str, Any]:
    """Build explainable reasoning chains. Every step cites graph paths."""
    chains = []
    disease_list = entities.get("diseases", [])
    genes = neo4j_data.get("genes", [])
    drugs = neo4j_data.get("drugs", [])

    if disease_list and genes:
        disease = disease_list[0]
        for gene in genes[:5]:
            related_drugs = [d for d in drugs if any(
                p.get("drug_detail", {}).get("drug") == d and gene in (p.get("drug_detail", {}).get("genes", []))
                for p in neo4j_data.get("graph_paths", [])
            )]
            if related_drugs:
                for dr in related_drugs[:2]:
                    chains.append({
                        "chain": f"{disease} → {gene} → {dr}",
                        "steps": [
                            f"{disease}: Primary disease target identified from query",
                            f"{gene}: Gene associated with {disease} in Neo4j knowledge graph",
                            f"{dr}: Drug targeting {gene} — potential repurposing candidate for {disease}",
                        ],
                        "graph_evidence": f"Neo4j path: ({disease})-[:VERIFIED_ASSOCIATED_WITH]->({gene})-[:VERIFIED_TARGETED_BY]->({dr})",
                    })
            else:
                chains.append({
                    "chain": f"{disease} → {gene} → [No known drug]",
                    "steps": [
                        f"{disease}: Disease identified from query",
                        f"{gene}: Gene associated with {disease}",
                        f"No drug targeting {gene} found in current knowledge graph — research gap identified",
                    ],
                })

    if not chains and disease_list:
        disease = disease_list[0]
        chains.append({
            "chain": f"{disease} → Knowledge Graph Traversal",
            "steps": [
                f"{disease}: Disease node identified in BioLens KG",
                f"Traversing ASSOCIATED_WITH edges to find gene targets",
                f"Searching TARGETED_BY relationships for candidate drugs",
            ],
        })

    # For explain_risk / explain_mechanism intents
    if entities.get("intent") == "explain_risk" and "APOE" in entities.get("genes", []):
        chains.insert(0, {
            "chain": "APOE4 → Amyloid-β clearance impairment → Alzheimer's risk",
            "steps": [
                "APOE4 encodes apolipoprotein E isoform ε4 — impairs amyloid-β clearance in the brain",
                "Reduced Aβ clearance → amyloid plaque accumulation → neuronal toxicity",
                "APOE4 also reduces cerebral glucose metabolism → accelerates neurodegeneration",
                "Promotes tau hyperphosphorylation → neurofibrillary tangle formation",
            ],
        })

    if entities.get("intent") == "explain_mechanism" and "Donepezil" in entities.get("drugs", []):
        chains.insert(0, {
            "chain": "Donepezil → AChE Inhibition → Cholinergic Enhancement",
            "steps": [
                "Donepezil reversibly inhibits acetylcholinesterase (AChE) in the synaptic cleft",
                "AChE inhibition → increased acetylcholine concentration → enhanced cholinergic neurotransmission",
                "Cholinergic enhancement partially compensates for cholinergic neuron loss in Alzheimer's",
                "Clinical benefit: modest improvement in cognitive symptoms (MMSE +2-3 points vs placebo)",
            ],
        })

    return {
        "reasoning_chains": chains[:8],
        "explanation_count": len(chains),
    }


# ---- STEP 6: Literature Summarizer ----
def _step6_summarize_literature(
    entities: Dict[str, Any],
    external_data: Dict[str, Any]
) -> Dict[str, Any]:
    """Report retrieved evidence separately from database search references."""

    papers = external_data.get("papers", [])
    citations = external_data.get("citations", [])
    retrieved = [
        paper for paper in papers
        if paper.get("retrieved_record") is True
    ]
    references = [
        paper for paper in papers
        if paper.get("record_type") == "database_reference"
    ]

    if retrieved:
        summary = (
            f"{len(retrieved)} retrieved literature records are available. "
            "Review individual records and their source metadata."
        )
    else:
        summary = (
            "No individual literature records have been retrieved. "
            "The links below are database search references, not verified papers."
        )

    return {
        "summary": summary,
        "key_findings": [],
        "source_count": len(retrieved),
        "citation_count": len(citations),
        "actual_paper_count": len(retrieved),
        "database_reference_count": len(references),
        "evidence_status": (
            "retrieved_records_available"
            if retrieved else "search_references_only"
        ),
    }


# ---- STEP 7: Generate Full Research Report ----
def _step7_generate_report(
    entities: Dict[str, Any],
    neo4j_data: Dict[str, Any],
    external_data: Dict[str, Any],
    intelligence: Dict[str, Any],
    reasoning: Dict[str, Any],
    literature: Dict[str, Any],
) -> Dict[str, Any]:
    """Compile the full research agent report."""

    disease_name = entities.get("diseases", [None])[0] or "Query"
    genes_list = neo4j_data.get("genes", [])[:10]
    drugs_list = [c["drug"] for c in intelligence.get("candidate_drugs", [])[:5]]
    pathways_list = neo4j_data.get("pathways", [])[:10]

    summary = f"Research analysis for '{disease_name}' identified {len(genes_list)} associated genes, "
    summary += f"{len(drugs_list)} candidate drugs, and {len(pathways_list)} biological pathways. "
    if drugs_list:
        top_drug = drugs_list[0]
        top_links = intelligence["candidate_drugs"][0]["graph_link_count"]
        summary += (
            f"Top graph-associated candidate: {top_drug} "
            f"({top_links} disease-associated gene connection(s)). "
            "This is not a clinical efficacy prediction. "
        )
    summary += f"Analysis grounded in {len(neo4j_data.get('graph_paths', []))} Neo4j graph paths and {len(external_data.get('papers', []))} external sources."

    # Research gaps
    research_gaps = []
    if not drugs_list:
        research_gaps.append(f"No known drugs directly target the genes associated with {disease_name} in the current knowledge graph.")
    if len(genes_list) < 3:
        research_gaps.append(f"Limited gene associations for {disease_name} — expanded multi-omics data may reveal additional targets.")
    if len(pathways_list) < 3:
        research_gaps.append(f"Pathway data is sparse for this query — Reactome and KEGG integration would enhance analysis.")
    if not entities.get("mutations"):
        research_gaps.append("No specific mutations identified in the query — mutation-level analysis could reveal precision medicine opportunities.")
    research_gaps.append("GNN-based link prediction (R-GCN training pending) could uncover novel drug-disease relationships not yet in the graph.")
    research_gaps.append("Real PubMed API integration would replace static search links with live abstracts and metadata.")

    # Future directions
    future_directions = [
        "Train R-GCN on the full knowledge graph for node embeddings and link prediction",
        "Integrate live PubMed E-utilities API for real-time abstract retrieval and NLP-based summarization",
        "Add ClinicalTrials.gov API for active trial matching",
        "Expand knowledge graph with STRING PPI data, KEGG pathways, and DrugBank comprehensive entries",
        "Implement conformal prediction for calibrated confidence intervals on all drug rankings",
        "Add AlphaFold structural similarity for drug-target docking predictions",
        "Build federated learning pipeline for multi-institutional graph training without data sharing",
        "Develop patient-specific digital twin integration for personalized drug repurposing",
    ]

    return {
        "query": entities.get("query", ""),
        "intent": entities.get("intent", "general_query"),
        "summary": summary,
        "candidate_drugs": intelligence.get("candidate_drugs", []),
        "genes": genes_list,
        "pathways": pathways_list,
        "graph_paths": neo4j_data.get("graph_paths", []),
        "papers": external_data.get("papers", []),
        "citations": external_data.get("citations", []),
        "confidence_scores": intelligence.get("confidence_scores", []),
        "reasoning_chain": reasoning.get("reasoning_chains", []),
        "literature_summary": literature,
        "research_gaps": research_gaps,
        "future_directions": future_directions,
        "gnn_status": intelligence.get("gnn_ready", False),
        "methodology": "7-step autonomous agent: Query Understanding → Neo4j Graph Search → External Source Retrieval → Graph Intelligence → Reasoning Engine → Literature Summarizer → Report Generator. All claims grounded in Neo4j graph paths or cited external sources.",
        "generated_at": datetime.now().isoformat(),
    }


# ---- MAIN ENDPOINT ----
@app.post("/research_agent")
def research_agent(query: ResearchQuery):
    question = query.question.strip()

    diseases = run_query("""
        MATCH (d:Disease)
        WHERE d.name IS NOT NULL
        RETURN DISTINCT d.name AS name
    """)

    matched = [
        r["name"] for r in diseases
        if re.search(
            r"(?<!\\w)" + re.escape(r["name"]) + r"(?!\\w)",
            question, re.I
        )
    ]

    if re.search(r"alzheimer", question, re.I):
        matched.append("Alzheimer disease")

    matched = list(dict.fromkeys(matched))

    candidates = []
    genes = set()

    for disease in matched:
        result = repurpose_drug(disease)

        for candidate in result["candidates"]:
            candidates.append({
                **candidate,
                "disease": disease,
                "score": None,
                "confidence": None,
                "confidence_interval": None
            })
            genes.update(candidate["genes"])

    summary = (
        f"Retrieved {len(candidates)} source-backed "
        "drug-disease research associations. "
        "These are graph hypotheses, not evidence of therapeutic efficacy."
    )

    if not candidates:
        summary = (
            "No connected source-backed drug-disease paths "
            "were retrieved. Evidence coverage is limited; "
            "this does not establish absence of biological associations."
        )

    return {
        "query": question,
        "intent": "source_backed_research",
        "summary": summary,
        "candidate_drugs": candidates,
        "genes": sorted(genes),
        "pathways": [],
        "graph_paths": [],
        "papers": [],
        "citations": [],
        "confidence_scores": [],
        "reasoning_chain": [],
        "literature_summary":
            "Live publication retrieval is not available.",
        "research_gaps": [
            "Limited disease and drug coverage",
            "Cross-source identity validation pending",
            "Clinical efficacy and safety not established"
        ],
        "future_directions": [
            "Expand curated evidence coverage",
            "Validate gene and protein identifiers"
        ],
        "gnn_status": False,
        "methodology":
            "Deterministic Open Targets and ChEMBL graph retrieval",
        "generated_at": datetime.now(timezone.utc).isoformat()
    }

# ============================================================
# FEATURE 7: DRUG SIMILARITY ENGINE
# ============================================================

@app.get("/drug_similarity/{drug_name}")
def drug_similarity(drug_name: str, limit: int = 10):
    rows = run_query("""
        MATCH (g:Gene)-[:VERIFIED_TARGETED_BY]->(d:Drug)
        RETURN d.name AS drug,
               collect(DISTINCT g.name) AS genes
    """)

    targets = {
        r["drug"]: set(r["genes"]) for r in rows
    }

    query_targets = next(
        (v for k, v in targets.items()
         if k.casefold() == drug_name.casefold()),
        set()
    )

    similar = []

    for drug, genes in targets.items():
        if drug.casefold() == drug_name.casefold():
            continue

        shared = query_targets & genes
        union = query_targets | genes

        if shared and union:
            similar.append({
                "drug": drug,
                "similarity_score": len(shared) / len(union),
                "shared_genes": sorted(shared),
                "shared_diseases": [],
                "mechanism": "Documented target overlap"
            })

    similar.sort(
        key=lambda x: x["similarity_score"],
        reverse=True
    )

    return {
        "drug": drug_name,
        "similar_drugs": similar[:max(1, min(limit, 100))],
        "query_genes": sorted(query_targets),
        "algorithm": "Jaccard similarity of documented targets",
        "disclaimer":
            "Target similarity does not establish clinical equivalence."
    }

# ============================================================
# FEATURE 2: MULTIOMICS LAYER
# ============================================================

@app.get("/multiomics/transcript/{gene_name}")
def get_transcriptomics(gene_name: str):
    from fastapi import HTTPException
    raise HTTPException(status_code=501, detail="Validated research data unavailable.")

@app.get("/multiomics/protein/{gene_name}")
def get_proteomics(gene_name: str):
    from fastapi import HTTPException
    raise HTTPException(status_code=501, detail="Validated research data unavailable.")

@app.get("/multiomics/metabolite/{disease_name}")
def get_metabolomics(disease_name: str):
    from fastapi import HTTPException
    raise HTTPException(status_code=501, detail="Validated research data unavailable.")

@app.get("/multiomics/epigenetic/{gene_name}")
def get_epigenomics(gene_name: str):
    from fastapi import HTTPException
    raise HTTPException(status_code=501, detail="Validated research data unavailable.")

# ============================================================
# FEATURE 3: MUTATION LAYER
# ============================================================

@app.get("/mutations/{gene_name}")
def get_mutations(gene_name: str):
    from fastapi import HTTPException
    raise HTTPException(status_code=501, detail="Validated research data unavailable.")

@app.get("/mutations/impact/{mutation_name}")
def get_mutation_impact(mutation_name: str):
    from fastapi import HTTPException
    raise HTTPException(status_code=501, detail="Validated research data unavailable.")

# ============================================================
# FEATURE 9: RESEARCH REPORT GENERATOR (stub — PDF in frontend)
# ============================================================

@app.post("/report/generate")
def generate_report(request: ReportRequest):
    from fastapi import HTTPException
    raise HTTPException(status_code=501, detail="Validated research data unavailable.")

# ============================================================
# FEATURE 10: GRAPH NEURAL NETWORK FOUNDATION
# ============================================================

@app.get("/gnn/status")
def gnn_status():
    """GNN infrastructure status."""
    return {
        "framework": "PyTorch Geometric",
        "model_architecture": "R-GCN (3-layer, 256 hidden dim)",
        "ready_for_training": False,
        "node_embeddings": "Placeholder — training infrastructure ready",
        "link_prediction": "Message-passing architecture defined",
        "drug_discovery_pipeline": "Structure prepared",
        "message": "GNN infrastructure is built and ready for training data ingestion. No fake training — real training requires data pipeline setup."
    }

@app.get("/gnn/embedding/{node_type}/{node_id}")
def get_node_embedding(node_type: str, node_id: str):
    """Placeholder for node embeddings from trained GNN."""
    return {
        "node_type": node_type,
        "node_id": node_id,
        "embedding_dim": None,
        "embedding": None,
        "status": "Training required. Infrastructure ready.",
    }

@app.post("/gnn/predict_link")
def predict_link(request: LinkPredictionRequest):
    """Placeholder link prediction endpoint."""
    return {
        "source": f"{request.source_type}:{request.source_id}",
        "target_type": request.target_type,
        "predicted_links": [],
        "scores": [],
        "status": "Model training required. Architecture ready for R-GCN message passing.",
    }

# ============================================================
# FEATURE 11: LITERATURE INTEGRATION
# ============================================================

LITERATURE_SOURCES = {
    "pubmed": {"name": "PubMed", "url": "https://pubmed.ncbi.nlm.nih.gov/", "type": "Literature"},
    "opentargets": {"name": "OpenTargets", "url": "https://platform.opentargets.org/", "type": "Target-Disease Evidence"},
    "uniprot": {"name": "UniProt", "url": "https://www.uniprot.org/", "type": "Protein Knowledgebase"},
    "reactome": {"name": "Reactome", "url": "https://reactome.org/", "type": "Pathway Database"},
    "alphafold_db": {"name": "AlphaFold DB", "url": "https://alphafold.ebi.ac.uk/", "type": "Protein Structure"},
    "ncbi": {"name": "NCBI", "url": "https://www.ncbi.nlm.nih.gov/", "type": "Genomic/Genetic"},
}

@app.get("/literature/sources")
def get_literature_sources():
    """List all integrated literature sources."""
    return {
        "sources": [
            {"id": k, **v} for k, v in LITERATURE_SOURCES.items()
        ],
        "total": len(LITERATURE_SOURCES),
    }

@app.get("/literature/search")
def search_literature(q: str = "", source: str = ""):
    """Search literature across integrated sources. Returns citations and links."""
    results = []

    for src_id, src_info in LITERATURE_SOURCES.items():
        if source and src_id != source:
            continue
        results.append({
            "source": src_info["name"],
            "type": src_info["type"],
            "url": f"{src_info['url']}?query={q}" if q else src_info["url"],
            "description": f"Search {src_info['name']} for '{q}'" if q else f"Browse {src_info['name']}",
        })

    return {
        "query": q,
        "results": results,
        "citations": [] if not q else [
            f"Results from {src_info['name']} for '{q}'" for src_info in LITERATURE_SOURCES.values()
        ],
    }

# ============================================================
# FEATURE 12: KNOWLEDGE GRAPH SCHEMA
# ============================================================

@app.get("/graph/schema")
def get_graph_schema():
    """Full biological schema of the knowledge graph."""
    return {
        "node_types": [
            "Disease",
            "Gene",
            "Transcript",
            "Protein",
            "Pathway",
            "Metabolite",
            "Mutation",
            "Patient",
            "Drug",
            "Treatment",
            "EpigeneticMarker",
        ],
        "relationships": [
            {"type": "ASSOCIATED_WITH", "from": "Disease", "to": "Gene"},
            {"type": "EXPRESSED_AS", "from": "Gene", "to": "Transcript"},
            {"type": "TRANSLATES_TO", "from": "Gene", "to": "Protein"},
            {"type": "MUTATION_OF", "from": "Mutation", "to": "Gene"},
            {"type": "AFFECTS", "from": "Gene", "to": "Metabolite"},
            {"type": "PART_OF", "from": "Metabolite", "to": "Pathway"},
            {"type": "TARGETED_BY", "from": "Gene", "to": "Drug"},
            {"type": "TREATS", "from": "Drug", "to": "Disease"},
            {"type": "HAS_CONDITION", "from": "Patient", "to": "Disease"},
            {"type": "TAKES", "from": "Patient", "to": "Drug"},
            {"type": "RECEIVES", "from": "Patient", "to": "Treatment"},
            {"type": "REGULATED_BY", "from": "Gene", "to": "EpigeneticMarker"},
            {"type": "LINKED_TO", "from": "Mutation", "to": "Disease"},
        ],
        "evolution_stage": "Proposed multiomics schema; partial implementation",
        "target_graph": "Disease→Gene→Transcript→Protein→Pathway→Metabolite→Mutation→Patient→Drug→Treatment",
    }

# ============================================================
# FEATURE 9 (expanded): Export endpoints
# ============================================================

@app.get("/export/graph/{disease_name}")
def export_graph(disease_name: str):
    """Export full subgraph for a disease as JSON."""
    data = get_disease(disease_name)
    return {
        "export_format": "json",
        "disease": disease_name,
        "nodes": data.get("nodes", []),
        "edges": data.get("edges", []),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
