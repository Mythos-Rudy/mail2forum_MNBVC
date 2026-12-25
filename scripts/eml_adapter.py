"""Dependency-free EML input helpers. Call before grouping messages into threads."""
import base64
import hashlib
import json
import re
from collections import defaultdict
from email import policy
from email.parser import BytesHeaderParser


def read_headers(stream):
    """Read a binary EML header without consuming the first line of the body."""
    lines = []
    for line in stream:
        # Even a whitespace-only line may continue a folded field.
        if line in (b"\r\n", b"\n"):
            break
        lines.append(line)
    return BytesHeaderParser(policy=policy.default).parsebytes(b"".join(lines))


def calendar_text(text):
    """Render NUL-bearing UID values safely; keep raw MIME bytes for identity.

    Return (display_text, number_of_encoded_uids). Do not treat arbitrary
    binary input as a calendar or silently delete NULs from other fields.
    """
    if "\x00" not in text:
        return text, 0
    unfolded = re.sub(r"\r?\n[ \t]", "", text)
    lines = re.split(r"\r?\n", unfolded)
    if not {"BEGIN:VCALENDAR", "END:VCALENDAR"}.issubset(
        line.upper() for line in lines
    ):
        raise ValueError("invalid_calendar")
    count = 0
    for index, line in enumerate(lines):
        if "\x00" not in line:
            continue
        key, sep, value = line.partition(":")
        if not sep or key.upper() != "UID" or "\x00" in key:
            raise ValueError("nul_outside_uid")
        # Reversible for the decoded value, including the positions of NULs.
        encoded = base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii")
        lines[index] = key + ":x-nul-base64-" + encoded
        count += 1
    return "\r\n".join(lines), count


def variant_digest(row):
    """Fingerprint content, including raw attachment hashes, before quote removal."""
    content = {
        k: row[k] for k in ("author", "date", "topic", "to", "cc", "bcc", "refs")
    }
    content["text"] = row["text"].replace("\r\n", "\n").replace("\r", "\n")
    content["parts"] = [
        (p["sha"], p["mime"], p["name"], p["inline"], p["cid"])
        for p in row["parts"]
    ]
    encoded = json.dumps(content, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def resolve_message_ids(rows):
    """Return (records by key, removed source pairs, ambiguous Message-IDs).

    A unique source path 'fn' is required per physical input. A bare reference
    to a conflicting ID must not resolve to an arbitrary variant. Use the keys
    returned here when deriving stable mail IDs and attachment entity IDs.
    """
    groups = defaultdict(list)
    records = {}
    removed = []
    conflicts = set()

    def save(key, row):
        if key in records:
            raise ValueError("ambiguous input key or duplicate source path")
        records[key] = row

    for row in rows:
        if row["mid"]:
            groups[row["mid"]].append(row)
        else:
            save("path:" + row["fn"], row)

    for mid, copies in groups.items():
        if len(copies) == 1:
            save(mid, copies[0])
            continue
        variants = {}
        for row in sorted(copies, key=lambda r: r["fn"]):
            digest = variant_digest(row)
            if digest in variants:
                removed.append((row["fn"], variants[digest]["fn"]))
            else:
                variants[digest] = row
        if len(variants) == 1:
            save(mid, next(iter(variants.values())))
        else:
            conflicts.add(mid)
            for digest, row in variants.items():
                save(mid + "#variant-" + digest, row)
    return records, removed, conflicts
