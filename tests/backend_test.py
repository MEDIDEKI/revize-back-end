"""Backend tests for RéviZ MVP - extract / generate / result endpoints."""
import os
import re
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split("\n")[0].strip()
API = f"{BASE_URL.rstrip('/')}/api"
HERE = os.path.dirname(__file__)

LONG_TEXT = (
    "Photosynthesis is the process by which green plants and some other organisms use "
    "sunlight to synthesize foods with the help of chlorophyll. Carbon dioxide and water "
    "are converted into glucose and oxygen. The process occurs in the chloroplasts of "
    "plant cells. It is essential for life on Earth because it produces oxygen and "
    "organic compounds. Photosynthesis consists of light-dependent reactions and the "
    "Calvin cycle. The overall equation is 6CO2 + 6H2O + light -> C6H12O6 + 6O2."
)


# ---------- Health ----------
def test_root():
    r = requests.get(f"{API}/", timeout=30)
    assert r.status_code == 200
    assert "RéviZ" in r.json().get("message", "")


# ---------- /api/extract ----------
class TestExtract:
    def test_extract_pasted_text(self):
        r = requests.post(f"{API}/extract", data={"text": LONG_TEXT}, timeout=30)
        assert r.status_code == 200, r.text
        j = r.json()
        assert "Photosynthesis" in j["text"]
        assert j["source_label"] == "pasted-text"

    def test_extract_no_input(self):
        r = requests.post(f"{API}/extract", data={}, timeout=30)
        assert r.status_code == 400

    def test_extract_pdf(self):
        with open(os.path.join(HERE, "sample.pdf"), "rb") as f:
            r = requests.post(f"{API}/extract", files={"file": ("sample.pdf", f, "application/pdf")}, timeout=60)
        assert r.status_code == 200, r.text
        assert "Mitochondria" in r.json()["text"]

    def test_extract_docx(self):
        with open(os.path.join(HERE, "sample.docx"), "rb") as f:
            r = requests.post(
                f"{API}/extract",
                files={"file": ("sample.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                timeout=60,
            )
        assert r.status_code == 200, r.text
        assert "Mitochondria" in r.json()["text"]

    def test_extract_image_ocr(self):
        with open(os.path.join(HERE, "ocr_sample.png"), "rb") as f:
            r = requests.post(f"{API}/extract", files={"file": ("ocr_sample.png", f, "image/png")}, timeout=120)
        assert r.status_code == 200, r.text
        txt = r.json()["text"].lower()
        # Should contain at least one keyword from the image
        assert any(k in txt for k in ["photosynthesis", "chlorophyll", "glucose", "chloroplasts"]), txt[:400]


# ---------- /api/generate ----------
@pytest.fixture(scope="module")
def generated_ids():
    return {}


class TestGenerate:
    def test_invalid_format(self):
        r = requests.post(f"{API}/generate", json={"text": LONG_TEXT, "format": "bogus", "language": "en"}, timeout=30)
        assert r.status_code == 400

    def test_empty_text(self):
        r = requests.post(f"{API}/generate", json={"text": "hi", "format": "summary", "language": "en"}, timeout=30)
        assert r.status_code == 400

    def test_summary(self, generated_ids):
        r = requests.post(f"{API}/generate", json={"text": LONG_TEXT, "format": "summary", "language": "en"}, timeout=180)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["format"] == "summary"
        assert isinstance(j["content"].get("sections"), list) and len(j["content"]["sections"]) >= 1
        s0 = j["content"]["sections"][0]
        assert "heading" in s0 and "points" in s0
        assert isinstance(s0["points"], list)
        generated_ids["summary"] = j["id"]

    def test_mindmap(self, generated_ids):
        r = requests.post(f"{API}/generate", json={"text": LONG_TEXT, "format": "mindmap", "language": "en"}, timeout=180)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["format"] == "mindmap"
        root = j["content"].get("root")
        assert root and "label" in root and "children" in root
        assert isinstance(root["children"], list) and len(root["children"]) >= 1
        generated_ids["mindmap"] = j["id"]

    def test_quiz(self, generated_ids):
        r = requests.post(f"{API}/generate", json={"text": LONG_TEXT, "format": "quiz", "language": "en"}, timeout=180)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["format"] == "quiz"
        qs = j["content"].get("questions")
        assert isinstance(qs, list) and len(qs) >= 1
        q0 = qs[0]
        assert "question" in q0 and "options" in q0 and "answer_index" in q0
        assert isinstance(q0["answer_index"], int)
        assert 0 <= q0["answer_index"] < len(q0["options"])
        generated_ids["quiz"] = j["id"]

    def test_language_french(self):
        r = requests.post(f"{API}/generate", json={"text": LONG_TEXT, "format": "summary", "language": "fr"}, timeout=180)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["language"] == "fr"
        # Verify French output - look for common french words / accents
        blob = str(j["content"]).lower()
        assert any(w in blob for w in ["photosynthèse", "plantes", "lumière", "chlorophylle", "cellule", "les ", "des "])

    def test_language_arabic(self):
        r = requests.post(f"{API}/generate", json={"text": LONG_TEXT, "format": "summary", "language": "ar"}, timeout=180)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["language"] == "ar"
        blob = str(j["content"])
        # Arabic unicode range
        assert re.search(r"[\u0600-\u06FF]", blob), blob[:400]


# ---------- /api/result/{id} ----------
class TestResult:
    def test_get_unknown(self):
        r = requests.get(f"{API}/result/does_not_exist_xyz", timeout=30)
        assert r.status_code == 404

    def test_get_previously_generated(self):
        # Self-contained: generate then fetch (xdist workers don't share fixtures)
        g = requests.post(f"{API}/generate", json={"text": LONG_TEXT, "format": "summary", "language": "en"}, timeout=180)
        assert g.status_code == 200, g.text
        rid = g.json()["id"]
        r = requests.get(f"{API}/result/{rid}", timeout=30)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["id"] == rid
        assert j["format"] == "summary"
        assert "_id" not in j  # mongo _id must be excluded
