"""Requirements from an image, a PDF or an audio recording: one Muse Ember call reads it.

Muse Ember reads images, PDFs and audio natively. The transcription is saved as requirements.md, so a
person can review exactly what the rest of the pipeline was given, and everything after this
step is unchanged. The prompt asks for a faithful transcription that marks anything
unreadable instead of guessing.
"""
from __future__ import annotations

import base64
import mimetypes
from dataclasses import dataclass
from pathlib import Path

from .exceptions import ContractViolation
from .gateway import Gateway
from .schemas import Requirements

PROMPTS = Path(__file__).parent / "prompts"
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".webp": "image/webp", ".gif": "image/gif"}
PDF = ".pdf"
# Audio goes through Chat Completions' input_audio part (dev.meta.ai/docs/media-understanding):
# base64 data plus a format; MP3 and WAV are the documented types. Video is not supported here:
# its Chat Completions part is mentioned in Meta's docs but its exact shape is not shown.
AUDIO_TYPES = {".wav": "wav", ".mp3": "mp3"}
MAX_BYTES = 20 * 1024 * 1024   # Meta allows 50 MB inline; requirements never need that much
IMAGE_TOKENS = 3_000           # generous per-image estimate for the budget guard
MAX_OUTPUT_TOKENS = 8_000
NOTHING_FOUND = "NO REQUIREMENTS FOUND"


@dataclass(frozen=True)
class Attachment:
    label: str
    mime: str
    data: bytes

    @property
    def is_pdf(self) -> bool:
        return self.mime == "application/pdf"

    @property
    def is_audio(self) -> bool:
        return self.mime.startswith("audio/")

    @property
    def part(self) -> dict:
        if self.is_audio:
            return {"type": "input_audio", "input_audio": {"data": base64.b64encode(self.data).decode(),
                                                           "format": self.mime.split("/", 1)[1]}}
        url = f"data:{self.mime};base64,{base64.b64encode(self.data).decode()}"
        if self.is_pdf:  # Chat Completions file part (dev.meta.ai/docs/file-handling)
            return {"type": "file", "file": {"filename": self.label, "file_data": url}}
        return {"type": "image_url", "image_url": {"url": url}}

    @property
    def tokens_estimate(self) -> int:
        # Deliberately high bounds for the budget guard (Meta publishes no audio token rate):
        # PDFs up to 100 pages of text plus page images; audio well above any speech rate.
        if self.is_pdf:
            return min(max(IMAGE_TOKENS, len(self.data) // 4), 190_000)
        if self.is_audio:
            return min(max(IMAGE_TOKENS, len(self.data) // 100), 190_000)
        return IMAGE_TOKENS


def is_document(path: Path) -> bool:
    suffix = Path(path).suffix.lower()
    return suffix in IMAGE_TYPES or suffix == PDF or suffix in AUDIO_TYPES


def attachment(path: Path) -> Attachment:
    path = Path(path)
    suffix = path.suffix.lower()
    if not is_document(path):
        raise ValueError(f"{path.name}: not an image, PDF or audio file "
                         f"({', '.join(sorted(IMAGE_TYPES))}, .pdf, {', '.join(sorted(AUDIO_TYPES))})")
    data = path.read_bytes()
    if not data:
        raise ValueError(f"{path} is empty")
    if len(data) > MAX_BYTES:
        raise ValueError(f"{path.name} is {len(data) // 1_048_576} MB; the limit is {MAX_BYTES // 1_048_576} MB")
    if suffix in AUDIO_TYPES:
        mime = f"audio/{AUDIO_TYPES[suffix]}"
    else:
        mime = "application/pdf" if suffix == PDF else IMAGE_TYPES.get(suffix) or mimetypes.guess_type(path.name)[0]
    return Attachment(label=f"{path.name} ({len(data):,} bytes)", mime=mime, data=data)


def read_requirements(gateway: Gateway, *, run_id: str, path: Path) -> Requirements:
    """Transcribe the requirements in an image or PDF; raise ContractViolation if there are none."""
    att = attachment(path)
    kind = "PDF" if att.is_pdf else "audio recording" if att.is_audio else "image"
    text = gateway.chat(run_id=run_id, stage="read", system=(PROMPTS / "read.md").read_text(),
                        user=f"Read the API requirements in this {kind} ({Path(path).name}).",
                        attachments=[att], max_tokens=MAX_OUTPUT_TOKENS).strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip() if "\n" in text else ""
    if not text or text.upper().startswith(NOTHING_FOUND):
        raise ContractViolation(f"No API requirements were found in {Path(path).name}.")
    if len(text) < 40:
        raise ContractViolation(f"Only {len(text)} characters could be read from {Path(path).name}.")
    return Requirements(text=text, source=str(path))
