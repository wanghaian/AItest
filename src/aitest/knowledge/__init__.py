"""知识库与持续学习模块

提供测试经验积累、缺陷模式识别、测试增强等功能。
"""

from aitest.knowledge.enhancer import TestEnhancer
from aitest.knowledge.learner import LearningEngine, TestPattern
from aitest.knowledge.store import KnowledgeStore

__all__ = [
    "KnowledgeStore",
    "LearningEngine",
    "TestPattern",
    "TestEnhancer",
]
