"""Platform configuration checks: verdict rules come from the ConfigMap, the ConfigMap matches
config/verdict.yaml, readiness probes fail when a service cannot serve, and the Ingress strips /api.
"""

import glob
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from services.common.config import get_settings
from services.verdict.config_loader import load_verdict_config


def _k8s_docs() -> dict[tuple[str, str], dict[str, Any]]:
    docs: dict[tuple[str, str], dict[str, Any]] = {}
    for path in sorted(glob.glob("k8s/*.yaml")):
        for doc in yaml.safe_load_all(Path(path).read_text(encoding="utf-8")):
            if doc:
                docs[(doc["kind"], doc["metadata"]["name"])] = doc
    return docs


def test_verdict_configmap_matches_config_file() -> None:
    """Run `python scripts/sync_verdict_configmap.py` if this fails."""
    cm = _k8s_docs()[("ConfigMap", "verdict-config")]["data"]["verdict.yaml"]
    source = Path("config/verdict.yaml").read_text(encoding="utf-8")
    assert yaml.safe_load(cm) == yaml.safe_load(source)


def test_verdict_rules_are_mounted_where_verdicts_are_computed() -> None:
    docs = _k8s_docs()
    assert docs[("ConfigMap", "app-config")]["data"]["VERDICT_CONFIG_PATH"] == (
        "/etc/verdict/verdict.yaml"
    )
    for key in [
        ("Deployment", "verdict"),
        ("Deployment", "gateway"),
        ("Deployment", "orchestrator"),
        ("Job", "eval-job"),
    ]:
        spec = docs[key]["spec"]["template"]["spec"]
        vols = {v["name"]: v for v in spec.get("volumes", [])}
        assert vols["verdict-rules"]["configMap"]["name"] == "verdict-config", key
        mounts = [m for c in spec["containers"] for m in c.get("volumeMounts", [])]
        assert any(m["mountPath"] == "/etc/verdict" for m in mounts), key


def test_rules_load_from_configured_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rules = yaml.safe_load(Path("config/verdict.yaml").read_text(encoding="utf-8"))
    rules["thresholds"]["T_go"] = 73.0
    mounted = tmp_path / "verdict.yaml"
    mounted.write_text(yaml.safe_dump(rules), encoding="utf-8")
    monkeypatch.setenv("VERDICT_CONFIG_PATH", str(mounted))
    get_settings.cache_clear()
    assert load_verdict_config().t_go == 73.0  # no explicit path: the mounted file is used


def test_verdict_not_ready_without_rules_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from services.verdict.app import app

    client = TestClient(app)
    assert client.get("/ready").status_code == 200
    monkeypatch.setenv("VERDICT_CONFIG_PATH", str(tmp_path / "missing.yaml"))
    get_settings.cache_clear()
    resp = client.get("/ready")
    assert resp.status_code == 503  # never serve verdicts from built-in defaults


def test_readiness_returns_503_when_database_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.kb.app as kb

    monkeypatch.setattr(kb, "check_db_ready", lambda: False)
    assert TestClient(kb.app).get("/ready").status_code == 503


def test_ingress_strips_api_prefix_for_gateway() -> None:
    ing = _k8s_docs()[("Ingress", "idea-validator-api")]
    assert ing["metadata"]["annotations"]["nginx.ingress.kubernetes.io/rewrite-target"] == "/$2"
    path = ing["spec"]["rules"][0]["http"]["paths"][0]
    assert path["path"] == "/api(/|$)(.*)"
    assert path["backend"]["service"]["name"] == "gateway"


def _ci_services() -> list[str]:
    workflow = yaml.safe_load(Path(".github/workflows/pr-checks.yml").read_text(encoding="utf-8"))
    return workflow["jobs"]["docker-build-and-scan"]["strategy"]["matrix"]["service"]


def test_every_service_image_is_built_scanned_and_delivered() -> None:
    built = {p.parent.name for p in Path("services").glob("*/Dockerfile")}
    assert set(_ci_services()) == built
    jenkins = Path("Jenkinsfile").read_text(encoding="utf-8")
    deploy = Path("scripts/deploy_minikube.sh").read_text(encoding="utf-8")
    for name in built:
        assert name in jenkins and name in deploy, name


def test_agent_modules_are_their_own_deployments_and_use_m5_for_the_model() -> None:
    docs = _k8s_docs()
    config = docs[("ConfigMap", "app-config")]["data"]
    agents = {"ideation": "IDEATION_SERVICE_URL", "validators": "VALIDATORS_SERVICE_URL"}
    for name, key in agents.items():
        assert ("Deployment", name) in docs and ("Service", name) in docs
        port = docs[("Service", name)]["spec"]["ports"][0]["port"]
        assert config[key] == f"http://{name}:{port}"
    # Only M5 has internet egress, so the other pods must send model calls to it
    assert config["LLM_BASE_URL"] == "http://tools:8003/llm"
    assert config["LLM_UPSTREAM_BASE_URL"].startswith("https://")
    egress = {
        d["spec"]["podSelector"].get("matchLabels", {}).get("role")
        for (kind, _), d in docs.items()
        if kind == "NetworkPolicy"
        and any("ipBlock" in to for rule in d["spec"].get("egress", []) for to in rule["to"])
    }
    assert egress == {"egress-tools", "model-import"}


# What each image runs, including the lazy imports its commands reach
_IMAGE_MODULES = {
    name: [f"services.{name}.app"]
    for name in (
        "agentops analyst critic gateway ideation kb orchestrator scorer tools validators verdict"
    ).split()
}
_IMAGE_MODULES["orchestrator"] += ["jobs.ingestion.snapshot_kb", "services.orchestrator.executor"]
_IMAGE_MODULES["scouts"] = [
    "services.scouts.cli",
    "jobs.ingestion.pipeline",
    "services.analyst.analyzer",
    "services.agentops.tracker",
]


@pytest.mark.parametrize("service", sorted(_IMAGE_MODULES))
def test_image_contains_every_module_it_imports(service: str, tmp_path: Path) -> None:
    """Import the entry points using only the files the Dockerfile copies."""
    dockerfile = Path(f"services/{service}/Dockerfile").read_text(encoding="utf-8")
    for source, target in re.findall(r"^COPY (?!--from)(\S+) (\S+)$", dockerfile, re.M):
        src = Path(source)
        dst = tmp_path / (source if target in {".", "./"} else target)
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, dst)
    code = "import sys; sys.path.insert(0, '.'); " + "; ".join(
        f"import {module}" for module in _IMAGE_MODULES[service]
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-c", code], cwd=tmp_path, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
