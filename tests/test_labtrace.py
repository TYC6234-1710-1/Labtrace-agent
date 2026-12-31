import io
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from labtrace.app import create_app


class BadCitationModel:
    def json(self, instructions, payload):
        if "history" in payload:
            return {"query": payload["question"], "use_graph": True}
        return {"status": "answered", "claims": [{"text": "unsupported claim", "evidence_ids": [99999]}]}


def word_document(text):
    container = io.BytesIO()
    with zipfile.ZipFile(container, "w") as archive:
        archive.writestr("word/document.xml", '<?xml version="1.0" encoding="UTF-8"?>'
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         f'<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    return container.getvalue()


class ProjectApiTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "test.sqlite3"
        self.client = self.enterContext(TestClient(create_app(self.path, read_env=False)))

    def demo(self, profile):
        response = self.client.post(f"/api/demo/{profile}")
        self.assertEqual(response.status_code, 201)
        return f"/api/projects/{response.json()['id']}"

    def test_demo_search_history_and_scope(self):
        project = self.demo("research")
        other = self.demo("general")
        answer = self.client.post(project + "/ask", json={"question": "Hybrid-02 为什么要重跑？"}).json()
        self.assertIn("旧版分词表", answer["answer"])
        followup = self.client.post(project + "/ask", json={
            "question": "那谁负责重跑？", "session": answer["session"],
        }).json()
        self.assertIn("周宁", followup["answer"])
        evidence = followup["citations"][0]["id"]
        self.assertEqual(self.client.get(project + f"/evidence/{evidence}").status_code, 200)
        self.assertEqual(self.client.get(other + f"/evidence/{evidence}").status_code, 404)
        self.assertEqual(self.client.get(other + f"/sessions/{answer['session']}").status_code, 404)
        with TestClient(create_app(self.path, read_env=False)) as restarted:
            self.assertEqual(len(restarted.get(project + f"/sessions/{answer['session']}").json()), 2)

    def test_markdown_briefs_use_profile_and_dates(self):
        expected = {"research": ("组会简报", "BM25 基线"), "general": ("项目周报", "域名配置")}
        for profile, (title, item) in expected.items():
            with self.subTest(profile=profile):
                project = self.demo(profile)
                response = self.client.post(project + "/brief", json={"start": "2026-07-01", "end": "2026-07-31"}).json()
                self.assertIn(f"# {title}", response["markdown"])
                self.assertIn(item, response["markdown"])
                self.assertTrue(response["citations"])
                empty = self.client.post(project + "/brief", json={"start": "2026-08-01", "end": "2026-08-31"}).json()
                self.assertEqual(empty["citations"], [])
                invalid = self.client.post(project + "/brief", json={"start": "2026-08-01", "end": "2026-07-01"})
                self.assertEqual(invalid.status_code, 422)

    def test_upload_word_and_deduplicate(self):
        project = self.demo("general")
        body = word_document("知识库改版使用 Orion")
        for name, duplicate in [("note.docx", False), ("copy.docx", True)]:
            response = self.client.post(project + "/documents", files={"file": (name, body)})
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()["duplicate"], duplicate)
        answer = self.client.post(project + "/ask", json={"question": "Orion"}).json()
        self.assertIn("Orion", answer["answer"])
        self.assertEqual(answer["citations"][0]["filename"], "note.docx")
        self.assertEqual(self.client.post(project + "/documents", files={"file": ("bad.docx", b"bad")}).status_code, 422)

    def test_abstention_and_conflict(self):
        project = self.demo("research")
        unknown = self.client.post(project + "/ask", json={"question": "corpus-v3 下载链接是什么？"}).json()
        self.assertEqual(unknown["status"], "insufficient")
        self.assertEqual(unknown["citations"], [])
        conflict = self.client.post(project + "/ask", json={"question": "Cache-01 峰值内存读数一致吗？"}).json()
        self.assertEqual(conflict["status"], "conflicting")
        self.assertIn("2.1 GB", conflict["answer"])
        self.assertIn("2.6 GB", conflict["answer"])

    def test_document_search_and_citation_context_are_project_scoped(self):
        project = self.demo("research")
        other = self.demo("general")
        documents = self.client.get(project + "/documents").json()
        file = next(item for item in documents if "实验日志" in item["filename"])
        route = project + f"/documents/{file['id']}/passages"
        self.assertEqual(file["last_date"], "2026-07-16")
        results = self.client.get(route, params={"q": "hybrid-02", "limit": 1}).json()
        match = results["passages"][0]
        self.assertIn("Hybrid-02", match["text"])
        next_page = self.client.get(route, params={"q": "hybrid-02", "after": results["next_after"]}).json()
        self.assertTrue(all(item["id"] > match["id"] for item in next_page["passages"]))
        context = self.client.get(route, params={"anchor": match["id"]}).json()
        self.assertIn(match, context["passages"])
        self.assertEqual(self.client.get(other + f"/documents/{file['id']}/passages").status_code, 404)
        self.assertEqual(self.client.get(route, params={"anchor": 99999}).status_code, 404)

    def test_relations_expose_evidence_and_respect_filters(self):
        project = self.demo("research")
        other = self.demo("general")
        route = project + "/relations"
        page = self.client.get(route, params={"q": "hybrid-02", "limit": 1}).json()
        self.assertEqual(page["next_offset"], 1)
        self.assertEqual(len(page["relations"]), 1)
        filtered = self.client.get(route, params={"q": "hybrid-02", "relation": "负责"}).json()["relations"]
        self.assertEqual([edge["object"] for edge in filtered], ["周宁"])
        self.assertEqual(self.client.get(project + f"/evidence/{filtered[0]['id']}").status_code, 200)
        self.assertEqual(self.client.get(other + "/relations", params={"q": "hybrid-02"}).json()["relations"], [])
        response = self.client.post(project + "/ask", json={"question": "Hybrid-02 谁负责？"}).json()
        self.assertTrue(any(edge["object"] == "周宁" for edge in response["relations"]))

    def test_model_cannot_cite_unknown_passage(self):
        project = self.demo("research")
        with TestClient(create_app(self.path, model=BadCitationModel(), read_env=False)) as client:
            response = client.post(project + "/ask", json={"question": "BM25 基线"}).json()
        self.assertEqual(response["mode"], "extractive")
        self.assertIn({"tool": "answer", "status": "fallback"}, response["trace"])
        self.assertNotIn("unsupported claim", response["answer"])


if __name__ == "__main__":
    unittest.main()
