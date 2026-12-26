"""Source-backed ChEMBL mechanism ingestion."""

import json
import time
import urllib.request
import urllib.parse
from datetime import datetime, timezone
from functools import lru_cache

BASE_URL = "https://www.ebi.ac.uk/chembl/api/data"


def fetch(resource, params=None):
    url = f"{BASE_URL}/{resource}.json"

    if params:
        url += "?" + urllib.parse.urlencode(params)

    for attempt in range(3):
        try:
            request = urllib.request.Request(
                url,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "BioLens/1.0"
                }
            )

            with urllib.request.urlopen(
                request, timeout=45
            ) as response:
                return json.load(response)

        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


@lru_cache(maxsize=10000)
def get_target(target_id):
    return fetch(f"target/{target_id}")


@lru_cache(maxsize=10000)
def get_molecule(molecule_id):
    return fetch(f"molecule/{molecule_id}")


def normalize_mechanism(record):
    if record.get("direct_interaction") != 1:
        return None

    if record.get("molecular_mechanism") != 1:
        return None

    target_id = record.get("target_chembl_id")
    molecule_id = record.get("molecule_chembl_id")
    mechanism_id = record.get("mec_id")

    if not all([target_id, molecule_id, mechanism_id]):
        return None

    target = get_target(target_id)

    if target.get("organism") != "Homo sapiens":
        return None

    if target.get("target_type") != "SINGLE PROTEIN":
        return None

    components = target.get("target_components") or []

    if len(components) != 1:
        return None

    component = components[0]
    accession = component.get("accession")

    symbols = {
        item["component_synonym"].upper()
        for item in component.get(
            "target_component_synonyms", []
        )
        if item.get("syn_type") == "GENE_SYMBOL"
        and item.get("component_synonym")
    }

    if len(symbols) != 1 or not accession:
        return None

    molecule = get_molecule(molecule_id)
    drug_name = molecule.get("pref_name")

    if not drug_name:
        return None

    return {
        "gene": next(iter(symbols)),
        "drug": drug_name,
        "source": "ChEMBL",
        "mechanism_id": mechanism_id,
        "molecule_chembl_id": molecule_id,
        "target_chembl_id": target_id,
        "uniprot_accession": accession,
        "action_type": record.get("action_type"),
        "mechanism": record.get("mechanism_of_action"),
        "max_phase": record.get("max_phase"),
        "direct_interaction": True,
        "references": record.get("mechanism_refs") or [],
        "retrieved_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "raw_mechanism": record
    }


def collect_mechanisms(limit=20):
    result = fetch(
        "mechanism",
        {"limit": limit, "offset": 0}
    )

    accepted = []
    seen = set()

    for record in result.get("mechanisms", []):
        normalized = normalize_mechanism(record)

        if normalized:
            key = normalized["mechanism_id"]

            if key not in seen:
                accepted.append(normalized)
                seen.add(key)

    return accepted


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--limit", type=int, default=20
    )
    args = parser.parse_args()

    if not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100")

    records = collect_mechanisms(args.limit)

    print(json.dumps(records, indent=2))
    print("\n========== INGESTION SUMMARY ==========")
    print(f"Records requested: {args.limit}")
    print(f"Records accepted: {len(records)}")
    print("Database writes: 0")
