"""文档加载和分片服务 - 支持章节感知三级分块"""
import os
import re
from typing import Dict, List, Tuple

from langchain_text_splitters import RecursiveCharacterTextSplitter


class DocumentLoader:
    """
    文档加载和分片服务。
    流程：文档 → Markdown（保留结构）→ 按标题拆分章节 → 每章节内三级滑动窗口分块
    """

    def __init__(self, chunk_size: int = 500, chunk_overlap: int = 50):
        level_1_size    = max(1200, chunk_size * 2)
        level_1_overlap = max(240,  chunk_overlap * 2)
        level_2_size    = max(600,  chunk_size)
        level_2_overlap = max(120,  chunk_overlap)
        level_3_size    = max(300,  chunk_size // 2)
        level_3_overlap = max(60,   chunk_overlap // 2)

        _sep = ["\n\n", "\n", "。", "！", "？", "，", "、", " ", ""]

        self._splitter_level_1 = RecursiveCharacterTextSplitter(
            chunk_size=level_1_size, chunk_overlap=level_1_overlap,
            add_start_index=True, separators=_sep,
        )
        self._splitter_level_2 = RecursiveCharacterTextSplitter(
            chunk_size=level_2_size, chunk_overlap=level_2_overlap,
            add_start_index=True, separators=_sep,
        )
        self._splitter_level_3 = RecursiveCharacterTextSplitter(
            chunk_size=level_3_size, chunk_overlap=level_3_overlap,
            add_start_index=True, separators=_sep,
        )

    # ------------------------------------------------------------------
    # Step 1: 文档 → Markdown
    # ------------------------------------------------------------------

    def _to_markdown(self, file_path: str, filename: str) -> str:
        file_lower = filename.lower()
        if file_lower.endswith((".docx", ".doc")):
            return self._docx_to_markdown(file_path)
        elif file_lower.endswith(".pdf"):
            md_text = self._pdf_to_markdown(file_path)
            if self._is_scanned(file_path, md_text):
                md_text = self._ocr_pdf(file_path, filename)
            return md_text
        else:
            raise ValueError(f"不支持的文件类型: {filename}")

    def _docx_to_markdown(self, file_path: str) -> str:
        import docx
        from docx.oxml.ns import qn

        doc = docx.Document(file_path)
        lines: List[str] = []

        for block in doc.element.body:
            tag = block.tag.split("}")[-1] if "}" in block.tag else block.tag

            if tag == "p":
                para = docx.text.paragraph.Paragraph(block, doc)
                text = para.text.strip()
                style = para.style.name if para.style else ""

                if not text:
                    lines.append("")
                    continue

                if style.startswith("Heading"):
                    parts = style.split()
                    try:
                        level = int(parts[-1])
                    except ValueError:
                        level = 1
                    level = max(1, min(level, 6))
                    lines.append(f"{'#' * level} {text}")

                elif style in ("List Paragraph", "List Bullet", "List Number",
                               "列表段落", "项目符号列表", "编号列表"):
                    num_pr = block.find(f".//{qn('w:numPr')}")
                    if num_pr is not None:
                        ilvl_el = num_pr.find(qn("w:ilvl"))
                        indent = int(ilvl_el.get(qn("w:val"), 0)) if ilvl_el is not None else 0
                        prefix = "  " * indent + "- "
                    else:
                        prefix = "- "
                    lines.append(f"{prefix}{text}")

                else:
                    lines.append(text)

            elif tag == "tbl":
                table = docx.table.Table(block, doc)
                md_table = self._table_to_markdown(table)
                lines.append(md_table)

        return "\n\n".join(line for line in lines if line is not None)

    @staticmethod
    def _table_to_markdown(table) -> str:
        rows = []
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            rows.append(cells)

        if not rows:
            return ""

        col_count = max(len(r) for r in rows)
        rows = [r + [""] * (col_count - len(r)) for r in rows]

        header = "| " + " | ".join(rows[0]) + " |"
        separator = "| " + " | ".join(["---"] * col_count) + " |"
        body = "\n".join("| " + " | ".join(r) + " |" for r in rows[1:])

        return "\n".join(filter(None, [header, separator, body]))

    def _pdf_to_markdown(self, file_path: str) -> str:
        import fitz  # pymupdf

        doc = fitz.open(file_path)

        size_counter: Dict[float, int] = {}
        for page in doc:
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        size = round(span["size"], 1)
                        size_counter[size] = size_counter.get(size, 0) + len(span["text"].strip())

        if not size_counter:
            doc.close()
            return ""

        body_size = max(size_counter, key=lambda s: size_counter[s])

        heading_sizes = sorted(
            [s for s in size_counter if s > body_size + 0.5],
            reverse=True,
        )
        heading_map: Dict[float, int] = {
            s: min(i + 1, 3) for i, s in enumerate(heading_sizes)
        }

        lines: List[str] = []
        prev_was_heading = False

        for page in doc:
            for block in page.get_text("dict")["blocks"]:
                if block.get("type") != 0:
                    continue

                block_lines: List[str] = []
                block_is_heading = False
                heading_level = 0

                for line in block.get("lines", []):
                    spans = line.get("spans", [])
                    if not spans:
                        continue

                    dominant_span = max(spans, key=lambda s: len(s["text"]))
                    size = round(dominant_span["size"], 1)
                    flags = dominant_span["flags"]
                    is_bold = bool(flags & 1)

                    line_text = "".join(s["text"] for s in spans).strip()
                    if not line_text:
                        continue

                    if size in heading_map:
                        block_is_heading = True
                        heading_level = heading_map[size]
                        block_lines.append(line_text)
                    elif is_bold and size >= body_size - 0.5:
                        block_is_heading = True
                        heading_level = max(heading_level, len(heading_map) + 1)
                        heading_level = min(heading_level, 6)
                        block_lines.append(line_text)
                    else:
                        block_lines.append(line_text)

                if not block_lines:
                    continue

                text = " ".join(block_lines)

                if block_is_heading and heading_level > 0:
                    if lines and not prev_was_heading:
                        lines.append("")
                    lines.append(f"{'#' * heading_level} {text}")
                    lines.append("")
                    prev_was_heading = True
                else:
                    lines.append(text)
                    prev_was_heading = False

        doc.close()
        return "\n\n".join(lines)

    def _is_scanned(self, file_path: str, extracted_text: str) -> bool:
        try:
            import fitz
            doc = fitz.open(file_path)
            page_count = max(1, len(doc))
            doc.close()
            return len(extracted_text.strip()) < page_count * 50
        except Exception:
            return False

    def _ocr_pdf(self, file_path: str, filename: str) -> str:
        try:
            from marker.converters.pdf import PdfConverter
            from marker.models import create_model_dict
            from marker.output import text_from_rendered
            models = create_model_dict()
            rendered = PdfConverter(artifact_dict=models)(file_path)
            text, _, _ = text_from_rendered(rendered)
            return text or ""
        except ImportError:
            raise RuntimeError(
                f"检测到扫描版 PDF「{filename}」，但未安装 marker-pdf。\n"
                "请运行：pip install marker-pdf"
            )

    # ------------------------------------------------------------------
    # Step 2: Markdown → 章节列表
    # ------------------------------------------------------------------

    def _split_by_headings(self, md_text: str) -> List[Dict]:
        heading_re = re.compile(r'^(#{1,6})\s+(.+)$', re.MULTILINE)
        matches = list(heading_re.finditer(md_text))

        if not matches:
            return [{"heading": "", "level": 0, "content": md_text.strip(), "path": ""}]

        sections: List[Dict] = []

        if matches[0].start() > 0:
            pre = md_text[:matches[0].start()].strip()
            if pre:
                sections.append({"heading": "", "level": 0, "content": pre, "path": ""})

        stack: List[Tuple[int, str]] = []

        for i, m in enumerate(matches):
            level = len(m.group(1))
            heading = m.group(2).strip()

            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading))

            body_start = m.end()
            body_end = matches[i + 1].start() if i + 1 < len(matches) else len(md_text)
            body = md_text[body_start:body_end].strip()

            path = " > ".join(h for _, h in stack)
            content = f"{'#' * level} {heading}\n\n{body}" if body else f"{'#' * level} {heading}"

            sections.append({
                "heading": heading,
                "level": level,
                "content": content,
                "path": path,
            })

        return sections

    # ------------------------------------------------------------------
    # Step 3: 章节 → 三级分块
    # ------------------------------------------------------------------

    @staticmethod
    def _build_chunk_id(filename: str, section_idx: int, level: int, index: int) -> str:
        return f"{filename}::s{section_idx}::l{level}::{index}"

    def _split_section_to_three_levels(
        self,
        section: Dict,
        section_idx: int,
        base_doc: Dict,
        global_chunk_idx: int,
    ) -> List[Dict]:
        text = section["content"]
        if not text:
            return []

        section_meta = {
            "section_heading": section["heading"],
            "section_path":    section["path"],
            "section_level":   section["level"],
        }

        result: List[Dict] = []
        l1_counter = l2_counter = l3_counter = 0

        for l1_doc in self._splitter_level_1.create_documents([text], [base_doc]):
            l1_text = (l1_doc.page_content or "").strip()
            if not l1_text:
                continue
            l1_id = self._build_chunk_id(base_doc["filename"], section_idx, 1, l1_counter)
            l1_counter += 1

            result.append({
                **base_doc, **section_meta,
                "text": l1_text,
                "chunk_id": l1_id,
                "parent_chunk_id": "",
                "root_chunk_id": l1_id,
                "chunk_level": 1,
                "chunk_idx": global_chunk_idx,
            })
            global_chunk_idx += 1

            for l2_doc in self._splitter_level_2.create_documents([l1_text], [base_doc]):
                l2_text = (l2_doc.page_content or "").strip()
                if not l2_text:
                    continue
                l2_id = self._build_chunk_id(base_doc["filename"], section_idx, 2, l2_counter)
                l2_counter += 1

                result.append({
                    **base_doc, **section_meta,
                    "text": l2_text,
                    "chunk_id": l2_id,
                    "parent_chunk_id": l1_id,
                    "root_chunk_id": l1_id,
                    "chunk_level": 2,
                    "chunk_idx": global_chunk_idx,
                })
                global_chunk_idx += 1

                for l3_doc in self._splitter_level_3.create_documents([l2_text], [base_doc]):
                    l3_text = (l3_doc.page_content or "").strip()
                    if not l3_text:
                        continue
                    l3_id = self._build_chunk_id(base_doc["filename"], section_idx, 3, l3_counter)
                    l3_counter += 1

                    result.append({
                        **base_doc, **section_meta,
                        "text": l3_text,
                        "chunk_id": l3_id,
                        "parent_chunk_id": l2_id,
                        "root_chunk_id": l1_id,
                        "chunk_level": 3,
                        "chunk_idx": global_chunk_idx,
                    })
                    global_chunk_idx += 1

        return result

    # ------------------------------------------------------------------
    # 公开接口
    # ------------------------------------------------------------------

    def load_document(self, file_path: str, filename: str, save_markdown_dir: str = None) -> list[dict]:
        file_lower = filename.lower()
        if file_lower.endswith(".pdf"):
            doc_type = "PDF"
        elif file_lower.endswith((".docx", ".doc")):
            doc_type = "Word"
        else:
            raise ValueError(f"不支持的文件类型: {filename}")

        try:
            md_text = self._to_markdown(file_path, filename)

            # 可选：将解析后的 Markdown 保存到本地文件
            if save_markdown_dir:
                import os
                md_filename = os.path.splitext(filename)[0] + ".md"
                md_path = os.path.join(save_markdown_dir, md_filename)
                with open(md_path, "w", encoding="utf-8") as f:
                    f.write(md_text)

            sections = self._split_by_headings(md_text)

            base_doc = {
                "filename":    filename,
                "file_path":   file_path,
                "file_type":   doc_type,
                "page_number": 0,
            }

            documents: list[dict] = []
            global_chunk_idx = 0
            for section_idx, section in enumerate(sections):
                chunks = self._split_section_to_three_levels(
                    section=section,
                    section_idx=section_idx,
                    base_doc=base_doc,
                    global_chunk_idx=global_chunk_idx,
                )
                global_chunk_idx += len(chunks)
                documents.extend(chunks)

            return documents
        except Exception as e:
            raise Exception(f"处理文档失败: {str(e)}")

    def load_documents_from_folder(self, folder_path: str) -> list[dict]:
        all_documents = []
        for filename in os.listdir(folder_path):
            file_lower = filename.lower()
            if not (file_lower.endswith(".pdf") or file_lower.endswith((".docx", ".doc"))):
                continue
            file_path = os.path.join(folder_path, filename)
            try:
                all_documents.extend(self.load_document(file_path, filename))
            except Exception:
                continue
        return all_documents
