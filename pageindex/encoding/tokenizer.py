"""Token 编码器和计数工具"""

import logging
import urllib.request
from pathlib import Path
from urllib.error import URLError, HTTPError

import tiktoken
from tiktoken import Encoding
from tiktoken.load import load_tiktoken_bpe

# 本地编码缓存
_LOCAL_ENCODING_CACHE = {}
DEFAULT_ENCODING_NAME = "o200k_base"
ENCODING_URL_TEMPLATE = (
    "https://openaipublic.blob.core.windows.net/encodings/{name}.tiktoken"
)


def _build_o200k_encoding(local_path: Path) -> Encoding | None:
    """基于本地文件构建 o200k_base 编码"""
    if not local_path.exists():
        return None
    mergeable_ranks = load_tiktoken_bpe(str(local_path))

    pat_str = "|".join([
        r"""[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]*[\p{Ll}\p{Lm}\p{Lo}\p{M}]+(?i:'s|'t|'re|'ve|'m|'ll|'d)?""",
        r"""[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]+[\p{Ll}\p{Lm}\p{Lo}\p{M}]*(?i:'s|'t|'re|'ve|'m|'ll|'d)?""",
        r"""\p{N}{1,3}""",
        r""" ?[^\s\p{L}\p{N}]+[\r\n/]*""",
        r"""\s*[\r\n]+""",
        r"""\s+(?!\S)""",
        r"""\s+""",
    ])

    enc = Encoding(
        name="o200k_base",
        pat_str=pat_str,
        mergeable_ranks=mergeable_ranks,
        special_tokens={"<|endoftext|>": 199999, "<|endofprompt|>": 200018},
    )
    return enc


def _download_encoding_file(encoding_name: str, target_path: Path) -> bool:
    """下载指定编码文件到本地"""
    url = ENCODING_URL_TEMPLATE.format(name=encoding_name)
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url) as resp:
            if resp.status != 200:
                logging.warning("下载编码文件失败，状态码：%s", resp.status)
                return False
            data = resp.read()
        with open(target_path, "wb") as f:
            f.write(data)
        return True
    except (HTTPError, URLError) as e:
        logging.warning("下载编码文件失败：%s", e)
        return False
    except Exception as e:
        logging.warning("下载编码文件时出现异常：%s", e)
        return False


def ensure_encoding(encoding_name: str | None = None) -> Encoding:
    """确保编码已加载：优先使用本地文件，没有则下载，最终回退 tiktoken 内置"""
    encoding_name = encoding_name or DEFAULT_ENCODING_NAME

    if encoding_name in _LOCAL_ENCODING_CACHE:
        return _LOCAL_ENCODING_CACHE[encoding_name]

    local_path = Path(__file__).parent.parent / f"{encoding_name}.tiktoken"
    enc = None

    if encoding_name == "o200k_base" and local_path.exists():
        enc = _build_o200k_encoding(local_path)

    if enc is None and not local_path.exists():
        if _download_encoding_file(encoding_name, local_path):
            if encoding_name == "o200k_base":
                enc = _build_o200k_encoding(local_path)

    if enc is None:
        try:
            enc = tiktoken.get_encoding(encoding_name)
        except Exception:
            enc = tiktoken.get_encoding(DEFAULT_ENCODING_NAME)

    _LOCAL_ENCODING_CACHE[encoding_name] = enc
    return enc


def _resolve_encoding(model: str | None = None, encoding_name: str | None = None):
    """统一解析编码，优先使用显式指定的 encoding_name"""
    if encoding_name:
        return ensure_encoding(encoding_name)
    if model:
        try:
            return tiktoken.encoding_for_model(model)
        except KeyError:
            logging.warning("未找到模型 %s 的编码，回退本地编码", model)
    return ensure_encoding(DEFAULT_ENCODING_NAME)


def count_tokens(text, model=None, encoding_name: str | None = None):
    """计算文本的 token 数量"""
    if not text:
        return 0
    enc = _resolve_encoding(model=model, encoding_name=encoding_name)
    return len(enc.encode(text))
