"""Campus regulation tool; keep citation readiness and user-scope rules here."""
from dataclasses import asdict

from agent.runtime.tools.execution import ToolExecutionError
from knowledge.retrieval.tool import search_regulations_result


def _search(*, source_question=None, **arguments):
    from knowledge.catalog.document_availability import SourceUnavailable, require_ready

    try:
        revision = require_ready()
        result = (search_regulations_result(**arguments, source_question=source_question)
                  if source_question is not None else search_regulations_result(**arguments))
        require_ready(revision)
    except SourceUnavailable as error:
        raise ToolExecutionError("source_unavailable", '资料暂时不可用，请稍后重试') from error
    return {"status": result.status, "data": result.data,
            "sources": [asdict(source) for source in result.sources],
            "source_revision": revision,
            **({"error": asdict(result.error)} if result.error else {})}
