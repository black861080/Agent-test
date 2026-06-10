from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from agentops_assessment.backend import database


def tokenize(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9-]+|[一-鿿]", text.lower())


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
    """轻量级本地检索索引。"""

    def search(
        self,
        query: str,
        user_permissions: list[str],
        top_k: int = 3,
    ) -> dict[str, Any]:
        with database.connect() as conn:
            database.init_db(conn)
            rows = conn.execute(
                """
                SELECT id, doc_id, source_path, title, permission, content
                FROM knowledge_chunks
                """
            ).fetchall()

        query_tokens = tokenize(query)
        filtered_doc_ids: set[str] = set()
        visible: list[dict] = []

        for row in rows:
            perm = row["permission"]
            doc_id = row["doc_id"]
            if perm not in user_permissions and perm != "knowledge:read":
                filtered_doc_ids.add(doc_id)
                continue
            chunk_tokens = tokenize(row["content"])
            score = cosine_score(query_tokens, chunk_tokens)
            if score > 0:
                visible.append({
                    "row": row,
                    "score": score,
                })

        visible.sort(key=lambda x: x["score"], reverse=True)
        top = visible[:top_k]

        answer_parts: list[str] = []
        citations: list[dict] = []
        for item in top:
            row = item["row"]
            snippet = row["content"][:200].replace("\n", " ").strip()
            citations.append({
                "doc_id": row["doc_id"],
                "title": row["title"],
                "source_path": row["source_path"],
                "chunk_id": row["id"],
            })
            answer_parts.append(snippet)

        answer = ""
        if answer_parts:
            answer = "根据知识库检索结果：" + "；".join(answer_parts)

        return {
            "answer": answer,
            "citations": citations,
            "filtered_doc_ids": sorted(filtered_doc_ids),
        }
