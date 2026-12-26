"""Retrieve source-backed mechanisms for existing BioLens drugs."""

import json
import os
import sys

from neo4j import GraphDatabase
from chembl import fetch, normalize_mechanism


def existing_drugs():
    driver = GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(
            os.environ["NEO4J_USER"],
            os.environ["NEO4J_PASSWORD"]
        )
    )

    try:
        with driver.session(database="biolens") as session:
            return [
                row["name"]
                for row in session.run("""
                    MATCH (d:Drug)
                    WHERE d.name IS NOT NULL
                    RETURN DISTINCT d.name AS name
                    ORDER BY name
                """)
            ]
    finally:
        driver.close()


def find_molecule(name):
    result = fetch(
        "molecule",
        {
            "pref_name__iexact": name,
            "limit": 100
        }
    )

    matches = [
        item for item in result.get("molecules", [])
        if (item.get("pref_name") or "").casefold()
        == name.casefold()
    ]

    if len(matches) != 1:
        return None

    return matches[0]["molecule_chembl_id"]


def get_mechanisms(molecule_id):
    offset = 0

    while True:
        result = fetch(
            "mechanism",
            {
                "molecule_chembl_id": molecule_id,
                "limit": 100,
                "offset": offset
            }
        )

        rows = result.get("mechanisms", [])
        yield from rows

        if not result.get("page_meta", {}).get("next"):
            break

        if not rows:
            raise RuntimeError("Unexpected empty page")

        offset += len(rows)


def main():
    drugs = existing_drugs()
    accepted = []
    unmatched = []
    failed = []
    seen = set()

    for index, drug in enumerate(drugs, 1):
        print(
            f"[{index}/{len(drugs)}] {drug}",
            file=sys.stderr,
            flush=True
        )

        try:
            molecule_id = find_molecule(drug)

            if not molecule_id:
                unmatched.append(drug)
                print("  No unique exact match", file=sys.stderr)
                continue

            count = 0

            for record in get_mechanisms(molecule_id):
                normalized = normalize_mechanism(record)

                if not normalized:
                    continue

                key = normalized["mechanism_id"]

                if key in seen:
                    continue

                normalized["biolens_drug_name"] = drug
                seen.add(key)
                accepted.append(normalized)
                count += 1

            print(
                f"  Accepted: {count}",
                file=sys.stderr,
                flush=True
            )

        except Exception as exc:
            failed.append({
                "drug": drug,
                "error": str(exc)
            })

            print(
                f"  ERROR: {exc}",
                file=sys.stderr,
                flush=True
            )

    report = {
        "source": "ChEMBL",
        "drugs_scanned": len(drugs),
        "records_accepted": len(accepted),
        "unmatched_drugs": unmatched,
        "failed_drugs": failed,
        "database_writes": 0,
        "records": accepted
    }

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
