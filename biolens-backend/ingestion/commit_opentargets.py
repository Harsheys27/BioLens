"""Transactional Open Targets association import."""

import argparse
import json
import os
import re

from neo4j import GraphDatabase
from opentargets import valid_score


def validate(data):

    if data["source"] != "Open Targets":
        raise ValueError("Invalid source")

    records = data["records"]

    if len(records) != data["records_accepted"]:
        raise ValueError("Record count mismatch")

    if not records:
        raise ValueError("Empty evidence report")

    seen = set()
    symbols = set()

    for r in records:

        if r["source"] != "Open Targets":
            raise ValueError("Invalid record source")

        if r["disease_id"] != data["disease_id"]:
            raise ValueError("Disease identifier mismatch")

        if r["disease_name"] != data["disease_name"]:
            raise ValueError("Disease name mismatch")

        if not re.fullmatch(r"ENSG\d+", r["ensembl_id"]):
            raise ValueError("Invalid Ensembl ID")

        if not valid_score(r["association_score"]):
            raise ValueError("Invalid association score")

        if not r["datatype_scores"]:
            raise ValueError("Missing evidence breakdown")

        for item in r["datatype_scores"]:
            if not valid_score(item["score"]):
                raise ValueError("Invalid evidence score")

        if r["ensembl_id"] in seen:
            raise ValueError("Duplicate Ensembl ID")

        symbol = r["gene_symbol"].upper()

        if not symbol or symbol in symbols:
            raise ValueError("Missing or duplicate gene symbol")

        seen.add(r["ensembl_id"])
        symbols.add(symbol)

    return records


def counts(tx):

    return {
        row["type"]: row["total"]
        for row in tx.run("""
            MATCH ()-[r]->()
            RETURN type(r) AS type, count(r) AS total
        """)
    }


def ingest(tx, data, records, apply):

    before = counts(tx)

    diseases = tx.run("""
        MATCH (d:Disease)
        WHERE toLower(d.name) = toLower($name)
           OR d.ontology_id = $ontology_id
        RETURN elementId(d) AS id,
               properties(d) AS props
    """,
        name=data["disease_name"],
        ontology_id=data["disease_id"]
    ).data()

    if len(diseases) != 1:
        raise RuntimeError("Ambiguous or missing disease")

    disease = diseases[0]

    if disease["props"]["name"].casefold() != \
            data["disease_name"].casefold():
        raise RuntimeError("Disease name conflict")

    if disease["props"].get("ontology_id") not in (
        None, data["disease_id"]
    ):
        raise RuntimeError("Disease ID conflict")

    existing = 0
    new = 0

    for r in records:

        symbol = r["gene_symbol"].upper()
        ensembl = r["ensembl_id"]

        genes = tx.run("""
            MATCH (g:Gene)
            WHERE toUpper(g.name) = $symbol
               OR g.ensembl_id = $ensembl
            RETURN elementId(g) AS id,
                   properties(g) AS props
        """,
            symbol=symbol,
            ensembl=ensembl
        ).data()

        if len(genes) > 1:
            raise RuntimeError(
                f"Ambiguous gene identity: {symbol}"
            )

        if genes:

            gp = genes[0]["props"]

            if gp["name"].upper() != symbol:
                raise RuntimeError(
                    f"Gene name conflict: {symbol}"
                )

            if gp.get("ensembl_id") not in (None, ensembl):
                raise RuntimeError(
                    f"Ensembl conflict: {symbol}"
                )

            existing += 1

        else:
            new += 1

        print(
            f"{'IMPORT' if apply else 'PREVIEW'}: "
            f"{symbol} | {ensembl} | "
            f"{r['association_score']:.4f} | "
            f"{'existing' if genes else 'new'}"
        )

        if not apply:
            continue

        if genes:

            gene_id = genes[0]["id"]

        else:

            gene_id = tx.run("""
                CREATE (g:Gene {
                    name: $symbol,
                    full_name: $full_name,
                    ensembl_id: $ensembl,
                    organism: 'Homo sapiens',
                    identity_source: 'Open Targets'
                })
                RETURN elementId(g) AS id
            """,
                symbol=symbol,
                full_name=r["gene_name"],
                ensembl=ensembl
            ).single()["id"]

        result = tx.run("""
            MATCH (d:Disease)
            WHERE elementId(d) = $disease_id

            MATCH (g:Gene)
            WHERE elementId(g) = $gene_id

            MERGE (d)-[r:VERIFIED_ASSOCIATED_WITH {
                source: 'Open Targets',
                disease_ontology_id: $ontology_id,
                ensembl_id: $ensembl
            }]->(g)

            SET r += $metadata

            RETURN count(r) AS total
        """,
            disease_id=disease["id"],
            gene_id=gene_id,
            ontology_id=data["disease_id"],
            ensembl=ensembl,
            metadata={
                "gene_symbol": symbol,
                "association_score": r["association_score"],
                "datatype_scores_json": json.dumps(
                    r["datatype_scores"]
                ),
                "raw_association_json": json.dumps(
                    r["raw_association"]
                ),
                "retrieved_at": r["retrieved_at"],
                "evidence_status": "source_backed"
            }
        ).single()

        if result["total"] != 1:
            raise RuntimeError("Unexpected write count")

    after = counts(tx)

    for rel, total in before.items():

        if rel == "VERIFIED_ASSOCIATED_WITH":
            continue

        if after.get(rel, 0) != total:
            raise RuntimeError(
                f"Existing relationship count changed: {rel}"
            )

    imported = tx.run("""
        MATCH (:Disease)-[r:VERIFIED_ASSOCIATED_WITH]->(:Gene)
        WHERE r.source = 'Open Targets'
          AND r.disease_ontology_id = $ontology_id
        RETURN count(r) AS total
    """, ontology_id=data["disease_id"]).single()["total"]

    if apply and imported != len(records):
        raise RuntimeError("Unexpected association count")

    return {
        "mode": "APPLY" if apply else "DRY RUN",
        "records_validated": len(records),
        "existing_gene_matches": existing,
        "new_gene_nodes": new,
        "source_backed_disease_associations": imported,
        "source_backed_drug_mechanisms":
            after.get("VERIFIED_TARGETED_BY", 0),
        "legacy_drug_relationships":
            after.get("TARGETED_BY", 0),
        "legacy_disease_relationships":
            after.get("ASSOCIATED_WITH", 0)
    }


def main():

    parser = argparse.ArgumentParser()
    parser.add_argument("evidence_file")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    with open(args.evidence_file) as f:
        data = json.load(f)

    records = validate(data)

    driver = GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(
            os.environ["NEO4J_USER"],
            os.environ["NEO4J_PASSWORD"]
        )
    )

    try:

        with driver.session(database="biolens") as session:

            execute = (
                session.execute_write
                if args.apply
                else session.execute_read
            )

            summary = execute(
                ingest, data, records, args.apply
            )

            print("\n========== FINAL SUMMARY ==========")
            print(json.dumps(summary, indent=2))

    finally:
        driver.close()


if __name__ == "__main__":
    main()
