"""
PageIndex Web Demo：FastAPI 服务
- 提供上传/处理/结果浏览/对话接口
- 托管静态单页前端
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import openai
from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from pageindex.page_index import page_index_main
from pageindex.page_index_md import md_to_tree
from pageindex.utils import ConfigLoader, extract_json, get_text_of_pages, sanitize_filename


BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
DATA_DIR = BASE_DIR / "demo_data"
UPLOAD_DIR = DATA_DIR / "uploads"
RESULTS_DIR = DATA_DIR / "results"
INDEX_HTML_PATH = STATIC_DIR / "index.html"

# 确保目录存在
for _dir in (DATA_DIR, UPLOAD_DIR, RESULTS_DIR, STATIC_DIR):
    _dir.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="PageIndex Demo", description="最简 PageIndex Web 演示")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _load_index_html() -> str:
    if INDEX_HTML_PATH.exists():
        return INDEX_HTML_PATH.read_text(encoding="utf-8")
    return "<h1>PageIndex Demo</h1><p>静态页面缺失，请确认构建。</p>"


INDEX_HTML = _load_index_html()
config_loader = ConfigLoader()

# 简单的会话内存缓存
CHAT_SESSIONS: Dict[str, List[Dict[str, str]]] = {}


class ChatRequest(BaseModel):
    message: str
    result_id: Optional[str] = None
    session_id: Optional[str] = None


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    history: List[Dict[str, str]]
    result_id: str


def _build_result_id(filename: str) -> str:
    timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S")
    safe_name = sanitize_filename(Path(filename).stem or "upload", replacement="-")
    return f"{timestamp}-{safe_name}"


async def _save_upload_file(upload: UploadFile, result_id: str) -> Path:
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in {".pdf", ".md", ".markdown"}:
        raise HTTPException(status_code=400, detail="仅支持 PDF/Markdown 文件。")

    target_name = f"{result_id}{ext}"
    target_path = UPLOAD_DIR / target_name
    content = await upload.read()
    target_path.write_bytes(content)
    return target_path


def _load_latest_result_path() -> Optional[Path]:
    json_files = sorted(RESULTS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return json_files[0] if json_files else None


def _load_result(path: Path) -> Dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"读取结果失败: {exc}") from exc


def _collect_nodes(structure: List[Dict]) -> List[Dict]:
    """广度优先收集所有节点，便于树搜索与上下文映射。"""
    queue = list(structure)
    nodes: List[Dict] = []
    while queue:
        node = queue.pop(0)
        nodes.append(
            {
                "node_id": node.get("node_id"),
                "title": node.get("title", "未命名"),
                "summary": node.get("summary") or node.get("prefix_summary") or "",
                "start_index": node.get("start_index"),
                "end_index": node.get("end_index"),
                "line_num": node.get("line_num"),
                "text": node.get("text"),
                "nodes": node.get("nodes") or [],
            }
        )
        queue.extend(node.get("nodes") or [])
    return nodes


def _format_range(start: Optional[int], end: Optional[int]) -> str:
    if start and end:
        return f"{start}-{end}"
    if start:
        return f"{start}-?"
    if end:
        return f"?-{end}"
    return "未知范围"


def _build_tree_outline(nodes: List[Dict]) -> str:
    """构造树搜索提示中的节点清单，限制摘要长度避免提示过长。"""
    lines: List[str] = []
    for node in nodes:
        node_id = node.get("node_id")
        if not node_id:
            continue
        summary = (node.get("summary") or "").replace("\n", " ").strip()
        if len(summary) > 180:
            summary = summary[:180] + "..."
        lines.append(f"- {node_id}: {node.get('title', '未命名')}（{_format_range(node.get('start_index'), node.get('end_index'))}） - {summary}")
    return "\n".join(lines)


def _extract_markdown_text(node_id: str, nodes: List[Dict], source_path: Path) -> str:
    """基于行号粗略提取 Markdown 节点文本，若失败返回空字符串。"""
    try:
        lines = source_path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return ""

    sorted_nodes = [n for n in nodes if n.get("line_num")]
    sorted_nodes.sort(key=lambda n: n["line_num"])

    current_index = next((i for i, n in enumerate(sorted_nodes) if n.get("node_id") == node_id), -1)
    if current_index == -1:
        return ""

    start_line = sorted_nodes[current_index]["line_num"] - 1
    end_line = len(lines)
    for later in sorted_nodes[current_index + 1 :]:
        if later["line_num"] > start_line + 1:
            end_line = later["line_num"] - 1
            break

    return "\n".join(lines[start_line:end_line])


def _get_node_text(node: Dict, nodes: List[Dict], source_path: Optional[Path]) -> str:
    """优先使用节点原文，其次按文件类型提取，最后回落摘要。"""
    if node.get("text"):
        return node["text"]

    if source_path and source_path.exists():
        suffix = source_path.suffix.lower()
        if suffix == ".pdf" and node.get("start_index") and node.get("end_index"):
            try:
                return get_text_of_pages(str(source_path), int(node["start_index"]), int(node["end_index"]), tag=True)
            except Exception as exc:  # noqa: BLE001
                print(f"[检索日志] PDF 提取失败: {exc}")
        if suffix in {".md", ".markdown"} and node.get("node_id"):
            text = _extract_markdown_text(node["node_id"], nodes, source_path)
            if text:
                return text

    return node.get("summary") or node.get("prefix_summary") or ""


def _build_history_text(history: List[Dict[str, str]]) -> str:
    if not history:
        return ""
    trimmed = history[-5:]
    return "\n".join(f"{item['role']}: {item['content']}" for item in trimmed)


def _parse_tree_search_reply(content: str) -> List[str]:
    """尽量宽松解析树搜索返回的 node_list，先正则提取，再回落 JSON 解析。"""
    if "node_list" not in content:
        return []

    # 直接正则抓取 node_list，避免非 JSON 响应触发报错日志
    match = re.search(r'"?node_list"?\s*:\s*\[(.*?)\]', content, flags=re.IGNORECASE | re.DOTALL)
    if match:
        raw_items = match.group(1)
        picked = []
        for part in raw_items.split(","):
            cleaned = part.strip().strip("\"").strip("'")
            if cleaned:
                picked.append(cleaned)
        if picked:
            return picked

    # 回落 extract_json/json.loads，必要时才尝试
    try:
        parsed = extract_json(content)
        if isinstance(parsed, dict) and parsed.get("node_list"):
            return [str(nid) for nid in parsed["node_list"]]
    except Exception:
        pass

    try:
        parsed = json.loads(content)
        if isinstance(parsed, dict) and parsed.get("node_list"):
            return [str(nid) for nid in parsed["node_list"]]
    except Exception:
        pass

    return []


def _raise_llm_error(exc: Exception, stage: str) -> None:
    """统一将 LLM 调用错误转换为 HTTPException，503 优先提示服务不可用。"""
    msg = str(exc)
    if "503" in msg or "Service Unavailable" in msg:
        raise HTTPException(status_code=503, detail=f"{stage}模型暂不可用，请稍后重试或检查配置。") from exc
    raise HTTPException(status_code=500, detail=f"{stage}模型调用失败：{exc}") from exc


def _wrap_result(doc_output: Dict, source_name: str, result_id: str) -> Dict:
    return {
        "id": result_id,
        "source_file": source_name,
        "created_at": datetime.utcnow().isoformat(),
        "doc_name": doc_output.get("doc_name", Path(source_name).stem),
        "doc_description": doc_output.get("doc_description"),
        "structure": doc_output.get("structure", []),
    }


def _validate_processing_config(opt) -> None:
    if not opt.openai_api_key:
        raise HTTPException(status_code=400, detail="缺少处理端模型配置，请在 config.yaml 中设置 openai_api_key。")


def _load_demo_config():
    return config_loader.load()


def _process_pdf(path: Path, opt) -> Dict:
    return page_index_main(str(path), opt)


def _process_markdown(path: Path, opt) -> Dict:
    return asyncio.run(
        md_to_tree(
            md_path=str(path),
            if_thinning=False,
            min_token_threshold=5000,
            if_add_node_summary=opt.if_add_node_summary,
            summary_token_threshold=200,
            model=opt.model,
            if_add_doc_description=opt.if_add_doc_description,
            if_add_node_text=opt.if_add_node_text,
            if_add_node_id=opt.if_add_node_id,
        )
    )


async def _run_processing(path: Path) -> Dict:
    opt = _load_demo_config()
    _validate_processing_config(opt)

    ext = path.suffix.lower()
    if ext == ".pdf":
        return await asyncio.to_thread(_process_pdf, path, opt)
    return await asyncio.to_thread(_process_markdown, path, opt)


def _load_chat_settings(opt) -> Dict[str, str]:
    """从配置加载 OpenAI 兼容设置。"""
    return {
        "provider": "openai",
        "base_url": (opt.openai_base_url or "").rstrip("/"),
        "model": opt.model,
        "api_key": opt.openai_api_key,
    }


def _chat_with_model(prompt: str, settings: Dict[str, str]) -> str:
    client = openai.OpenAI(base_url=settings["base_url"], api_key=settings["api_key"], timeout=60.0)
    response = client.chat.completions.create(
        model=settings["model"],
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2,
        max_tokens=8192,
    )
    return response.choices[0].message.content


@app.get("/", response_class=HTMLResponse)
async def serve_index():
    return HTMLResponse(INDEX_HTML)


@app.post("/api/upload")
async def upload_and_process(file: UploadFile = File(...)):
    result_id = _build_result_id(file.filename or "result")
    try:
        saved_path = await _save_upload_file(file, result_id)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"保存文件失败: {exc}") from exc

    try:
        doc_output = await _run_processing(saved_path)
    except HTTPException:
        saved_path.unlink(missing_ok=True)
        raise
    except Exception as exc:  # noqa: BLE001
        saved_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"处理失败: {exc}") from exc

    result_payload = _wrap_result(doc_output, saved_path.name, result_id)
    result_path = RESULTS_DIR / f"{result_id}.json"
    result_path.write_text(json.dumps(result_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "id": result_id,
        "message": "处理完成",
        "doc_name": result_payload["doc_name"],
        "created_at": result_payload["created_at"],
    }


@app.get("/api/results")
async def list_results():
    files = sorted(RESULTS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    items = []
    for fp in files:
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
            items.append(
                {
                    "id": data.get("id") or fp.stem,
                    "doc_name": data.get("doc_name", fp.stem),
                    "source_file": data.get("source_file", ""),
                    "created_at": data.get("created_at"),
                }
            )
        except Exception:
            continue
    return {"items": items}


@app.get("/api/results/{result_id}")
async def read_result(result_id: str):
    target = RESULTS_DIR / f"{result_id}.json"
    if not target.exists():
        raise HTTPException(status_code=404, detail="结果不存在")
    return _load_result(target)


@app.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest = Body(...)):
    target_path: Optional[Path]
    if req.result_id:
        target_path = RESULTS_DIR / f"{req.result_id}.json"
        if not target_path.exists():
            raise HTTPException(status_code=404, detail="指定的结果不存在，请先上传文件。")
    else:
        target_path = _load_latest_result_path()
        if not target_path:
            raise HTTPException(status_code=400, detail="暂无处理结果，请先上传文档完成一次处理。")

    data = _load_result(target_path)
    structure = data.get("structure") or []
    if not structure:
        raise HTTPException(status_code=400, detail="结果结构为空，无法生成回复。")

    source_file = data.get("source_file")
    source_path: Optional[Path] = None
    if source_file:
        candidate = UPLOAD_DIR / source_file
        if candidate.exists():
            source_path = candidate

    opt = _load_demo_config()
    chat_settings = _load_chat_settings(opt)

    nodes = _collect_nodes(structure)
    node_map = {n["node_id"]: n for n in nodes if n.get("node_id")}
    if not node_map:
        raise HTTPException(status_code=400, detail="结果缺少节点编号，无法进行树搜索。")

    tree_outline = _build_tree_outline(nodes)
    doc_name = data.get("doc_name") or target_path.stem

    # 控制台日志
    print(f"\n[检索日志] 文档: {doc_name}")
    print(f"[检索日志] 节点总数: {len(node_map)}")
    print(f"[检索日志] 用户问题: {req.message}\n")

    tree_search_prompt = (
        "你是 PageIndex 树搜索助手，需要从节点列表中选出最可能包含答案的 node_id。\n"
        f"文档：{doc_name}\n"
        "节点列表（node_id | 标题 | 页码范围 | 摘要）：\n"
        f"{tree_outline}\n"
        f"用户问题：{req.message}\n"
        '请仅返回 JSON，字段包含 node_list（数组），例如 {"thinking": "...", "node_list": ["0001","0002"]}，不要输出其他文本。'
    )

    try:
        tree_reply = await asyncio.to_thread(_chat_with_model, tree_search_prompt, chat_settings)
        print("[检索日志] 树搜索原始模型输出：")
        print(tree_reply)
        picked_ids = _parse_tree_search_reply(tree_reply)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        _raise_llm_error(exc, "树搜索")

    picked_ids = [str(nid) for nid in picked_ids if str(nid) in node_map][:3]
    if not picked_ids:
        picked_ids = list(node_map.keys())[:3]

    selected_nodes = [node_map[nid] for nid in picked_ids]
    context_blocks: List[str] = []
    references: List[str] = []
    for node in selected_nodes:
        range_text = _format_range(node.get("start_index"), node.get("end_index"))
        node_text = _get_node_text(node, nodes, source_path)
        context_blocks.append(f"[{node.get('node_id')}] {node.get('title', '未命名')}（{range_text}）\n{node_text}")
        references.append(f"- {node.get('title', '未命名')}（{range_text}，node_id: {node.get('node_id')}）")

    session_id = req.session_id or str(uuid.uuid4())
    history = CHAT_SESSIONS.get(session_id, [])
    history_text = _build_history_text(history)

    context_text = "\n\n".join(context_blocks)
    final_prompt_parts = [
        "你是 PageIndex 本地对话助手，请严格依据提供的节点内容回答问题，无法回答时请如实说明。",
        f"文档：{doc_name}",
        f"用户问题：{req.message}",
        "节点内容：",
        context_text,
    ]
    if history_text:
        final_prompt_parts.append(f"历史对话：\n{history_text}")
    final_prompt = "\n".join(final_prompt_parts)

    try:
        reply = await asyncio.to_thread(_chat_with_model, final_prompt, chat_settings)
        print("[检索日志] 对话原始模型输出：")
        print(reply)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        _raise_llm_error(exc, "对话")

    reply_with_refs = reply + "\n\n---\n**引用文档:**\n" + "\n".join(references)

    history = [*history, {"role": "user", "content": req.message}, {"role": "assistant", "content": reply_with_refs}]
    CHAT_SESSIONS[session_id] = history

    return ChatResponse(
        session_id=session_id,
        reply=reply_with_refs,
        history=history,
        result_id=data.get("id") or target_path.stem,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("demo_web.app:app", host="localhost", port=8000, reload=False)
