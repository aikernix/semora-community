"""Read only document text referenced by knowledge pages of the current query."""
import re
from urllib.parse import quote

from semora_agent.context_budget import encoded_size
from semora_agent.knowledge_budget import KNOWLEDGE_BYTES
from semora_agent.knowledge_retry import retry_knowledge_step

from .knowledge_conditions import contains
from .knowledge_passages import passage_pages


class MappingSources:
    def __init__(self, client, kb_ids):
        self.client = client
        self.allowed = set(kb_ids)
        self.cache = {}

        self.failed_pages = set()

    async def _document(self, kb, doc):
        info = await retry_knowledge_step("mapping_metadata", lambda: self.client.get_knowledge(doc), timeout=10)
        if not isinstance(info, dict) or info.get("knowledge_base_id") != kb or info.get("id") != doc:
            return []
        result = []
        last_page = None
        for page in range(1, 21):
            async def read_page(page=page):
                data, envelope = await self.client._request(
                    "GET", "/chunks/" + quote(doc, safe=""), params={"page": page, "page_size": 10})
                if not isinstance(data, list) or not isinstance(envelope, dict):
                    raise ValueError("Invalid document page")
                return data, envelope.get("total")

            response = await retry_knowledge_step("mapping_page", read_page, timeout=10)
            if response is None:
                self.failed_pages.add((kb, doc, page))
                # Without a total, allow a probe after a failed page, not 20 blind timeouts.
                if last_page == page or (last_page is None and (kb, doc, page-1) in self.failed_pages):
                    break
                continue
            data, total = response
            if isinstance(total, int) and total > 0:
                last_page = (total + 9) // 10
            for c in data:
                if (not isinstance(c, dict) or c.get("knowledge_base_id") != kb
                        or c.get("knowledge_id") != doc or c.get("chunk_type") != "text"
                        or not c.get("is_enabled") or not isinstance(c.get("id"), str)
                        or not c["id"] or not isinstance(c.get("content"), str)):
                    continue
                result.append({"knowledge_base_id": kb, "document_id": doc, "chunk_id": c["id"],
                               "title": str(info.get("file_name") or info.get("title") or doc),
                               "content": c["content"]})
            if (last_page and page >= last_page) or (not last_page and len(data) < 10):
                break
        return result

    async def passages(self, rows, items, question):
        documents = {}
        for row in rows:
            kb = row.get("knowledge_base_id")
            if not isinstance(kb, str) or kb not in self.allowed:
                continue
            references = row.get("source_refs")
            for ref in references if isinstance(references, list) else []:
                doc = ref.get("document_id") if isinstance(ref, dict) else ref
                if isinstance(doc, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", doc):
                    cited = documents.setdefault((kb, doc), set())
                    refs = row.get("chunk_refs")
                    for chunk in refs if isinstance(refs, list) else []:
                        value = (chunk.get("chunk_id") or chunk.get("id")) if isinstance(chunk, dict) else chunk
                        if isinstance(value, str):
                            cited.add(value)
        terms = {v for x in items for k in ("column", "label", "name")
                 if (v := x["property"].get(k)) and len(v) > 1}
        # Rank full rows, keeping headings and column headers. Do not use draft codes.
        words = {question[i:i+2] for i in range(len(question)-1) if question[i:i+2].isalnum()}
        ranked = {}
        for key, cited in documents.items():
            if key not in self.cache:
                self.cache[key] = await self._document(*key)
            for chunk in self.cache[key]:
                for text in passage_pages(chunk["content"], [])[0]:
                    hits = sum(contains(text, term) for term in terms)
                    overlap = sum(w in text for w in words)
                    score = (hits > 0, chunk["chunk_id"] in cited, overlap, hits)
                    ranked.setdefault((key, text), (score, {**chunk, "content": text}))
        selected = []
        size = 2
        for _, row in sorted(ranked.values(), key=lambda pair: pair[0], reverse=True):
            cost = encoded_size(row) + 1
            if size + cost <= KNOWLEDGE_BYTES:
                selected.append(row)
                size += cost
        return selected
