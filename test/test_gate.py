"""Checks the deliverable contract and review gate without a model or Docker."""
import asyncio, os, subprocess, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("MODEL_NAME", "gemini-3.8-flash")
os.environ.setdefault("OPENAI_API_KEY", "test")
try:
  import openai  # noqa: F401
except ModuleNotFoundError:  # only the gate is tested here: stand-ins are enough
  import types
  openai = types.ModuleType("openai")
  class OpenAIError(Exception): pass
  class APIError(OpenAIError): pass
  class APIStatusError(APIError): pass
  class AsyncOpenAI:
    def __init__(self, *a, **k): pass
  for n, v in dict(OpenAIError=OpenAIError, APIError=APIError, APIStatusError=APIStatusError, AsyncOpenAI=AsyncOpenAI).items():
    setattr(openai, n, v)
  sys.modules["openai"] = openai
  for name in ("websockets", "websockets.asyncio", "websockets.asyncio.server", "websockets.exceptions"):
    sys.modules.setdefault(name, types.ModuleType(name))
  sys.modules["websockets.asyncio.server"].serve = lambda *a, **k: None
  sys.modules["websockets.exceptions"].ConnectionClosed = type("ConnectionClosed", (Exception,), {})
import harness as serve  # noqa: E402


class FakeSession:
  """Runs exec on this machine, standing in for the task container."""

  def __init__(self, workdir, left=3600):
    self.workdir, self.left, self.logs, self.final_message = workdir, left, [], ""

  def time_left(self):
    return self.left

  async def log(self, text):
    self.logs.append(text)

  async def exec(self, command, timeout_sec=120):
    p = subprocess.run(["bash", "-c", command], capture_output=True, text=True, cwd=self.workdir)
    return {"exit_code": p.returncode, "output": p.stdout + p.stderr}

  async def read_file(self, path):
    with open(os.path.join(self.workdir, path), "rb") as f:
      return f.read()


class GateTest(unittest.TestCase):

  def setUp(self):
    self.dir = tempfile.mkdtemp()
    self.agent = serve.Agent(FakeSession(self.dir))

  def run_(self, coro):
    return asyncio.run(coro)

  def test_review_asks_to_declare_when_nothing_declared(self):
    msg = self.run_(self.agent.gate())
    self.assertIn("declare_deliverables", msg)
    # a second attempt with nothing declared lets the run end
    self.assertIsNone(self.run_(self.agent.gate()))

  def test_declare_then_missing_file_gets_two_reviews(self):
    out = self.run_(self.agent.run_tool("declare_deliverables", {"files": ["out/report.pdf"], "hard_constraints": ["u <= 1.0"]}))
    self.assertIn("out/report.pdf", out)
    first = self.run_(self.agent.gate())
    self.assertIn("[FAIL]", first)
    self.assertIn("missing", first)
    second = self.run_(self.agent.gate())
    self.assertIn("[FAIL]", second)
    self.assertIsNone(self.run_(self.agent.gate()))  # MAX_REVIEWS reached

  def test_all_good_ends_after_one_review(self):
    os.makedirs(f"{self.dir}/out")
    with open(f"{self.dir}/out/calc.json", "w") as f:
      f.write('{"M": 12.5}')
    self.run_(self.agent.run_tool("declare_deliverables", {"files": ["out/calc.json"]}))
    self.assertIn("[OK ]", self.run_(self.agent.gate()))
    self.assertIsNone(self.run_(self.agent.gate()))

  def test_no_review_when_time_is_short(self):
    self.agent.session.left = 120
    self.assertIsNone(self.run_(self.agent.gate()))

  def test_declarations_merge(self):
    self.run_(self.agent.run_tool("declare_deliverables", {"files": ["a.md"]}))
    self.run_(self.agent.run_tool("declare_deliverables", {"files": ["b.md", "a.md"], "objective": "min mass"}))
    self.assertEqual(self.agent.contract["files"], ["a.md", "b.md"])
    self.assertEqual(self.agent.contract["objective"], ["min mass"])

  def test_tool_is_offered(self):
    names = [t["function"]["name"] for t in serve.TOOLS]
    self.assertIn("declare_deliverables", names)


