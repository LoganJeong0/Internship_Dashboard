"""Turns an uploaded resume into text and a matching profile."""
import io
import re

import matcher

ALLOWED = (".pdf", ".docx", ".txt", ".md")


class ResumeError(ValueError):
    pass


def extract_text(filename, data):
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED:
        raise ResumeError("Use a PDF, DOCX, TXT or MD file.")
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
        elif ext == ".docx":
            text = _docx(data)
        else:
            text = data.decode("utf-8-sig", errors="replace")
    except Exception as e:
        raise ResumeError(f"Couldn't read that file ({type(e).__name__}). Try another format or paste the text.") from e
    text = re.sub(r"[ \t\u00a0]+", " ", text).replace("\x00", "").strip()
    if len(text) < 80:
        raise ResumeError("No readable text found. If this is a scanned PDF, paste the text instead.")
    return text


def _docx(data):
    import docx
    from docx.table import Table
    out = []

    def walk(container):
        for block in container.iter_inner_content():
            if isinstance(block, Table):
                seen = set()
                for row in block.rows:
                    for cell in row.cells:
                        if cell._tc not in seen:  # merged cells repeat
                            seen.add(cell._tc)
                            walk(cell)
            else:
                out.append(block.text)

    walk(docx.Document(io.BytesIO(data)))
    return "\n".join(out)


def build_profile(saved):
    """Combine what the resume says with the edits made in the dashboard."""
    text = saved["text"]
    detected = matcher.extract_skills(text, is_resume=True)
    skills = (detected | set(saved.get("added", []))) - set(saved.get("removed", []))
    affinity = matcher.detect_affinity(text, skills)
    targets = saved.get("roles") or []
    if targets:
        affinity = {f: 1.0 if f in targets else 0.5 * a for f, a in affinity.items()}
    return {
        "filename": saved["filename"], "saved_at": saved["saved_at"],
        "skills": sorted(skills), "affinity": affinity,
        "degree": saved.get("degree") or matcher.detect_degree(text),
        "roles": targets,
        "top_roles": [f for f, a in sorted(affinity.items(), key=lambda x: -x[1]) if a >= 0.5][:3],
    }
