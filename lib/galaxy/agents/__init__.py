"""
Galaxy AI Agents Module

AI agents built on pydantic-ai for Galaxy.
"""

from .base import (
    AgentType,
    BaseGalaxyAgent,
    GalaxyAgentDependencies,
)
from .custom_tool import CustomToolAgent
from .error_analysis import ErrorAnalysisAgent
from .gtn_training import GTNTrainingAgent
from .history import HistoryAgent
from .orchestrator import WorkflowOrchestratorAgent
from .page_assistant import PageAssistantAgent
from .plot_interpretation import PlotInterpretationAgent
from .registry import (
    AgentRegistry,
    build_default_registry,
)
from .router import QueryRouterAgent
from .tools import ToolRecommendationAgent
from .workflow_report import WorkflowReportAgent

__all__ = [
    "AgentType",
    "BaseGalaxyAgent",
    "GalaxyAgentDependencies",
    "AgentRegistry",
    "build_default_registry",
    "QueryRouterAgent",
    "ErrorAnalysisAgent",
    "CustomToolAgent",
    "PageAssistantAgent",
    "PlotInterpretationAgent",
    "WorkflowOrchestratorAgent",
    "ToolRecommendationAgent",
    "HistoryAgent",
    "GTNTrainingAgent",
    "WorkflowReportAgent",
]