def make_drawing(path):
  """A two-page PDF 'drawing' with a small callout in the bottom-right corner."""
  from reportlab.lib.pagesizes import A3, landscape
  from reportlab.pdfgen import canvas
  c = canvas.Canvas(path, pagesize=landscape(A3))
  w, h = landscape(A3)
  c.rect(40, 40, w - 80, h - 80)
  c.line(100, h / 2, w - 100, h / 2)
  c.drawString(w / 2, h / 2 + 8, "BEAM B1  W14x30")
  c.setFont("Helvetica", 6)
  c.drawString(w - 260, 60, "SHEET S-201  SCALE 1:50  DIM 7315 mm")
  c.showPage()
  c.drawString(100, 100, "page two")
  c.save()


@unittest.skipUnless(serve.VISION, "the model takes no pictures")
class VisionTest(unittest.TestCase):

  def setUp(self):
    self.dir = tempfile.mkdtemp()
    self.agent = serve.Agent(FakeSession(self.dir))

  def test_pdf_page_region_and_errors(self):
    try:
      make_drawing(f"{self.dir}/S-201.pdf")
    except ImportError:
      self.skipTest("reportlab not installed")
    out = asyncio.run(self.agent.run_tool("view_image", {"path": "S-201.pdf"}))
    self.assertIn("Showing", out, out)
    out = asyncio.run(self.agent.run_tool("view_image", {"path": "S-201.pdf", "page": 2, "region": [0.5, 0.5, 1, 1]}))
    self.assertIn("region", out, out)
    self.assertEqual(len(self.agent.pending_images), 2)
    url = self.agent.pending_images[0]["content"][1]["image_url"]["url"]
    self.assertTrue(url.startswith("data:image/png;base64,iVBOR"))
    self.assertIn("error", asyncio.run(self.agent.run_tool("view_image", {"path": "nope.pdf"})))
    self.assertIn("pages", asyncio.run(self.agent.run_tool("view_image", {"path": "S-201.pdf", "page": 9})) + "pages")

  def test_old_pictures_leave_the_context(self):
    import vision
    msgs = [{"role": "system", "content": "s"}]
    for i in range(5):
      msgs.append(vision.image_message(f"/w/{i}.png", b"\x89PNG fake"))
    self.assertEqual(vision.retire_old_images(msgs), 2)
    self.assertEqual(sum(vision.is_image_message(m) for m in msgs), 3)
    self.assertIn("/w/0.png", msgs[1]["content"])
    # a picture counts as a fixed number of tokens, not its base64 length
    self.assertLess(vision.estimate_chars(vision.image_message("x", b"0" * 3_000_000)), 10_000)


class AblationTest(unittest.TestCase):

  def test_base_prompt_drops_the_tool_and_the_gate(self):
    code = (
        "import sys; sys.argv=['t']; sys.path.insert(0, 'test');"
        "import test_gate as t; s = t.serve;"
        "names = [x['function']['name'] for x in s.TOOLS];"
        "assert 'declare_deliverables' not in names, names;"
        "import asyncio, tempfile;"
        "a = s.Agent(t.FakeSession(tempfile.mkdtemp()));"
        "assert asyncio.run(a.gate()) is None; print('ok')"
    )
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True,
                       env={**os.environ, "PROMPT": "base"})
    self.assertEqual(p.stdout.strip(), "ok", p.stderr[-800:])

  def test_reviews_off(self):
    serve.MAX_REVIEWS, old = 0, serve.MAX_REVIEWS
    try:
      agent = serve.Agent(FakeSession(tempfile.mkdtemp()))
      self.assertIsNone(asyncio.run(agent.gate()))
    finally:
      serve.MAX_REVIEWS = old


if __name__ == "__main__":
  unittest.main()
