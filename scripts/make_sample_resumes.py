"""Builds the fictional sample resumes. Run: uv run python scripts/make_sample_resumes.py"""

from pathlib import Path

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

FOLDER = Path(__file__).parent.parent / "samples" / "resumes"

BACKEND = """Maya Fernandes (fictional sample)
Bengaluru, India | maya@example.com
Summary
Backend engineer who builds and runs web services.
Experience
Senior Software Engineer, Lanternfish Payments, Mar 2021 - Present
Built payment APIs in Python and FastAPI, backed by PostgreSQL.
Moved 12 services to Docker and deployed them on AWS.
Set up CI/CD with GitHub Actions and cut release time from 2 hours to 20 minutes.
Software Engineer, Paperkite Labs, Jul 2018 - Feb 2021
Wrote REST APIs in Django and tested them with pytest.
Added a Redis cache that reduced average response time by 35%.
Education
B.Tech in Computer Science, Hillview Institute, 2014 - 2018
Skills
Python, FastAPI, Django, PostgreSQL, Redis, Docker, AWS, Git, Linux
No experience with Kubernetes yet."""

DATA = """Maya Fernandes (fictional sample)
Bengaluru, India | maya@example.com
Summary
Engineer focused on data pipelines and reporting.
Experience
Senior Software Engineer, Lanternfish Payments, Mar 2021 - Present
Built Airflow pipelines in Python that load payment data into Snowflake.
Wrote SQL models in dbt for the finance team.
Software Engineer, Paperkite Labs, Jul 2018 - Feb 2021
Processed event logs with Apache Spark and Kafka.
Education
B.Tech in Computer Science, Hillview Institute, 2014 - 2018
Skills
Python, SQL, Airflow, dbt, Snowflake, Spark, Kafka, Pandas"""


def make_docx(text: str, path: Path) -> None:
    document = Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    document.save(str(path))


def make_pdf(text: str, path: Path) -> None:
    canvas = Canvas(str(path), pagesize=A4)
    for number, line in enumerate(text.splitlines()):
        canvas.drawString(50, 790 - number * 18, line)
    canvas.save()


if __name__ == "__main__":
    make_docx(BACKEND, FOLDER / "maya_backend.docx")
    make_pdf(DATA, FOLDER / "maya_data.pdf")
