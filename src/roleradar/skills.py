"""Skill names and the aliases that count as the same skill.

Only true synonyms belong here. "PostgreSQL" is not listed under "SQL", because
that would be an inference rather than evidence.
"""

import re
from functools import lru_cache

ALIASES: dict[str, list[str]] = {
    # Languages
    "Python": [], "Java": [], "JavaScript": ["JS"], "TypeScript": ["TS"], "C": [],
    "C++": ["CPP"], "C#": ["CSharp"], "Go": ["Golang"], "Rust": [], "Ruby": [], "PHP": [],
    "Scala": [], "Kotlin": [], "Swift": [], "R": [], "SQL": [], "Bash": ["Shell scripting"],
    # Web and backend
    "FastAPI": [], "Django": [], "Flask": [], "Node.js": ["NodeJS", "Node"], "React": ["React.js", "ReactJS"],
    "Angular": [], "Vue": ["Vue.js", "VueJS"], "Next.js": ["NextJS"], "Spring Boot": ["SpringBoot"],
    ".NET": ["ASP.NET", "dotnet"], "Tailwind CSS": ["Tailwind"], "HTML": ["HTML5"], "CSS": ["CSS3"],
    "GraphQL": [], "REST APIs": ["REST API", "RESTful", "REST"], "gRPC": [], "Microservices": ["Microservice"],
    # Data
    "PostgreSQL": ["Postgres"], "MySQL": [], "SQLite": [], "MongoDB": ["Mongo"], "Redis": [],
    "DynamoDB": [], "Elasticsearch": [], "Kafka": ["Apache Kafka"], "RabbitMQ": [],
    "Apache Spark": ["Spark", "PySpark"], "Airflow": ["Apache Airflow"], "dbt": [], "Snowflake": [],
    "BigQuery": [], "Redshift": [], "Databricks": [], "Pandas": [], "NumPy": [], "Tableau": [], "Power BI": ["PowerBI"],
    # Cloud and delivery
    "AWS": ["Amazon Web Services"], "Google Cloud": ["GCP"], "Azure": [], "AWS Lambda": ["Lambda"],
    "CloudFormation": [], "Terraform": [], "Docker": [], "Kubernetes": ["K8s"], "Helm": [],
    "CI/CD": ["CICD", "Continuous integration"], "GitHub Actions": [], "Jenkins": [], "Git": [], "Linux": [],
    # AI
    "Machine learning": [], "PyTorch": [], "TensorFlow": [], "scikit-learn": ["sklearn"],
    "LangChain": [], "LangGraph": [], "LLMs": ["LLM", "Large language models"], "RAG": [], "NLP": [],
    # Practices and qualifications
    "pytest": [], "Agile": [], "Scrum": [],
    "Bachelor's degree": ["Bachelors degree", "Bachelor's", "Bachelor of", "B.Tech", "BTech", "B.E", "BE in", "BE Computer", "B.Sc", "BSc"],
    "Master's degree": ["Masters degree", "Master's", "Master of", "M.Tech", "MTech", "M.Sc", "MSc"],
    "PhD": ["Ph.D"], "AWS Certified": ["AWS Certification"],
}

# Short names that are also ordinary words or letters must match their exact case.
_EXACT_CASE = {"C", "R", "Go", "REST", "Node", "Spark", "Rust", "Swift", "Helm", "Lambda", "Flask", "JS", "TS", "Mongo", "BE in", "BE Computer"}
# "Go to market" and "Go above and beyond" are not the language.
_NOT_GO = r"(?!\s+(?:to|above|beyond|live|ahead|the|for|further|through)\b)"

_CANONICAL = {alias.lower(): name for name, others in ALIASES.items() for alias in [name, *others]}


def canonical(name: str) -> str:
    """'postgres' -> 'PostgreSQL'. Unknown names are returned unchanged."""
    return _CANONICAL.get(name.strip().lower(), name.strip())


@lru_cache(maxsize=1024)
def pattern(name: str) -> re.Pattern[str]:
    """Match a skill as a whole term, so 'Java' never matches 'JavaScript'."""
    known = canonical(name)
    options = []
    for term in sorted({known, *ALIASES.get(known, [])}, key=len, reverse=True):
        body = re.escape(term).replace(r"\ ", r"\s+").replace("'", "['’]")
        if term == "Go":
            body += _NOT_GO
        options.append(body if term in _EXACT_CASE else f"(?i:{body})")
    return re.compile(rf"(?<![A-Za-z0-9+#])(?:{'|'.join(options)})(?![A-Za-z0-9+#&])")


def find_skills(text: str) -> list[str]:
    """Known skills in the order they appear."""
    found = [(match.start(), name) for name in ALIASES if (match := pattern(name).search(text))]
    return [name for _, name in sorted(found)]
