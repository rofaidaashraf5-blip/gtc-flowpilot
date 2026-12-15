"""The n8n exports are importable workflow JSON, not pseudo-code.

These tests check structure: the seven expected files, real node types, unique
names and ids, connections that point at nodes that exist, and the settings an
n8n import requires.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

N8N_DIR = Path(__file__).resolve().parent.parent / "n8n"
EXPECTED = {
    "01_application_submission.json",
    "02_ai_analysis.json",
    "03_review_routing.json",
    "04_status_communication.json",
    "05_assignment_monitoring.json",
    "06_inactive_student_detection.json",
    "07_weekly_reporting.json",
}
KNOWN_TYPES = {
    "n8n-nodes-base.webhook",
    "n8n-nodes-base.scheduleTrigger",
    "n8n-nodes-base.code",
    "n8n-nodes-base.httpRequest",
    "n8n-nodes-base.if",
    "n8n-nodes-base.switch",
    "n8n-nodes-base.splitInBatches",
    "n8n-nodes-base.googleSheets",
    "n8n-nodes-base.gmail",
    "n8n-nodes-base.noOp",
}


def workflow_files() -> list[Path]:
    return sorted(N8N_DIR.glob("*.json"))


def test_seven_workflows_exist() -> None:
    assert {path.name for path in workflow_files()} == EXPECTED


@pytest.mark.parametrize("path", workflow_files(), ids=lambda path: path.name)
def test_workflow_structure(path: Path) -> None:
    workflow = json.loads(path.read_text(encoding="utf-8"))
    for key in ("name", "nodes", "connections", "settings", "pinData", "versionId", "active"):
        assert key in workflow, f"{path.name} is missing {key}"
    assert workflow["settings"]["executionOrder"] == "v1"
    assert workflow["active"] is False
    assert workflow["nodes"], "a workflow needs at least one node"

    names = [node["name"] for node in workflow["nodes"]]
    ids = [node["id"] for node in workflow["nodes"]]
    assert len(names) == len(set(names)), "node names must be unique"
    assert len(ids) == len(set(ids)), "node ids must be unique"

    for node in workflow["nodes"]:
        assert node["type"] in KNOWN_TYPES, f"unknown node type {node['type']}"
        assert isinstance(node["typeVersion"], (int, float))
        assert len(node["position"]) == 2
        assert isinstance(node["parameters"], dict)

    for source, outputs in workflow["connections"].items():
        assert source in names, f"connection from unknown node {source}"
        for branch in outputs["main"]:
            for target in branch:
                assert target["node"] in names, f"connection to unknown node {target['node']}"
                assert target["type"] == "main"


def test_workflows_cover_the_seven_required_steps() -> None:
    names = " ".join(json.loads(path.read_text())["name"].lower() for path in workflow_files())
    for fragment in (
        "application submission",
        "ai application analysis",
        "review routing",
        "status communication",
        "assignment monitoring",
        "inactive student detection",
        "weekly reporting",
    ):
        assert fragment in names


def test_every_workflow_uses_environment_variables_for_secrets() -> None:
    for path in workflow_files():
        text = path.read_text(encoding="utf-8")
        assert "$env.FLOWPILOT_API_BASE_URL" in text
        for marker in ("sk-", "Bearer ", "ghp_", "xoxb-"):
            assert marker not in text, f"{path.name} appears to embed a secret"
