"""Regenerate the `verdict-config` ConfigMap in k8s/01-configmap.yaml from config/verdict.yaml.

config/verdict.yaml stays the single source of truth for the verdict rules (weights, thresholds,
floors, gates, rubric/engine versions). After changing it, run:

    python scripts/sync_verdict_configmap.py
    kubectl apply -f k8s/01-configmap.yaml

Pods read the mounted file on every verdict, so no image rebuild is needed (allow ~1 minute for
the kubelet to refresh the mounted ConfigMap). A test fails if the two copies drift apart.
"""

import sys
from pathlib import Path

CONFIGMAP = Path("k8s/01-configmap.yaml")
SOURCE = Path("config/verdict.yaml")
MARKER = "  name: verdict-config\n"


def render(source_text: str) -> str:
    body = "".join(f"    {line}" if line.strip() else "\n" for line in source_text.splitlines(True))
    if not body.endswith("\n"):
        body += "\n"
    return (
        "# Verdict rules (M11), generated from config/verdict.yaml by\n"
        "# scripts/sync_verdict_configmap.py. Do not edit by hand. Mounted read-only at\n"
        "# /etc/verdict/verdict.yaml in the verdict, gateway and orchestrator pods\n"
        "# and the eval Job.\n"
        "apiVersion: v1\n"
        "kind: ConfigMap\n"
        "metadata:\n"
        "  name: verdict-config\n"
        "  namespace: idea-validator\n"
        "data:\n"
        "  verdict.yaml: |\n"
        f"{body}"
    )


def main() -> int:
    docs = CONFIGMAP.read_text(encoding="utf-8").split("\n---\n")
    idx = next((i for i, d in enumerate(docs) if MARKER in d), None)
    new_doc = render(SOURCE.read_text(encoding="utf-8")).rstrip("\n")
    if idx is None:
        docs.append(new_doc)
    else:
        docs[idx] = new_doc
    CONFIGMAP.write_text("\n---\n".join(d.rstrip("\n") for d in docs) + "\n", encoding="utf-8")
    print(f"Updated verdict-config in {CONFIGMAP} from {SOURCE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
