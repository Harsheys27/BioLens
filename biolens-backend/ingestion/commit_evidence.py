"""Transactional ChEMBL evidence import."""

import argparse
import json
import os

from neo4j import GraphDatabase
from evidence_writer import validate

HOLD = {"Levodopa", "Erenumab"}


def count_rel(tx, relationship):
    return tx.run(
        """
        MATCH ()-[r]->()
        WHERE type(r) = $relationship
        RETURN count(r) AS total
        """,
        relationship=relationship
    ).single()["total"]


def import_evidence(tx, records, apply):

    legacy_before = count_rel(tx, "TARGETED_BY")
    created_genes = set()
    processed = 0

    if legacy_before != 3731:
        raise RuntimeError("Unexpected legacy relationship count")

    for r in records:

        gene = r["gene"].upper()
        drug = r["biolens_drug_name"]
        accession = r["uniprot_accession"]
        chembl_id = r["molecule_chembl_id"]

        if drug in HOLD:
            print(f"HOLD: {gene} -> {drug}")
            continue

        genes = tx.run(
            """
            MATCH (g:Gene)
            WHERE toUpper(g.name) = $gene
               OR g.uniprot_accession = $accession
            RETURN elementId(g) AS id,
                   properties(g) AS props
            """,
            gene=gene,
            accession=accession
        ).data()

        drugs = tx.run(
            """
            MATCH (d:Drug)
            WHERE toLower(d.name) = toLower($drug)
               OR d.chembl_id = $chembl_id
            RETURN elementId(d) AS id,
                   properties(d) AS props
            """,
            drug=drug,
            chembl_id=chembl_id
        ).data()

        if len(genes) > 1 or len(drugs) != 1:
            raise RuntimeError(
                f"Ambiguous identity: {gene} -> {drug}"
            )

        dp = drugs[0]["props"]

        if dp["name"].casefold() != drug.casefold():
            raise RuntimeError("Drug name conflict")

        if dp.get("chembl_id") not in (None, chembl_id):
            raise RuntimeError("ChEMBL identifier conflict")

        if genes:
            gp = genes[0]["props"]

            if gp["name"].upper() != gene:
                raise RuntimeError("Gene name conflict")

            if gp.get("uniprot_accession") not in (
                None, accession
            ):
                raise RuntimeError("UniProt identifier conflict")

        else:
            created_genes.add(gene)

        print(
            f"{'IMPORT' if apply else 'PREVIEW'}: "
            f"{gene} -> {drug}"
            f" | {'existing gene' if genes else 'new gene'}"
        )

        if apply:

            if genes:
                gene_id = genes[0]["id"]
            else:
                gene_id = tx.run(
                    """
                    CREATE (g:Gene {
                        name: $gene,
                        uniprot_accession: $accession,
                        organism: 'Homo sapiens',
                        identity_source: 'ChEMBL'
                    })
                    RETURN elementId(g) AS id
                    """,
                    gene=gene,
                    accession=accession
                ).single()["id"]

            result = tx.run(
                """
                MATCH (g:Gene)
                WHERE elementId(g) = $gene_id

                MATCH (d:Drug)
                WHERE elementId(d) = $drug_id

                MERGE (g)-[r:VERIFIED_TARGETED_BY {
                    source: 'ChEMBL',
                    mechanism_id: $mechanism_id
                }]->(d)

                SET r += $metadata

                RETURN count(r) AS total
                """,
                gene_id=gene_id,
                drug_id=drugs[0]["id"],
                mechanism_id=r["mechanism_id"],
                metadata={
                    "gene_symbol": gene,
                    "uniprot_accession": accession,
                    "molecule_chembl_id": chembl_id,
                    "target_chembl_id": r["target_chembl_id"],
                    "action_type": r["action_type"],
                    "mechanism": r["mechanism"],
                    "direct_interaction": True,
                    "organism": "Homo sapiens",
                    "references_json": json.dumps(
                        r["references"]
                    ),
                    "raw_mechanism_json": json.dumps(
                        r["raw_mechanism"]
                    ),
                    "retrieved_at": r["retrieved_at"],
                    "evidence_status": "source_backed",
                    "identity_mapping": (
                        "existing_name_match"
                        if genes else "source_created"
                    )
                }
            ).single()

            if result["total"] != 1:
                raise RuntimeError("Unexpected write count")

        processed += 1

    legacy_after = count_rel(tx, "TARGETED_BY")
    verified = count_rel(tx, "VERIFIED_TARGETED_BY")

    if legacy_before != legacy_after:
        raise RuntimeError("Legacy relationship count changed")

    if processed != 28:
        raise RuntimeError("Unexpected import size")

    if apply and verified != 28:
        raise RuntimeError("Unexpected verified relationship count")

    return {
        "mode": "APPLY" if apply else "DRY RUN",
        "mechanisms_processed": processed,
        "mechanisms_held": 2,
        "new_gene_nodes": len(created_genes),
        "legacy_relationships": legacy_after,
        "source_backed_relationships": verified
    }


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

            execute = (
                session.execute_write
                if args.apply
                else session.execute_read
            )

            summary = execute(
                import_evidence,
                records,
                args.apply
            )

            print("\n========== FINAL SUMMARY ==========")
            print(json.dumps(summary, indent=2))

    finally:
        driver.close()


if __name__ == "__main__":
    main()
