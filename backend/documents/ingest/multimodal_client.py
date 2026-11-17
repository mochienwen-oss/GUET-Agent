# multimodal_client.py —— 多模态页面解析客户端（替 OCR 的版面理解环节）
#
# 配置分工（用户只填模型名）：
#   deploy/llm-api.json   —— 既有生成配置，提供 **API 基址与密钥**（按 profile 复用，
#                            与聊天/PPT 完全同一个 API 和 URL）；
#   deploy/multimodal.json —— 本模块配置：model（必填）、enabled、temperature、
#                            max_output_tokens、image_scale、prompt_path 等。
#
# 数据流（与结构化契约闭环）：
#   PDF bytes → 逐页渲染 PNG → 模型输出「该页 document」
#   → documents/ingest/structured_tables.pipeline_output(document)
#   → (markdown, stats) —— 与 scan_ocr.convert_document 同形，后续入库链路不变。
#
# 诚实性：单页解析失败 → 该页 kind=failed（渲染为可见占位，不静默丢页）；
#         连续 3 页失败视为系统性故障，直接抛错（不把"服务挂了"伪装成"页面空白"）。
import base64
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import time

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from core.config import settings
from core.paths import PROJECT_ROOT

PLACEHOLDER_MODEL = "REPLACE_WITH_VISION_MODEL_ID"
_TRANSIENT_STATUS = {408, 425, 429, 500, 502, 503, 504}


class MultimodalConfig(BaseModel):
    """deploy/multimodal.json 的结构（extra=forbid：拼写错误立即暴露）。"""

    model_config = ConfigDict(extra="forbid")

    version: str = "multimodal/1"
    enabled: bool = False
    #: 复用 deploy/llm-api.json 里的 profile（同一 API 基址与密钥）
    profile: str = "aliyun"
    model: str = ""
    temperature: float = 0
    max_output_tokens: int = Field(default=8192, gt=0)
    timeout_seconds: float = Field(default=600, gt=0)
    image_scale: float = Field(default=2.0, gt=0, le=4)
    #: chat/completions 的响应格式约束；服务商不支持时设为 "none"
    structured_output: str = "json_object"
    #: 透传给请求体的额外参数（如 qwen3 的 enable_thinking=false）；保留字段禁止覆盖
    parameters: dict = Field(default_factory=dict)
    #: 逐页调用的并发数（页面渲染仍在主线程顺序完成，只有模型调用并发）
    concurrency: int = Field(default=4, ge=1, le=8)
    prompt_path: str = "backend/prompts/multimodal-page.txt"

    @model_validator(mode="after")
    def check_model(self):
        if self.enabled and (not self.model.strip() or self.model.strip() == PLACEHOLDER_MODEL):
            raise ValueError("启用多模态解析前必须填写 deploy/multimodal.json 的 model（视觉模型名）")
        if self.structured_output not in {"json_object", "none"}:
            raise ValueError("structured_output 只能是 json_object 或 none")
        reserved = {"model", "messages", "temperature", "max_tokens", "response_format"}
        if reserved & {str(key).lower() for key in self.parameters}:
            raise ValueError("parameters 不能覆盖 model/messages/temperature/max_tokens/response_format")
        return self


@lru_cache(maxsize=4)
def _load_config(path: str) -> MultimodalConfig:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return MultimodalConfig.model_validate(data)


