"""Checks the deliverable contract and review gate without a model or Docker."""
import asyncio, os, subprocess, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("MODEL_NAME", "gpt-oss-120b")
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
import serve  # noqa: E402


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


if __name__ == "__main__":
  unittest.main()
