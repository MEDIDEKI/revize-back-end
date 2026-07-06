from fastapi import FastAPI, APIRouter, UploadFile, File, Form, HTTPException
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import io
import re
import json
import uuid
import base64
import logging
from pathlib import Path
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Annotated
from datetime import datetime, timezone

from emergentintegrations.llm.chat import LlmChat, UserMessage, ImageContent
from pypdf import PdfReader
from docx import Document

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

EMERGENT_LLM_KEY = os.environ.get('EMERGENT_LLM_KEY')
MODEL_PROVIDER = "gemini"
MODEL_NAME = "gemini-3-flash-preview"

LANG_NAMES = {"en": "English", "fr": "French", "ar": "Arabic"}
MAX_CHARS = 18000

app = FastAPI()
api_router = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


# ---------- Models ----------
class GenerateRequest(BaseModel):
    text: str
    format: str  # summary | mindmap | quiz
    language: str = "en"
    source_label: Optional[str] = None


class ResultDoc(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    format: str
    language: str
    title: str
    content: Dict[str, Any]
    source_label: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# ---------- LLM helpers ----------
def _new_chat(system_message: str) -> LlmChat:
    return LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=uuid.uuid4().hex,
        system_message=system_message,
    ).with_model(MODEL_PROVIDER, MODEL_NAME)


async def _ask(system_message: str, text: str, images: Optional[List[str]] = None) -> str:
    chat = _new_chat(system_message)
    kwargs = {"text": text}
    if images:
        kwargs["file_contents"] = [ImageContent(image_base64=b) for b in images]
    msg = UserMessage(**kwargs)
    resp = await chat.send_message(msg)
    return resp if isinstance(resp, str) else str(resp)


def _parse_json(raw: str) -> Dict[str, Any]:
    s = raw.strip()
    s = re.sub(r"^```(?:json)?", "", s).strip()
    s = re.sub(r"```$", "", s).strip()
    start = s.find("{")
    end = s.rfind("}")
    if start != -1 and end != -1:
        s = s[start:end + 1]
    return json.loads(s)


# ---------- File extraction ----------
def _extract_pdf(content: bytes) -> str:
    reader = PdfReader(io.BytesIO(content))
    parts = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            continue
    return "\n".join(parts).strip()


def _extract_docx(content: bytes) -> str:
    doc = Document(io.BytesIO(content))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(parts).strip()


async def _ocr_image(content: bytes) -> str:
    b64 = base64.b64encode(content).decode("utf-8")
    system = (
        "You are a precise OCR engine. Extract ALL readable text from the image, "
        "including handwritten notes and whiteboard content. Preserve the original "
        "language and the logical structure (headings, bullet points, lists). "
        "Return ONLY the extracted text, with no commentary."
    )
    return (await _ask(system, "Extract all the text from this image.", images=[b64])).strip()


@api_router.get("/")
async def root():
    return {"message": "RéviZ API is running"}


@api_router.post("/extract")
async def extract(file: Optional[UploadFile] = File(None), text: Optional[str] = Form(None)):
    """Extract text from a pasted string, PDF, DOCX or image. Files are never stored."""
    if text and text.strip():
        return {"text": text.strip()[:MAX_CHARS * 3], "source_label": "pasted-text"}

    if file is None:
        raise HTTPException(status_code=400, detail="No file or text provided")

    content = await file.read()
    name = (file.filename or "").lower()
    ctype = (file.content_type or "").lower()

    try:
        if name.endswith(".pdf") or ctype == "application/pdf":
            extracted = _extract_pdf(content)
            if not extracted:
                raise HTTPException(status_code=422, detail="empty_pdf")
        elif name.endswith(".docx") or "wordprocessingml" in ctype:
            extracted = _extract_docx(content)
        elif ctype.startswith("image/") or name.endswith((".png", ".jpg", ".jpeg", ".webp")):
            extracted = await _ocr_image(content)
        elif name.endswith(".txt") or ctype.startswith("text/"):
            extracted = content.decode("utf-8", errors="ignore").strip()
        else:
            raise HTTPException(status_code=415, detail="unsupported_format")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("extraction failed")
        raise HTTPException(status_code=500, detail=f"extraction_failed: {e}")
    finally:
        # Ensure the uploaded bytes are discarded; nothing is persisted to disk or DB.
        content = b""

    extracted = (extracted or "").strip()
    if len(extracted) < 5:
        raise HTTPException(status_code=422, detail="no_text_found")

    return {"text": extracted[:MAX_CHARS * 3], "source_label": file.filename}


