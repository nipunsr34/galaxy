"""
Plot interpretation agent: explains an image a Galaxy tool produced.
"""

import json
import logging
from functools import partial
from pathlib import Path
from typing import (
    Any,
    Literal,
    Optional,
)

import anyio
from pydantic import BaseModel
from pydantic_ai import (
    Agent,
    BinaryContent,
    PromptedOutput,
)
from pydantic_ai.exceptions import AgentRunError
from pydantic_ai.settings import ModelSettings

from galaxy.exceptions import RequestParameterMissingException
from galaxy.schema.agents import ConfidenceLevel
from .base import (
    AgentResponse,
    AgentType,
    BaseGalaxyAgent,
    ConfidenceLiteral,
    GalaxyAgentDependencies,
)
from .plot_context import (
    gather_plot_context,
    PlotContext,
)

log = logging.getLogger(__name__)

DEFAULT_QUERY = "Explain this plot."


class PlotFinding(BaseModel):
    """One observation and where its evidence came from."""

    statement: str
    basis: Literal["image", "table", "both"]


class PlotInterpretation(BaseModel):
    """Structured explanation of a plot."""

    plot_type: str
    summary: str
    findings: list[PlotFinding]
    quality_concerns: list[str]
    cannot_conclude: list[str]
    confidence: ConfidenceLiteral


class PlotInterpretationAgent(BaseGalaxyAgent):
    """Explains plots using the image, the tool that drew it and the data behind it."""

    # No capability_blurb: this is reached from a dataset, the router can't hand off to it.
    agent_type = AgentType.PLOT_INTERPRETATION

    def _create_agent(self) -> Agent[GalaxyAgentDependencies, Any]:
        # PromptedOutput asks for JSON in the prompt and validates the reply. Unlike tool-based
        # structured output it needs neither tool calling, which many self-hosted vision models
        # lack, nor a forced tool choice, which some hosted models reject.
        return Agent(
            self._get_model(),
            deps_type=GalaxyAgentDependencies,
            output_type=PromptedOutput(PlotInterpretation),
            system_prompt=self.get_system_prompt(),
            retries=self._get_retries(),
        )

    def get_system_prompt(self) -> str:
        return (Path(__file__).parent / "prompts" / "plot_interpretation.md").read_text()

    def _get_model_settings(self) -> ModelSettings:
        """Send ``temperature`` only if set for this agent, as some vision models reject it."""
        settings = super()._get_model_settings()
        temperature = self._get_agent_specific_config("temperature")
        if temperature is None:
            settings.pop("temperature", None)
        else:
            settings["temperature"] = temperature
        return settings

    async def process(self, query: str, context: Optional[dict[str, Any]] = None) -> AgentResponse:
        """Interpret the plot in ``context["dataset_id"]`` (a decoded id).

        Raises a MessageException if the dataset is missing, not accessible or not a supported image.
        """
        query = (query or "").strip() or DEFAULT_QUERY
        validation_error = self._validate_query(query)
        if validation_error:
            return self._validation_error_response(validation_error)

        dataset_id = (context or {}).get("dataset_id")
        if not isinstance(dataset_id, int):
            raise RequestParameterMissingException("Select a plot to interpret.")

        plot = await anyio.to_thread.run_sync(
            partial(gather_plot_context, self.deps.trans, dataset_id, self.deps.job_manager)
        )
        try:
            result = await self._run_with_retry(
                [self._build_prompt(query, plot), BinaryContent(data=plot.image, media_type=plot.media_type)]
            )
        except (AgentRunError, OSError, ValueError) as e:
            log.warning(f"Plot interpretation failed: {e}")
            return self._get_fallback_response(query, str(e))

        interpretation = self._ground(result.output, plot)
        return self._build_response(
            content=self._format_interpretation(interpretation, plot),
            confidence=ConfidenceLevel(interpretation.confidence),
            method="structured",
            result=result,
            query=query,
            agent_data={
                "interpretation": interpretation.model_dump(),
                "data_sources": [
                    {"name": table["name"], "rows": table["rows"], "complete": table["complete"]}
                    for table in plot.tables
                ],
                "unavailable_inputs": plot.unavailable_inputs,
            },
        )

    @staticmethod
    def _build_prompt(query: str, plot: PlotContext) -> str:
        details = {
            "plot_name": plot.name,
            "tool": plot.tool,
            "tables": plot.tables,
            "unavailable_inputs": plot.unavailable_inputs,
        }
        # Escaping "<" keeps dataset content from closing the tag it is wrapped in.
        details_json = json.dumps(details, default=str, ensure_ascii=False).replace("<", "\\u003c")
        return f"{query}\n\n<plot_details>\n{details_json}\n</plot_details>"

    @staticmethod
    def _ground(interpretation: PlotInterpretation, plot: PlotContext) -> PlotInterpretation:
        """Correct claims about evidence the model can't have had."""
        if plot.tables:
            return interpretation
        return interpretation.model_copy(
            update={
                "findings": [f.model_copy(update={"basis": "image"}) for f in interpretation.findings],
                "confidence": "medium" if interpretation.confidence == "high" else interpretation.confidence,
            }
        )

    @staticmethod
    def _format_interpretation(interpretation: PlotInterpretation, plot: PlotContext) -> str:
        basis_labels = {"image": "read from the plot", "table": "from the data", "both": "plot and data"}
        parts = [f"**{interpretation.plot_type}**", interpretation.summary]
        if interpretation.findings:
            findings = [f"- {f.statement} _({basis_labels[f.basis]})_" for f in interpretation.findings]
            parts.append("\n".join(["**Key findings**", "", *findings]))
        if interpretation.quality_concerns:
            parts.append("\n".join(["**Quality concerns**", "", *(f"- {c}" for c in interpretation.quality_concerns)]))
        if interpretation.cannot_conclude:
            parts.append(
                "\n".join(
                    ["**What this plot can't tell you**", "", *(f"- {c}" for c in interpretation.cannot_conclude)]
                )
            )
        if not plot.tables:
            parts.append("_The data behind this plot was not available, so all values are estimates from the image._")
        elif not all(table["complete"] for table in plot.tables):
            parts.append("_The data behind this plot is large, so statistics cover only its first rows._")
        parts.append("_AI-generated. Check important findings against your data._")
        return "\n\n".join(parts)

    def _get_fallback_content(self) -> str:
        return "The plot could not be interpreted. The configured AI model may not support images."
