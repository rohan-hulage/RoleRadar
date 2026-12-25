import pytest

from roleradar.config import ConfigError, load_preferences
from roleradar.llm import LLMError, make_llm
from roleradar.resume import ResumeError, load_resume


def test_empty_and_unsupported_resumes_are_refused(tmp_path):
    (tmp_path / "empty.txt").write_text(" \n")
    (tmp_path / "cv.pages").write_text("x")
    (tmp_path / "broken.pdf").write_text("not a pdf")
    for name, message in (
        ("empty.txt", "no readable text"), ("cv.pages", "use a PDF"), ("broken.pdf", "read"), ("no.pdf", "not found"),
    ):  # fmt: skip
        with pytest.raises(ResumeError, match=message):
            load_resume(tmp_path / name)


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
