"""Tests for the local presentation web UI."""

from __future__ import annotations

import json

import pytest

from comsol_agent.cli.config import Config
from comsol_agent.web.demo_case import build_demo_case, list_demo_cases
from comsol_agent.web.runtime import WebSession, WebSessionManager
from comsol_agent.web.strict_bearing import (
    StrictBearingParameters,
    StrictBearingRequestError,
    parse_strict_bearing_changes,
    resolve_strict_bearing_parameters,
)


@pytest.mark.asyncio
async def test_agent_loop_emits_tool_result_callback():
    from collections.abc import AsyncIterator
    from typing import Any

    from comsol_agent.agent.loop import AgentLoop
    from comsol_agent.agent.tool_registry import register_sync
    from comsol_agent.llm.base import LLMProvider, LLMResponse, ToolCall, ToolDefinition

    register_sync(
        name="web_callback_probe",
        description="Web callback test tool",
        parameters={"type": "object", "properties": {}},
        handler=lambda: {"success": True, "value": 7},
    )

    class CallbackProvider(LLMProvider):
        def __init__(self):
            super().__init__(model="fake")
            self.calls = 0

        async def generate(
            self,
            messages: list[dict[str, Any]],
            tools: list[ToolDefinition] | None = None,
            **kwargs: Any,
        ) -> LLMResponse:
            self.calls += 1
            if self.calls == 1:
                return LLMResponse(
                    tool_calls=[ToolCall(id="probe", name="web_callback_probe", arguments={})]
                )
            return LLMResponse(text="done")

        async def generate_stream(
            self,
            messages: list[dict[str, Any]],
            tools: list[ToolDefinition] | None = None,
            **kwargs: Any,
        ) -> AsyncIterator[str]:
            if False:
                yield ""

        def count_tokens(self, messages: list[dict[str, Any]]) -> int:
            return 1

    results: list[tuple[str, str, bool]] = []
    agent = AgentLoop(
        CallbackProvider(),
        Config(),
        on_tool_result=lambda name, output, failed: results.append((name, output, failed)),
    )

    assert await agent.run("run probe") == "done"
    assert results[0][0] == "web_callback_probe"
    assert '"value": 7' in results[0][1]
    assert results[0][2] is False


def test_demo_case_does_not_fabricate_deleted_repository_artifacts():
    case = build_demo_case()

    assert case["available"] is False
    assert case["artifacts"] == []
    assert case["roller_loads"] == []
    assert case["code"] == ""


def test_showcase_exposes_multiple_verified_bearing_parameter_cases():
    cases = list_demo_cases()

    assert {item["id"] for item in cases} == {
        "cylindrical_12",
        "cylindrical_off15_1n",
        "tapered_baseline",
        "tapered_contact18",
        "deep_groove_2um",
    }
    assert not any(item["available"] for item in cases)
    baseline = build_demo_case("tapered_baseline")
    variant = build_demo_case("tapered_contact18")
    assert baseline["family"] == variant["family"] == "tapered_roller"
    assert baseline["metrics"][0]["value"] == "17.3558°"
    assert variant["metrics"][0]["value"] == "18°"
    assert baseline["code"] == variant["code"] == ""
    assert baseline["summary"] == {}
    cylindrical_variant = build_demo_case("cylindrical_off15_1n")
    assert cylindrical_variant["available"] is False
    assert cylindrical_variant["metrics"][0]["value"] == "15°"
    assert cylindrical_variant["roller_loads"] == []


@pytest.mark.asyncio
async def test_demo_stream_reports_deleted_artifacts_without_llm_or_comsol(monkeypatch):
    monkeypatch.setenv("COMSOL_AGENT_WEB_DEMO_DELAY", "0")
    manager = WebSessionManager(Config())
    events = [
        event
        async for event in manager.stream(
            "demo requirement",
            mode="demo",
        )
    ]

    assert events[0]["type"] == "session"
    assert events[-1]["type"] == "error"
    assert events[-1]["error_type"] == "RuntimeError"
    assert "runtime_smoke" in events[-1]["message"]
    json.dumps(events, ensure_ascii=False)


