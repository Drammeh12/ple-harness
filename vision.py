# Copyright 2026 Drammeh Saleem Bashir
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Lets the model look at drawings: the `view_image` tool.

PLE tasks hand the agent drawing sheets, scanned details and marked-up PDFs,
and agents lose points by misreading drawing callouts. Text extraction drops
what a drawing says through position: dimension lines, grid bubbles, leader
arrows. This tool renders a PDF page or an image in the task container to a
PNG, optionally zoomed into one region, and shows the picture to the model.

Rendering happens inside the task container with whatever it has (pdftoppm,
PyMuPDF, pypdfium2, Pillow), tried in that order, so the harness itself needs
no image libraries. Only models that accept images get the tool.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

# Models whose OpenAI-compatible endpoint takes images. VISION=1 or 0 overrides.
VISION_MODELS = ("gemini", "claude")
MAX_IMAGE_BYTES = 3_500_000  # a larger PNG is shrunk before it is sent
KEEP_IMAGES = 3  # older pictures leave the conversation, replaced by a note
IMAGE_TOKENS = 1600  # rough prompt cost of one picture, for the context estimate


def enabled(model: str) -> bool:
  flag = os.environ.get("VISION", "").strip()
  if flag in ("0", "1"):
    return flag == "1"
  return any(name in model.lower() for name in VISION_MODELS)


# Runs in the task container: renders one page or image to a PNG and prints a
# JSON status line. Reads its arguments as JSON from stdin.
RENDER_SCRIPT = r'''
import json, os, shutil, subprocess, sys, glob
a = json.load(sys.stdin)
src, page, dpi, region, out = a["path"], a["page"], a["dpi"], a["region"], a["out"]
os.makedirs(os.path.dirname(out), exist_ok=True)
def done(**k):
    print(json.dumps(k)); sys.exit(0)
if not os.path.isfile(src):
    done(ok=False, why="no such file")
ext = os.path.splitext(src)[1].lower()
tried = []
if ext == ".pdf":
    pages = None
    if shutil.which("pdftoppm"):
        base = out[:-4]
        r = subprocess.run(["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page), "-singlefile", src, base], capture_output=True, text=True, timeout=120)
        if r.returncode == 0 and os.path.exists(base + ".png"):
            pass
        else:
            tried.append("pdftoppm: " + (r.stderr.strip()[:120] or "failed"))
    if not os.path.exists(out):
        try:
            import fitz
            doc = fitz.open(src); pages = doc.page_count
            if page > pages: done(ok=False, why=f"the PDF has {pages} pages")
            doc[page - 1].get_pixmap(dpi=dpi).save(out)
        except ImportError:
            tried.append("PyMuPDF not installed")
        except Exception as e:
            tried.append(f"PyMuPDF: {e}"[:150])
    if not os.path.exists(out):
        try:
            import pypdfium2 as pdfium
            doc = pdfium.PdfDocument(src); pages = len(doc)
            if page > pages: done(ok=False, why=f"the PDF has {pages} pages")
            doc[page - 1].render(scale=dpi / 72).to_pil().save(out)
        except ImportError:
            tried.append("pypdfium2 not installed")
        except Exception as e:
            tried.append(f"pypdfium2: {e}"[:150])
    if not os.path.exists(out):
        done(ok=False, why="cannot render PDF pages here (" + "; ".join(tried) + "). Extract its text instead, e.g. pdftotext -layout")
    current = out
else:
    current = src
try:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(current)
    w, h = im.size
    if region:
        x0, y0, x1, y1 = [min(max(float(v), 0.0), 1.0) for v in region]
        if x1 <= x0 or y1 <= y0: done(ok=False, why="region must be [x0, y0, x1, y1] with x1 > x0 and y1 > y0, as fractions of the page")
        im = im.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)))
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    longest = max(im.size)
    if longest > 2000:
        s = 2000 / longest
        im = im.resize((max(1, int(im.size[0] * s)), max(1, int(im.size[1] * s))))
    im.save(out, optimize=True)
    done(ok=True, path=out, size=list(im.size), source_size=[w, h])
except ImportError:
    if region:
        done(ok=False, why="Pillow is not installed, so regions cannot be cropped; view the whole page")
    if ext in (".png", ".jpg", ".jpeg") or current == out:
        done(ok=True, path=current, size=None, source_size=None)
    done(ok=False, why="Pillow is not installed and the file is not a PNG or JPEG")
except Exception as e:
    done(ok=False, why=f"cannot open the image: {type(e).__name__}: {e}"[:200])
'''

