"""Read named campus examples shipped with the application."""
from typing import Literal

from pydantic import BaseModel, Field

from core.paths import BACKEND_ROOT


ExampleCategory = Literal['conversation', 'regulations', 'classrooms', 'timetable',
                          'spreadsheets', 'documents', 'memory']


class ReadScenarioExamplesArgs(BaseModel):
    categories: list[ExampleCategory] = Field(
        min_length=1,
        description='按当前任务需要选择主题，可一次选择多个；conversation 普通对话，regulations 学校规定与证据，classrooms 空教室，timetable 个人课表，spreadsheets 表格处理，documents 文档生成，memory 记忆查看和遗忘。')


_EXAMPLE_FILES = {
    'conversation': 'conversation.txt',
    'regulations': 'regulations.txt',
    'classrooms': 'classrooms.txt',
    'timetable': 'timetable.txt',
    'spreadsheets': 'spreadsheets.txt',
    'documents': 'documents.txt',
    'memory': 'memory.txt',
}


def _read_scenario_examples(categories):
    """Read only installed, named example files; never accept a user path."""
    directory = BACKEND_ROOT / 'agent/prompts/examples'
    examples = []
    for category in dict.fromkeys(categories):
        filename = _EXAMPLE_FILES[category]
        examples.append({'category': category,
                         'content': (directory / filename).read_text(encoding='utf-8').strip()})
    return {'status': 'success', 'data': {'examples': examples}}