def test_web_health_and_demo_routes(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from comsol_agent.web.app import app

    client = TestClient(app)
    health = client.get("/api/health")
    demo = client.get("/api/demo")
    demos = client.get("/api/demos")
    tapered = client.get("/api/demo", params={"case_id": "tapered_contact18"})

    assert health.status_code == 200
    assert health.json()["demo_available"] is False
    assert demo.status_code == 200
    assert "12 个滚子" in demo.json()["requirement"]
    assert demos.status_code == 200
    assert len(demos.json()["items"]) == 5
    assert tapered.status_code == 200
    assert tapered.json()["id"] == "tapered_contact18"
    assert tapered.json()["available"] is False


def test_web_rejects_unknown_mode():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from comsol_agent.web.app import app

    response = TestClient(app).post(
        "/api/chat",
        json={"requirement": "test", "mode": "unknown"},
    )

    assert response.status_code == 422


def test_strict_bearing_natural_language_controls_all_runner_parameters():
    requirement = (
        "建立圆柱滚子轴承：滚子数量 10 个，轴承内径 50 mm，轴承外径 100 mm，"
        "轴承宽度 22 mm，滚子直径 10 mm，滚子长度 20 mm，节圆半径 38 mm，"
        "内滚道外半径 33 mm，外滚道内半径 43 mm，保持架内半径 33.2 mm，"
        "保持架外半径 42.8 mm，保持架兜孔间隙 0.25 mm，周向相位偏置 7.5°，"
        "径向载荷 2 kN，方向 +Y。"
    )

    params, explicit, derived = resolve_strict_bearing_parameters(requirement)

    assert derived == []
    assert set(explicit) == set(StrictBearingParameters.__dataclass_fields__)
    assert params.target_load_n == 2000.0
    assert params.load_axis == "y"
    assert params.load_sign == 1
    assert params.roller_count == 10
    assert params.pitch_radius_mm == 38.0
    assert "--strict-target-load-n" in params.cli_args()
    assert "--strict-cage-outer-radius-mm" in params.cli_args()


def test_strict_bearing_derives_contact_geometry_and_rejects_conflicts():
    params, explicit, derived = resolve_strict_bearing_parameters(
        "圆柱滚子轴承，滚子直径改为 10 mm，节圆半径改为 32 mm，径向载荷 5 N，方向 -X"
    )

    assert explicit["roller_diameter_mm"] == 10.0
    assert params.inner_race_outer_radius_mm == 27.0
    assert params.outer_race_inner_radius_mm == 37.0
    assert params.cage_inner_radius_mm == 27.2
    assert params.cage_outer_radius_mm == 36.8
    assert params.load_sign == -1
    assert len(derived) == 4

    with pytest.raises(StrictBearingRequestError) as caught:
        resolve_strict_bearing_parameters(
            "圆柱滚子轴承，节圆半径 32 mm，滚子直径 10 mm，内滚道外半径 28 mm"
        )
    assert any("内滚道外半径应为 27" in item for item in caught.value.errors)


def test_strict_bearing_parser_supports_pitch_diameter_and_short_followup():
    changes = parse_strict_bearing_changes("节圆直径: 62[mm]，12 个滚子，径向载荷: 1[N]，沿 -Y")

    assert changes == {
        "target_load_n": 1.0,
        "roller_count": 12,
        "pitch_radius_mm": 31.0,
        "load_axis": "y",
        "load_sign": -1,
    }


@pytest.mark.asyncio
async def test_live_cylindrical_request_generates_strict_parameters_without_agent(monkeypatch):
    monkeypatch.setenv("COMSOL_AGENT_WEB_STRICT_DRY_RUN", "1")
    manager = WebSessionManager(Config())
    first = [
        event
        async for event in manager.stream(
            "圆柱滚子轴承，径向载荷 1 N，周向相位 15°，方向 +X",
            mode="live",
        )
    ]
    session_id = first[0]["session_id"]
    second = [
        event
        async for event in manager.stream(
            "把滚子直径改为 10 mm，节圆半径改为 32 mm",
            mode="live",
            session_id=session_id,
        )
    ]

    assert any(event["type"] == "parameters" for event in first)
    assert not any(event.get("stage") == "agent" for event in first)
    assert first[-1]["session"]["strict_parameters"]["target_load_n"] == 1.0
    assert second[-1]["session"]["strict_parameters"]["inner_race_outer_radius_mm"] == 27.0
    assert second[-1]["type"] == "complete"


def test_strict_bearing_preview_reports_geometry_errors():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from comsol_agent.web.app import app

    client = TestClient(app)
    good = client.post(
        "/api/strict-bearing/preview",
        json={"requirement": "圆柱滚子轴承，滚子直径 10 mm，节圆半径 32 mm，载荷 5 N"},
    )
    bad = client.post(
        "/api/strict-bearing/preview",
        json={"requirement": "圆柱滚子轴承，轴承内径 90 mm，轴承外径 80 mm"},
    )

    assert good.status_code == 200
    assert good.json()["parameters"]["outer_race_inner_radius_mm"] == 37.0
    assert bad.status_code == 422
    assert "内径必须小于外径" in bad.json()["detail"]["errors"]


def test_live_callbacks_capture_code_metrics_and_artifacts(tmp_path, monkeypatch):
    from types import SimpleNamespace

    manager = WebSessionManager(Config())
    session = WebSession(id="capture", mode="live")
    session.agent = SimpleNamespace(on_tool_call=None, on_tool_result=None)
    emitted = []
    monkeypatch.setattr(manager, "_is_allowed_path", lambda path: tmp_path in path.parents)
    image = tmp_path / "stress.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")

    def emit(event_type, **payload):
        emitted.append((event_type, payload))

    manager._attach_callbacks(session, emit)
    session.agent.on_tool_result(
        "simulation_read_template",
        json.dumps({"success": True, "template": {"java_code": "model.study().create('std1');"}}),
        False,
    )
    session.agent.on_tool_call("comsol_execute_java", {"java_code": "model.sol();"})
    session.agent.on_tool_result(
        "comsol_evaluate",
        json.dumps(
            {
                "success": True,
                "expression": "solid.mises/1[MPa]",
                "statistics": {"max": 250.21},
                "filepath": str(image),
            }
        ),
        False,
    )

    assert session.code == "model.study().create('std1');"
    assert session.metrics == [
        {
            "label": "solid.mises/1[MPa]",
            "value": "250.21 MPa",
            "expression": "solid.mises/1[MPa]",
            "unit": "MPa",
            "tone": "blue",
        }
    ]
    assert any(item.path == image for item in session.artifacts.values())
    assert any(event_type == "code" for event_type, _payload in emitted)
    assert any(event_type == "artifacts" for event_type, _payload in emitted)


def test_unnormalized_comsol_metric_is_not_displayed():
    manager = WebSessionManager(Config())
    session = WebSession(id="metric", mode="live")

    manager._capture_metric(
        session,
        "comsol_evaluate",
        {"success": True, "expression": "solid.disp", "statistics": {"max": 0.001}},
    )

    assert session.metrics == []
