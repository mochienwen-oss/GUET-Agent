"""Route regulation questions without the external model or chat history."""
import re

_TOPIC = re.compile(
    r"规章制度|学生手册|校规|综测|综合素质测评|学业预警|学籍|转专业|课程替换|"
    r"成绩认定|学分认定|保研|推免|辅修|微专业|双学位|补考|缓考|学术诚信|科研诚信|"
    r"学生违纪|学生处分|非学历培训|《[^《》]{4,100}(?:办法|细则|规定|章程|制度|手册|通知)[^《》]{0,12}》"
)


def should_check_regulations(question, intent, previous_intent):
    """Conservatively keep follow-ups on a regulation turn in the local lane."""
    if intent in {"classroom", "classroom_clarify", "schedule"}:
        return False
    return (intent in {"knowledge", "desktop_regulations"} or
            previous_intent == "desktop_regulations" or bool(_TOPIC.search(question)))


def answer_regulation_turn(question, *, with_attachment=False):
    from .service import answer_status_text, query_regulations

    # This lane does not pass attachments, a rewritten question, or other history.
    partial = False
    if with_attachment:
        status, cards = "out_of_scope", []
    else:
        result = query_regulations(question)
        status, cards = result["status"], result["cards"]
        partial = status == "ok" and result.get("reason") == "partial_source_subsections"
    # Keep local paths, scores and experiment traces out of desktop/user payloads.
    cards = [{"title": card["title"], "text": card["text"],
              "heading_path": card.get("heading_path") or card.get("section_path") or [],
              "highlights": card.get("highlights", [])} for card in cards]
    return {"text": answer_status_text(status),
            "regulation_cards": cards, "regulations_status": "partial" if partial else status}
