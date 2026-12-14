"""知识存储引擎 - 基于 SQLite 持久化测试经验数据"""

import json
import logging
from datetime import datetime
from pathlib import Path

import aiosqlite

from aitest.config import settings
from aitest.models.knowledge_schema import (
    DefectRecord,
    QualityTrend,
    TestRecord,
)

logger = logging.getLogger(__name__)


class KnowledgeStore:
    """知识存储引擎

    使用 SQLite 存储测试结果、缺陷信息，支持按端点查询相似测试和缺陷模式。
    数据库文件默认位于 .aitest/knowledge.db，可通过配置修改。
    """

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or settings.knowledge_db_path
        self._db: aiosqlite.Connection | None = None

    async def init_db(self) -> None:
        """初始化数据库，创建所需的表结构"""
        # 确保目录存在
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._db = await aiosqlite.connect(str(self.db_path))
        self._db.row_factory = aiosqlite.Row

        await self._db.executescript("""
            CREATE TABLE IF NOT EXISTS test_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                test_id TEXT NOT NULL,
                endpoint TEXT NOT NULL DEFAULT '',
                method TEXT NOT NULL DEFAULT '',
                outcome TEXT NOT NULL DEFAULT '',
                duration REAL DEFAULT 0.0,
                message TEXT DEFAULT '',
                metadata TEXT DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS defect_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                endpoint TEXT NOT NULL DEFAULT '',
                method TEXT NOT NULL DEFAULT '',
                defect_type TEXT NOT NULL DEFAULT '',
                description TEXT DEFAULT '',
                test_id TEXT DEFAULT '',
                severity TEXT DEFAULT 'medium',
                metadata TEXT DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_test_endpoint
                ON test_records(endpoint, method);
            CREATE INDEX IF NOT EXISTS idx_test_outcome
                ON test_records(outcome);
            CREATE INDEX IF NOT EXISTS idx_test_created
                ON test_records(created_at);
            CREATE INDEX IF NOT EXISTS idx_defect_endpoint
                ON defect_records(endpoint, method);
            CREATE INDEX IF NOT EXISTS idx_defect_type
                ON defect_records(defect_type);
        """)
        await self._db.commit()
        logger.info("知识库已初始化: %s", self.db_path)

    async def close(self) -> None:
        """关闭数据库连接"""
        if self._db:
            await self._db.close()
            self._db = None

    async def _ensure_db(self) -> aiosqlite.Connection:
        """确保数据库已连接"""
        if self._db is None:
            await self.init_db()
        assert self._db is not None
        return self._db

    # ── 写入操作 ──────────────────────────────────────────────────

    async def save_test_result(
        self,
        test_id: str,
        endpoint: str,
        result: str,
        metadata: dict | None = None,
        *,
        method: str = "",
        duration: float = 0.0,
        message: str = "",
    ) -> int:
        """保存测试结果

        Args:
            test_id: 测试用例标识（如 pytest nodeid）
            endpoint: API 端点路径
            result: 执行结果（passed/failed/error/skipped）
            metadata: 附加元数据
            method: HTTP 方法
            duration: 执行耗时
            message: 失败/错误信息

        Returns:
            插入记录的 ID
        """
        db = await self._ensure_db()
        now = datetime.now().isoformat()
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)

        cursor = await db.execute(
            """INSERT INTO test_records
               (test_id, endpoint, method, outcome, duration, message, metadata, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (test_id, endpoint, method, result, duration, message, meta_json, now),
        )
        await db.commit()
        record_id = cursor.lastrowid or 0
        logger.debug("保存测试结果: test_id=%s, endpoint=%s, result=%s", test_id, endpoint, result)
        return record_id

    async def save_defect(self, defect_info: dict) -> int:
        """保存缺陷信息

        Args:
            defect_info: 缺陷字典，应包含 endpoint, method, defect_type, description 等字段

        Returns:
            插入记录的 ID
        """
        db = await self._ensure_db()
        now = datetime.now().isoformat()
        meta_json = json.dumps(defect_info.get("metadata", {}), ensure_ascii=False)

        cursor = await db.execute(
            """INSERT INTO defect_records
               (endpoint, method, defect_type, description, test_id, severity, metadata, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                defect_info.get("endpoint", ""),
                defect_info.get("method", ""),
                defect_info.get("defect_type", ""),
                defect_info.get("description", ""),
                defect_info.get("test_id", ""),
                defect_info.get("severity", "medium"),
                meta_json,
                now,
            ),
        )
        await db.commit()
        record_id = cursor.lastrowid or 0
        logger.debug("保存缺陷记录: endpoint=%s, type=%s", defect_info.get("endpoint"), defect_info.get("defect_type"))
        return record_id

    # ── 查询操作 ──────────────────────────────────────────────────

    async def query_similar_tests(self, endpoint: str, method: str = "") -> list[TestRecord]:
        """查询相似端点的历史测试记录

        支持精确匹配和路径前缀匹配（忽略路径参数部分）。

        Args:
            endpoint: API 端点路径
            method: HTTP 方法（空则不限）

        Returns:
            匹配的测试记录列表，按时间倒序
        """
        db = await self._ensure_db()

        # 构建路径模式：将 {param} 替换为 % 实现模糊匹配
        pattern = endpoint
        # 同时查询精确匹配和基础路径匹配
        base_path = endpoint.split("{")[0].rstrip("/") if "{" in endpoint else endpoint

        if method:
            rows = await db.execute_fetchall(
                """SELECT * FROM test_records
                   WHERE (endpoint = ? OR endpoint LIKE ?) AND method = ?
                   ORDER BY created_at DESC LIMIT 50""",
                (endpoint, f"{base_path}%", method.upper()),
            )
        else:
            rows = await db.execute_fetchall(
                """SELECT * FROM test_records
                   WHERE endpoint = ? OR endpoint LIKE ?
                   ORDER BY created_at DESC LIMIT 50""",
                (endpoint, f"{base_path}%"),
            )

        return [self._row_to_test_record(row) for row in rows]

    async def query_defect_patterns(self, endpoint: str = "") -> list[DefectRecord]:
        """查询缺陷模式

        Args:
            endpoint: API 端点（空则查全部）

        Returns:
            缺陷记录列表
        """
        db = await self._ensure_db()

        if endpoint:
            base_path = endpoint.split("{")[0].rstrip("/") if "{" in endpoint else endpoint
            rows = await db.execute_fetchall(
                """SELECT * FROM defect_records
                   WHERE endpoint = ? OR endpoint LIKE ?
                   ORDER BY created_at DESC LIMIT 100""",
                (endpoint, f"{base_path}%"),
            )
        else:
            rows = await db.execute_fetchall(
                """SELECT * FROM defect_records
                   ORDER BY created_at DESC LIMIT 100""",
            )

        return [self._row_to_defect_record(row) for row in rows]

    async def get_stats(self) -> dict:
        """获取知识库统计信息

        Returns:
            包含总测试数、通过率、缺陷数等统计的字典
        """
        db = await self._ensure_db()

        # 测试记录统计
        row = await db.execute_fetchall(
            """SELECT
                COUNT(*) as total,
                SUM(CASE WHEN outcome='passed' THEN 1 ELSE 0 END) as passed,
                SUM(CASE WHEN outcome='failed' THEN 1 ELSE 0 END) as failed,
                SUM(CASE WHEN outcome='error' THEN 1 ELSE 0 END) as errors,
                AVG(duration) as avg_duration,
                COUNT(DISTINCT endpoint) as unique_endpoints
               FROM test_records"""
        )
        test_stats = dict(row[0]) if row else {}

        # 缺陷记录统计
        defect_row = await db.execute_fetchall(
            """SELECT
                COUNT(*) as total_defects,
                COUNT(DISTINCT defect_type) as unique_types,
                COUNT(DISTINCT endpoint) as affected_endpoints
               FROM defect_records"""
        )
        defect_stats = dict(defect_row[0]) if defect_row else {}

        total = test_stats.get("total", 0) or 0
        passed = test_stats.get("passed", 0) or 0

        return {
            "test_records": {
                "total": total,
                "passed": passed,
                "failed": test_stats.get("failed", 0) or 0,
                "errors": test_stats.get("errors", 0) or 0,
                "pass_rate": passed / total if total > 0 else 0.0,
                "avg_duration": test_stats.get("avg_duration", 0.0) or 0.0,
                "unique_endpoints": test_stats.get("unique_endpoints", 0) or 0,
            },
            "defect_records": {
                "total": defect_stats.get("total_defects", 0) or 0,
                "unique_types": defect_stats.get("unique_types", 0) or 0,
                "affected_endpoints": defect_stats.get("affected_endpoints", 0) or 0,
            },
        }

    # ── 内部工具方法 ──────────────────────────────────────────────

    @staticmethod
    def _row_to_test_record(row) -> TestRecord:
        """将数据库行转换为 TestRecord 模型"""
        d = dict(row)
        meta_str = d.get("metadata", "{}")
        try:
            meta = json.loads(meta_str) if isinstance(meta_str, str) else meta_str
        except json.JSONDecodeError:
            meta = {}
        return TestRecord(
            id=d.get("id", 0),
            test_id=d.get("test_id", ""),
            endpoint=d.get("endpoint", ""),
            method=d.get("method", ""),
            outcome=d.get("outcome", ""),
            duration=d.get("duration", 0.0),
            message=d.get("message", ""),
            metadata=meta,
            created_at=d.get("created_at", ""),
        )

    @staticmethod
    def _row_to_defect_record(row) -> DefectRecord:
        """将数据库行转换为 DefectRecord 模型"""
        d = dict(row)
        meta_str = d.get("metadata", "{}")
        try:
            meta = json.loads(meta_str) if isinstance(meta_str, str) else meta_str
        except json.JSONDecodeError:
            meta = {}
        return DefectRecord(
            id=d.get("id", 0),
            endpoint=d.get("endpoint", ""),
            method=d.get("method", ""),
            defect_type=d.get("defect_type", ""),
            description=d.get("description", ""),
            test_id=d.get("test_id", ""),
            severity=d.get("severity", "medium"),
            metadata=meta,
            created_at=d.get("created_at", ""),
        )
