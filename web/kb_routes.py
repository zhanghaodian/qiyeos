"""知识库 API 路由 — /api/kb/*"""
import os
import json
from pathlib import Path
from fastapi import APIRouter, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from knowledge.schemas import (
    ChatRequest, ChatResponse,
    SessionListResponse, SessionInfo,
    SessionMessagesResponse, MessageInfo,
    SessionDeleteResponse,
    DocumentListResponse, DocumentInfo,
    DocumentUploadResponse, DocumentDeleteResponse,
)

kb_router = APIRouter(prefix="/api/kb")

# 注入的服务实例（由 server.py 调用 inject_kb() 设置）
_storage = None
_loader = None
_parent_chunk_store = None
_milvus_manager = None
_milvus_writer = None

# 上传目录（由 inject_kb 设置）
_upload_dir: Path = None


class RetrieveRequest(BaseModel):
    query: str
    top_k: int = 5


def inject_kb(storage, loader, parent_chunk_store, milvus_manager, milvus_writer, upload_dir: Path):
    global _storage, _loader, _parent_chunk_store, _milvus_manager, _milvus_writer, _upload_dir
    _storage = storage
    _loader = loader
    _parent_chunk_store = parent_chunk_store
    _milvus_manager = milvus_manager
    _milvus_writer = milvus_writer
    _upload_dir = upload_dir


# ── 会话管理 ──────────────────────────────────────────────────────────

@kb_router.get("/sessions/{user_id}/{session_id}", response_model=SessionMessagesResponse)
async def get_session_messages(user_id: str, session_id: str):
    try:
        data = _storage._load()
        if user_id not in data or session_id not in data[user_id]:
            return SessionMessagesResponse(messages=[])

        session_data = data[user_id][session_id]
        messages = []
        for msg_data in session_data.get("messages", []):
            messages.append(MessageInfo(
                type=msg_data["type"],
                content=msg_data["content"],
                timestamp=msg_data["timestamp"],
                rag_trace=msg_data.get("rag_trace"),
            ))

        return SessionMessagesResponse(messages=messages)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@kb_router.get("/sessions/{user_id}", response_model=SessionListResponse)
async def list_sessions(user_id: str):
    try:
        data = _storage._load()
        if user_id not in data:
            return SessionListResponse(sessions=[])

        sessions = []
        for session_id, session_data in data[user_id].items():
            sessions.append(SessionInfo(
                session_id=session_id,
                updated_at=session_data.get("updated_at", ""),
                message_count=len(session_data.get("messages", [])),
            ))

        sessions.sort(key=lambda x: x.updated_at, reverse=True)
        return SessionListResponse(sessions=sessions)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@kb_router.delete("/sessions/{user_id}/{session_id}", response_model=SessionDeleteResponse)
async def delete_session(user_id: str, session_id: str):
    try:
        deleted = _storage.delete_session(user_id, session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="会话不存在")
        return SessionDeleteResponse(session_id=session_id, message="成功删除会话")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── 对话 ──────────────────────────────────────────────────────────────

@kb_router.post("/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest):
    try:
        from knowledge.agent import chat_with_agent
        resp = chat_with_agent(request.message, request.user_id, request.session_id)
        return ChatResponse(**resp) if isinstance(resp, dict) else ChatResponse(response=resp)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@kb_router.post("/chat/stream")
async def chat_stream_endpoint(request: ChatRequest):
    async def event_generator():
        try:
            from knowledge.agent import chat_with_agent_stream
            async for chunk in chat_with_agent_stream(
                request.message,
                request.user_id,
                request.session_id,
            ):
                yield chunk
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'content': str(e)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── 文档管理 ──────────────────────────────────────────────────────────

@kb_router.get("/documents", response_model=DocumentListResponse)
async def list_documents():
    try:
        _milvus_manager.init_collection()
        results = _milvus_manager.query(
            output_fields=["filename", "file_type"],
            limit=10000,
        )

        file_stats = {}
        for item in results:
            filename = item.get("filename", "")
            file_type = item.get("file_type", "")
            if filename not in file_stats:
                file_stats[filename] = {"filename": filename, "file_type": file_type, "chunk_count": 0}
            file_stats[filename]["chunk_count"] += 1

        documents = [DocumentInfo(**stats) for stats in file_stats.values()]
        return DocumentListResponse(documents=documents)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取文档列表失败: {str(e)}")


@kb_router.post("/documents/upload", response_model=DocumentUploadResponse)
async def upload_document(file: UploadFile = File(...)):
    try:
        filename = file.filename
        file_lower = filename.lower()
        if not (file_lower.endswith(".pdf") or file_lower.endswith((".docx", ".doc"))):
            raise HTTPException(status_code=400, detail="仅支持 PDF 和 Word 文档")

        _upload_dir.mkdir(parents=True, exist_ok=True)
        _milvus_manager.init_collection()

        # 删除旧版本
        try:
            _milvus_manager.delete(f'filename == "{filename}"')
        except Exception:
            pass
        try:
            _parent_chunk_store.delete_by_filename(filename)
        except Exception:
            pass

        file_path = _upload_dir / filename
        with open(file_path, "wb") as f:
            content = await file.read()
            f.write(content)

        try:
            new_docs = _loader.load_document(str(file_path), filename, save_markdown_dir=str(_upload_dir))
        except Exception as doc_err:
            raise HTTPException(status_code=500, detail=f"文档处理失败: {doc_err}")

        if not new_docs:
            raise HTTPException(status_code=500, detail="文档处理失败，未能提取内容")

        parent_docs = [doc for doc in new_docs if int(doc.get("chunk_level", 0) or 0) in (1, 2)]
        leaf_docs = [doc for doc in new_docs if int(doc.get("chunk_level", 0) or 0) == 3]
        if not leaf_docs:
            raise HTTPException(status_code=500, detail="文档处理失败，未生成可检索叶子分块")

        _parent_chunk_store.upsert_documents(parent_docs)
        _milvus_writer.write_documents(leaf_docs)

        return DocumentUploadResponse(
            filename=filename,
            chunks_processed=len(leaf_docs),
            message=(
                f"成功上传并处理 {filename}，"
                f"叶子分块 {len(leaf_docs)} 个，"
                f"父级分块 {len(parent_docs)} 个"
            ),
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"文档上传失败: {str(e)}")


@kb_router.delete("/documents/{filename}", response_model=DocumentDeleteResponse)
async def delete_document(filename: str):
    try:
        _milvus_manager.init_collection()
        result = _milvus_manager.delete(f'filename == "{filename}"')
        _parent_chunk_store.delete_by_filename(filename)

        return DocumentDeleteResponse(
            filename=filename,
            chunks_deleted=result.get("delete_count", 0) if isinstance(result, dict) else 0,
            message=f"成功删除文档 {filename} 的向量数据",
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除文档失败: {str(e)}")


# ── 纯检索接口 ──────────────────────────────────

@kb_router.post("/retrieve")
async def retrieve_endpoint(request: RetrieveRequest):
    try:
        from knowledge.rag_pipeline import run_rag_graph
        result = run_rag_graph(request.query)
        docs = result.get("docs", []) if isinstance(result, dict) else []
        docs = docs[:request.top_k]
        return {"docs": docs, "total": len(docs)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"检索失败: {str(e)}")
