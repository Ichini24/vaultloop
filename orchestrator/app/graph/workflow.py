"""Graph assembly: nodes, edges, the HITL interrupt, and the test-retry loop.

    START -> ingest -> generate_tasks ->[interrupt]-> human_approval
          -> plan_tasks -> retrieve_context -> execute -> run_tests
    run_tests --fail & retries left--> execute
    run_tests --pass or exhausted----> finalize_task
    finalize_task --more micro-tasks--> retrieve_context
    finalize_task --done--------------> knowledge_sync -> END
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.graph.nodes import WorkflowNodes
from app.graph.state import RunState

HITL_NODE = "human_approval"


def build_graph(nodes: WorkflowNodes, checkpointer):
    builder = StateGraph(RunState)

    builder.add_node("ingest", nodes.ingest)
    builder.add_node("generate_tasks", nodes.generate_tasks)
    builder.add_node(HITL_NODE, nodes.human_approval)
    builder.add_node("plan_tasks", nodes.plan_tasks)
    builder.add_node("retrieve_context", nodes.retrieve_context)
    builder.add_node("execute", nodes.execute)
    builder.add_node("run_tests", nodes.run_tests)
    builder.add_node("finalize_task", nodes.finalize_task)
    builder.add_node("knowledge_sync", nodes.knowledge_sync)

    builder.add_edge(START, "ingest")
    builder.add_edge("ingest", "generate_tasks")
    builder.add_edge("generate_tasks", HITL_NODE)
    builder.add_edge(HITL_NODE, "plan_tasks")
    builder.add_edge("plan_tasks", "retrieve_context")
    builder.add_edge("retrieve_context", "execute")
    builder.add_edge("execute", "run_tests")
    builder.add_conditional_edges(
        "run_tests",
        nodes.route_after_tests,
        {"execute": "execute", "finalize_task": "finalize_task"},
    )
    builder.add_conditional_edges(
        "finalize_task",
        nodes.route_after_finalize,
        {"retrieve_context": "retrieve_context", "knowledge_sync": "knowledge_sync"},
    )
    builder.add_edge("knowledge_sync", END)

    return builder.compile(checkpointer=checkpointer, interrupt_before=[HITL_NODE])
