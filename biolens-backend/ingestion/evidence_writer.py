"""Conservative Neo4j evidence writer. Dry-run by default."""

import argparse
import json
import os
from neo4j import GraphDatabase


def validate(data):
    if data["source"] != "ChEMBL":
        raise ValueError("Unexpected evidence source")

    if data["failed_drugs"]:
        raise ValueError("Incomplete retrieval")

    records = data["records"]
    seen = set()

    if len(records) != data["records_accepted"]:
        raise ValueError("Record count mismatch")

    for r in records:
        required = [
            "gene",
            "biolens_drug_name",
            "mechanism_id",
            "molecule_chembl_id",
            "target_chembl_id",
            "uniprot_accession",
            "action_type",
            "mechanism",
            "retrieved_at",
            "references"
        ]

        if not all(r.get(key) for key in required):
            raise ValueError("Missing evidence metadata")

        if r["source"] != "ChEMBL":
            raise ValueError("Invalid record source")

        if r["direct_interaction"] is not True:
            raise ValueError("Indirect interaction")

        if r["mechanism_id"] in seen:
            raise ValueError("Duplicate mechanism ID")

        seen.add(r["mechanism_id"])

    return records


MATCH_QUERY = """
MATCH (g:Gene)
WHERE toUpper(coalesce(g.name, '')) = $gene
WITH collect(g) AS genes
OPTIONAL MATCH (d:Drug)
WHERE toLower(d.name) = toLower($drug)
RETURN
    size(genes) AS gene_matches,
    count(d) AS drug_matches,
    [g IN genes | properties(g)] AS gene_properties,
    collect(properties(d)) AS drug_properties
"""


WRITE_QUERY = """
MATCH (g:Gene)
WHERE toUpper(coalesce(g.name, '')) = $gene
MATCH (d:Drug)
WHERE toLower(d.name) = toLower($drug)

MERGE (g)-[r:VERIFIED_TARGETED_BY {
    source: 'ChEMBL',
    mechanism_id: $mechanism_id
}]->(d)

SET r.molecule_chembl_id = $molecule_chembl_id,
    r.target_chembl_id = $target_chembl_id,
    r.uniprot_accession = $uniprot_accession,
    r.action_type = $action_type,
    r.mechanism = $mechanism,
    r.direct_interaction = true,
    r.references_json = $references_json,
    r.raw_mechanism_json = $raw_mechanism_json,
    r.retrieved_at = $retrieved_at,
    r.evidence_status = 'source_backed'

RETURN count(r) AS total
"""


def inspect(tx, records, apply=False):
    ready = 0
    skipped = 0

    for r in records:
        params = {
            **r,
            "gene": r["gene"].upper(),
            "drug": r["biolens_drug_name"],
            "references_json": json.dumps(r["references"]),
            "raw_mechanism_json": json.dumps(
                r["raw_mechanism"]
            )
        }

        result = tx.run(
            MATCH_QUERY,
            gene=params["gene"],
            drug=params["drug"]
        ).single()

        if (
            result["gene_matches"] != 1
            or result["drug_matches"] != 1
        ):
            skipped += 1

            print(
                f"SKIP: {params['gene']} -> "
                f"{params['drug']} | "
                f"gene matches={result['gene_matches']} | "
                f"drug matches={result['drug_matches']}"
            )
            continue

        gp = result["gene_properties"][0]
        dp = result["drug_properties"][0]

        if (
            gp.get("uniprot_accession")
            and gp["uniprot_accession"]
            != r["uniprot_accession"]
        ) or (
            dp.get("chembl_id")
            and dp["chembl_id"]
            != r["molecule_chembl_id"]
        ):
            skipped += 1
            print(
                f"SKIP: identifier conflict "
                f"{params['gene']} -> {params['drug']}"
            )
            continue

        ready += 1

        if apply:
            total = tx.run(
                WRITE_QUERY, **params
            ).single()["total"]

            if total != 1:
                raise RuntimeError("Unexpected write count")

        print(
            f"{'UPSERT' if apply else 'READY'}: "
            f"{params['gene']} -> {params['drug']}"
        )

    return ready, skipped


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence_file")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    with open(args.evidence_file) as f:
        records = validate(json.load(f))

    driver = GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(
            os.environ["NEO4J_USER"],
            os.environ["NEO4J_PASSWORD"]
        )
    )

    try:
        with driver.session(database="biolens") as session:
            if args.apply:
                ready, skipped = session.execute_write(
                    inspect, records, True
                )
            else:
                ready, skipped = session.execute_read(
                    inspect, records, False
                )

            print("\n========== EVIDENCE SUMMARY ==========")
            print("Mode:", "APPLY" if args.apply else "DRY RUN")
            print("Records validated:", len(records))
            print("Ready:", ready)
            print("Skipped:", skipped)
            print("Records upserted:", ready if args.apply else 0)

            for rel in [
                "TARGETED_BY",
                "VERIFIED_TARGETED_BY"
            ]:
                total = session.run(
                    f"MATCH ()-[r:{rel}]->() "
                    "RETURN count(r) AS total"
                ).single()["total"]

                print(f"{rel}: {total}")

    finally:
        driver.close()


if __name__ == "__main__":
    main()
