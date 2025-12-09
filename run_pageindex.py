"""
PageIndex 命令行入口
用于处理 PDF 或 Markdown 文档并生成结构化目录树
"""
import argparse
import os
import json
from pageindex.page_index import page_index_main
from pageindex.page_index_md import md_to_tree
from pageindex.utils import ConfigLoader

if __name__ == "__main__":
    # 设置命令行参数解析器
    parser = argparse.ArgumentParser(description='处理 PDF 或 Markdown 文档并生成结构')
    parser.add_argument('--pdf_path', type=str, help='PDF 文件路径')
    parser.add_argument('--md_path', type=str, help='Markdown 文件路径')
    parser.add_argument('--model', type=str, default='gpt-4o-2024-11-20', help='使用的模型')

    # PDF 专用参数
    parser.add_argument('--toc-check-pages', type=int, default=20,
                      help='检查目录的页数')
    parser.add_argument('--max-pages-per-node', type=int, default=10,
                      help='每个节点最大页数')
    parser.add_argument('--max-tokens-per-node', type=int, default=20000,
                      help='每个节点最大 token 数')

    # 通用参数
    parser.add_argument('--if-add-node-id', type=str, default='yes',
                      help='是否添加节点 ID')
    parser.add_argument('--if-add-node-summary', type=str, default='yes',
                      help='是否添加节点摘要')
    parser.add_argument('--if-add-doc-description', type=str, default='no',
                      help='是否添加文档描述')
    parser.add_argument('--if-add-node-text', type=str, default='no',
                      help='是否添加节点文本')

    # Markdown 专用参数
    parser.add_argument('--if-thinning', type=str, default='no',
                      help='是否进行树结构精简')
    parser.add_argument('--thinning-threshold', type=int, default=5000,
                      help='精简的最小 token 阈值')
    parser.add_argument('--summary-token-threshold', type=int, default=200,
                      help='生成摘要的 token 阈值')
    args = parser.parse_args()

    # 验证输入：必须且只能指定一种文件类型
    if not args.pdf_path and not args.md_path:
        raise ValueError("必须指定 --pdf_path 或 --md_path")
    if args.pdf_path and args.md_path:
        raise ValueError("只能指定 --pdf_path 或 --md_path 其中之一")

    if args.pdf_path:
        # 验证 PDF 文件
        if not args.pdf_path.lower().endswith('.pdf'):
            raise ValueError("PDF 文件必须以 .pdf 结尾")
        if not os.path.isfile(args.pdf_path):
            raise ValueError(f"PDF 文件不存在: {args.pdf_path}")

        # 处理 PDF 文件
        config_loader = ConfigLoader()
        user_opt = {
            'model': args.model,
            'toc_check_page_num': args.toc_check_pages,
            'max_page_num_each_node': args.max_pages_per_node,
            'max_token_num_each_node': args.max_tokens_per_node,
            'if_add_node_id': args.if_add_node_id,
            'if_add_node_summary': args.if_add_node_summary,
            'if_add_doc_description': args.if_add_doc_description,
            'if_add_node_text': args.if_add_node_text,
        }
        opt = config_loader.load(user_opt)

        # 处理 PDF
        toc_with_page_number = page_index_main(args.pdf_path, opt)
        print('解析完成，正在保存...')

        # 保存结果
        pdf_name = os.path.splitext(os.path.basename(args.pdf_path))[0]
        output_dir = './results'
        output_file = f'{output_dir}/{pdf_name}_structure.json'
        os.makedirs(output_dir, exist_ok=True)

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(toc_with_page_number, f, indent=2)

        print(f'结构树已保存至: {output_file}')

    elif args.md_path:
        # 验证 Markdown 文件
        if not args.md_path.lower().endswith(('.md', '.markdown')):
            raise ValueError("Markdown 文件必须以 .md 或 .markdown 结尾")
        if not os.path.isfile(args.md_path):
            raise ValueError(f"Markdown 文件不存在: {args.md_path}")

        # 处理 Markdown 文件
        print('正在处理 Markdown 文件...')
        import asyncio

        config_loader = ConfigLoader()
        user_opt = {
            'model': args.model,
            'if_add_node_summary': args.if_add_node_summary,
            'if_add_doc_description': args.if_add_doc_description,
            'if_add_node_text': args.if_add_node_text,
            'if_add_node_id': args.if_add_node_id
        }
        
        # 加载配置
        opt = config_loader.load(user_opt)

        toc_with_page_number = asyncio.run(md_to_tree(
            md_path=args.md_path,
            if_thinning=args.if_thinning.lower() == 'yes',
            min_token_threshold=args.thinning_threshold,
            if_add_node_summary=opt.if_add_node_summary,
            summary_token_threshold=args.summary_token_threshold,
            model=opt.model,
            if_add_doc_description=opt.if_add_doc_description,
            if_add_node_text=opt.if_add_node_text,
            if_add_node_id=opt.if_add_node_id
        ))

        print('解析完成，正在保存...')

        # 保存结果
        md_name = os.path.splitext(os.path.basename(args.md_path))[0]
        output_dir = './results'
        output_file = f'{output_dir}/{md_name}_structure.json'
        os.makedirs(output_dir, exist_ok=True)

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(toc_with_page_number, f, indent=2, ensure_ascii=False)

        print(f'结构树已保存至: {output_file}')
