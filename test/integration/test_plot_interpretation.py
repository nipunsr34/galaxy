"""End-to-end test of plot interpretation against a simulated AI provider.

Galaxy, the job, the datasets and the HTTP request to the provider are real. The provider
is a local OpenAI-compatible server that records requests and returns a fixed reply.
"""

import base64
import io
import json
import tempfile
import threading
from http.server import (
    BaseHTTPRequestHandler,
    HTTPServer,
)
from typing import Any

from PIL import Image

from galaxy_test.base.populators import DatasetPopulator
from galaxy_test.driver.integration_util import IntegrationTestCase

INTERPRETATION = {
    "plot_type": "volcano plot",
    "summary": "Each point is a gene.",
    "findings": [{"statement": "TP53 has the lowest log2FC.", "basis": "table"}],
    "quality_concerns": [],
    "cannot_conclude": ["Causation."],
    "confidence": "high",
}


class SimulatedProvider(BaseHTTPRequestHandler):
    requests: list[dict[str, Any]] = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.requests.append(json.loads(body))
        reply = {
            "id": "simulated",
            "object": "chat.completion",
            "created": 0,
            "model": "simulated-vision",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": json.dumps(INTERPRETATION)},
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }
        payload = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format, *args):
        pass


class TestPlotInterpretation(IntegrationTestCase):
    dataset_populator: DatasetPopulator
    provider: HTTPServer
    framework_tool_and_types = True

    @classmethod
    def handle_galaxy_config_kwds(cls, config):
        super().handle_galaxy_config_kwds(config)
        cls.provider = HTTPServer(("127.0.0.1", 0), SimulatedProvider)
        threading.Thread(target=cls.provider.serve_forever, daemon=True).start()
        config["inference_services"] = {
            "default": {
                "model": "simulated-vision",
                "api_key": "simulated",
                "api_base_url": f"http://127.0.0.1:{cls.provider.server_port}/v1/",
            }
        }

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.provider.shutdown()
        cls.provider.server_close()

    def setUp(self):
        super().setUp()
        self.dataset_populator = DatasetPopulator(self.galaxy_interactor)
        SimulatedProvider.requests.clear()

    def _new_png(self, history_id: str) -> dict[str, Any]:
        with tempfile.NamedTemporaryFile(suffix=".png") as fh:
            Image.new("RGB", (40, 30), "white").save(fh, format="PNG")
            fh.flush()
            with open(fh.name, "rb") as png:
                return self.dataset_populator.new_dataset(history_id, content=png, file_type="png", wait=True)

    def _interpret(self, dataset_id: str, **kwds):
        return self._post("ai/agents/plot-interpretation", data={"dataset_id": dataset_id, **kwds}, json=True)

    def test_interprets_job_output(self):
        with self.dataset_populator.test_history() as history_id:
            png = self._new_png(history_id)
            table = self.dataset_populator.new_dataset(
                history_id, content="gene\tlog2FC\nBRCA1\t2.5\nTP53\t-3\n", file_type="tabular", wait=True
            )
            # Concatenating a table to a PNG gives a readable PNG made by a job from a table,
            # without needing a plotting tool in the test environment.
            inputs = {
                "input1": {"src": "hda", "id": png["id"]},
                "queries_0|input2": {"src": "hda", "id": table["id"]},
            }
            run = self.dataset_populator.run_tool("cat1", inputs, history_id)
            plot = run["outputs"][0]
            self.dataset_populator.wait_for_job(run["jobs"][0]["id"], assert_ok=True)
            details = self.dataset_populator.get_history_dataset_details(history_id, dataset_id=plot["id"])
            assert details["file_ext"] == "png"

            response = self._interpret(plot["id"], query="Which gene stands out?")
            self._assert_status_code_is_ok(response)

        result = response.json()
        assert result["agent_type"] == "plot_interpretation"
        assert result["confidence"] == "high"
        assert "TP53 has the lowest log2FC." in result["content"]
        assert result["metadata"]["data_sources"][0]["rows"] == 2

        (request,) = SimulatedProvider.requests
        assert "temperature" not in request
        assert "tool_choice" not in request
        text, image = request["messages"][-1]["content"]
        assert text["text"].startswith("Which gene stands out?")
        assert '"tool_id": "cat1"' in text["text"]
        assert '"min_at": "TP53"' in text["text"]
        prefix, encoded = image["image_url"]["url"].split(",", 1)
        assert prefix == "data:image/png;base64"
        assert Image.open(io.BytesIO(base64.b64decode(encoded))).size == (40, 30)

    def test_interprets_pdf_in_another_language(self):
        with self.dataset_populator.test_history() as history_id:
            with tempfile.NamedTemporaryFile(suffix=".pdf") as fh:
                Image.new("RGB", (400, 200), "white").save(fh, format="PDF")
                fh.flush()
                with open(fh.name, "rb") as content:
                    # The test server has no pdf datatype. The agent goes by content, not datatype.
                    pdf = self.dataset_populator.new_dataset(history_id, content=content, file_type="png", wait=True)
            previous = [{"query": "Explain this plot.", "answer": "An earlier answer."}]
            response = self._interpret(pdf["id"], query="Why?", language="Hindi", previous=previous)
            self._assert_status_code_is_ok(response)
            self._assert_status_code_is(self._interpret(pdf["id"], language="Klingon"), 400)

        (request,) = SimulatedProvider.requests
        text, image = request["messages"][-1]["content"]
        assert "Write every text field in Hindi." in text["text"]
        assert "An earlier answer." in text["text"]
        encoded = image["image_url"]["url"].split(",", 1)[1]
        assert Image.open(io.BytesIO(base64.b64decode(encoded))).size == (1600, 800)

    def test_rejects_unsupported_and_inaccessible_datasets(self):
        with self.dataset_populator.test_history() as history_id:
            text = self.dataset_populator.new_dataset(history_id, content="not a plot", wait=True)
            response = self._interpret(text["id"])
            self._assert_status_code_is(response, 400)
            assert "Only PNG" in response.json()["err_msg"]

            png = self._new_png(history_id)
            self.dataset_populator.make_private(history_id, png["id"])
            with self._different_user():
                self._assert_status_code_is(self._interpret(png["id"]), 403)
        assert SimulatedProvider.requests == []
