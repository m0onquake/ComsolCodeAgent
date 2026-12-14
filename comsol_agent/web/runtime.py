"""Session and streaming adapters between FastAPI and the existing AgentLoop."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from comsol_agent.agent.loop import AgentLoop
from comsol_agent.agent.tools_bootstrap import register_all_tools
from comsol_agent.cli.config import Config, get_config_dir, load_config
from comsol_agent.llm.router import create_provider_from_plan, plan_route
from comsol_agent.memory.archive_store import ArchiveStore
from comsol_agent.memory.session_store import SessionStore
from comsol_agent.simulation.skills import seed_builtin_templates
from comsol_agent.tools.comsol.client import COMSOLClient
from comsol_agent.web.demo_case import DEMO_STAGES, PROJECT_ROOT, build_demo_case
from comsol_agent.web.strict_bearing import (
    StrictBearingParameters,
    StrictBearingRequestError,
    looks_like_strict_cylindrical_request,
    resolve_strict_bearing_parameters,
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _preview(value: Any, limit: int = 260) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass
class Artifact:
    id: str
    name: str
    kind: str
    path: Path

    def public(self, session_id: str) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "url": f"/api/artifacts/{session_id}/{self.id}",
            "size": self.path.stat().st_size if self.path.exists() else 0,
        }


@dataclass
class WebSession:
    id: str
    mode: str
    status: str = "idle"
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    response: str = ""
    code: str = ""
    metrics: list[dict[str, Any]] = field(default_factory=list)
    roller_loads: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    artifacts: dict[str, Artifact] = field(default_factory=dict)
    agent: AgentLoop | None = None
    strict_parameters: StrictBearingParameters | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def snapshot(self) -> dict[str, Any]:
        return {
            "session_id": self.id,
            "mode": self.mode,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "response": self.response,
            "code": self.code,
            "metrics": self.metrics,
            "roller_loads": self.roller_loads,
            "events": list(self.events),
            "artifacts": [item.public(self.id) for item in self.artifacts.values()],
            "strict_parameters": (
                self.strict_parameters.public() if self.strict_parameters is not None else None
            ),
        }


class WebSessionManager:
    """Own web sessions while delegating all live reasoning to AgentLoop."""

    def __init__(self, config: Config | None = None):
        self.config = config or load_config()
        self.sessions: dict[str, WebSession] = {}

    def get_or_create(self, session_id: str | None, mode: str) -> WebSession:
        if session_id and session_id in self.sessions:
            return self.sessions[session_id]
        session = WebSession(id=session_id or str(uuid4()), mode=mode)
        self.sessions[session.id] = session
        return session

    def get(self, session_id: str) -> WebSession:
        if session_id not in self.sessions:
            raise KeyError(session_id)
        return self.sessions[session_id]

    async def stream(
        self,
        requirement: str,
        *,
        mode: str,
        session_id: str | None = None,
        case_id: str | None = None,
    ):
        session = self.get_or_create(session_id, mode)
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        def emit(event_type: str, **payload: Any) -> None:
            event = {"type": event_type, "timestamp": _utc_now(), **payload}
            session.events.append(event)
            session.updated_at = event["timestamp"]
            queue.put_nowait(event)

        async def worker() -> None:
            async with session.lock:
                try:
                    session.status = "running"
                    emit("session", session_id=session.id, mode=mode, status="running")
                    if mode == "demo":
                        await self._run_demo(session, emit, case_id=case_id)
                    else:
                        await self._run_live(session, requirement, emit)
                    session.status = "completed"
                    emit("complete", session=session.snapshot())
                except Exception as exc:
                    session.status = "failed"
                    details = (
                        exc.errors if isinstance(exc, StrictBearingRequestError) else [str(exc)]
                    )
                    emit(
                        "error",
                        message=str(exc),
                        details=details,
                        error_type=exc.__class__.__name__,
                    )
                finally:
                    queue.put_nowait(None)

        task = asyncio.create_task(worker())
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield event
        finally:
            if task.done():
                task.result()

    async def _run_demo(
        self,
        session: WebSession,
        emit: Callable[..., None],
        *,
        case_id: str | None = None,
    ) -> None:
        case = build_demo_case(case_id)
        if not case["available"]:
            raise RuntimeError("演示案例产物不存在，请先生成 runtime_smoke 严格轴承案例。")
        delay = max(0.0, float(os.getenv("COMSOL_AGENT_WEB_DEMO_DELAY", "0.55")))
        session.code = case["code"]
        session.metrics = case["metrics"]
        session.roller_loads = case["roller_loads"]
        session.artifacts = {
            item["id"]: Artifact(item["id"], item["name"], item["kind"], item["path"])
            for item in case["artifacts"]
        }
        stages = case.get("stages") or DEMO_STAGES
        for index, (stage, title, detail) in enumerate(stages, start=1):
            emit(
                "stage",
                stage=stage,
                title=title,
                detail=detail,
                index=index,
                total=len(stages),
                status="running",
            )
            if delay:
                await asyncio.sleep(delay)
            emit("stage_result", stage=stage, title=title, status="passed")
            if stage == "codegen":
                emit("code", code=session.code)
            if stage in {"preload", "solve", "audit"}:
                emit(
                    "artifacts",
                    items=[item.public(session.id) for item in session.artifacts.values()],
                    metrics=session.metrics,
                    roller_loads=session.roller_loads,
                )
        session.response = case.get("response") or f"{case['title']} 已完成。"
        emit("response", text=session.response)

    async def _run_live(
        self,
        session: WebSession,
        requirement: str,
        emit: Callable[..., None],
    ) -> None:
        if not requirement.strip():
            raise ValueError("需求描述不能为空。")
        if looks_like_strict_cylindrical_request(
            requirement,
            continuing=session.strict_parameters is not None,
        ):
            await self._run_strict_cylindrical(session, requirement, emit)
            return
        if os.getenv("COMSOL_AGENT_WEB_AUTOSTART_COMSOL", "1") != "0":
            client = COMSOLClient.get_instance()
            if not client.is_running:
                emit(
                    "stage",
                    stage="runtime",
                    title="连接 COMSOL",
                    detail="正在启动本机 MPh/COMSOL 会话",
                    status="running",
                )
                try:
                    await asyncio.to_thread(
                        client.start,
                        version=self.config.comsol.version,
                        executable_path=self.config.comsol.executable_path,
                    )
                    emit("stage_result", stage="runtime", title="连接 COMSOL", status="passed")
                except Exception as exc:
                    emit("tool_result", name="comsol_start", failed=True, detail=str(exc))
        if session.agent is None:
            session.agent = self._build_agent(session, emit)
        else:
            self._attach_callbacks(session, emit)
        emit(
            "stage",
            stage="agent",
            title="Agent 执行",
            detail="进入自主规划与工具调用循环",
            status="running",
        )
        try:
            session.response = await session.agent.run(requirement)
        finally:
            # Keep completed COMSOL work visible even if a later LLM turn fails.
            self._collect_live_artifacts(session)
            self._emit_live_outputs(session, emit)
        emit("response", text=session.response)

    async def _run_strict_cylindrical(
        self,
        session: WebSession,
        requirement: str,
        emit: Callable[..., None],
    ) -> None:
        emit(
            "stage",
            stage="requirement",
            title="严格参数解析",
            detail="从自然语言提取全部圆柱滚子轴承运行参数",
            status="running",
        )
        try:
            params, explicit, derived = resolve_strict_bearing_parameters(
                requirement,
                previous=session.strict_parameters,
            )
        except StrictBearingRequestError:
            emit(
                "stage_result",
                stage="requirement",
                title="严格参数解析",
                status="failed",
            )
            raise
        session.strict_parameters = params
        emit(
            "parameters",
            title="严格运行参数",
            parameters=params.public(),
            explicit=explicit,
            derived=derived,
            detail=_preview({"explicit": explicit, "derived": derived}, limit=1200),
        )
        emit("stage_result", stage="requirement", title="严格参数解析", status="passed")

        run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        artifact_root = PROJECT_ROOT / "runtime_smoke" / "web_strict" / session.id / run_id
        archive_path = artifact_root / "archive.sqlite3"
        assembled_code = artifact_root / "segmented_generation" / "assembled_code.pyfrag"
        case_id = f"WEB-{session.id[:8]}-{run_id}"
        common = [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "run_agent_3d_bearing_full_demo.py"),
            "--require-free-generated-code",
            "--strict-case-id",
            case_id,
            "--strict-run-timeout-seconds",
            os.getenv("COMSOL_AGENT_WEB_STRICT_TIMEOUT", "900"),
            "--artifact-root",
            str(artifact_root),
            "--archive-path",
            str(archive_path),
            "--model-name",
            f"web_strict_{session.id[:8]}_{run_id}",
            "--cores",
            os.getenv("COMSOL_AGENT_WEB_COMSOL_CORES", "2"),
            *params.cli_args(),
        ]

        if os.getenv("COMSOL_AGENT_WEB_STRICT_DRY_RUN", "0") == "1":
            session.response = (
                "严格参数与几何关系校验通过；当前为 dry-run，"
                "未启动代码生成和 COMSOL。"
            )
            emit("tool_call", name="strict_bearing_command", arguments={"argv": common})
            emit("response", text=session.response)
            return

        emit(
            "stage",
            stage="codegen",
            title="分段生成 COMSOL 代码",
            detail="根据严格参数契约生成并静态校验四段模型代码",
            status="running",
        )
        generation_command = [*common, "--segmented-generation", "--skip-comsol"]
        try:
            await self._run_strict_process(
                generation_command,
                stage="codegen",
                emit=emit,
                timeout=float(os.getenv("COMSOL_AGENT_WEB_CODEGEN_TIMEOUT", "600")),
            )
        except StrictBearingRequestError:
            self._add_strict_diagnostic_artifacts(session, artifact_root)
            self._emit_live_outputs(session, emit)
            raise
        if not assembled_code.is_file():
            raise StrictBearingRequestError(
                "代码生成结束但未产生 assembled_code.pyfrag，请查看代码生成阶段日志。"
            )
        session.code = assembled_code.read_text(encoding="utf-8")
        emit("code", code=session.code)
        emit("stage_result", stage="codegen", title="分段生成 COMSOL 代码", status="passed")

        emit(
            "stage",
            stage="solve",
            title="本地 COMSOL 严格求解",
            detail="从空白模型执行接触建模、载荷延续、求解和物理审计",
            status="running",
        )
        solve_command = [
            *common,
            "--direct-fixture-run",
            "--segmented-code-path",
            str(assembled_code),
        ]
        try:
            await self._run_strict_process(
                solve_command,
                stage="solve",
                emit=emit,
                timeout=float(os.getenv("COMSOL_AGENT_WEB_SOLVE_TIMEOUT", "1200")),
            )
        except StrictBearingRequestError:
            self._add_strict_diagnostic_artifacts(session, artifact_root)
            self._emit_live_outputs(session, emit)
            raise
        summary_path = artifact_root / "direct_3d_bearing_summary.json"
        if not summary_path.is_file():
            raise StrictBearingRequestError("COMSOL 进程结束但没有生成严格审计摘要。")
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        strict = summary.get("strict_global_contact_solve") or {}
        audit = (summary.get("physical_contact_validation") or {}).get("final_audit") or {}
        if not strict.get("success") or not audit.get("success"):
            errors = (summary.get("physical_contact_validation") or {}).get("errors") or []
            self._add_strict_diagnostic_artifacts(session, artifact_root)
            self._emit_live_outputs(session, emit)
            emit(
                "stage_result",
                stage="solve",
                title="本地 COMSOL 严格求解",
                status="failed",
            )
            raise StrictBearingRequestError(
                "COMSOL 已完成，但严格物理审计未通过。",
                errors=[str(item) for item in errors] or ["请下载审计摘要检查失败门禁。"],
            )
        self._load_strict_outputs(session, artifact_root, summary_path, summary, audit)
        emit("stage_result", stage="solve", title="本地 COMSOL 严格求解", status="passed")
        self._emit_live_outputs(session, emit)
        session.response = (
            f"严格圆柱滚子轴承求解通过：{params.roller_count} 个滚子，"
            f"{params.load_sign:+d}{params.load_axis.upper()} 方向 {params.target_load_n:.6g} N，"
            f"周向相位 {params.roller_angular_offset_deg:.6g}°。全部几何与物理门禁通过。"
        )
        emit("response", text=session.response)

    @staticmethod
    async def _run_strict_process(
        command: list[str],
        *,
        stage: str,
        emit: Callable[..., None],
        timeout: float,
    ) -> None:
        emit("tool_call", name=f"strict_{stage}", arguments={"argv": command})
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=str(PROJECT_ROOT),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
        except TimeoutError as exc:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(process.wait(), timeout=10)
            except TimeoutError:
                os.killpg(process.pid, signal.SIGKILL)
                await process.wait()
            emit(
                "stage_result",
                stage=stage,
                title=f"strict_{stage}",
                status="failed",
            )
            raise StrictBearingRequestError(
                f"{stage} 阶段超过 {timeout:.0f} 秒，进程已停止。"
            ) from exc
        output = stdout.decode("utf-8", errors="replace") if stdout else ""
        if process.returncode != 0:
            tail = output[-6000:].strip()
            emit("tool_result", name=f"strict_{stage}", failed=True, detail=_preview(tail, 1200))
            emit(
                "stage_result",
                stage=stage,
                title=f"strict_{stage}",
                status="failed",
            )
            raise StrictBearingRequestError(
                f"{stage} 阶段执行失败（退出码 {process.returncode}）。",
                errors=[tail or "子进程没有返回错误文本"],
            )
        emit("tool_result", name=f"strict_{stage}", failed=False, detail=_preview(output[-3000:]))

    @staticmethod
    def _load_strict_outputs(
        session: WebSession,
        artifact_root: Path,
        summary_path: Path,
        summary: dict[str, Any],
        audit: dict[str, Any],
    ) -> None:
        native_plot = (summary.get("strict_global_contact_solve") or {}).get(
            "native_stress_plot"
        ) or summary.get("requested_stage_image") or {}
        native_path = Path(str(native_plot.get("filepath", "")))
        if not native_path.is_file():
            native_path = next(iter(artifact_root.glob("*_native_volume.png")), Path())
        candidates = (
            (
                "stress",
                "COMSOL 原生等效应力",
                "image",
                native_path,
            ),
            ("summary", "严格审计摘要", "json", summary_path),
            (
                "configured_mph",
                "求解前 COMSOL 模型",
                "mph",
                artifact_root / "strict_global_contact_configured.mph",
            ),
            (
                "solved_mph",
                "已求解 COMSOL 模型",
                "mph",
                artifact_root / "strict_global_contact_solved.mph",
            ),
        )
        session.artifacts = {}
        for artifact_id, name, kind, path in candidates:
            if artifact_id not in session.artifacts and path.is_file():
                session.artifacts[artifact_id] = Artifact(artifact_id, name, kind, path)
        applied = float(audit.get("applied_load_n", 0.0))
        session.metrics = [
            {"label": "实际合力", "value": f"{applied:.9g} N", "tone": "cyan"},
            {
                "label": "支承反力误差",
                "value": (
                    f"{float(audit.get('support_reaction_balance_relative_error', 0.0)) * 100:.6f}%"
                ),
                "tone": "green",
            },
            {
                "label": "外滚道接触误差",
                "value": (
                    f"{float(audit.get('outer_contact_balance_relative_error', 0.0)) * 100:.4f}%"
                ),
                "tone": "amber",
            },
            {
                "label": "弱弹簧占比",
                "value": f"{float(audit.get('spring_load_ratio', 0.0)) * 100:.6f}%",
                "tone": "blue",
            },
        ]
        session.roller_loads = [
            {
                "roller": str(row.get("roller", index)),
                "angle_deg": str(row.get("angle_deg", "")),
                "outer_contact_force_magnitude_n": str(
                    (row.get("outer") or {}).get("magnitude_n", 0)
                ),
            }
            for index, row in enumerate(audit.get("roller_loads") or [], start=1)
        ]

    @staticmethod
    def _add_strict_diagnostic_artifacts(session: WebSession, artifact_root: Path) -> None:
        candidates = (
            ("summary", "严格运行摘要", "json", artifact_root / "direct_3d_bearing_summary.json"),
            ("checkpoint", "严格运行检查点", "json", artifact_root / "strict_run_checkpoint.json"),
            (
                "configured_mph",
                "失败前 COMSOL 检查点",
                "mph",
                artifact_root / "strict_global_contact_configured.mph",
            ),
            (
                "generation_failure",
                "代码生成失败详情",
                "json",
                artifact_root / "segmented_generation_failure.json",
            ),
        )
        for artifact_id, name, kind, path in candidates:
            if path.is_file():
                session.artifacts[artifact_id] = Artifact(artifact_id, name, kind, path)

    def _build_agent(self, session: WebSession, emit: Callable[..., None]) -> AgentLoop:
        register_all_tools()
        route = plan_route(
            "text_response",
            preferred_provider=self.config.llm.provider,
            preferred_model=self.config.llm.model,
        )
        provider = create_provider_from_plan(
            route,
            api_key=self.config.llm.api_key,
            base_url=self.config.llm.base_url,
        )
        app_dir = get_config_dir()
        archive_store = ArchiveStore(app_dir / "archive" / "archive.sqlite3")
        seed_builtin_templates(archive_store)
        session_store = SessionStore(
            app_dir / "sessions",
            session_id=f"web_{session.id}",
            archive_store=archive_store,
        )
        agent = AgentLoop(
            llm_provider=provider,
            config=self.config,
            session_store=session_store,
            archive_store=archive_store,
        )
        session.agent = agent
        self._attach_callbacks(session, emit)
        return agent

    def _attach_callbacks(self, session: WebSession, emit: Callable[..., None]) -> None:
        if session.agent is None:
            return

        def on_tool_call(name: str, args: dict[str, Any]) -> None:
            emit("tool_call", name=name, arguments=args, detail=_preview(args))
            self._capture_code(session, name, args)
            self._find_and_add_artifacts(session, args)
            self._emit_live_outputs(session, emit)

        def on_tool_result(name: str, output: str, failed: bool) -> None:
            emit("tool_result", name=name, failed=failed, detail=_preview(output))
            try:
                payload = json.loads(output)
            except (json.JSONDecodeError, TypeError):
                payload = output
            self._capture_code(session, name, payload)
            self._capture_metric(session, name, payload)
            self._find_and_add_artifacts(session, payload)
            self._emit_live_outputs(session, emit)

        session.agent.on_tool_call = on_tool_call
        session.agent.on_tool_result = on_tool_result

    def _emit_live_outputs(self, session: WebSession, emit: Callable[..., None]) -> None:
        if session.code:
            emit("code", code=session.code)
        emit(
            "artifacts",
            items=[item.public(session.id) for item in session.artifacts.values()],
            metrics=session.metrics,
            roller_loads=session.roller_loads,
        )

    @staticmethod
    def _capture_code(session: WebSession, tool_name: str, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        candidates: list[Any] = [payload.get("java_code")]
        template = payload.get("template")
        if isinstance(template, dict):
            candidates.append(template.get("java_code"))
        for code in candidates:
            if isinstance(code, str) and code.strip():
                # Keep the primary model program visible instead of replacing it
                # with a later one-line probe or repair snippet.
                if len(code) >= len(session.code):
                    session.code = code
                return

    @staticmethod
    def _capture_metric(session: WebSession, tool_name: str, payload: Any) -> None:
        valid_payload = isinstance(payload, dict) and payload.get("success")
        if tool_name != "comsol_evaluate" or not valid_payload:
            return
        expression = str(payload.get("expression", ""))
        match = re.search(r"/\s*1\s*\[([^\]]+)\]", expression)
        if not match:
            return
        unit = match.group(1)
        stats = payload.get("statistics")
        value = stats.get("max") if isinstance(stats, dict) else payload.get("value")
        if not isinstance(value, (int, float)):
            return
        metric = {
            "label": expression,
            "value": f"{value:.6g} {unit}",
            "expression": expression,
            "unit": unit,
            "tone": "blue",
        }
        session.metrics = [item for item in session.metrics if item.get("expression") != expression]
        session.metrics.append(metric)

    def _collect_live_artifacts(self, session: WebSession) -> None:
        if session.agent is None:
            return
        for message in session.agent.state.messages:
            role = message.get("role")
            if role == "tool":
                content = message.get("content")
                try:
                    payload = json.loads(content) if isinstance(content, str) else content
                except json.JSONDecodeError:
                    payload = content
                self._find_and_add_artifacts(session, payload)
            elif role == "assistant":
                for tool_call in message.get("tool_calls") or []:
                    self._find_and_add_artifacts(session, tool_call.get("arguments", {}))

    def _find_and_add_artifacts(self, session: WebSession, value: Any) -> None:
        candidates: set[Path] = set()
        self._find_paths(value, candidates)

        allowed_extensions = {
            ".png",
            ".jpg",
            ".jpeg",
            ".svg",
            ".json",
            ".csv",
            ".java",
            ".pyfrag",
            ".mph",
            ".md",
        }
        for path in sorted(candidates):
            resolved = path.expanduser().resolve()
            if not resolved.is_file() or resolved.suffix.lower() not in allowed_extensions:
                continue
            if not self._is_allowed_path(resolved):
                continue
            kind = self._kind_for_path(resolved)
            path_digest = hashlib.sha1(str(resolved).encode()).hexdigest()[:12]
            artifact_id = f"live_{path_digest}"
            session.artifacts[artifact_id] = Artifact(artifact_id, resolved.name, kind, resolved)
            if kind == "code" and not session.code:
                session.code = resolved.read_text(encoding="utf-8", errors="replace")

    def _find_paths(self, value: Any, paths: set[Path]) -> None:
        if isinstance(value, dict):
            for child in value.values():
                self._find_paths(child, paths)
        elif isinstance(value, list):
            for child in value:
                self._find_paths(child, paths)
        elif isinstance(value, str):
            if 1 < len(value) < 1200:
                candidate = Path(value)
                if candidate.is_absolute() or "/" in value:
                    paths.add(candidate if candidate.is_absolute() else PROJECT_ROOT / candidate)
            for match in re.findall(
                r"(?:[A-Za-z]:)?[/~][^\n\r\"']+?\.(?:png|jpe?g|svg|json|csv|java|pyfrag|mph|md)",
                value,
                flags=re.IGNORECASE,
            ):
                paths.add(Path(match))

    @staticmethod
    def _kind_for_path(path: Path) -> str:
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".svg"}:
            return "image"
        if path.suffix.lower() in {".java", ".pyfrag"}:
            return "code"
        return path.suffix.lower().lstrip(".") or "file"

    @staticmethod
    def _is_allowed_path(path: Path) -> bool:
        roots = (PROJECT_ROOT.resolve(), get_config_dir().resolve())
        return any(path == root or root in path.parents for root in roots)
