"""Platform configuration checks: verdict rules come from the ConfigMap, the ConfigMap matches
config/verdict.yaml, readiness probes fail when a service cannot serve, and the Ingress strips /api.
"""

import glob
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
