import json
from hashlib import sha256


def content_sha256(batch, items):
    rows = sorted(
        (
            {"key": item["beneficiary_id"], "destination": item["beneficiary_id"], "amount_cents": item["amount_cents"]}
            for item in items
        ),
        key=lambda row: row["key"],
    )
    envelope = {
        "batch_id": batch["id"], "company_id": batch["company_id"], "version": batch["version"], "rows": rows,
    }
    canonical = json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(canonical.encode("utf-8")).hexdigest()
