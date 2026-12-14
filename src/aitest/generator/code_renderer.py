"""从 LLM 响应中提取 Python 代码"""

import re


def extract_python_code(text: str) -> str:
    """从 LLM 响应中提取 Python 代码

    支持：
    1. 纯 Python 代码（无 markdown）
    2. ```python ... ``` 代码块
    3. ``` ... ``` 代码块
    """
    text = text.strip()

    # 尝试提取 ```python ... ``` 代码块
    pattern = r"```(?:python)?\s*\n(.*?)```"
    matches = re.findall(pattern, text, re.DOTALL)
    if matches:
        # 如果有多个代码块，合并
        return "\n\n".join(m.strip() for m in matches)

    # 如果看起来已经是纯 Python 代码
    if _looks_like_python(text):
        return text

    return text


def _looks_like_python(text: str) -> bool:
    """简单判断文本是否看起来像 Python 代码"""
    indicators = ["import ", "def ", "class ", "assert ", "from ", "pytest"]
    return any(indicator in text for indicator in indicators)
