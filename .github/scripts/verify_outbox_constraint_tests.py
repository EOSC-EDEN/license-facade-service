from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

EXPECTED = {
    "test_db_constraint_processing_requires_lease_owner",
    "test_db_constraint_published_requires_linkage",
    "test_db_constraint_published_at_only_when_published",
    "test_db_constraint_error_fields_co_consistent",
}


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: verify_outbox_constraint_tests.py JUNIT_XML", file=sys.stderr)
        return 2

    root = ET.parse(Path(sys.argv[1])).getroot()
    cases = root.findall(".//testcase")
    counts = Counter(case.attrib.get("name", "") for case in cases)
    failures: list[str] = []

    for name in sorted(EXPECTED):
        matching = [case for case in cases if case.attrib.get("name") == name]
        if counts[name] != 1:
            failures.append(f"{name}: expected exactly one result, found {counts[name]}")
            continue
        case = matching[0]
        if case.find("skipped") is not None:
            failures.append(f"{name}: skipped")
        elif case.find("failure") is not None or case.find("error") is not None:
            failures.append(f"{name}: failed")

    if failures:
        print("Outbox constraint test verification failed:", file=sys.stderr)
        for failure in failures:
            print(f"- {failure}", file=sys.stderr)
        return 1

    print(f"Verified all {len(EXPECTED)} outbox constraint tests passed exactly once.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