def get_config() -> MultimodalConfig:
    """读取配置（改文件后需重启后端，与 llm-api.json 一致）。"""
    path = Path(settings.multimodal_config_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return _load_config(str(path.resolve()))


def _connection(config: MultimodalConfig):
    """API 基址与密钥来自 llm-api.json 的 profile——与生成任务同一个 API 和 URL。"""
    from llm.llm_api_config import get_api_config

    api = get_api_config()
    profile = api.profiles.get(config.profile)
    if profile is None:
        raise ValueError(f"deploy/llm-api.json 中没有 profile：{config.profile}")
    return profile.base_url, profile.api_key()


def status() -> dict:
    """诊断：配置是否可执行（不发起模型调用）。"""
    try:
        config = get_config()
    except (OSError, ValueError) as exc:
        return {"ready": False, "error": f"配置无法加载：{exc}"}
    prompt = Path(config.prompt_path)
    if not prompt.is_absolute():
        prompt = PROJECT_ROOT / prompt
    info = {"enabled": config.enabled, "model": config.model,
            "profile": config.profile, "prompt": str(prompt),
            "prompt_exists": prompt.is_file(),
            "ready": False}
    if not config.enabled:
        info["reason"] = "enabled=false（填写 model 后改为 true）"
        return info
    if not config.model.strip() or config.model.strip() == PLACEHOLDER_MODEL:
        info["reason"] = "未填写 model"
        return info
    if not prompt.is_file():
        info["reason"] = f"提示词文件不存在：{prompt}"
        return info
    try:
        base_url, _key = _connection(config)
    except (ValueError, OSError) as exc:
        info["reason"] = f"API 连接配置无效：{exc}"
        return info
    info.update(ready=True, base_url=base_url)
    return info


@lru_cache(maxsize=4)
def _prompt(path: str) -> str:
    return Path(path).read_text(encoding="utf-8").strip()


def _post(payload: dict, timeout: float) -> dict:
    """单次 HTTP 调用（测试可替换）。瞬时故障重试一次。"""
    config = get_config()
    base_url, api_key = _connection(config)
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    for attempt in (1, 2):
        try:
            response = httpx.post(url, json=payload, headers=headers, timeout=timeout)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            if attempt == 2:
                raise
            continue
        if response.status_code in _TRANSIENT_STATUS and attempt == 1:
            continue
        if response.status_code != 200:
            raise RuntimeError(f"多模态接口返回 HTTP {response.status_code}：{response.text[:200]}")
        return response.json()
    raise RuntimeError("多模态接口调用失败")


def _message_text(response: dict) -> str:
    message = (response.get("choices") or [{}])[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):   # 部分服务商返回分段内容
        return "".join(part.get("text") or "" for part in content if isinstance(part, dict))
    return ""


def _parse_page(text: str):
    """模型输出 → 单页 document 块（去除代码围栏后严格 JSON）。"""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned[cleaned.find("\n") + 1:] if "\n" in cleaned else cleaned
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
    return json.loads(cleaned.strip())


def _page_error(page) -> str | None:
    """单页结构预检：返回错误描述（None = 合规）。"""
    from documents.ingest.structured_tables import validate_document

    if not isinstance(page, dict):
        return f"顶层不是对象（{type(page).__name__}）"
    probe = {"pages": [{**page, "page": 1}]}
    try:
        validate_document(probe)
        return None
    except ValueError as exc:
        return str(exc)


def _normalize_page(page: dict) -> None:
    """结构性归一化（只做源表语义明确的还原，不猜内容）。

    模型偶发把整行合并的说明行（"要求学分:4 学生在未通过…"）复制进每一列；
    若一行所有单元格文本完全相同，折叠为 1 个单元格 + colspan=列数——
    与源表"整行合并"等价（grid 展开后每个单元格内容不变），使备注/规则
    链路（build_table_structure 的全宽行判定）成立。
    """
    for block in page.get("blocks") or []:
        if block.get("type") != "table":
            continue
        rows = block.get("rows") or []
        if len(rows) < 2:
            continue
        # 表宽 = 表头行 span 之和（表头是本契约的唯一列基准）
        width = sum(int(cell.get("colspan") or 1) for cell in rows[0])
        for row in rows[1:]:
            texts = [str(cell.get("text") or "").strip() for cell in row]
            nonempty = [text for text in texts if text]
            # 整行说明行：非空文本只有一种且被重复填充（前面可能带空单元格）。
            # 只折叠"重复填充"这一种明确形态；带 rowspan 继承的行不动——
            # 结构有歧义时宁可不改，由契约校验/人工核对兜底。
            if (len(row) >= 3 and nonempty and len(set(nonempty)) == 1
                    and nonempty.count(nonempty[0]) >= 3
                    and sum(int(cell.get("colspan") or 1) for cell in row) == width):
                row[:] = [{"text": nonempty[0], "tag": "td", "colspan": width}]


def _page_issue(page: dict) -> str | None:
    """语义质量检查（不合规之外的软问题，用于带提示重试一次）。

    典型问题：把合并列拆成多个同名重复列（"课程模块"×3）——契约上合法，
    但会让跨页表头签名不一致、整行说明行失去全宽语义（规则/要求丢失）。
    """
    for block in page.get("blocks") or []:
        if block.get("type") != "table" or not block.get("rows"):
            continue
        header = block["rows"][0]
        labels = [str(cell.get("text") or "").strip() for cell in header]
        if len(labels) >= 2:
            duplicated = {label for label in labels if label and labels.count(label) >= 2}
            if duplicated:
                return f"表头出现重复同名列 {sorted(duplicated)}——合并列被拆成了多列"
    return None


def document_for_pdf(content: bytes, page_range: tuple[int, int] | None = None,
                     page_ranges: list[tuple[int, int]] | None = None, log=None) -> dict:
    """逐页调用视觉模型，组装契约 document（页码由客户端编号，不信任模型回填）。

    ``page_range=(start, end)`` 为 1 基闭区间；``page_ranges`` 为多段（如两板块的
    页码范围），只解析这些页。此时页码不要求从 1 连续（渲染用 require_sequence=False）。
    ``log`` 可传入 print 观察逐页耗时。
    """
    import fitz  # pymupdf，与 scan_ocr 同源依赖

    config = get_config()
    if not config.enabled:
        raise RuntimeError("多模态解析未启用：在 deploy/multimodal.json 填写 model 并把 enabled 改为 true")
    prompt_path = Path(config.prompt_path)
    if not prompt_path.is_absolute():
        prompt_path = PROJECT_ROOT / prompt_path
    system_prompt = _prompt(str(prompt_path))

    book = fitz.open(stream=content, filetype="pdf")
    try:
        total = book.page_count
        ranges = page_ranges if page_ranges else ([page_range] if page_range else None)
        if ranges is None:
            wanted = list(range(1, total + 1))
        else:
            wanted = []
            for start, end in ranges:
                first, last = max(1, int(start)), min(total, int(end))
                if first > last:
                    raise ValueError(f"页段非法：{(start, end)}（共 {total} 页）")
                wanted.extend(range(first, last + 1))
            wanted = sorted(set(wanted))
        # 页面渲染顺序完成（PyMuPDF 对象不跨线程共享），只有模型调用并发。
        images = {}
        for number in wanted:
            page = book.load_page(number - 1)
            pixmap = page.get_pixmap(matrix=fitz.Matrix(config.image_scale, config.image_scale),
                                     colorspace=fitz.csRGB)
            images[number] = "data:image/png;base64," + base64.b64encode(
                pixmap.tobytes("png")).decode("ascii")
    finally:
        book.close()

    def parse_page(number: int):
        payload = {
            "model": config.model,
            "temperature": config.temperature,
            "max_tokens": config.max_output_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": [
                    {"type": "text", "text": f"第 {number} 页（共 {total} 页）。只解析这一页。"},
                    {"type": "image_url", "image_url": {"url": images[number]}},
                ]},
            ],
        }
        if config.structured_output == "json_object":
            payload["response_format"] = {"type": "json_object"}
        payload.update(config.parameters or {})   # 透传参数（保留字段已在配置层校验）
        started = time.monotonic()
        if log:
            log(f"[page {number}/{total}] 请求中（图片 {len(images[number]) // 1024} KB）")
        problem, raw_text = None, ""
        for attempt in (1, 2):
            try:
                response = _post(payload, config.timeout_seconds)
                raw_text = _message_text(response)
                parsed = _parse_page(raw_text)
                _normalize_page(parsed)
                problem = _page_error(parsed)
                if not problem:
                    issue = _page_issue(parsed)
                    if issue and attempt == 1:
                        if log:
                            log(f"[page {number}/{total}] 语义问题，带提示重试：{issue}")
                        payload = {**payload, "messages": [
                            *payload["messages"],
                            {"role": "user", "content":
                             f"上一次输出存在结构问题：{issue}。请重新输出整页：合并列在表头与"
                             "数据行都用 1 个单元格 + colspan 表示，禁止拆成多个同名重复列；"
                             "表头列数必须与数据行一致。"},
                        ]}
                        continue
                    page_doc = {"page": number, "kind": parsed.get("kind") or "text",
                                "blocks": parsed.get("blocks") or []}
                    if log:
                        tables = sum(1 for b in page_doc["blocks"] if b.get("type") == "table")
                        log(f"[page {number}/{total}] {page_doc['kind']} 块={len(page_doc['blocks'])} "
                            f"表={tables} 用时={time.monotonic() - started:.1f}s")
                    return page_doc, None
                # 契约失败：把具体错误反馈给模型重试一次（不猜测、不放宽校验）
                if attempt == 1:
                    if log:
                        log(f"[page {number}/{total}] 契约不合规，带错误原因重试：{problem[:120]}")
                    payload = {**payload, "messages": [
                        *payload["messages"],
                        {"role": "user", "content":
                         f"上一次输出被拒收：{problem}。请重新输出整页 JSON；多级表头请拍平成与数据列"
                         "一一对应的单元格，确保每一行展开后列宽一致；说明性段落不得省略。"},
                    ]}
            except (RuntimeError, ValueError, json.JSONDecodeError, KeyError) as exc:
                problem = f"{type(exc).__name__}: {str(exc)[:300]}"
                if attempt == 2:
                    break
        if log:
            log(f"[page {number}/{total}] 失败 {problem} 用时={time.monotonic() - started:.1f}s")
        return {"page": number, "kind": "failed", "blocks": []}, problem

    from concurrent.futures import ThreadPoolExecutor

    results, errors = {}, {}
    with ThreadPoolExecutor(max_workers=config.concurrency) as pool:
        for page_doc, error in pool.map(parse_page, sorted(images)):
            results[page_doc["page"]] = page_doc
            if error:
                errors[page_doc["page"]] = error
    pages = [results[number] for number in sorted(results)]
    # 单页失败 → failed 占位；失败页过半且 ≥3 页视为系统性故障（不把服务故障伪装成空白页）
    if len(errors) >= max(3, len(pages) // 2):
        raise RuntimeError(f"解析失败页过多（{len(errors)}/{len(pages)}），疑似服务或配置故障："
                           f"{next(iter(errors.values()))}")
    return {"contract": "multimodal-tables/1", "pages": pages,
            "_errors": errors}


def convert_pdf(content: bytes, page_range: tuple[int, int] | None = None,
                page_ranges: list[tuple[int, int]] | None = None) -> tuple[str, dict]:
    """与 scan_ocr.convert_document 同形的入口：PDF → (markdown, stats)。

    ``page_ranges`` 用于只解析指定页段（培养方案两板块）；此时页码不从 1 起，
    校验/渲染按"非连续页序"处理。
    """
    from documents.ingest.structured_tables import pipeline_output

    started = time.monotonic()
    document = document_for_pdf(content, page_range=page_range, page_ranges=page_ranges)
    errors = document.pop("_errors", {})
    markdown, stats = pipeline_output(document, require_sequence=not page_ranges)
    config = get_config()
    stats.update({
        "source": "multimodal",
        "model": config.model,
        "profile": config.profile,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "page_errors": errors,
    })
    return markdown, stats