# ---------- Prompts ----------
def _prompt(fmt: str, lang_name: str, text: str) -> (str, str):
    text = text[:MAX_CHARS]
    common = (
        f"You are RéviZ, an expert study assistant for students. "
        f"You will receive raw course material. The material may be in any language, "
        f"but you MUST write ALL of your output in {lang_name}. "
        f"Respond with STRICTLY VALID JSON only, no markdown fences, no commentary."
    )
    if fmt == "summary":
        system = common + (
            " Produce a clear, hierarchical revision summary. JSON schema: "
            '{"title": string, "sections": [{"heading": string, "points": [string], '
            '"definitions": [{"term": string, "definition": string}]}]}. '
            "Create 3-7 sections. Points are concise key ideas. Include important "
            "definitions where relevant (definitions array may be empty)."
        )
    elif fmt == "mindmap":
        system = common + (
            " Produce an interactive mind map as a tree of concepts. JSON schema: "
            '{"title": string, "root": {"label": string, "children": [{"label": string, '
            '"children": [{"label": string, "children": []}]}]}}. '
            "The root is the central topic. Use 3-6 main branches, each with 2-5 sub-nodes. "
            "Labels must be short (max ~6 words). Max depth of 3 levels below root."
        )
    elif fmt == "quiz":
        system = common + (
            " Produce a revision quiz. JSON schema: "
            '{"title": string, "questions": [{"question": string, "type": "mcq"|"truefalse", '
            '"options": [string], "answer_index": number, "explanation": string}]}. '
            "Create 6-10 questions mixing mcq (4 options) and truefalse (options exactly "
            '["True","False"] but written in the target language). answer_index is the 0-based '
            "index of the correct option. Provide a short explanation for each answer."
        )
    elif fmt == "flashcards":
        system = common + (
            " Produce revision flashcards. JSON schema: "
            '{"title": string, "cards": [{"front": string, "back": string}]}. '
            "Create 8-12 cards. The front is a key term, concept, or short question; "
            "the back is a concise answer or definition (1-2 sentences)."
        )
    else:
        raise HTTPException(status_code=400, detail="invalid_format")
    user = f"Course material:\n\n{text}"
    return system, user


@api_router.post("/generate")
async def generate(req: GenerateRequest):
    if req.format not in ("summary", "mindmap", "quiz", "flashcards"):
        raise HTTPException(status_code=400, detail="invalid_format")
    if not req.text or len(req.text.strip()) < 5:
        raise HTTPException(status_code=400, detail="empty_text")

    lang_name = LANG_NAMES.get(req.language, "English")
    system, user = _prompt(req.format, lang_name, req.text.strip())

    try:
        raw = await _ask(system, user)
        content = _parse_json(raw)
    except json.JSONDecodeError:
        logger.error("JSON parse failed, retrying once")
        raw = await _ask(system + " IMPORTANT: output must be parseable JSON.", user)
        content = _parse_json(raw)
    except Exception as e:
        logger.exception("generation failed")
        raise HTTPException(status_code=500, detail=f"generation_failed: {e}")

    title = content.get("title") or "RéviZ"
    doc = ResultDoc(
        format=req.format,
        language=req.language,
        title=title,
        content=content,
        source_label=req.source_label,
    )
    await db.results.insert_one(doc.model_dump())
    return {
        "id": doc.id,
        "format": doc.format,
        "language": doc.language,
        "title": doc.title,
        "content": doc.content,
        "created_at": doc.created_at,
    }


@api_router.get("/result/{result_id}")
async def get_result(result_id: str):
    doc = await db.results.find_one({"id": result_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="not_found")
    return doc


app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
