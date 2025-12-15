"""统一配置模块"""

from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass
class Config:
    """PageIndex 配置类

    Args:
        api_key: OpenAI API Key（必填）
        base_url: API 基础 URL
        model: 模型名称
        timeout: 请求超时（秒）
        retry: 重试次数
        rate_limit: 限速配置 (max_requests, period_seconds)，None 表示不限速
        llm_max_concurrency: LLM 全局并发 worker 数量（仅影响异步 achat）
        encoding_name: token 计数编码名称
        if_add_node_summary: 是否添加节点摘要
        if_add_doc_description: 是否添加文档描述
        if_add_node_text: 是否添加节点文本
        if_add_node_id: 是否添加节点 ID
        toc_check_page_num: TOC 检查页数
        max_page_num_each_node: 每个节点最大页数
        max_token_num_each_node: 每个节点最大 token 数
        toc_max_rounds: TOC 解析续写最大轮次
        toc_max_depth: 大节点递归拆分最大深度
        toc_timeout_seconds: TOC 解析整体超时（秒），None 表示不启用
        pdf_parser: PDF 解析器（PyMuPDF 或 PyPDF2）
        if_thinning: 是否对 Markdown 树进行精简（thinning）
        min_token_threshold: Markdown thinning 的最小 token 阈值
        summary_token_threshold: Markdown 节点摘要的 token 阈值
    """

    api_key: str
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    timeout: float = 60.0
    retry: int = 3
    rate_limit: tuple[int, float] | None = None
    llm_max_concurrency: int = 8
    encoding_name: str = "o200k_base"

    # 输出相关
    if_add_node_summary: str = "no"
    if_add_doc_description: str = "yes"
    if_add_node_text: str = "no"
    if_add_node_id: str = "yes"

    # PDF 相关配置
    toc_check_page_num: int = 20
    max_page_num_each_node: int = 10
    max_token_num_each_node: int = 20000
    toc_max_rounds: int = 6
    toc_max_depth: int = 6
    toc_timeout_seconds: float | None = None
    pdf_parser: str = "PyMuPDF"

    # Markdown 相关配置（与官方 md_to_tree 参数对齐）
    if_thinning: bool = False
    min_token_threshold: int = 5000
    summary_token_threshold: int = 200

    def merge(self, **overrides) -> "Config":
        """合并覆盖配置"""
        return replace(self, **overrides)
