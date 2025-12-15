"""PageIndex 最小化调用示例（覆盖 PDF/Markdown + 同步/异步）。

前置：
1) 配置环境变量（或在项目根目录创建 `.env`）：
   CHATGPT_API_KEY=your_openai_key_here
2) 可选：如需使用 OpenAI 兼容端点/自定义模型，可设置 `OPENAI_BASE_URL` / `OPENAI_MODEL`

用法（四种组合）：
1) 同步 + Markdown：
   python test_client.py --sync --md
2) 同步 + PDF：
   python test_client.py --sync --pdf
3) 异步 + Markdown：
   python test_client.py --async --md
4) 异步 + PDF：
   python test_client.py --async --pdf

兼容旧用法：
- python test_client.py [doc_path] [question]

可选参数：
- 指定文档：`--doc path/to/doc.pdf|doc.md`（优先级高于 --pdf/--md 与位置参数 doc_path）
- 指定问题：`--question "..."`（优先级高于位置参数 question）
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from pageindex import (
    PageIndex,
    build_answer_prompt,
    build_tree_search_prompt,
    collect_node_context,
    create_node_mapping,
    strip_fields,
)
from pageindex.utils import extract_json


ROOT_DIR = Path(__file__).resolve().parent


def _load_api_key() -> str:
    load_dotenv(ROOT_DIR / ".env")
    api_key = os.getenv("CHATGPT_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("缺少 OpenAI API Key（CHATGPT_API_KEY 或 OPENAI_API_KEY）")
    return api_key


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PageIndex 最小化调用示例")

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sync", action="store_true", help="使用同步客户端 PageIndex（默认）")
    mode.add_argument(
        "--async",
        dest="use_async",
        action="store_true",
        help="使用异步客户端 AsyncPageIndex",
    )

    doc_group = parser.add_mutually_exclusive_group()
    doc_group.add_argument(
        "--md",
        action="store_true",
        help="使用内置 Markdown 示例：tests/rag.md（默认）",
    )
    doc_group.add_argument("--pdf", action="store_true", help="使用内置 PDF 示例：tests/rag.pdf")

    parser.add_argument("--doc", type=str, default=None, help="指定文档路径（.md/.pdf）")
    parser.add_argument("--question", type=str, default=None, help="指定检索问题")
    parser.add_argument("--index-dir", type=str, default=None, help="索引输出目录（默认：data/）")
    parser.add_argument(
        "--no-save-index",
        action="store_true",
        help="不保存索引结果（默认会保存到 data/ 下）",
    )

    # 兼容旧用法：python test_client.py [doc_path] [question]
    parser.add_argument(
        "doc_path_pos",
        nargs="?",
        default=None,
        help="文档路径（兼容旧用法）",
    )
    parser.add_argument(
        "question_pos",
        nargs="?",
        default=None,
        help="问题（兼容旧用法）",
    )

    return parser.parse_args(argv)


def _resolve_doc_path(args: argparse.Namespace) -> Path:
    if args.doc:
        doc_path = Path(args.doc)
    elif args.doc_path_pos:
        doc_path = Path(args.doc_path_pos)
    elif args.pdf:
        doc_path = ROOT_DIR / "tests" / "rag.pdf"
    else:
        doc_path = ROOT_DIR / "tests" / "rag.md"

    if not doc_path.exists():
        raise FileNotFoundError(f"文档不存在：{doc_path}")
    return doc_path


def _build_index_options(doc_path: Path) -> dict:
    index_options: dict = {
        "if_add_node_id": "yes",
        "if_add_node_summary": "yes",
    }
    if doc_path.suffix.lower() in (".md", ".markdown"):
        index_options["if_add_node_text"] = "yes"
    return index_options


def _resolve_question(args: argparse.Namespace) -> str:
    return (
        args.question
        or args.question_pos
        or "Max–Min semantic chunking 的步骤是什么？"
    )


def _resolve_index_dir(args: argparse.Namespace) -> Path:
    if args.index_dir:
        return Path(args.index_dir)
    return ROOT_DIR / "data"


def _save_index_result(index_result: dict, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(index_result, f, indent=2, ensure_ascii=False)


def run_sync(doc_path: Path, question: str, *, index_out: Path | None) -> dict:
    api_key = _load_api_key()
    with PageIndex(
        api_key=api_key,
        base_url=os.getenv("OPENAI_BASE_URL"),
        model=os.getenv("OPENAI_MODEL") or os.getenv("MODEL"),
    ) as client:
        t0 = time.perf_counter()
        print(f"[1/3] 开始建立索引：{doc_path}", file=sys.stderr)
        result = client.index(str(doc_path), **_build_index_options(doc_path))
        print(f"[1/3] 索引建立完成，用时 {time.perf_counter() - t0:.2f}s", file=sys.stderr)

        if index_out is not None:
            _save_index_result(result, index_out)
            print(f"[1/3] 索引文件已保存：{index_out}", file=sys.stderr)

        structure = result.get("structure") or []
        node_map = create_node_mapping(structure)
        tree_without_text = strip_fields(structure)

        print("[2/3] 开始结构树检索…", file=sys.stderr)
        search_prompt = build_tree_search_prompt(question, tree_without_text)
        search_raw = client.llm_client.chat(search_prompt)
        search_json = extract_json(search_raw) or {}
        node_ids = search_json.get("node_list") or list(node_map.keys())

        print("[3/3] 开始生成答案…", file=sys.stderr)
        context = collect_node_context(node_ids, node_map)
        answer_prompt = build_answer_prompt(context, question)
        answer = client.llm_client.chat(answer_prompt)

    return {
        "mode": "sync",
        "doc": str(doc_path),
        "question": question,
        "node_list": node_ids,
        "index_node_count": len(node_map),
        "index_file": str(index_out) if index_out is not None else None,
        "answer": answer,
    }


async def run_async(doc_path: Path, question: str, *, index_out: Path | None) -> dict:
    from pageindex import AsyncPageIndex

    api_key = _load_api_key()
    async with AsyncPageIndex(
        api_key=api_key,
        base_url=os.getenv("OPENAI_BASE_URL"),
        model=os.getenv("OPENAI_MODEL") or os.getenv("MODEL"),
    ) as client:
        t0 = time.perf_counter()
        print(f"[1/3] 开始建立索引：{doc_path}", file=sys.stderr)
        result = await client.index(str(doc_path), **_build_index_options(doc_path))
        print(f"[1/3] 索引建立完成，用时 {time.perf_counter() - t0:.2f}s", file=sys.stderr)

        if index_out is not None:
            _save_index_result(result, index_out)
            print(f"[1/3] 索引文件已保存：{index_out}", file=sys.stderr)

        structure = result.get("structure") or []
        node_map = create_node_mapping(structure)
        tree_without_text = strip_fields(structure)

        print("[2/3] 开始结构树检索…", file=sys.stderr)
        search_prompt = build_tree_search_prompt(question, tree_without_text)
        search_raw = await client.llm_client.achat(search_prompt)
        search_json = extract_json(search_raw) or {}
        node_ids = search_json.get("node_list") or list(node_map.keys())

        print("[3/3] 开始生成答案…", file=sys.stderr)
        context = collect_node_context(node_ids, node_map)
        answer_prompt = build_answer_prompt(context, question)
        answer = await client.llm_client.achat(answer_prompt)

    return {
        "mode": "async",
        "doc": str(doc_path),
        "question": question,
        "node_list": node_ids,
        "index_node_count": len(node_map),
        "index_file": str(index_out) if index_out is not None else None,
        "answer": answer,
    }


def main() -> None:
    args = _parse_args(sys.argv[1:])
    doc_path = _resolve_doc_path(args)
    question = _resolve_question(args)
    index_dir = _resolve_index_dir(args)
    index_out = None if args.no_save_index else (index_dir / f"{doc_path.stem}_pageindex.json")

    if args.use_async:
        payload = asyncio.run(run_async(doc_path, question, index_out=index_out))
    else:
        payload = run_sync(doc_path, question, index_out=index_out)

    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
