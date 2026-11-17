"""Product metadata and revision scope are execution actions, not prose contracts."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent.runtime.registry import ToolSpec


class BriefPatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str | None = Field(default=None, min_length=1, max_length=300)
    audience: str | None = Field(default=None, min_length=1, max_length=300)
    page_count: int | None = Field(default=None, ge=3, le=20)
    duration_minutes: int | None = Field(default=None, ge=1, le=120)
    style: str | None = Field(default=None, max_length=1000)


class RevisionScope(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['replace', 'split', 'append', 'rebuild', 'delete']
    slide_ids: list[str] = Field(default_factory=list, max_length=20)
    reason: str = Field(min_length=1, max_length=1000,
                        description='说明用户本轮要求如何支持所选修改范围；当前页面只是上下文')


class DeletePages(BaseModel):
    model_config = ConfigDict(extra='forbid')
    page_numbers: list[int] = Field(min_length=1, max_length=20,
        description='用户明确要求删除的当前页面序号，从1开始；多个页面一次提交')


class RevisionQuestion(BaseModel):
    model_config = ConfigDict(extra='forbid')
    category: Literal['color', 'style', 'content', 'layout', 'other']


_REVISION_QUESTIONS = {
    'color': '请问需要使用什么配色？',
    'style': '请问希望采用什么视觉风格？',
    'content': '请问需要补充或调整哪些内容？',
    'layout': '请问希望如何调整页面布局？',
    'other': '请问可以补充一下具体的修改要求吗？',
}


def tools(state, change_scope):
    def update_brief(**patch):
        aliases = {'title': 'goal'}
        for key, value in patch.items():
            if value is not None:
                state['brief'][aliases.get(key, key)] = value
        from agent.tools.create_ppt.scripts.master.master_workspace import MasterWorkspace
        MasterWorkspace(state['master']['project']).import_materials(state)
        return {'status': 'success', 'data': {'brief': state['brief']}}

    def delete_presentation_pages(page_numbers):
        from agent.tools.create_ppt.scripts.master.master_workspace import inside, slide_files
        session = state['master']
        if state.get('revision_pending'):
            raise ValueError('修改成品前请先调用 set_revision_scope 确认用户要求的页面范围')
        folder = inside(session['project'], 'svg_output')
        pages = slide_files(folder)
        if len(set(page_numbers)) != len(page_numbers) or any(n < 1 or n > len(pages) for n in page_numbers):
            raise ValueError('页面序号无效或重复，请先读取当前页面列表')
        if len(page_numbers) >= len(pages):
            raise ValueError('至少需要保留一页')
        if state.get('slides'):
            if session.get('revision_action') != 'delete':
                raise ValueError('删除已发布页面前，请先将修改范围设为 delete')
            selected = set(session.get('target_ids') or [])
            previous = session.get('previous_pages') or []
            allowed = {page['master_file'] for page in previous if page['slide_id'] in selected}
            if {pages[n - 1].name for n in page_numbers} != allowed:
                raise ValueError('删除页面必须与本轮确定的修改范围一致')
        targets = [inside(folder, pages[n - 1].name) for n in page_numbers]
        for target in targets:
            if not target.is_file():
                raise ValueError('页面文件不存在，请刷新当前任务后重试')
        for target in targets:
            target.unlink()
        for command in session.get('commands') or []:
            if command.get('script') == 'svg_to_pptx.py':
                command['stale'] = True
        if not state.get('slides'):
            remaining = len(pages) - len(targets)
            state['effective_page_count'] = remaining
            state['brief']['page_count'] = remaining if remaining >= 3 else None
            session['draft_pages_deleted'] = True
        return {'status': 'success', 'data': {'deleted_page_numbers': sorted(page_numbers),
                'remaining_pages': len(pages) - len(targets), 'artifact_changed': True,
                'instruction': '页面已删除，请继续检查并实际导出PPTX。'}}

    def request_revision_details(category):
        if not state['master'].get('revision_action'):
            raise ValueError('当前没有已确定范围的修订任务')
        return {'status': 'success', 'data': {'question': _REVISION_QUESTIONS[category]}}

    return [
        ToolSpec('update_presentation_brief',
                 '根据本次对话更新作品名称、受众、页数、时长或视觉偏好；只传需要更新的字段，不要求完整简报。',
                 BriefPatch, update_brief),
        ToolSpec('set_revision_scope',
                 '修改已有成品前确定执行范围并创建新版本工作副本。根据用户完整要求选择页面或整份，'
                 '不要仅因当前选中某页就忽略整份要求，也不能在用户仅要求单页修改时自行扩大范围。'
                 '范围有实质歧义时先自然语言补问。replace修改明确页面，split拆一页，append追加，delete删除页面，rebuild重做整份。',
                 RevisionScope, change_scope),
        ToolSpec('delete_presentation_pages',
                 '仅当用户要求删除页面时使用，按当前显示的页码一次删除指定页面。已发布成品先通过set_revision_scope选择delete及目标页面；未发布页面可直接删除。删除后需要重新检查和导出。',
                 DeletePages, delete_presentation_pages),
        ToolSpec('request_revision_details',
                 '已确定修订范围但仍需用户补充信息时调用；选择需要补充的信息类别，系统将提问并等待用户回复。',
                 RevisionQuestion, request_revision_details),
    ]
