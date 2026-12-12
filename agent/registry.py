"""Workflow component names admitted by the DSL."""

from enum import StrEnum
from types import MappingProxyType


class NodeKind(StrEnum):
    BEGIN = "Begin"
    LLM = "LLM"
    RETRIEVAL = "Retrieval"
    CATEGORIZE = "Categorize"
    SWITCH = "Switch"
    AGENT = "AgentWithTools"
    MESSAGE = "Message"
    LOOP = "Loop"
    ITERATION = "Iteration"
    EXIT_LOOP = "ExitLoop"
    VARIABLE_AGGREGATOR = "VariableAggregator"
    VARIABLE_ASSIGNER = "VariableAssigner"
    LIST_OPERATIONS = "ListOperations"
    DATA_OPERATIONS = "DataOperations"
    STRING_TRANSFORM = "StringTransform"
    EXCEL_PROCESSOR = "ExcelProcessor"
    DOCS_GENERATOR = "DocsGenerator"
    FILLUP = "Fillup"
    INVOKE = "Invoke"
    BROWSER = "Browser"
    CODE = "Code"
    IMAGE_GENERATE = "ImageGenerate"
    KEYWORD_EXTRACT = "KeywordExtract"
    REWRITE = "Rewrite"


_NODE_KINDS = MappingProxyType({
    **{kind.value: kind for kind in NodeKind},
    "Generate": NodeKind.LLM,
    "Agent": NodeKind.AGENT,
    "Answer": NodeKind.MESSAGE,
    "Image Generate": NodeKind.IMAGE_GENERATE,
    "Keyword Extract": NodeKind.KEYWORD_EXTRACT,
})


def node_kind(name: str) -> NodeKind | None:
    return _NODE_KINDS.get(name)
