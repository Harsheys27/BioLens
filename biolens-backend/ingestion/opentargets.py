"""Open Targets disease-target evidence ingestion."""

import argparse
import json
import math
import re
import sys
import time
import urllib.request

from datetime import datetime, timezone

URL = "https://api.platform.opentargets.org/api/v4/graphql"

QUERY = """
query DiseaseTargets($id: String!, $index: Int!, $size: Int!) {
  disease(efoId: $id) {
    id
    name
    associatedTargets(page: {index: $index, size: $size}) {
      count
      rows {
        score
        target {
          id
          approvedSymbol
          approvedName
        }
        datatypeScores {
          id
          score
        }
      }
    }
  }
}
"""


def graphql(query, variables):

    payload = json.dumps({
        "query": query,
        "variables": variables
    }).encode()

    for attempt in range(3):

        try:
            request = urllib.request.Request(
                URL,
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "BioLens/1.0"
                }
            )

            with urllib.request.urlopen(
                request, timeout=45
            ) as response:
                result = json.load(response)

            if result.get("errors"):
                raise RuntimeError(
                    json.dumps(result["errors"])
                )

            return result["data"]

        except (OSError, ValueError):

            if attempt == 2:
                raise

            time.sleep(2 ** attempt)


def valid_score(value):
    return (
        isinstance(value, (float, int))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0 <= value <= 1
    )


def collect(disease_id, limit):

    records = []
    seen = set()
    page = 0
    page_size = min(limit, 50)
    available = None
    disease_name = None
    retrieved_at = datetime.now(timezone.utc).isoformat()

    while len(records) < limit:

        print(
            f"Fetching page {page + 1}...",
            file=sys.stderr,
            flush=True
        )

        data = graphql(QUERY, {
            "id": disease_id,
            "index": page,
            "size": page_size
        })

        disease = data.get("disease")

        if not disease:
            raise RuntimeError("Disease not found")

        if disease["id"] != disease_id:
            raise RuntimeError("Disease identifier mismatch")

        disease_name = disease["name"]
        associations = disease["associatedTargets"]

        if available is None:
            available = associations["count"]

        if available != associations["count"]:
            raise RuntimeError("Association count changed")

        rows = associations["rows"]

        if not rows:
            break

        for row in rows:

            target = row["target"]
            ensembl = target["id"]
            symbol = target["approvedSymbol"]

            if not re.fullmatch(r"ENSG\d+", ensembl):
                raise ValueError("Invalid Ensembl identifier")

            if not symbol:
                raise ValueError("Missing gene symbol")

            if not valid_score(row["score"]):
                raise ValueError("Invalid association score")

            if ensembl in seen:
                raise ValueError("Duplicate target identifier")

            for evidence in row["datatypeScores"]:
                if not valid_score(evidence["score"]):
                    raise ValueError("Invalid evidence score")

            seen.add(ensembl)

            records.append({
                "source": "Open Targets",
                "disease_id": disease_id,
                "disease_name": disease_name,
                "ensembl_id": ensembl,
                "gene_symbol": symbol,
                "gene_name": target["approvedName"],
                "association_score": row["score"],
                "datatype_scores": row["datatypeScores"],
                "retrieved_at": retrieved_at,
                "raw_association": row
            })

            if len(records) >= limit:
                break

        print(
            f"Collected {len(records)}/{limit}",
            file=sys.stderr,
            flush=True
        )

        page += 1

        if page * page_size >= available:
            break

    if len(records) != min(limit, available or 0):
        raise RuntimeError("Incomplete retrieval")

    return {
        "source": "Open Targets",
        "disease_id": disease_id,
        "disease_name": disease_name,
        "available_associations": available,
        "records_accepted": len(records),
        "retrieved_at": retrieved_at,
        "database_writes": 0,
        "records": records
    }


if __name__ == "__main__":

    parser = argparse.ArgumentParser()
    parser.add_argument("--disease", required=True)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()

    if not 1 <= args.limit <= 1000:
        parser.error("Limit must be between 1 and 1000")

    print(json.dumps(
        collect(args.disease, args.limit),
        indent=2
    ))
