from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from agentops_assessment.backend import database


def tokenize(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9-]+|[\u4e00-\u9fff]", text.lower())


def cosine_score(query_tokens: list[str], doc_tokens: list[str]) -> float:
    if not query_tokens or not doc_tokens:
        return 0.0
    q = Counter(query_tokens)
    d = Counter(doc_tokens)
    dot = sum(q[token] * d[token] for token in q.keys() & d.keys())
    q_norm = math.sqrt(sum(v * v for v in q.values()))
    d_norm = math.sqrt(sum(v * v for v in d.values()))
    if not q_norm or not d_norm:
        return 0.0
    return dot / (q_norm * d_norm)


class KnowledgeIndex:
    """Lightweight permission-aware local retrieval index."""

    def search(
        self,
        query: str,
        user_permissions: list[str],
        top_k: int = 3,
    ) -> dict[str, Any]:
        query_tokens = tokenize(query)
        with database.connect() as conn:
            database.init_db(conn)
            rows = conn.execute(
                """
                SELECT id, doc_id, source_path, title, permission, content
                FROM knowledge_chunks
                """
            ).fetchall()

        visible_rows = [
            row
            for row in rows
            if row["permission"] == "knowledge:read" or row["permission"] in user_permissions
        ]
        filtered_doc_ids = sorted(
            {
                row["doc_id"]
                for row in rows
                if row["permission"] not in user_permissions and row["permission"] != "knowledge:read"
            }
        )

        ranked_rows = sorted(
            visible_rows,
            key=lambda row: cosine_score(
                query_tokens,
                tokenize(f"{row['title']} {row['content']}"),
            ),
            reverse=True,
        )
        selected_rows = ranked_rows[:top_k]
        citations = [
            {
                "doc_id": row["doc_id"],
                "title": row["title"],
                "source_path": row["source_path"],
                "chunk_id": row["id"],
            }
            for row in selected_rows
        ]
        if citations:
            cited_titles = "、".join(citation["title"] for citation in citations)
            answer = (
                "已基于用户可见的知识库规则生成库存处理参考。"
                f"本次引用 {len(citations)} 个片段，来源包括：{cited_titles}。"
            )
        else:
            answer = "未找到当前用户可见且相关的知识库规则。"

        return {
            "answer": answer,
            "citations": citations,
            "filtered_doc_ids": filtered_doc_ids,
        }