TOOL_DESCRIPTION = (
    "Look at a drawing: show a PDF page or an image file (png, jpg, tif, ...)"
    " from the task container as a picture you can see. Use it for drawing"
    " sheets, details, schedules and markups, where text extraction loses"
    " dimensions, grid lines and callouts. Zoom into part of a sheet with"
    " region to read small text."
)


def command(path: str, page: int, dpi: int, region: Any, out: str) -> str:
  """The bash command that renders the picture in the task container."""
  args = json.dumps({"path": path, "page": page, "dpi": dpi, "region": region, "out": out})
  quote = lambda s: s.replace("'", "'\\''")
  return f"printf '%s' '{quote(args)}' | python3 -c '{quote(RENDER_SCRIPT)}'"


def clean_args(args: dict[str, Any]) -> tuple[int, int, Any]:
  """Page (1-based), resolution and region from the tool's arguments."""
  try:
    page = max(1, int(args.get("page") or 1))
  except (TypeError, ValueError):
    page = 1
  region = args.get("region")
  if isinstance(region, str):
    try:
      region = json.loads(region)
    except json.JSONDecodeError:
      region = None
  if not (isinstance(region, list) and len(region) == 4):
    region = None
  # a zoomed region gets more detail from the same page
  dpi = 200 if region else 110
  return page, dpi, region


def status(output: str) -> dict[str, Any]:
  for line in reversed(output.splitlines()):
    line = line.strip()
    if line.startswith("{"):
      try:
        return json.loads(line)
      except json.JSONDecodeError:
        continue
  return {"ok": False, "why": (output.strip()[-300:] or "the render printed nothing")}


def image_message(label: str, data_bytes: bytes, path: str = ".png") -> dict[str, Any]:
  """A user message carrying the picture, sent right after the tool results."""
  mime = "image/jpeg" if path.lower().endswith((".jpg", ".jpeg")) else "image/png"
  data = base64.b64encode(data_bytes).decode("ascii")
  return {
      "role": "user",
      "content": [
          {"type": "text", "text": f"The picture you asked for: {label}"},
          {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}},
      ],
  }


def is_image_message(m: dict[str, Any]) -> bool:
  content = m.get("content")
  return (
      m.get("role") == "user"
      and isinstance(content, list)
      and any(isinstance(p, dict) and p.get("type") == "image_url" for p in content)
  )


def retire_old_images(messages: list[dict[str, Any]], keep: int = KEEP_IMAGES) -> int:
  """Replaces all but the newest `keep` pictures with a short note. Returns how many."""
  pictures = [n for n, m in enumerate(messages) if is_image_message(m)]
  gone = 0
  for n in pictures[:-keep] if keep else pictures:
    label = next(
        (p.get("text", "") for p in messages[n]["content"] if isinstance(p, dict) and p.get("type") == "text"),
        "a picture",
    )
    messages[n] = {
        "role": "user",
        "content": f"[{label.replace('The picture you asked for: ', 'Picture of ')} was removed to save context; view it again if needed]",
    }
    gone += 1
  return gone


def estimate_chars(m: dict[str, Any]) -> int:
  """The context estimate's character count for one message (4 per token)."""
  if is_image_message(m):
    return IMAGE_TOKENS * 4 + 200
  return len(json.dumps({k: v for k, v in m.items() if k != "output_items"}))
