import sqlite3
from contextlib import closing

import pytest
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from pypdf import PdfWriter
from pypdf.annotations import Link

from roleradar.applicant import details_from
from roleradar.config import ConfigError, load_preferences
from roleradar.llm import LLMError, make_llm
from roleradar.resume import ResumeError, load_resume
from roleradar.settings import SettingsStore
from tests.conftest import ROOT


def test_empty_and_unsupported_resumes_are_refused(tmp_path):
    (tmp_path / "empty.txt").write_text(" \n")
    (tmp_path / "cv.pages").write_text("x")
    (tmp_path / "broken.pdf").write_text("not a pdf")
    for name, message in (
        ("empty.txt", "no readable text"), ("cv.pages", "use a PDF"), ("broken.pdf", "read"), ("no.pdf", "not found"),
    ):  # fmt: skip
        with pytest.raises(ResumeError, match=message):
            load_resume(tmp_path / name)


def test_addresses_behind_words_are_read(tmp_path):
    profile = "https://www.linkedin.com/in/maya-example"
    pdf = PdfWriter(clone_from=ROOT / "samples/resumes/maya_data.pdf")
    pdf.add_annotation(0, Link(rect=(50, 50, 90, 60), url=profile))
    pdf.add_annotation(0, Link(rect=(50, 70, 90, 80), url="mailto:maya@example.com"))
    pdf.write(tmp_path / "maya.pdf")
    word = Document(str(ROOT / "samples/resumes/maya_backend.docx"))
    word.part.relate_to(profile, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    word.save(str(tmp_path / "maya.docx"))
    for name in ("maya.pdf", "maya.docx"):
        resume = load_resume(tmp_path / name)
        assert resume.links == [profile] and details_from(resume)["LinkedIn"] == profile


def test_a_resume_saved_before_links_were_read_gets_them(tmp_path):
    file = ROOT / "samples/resumes/maya_backend.docx"
    word = Document(str(file))
    word.part.relate_to("https://github.com/maya", RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    word.save(str(tmp_path / file.name))
    with closing(sqlite3.connect(":memory:")) as connection:
        store = SettingsStore(connection, tmp_path)
        store.save_resume(load_resume(file), (tmp_path / file.name).read_bytes())
        old = load_resume(file).model_dump_json(exclude={"links"})
        connection.execute("UPDATE resumes SET value = ?", (old,))
        assert store.resumes()[0].links == ["https://github.com/maya"]
        assert "github" in connection.execute("SELECT value FROM resumes").fetchone()[0]


@pytest.mark.parametrize(
    ("text", "message"), [("titles = [", "not valid TOML"), ('work_modes = ["moon"]', "invalid settings")]
)
def test_bad_settings_files_are_explained(tmp_path, text, message):
    (tmp_path / "p.toml").write_text(text)
    with pytest.raises(ConfigError, match=message):
        load_preferences(tmp_path / "p.toml")


def test_an_unknown_llm_is_refused(monkeypatch):
    monkeypatch.setenv("ROLERADAR_LLM", "typo")
    with pytest.raises(LLMError, match="Unknown ROLERADAR_LLM"):
        make_llm()
