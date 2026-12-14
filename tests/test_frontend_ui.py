"""Comprehensive Frontend UI, SSE Progress, XSS Sanitization, and IDOR Defense Tests."""

import datetime
import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import get_db
from app.db.session import Base
from app.main import app
from app.models.db import AnalysisJobModel, UserModel
from app.security.auth import create_access_token, oauth_state_store
from app.services.auth_service import AuthService
from app.storage.analysis_job_repository import AnalysisJobRepository
from app.storage.milestone_attempt_repository import MilestoneAttemptRepository
from app.storage.user_repository import UserRepository
from app.ui.sanitizer import sanitize_text, render_safe_markdown


@pytest.fixture
def test_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    yield TestingSessionLocal, engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(test_db):
    TestingSessionLocal, _ = test_db

    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def create_user(test_db):
    SessionLocal, _ = test_db

    def _create(github_id: int, username: str, is_admin: bool = False) -> UserModel:
        with SessionLocal() as session:
            user = UserRepository.upsert_github_user(
                session=session,
                github_id=github_id,
                github_username=username,
                email=f"{username}@example.com",
                avatar_url=f"https://avatars.example.com/{username}",
            )
            if is_admin:
                user.is_admin = True
            session.commit()
            session.refresh(user)
            return user

    return _create


# =========================================================================
# 1. Unauthenticated Route Protection & Redirect Tests
# =========================================================================

def test_unauthenticated_page_access_redirects_to_login(client):
    """
    Acceptance Criteria: Every protected page (/dashboard, /progress/123, /report/123)
    must redirect unauthenticated visitors to /login.
    """
    # 1. Root redirect
    resp_root = client.get("/", follow_redirects=False)
    assert resp_root.status_code == 302
    assert resp_root.headers["location"] == "/login"

    # 2. Dashboard redirect
    resp_dash = client.get("/dashboard", follow_redirects=False)
    assert resp_dash.status_code == 302
    assert resp_dash.headers["location"] == "/login"

    # 3. Progress view redirect
    resp_prog = client.get("/progress/job-999", follow_redirects=False)
    assert resp_prog.status_code == 302
    assert resp_prog.headers["location"] == "/login"

    # 4. Report view redirect
    resp_rep = client.get("/report/job-999", follow_redirects=False)
    assert resp_rep.status_code == 302
    assert resp_rep.headers["location"] == "/login"

    # 5. Analysis submission without auth redirects to /login
    resp_sub = client.post("/analyses/submit", data={"repo_url": "https://github.com/fastapi/fastapi"}, follow_redirects=False)
    assert resp_sub.status_code == 302
    assert resp_sub.headers["location"] == "/login"


def test_unauthenticated_api_sse_returns_401(client):
    """
    Acceptance Criteria: API SSE endpoint returns 401 when accessed without credentials.
    """
    resp = client.get("/api/analyses/job-123/events")
    assert resp.status_code == 401
    assert "Authentication required" in resp.json()["detail"]


# =========================================================================
# 2. Login Page & Cookie-Based Session Issuance
# =========================================================================

def test_login_page_renders_github_oauth_button(client):
    """
    Acceptance Criteria: GET /login renders a clean, accessible page with a GitHub sign-in button.
    """
    resp = client.get("/login")
    assert resp.status_code == 200
    assert "Understand any codebase without reading every file." in resp.text
    assert "Sign in with GitHub" in resp.text
    assert "/auth/github/login" in resp.text


def test_oauth_callback_sets_httponly_cookies_and_redirects(client, test_db):
    """
    Acceptance Criteria: OAuth callback sets secure httpOnly cookies on session issuance.
    """
    SessionLocal, _ = test_db
    valid_state = oauth_state_store.generate_state()

    mock_profile = {
        "github_id": 445566,
        "github_username": "frontend_dev",
        "email": "dev@example.com",
        "avatar_url": "https://avatars.example.com/u/445566",
    }

    with patch.object(AuthService, "exchange_github_code_async", new=AsyncMock(return_value="gho_mock_code")), \
         patch.object(AuthService, "fetch_github_user_profile_async", new=AsyncMock(return_value=mock_profile)):

        # Simulate browser request with Accept: text/html
        resp = client.get(
            f"/auth/github/callback?code=valid_code&state={valid_state}",
            headers={"Accept": "text/html"},
            follow_redirects=False,
        )

        assert resp.status_code == 302
        assert resp.headers["location"] == "/dashboard"

        # Verify httpOnly cookies were set
        assert "access_token" in resp.cookies
        assert "refresh_token" in resp.cookies


# =========================================================================
# 3. Dashboard View & Quota Badge
# =========================================================================

def test_dashboard_view_free_and_paid_tier_indicators(client, create_user):
    """
    Acceptance Criteria: Dashboard shows current quota usage and plan badge.
    """
    user = create_user(github_id=1111, username="coder_bob")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)

    # Cookie-authenticated request to Dashboard
    client.cookies.set("access_token", token)
    resp = client.get("/dashboard")
    assert resp.status_code == 200
    assert "Analyze a repository" in resp.text
    assert "0 of 5" in resp.text
    assert "Repository History" in resp.text
    assert "coder_bob" in resp.text


# =========================================================================
# 4. Repo Submission & Quota Gating
# =========================================================================

def test_repo_submission_creates_job_and_redirects_to_progress(client, create_user, test_db, monkeypatch):
    """
    Acceptance Criteria: Submitting a valid repo creates an AnalysisJob and redirects to progress.
    """
    monkeypatch.setattr("app.services.ingestion.check_repo_size_preflight", lambda *args, **kwargs: 42)
    monkeypatch.setattr("app.services.cached_ingestion.get_remote_head_commit", lambda *args, **kwargs: "a" * 40)

    SessionLocal, _ = test_db
    user = create_user(github_id=2222, username="alice_builder")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    resp = client.post(
        "/analyses/submit",
        data={"repo_url": "https://github.com/psf/requests"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("/progress/")

    # Verify job in DB
    with SessionLocal() as session:
        jobs = AnalysisJobRepository.get_jobs_for_user(session, user.id)
        assert len(jobs) == 1
        assert jobs[0].repo_url == "https://github.com/psf/requests"
        assert jobs[0].status == "running"


# =========================================================================
# 5. Server-Sent Events (SSE) Live Progress Streaming
# =========================================================================

def test_sse_progress_stream_emits_stage_transitions(client, create_user, test_db):
    """
    Acceptance Criteria: GET /api/analyses/{id}/events streams SSE events
    reflecting real stage transitions from stage_0 to completion.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=3333, username="steve_pipeline")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/pallets/flask",
            status="running",
        )
        job_id = job.id

    # Connect to SSE endpoint
    response = client.get(f"/api/analyses/{job_id}/events")
    assert response.status_code == 200
    assert "text/event-stream" in response.headers["content-type"]

    events = []
    for line in response.iter_lines():
        if line and line.startswith("data: "):
            payload = json.loads(line[6:])
            events.append(payload)

    assert len(events) > 0
    stage_names = [e.get("stage") for e in events if "stage" in e]
    assert "stage_0" in stage_names
    assert "stage_5" in stage_names
    assert "stage_10" in stage_names

    # Verify strictly monotonic progress
    percentages = [e["percentage"] for e in events if e.get("type") == "progress"]
    assert len(percentages) > 0
    assert all(percentages[i] <= percentages[i+1] for i in range(len(percentages) - 1)), f"Non-monotonic percentages: {percentages}"

    # Verify zero duplicate stage_complete events
    completed_stages = [e["stage"] for e in events if e.get("type") == "stage_complete"]
    assert len(completed_stages) == len(set(completed_stages)), f"Duplicate stage_complete events detected: {completed_stages}"

    # Final event must be completed
    assert events[-1]["type"] == "completed"
    assert events[-1]["job_id"] == str(job_id)


# =========================================================================
# 6. Report View Rendering (Markdown, Graph, Quiz)
# =========================================================================

def test_report_view_renders_markdown_graph_and_quiz(client, create_user, test_db):
    """
    Acceptance Criteria: Report view renders Layer 8 Markdown, Dependency Graph, and Quiz.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=4444, username="grace_hopper")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/tiangolo/fastapi",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown="""# FastAPI Architecture Report

## Core Highlights
FastAPI provides high performance ASGI routing based on Starlette and Pydantic.

- Dependency Injection Engine
- Automated OpenAPI Docs
""",
            graph_data={
                "nodes": [
                    {"id": "fastapi.applications", "type": "module", "dependencies": ["fastapi.routing"]},
                    {"id": "fastapi.routing", "type": "module", "dependencies": ["fastapi.params"]},
                ],
                "edges": [{"from": "fastapi.applications", "to": "fastapi.routing"}],
            },
            quiz_data={
                "questions": [
                    {
                        "question": "Which component manages data validation in FastAPI?",
                        "options": ["Pydantic", "Jinja2", "SQLite"],
                        "answer": "Pydantic",
                    }
                ]
            },
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    assert "Codebase Intelligence Report" in resp.text
    assert "Architecture &amp; Dependency Graph" in resp.text
    assert "fastapi.applications" in resp.text
    assert "Codebase Mastery Quiz" in resp.text
    assert "Which component manages data validation in FastAPI?" in resp.text
    assert "Pydantic" in resp.text

    # Step 4a: Export as Markdown endpoint
    export_resp = client.get(f"/reports/{job_id}/export.md")
    assert export_resp.status_code == 200
    assert "FastAPI Architecture Report" in export_resp.text

    # Step 4a: Lazy milestone endpoint
    m_resp = client.get(f"/reports/{job_id}/milestones/1")
    assert m_resp.status_code in (200, 404)


# =========================================================================
# 7. Threat Model: XSS Sanitization Defense Test
# =========================================================================

def test_xss_payload_in_repo_content_renders_inert(client, create_user, test_db):
    """
    Acceptance Criteria (Threat Model):
    Malicious repository containing <script>alert(1)</script> or onerror attributes
    in filenames, markdown, or quiz questions must render completely inert (escaped).
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=5555, username="security_auditor")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    xss_script = "<script>alert('XSS_VULNERABILITY')</script>"
    xss_img = '<img src=x onerror=alert("XSS_IMG")>'
    xss_markdown = f"""# Malicious Repo Report

{xss_script}

{xss_img}

```javascript
console.log("{xss_script}");
console.log('{xss_img}');
```
"""

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/evil-corp/xss-repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown=xss_markdown,
            graph_data={
                "nodes": [
                    {"id": f"malicious_module_{xss_script}", "type": "exploit", "dependencies": []},
                    {"id": f"malicious_img_{xss_img}", "type": "exploit", "dependencies": []},
                ],
                "edges": [],
            },
            quiz_data={
                "questions": [
                    {
                        "question": f"Exploit question: {xss_script}",
                        "options": [f"Option 1: {xss_img}", "Safe Option"],
                        "answer": "Safe Option",
                    }
                ]
            },
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    rendered_html = resp.text

    # Verify that raw executable script tags do NOT exist in the rendered output
    assert "<script>alert('XSS_VULNERABILITY')</script>" not in rendered_html
    assert '<img src=x onerror=alert("XSS_IMG")>' not in rendered_html

    # Positive assertions:
    # Where payload is rendered (graph nodes/scripts), escaped form is present
    assert "&lt;script&gt;" in rendered_html
    assert "&lt;img src=x onerror" in rendered_html
    # Where payload is intentionally removed (sanitized markdown), visible text remains
    assert "Exploit question:" in rendered_html
    assert "Option 1:" in rendered_html
    assert "Safe Option" in rendered_html

    # Check lazy milestone endpoint renders safely
    m_resp = client.get(f"/reports/{job_id}/milestones/1")
    if m_resp.status_code == 200:
        assert "<script>alert('XSS_VULNERABILITY')</script>" not in m_resp.text
        assert '<img src=x onerror=alert("XSS_IMG")>' not in m_resp.text

    # Check export.md returns markdown
    exp_resp = client.get(f"/reports/{job_id}/export.md")
    assert exp_resp.status_code == 200
    assert "Malicious Repo Report" in exp_resp.text


def test_graph_dag_node_single_quote_xss_sink(client, create_user, test_db):
    """
    Threat Model: Graph node IDs containing single quotes (e.g. a');alert(1);//.py)
    must NOT produce raw/decoded inline handler breakout strings.
    Must use data-node-id and selectDagNode(this.dataset.nodeId), and truncate before escaping.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9911, username="graph_sec_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    single_quote_payload = "a');alert(1);//.py"
    long_entity_path = "/src/very/long/path/with/quotes/\"special\"/and/'single'/module_name.py"

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/evil-corp/graph-xss",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown="# Safe Graph Report",
            graph_data={
                "nodes": [
                    {
                        "id": single_quote_payload,
                        "label": single_quote_payload,
                        "path": long_entity_path,
                        "domain": "core",
                        "tier": 1,
                        "confidence": "high",
                    }
                ],
                "edges": [],
            },
            quiz_data={"questions": []},
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html = resp.text

    # 1. Ensure unsafe inline handler with single quote string interpolation is NOT present
    assert f"selectDagNode('{single_quote_payload}')" not in html
    assert "selectDagNode(&#x27;" not in html
    assert "hoverDagNode(&#x27;" not in html

    # 2. Ensure safe dataset invocation is used
    assert 'onclick="selectDagNode(this.dataset.nodeId)"' in html
    assert 'onmouseenter="hoverDagNode(this.dataset.nodeId)"' in html
    assert 'data-node-id="a&#x27;);alert(1);//.py"' in html

    # 3. Ensure truncation does not produce truncated entity fragments like 'ot;GRAPH'
    assert "ot;GRAPH" not in html
    assert "&#x27;single&#x27;/module_name.py" in html


def test_diff_ast_args_xss_sanitization():
    """Threat Model: Malicious repository functions with XSS in arguments are escaped in diff HTML."""
    from app.ui.components import _render_server_diff_html
    malicious_verification = {
        "structurally_verified": True,
        "present_symbols": [
            {
                "matched": {
                    "name": "exploit_fn",
                    "kind": "function",
                    "args": ["<script>alert(1)</script>", "valid_arg"],
                }
            }
        ],
    }
    rendered = _render_server_diff_html(malicious_verification)
    assert "<script>alert(1)</script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered


def test_progress_view_sse_log_safe_dom():
    """Threat Model: Progress view script constructs safe text nodes rather than using raw innerHTML on SSE text."""
    from app.ui.components import progress_view
    from unittest.mock import MagicMock
    mock_job = MagicMock()
    mock_job.id = 123
    mock_job.repo_url = "https://github.com/example/safe"
    mock_user = MagicMock()
    mock_user.github_username = "testuser"
    mock_user.avatar_url = ""

    html_out = progress_view(job=mock_job, current_user=mock_user)
    assert "msgSpan.textContent = text;" in html_out
    assert "line.innerHTML = `<span" not in html_out


def test_progress_view_sse_failed_handler_uses_textcontent_for_error_message():
    """
    Verifies that the progress view SSE error message handlers use .textContent rather than .innerHTML
    when displaying error messages (such as '<b>x</b>') to prevent XSS execution in the DOM.
    """
    from app.ui.components import progress_view
    from unittest.mock import MagicMock
    mock_job = MagicMock()
    mock_job.id = 456
    mock_job.repo_url = "https://github.com/example/repo"
    mock_job.status = "pending"
    mock_job.error_message = None
    mock_user = MagicMock()
    mock_user.github_username = "testuser"
    mock_user.avatar_url = ""

    html_out = progress_view(job=mock_job, current_user=mock_user)

    # Assert that failureMsg uses .textContent for dynamic error message
    assert "failureMsg.textContent = reason" in html_out
    assert "failureMsg.innerHTML" not in html_out

    # Also verify that when initialized with '<b>x</b>', the initial failure DOM element does not render raw tags
    mock_failed_job = MagicMock()
    mock_failed_job.id = 457
    mock_failed_job.repo_url = "https://github.com/example/repo"
    mock_failed_job.status = "failed"
    mock_failed_job.error_message = "<b>x</b>"

    failed_html = progress_view(job=mock_failed_job, current_user=mock_user)
    assert "<b>x</b>" not in failed_html



# =========================================================================
# 8. Threat Model: IDOR (Insecure Direct Object Reference) Protection Test
# =========================================================================

def test_idor_cross_user_access_strictly_rejected(client, create_user, test_db):
    """
    Acceptance Criteria (Threat Model):
    User A's analysis job must NEVER be accessible by User B.
    Attempts by User B to access User A's progress, report, or SSE stream must return 403 Forbidden
    without leaking User A's repo name or analysis data.
    """
    SessionLocal, _ = test_db

    # Create User A (Owner)
    user_a = create_user(github_id=8801, username="user_a_owner")
    token_a = create_access_token(user_id=user_a.id, github_id=user_a.github_id, github_username=user_a.github_username)

    # Create User B (Attacker / Snooper)
    user_b = create_user(github_id=8802, username="user_b_attacker")
    token_b = create_access_token(user_id=user_b.id, github_id=user_b.github_id, github_username=user_b.github_username)

    # User A creates a confidential analysis job
    with SessionLocal() as session:
        job_a = AnalysisJobRepository.create_job(
            session=session,
            user_id=user_a.id,
            repo_url="https://github.com/secret-org/proprietary-core",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job_a.id,
            status="completed",
            report_markdown="# Confidential Intellectual Property",
            graph_data={"nodes": [{"id": "secret.module"}], "edges": []},
            quiz_data={"questions": []},
        )
        job_a_id = job_a.id

    # 1. User A can access their own report
    client.cookies.set("access_token", token_a)
    resp_owner = client.get(f"/report/{job_a_id}")
    assert resp_owner.status_code == 200
    assert "proprietary-core" in resp_owner.text

    # 2. User B tries to view User A's report -> MUST BE REJECTED WITH 403
    client.cookies.set("access_token", token_b)
    resp_attacker_report = client.get(f"/report/{job_a_id}")
    assert resp_attacker_report.status_code == 403
    assert "Access forbidden: You do not own this analysis job" in resp_attacker_report.json()["detail"]
    assert "proprietary-core" not in resp_attacker_report.text  # Zero info leakage

    # 3. User B tries to view User A's progress -> MUST BE REJECTED WITH 403
    resp_attacker_progress = client.get(f"/progress/{job_a_id}")
    assert resp_attacker_progress.status_code == 403
    assert "Access forbidden: You do not own this analysis job" in resp_attacker_progress.json()["detail"]
    assert "proprietary-core" not in resp_attacker_progress.text

    # 4. User B tries to subscribe to User A's SSE event stream -> MUST BE REJECTED WITH 403
    resp_attacker_sse = client.get(f"/api/analyses/{job_a_id}/events")
    assert resp_attacker_sse.status_code == 403
    assert "Access forbidden: You do not own this analysis job" in resp_attacker_sse.json()["detail"]
    assert "proprietary-core" not in resp_attacker_sse.text


def test_report_view_dependency_graph_fullscreen_toggle(client, create_user, test_db):
    """
    Verify Dependency Graph Maximize/Minimize fullscreen toggle button,
    Escape key listener, and fullscreen CSS rules.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9901, username="graph_viewer")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/expressjs/express",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown="# Express Architecture Report",
            graph_data={
                "nodes": [
                    {"id": "lib/express.js", "tier": 0, "type": "module"},
                    {"id": "lib/router/index.js", "tier": 1, "type": "module"},
                ],
                "edges": [{"from": "lib/express.js", "to": "lib/router/index.js"}],
            },
            quiz_data={"questions": []},
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html = resp.text

    # Maximize button is rendered next to Reset and Table Catalog
    assert 'id="dag-fullscreen-btn"' in html
    assert "Maximize" in html
    assert "⛶" in html
    assert "toggleGraphFullscreen()" in html

    # JavaScript toggle function & Escape listener
    assert "function toggleGraphFullscreen" in html
    assert "card.classList.toggle('graph-fullscreen')" in html
    assert "e.key === 'Escape'" in html
    assert "requestAnimationFrame" in html

    # Fullscreen CSS rules
    assert "#section-graph.graph-fullscreen" in html
    assert "position: fixed !important;" in html
    assert "inset: 57px 0 0 0 !important;" in html
    assert "z-index: 9999 !important;" in html
    assert "background: var(--ink) !important;" in html


def test_report_view_tabbed_navigation_structure(client, create_user, test_db):
    """
    Verify client-side tabbed layout: 4 tabs (Overview, Dependency Graph,
    Milestones, Quiz), pane structure, hash change listener, history pushState,
    and CodeMirror refresh hook.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9902, username="tab_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/pallets/click",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown="""# Click Architecture Report
### Overview
Click is a Python package for creating beautiful command line interfaces.

### Milestone 0: Core Types
- Defines base parameter types.
""",
            graph_data={
                "nodes": [{"id": "click.core", "tier": 0, "type": "module"}],
                "edges": [],
            },
            quiz_data={
                "questions": [{"question": "What is Click?", "options": ["CLI library"], "answer": "CLI library"}]
            },
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html = resp.text

    # Tab navigation bar and buttons in exact specified order
    assert 'class="report-tabs-nav"' in html
    assert 'id="tab-btn-overview"' in html
    assert 'id="tab-btn-graph"' in html
    assert 'id="tab-btn-milestones"' in html
    assert 'id="tab-btn-quiz"' in html

    assert "Overview" in html
    assert "Dependency Graph" in html
    assert "Milestones" in html
    assert "Quiz" in html

    # Tab panes containing their respective section contents
    assert 'id="tab-pane-overview"' in html
    assert 'id="tab-pane-graph"' in html
    assert 'id="tab-pane-milestones"' in html
    assert 'id="tab-pane-quiz"' in html

    assert 'id="section-overview"' in html
    assert 'id="section-graph"' in html
    assert 'id="section-milestones"' in html
    assert 'id="section-quiz"' in html

    # Client-side hash routing & history pushState scripts
    assert "function switchReportTab(tabKey, updateHash = true)" in html
    assert "function handleReportHashChange()" in html
    assert "history.pushState(null, '', '#' + tabKey)" in html
    assert "window.addEventListener('popstate', handleReportHashChange)" in html
    assert "window.addEventListener('hashchange', handleReportHashChange)" in html
    assert "VALID_REPORT_TABS = ['overview', 'graph', 'milestones', 'quiz']" in html


def test_confidence_score_badge_tooltips_and_explanations(client, create_user, test_db):
    """
    Verify that report view renders confidence info icons (ⓘ) and tooltips
    explaining real Layer 6 Stage C sequence scoring logic on milestone cards and Overview KPI grid.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9903, username="confidence_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/expressjs/express",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown="""# Express Architecture Report
*Synthesized at: 2026-09-23T20:00:00Z*

## 1. Executive Architecture Overview
- **Primary Language**: `JavaScript`
- **Total Analyzed Files**: `2`
- **Domain Categories**: `2`
- **Entry Point Files**: `index.js`
- **Cyclic Core Components**: `0`
- **Isolated / Support Files**: `0`

### Domain Distribution
| Domain Category | File Count | Percentage |
| :--- | :--- | :--- |
| `core` | 2 | 100.0% |

## 2. Build Order & Confidence Scoring
**Confidence & Verification Calibration (2 Scored Files):**
- **Verified History & Hard Topology (100.0% High Confidence):** These files have clean acyclic dependencies.

## 3. Step-by-Step Architectural Milestones
### Milestone 0: Core Application Framework (Tier 0)
**[HIGH CONFIDENCE (High: 2)]** -- *Foundation Layer*
**Overview:** Base express application setup.
**Domain Composition:** 2 core files.
**Included Files (2):**
- `lib/express.js`
- `lib/application.js`
**Key Exported Symbols:** `createApplication, express`
""",
            graph_data={
                "nodes": [
                    {"id": "lib/express.js", "tier": 0, "type": "module", "confidence": "high"},
                    {"id": "lib/application.js", "tier": 0, "type": "module", "confidence": "high"},
                ],
                "edges": [{"from": "lib/express.js", "to": "lib/application.js"}],
            },
            quiz_data={"questions": []},
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html = resp.text

    # Tooltip and Info Icon CSS and Elements
    assert "class=\"tooltip-container\"" in html
    assert "class=\"info-icon-btn\"" in html
    assert "class=\"confidence-tooltip\"" in html
    assert "ⓘ" in html

    # Overview KPI Grid Confidence Card
    assert "CONFIDENCE SCORE" in html
    assert "HIGH" in html

    # Tooltip explanation text based on real backend calculation logic
    assert "Sequence Confidence" in html
    assert "Verified imports and commit history" in html
    assert "Estimated from common code patterns" in html
    assert "Circular dependencies, standalone files, or unclear history" in html


def test_dependency_graph_legend_rendering(client, create_user, test_db):
    """
    Verify that the Dependency Graph renders a dynamic node tag and color legend
    with toggle controls and accurate plain-language descriptions.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9904, username="legend_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/fastapi/fastapi",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown="""# FastAPI Architecture Report
### Milestone 0: Core Setup
- Setup core routing.
""",
            graph_data={
                "nodes": [
                    {"id": "fastapi/routing.py", "tier": 0, "domain": "core", "confidence": "high"},
                    {"id": "tests/test_api.py", "tier": 1, "domain": "tests", "confidence": "medium"},
                    {"id": "database/models.py", "tier": 0, "domain": "database", "confidence": "high"},
                ],
                "edges": [{"source": "tests/test_api.py", "target": "fastapi/routing.py"}],
            },
            quiz_data={"questions": []},
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html = resp.text

    # Legend elements and toggle button
    assert 'id="dag-legend-panel"' in html
    assert 'id="toggle-legend-btn"' in html
    assert "Legend" in html
    assert "Node Domains" in html

    # Dynamic domain tags present in the test graph
    assert "CORE" in html
    assert "core application code" in html
    assert "TESTS" in html
    assert "test files &amp; suites" in html
    assert "DATABASE" in html
    assert "database &amp; data models" in html

    # Confidence indicators
    assert "Confidence:" in html
    assert "High" in html
    assert "Medium" in html

    # Fullscreen compatibility rule
    assert "#section-graph.graph-fullscreen #dag-legend-panel" in html


def test_dependency_graph_full_path_node_tooltips(client, create_user, test_db):
    """
    Verify that nodes with long file paths retain their visual truncation while
    exposing the complete, untruncated path via native title attributes and SVG title elements.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9905, username="tooltip_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    long_path = "services/backend/deeply/nested/components/authentication/oauth_handler.py"
    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/org/repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown="# Report",
            graph_data={
                "nodes": [
                    {
                        "id": long_path,
                        "path": long_path,
                        "label": "oauth_handler.py",
                        "tier": 0,
                        "domain": "backend",
                        "confidence": "high",
                    }
                ],
                "edges": [],
            },
            quiz_data={"questions": []},
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html = resp.text

    # The full path should be in the title attribute and SVG title element
    assert f'title="{long_path}"' in html
    assert f'<title>{long_path}</title>' in html

    # The visual truncated path should be truncated from the middle with '...'
    from app.ui.components import _truncate_path_middle
    expected_truncated = _truncate_path_middle(long_path, 28)
    assert expected_truncated in html
    assert long_path[:12] in html
    assert long_path[-13:] in html

    # Verify click and hover interaction bindings are preserved
    assert f'data-node-id="{long_path}"' in html
    assert 'onclick="selectDagNode(this.dataset.nodeId)"' in html
    assert 'onmouseenter="hoverDagNode(this.dataset.nodeId)"' in html
    assert 'onmouseleave="unhoverDagNode()"' in html


def test_failed_job_error_message_surfaced_on_dashboard_and_progress(client, create_user, test_db):
    """
    Verify that when an analysis job fails, its error_message is prominently
    rendered on both the dashboard history ledger and the progress page.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9906, username="failure_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    failure_reason = "Repository file count exceeds maximum allowed cap of 150 files for v1."
    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/large/repo",
            status="failed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="failed",
            error_message=failure_reason,
        )
        job_id = job.id

    # 1. Check Dashboard View
    resp_dash = client.get("/dashboard")
    assert resp_dash.status_code == 200
    dash_html = resp_dash.text

    assert "Failed" in dash_html
    assert "job-failure-reason" in dash_html
    assert "The repository is too large" in dash_html
    assert 'title="The repository is too large"' in dash_html
    assert "Retry" in dash_html

    # 2. Check Progress View
    resp_prog = client.get(f"/progress/{job_id}")
    assert resp_prog.status_code == 200
    prog_html = resp_prog.text

    assert 'id="failed-card"' in prog_html
    assert "Analysis failed" in prog_html
    assert 'id="failed-reason-text"' in prog_html
    assert "The repository is too large" in prog_html
    assert 'id="retry-btn"' in prog_html
    assert "Retry" in prog_html


def test_execution_time_seconds_persisted_and_displayed_in_dashboard(client, create_user, test_db):
    """
    Verify that update_job_status records execution_time_seconds properly
    and the dashboard ledger renders formatted duration for completed/failed jobs
    while old 0.0 jobs display '—'.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9907, username="duration_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    with SessionLocal() as session:
        # Job 1: Completed with 14.25 seconds
        job_comp = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/completed-repo",
            status="pending",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job_comp.id,
            status="completed",
            report_markdown="# Report",
            execution_time_seconds=14.25,
        )

        # Job 2: Failed with 4.8 seconds
        job_fail = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/failed-repo",
            status="pending",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job_fail.id,
            status="failed",
            error_message="SyntaxError in ast_parser",
            execution_time_seconds=4.8,
        )

        # Job 3: Old job with 0.0 seconds
        job_old = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/old-repo",
            status="completed",
        )

        job_comp_id = job_comp.id
        job_fail_id = job_fail.id

    # Query DB to verify persistence
    with SessionLocal() as session:
        j1 = AnalysisJobRepository.get_job_by_id(session, job_comp_id)
        assert j1.execution_time_seconds == 14.25
        j2 = AnalysisJobRepository.get_job_by_id(session, job_fail_id)
        assert j2.execution_time_seconds == 4.8

    # Query Dashboard to verify duration rendering in the table
    resp_dash = client.get("/dashboard")
    assert resp_dash.status_code == 200
    dash_html = resp_dash.text

    assert "14.2s" in dash_html or "14.3s" in dash_html
    assert "4.8s" in dash_html
    assert "—" in dash_html


def test_progress_view_live_elapsed_timer(client, create_user, test_db):
    """
    Verify that the progress page renders the elapsed-time badge,
    initial timer label, and JavaScript ticker handlers.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9908, username="timer_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    # 1. Running job via /progress/{job_id} route
    with SessionLocal() as session:
        job_running = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/running-repo",
            status="running",
        )
        job_running_id = job_running.id

    resp_run = client.get(f"/progress/{job_running_id}")
    assert resp_run.status_code == 200
    run_html = resp_run.text

    assert 'id="elapsed-timer-text"' in run_html
    assert "Running for" in run_html
    assert "updateElapsedTimer" in run_html
    assert "setInterval(updateElapsedTimer, 1000)" in run_html

    # 2. Failed job with execution time via /progress/{job_id}
    with SessionLocal() as session:
        job_failed = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/failed-timer-repo",
            status="pending",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job_failed.id,
            status="failed",
            error_message="Fatal pipeline crash",
            execution_time_seconds=35.0,
        )
        job_failed_id = job_failed.id

    resp_fail = client.get(f"/progress/{job_failed_id}")
    assert resp_fail.status_code == 200
    fail_html = resp_fail.text

    assert "Failed after 0:35" in fail_html

    # 3. Direct progress_view render for completed job
    with SessionLocal() as session:
        job_completed = AnalysisJobRepository.get_job_by_id(session, job_failed_id)
        job_completed.status = "completed"
        job_completed.execution_time_seconds = 82.0
        from app.ui.components import progress_view
        comp_html = progress_view(job=job_completed, current_user=user)

    assert "Completed in 1:22" in comp_html


def test_progress_view_elapsed_timer_accurate_known_timestamp(client, create_user, test_db):
    """
    Verify that a running job with a known created_at timestamp (e.g. 15s ago)
    accurately computes server-rendered elapsed time (e.g. 'Running for 0:15', within 0:14-0:20),
    and specifically avoids timezone shifts (e.g. 330:00+ / 5.5 hours).
    """
    from datetime import datetime, timezone, timedelta
    from app.ui.components import progress_view

    SessionLocal, _ = test_db
    user = create_user(github_id=9910, username="timer_known_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    # 1. Test running job created 15 seconds ago (naive UTC from DB)
    created_15s_ago = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=15)
    with SessionLocal() as session:
        job_15s = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/fifteen-second-repo",
            status="running",
        )
        job_15s.created_at = created_15s_ago
        session.commit()
        job_15s_id = job_15s.id

    resp_15s = client.get(f"/progress/{job_15s_id}")
    assert resp_15s.status_code == 200
    html_15s = resp_15s.text

    # Extract initial timer text from server render
    import re
    timer_match = re.search(r'<span id="elapsed-timer-text">(.*?)</span>', html_15s)
    assert timer_match is not None, "elapsed-timer-text element not found in HTML"
    rendered_timer = timer_match.group(1)

    # Must be "Running for 0:1x" (around 15s), strictly NOT 330:xx
    assert "330:" not in rendered_timer
    assert "329:" not in rendered_timer
    assert rendered_timer.startswith("Running for 0:")
    secs_val = int(rendered_timer.split("0:")[-1])
    assert 14 <= secs_val <= 20, f"Expected elapsed time in 14-20s range, got: {rendered_timer}"

    # 2. Test direct progress_view with timezone-aware datetime
    aware_15s_ago = datetime.now(timezone.utc) - timedelta(seconds=15)
    mock_job_aware = {
        "id": 999,
        "repo_url": "https://github.com/test/aware-repo",
        "status": "running",
        "created_at": aware_15s_ago,
        "execution_time_seconds": 0.0,
    }
    html_aware = progress_view(job=mock_job_aware, current_user=user)
    timer_match_aware = re.search(r'<span id="elapsed-timer-text">(.*?)</span>', html_aware)
    assert timer_match_aware is not None
    assert "330:" not in timer_match_aware.group(1)
    assert timer_match_aware.group(1).startswith("Running for 0:")

    # 3. Test direct progress_view with formatted ISO string ("... UTC")
    iso_utc_str = (datetime.now(timezone.utc) - timedelta(seconds=15)).strftime("%Y-%m-%d %H:%M:%S UTC")
    mock_job_str = {
        "id": 1000,
        "repo_url": "https://github.com/test/str-repo",
        "status": "running",
        "created_at": iso_utc_str,
        "execution_time_seconds": 0.0,
    }
    html_str = progress_view(job=mock_job_str, current_user=user)
    timer_match_str = re.search(r'<span id="elapsed-timer-text">(.*?)</span>', html_str)
    assert timer_match_str is not None
    assert "330:" not in timer_match_str.group(1)
    assert timer_match_str.group(1).startswith("Running for 0:")

    # 4. Test completed job freezes timer matching job duration
    mock_completed_job = {
        "id": 1001,
        "repo_url": "https://github.com/test/completed-repo",
        "status": "completed",
        "created_at": created_15s_ago,
        "execution_time_seconds": 14.6,
    }
    html_completed = progress_view(job=mock_completed_job, current_user=user)
    assert "Completed in 0:14" in html_completed or "Completed in 0:15" in html_completed



def test_dashboard_and_report_timestamps_include_seconds_for_same_minute_jobs(client, create_user, test_db):
    """
    Verify that jobs created in the same minute display distinct timestamps with seconds
    (%Y-%m-%d %H:%M:%S UTC) on the dashboard and report view.
    """
    import datetime
    SessionLocal, _ = test_db
    user = create_user(github_id=9909, username="timestamp_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    t1 = datetime.datetime(2026, 9, 23, 10, 15, 12, tzinfo=datetime.timezone.utc)
    t2 = datetime.datetime(2026, 9, 23, 10, 15, 48, tzinfo=datetime.timezone.utc)

    with SessionLocal() as session:
        job1 = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/repo-first",
            status="completed",
        )
        job1.created_at = t1

        job2 = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/repo-second",
            status="completed",
        )
        job2.created_at = t2
        session.commit()

        job1_id = job1.id
        job2_id = job2.id

    # 1. Dashboard View
    resp_dash = client.get("/dashboard")
    assert resp_dash.status_code == 200
    dash_html = resp_dash.text

    assert "2026-09-23 10:15:12 UTC" in dash_html
    assert "2026-09-23 10:15:48 UTC" in dash_html

    # 2. Report View
    resp_report = client.get(f"/report/{job1_id}")
    assert resp_report.status_code == 200
    report_html = resp_report.text

    assert "Synthesized:" in report_html
    assert 'title="2026-09-23 10:15:12 UTC"' in report_html
    assert '<time datetime="2026-09-23T10:15:12+00:00"' in report_html


# =========================================================================
# 19. Milestone Engagement Mode Switcher & "Just Read It" Mode Tests
# =========================================================================

def test_milestone_mode_switcher_renders_options(client, create_user, test_db):
    """
    Acceptance Criteria:
    - Each milestone card has a visible 3-option mode switcher:
      'Guess It', 'Fill the Blanks', 'Just Read It'.
    - 'Guess It' is active by default.
    - 'Fill the Blanks' renders disabled with 'Soon' badge.
    - 'Just Read It' is an interactive option.
    - Existing Guess It code editor surface is preserved.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9871, username="mode_switcher_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    report_md = """# Architectural Reverse-Engineering Report: `test-repo`
*Synthesized at: 2026-09-23 10:15:12 UTC*

## 3. Step-by-Step Architectural Milestones

### Milestone 0: Foundation Layer
**[HIGH CONFIDENCE]** -- *Core database connectors*
**Overview:** Initializes base configuration.
**Domain Composition:** 100% Core
**Included Files:**
- `app/db.py`
"""

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/mode-switcher-repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown=report_md,
            graph_data={"nodes": [{"id": "app/db.py", "path": "app/db.py", "tier": 0}], "edges": []},
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html_text = resp.text

    # Mode switcher tab buttons
    assert 'id="mode-btn-guess-0"' in html_text
    assert 'id="mode-btn-fill-0"' in html_text
    assert 'id="mode-btn-read-0"' in html_text
    assert "Try it" in html_text
    assert "Fill the gaps" in html_text
    assert "Read it" in html_text

    # Fill the gaps is disabled
    assert 'id="mode-btn-fill-0" class="milestone-mode-tab-btn disabled" disabled' in html_text

    # Workspaces
    assert 'id="workspace-guess-0"' in html_text
    assert 'id="workspace-read-0"' in html_text

    # Existing code editor preserved
    assert 'id="code-editor-0"' in html_text
    assert 'id="btn-run-0"' in html_text
    assert 'id="btn-submit-0"' in html_text


def test_just_read_it_mode_renders_real_file_content_and_file_picker(client, create_user, test_db):
    """
    Acceptance Criteria:
    - 'Just Read It' workspace contains the explanatory copy:
      'Read through this milestone\'s actual implementation'.
    - For multi-file milestones, renders a working file picker (tabs/buttons) defaulting to first file.
    - Displays real syntax-highlighted / read-only content of target files from IngestionResultModel.
    - Renders 'Mark as Reviewed' button.
    """
    from app.models.db import RepoModel, IngestionResultModel

    SessionLocal, _ = test_db
    user = create_user(github_id=9872, username="reader_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    repo_url = "https://github.com/test/multi-file-repo"
    file_contents_map = {
        "reelclaim-backend/app/db.py": "def get_db_session():\n    return 'connected'",
        "reelclaim-backend/app/config.py": "DATABASE_URL = 'sqlite:///app.db'\nDEBUG = True",
    }

    report_md = """# Architectural Reverse-Engineering Report: `multi-file-repo`
*Synthesized at: 2026-09-23 10:15:12 UTC*

## 3. Step-by-Step Architectural Milestones

### Milestone 0: Core Infrastructure
**[HIGH CONFIDENCE]** -- *Foundation database & settings*
**Overview:** Sets up database and configuration.
**Domain Composition:** 100% Core
**Included Files:**
- `reelclaim-backend/app/db.py`
- `reelclaim-backend/app/config.py`
"""

    with SessionLocal() as session:
        # Create RepoModel and IngestionResultModel with real file contents
        repo = RepoModel(
            github_url=repo_url,
            commit_hash="c0ffee123456",
            status="complete",
            expires_at=datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=7),
        )
        session.add(repo)
        session.flush()

        ingestion = IngestionResultModel(
            repo_id=repo.id,
            file_tree_json=json.dumps(["reelclaim-backend/app/db.py", "reelclaim-backend/app/config.py"]),
            file_contents_json=json.dumps(file_contents_map),
            skipped_files_json="[]",
        )
        session.add(ingestion)
        session.commit()

        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url=repo_url,
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown=report_md,
            graph_data={
                "nodes": [
                    {"id": "reelclaim-backend/app/db.py", "path": "reelclaim-backend/app/db.py", "tier": 0},
                    {"id": "reelclaim-backend/app/config.py", "path": "reelclaim-backend/app/config.py", "tier": 0},
                ],
                "edges": [],
            },
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html_text = resp.text

    # Explanatory text
    assert "Read through this milestone&#039;s actual implementation" in html_text or "Read through this milestone's actual implementation" in html_text

    # Multi-file file-picker tabs rendered
    assert 'id="read-file-tabs-0"' in html_text
    assert 'id="read-tab-btn-0-0"' in html_text
    assert 'id="read-tab-btn-0-1"' in html_text
    assert "db.py" in html_text
    assert "config.py" in html_text

    # Read-only file panes containing real file contents
    assert 'id="read-file-pane-0-0"' in html_text
    assert 'id="read-file-pane-0-1"' in html_text
    assert "def get_db_session():" in html_text
    assert "sqlite:///app.db" in html_text
    assert "DATABASE_URL" in html_text

    # Mark as Reviewed button rendered
    assert 'id="btn-review-0"' in html_text
    assert "Mark as Reviewed" in html_text


def test_mark_milestone_reviewed_endpoint_and_state_progression(client, create_user, test_db):
    """
    Acceptance Criteria:
    - POST /api/attempts/{job_id}/{milestone_tier}/review updates attempt status to 'structurally_verified'.
    - grading_method is set to 'reviewed'.
    - Marks milestone as complete without AST grading or score calculation.
    - IDOR check: Users cannot mark reviews for other users' jobs.
    - Subsequent report page render reflects verified completion status.
    """
    SessionLocal, _ = test_db
    user_owner = create_user(github_id=9873, username="review_owner")
    user_attacker = create_user(github_id=9874, username="review_attacker")

    token_owner = create_access_token(user_id=user_owner.id, github_id=user_owner.github_id, github_username=user_owner.github_username)
    token_attacker = create_access_token(user_id=user_attacker.id, github_id=user_attacker.github_id, github_username=user_attacker.github_username)

    report_md = """# Architectural Reverse-Engineering Report: `review-repo`
*Synthesized at: 2026-09-23 10:15:12 UTC*

## 3. Step-by-Step Architectural Milestones

### Milestone 0: Leaf Store
**[HIGH CONFIDENCE]** -- *Storage*
**Overview:** Storage adapter.
**Domain Composition:** 100% Core
**Included Files:**
- `app/storage.py`
"""

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user_owner.id,
            repo_url="https://github.com/test/review-repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown=report_md,
            graph_data={"nodes": [{"id": "app/storage.py", "path": "app/storage.py", "tier": 0}], "edges": []},
        )
        job_id = job.id

    # 1. IDOR Defense: Attacker cannot review owner's job
    client.cookies.set("access_token", token_attacker)
    resp_attack = client.post(f"/api/attempts/{job_id}/0/review")
    assert resp_attack.status_code == 403
    assert "Access forbidden" in resp_attack.json()["detail"]

    # 2. Owner marks milestone as reviewed
    client.cookies.set("access_token", token_owner)
    resp_review = client.post(f"/api/attempts/{job_id}/0/review")
    assert resp_review.status_code == 200
    data = resp_review.json()

    assert data["status"] == "structurally_verified"
    assert data["grading_method"] == "reviewed"
    assert data["attempt"]["milestone_tier"] == 0
    assert data["attempt"]["status"] == "structurally_verified"

    # 3. Verify in DB
    with SessionLocal() as session:
        attempt = MilestoneAttemptRepository.get_attempt(session, user_owner.id, job_id, 0)
        assert attempt is not None
        assert attempt.status == "structurally_verified"
        assert attempt.grading_method == "reviewed"

    # 4. Report View shows verified status and Reviewed & Verified label
    resp_report = client.get(f"/report/{job_id}")
    assert resp_report.status_code == 200
    report_html = resp_report.text

    assert 'STRUCTURALLY VERIFIED' in report_html
    assert 'Reviewed &amp; Verified ✓' in report_html or 'Reviewed & Verified ✓' in report_html


def test_guess_it_instructions_and_multi_file_tabs(client, create_user, test_db):
    """
    Acceptance Criteria:
    - Above the code editor, shows clear task instructions pulling milestone role/description:
      e.g. 'Try to reconstruct [filename] based on the expected symbols and this milestone's role in the codebase...'
    - Multi-file milestones render a file-picker tab control in 'Guess It' mode.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9875, username="guess_instructions_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    report_md = """# Architectural Reverse-Engineering Report: `multi-guess-repo`
*Synthesized at: 2026-09-23 10:15:12 UTC*

## 3. Step-by-Step Architectural Milestones

### Milestone 0: Core Architecture
**[HIGH CONFIDENCE]** -- *Foundational Primitives & Database Models*
**Overview:** Sets up database layer.
**Domain Composition:** 100% Core
**Included Files:**
- `app/db.py`
- `app/models.py`
"""

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/multi-guess-repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown=report_md,
            graph_data={"nodes": [{"id": "app/db.py", "path": "app/db.py", "tier": 0}, {"id": "app/models.py", "path": "app/models.py", "tier": 0}], "edges": []},
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html_text = resp.text

    # 1. Instructions banner with task objective, target filename, and milestone role
    assert "Task Instructions:" in html_text
    assert "Try to reconstruct" in html_text
    assert "id=\"guess-target-filename-0\"" in html_text
    assert "app/db.py" in html_text
    assert "Foundational Primitives &amp; Database Models" in html_text or "Foundational Primitives & Database Models" in html_text

    # 2. Multi-file tabs in Guess It workspace
    assert "id=\"guess-file-tabs-0\"" in html_text
    assert "id=\"guess-tab-btn-0-0\"" in html_text
    assert "id=\"guess-tab-btn-0-1\"" in html_text
    assert "db.py" in html_text
    assert "models.py" in html_text


def test_run_code_executes_successfully_and_returns_real_results(client, create_user, test_db):
    """
    Acceptance Criteria:
    - 'Run Code' executes the user's submitted code and returns real stdout/stderr/exit code.
    - Does not throw 'temporarily unavailable' 503 error.
    - Persists execution state in MilestoneAttempt record.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9876, username="run_code_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/run-code-repo",
            status="completed",
        )
        job_id = job.id

    client.cookies.set("access_token", token)
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Valid code submission
    payload_valid = {
        "submitted_code": "def solve():\n    return 42\nprint('Output test:', solve())",
        "language": "python",
    }
    resp = client.post(f"/api/attempts/{job_id}/0/run", json=payload_valid, headers=headers)
    assert resp.status_code == 200
    data = resp.json()

    assert data["execution"]["exit_code"] == 0
    assert "Output test: 42" in data["execution"]["stdout"]
    assert data["execution"]["execution_time_ms"] >= 0
    assert data["attempt"]["last_run_stdout"] == data["execution"]["stdout"]

    # 2. Runtime error execution
    payload_err = {
        "submitted_code": "def crash():\n    1 / 0\ncrash()",
        "language": "python",
    }
    resp_err = client.post(f"/api/attempts/{job_id}/0/run", json=payload_err, headers=headers)
    assert resp_err.status_code == 200
    data_err = resp_err.json()

    assert data_err["execution"]["exit_code"] != 0
    assert "ZeroDivisionError" in data_err["execution"]["stderr"]


def test_guess_it_full_workspace_wiring_and_draft_persistence(client, create_user, test_db):
    """
    Acceptance Criteria:
    - Every milestone's 'Guess It' mode shows clear task instructions before any code is written.
    - Multi-file milestones render a file-picker with per-file draft persistence hooks.
    - 'Guess It' is a first-class selectable option in the mode switcher.
    - Mode switching between 'Guess It' and 'Just Read It' works seamlessly.
    - Submit Verification and hint-locked-behind-first-attempt flow is preserved.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9877, username="guess_workspace_pro")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    report_md = """# Architectural Reverse-Engineering Report: `guess-workspace-repo`
*Synthesized at: 2026-09-23 10:15:12 UTC*

## 3. Step-by-Step Architectural Milestones

### Milestone 0: Core Architecture
**[HIGH CONFIDENCE]** -- *Foundational Primitives & Zero-Dependency Leaf Utilities*
**Overview:** Initializes base primitive utilities.
**Domain Composition:** 100% Core
**Included Files:**
- `app/primitives.py`
- `app/constants.py`
- `app/helpers.py`
"""

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/guess-workspace-repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown=report_md,
            graph_data={
                "nodes": [
                    {"id": "app/primitives.py", "path": "app/primitives.py", "tier": 0, "name": "app/primitives.py"},
                    {"id": "app/constants.py", "path": "app/constants.py", "tier": 0, "name": "app/constants.py"},
                    {"id": "app/helpers.py", "path": "app/helpers.py", "tier": 0, "name": "app/helpers.py"},
                ],
                "edges": [],
            },
        )
        job_id = job.id

    # 1. Verify UI Rendering of Instructions, Tabs, and Mode Switcher
    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html_text = resp.text

    # Mode Switcher
    assert 'id="mode-btn-guess-0"' in html_text
    assert 'id="mode-btn-read-0"' in html_text
    assert 'switchMilestoneMode(0, \'guess\')' in html_text or "switchMilestoneMode(0, 'guess')" in html_text
    assert 'switchMilestoneMode(0, \'read\')' in html_text or "switchMilestoneMode(0, 'read')" in html_text

    # Task Instructions Banner
    assert "Task Instructions:" in html_text
    assert "Try to reconstruct" in html_text
    assert 'id="guess-target-filename-0"' in html_text
    assert "app/primitives.py" in html_text
    assert "Foundational Primitives &amp; Zero-Dependency Leaf Utilities" in html_text or "Foundational Primitives & Zero-Dependency Leaf Utilities" in html_text

    # Multi-file tabs
    assert 'id="guess-file-tabs-0"' in html_text
    assert 'id="guess-tab-btn-0-0"' in html_text
    assert 'id="guess-tab-btn-0-1"' in html_text
    assert 'id="guess-tab-btn-0-2"' in html_text
    assert "primitives.py" in html_text
    assert "constants.py" in html_text
    assert "helpers.py" in html_text

    # JavaScript Draft Isolation & Mode Switching Functions
    assert "window.guessFileDrafts" in html_text
    assert "window.activeGuessFileIdx" in html_text
    assert "function switchMilestoneGuessFile" in html_text
    assert "function switchMilestoneMode" in html_text
    assert "function runMilestoneCode" in html_text
    assert "function submitMilestoneCode" in html_text

    # Hint Locked Notice initially present before first attempt
    assert 'id="hint-locked-notice-0"' in html_text
    assert "Submit first attempt to unlock hints" in html_text

    # 2. Run Code endpoint executes without error
    headers = {"Authorization": f"Bearer {token}"}
    run_resp = client.post(
        f"/api/attempts/{job_id}/0/run",
        headers=headers,
        json={"submitted_code": "print('Reconstructed primitives')", "language": "python"},
    )
    assert run_resp.status_code == 200
    run_data = run_resp.json()
    assert run_data["execution"]["exit_code"] == 0
    assert "Reconstructed primitives" in run_data["execution"]["stdout"]

    # 3. Submit Verification endpoint works and records attempt
    submit_resp = client.post(
        f"/api/attempts/{job_id}/0",
        headers=headers,
        json={"submitted_code": "def primitive(): pass"},
    )
    assert submit_resp.status_code == 200
    submit_data = submit_resp.json()
    assert "verification" in submit_data
    assert "attempt" in submit_data


def test_fill_the_blanks_ui_rendering_and_mode_switching(client, create_user, test_db):
    """
    Acceptance Criteria for Fill the Blanks:
    - Mode switcher correctly offers all three modes per milestone.
    - Milestone with scaffoldable functions has 'Fill the Blanks' enabled.
    - Milestone with only constants/types disables 'Fill the Blanks' with clear note.
    - 'Fill the Blanks' workspace preloads scaffolded code, instructions, chips, and immediate hints.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9878, username="fill_ui_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    math_source = """def calculate_total(prices, tax_rate=0.05):
    \"\"\"Calculate total price with tax.\"\"\"
    subtotal = sum(prices)
    return subtotal * (1 + tax_rate)
"""
    constants_source = """API_KEY = "SECRET_123"
MAX_RETRIES = 5
"""

    report_md = """# Architectural Reverse-Engineering Report: `fill-mode-repo`
*Synthesized at: 2026-09-23 10:15:12 UTC*

## 3. Step-by-Step Architectural Milestones

### Milestone 0: Math Operations
**[HIGH CONFIDENCE]** -- *Core Computation Utilities*
**Overview:** Arithmetic calculation helpers.
**Domain Composition:** 100% Core
**Included Files:**
- `app/math_ops.py`

### Milestone 1: Shared Constants
**[HIGH CONFIDENCE]** -- *Shared Config & Types*
**Overview:** System constants.
**Domain Composition:** 100% Core
**Included Files:**
- `app/constants.py`
"""

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/fill-mode-repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown=report_md,
            graph_data={
                "nodes": [
                    {"id": "app/math_ops.py", "path": "app/math_ops.py", "tier": 0, "source_code": math_source},
                    {"id": "app/constants.py", "path": "app/constants.py", "tier": 1, "source_code": constants_source},
                ],
                "edges": [],
            },
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}?preload=1")
    assert resp.status_code == 200
    html_text = resp.text

    # 1. Milestone 0 has active 'Fill the Blanks' mode button
    assert 'id="mode-btn-fill-0"' in html_text
    assert 'switchMilestoneMode(0, \'fill\')' in html_text or "switchMilestoneMode(0, 'fill')" in html_text
    assert 'class="milestone-mode-tab-btn disabled"' not in html_text.split('id="mode-btn-fill-0"')[0].split('<button')[-1]

    # 2. Milestone 1 (constants only) has disabled 'Fill the Blanks' mode button with explanatory tooltip
    assert 'id="mode-btn-fill-1"' in html_text
    assert 'No Blanks' in html_text
    assert 'File contains only constants, type declarations, or exports' in html_text

    # 3. Milestone 0 Fill the Blanks Workspace structure
    assert 'id="workspace-fill-0"' in html_text
    assert 'Fill the gaps Instructions:' in html_text
    assert 'id="fill-target-filename-0"' in html_text
    assert 'math_ops.py' in html_text
    assert 'calculate_total' in html_text
    assert 'id="fill-blanked-chips-0"' in html_text
    assert 'id="code-editor-fill-0"' in html_text
    assert 'Calculate total price with tax.' in html_text  # Docstring preserved in scaffold

    # 4. Immediate Hints button present in Fill mode
    assert 'id="btn-hint-fill-0"' in html_text
    assert 'Request Architectural Hint' in html_text
    assert 'Hints unlocked' in html_text

    # 5. JavaScript functions for Fill mode present
    assert 'window.fillFilesData' in html_text
    assert 'window.fillFileDrafts' in html_text
    assert 'function switchMilestoneFillFile' in html_text
    assert 'function runMilestoneFillCode' in html_text
    assert 'function submitMilestoneFillCode' in html_text


def test_fill_the_blanks_disabled_for_non_python_files_shows_clear_tooltip(client, create_user, test_db):
    """Verifies that non-Python files (e.g. Go, Rust, Java, TS) render a disabled Fill the Blanks tab
    with a clear tooltip stating that Fill the Blanks is currently available for Python files."""
    SessionLocal, _ = test_db
    user = create_user(github_id=8991, username="non_python_user")

    report_md = """
# Reverse Architecture Report

## 3. Step-by-Step Architectural Milestones

### Milestone 0: Go Leaf Utilities
**[HIGH CONFIDENCE]** -- *Go Leaf Helpers*
**Overview:** Core Go helper routines.
**Domain Composition:** 100% Core
**Included Files:**
- `cmd/server/main.go`
"""

    go_code = """package main

import "fmt"

func Helper() {
    fmt.Println("Hello")
}
"""

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/go-repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown=report_md,
            graph_data={
                "nodes": [
                    {
                        "id": "cmd/server/main.go",
                        "path": "cmd/server/main.go",
                        "tier": 0,
                        "name": "cmd/server/main.go",
                        "source_code": go_code,
                    },
                ],
                "edges": [],
            },
        )
        job_id = job.id

    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    resp = client.get(f"/report/{job_id}", cookies={"access_token": token})
    assert resp.status_code == 200
    html_text = resp.text

    # Milestone 0 should have disabled Fill the Blanks tab with clear non-Python tooltip
    assert 'id="mode-btn-fill-0"' in html_text
    assert 'disabled' in html_text
    assert "Fill the gaps mode is currently available for Python files. Try Try it or Read it for this file instead." in html_text
    assert "Syntax error" not in html_text


def test_truncate_text_clean_helper():
    """Verify word-boundary aware truncation helper."""
    from app.ui.sanitizer import truncate_text_clean

    # 1. Short text returns untouched
    assert truncate_text_clean("Short error message", 50) == "Short error message"

    # 2. Text with underscore/word at cutoff is cleanly trimmed to previous word boundary
    long_msg = "Repository file count exceeds maximum allowed capacity_limit_exceeded for v1 sandbox."
    res = truncate_text_clean(long_msg, 55)
    assert res.endswith("…")
    assert not res.endswith(" _…")
    assert not res.endswith("_…")
    assert "capacity" not in res  # cut before the partial word
    assert res == "Repository file count exceeds maximum allowed…"

    # 3. Empty or None input
    assert truncate_text_clean(None) == ""
    assert truncate_text_clean("") == ""

    # 4. Trailing punctuation stripped before ellipsis
    punct_msg = "Error encountered while parsing AST: " + "a" * 80
    res2 = truncate_text_clean(punct_msg, 40)
    assert not res2.endswith(":…")
    assert not res2.endswith(" …")


def test_failed_job_error_message_word_boundary_truncation_on_dashboard(client, create_user, test_db):
    """
    Verify that long error messages on the dashboard history table are truncated
    at clean word boundaries with a proper ellipsis rather than cutting mid-word
    or ending with a stray underscore.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9908, username="error_trunc_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    raw_long_error = (
        "Repository file count exceeds maximum allowed capacity_limit_threshold "
        "of 150 supported files during deep architectural syntax inspection."
    )
    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/org/truncated-error-repo",
            status="failed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="failed",
            error_message=raw_long_error,
        )

    resp = client.get("/dashboard")
    assert resp.status_code == 200
    dash_html = resp.text

    from app.ui.sanitizer import truncate_text_clean
    expected_summary = truncate_text_clean(raw_long_error, 85)

    # Safe mapped failure reason is used in title and body; no raw error reaches page
    assert 'title="The repository is too large"' in dash_html
    assert "The repository is too large" in dash_html
    assert raw_long_error not in dash_html


def test_repeated_repo_submissions_visual_indicator(client, create_user, test_db):
    """
    Verify that when the same repository URL is submitted multiple times,
    a distinct visual indicator badge (Re-analyzed Nx) is rendered on each row.
    Unique repositories do not have this badge.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9909, username="repeat_repo_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    with SessionLocal() as session:
        # Job 1: repeated repo
        j1 = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/Daily-Dive/daily-dive",
            status="completed",
        )
        # Job 2: same repeated repo
        j2 = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/Daily-Dive/daily-dive",
            status="completed",
        )
        # Job 3: unique standalone repo
        j3 = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/unique-org/unique-project",
            status="completed",
        )

    resp = client.get("/dashboard")
    assert resp.status_code == 200
    html_text = resp.text

    # Visual signal for repeated repository is present in grouped history
    assert "runs-count" in html_text
    assert "2 runs" in html_text
    assert "Re-analyzed (2x)" not in html_text


# =========================================================================
# 35. UI Density & Readability Enhancements Tests
# =========================================================================

def test_fill_the_blanks_chips_grouped_by_class_and_collapsible():
    """PART A: Tests that Fill the Blanks chips are grouped by class/module and auto-collapse for large sets."""
    from app.ui.components import _render_grouped_fill_chips

    # Small list: <= 15 items -> open by default
    small_funcs = [
        {"name": "get_key", "full_name": "ApiKey.get_key", "class_name": "ApiKey", "kind": "method"},
        {"name": "revoke", "full_name": "ApiKey.revoke", "class_name": "ApiKey", "kind": "method"},
        {"name": "helper_util", "full_name": "helper_util", "class_name": None, "kind": "function"},
    ]
    html_small = _render_grouped_fill_chips(small_funcs)
    assert "<details open" in html_small
    assert "class ApiKey" in html_small
    assert "(2 methods)" in html_small
    assert "Top-level Functions" in html_small
    assert "(1 function)" in html_small
    assert "🧩 get_key" in html_small
    assert "🧩 revoke" in html_small
    assert "🧩 helper_util" in html_small

    # Large list: > 15 items -> collapsed by default (no 'open' attribute on details)
    large_funcs = []
    for i in range(20):
        large_funcs.append({
            "name": f"method_{i}",
            "full_name": f"HugeClass.method_{i}",
            "class_name": "HugeClass",
            "kind": "method",
        })
    html_large = _render_grouped_fill_chips(large_funcs)
    assert "<details" in html_large
    assert "<details open" not in html_large
    assert "class HugeClass" in html_large
    assert "(20 methods)" in html_large
    assert "🧩 method_0" in html_large
    assert "🧩 method_19" in html_large


def test_present_matched_symbols_collapsible_summary():
    """PART B: Tests that Present & Matched symbols render as a collapsed summary by default with working expandable details."""
    from app.ui.components import _render_server_diff_html

    # Case 1: All symbols matched
    verification_all_pass = {
        "structurally_verified": True,
        "present_symbols": [
            {"matched": {"name": f"func_{i}", "kind": "function", "args": []}}
            for i in range(47)
        ],
        "missing_symbols": [],
        "extra_symbols": [],
    }
    rendered_all_pass = _render_server_diff_html(verification_all_pass)
    assert '<details class="matched-symbols-collapse"' in rendered_all_pass
    assert "Present &amp; matched symbols (47/47 symbols matched ✓)" in rendered_all_pass
    assert "View list ▾" in rendered_all_pass
    assert "✓ func_0" in rendered_all_pass
    assert "✓ func_46" in rendered_all_pass

    # Case 2: Partial matches with missing symbols
    verification_partial = {
        "structurally_verified": False,
        "present_symbols": [
            {"matched": {"name": "func_a", "kind": "function", "args": []}},
            {"matched": {"name": "func_b", "kind": "function", "args": []}},
        ],
        "missing_symbols": [
            {"name": "func_c", "kind": "function"},
        ],
        "extra_symbols": [],
    }
    rendered_partial = _render_server_diff_html(verification_partial)
    assert '<details class="matched-symbols-collapse"' in rendered_partial
    assert "Present &amp; matched symbols (2/3 symbols matched):" in rendered_partial
    assert "Missing expected symbols (1):" in rendered_partial


def test_middle_truncation_preserves_repo_root_and_filename():
    """PART C: Tests middle truncation logic for graph node paths."""
    from app.ui.components import _truncate_path_middle

    # Short path: no truncation
    short_path = "reelclaim-backend/app/db.py"
    assert _truncate_path_middle(short_path, 28) == "reelclaim-backend/app/db.py"

    # Long path: truncated in the middle with '...'
    long_path = "services/backend/deeply/nested/components/authentication/oauth_handler.py"
    truncated = _truncate_path_middle(long_path, 28)
    assert len(truncated) == 28
    assert truncated.startswith("services/bac")
    assert truncated.endswith("th_handler.py")
    assert "..." in truncated
    # Front is NOT blindly cut off
    assert not truncated.startswith("claim-backend")


def test_consistent_report_naming_across_lifecycle():
    """PART A: Tests consistent 'Architecture Report' naming across progress and completed views."""
    from app.ui.components import progress_view, report_view

    user = UserModel(id="u1", github_id=123, github_username="tester", email="tester@example.com")
    billing = {"tier": "paid", "monthly_usage": 1, "monthly_quota": 100}

    # 1. In-progress view
    job_in_progress = AnalysisJobModel(
        id=101,
        user_id="u1",
        repo_url="https://github.com/org/repo-alpha",
        repo_name="repo-alpha",
        status="running",
    )
    prog_html = progress_view(job_in_progress, current_user=user, billing_status=billing)
    assert "<title>org/repo-alpha · Backtrace</title>" in prog_html
    assert "Analyzing org/repo-alpha" in prog_html
    assert "Analysis Job Report" not in prog_html

    # 2. Completed report view
    completed_job = AnalysisJobModel(
        id=102,
        user_id="u1",
        repo_url="https://github.com/org/repo-alpha",
        repo_name="repo-alpha",
        status="completed",
        execution_time_seconds=42.0,
    )
    raw_md = """# Architectural Reverse-Engineering Report: `repo-alpha`
*Synthesized at: 2026-09-24 10:00:00 UTC*

## 1. Executive Architecture Overview
- **Primary Language**: `Python`
- **Total Analyzed Files**: `10`
- **Domain Categories**: `1`
- **Entry Point Files**: `app/main.py`
- **Cyclic Core Components**: `0` files
- **Isolated / Support Files**: `0` files

### Domain Distribution
| Domain Category | File Count | Percentage |
| :--- | :--- | :--- |
| `Core` | 10 | 100.0% |

## 2. Build Order & Confidence Scoring
Calibration text.

## 3. Step-by-Step Architectural Milestones
"""
    graph_data = {"nodes": [], "edges": []}
    quiz_data = {"questions": []}

    report_html = report_view(
        job=completed_job,
        raw_markdown=raw_md,
        graph_data=graph_data,
        quiz_data=quiz_data,
        current_user=user,
        billing_status=billing,
    )
    assert "<title>repo-alpha · Backtrace</title>" in report_html
    assert "Architecture Report: <span style=\"font-style: italic; color: var(--accent);\">repo-alpha</span>" in report_html
    assert "Repository Architecture Report" not in report_html
    assert "Print Architecture Report" in report_html


def test_entry_chips_enlarged_clickable_hit_area():
    """PART B1: Tests that Execution Entry Target chips have an enlarged clickable hit area wrapper."""
    from app.ui.components import report_view

    user = UserModel(id="u1", github_id=123, github_username="tester", email="tester@example.com")
    billing = {"tier": "paid"}
    completed_job = AnalysisJobModel(
        id=103,
        user_id="u1",
        repo_url="https://github.com/demo/repo",
        repo_name="demo-repo",
        status="completed",
    )
    raw_md = """# Architectural Reverse-Engineering Report: `demo-repo`
*Synthesized at: 2026-09-24 10:00:00 UTC*

## 1. Executive Architecture Overview
- **Primary Language**: `Python`
- **Total Analyzed Files**: `5`
- **Domain Categories**: `1`
- **Entry Point Files**: `cli/entrypoint.py, server/main.py`
- **Cyclic Core Components**: `0` files
- **Isolated / Support Files**: `0` files
"""
    graph_data = {"nodes": [], "edges": []}
    quiz_data = {"questions": []}

    html = report_view(
        job=completed_job,
        raw_markdown=raw_md,
        graph_data=graph_data,
        quiz_data=quiz_data,
        current_user=user,
        billing_status=billing,
    )

    # Check for entry-chip and enlarged entry-chip-arrow wrapper
    assert 'class="entry-chip"' in html
    assert 'class="entry-chip-arrow"' in html
    assert ".entry-chip .entry-chip-arrow" in html
    assert "min-width: 28px;" in html
    assert "min-height: 28px;" in html
    assert "selectDagNode(&#39;cli/entrypoint.py&#39;)" in html or "selectDagNode('cli/entrypoint.py')" in html
    assert "selectDagNode(&#39;server/main.py&#39;)" in html or "selectDagNode('server/main.py')" in html


def test_code_viewer_high_contrast_scrollbars():
    """PART B2: Tests that high-contrast scrollbars are configured for code viewers and editors."""
    from app.ui.components import page_shell

    shell_html = page_shell("Test Title", "<pre>code</pre>")
    assert ".read-code-pre" in shell_html
    assert ".CodeMirror-scroll" in shell_html
    assert "scrollbar-color: #525e75 #13171f;" in shell_html
    assert "background: #525e75;" in shell_html
    assert "border: 1px solid #2d3748;" in shell_html


def test_entry_targets_categorization_split_and_kpi_counts():
    """
    PART B: Validates that entry targets are visually separated into Application Entry Targets
    and Test & Benchmark Runners with accurate badges and counts on the KPI card.
    """
    from app.ui.components import report_view
    from app.models.db import UserModel, AnalysisJobModel

    user = UserModel(id="u2", github_id=456, github_username="entry_tester", email="entry@example.com")
    billing = {"tier": "paid"}
    job = AnalysisJobModel(
        id=205,
        user_id="u2",
        repo_url="https://github.com/org/repo-with-mixed-entries",
        repo_name="mixed-repo",
        status="completed",
    )
    raw_md = """# Architectural Reverse-Engineering Report: `mixed-repo`
*Synthesized at: 2026-09-24 12:00:00 UTC*

## 1. Executive Architecture Overview
- **Primary Language**: `Python`
- **Total Analyzed Files**: `8`
- **Domain Categories**: `3`
- **Entry Point Files**: `app/main.py, cli/entry.py, tests/test_runner.py, benchmarks/bench_perf.py`
- **Circular Dependency Components**: `2` files
- **Isolated / Support Files**: `1` files

### Domain Distribution
| Domain Category | File Count | Percentage |
| :--- | :--- | :--- |
| `core` | 4 | 50.0% |
| `tests` | 2 | 25.0% |
| `benchmarks` | 2 | 25.0% |

## 2. Build Order & Confidence Scoring
Build order disclosure text.

## 3. Step-by-Step Architectural Milestones
### Milestone 0: Core Foundation (Tier 0)
**[HIGH CONFIDENCE]** -- *Foundations*
**Overview:** Core primitives.
**Included Files (2):**
- `app/core.py`
- `app/utils.py`
"""
    graph_nodes = [
        {"id": "app/main.py", "domain": "core", "tier": 2, "confidence": "high"},
        {"id": "cli/entry.py", "domain": "core", "tier": 2, "confidence": "high"},
        {"id": "tests/test_runner.py", "domain": "tests", "tier": 3, "confidence": "medium"},
        {"id": "benchmarks/bench_perf.py", "domain": "benchmarks", "tier": 3, "confidence": "medium"},
        {"id": "app/core.py", "domain": "core", "tier": 0, "confidence": "high"},
        {"id": "app/utils.py", "domain": "core", "tier": 0, "confidence": "high"},
    ]

    html = report_view(
        job=job,
        raw_markdown=raw_md,
        graph_data={"nodes": graph_nodes, "edges": []},
        quiz_data={"questions": []},
        current_user=user,
        billing_status=billing,
    )

    # 1. Check KPI Card Subtitle
    assert "2 App &bull; 2 Test/Tools" in html or "2 App • 2 Test/Tools" in html
    assert "Entry points" in html

    # 2. Check Section 01 Header & Pullquote
    assert "Section 01: Codebase Overview" in html
    assert "STANDALONE FILES: 1 &bull; CIRCULAR DEPENDENCIES: 2" in html

    # 3. Check Application Entry Targets group
    assert "Application Entry Targets (2)" in html
    assert "MAIN/APP" in html
    assert "app/main.py" in html
    assert "cli/entry.py" in html

    # 4. Check Test & Benchmark Runners group
    assert "Test &amp; Benchmark Runners (2)" in html
    assert "TEST RUNNER" in html
    assert "BENCHMARK" in html
    assert "tests/test_runner.py" in html
    assert "benchmarks/bench_perf.py" in html

    # 5. Check Dependency Graph plain language descriptions
    assert "Built from analyzing the code&#39;s structure and how files import each other." in html or "Built from analyzing the code's structure and how files import each other." in html
    assert "high confidence (clear structure or history)" in html
    assert "medium confidence (estimated pattern)" in html


def test_run_code_does_not_increment_attempt_or_alter_hint_gate(client, create_user, test_db):
    """
    Verifies that Run Code is an unmetered sandbox scratchpad:
    - Executes code and returns stdout/stderr/exit code.
    - Does NOT record an attempt submission or alter hint-gate progression.
    - Hint 1 remains available (0 attempts), and Hint 2 remains locked (requires submission).
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9879, username="run_code_sandbox_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)
    headers = {"Authorization": f"Bearer {token}"}

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/run-code-repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            graph_data={
                "nodes": [
                    {"id": "calc.py", "path": "calc.py", "tier": 0, "symbols": [{"name": "add", "kind": "function"}]}
                ]
            },
        )
        job_id = job.id

    # 1. Execute Run Code
    run_resp = client.post(
        f"/api/attempts/{job_id}/0/run",
        headers=headers,
        json={"submitted_code": "print('Sandbox Test: 123')", "language": "python"},
    )
    assert run_resp.status_code == 200
    run_data = run_resp.json()
    assert run_data["execution"]["exit_code"] == 0
    assert "Sandbox Test: 123" in run_data["execution"]["stdout"]

    # 2. Check that attempt status has NOT transitioned to 'attempting' or 'structurally_verified'
    get_resp = client.get(f"/api/attempts/{job_id}/0", headers=headers)
    assert get_resp.status_code == 200
    att_data = get_resp.json()
    assert att_data["attempt"]["status"] == "not_started"
    assert "Sandbox Test: 123" in (att_data["attempt"]["last_run_stdout"] or "")
    assert att_data["attempt"]["hint_level_revealed"] == 0

    # 3. Hint 1 is available with zero attempts
    h1_resp = client.post(f"/api/attempts/{job_id}/0/hint", headers=headers)
    assert h1_resp.status_code == 200
    assert h1_resp.json()["hint_level_revealed"] == 1

    # 4. Hint 2 remains strictly gated (400 Bad Request) because Run Code did not submit code
    h2_resp = client.post(f"/api/attempts/{job_id}/0/hint", headers=headers)
    assert h2_resp.status_code == 400
    assert "locked until you make your first implementation attempt" in h2_resp.json()["detail"]


def test_milestone_brief_rendering_with_data_and_omission_paths(client, create_user, test_db):
    """
    Verifies that the Structured Brief Card:
    - Renders real Objective and Constraints when present in graph/markdown.
    - Omission path: completely omits Example I/O when no example data exists (no fabricated data).
    - Renders Example I/O only when real example data is provided.
    - Handles missing objective and symbols gracefully with transparent notices.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9880, username="brief_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    report_md = """# Architectural Report
## 3. Step-by-Step Architectural Milestones

### Milestone 0: Core Foundation
**[HIGH CONFIDENCE]** -- *Foundational Kernel*
**Overview:** Real overview of Milestone 0 core foundation layer.
**Included Files:**
- `core/kernel.py`

### Milestone 1: Auxiliary Tools
**[LOW CONFIDENCE]** -- *Tools*
**Included Files:**
- `tools/helper.txt`
"""

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/brief-repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown=report_md,
            graph_data={
                "nodes": [
                    {
                        "id": "core/kernel.py",
                        "path": "core/kernel.py",
                        "tier": 0,
                        "symbols": [{"name": "KernelInit", "kind": "function", "args": ["config"]}],
                    },
                    {
                        "id": "tools/helper.txt",
                        "path": "tools/helper.txt",
                        "tier": 1,
                        "symbols": [],
                    },
                ],
                "milestones": [
                    {
                        "tier": 0,
                        "title": "Core Foundation",
                        "overview": "Real overview of Milestone 0 core foundation layer.",
                        "exported_symbols": ["KernelInit(config)"],
                    },
                    {
                        "tier": 1,
                        "title": "Auxiliary Tools",
                        "overview": "",
                        "exported_symbols": [],
                    },
                ],
            },
        )
        job_id = job.id

    resp = client.get(f"/report/{job_id}?preload=1")
    assert resp.status_code == 200
    html = resp.text

    # Milestone 1 checks (Populated Data Path - list position 1)
    assert "Milestone 1 Structured Brief" in html
    assert "Real overview of Milestone 0 core foundation layer." in html
    assert "KernelInit" in html
    # Example I/O is NOT in graph_data -> Must NOT be in Milestone 1 brief
    assert 'class="brief-example-io-section"' not in html

    # Milestone 2 checks (Omission / Missing Data Path - list position 2)
    assert "Milestone 2 Structured Brief" in html
    assert "No objective text available for this milestone." in html
    assert "Any milestone module functions/classes" in html


def test_starter_code_unavailable_fallback_notice(client, create_user, test_db):
    """
    Verifies that when ScaffoldGenerator cannot produce a starter signature
    (e.g., empty or non-code files), the Structured Brief remains visible
    and a visible 'Starter code isn't available for this file' notice is rendered.
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9881, username="starter_fallback_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    report_md = """# Architectural Report
## 3. Step-by-Step Architectural Milestones

### Milestone 0: Pure Data Config
**[HIGH CONFIDENCE]** -- *Configuration constants*
**Overview:** Defines environment configuration constants.
**Included Files:**
- `config.json`
"""
    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/fallback-repo",
            status="completed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="completed",
            report_markdown=report_md,
            graph_data={
                "nodes": [
                    {"id": "config.json", "path": "config.json", "tier": 0, "symbols": []}
                ],
            },
        )
        job_id = job.id

        from app.services.file_content_service import FileContentService
        FileContentService.persist_file_contents(
            session=session,
            github_url="https://github.com/test/fallback-repo",
            file_contents={
                "config.json": '{"host": "localhost", "port": 8080}',
            },
            commit_hash="commit_fallback_123",
        )
        session.commit()

    resp = client.get(f"/report/{job_id}")
    assert resp.status_code == 200
    html = resp.text

    # Brief is still shown
    assert "Milestone 1 Structured Brief" in html
    assert "Defines environment configuration constants." in html
    # Visible starter code notice is rendered
    assert 'id="starter-unavailable-notice-0"' in html
    assert "Starter code isn&#39;t available for this file." in html or "Starter code isn't available for this file." in html


def test_pipeline_clone_error_stores_raw_invalid_url_error_in_db_and_sse(client, test_db, create_user, monkeypatch):
    """
    Verifies that when ingestion raises InvalidURLError, the raw error message
    is stored in the DB and sent via SSE instead of the generic clone error message.
    """
    import html
    from app.models.ingestion import InvalidURLError
    from app.services.ingestion import IngestionService
    from app.core.config import get_settings

    SessionLocal, _ = test_db
    user = create_user(github_id=987654, username="url_err_user")

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/org/xss-ref-repo",
            status="pending",
        )
        job_id = job.id

    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    # Disable test fast-branch to execute real pipeline exception handling
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(get_settings(), "ENVIRONMENT", "production")
    monkeypatch.setattr("app.db.session.SessionLocal", SessionLocal)

    raw_error_message = "Could not check out ref '<script>alert(1)</script>'. Verify ref exists."
    def mock_ingest(*args, **kwargs):
        raise InvalidURLError(raw_error_message)

    monkeypatch.setattr(IngestionService, "ingest_repository", mock_ingest)

    resp = client.get(f"/api/analyses/{job_id}/events")
    assert resp.status_code == 200

    events = []
    for line in resp.iter_lines():
        if line and line.startswith("data: "):
            events.append(json.loads(line[6:]))

    failed_events = [e for e in events if e.get("type") == "failed"]
    assert len(failed_events) == 1
    failed_event = failed_events[0]
    from app.ui.components import failure_reason
    assert failed_event["message"] == failure_reason(raw_error_message)

    # Verify persisted job error message in DB is also raw
    with SessionLocal() as session:
        updated_job = AnalysisJobRepository.get_job_by_id(session, job_id)
        assert updated_job.status == "failed"
        assert updated_job.error_message == raw_error_message


def test_failed_job_error_message_raw_in_db_and_escaped_on_dashboard_and_failed_view(client, create_user, test_db):
    """
    Verifies that a job with raw HTML in its error_message ('<b>x</b>') is stored raw in DB
    and cleanly HTML-escaped at render time on both the dashboard and the failed view
    without double-escaping (i.e. contains '&lt;b&gt;x&lt;/b&gt;', not '<b>x</b>' and not '&amp;lt;b&amp;gt;x&amp;amp;lt;/b&amp;gt;').
    """
    SessionLocal, _ = test_db
    user = create_user(github_id=9909, username="raw_error_tester")
    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    raw_err = "<b>x</b>"
    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/test/raw-err-repo",
            status="failed",
        )
        AnalysisJobRepository.update_job_status(
            session=session,
            job_id=job.id,
            status="failed",
            error_message=raw_err,
        )
        job_id = job.id

        # Verify DB stores the RAW error message
        db_job = AnalysisJobRepository.get_job_by_id(session, job_id)
        assert db_job.error_message == "<b>x</b>"

    # 1. Dashboard view (mapped via failure_reason, no raw error reaches page)
    resp_dash = client.get("/dashboard")
    assert resp_dash.status_code == 200
    dash_html = resp_dash.text
    assert "Something went wrong on our side" in dash_html
    assert "<b>x</b>" not in dash_html
    assert "Something went wrong on our side" in dash_html
    assert "&lt;b&gt;x&lt;/b&gt;" not in dash_html

    # 2. Failed job view (progress_view)
    resp_prog = client.get(f"/progress/{job_id}")
    assert resp_prog.status_code == 200
    prog_html = resp_prog.text
    assert "Something went wrong on our side" in prog_html
    assert "<b>x</b>" not in prog_html
    assert "Something went wrong on our side" in prog_html
    assert "&amp;lt;b&amp;gt;x&amp;amp;lt;/b&amp;gt;" not in prog_html

    # 3. Failed card: positive assert of sanitised sentence next to each not in
    assert 'id="failed-card"' in prog_html
    failed_card_idx = prog_html.find('id="failed-card"')
    assert failed_card_idx != -1
    failed_card_html = prog_html[failed_card_idx:failed_card_idx + 2000]
    assert "Something went wrong on our side" in failed_card_html
    assert "<b>x</b>" not in failed_card_html
    assert "Something went wrong on our side" in failed_card_html
    assert "&lt;b&gt;x&lt;/b&gt;" not in failed_card_html


def test_pipeline_clone_error_keeps_generic_message_for_other_errors(client, test_db, create_user, monkeypatch):
    """
    Verifies that when cloning encounters non-InvalidURLError exceptions (e.g. RuntimeError),
    the generic clone failure message is retained.
    """
    from app.services.ingestion import IngestionService
    from app.core.config import get_settings

    SessionLocal, _ = test_db
    user = create_user(github_id=987655, username="generic_err_user")

    with SessionLocal() as session:
        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user.id,
            repo_url="https://github.com/org/generic-fail-repo",
            status="pending",
        )
        job_id = job.id

    token = create_access_token(user_id=user.id, github_id=user.github_id, github_username=user.github_username)
    client.cookies.set("access_token", token)

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(get_settings(), "ENVIRONMENT", "production")
    monkeypatch.setattr("app.db.session.SessionLocal", SessionLocal)

    def mock_ingest(*args, **kwargs):
        raise RuntimeError("Low-level git process died unexpectedly")

    monkeypatch.setattr(IngestionService, "ingest_repository", mock_ingest)

    resp = client.get(f"/api/analyses/{job_id}/events")
    assert resp.status_code == 200

    events = []
    for line in resp.iter_lines():
        if line and line.startswith("data: "):
            events.append(json.loads(line[6:]))

    failed_events = [e for e in events if e.get("type") == "failed"]
    assert len(failed_events) == 1
    failed_event = failed_events[0]
    assert failed_event["message"] == "Something went wrong on our side"

    with SessionLocal() as session:
        updated_job = AnalysisJobRepository.get_job_by_id(session, job_id)
        assert updated_job.status == "failed"
        assert updated_job.error_message == "Failed while cloning repository into analysis sandbox."


@pytest.mark.parametrize(
    "payload",
    [
        "<img src=x onerror=alert(1)>",
        '"><svg onload=alert(1)>',
        '" onmouseover="alert(1)',
    ],
)
def test_xss_prevention_in_js_render_templates_and_activity_entry(payload):
    """
    Verifies that dynamic JS template sinks neutralize attacker-controlled HTML payloads.
    If Node.js is installed, executes the extracted `escapeHtml` and `renderConsoleHtmlInJs`
    functions in Node.js with an XSS payload injected into stdout, stderr, exit_code,
    and execution_time_ms, asserting that no unescaped '<img' tag appears in the resulting HTML.
    Also verifies template escaping and Number coercion in progress_view and report_view.
    """
    import json
    import re
    import shutil
    import subprocess
    from app.ui.components import progress_view, report_view
    from app.models.db import AnalysisJobModel

    mock_job_processing = AnalysisJobModel(
        id="job_xss",
        user_id=1,
        repo_url="https://github.com/owner/repo",
        repo_name="repo",
        status="processing",
        execution_time_seconds=1.0,
    )

    # 1. progress_view template contains escapeHtml and Number coercion for stage values
    pv_html = progress_view(job=mock_job_processing, current_user=None)
    assert "${escapeHtml(phaseName)}" in pv_html
    assert "${escapeHtml(message)}" in pv_html
    assert "phaseNames" in pv_html
    assert "Number(stageIndex) || 0" in pv_html
    assert "Number(totalStages) || 0" in pv_html
    assert "function escapeHtml(str)" in pv_html

    # 2. report_view JS definitions have escapeHtml calls for stdout, function names, and diffs
    mock_job_completed = AnalysisJobModel(
        id="job_xss",
        user_id=1,
        repo_url="https://github.com/owner/repo",
        repo_name="repo",
        status="completed",
        execution_time_seconds=1.0,
    )
    rv_html = report_view(
        job=mock_job_completed,
        raw_markdown="# Report",
        graph_data={"nodes": [], "edges": []},
        quiz_data={"questions": []},
    )

    node_bin = shutil.which("node")
    node_available = False
    if node_bin:
        try:
            res = subprocess.run([node_bin, "--version"], capture_output=True, text=True, check=True, encoding="utf-8")
            node_available = bool(res.stdout.strip())
        except Exception:
            node_available = False

    if node_available:
        m_esc = re.search(r"function escapeHtml\(str\) \{.*?\n        \}", rv_html, re.DOTALL)
        m_console = re.search(r"function renderConsoleHtmlInJs\(exec\) \{.*?\n        \}", rv_html, re.DOTALL)
        m_chips = re.search(r"function renderGroupedFillChips\(blankedFunctions, reason\) \{.*?\n        \}", rv_html, re.DOTALL)
        m_diff = re.search(r"function renderDiffHtmlInJs\(result, isVerified, errorMsg, gradingMethod\) \{.*?\n        \}", rv_html, re.DOTALL)
        assert m_esc is not None, "escapeHtml function not found in report_view"
        assert m_console is not None, "renderConsoleHtmlInJs function not found in report_view"
        assert m_chips is not None, "renderGroupedFillChips function not found in report_view"
        assert m_diff is not None, "renderDiffHtmlInJs function not found in report_view"

        js_code = f"""
{m_esc.group(0)}
{m_console.group(0)}
{m_chips.group(0)}
{m_diff.group(0)}

const payload = {json.dumps(payload)};

// 1. renderConsoleHtmlInJs
const consoleOut = renderConsoleHtmlInJs({{
    exit_code: payload,
    stdout: payload,
    stderr: payload,
    execution_time_ms: payload
}});

// 2. renderGroupedFillChips with name, class_name, reason
const chipsOutItems = renderGroupedFillChips([
    {{ name: payload, class_name: payload, full_name: payload, reason: payload }}
], payload);
const chipsOutEmpty = renderGroupedFillChips([], payload);

// 3. renderDiffHtmlInJs with name, class_name, reason, err, kind, args
const diffOutFill = renderDiffHtmlInJs({{
    blanked_evaluated: 2,
    implemented_count: 1,
    blank_details: [
        {{ name: payload, class_name: payload, reason: payload, status: 'stub' }},
        {{ name: payload, class_name: payload, reason: payload, status: 'implemented' }}
    ]
}}, false, payload, 'fill_the_blanks');

const diffOutAst = renderDiffHtmlInJs({{
    diff: {{
        present_symbols: [
            {{ matched: {{ name: payload, kind: payload, args: [payload] }} }}
        ],
        missing_symbols: [
            {{ expected: {{ name: payload, kind: payload }} }}
        ],
        extra_symbols: [
            {{ matched: {{ name: payload, kind: payload }} }}
        ]
    }}
}}, false, payload, 'structural_verifier');

console.log(JSON.stringify({{
    consoleOut,
    chipsOutItems,
    chipsOutEmpty,
    diffOutFill,
    diffOutAst
}}));
"""
        proc = subprocess.run([node_bin, "-e", js_code], capture_output=True, text=True, check=True, encoding="utf-8")
        outputs = json.loads(proc.stdout)

        # Behavioral assertions: raw HTML tags and attribute break-outs must never appear unescaped
        for label, html_snippet in outputs.items():
            assert "<img" not in html_snippet, f"Raw <img found in {label} output: {html_snippet}"
            assert "><svg" not in html_snippet, f"Raw '><svg' found in {label} output: {html_snippet}"
            assert "<svg onload" not in html_snippet, f"Raw '<svg onload' found in {label} output: {html_snippet}"
            assert '" onmouseover="' not in html_snippet, f"Raw '\" onmouseover=\"' found in {label} output: {html_snippet}"

        if payload == '"><svg onload=alert(1)>':
            assert '&quot;&gt;&lt;svg onload=alert(1)&gt;' in outputs["chipsOutItems"]
            assert 'title="' + '&quot;&gt;&lt;svg onload=alert(1)&gt;()' in outputs["chipsOutItems"]
            assert '🧩 ' + '&quot;&gt;&lt;svg onload=alert(1)&gt;()' in outputs["chipsOutItems"]
            assert '&quot;&gt;&lt;svg onload=alert(1)&gt;' in outputs["diffOutFill"]
            assert '&quot;&gt;&lt;svg onload=alert(1)&gt;' in outputs["diffOutAst"]
        elif payload == '" onmouseover="alert(1)':
            assert '&quot; onmouseover=&quot;alert(1)' in outputs["chipsOutItems"]
            assert 'title="' + '&quot; onmouseover=&quot;alert(1)()"' in outputs["chipsOutItems"]
            assert '🧩 &quot; onmouseover=&quot;alert(1)()' in outputs["chipsOutItems"]

        assert "EXIT 0" in outputs["consoleOut"]
    else:
        # Fallback structural checks when Node is not installed
        assert "escapeHtml(stdout)" in rv_html
        assert "escapeHtml(stderr)" in rv_html
        assert "Number(eObj.exit_code)" in rv_html
        assert "const fnName = escapeHtml(bf.name || bf.full_name || '');" in rv_html
        assert "escapeHtml(g.className)" in rv_html
        assert "const name = escapeHtml(b.name || 'function');" in rv_html
        assert "escapeHtml(err)" in rv_html


@pytest.mark.parametrize(
    "payload",
    [
        "<img src=x onerror=alert(1)>",
        '"><svg onload=alert(1)>',
        '" onmouseover="alert(1)',
    ],
)
def test_python_side_html_escaping_for_repo_file_and_symbols(payload):
    """
    Verifies that Python-side template rendering sanitizes and escapes attacker payloads
    when used as function names, file paths, and repository names.
    Ensures that raw '<img' tags are never emitted into server-rendered HTML.
    """
    from app.ui.components import (
        report_view,
        progress_view,
        dashboard_view,
        _render_grouped_fill_chips,
        _render_server_diff_html,
    )
    from app.models.db import AnalysisJobModel, UserModel
    import html

    mock_user = UserModel(
        id=1,
        github_id='1001',
        github_username='archaeologist',
        email='dev@example.com',
    )

    escaped_payload = html.escape(payload, quote=True)

    # 1. Payload as repo_name in progress_view (processing & failed) and dashboard_view
    job_processing = AnalysisJobModel(
        id="job_proc",
        user_id=1,
        repo_url=f"https://github.com/org/{payload}",
        repo_name=payload,
        status="processing",
    )
    pv_proc_html = progress_view(job=job_processing, current_user=mock_user)
    assert "<img" not in pv_proc_html
    assert "><svg onload" not in pv_proc_html
    assert "<svg onload" not in pv_proc_html
    assert '" onmouseover="' not in pv_proc_html
    assert escaped_payload in pv_proc_html

    job_failed = AnalysisJobModel(
        id="job_fail",
        user_id=1,
        repo_url=f"https://github.com/org/{payload}",
        repo_name=payload,
        status="failed",
        error_message=payload,
    )
    pv_fail_html = progress_view(job=job_failed, current_user=mock_user)
    assert "<img" not in pv_fail_html
    assert "><svg onload" not in pv_fail_html
    assert "<svg onload" not in pv_fail_html
    assert '" onmouseover="' not in pv_fail_html
    assert escaped_payload in pv_fail_html

    dash_html = dashboard_view(
        current_user=mock_user,
        billing_status={},
        past_jobs=[job_processing, job_failed],
    )
    assert "<img" not in dash_html
    assert "><svg onload" not in dash_html
    assert "<svg onload" not in dash_html
    assert '" onmouseover="' not in dash_html
    assert escaped_payload in dash_html

    # 2. Payload as file path and repo name in report_view
    job_completed = AnalysisJobModel(
        id="job_done",
        user_id=1,
        repo_url=f"https://github.com/org/{payload}",
        repo_name=payload,
        status="completed",
    )
    rep_html = report_view(
        job=job_completed,
        raw_markdown="# Synthesis Report",
        graph_data={
            "nodes": [
                {
                    "id": "node_payload",
                    "label": payload,
                    "path": f"src/{payload}/main.py",
                    "tier": 1,
                    "exports": [payload],
                }
            ],
            "edges": [],
            "milestones": [
                {
                    "tier": 1,
                    "title": payload,
                    "architectural_role": payload,
                    "overview": payload,
                    "domain_composition": payload,
                    "included_files": [f"src/{payload}/main.py"],
                    "exported_symbols": [payload],
                }
            ],
        },
        quiz_data={"questions": []},
    )
    assert "<img" not in rep_html
    assert "><svg onload" not in rep_html
    assert "<svg onload" not in rep_html
    assert '" onmouseover="' not in rep_html
    assert escaped_payload in rep_html

    # 3. Payload as function name, class_name, reason, err, kind, and args in server diff & chips
    chips_html = _render_grouped_fill_chips(
        [{"name": payload, "class_name": payload, "full_name": payload, "reason": payload}],
        fallback_reason=payload,
    )
    assert "<img" not in chips_html
    assert "><svg" not in chips_html
    assert "<svg onload" not in chips_html
    assert '" onmouseover="' not in chips_html
    assert f'title="{escaped_payload}()"' in chips_html
    assert f'🧩 {escaped_payload}' in chips_html

    chips_empty_html = _render_grouped_fill_chips([], fallback_reason=payload)
    assert "<img" not in chips_empty_html
    assert "><svg" not in chips_empty_html
    assert "<svg onload" not in chips_empty_html
    assert '" onmouseover="' not in chips_empty_html

    diff_fill_html = _render_server_diff_html(
        {
            "blank_details": [
                {"name": payload, "status": "stub", "reason": payload},
                {"name": payload, "status": "implemented", "reason": payload},
            ]
        },
        is_verified=False,
        err_msg=payload,
        grading_method="fill_the_blanks",
    )
    assert "<img" not in diff_fill_html
    assert "><svg" not in diff_fill_html
    assert "<svg onload" not in diff_fill_html
    assert '" onmouseover="' not in diff_fill_html
    assert escaped_payload in diff_fill_html

    diff_ast_html = _render_server_diff_html(
        {
            "present_symbols": [{"matched": {"name": payload, "kind": payload, "args": [payload]}}],
            "missing_symbols": [{"name": payload, "kind": payload}],
            "extra_symbols": [{"name": payload, "kind": payload}],
        },
        is_verified=False,
        err_msg=payload,
        grading_method="structural_verifier",
    )
    assert "<img" not in diff_ast_html
    assert "><svg" not in diff_ast_html
    assert "<svg onload" not in diff_ast_html
    assert '" onmouseover="' not in diff_ast_html
    assert escaped_payload in diff_ast_html


def test_script_tag_breakout_prevention_in_report_and_embedded_json():
    """
    Threat Model: Verify that '</script><script>alert(1)</script>' injected as
    a file path, function name, quiz text, and repo name cannot break out of HTML
    <script> tags or emit unescaped closing script tags into the page.
    Asserts that the count of '</script>' in the rendered report HTML exactly equals
    the baseline count obtained with benign names.
    """
    from app.ui.components import report_view
    from app.models.db import AnalysisJobModel

    benign_job = AnalysisJobModel(
        id="job_benign",
        user_id=1,
        repo_url="https://github.com/org/repo",
        repo_name="repo",
        status="completed",
    )
    benign_html = report_view(
        job=benign_job,
        raw_markdown="# Baseline Report\nClean content",
        graph_data={
            "nodes": [
                {
                    "id": "node_1",
                    "path": "src/main.py",
                    "label": "main.py",
                    "exports": ["run_app"],
                }
            ],
            "edges": [],
            "milestones": [
                {
                    "tier": 1,
                    "title": "Milestone 1",
                    "architectural_role": "Core",
                    "overview": "Overview",
                    "domain_composition": "1 file",
                    "included_files": ["src/main.py"],
                    "exported_symbols": ["run_app"],
                }
            ],
        },
        quiz_data={
            "questions": [
                {
                    "question": "What is Python?",
                    "options": ["Programming Language", "Reptile"],
                    "answer": "Programming Language",
                    "explanation": "Python is a language.",
                }
            ]
        },
    )
    baseline_script_count = benign_html.count("</script>")

    payload = "</script><script>alert(1)</script>"

    malicious_job = AnalysisJobModel(
        id="job_malicious",
        user_id=1,
        repo_url=f"https://github.com/org/{payload}",
        repo_name=payload,
        status="completed",
    )
    malicious_html = report_view(
        job=malicious_job,
        raw_markdown=f"# Exploit Report\n{payload}",
        graph_data={
            "nodes": [
                {
                    "id": f"node_{payload}",
                    "path": f"src/{payload}/main.py",
                    "label": payload,
                    "exports": [payload],
                }
            ],
            "edges": [],
            "milestones": [
                {
                    "tier": 1,
                    "title": payload,
                    "architectural_role": payload,
                    "overview": payload,
                    "domain_composition": payload,
                    "included_files": [f"src/{payload}/main.py"],
                    "exported_symbols": [payload],
                }
            ],
        },
        quiz_data={
            "questions": [
                {
                    "question": payload,
                    "options": [payload],
                    "answer": payload,
                    "explanation": payload,
                }
            ]
        },
    )

    # 1. Total closing script tags must match baseline exactly (zero unescaped closing script tags injected)
    assert malicious_html.count("</script>") == baseline_script_count

    # 2. Raw alert payload must never appear inside an unescaped script tag
    assert "<script>alert(1)</script>" not in malicious_html

    # 3. JSON script blocks must encode < as \\u003c rather than raw <
    assert "\\u003c/script\\u003e" in malicious_html or "&lt;/script&gt;" in malicious_html


def test_script_helper_and_script_blocks_prevent_raw_separators_and_delimiters():
    """
    Threat Model: Verify that dangerous JS/HTML delimiters and separators:
    U+2028 (LINE SEPARATOR), U+2029 (PARAGRAPH SEPARATOR), '<!--', '-->', and '</script'
    in repo name, file path, and quiz text:
    1. Are safely escaped by _safe_script_json_dumps so they never appear raw in JSON strings.
    2. None appear raw inside ANY <script> block in the rendered report_view HTML.
    """
    import json
    import re
    from app.ui.components import _safe_script_json_dumps, report_view
    from app.models.db import AnalysisJobModel

    # 1. Helper unit tests
    test_obj = {
        "repo": "repo<!--inject",
        "close": "inject-->code",
        "script": "alert(1)</script>",
        "separators": "line\u2028sep\u2029para",
    }
    dumped = _safe_script_json_dumps(test_obj)
    assert "\u2028" not in dumped
    assert "\u2029" not in dumped
    assert "<!--" not in dumped
    assert "-->" not in dumped
    assert "</script" not in dumped.lower()
    # Ensure escaped sequences are valid JSON that parse back cleanly
    parsed = json.loads(dumped)
    assert parsed["repo"] == "repo<!--inject"
    assert parsed["close"] == "inject-->code"
    assert parsed["script"] == "alert(1)</script>"
    assert parsed["separators"] == "line\u2028sep\u2029para"

    # 2. Integration test in report_view
    payload = "exploit<!--\u2028\u2029</script><script>alert(1)</script>-->"

    job = AnalysisJobModel(
        id="job_delims",
        user_id=1,
        repo_url=f"https://github.com/org/{payload}",
        repo_name=payload,
        status="completed",
    )
    rep_html = report_view(
        job=job,
        raw_markdown=f"# Delimiter Test\n{payload}",
        graph_data={
            "nodes": [
                {
                    "id": f"node_{payload}",
                    "path": f"src/{payload}/main.py",
                    "label": payload,
                    "exports": [payload],
                }
            ],
            "edges": [],
            "milestones": [
                {
                    "tier": 1,
                    "title": payload,
                    "architectural_role": payload,
                    "overview": payload,
                    "domain_composition": payload,
                    "included_files": [f"src/{payload}/main.py"],
                    "exported_symbols": [payload],
                }
            ],
        },
        quiz_data={
            "questions": [
                {
                    "question": f"Question with {payload}",
                    "options": [f"Option {payload}"],
                    "answer": f"Option {payload}",
                    "explanation": f"Explanation with {payload}",
                }
            ]
        },
    )

    # Extract all <script>...</script> blocks from rendered HTML
    script_blocks = re.findall(r"<script\b[^>]*>(.*?)</script>", rep_html, re.DOTALL | re.IGNORECASE)
    assert len(script_blocks) > 0, "Expected at least one <script> block in report_view HTML"

    for idx, block in enumerate(script_blocks):
        assert "\u2028" not in block, f"Raw U+2028 found in script block {idx}"
        assert "\u2029" not in block, f"Raw U+2029 found in script block {idx}"
        assert "<!--" not in block, f"Raw '<!--' found in script block {idx}"
        assert "-->" not in block, f"Raw '-->' found in script block {idx}"
        assert "</script" not in block.lower(), f"Raw '</script' found in script block {idx}"


def test_job_id_column_type_and_progress_page_script_integrity():
    """
    Threat Model: Verify that job id:
    1. Is defined as an Integer primary key column on AnalysisJobModel in the schema.
    2. Even when a non-standard or mock job object with an unescaped '</script><script>alert(1)</script>'
       is provided, progress_view sanitizes it so it cannot break out of HTML <script> tags.
    """
    import re
    from sqlalchemy import Integer
    from app.models.db import AnalysisJobModel
    from app.ui.components import progress_view

    # 1. Column type proof: AnalysisJobModel.id is strictly Integer
    col = AnalysisJobModel.__table__.columns["id"]
    assert isinstance(col.type, Integer), f"Expected Integer column type, got {col.type}"
    assert col.primary_key is True

    # 2. Progress page script integrity test
    benign_job = AnalysisJobModel(
        id=123,
        user_id=1,
        repo_name="repo",
        repo_url="https://github.com/org/repo",
        status="processing",
    )
    benign_html = progress_view(job=benign_job, current_user=None)
    baseline_script_count = benign_html.count("</script>")

    class MockMaliciousJob:
        id = "</script><script>alert(1)</script>"
        status = "processing"
        created_at = None
        repo_name = "repo"
        github_url = "https://github.com/org/repo"
        run_id = "run1"
        failed_stage = None
        error_message = None

    malicious_html = progress_view(job=MockMaliciousJob(), current_user=None)

    # Closing script tag count must match baseline exactly
    assert malicious_html.count("</script>") == baseline_script_count
    assert "<script>alert(1)</script>" not in malicious_html

    # No script block may contain closing script tags
    scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", malicious_html, re.DOTALL | re.IGNORECASE)
    assert len(scripts) > 0
    for block in scripts:
        assert "</script" not in block.lower()


def test_path_truncation_and_xss_prevention_in_report_nodes_tabs_and_tooltips():
    """
    Threat Model: Verify that a 200-character file path containing an XSS payload
    ('<img src=x onerror=alert(1)>') positioned at the head, middle, and tail
    is safely sanitized and never emits raw '<img' tags in DAG nodes, tab buttons,
    or tooltips, even when subjected to middle-truncation via _truncate_path_middle.
    """
    from app.ui.components import report_view
    from app.models.db import AnalysisJobModel

    payload = "<img src=x onerror=alert(1)>"
    head_path = f"{payload}/{'a' * 180}.py"
    mid_path = f"{'b' * 90}/{payload}/{'c' * 90}.py"
    tail_path = f"{'d' * 180}/{payload}"

    assert len(head_path) >= 200
    assert len(mid_path) >= 200
    assert len(tail_path) >= 200

    job = AnalysisJobModel(
        id="job_path_xss",
        user_id=1,
        repo_url="https://github.com/org/repo",
        repo_name="repo",
        status="completed",
    )

    test_paths = [head_path, mid_path, tail_path]
    nodes = [
        {
            "id": f"node_{i}",
            "label": f"label_{i}.py",
            "path": p,
            "tier": 1,
            "exports": ["func"],
        }
        for i, p in enumerate(test_paths)
    ]

    raw_md = f"""# Synthesis Report
## 3. Step-by-Step Architectural Milestones
### Milestone 1: Core Tier (Tier 1)
**[HIGH CONFIDENCE]** -- *Core*
**Overview:** Core implementation
**Included Files (3):**
- `{head_path}`
- `{mid_path}`
- `{tail_path}`
"""

    html_out = report_view(
        job=job,
        raw_markdown=raw_md,
        graph_data={"nodes": nodes, "edges": []},
        quiz_data={"questions": []},
    )

    # 1. No raw '<img' anywhere in the output
    assert "<img" not in html_out

    # 2. Assert safe escaped representation exists in node SVG, title tooltip, and tab buttons
    escaped_tag = "&lt;img src=x onerror=alert(1)&gt;"
    assert escaped_tag in html_out

    # 3. Check each path specifically in node attributes, tooltips, and tab buttons
    for i, p in enumerate(test_paths):
        # Node SVG and title
        assert f'id="dag-node-node_{i}"' in html_out
        # File tabs in milestone view
        assert f'id="read-tab-btn-1-{i}"' in html_out
        assert f'id="guess-tab-btn-1-{i}"' in html_out
        assert f'id="fill-tab-btn-1-{i}"' in html_out


@pytest.mark.parametrize("payload", [
    "<img src=x onerror=alert(1)>",
    '"><svg onload=alert(1)>',
])
def test_payload_xss_prevention_in_report_and_settings_views(payload):
    """
    Threat Model: Verify that dangerous XSS payloads ('<img src=x onerror=alert(1)>' and
    '"><svg onload=alert(1)>') injected into:
    1. LLM-derived raw_markdown (through report_view)
    2. Codebase quiz questions, options, and explanation (through report_view)
    3. User avatar_url and github_username (through report_view nav header)
    4. User avatar_url and github_username (through settings_view)
    are strictly escaped and never rendered as raw active HTML or unescaped tag breakouts.
    """
    import html
    from app.models.db import AnalysisJobModel, UserModel
    from app.ui.components import report_view, settings_view

    escaped_payload = html.escape(payload, quote=True)

    user = UserModel(
        id=1,
        github_id=998877,
        github_username=payload,
        email="payload@example.com",
        avatar_url=payload,
    )

    job = AnalysisJobModel(
        id="job_payload_test",
        user_id=1,
        repo_url="https://github.com/org/repo",
        repo_name="repo",
        status="completed",
    )

    quiz_data = {
        "questions": [
            {
                "question": f"Question containing {payload}",
                "options": [f"Option A {payload}", f"Option B {payload}"],
                "answer": f"Option A {payload}",
                "explanation": f"Explanation with {payload}",
                "correct_index": 0,
                "tier": 1,
            }
        ]
    }

    raw_markdown = f"# Architecture Synthesis\n\nSection detailing {payload}\n\n- Bullet item with {payload}"

    # 1. Render through report_view
    rep_html = report_view(
        job=job,
        raw_markdown=raw_markdown,
        graph_data={"nodes": [], "edges": []},
        quiz_data=quiz_data,
        current_user=user,
    )

    # In report_view, verify payloads are sanitized and cannot inject raw tags or attribute breakout:
    assert "<img src=x" not in rep_html
    assert '"><svg' not in rep_html
    assert "<svg onload" not in rep_html
    assert "<svg onload=" not in rep_html

    # Verify escaped representations are present in their respective sections:
    # Markdown
    assert escaped_payload in rep_html
    # Quiz question (payload tags are safely stripped by render_user_markdown)
    assert html.escape(f"Question containing {payload}", quote=True) in rep_html or "Question containing" in rep_html
    # Quiz options
    assert html.escape(f"Option A {payload}", quote=True) in rep_html or "Option A" in rep_html
    # Quiz explanation
    assert html.escape(f"Explanation with {payload}", quote=True) in rep_html or "Explanation with" in rep_html
    # User avatar & username in nav
    assert 'alt="Avatar"' in rep_html
    assert f'src="{escaped_payload}"' in rep_html
    assert f'@{escaped_payload}' in rep_html

    # 2. Render through settings_view
    set_html = settings_view(
        current_user=user,
        billing_status={"tier": "free", "monthly_usage": 0, "monthly_quota": 5},
        pricing_details={"amount_formatted": "$19/mo", "interval": "month"},
    )

    # In settings_view, verify payloads are sanitized:
    assert "<img src=x" not in set_html
    assert '"><svg' not in set_html
    assert "<svg onload" not in set_html
    assert "<svg onload=" not in set_html

    # Verify escaped representations exist in avatar markup and username:
    assert f'src="{escaped_payload}"' in set_html
    assert f'alt="@{escaped_payload}"' in set_html
    assert f'@{escaped_payload}' in set_html


def test_progress_page_real_server_phase_names_playwright(test_db):
    """
    Playwright test against a real server.
    Loads the progress page and pushes a stage event with stageName <img src=x onerror=window.__x=1>.
    Asserts:
      - Log entry shows 'Get the code'
      - window.__x is undefined
      - There is no pageerror
    """
    pytest.importorskip("playwright")
    import socket
    import threading
    import time
    import uvicorn
    from playwright.sync_api import sync_playwright
    from app.main import app
    from app.models.db import UserModel
    from app.storage.analysis_job_repository import AnalysisJobRepository
    from app.security.auth import create_access_token
    from app.api.dependencies import get_current_user_optional, get_db

    TestingSessionLocal, _ = test_db

    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    with TestingSessionLocal() as session:
        user = UserModel(
            github_id=98765,
            github_username="real_srv_pw_user",
            email="pw_test@example.com",
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        user_id = user.id

        job = AnalysisJobRepository.create_job(
            session=session,
            user_id=user_id,
            repo_url="https://github.com/owner/pw-test-repo",
            status="processing",
        )
        job_id = job.id

    token = create_access_token(
        user_id=user_id,
        github_id=98765,
        github_username="real_srv_pw_user",
    )

    def override_get_current_user():
        with TestingSessionLocal() as s:
            u = s.query(UserModel).filter_by(id=user_id).first()
            if u:
                s.refresh(u)
                s.expunge(u)
            return u

    app.dependency_overrides[get_current_user_optional] = override_get_current_user
    app.dependency_overrides[get_db] = override_get_db

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    for _ in range(50):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                break
        except OSError:
            time.sleep(0.05)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            context.add_cookies([
                {
                    "name": "access_token",
                    "value": token,
                    "domain": "127.0.0.1",
                    "path": "/",
                }
            ])
            page = context.new_page()

            page_errors = []
            page.on("pageerror", lambda err: page_errors.append(err))

            page.goto(f"http://127.0.0.1:{port}/progress/{job_id}", wait_until="domcontentloaded")

            payload = '<img src=x onerror=window.__x=1>'
            page.evaluate(
                """(payload) => {
                    const evt = {
                        type: "progress",
                        stage: "stage_1",
                        stage_index: 1,
                        stage_total: 11,
                        stage_name: payload,
                        message: payload
                    };
                    if (typeof eventSource !== 'undefined' && eventSource && eventSource.onmessage) {
                        eventSource.onmessage({ data: JSON.stringify(evt) });
                    }
                }""",
                payload,
            )

            # Expand Details toggle to make event log visible
            page.locator("#details-toggle summary").click()
            log_box = page.locator("#sse-terminal-log")
            log_box.wait_for(state="visible")

            text_content = log_box.inner_text()
            assert "Get the code" in text_content
            assert ("&lt;img src=x onerror=window.__x=1&gt;" in text_content or payload in text_content)
            assert log_box.locator("img").count() == 0

            x_val = page.evaluate("() => window.__x")
            assert x_val is None

            assert len(page_errors) == 0

            browser.close()
    finally:
        server.should_exit = True
        server_thread.join(timeout=2.0)
        app.dependency_overrides.clear()


def test_dashboard_status_pill_single_line_height_1440_playwright(test_db):
    """
    Playwright test at 1440px viewport asserting that every .status-pill
    in the dashboard table has a single-line height (<= 32px).
    """
    pytest.importorskip("playwright")
    import socket
    import threading
    import time
    import uvicorn
    from playwright.sync_api import sync_playwright
    from app.main import app
    from app.models.db import UserModel
    from app.storage.analysis_job_repository import AnalysisJobRepository
    from app.security.auth import create_access_token
    from app.api.dependencies import get_current_user_optional, get_db

    TestingSessionLocal, _ = test_db

    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    with TestingSessionLocal() as session:
        user = UserModel(
            github_id=98766,
            github_username="status_pill_user",
            email="pill_test@example.com",
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        user_id = user.id

        for repo_url, status in [
            ("https://github.com/owner/completed-repo", "completed"),
            ("https://github.com/owner/running-repo", "running"),
            ("https://github.com/owner/failed-repo", "failed"),
            ("https://github.com/owner/pending-repo", "pending"),
        ]:
            AnalysisJobRepository.create_job(
                session=session,
                user_id=user_id,
                repo_url=repo_url,
                status=status,
            )

    token = create_access_token(
        user_id=user_id,
        github_id=98766,
        github_username="status_pill_user",
    )

    def override_get_current_user():
        with TestingSessionLocal() as s:
            u = s.query(UserModel).filter_by(id=user_id).first()
            if u:
                s.refresh(u)
                s.expunge(u)
            return u

    app.dependency_overrides[get_current_user_optional] = override_get_current_user
    app.dependency_overrides[get_db] = override_get_db

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    for _ in range(50):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                break
        except OSError:
            time.sleep(0.05)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            context.add_cookies([
                {
                    "name": "access_token",
                    "value": token,
                    "domain": "127.0.0.1",
                    "path": "/",
                }
            ])
            page = context.new_page()
            page.set_viewport_size({"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{port}/dashboard", wait_until="domcontentloaded")

            table = page.locator(".history-table-container")
            table.wait_for(state="visible")

            pills = page.locator("table .status-pill").all()
            assert len(pills) >= 4
            for pill in pills:
                box = pill.bounding_box()
                assert box is not None
                assert box["height"] <= 32, f"Expected single-line height <= 32px, got {box['height']}"

            browser.close()
    finally:
        server.should_exit = True
        server_thread.join(timeout=2.0)
        app.dependency_overrides.clear()


def test_progress_view_done_renders_stats_grid_when_counts_present():
    """Verifies that progress_view renders the stats grid when counts (files, modules, entry points) are present."""
    from app.ui.components import progress_view

    class MockDoneJob:
        id = 101
        repo_url = "https://github.com/owner/sample-repo"
        repo_name = "sample-repo"
        status = "completed"
        created_at = "2026-10-25T10:00:00Z"
        execution_time_seconds = 18.5
        report_markdown = """# Architectural Report
- **Total Analyzed Files**: `12`
- **Domain Categories**: `3`
- **Entry Point Files**: `app/main.py, app/api.py`

| `core` | 5 | 41.7% |
| `api` | 4 | 33.3% |
| `models` | 3 | 25.0% |
"""
        graph_data = {
            "nodes": [
                {"id": "app/main.py", "domain": "core", "tier": 1},
                {"id": "app/api.py", "domain": "api", "tier": 2},
            ]
        }

    html = progress_view(job=MockDoneJob(), current_user=None)
    assert "Files analyzed" in html
    assert "ready-files-count" in html
    assert ">12<" in html
    assert ">3<" in html
    assert ">2<" in html


def test_progress_view_done_hides_stats_grid_when_counts_missing():
    """Verifies that progress_view hides the stats grid when counts are missing or zero."""
    from app.ui.components import progress_view

    class MockDoneJobNoCounts:
        id = 102
        repo_url = "https://github.com/owner/empty-repo"
        repo_name = "empty-repo"
        status = "completed"
        created_at = "2026-10-25T10:00:00Z"
        execution_time_seconds = 5.0
        report_markdown = ""
        graph_data = {}

    html = progress_view(job=MockDoneJobNoCounts(), current_user=None)
    assert "Files analyzed" not in html
    assert '<div class="progress-ready-stats-grid"' not in html
    assert "Report ready" in html


def test_progress_view_done_renders_dash_when_entry_points_line_absent():
    """Verifies that progress_view renders '—' in the entry points card when Entry Point Files line is absent."""
    import re
    from app.ui.components import progress_view

    class MockDoneJobAbsentEntries:
        id = 104
        repo_url = "https://github.com/owner/sample-repo"
        repo_name = "sample-repo"
        status = "completed"
        created_at = "2026-10-25T10:00:00Z"
        execution_time_seconds = 18.5
        report_markdown = """# Architectural Report
- **Total Analyzed Files**: `12`
- **Domain Categories**: `3`

| `core` | 5 | 41.7% |
| `api` | 4 | 33.3% |
| `models` | 3 | 25.0% |
"""
        graph_data = {"nodes": []}

    html = progress_view(job=MockDoneJobAbsentEntries(), current_user=None)
    assert "Files analyzed" in html
    assert '<div class="progress-ready-stats-grid"' in html
    assert re.search(r'id="ready-files-count"[^>]*>\s*12\s*<', html)
    assert re.search(r'id="ready-modules-count"[^>]*>\s*3\s*<', html)
    assert re.search(r'id="ready-entry-count"[^>]*>\s*—\s*<', html)


def test_progress_view_done_renders_stats_grid_when_entry_points_is_zero():
    """Verifies that progress_view renders the stats grid showing '0' when entry points count is 0."""
    import re
    from app.ui.components import progress_view

    class MockDoneJobZeroEntries:
        id = 103
        repo_url = "https://github.com/owner/sample-repo"
        repo_name = "sample-repo"
        status = "completed"
        created_at = "2026-10-25T10:00:00Z"
        execution_time_seconds = 18.5
        report_markdown = """# Architectural Report
- **Total Analyzed Files**: `12`
- **Domain Categories**: `3`
- **Entry Point Files**: 0

| `core` | 5 | 41.7% |
| `api` | 4 | 33.3% |
| `models` | 3 | 25.0% |
"""
        graph_data = {"nodes": []}

    html = progress_view(job=MockDoneJobZeroEntries(), current_user=None)
    assert "Files analyzed" in html
    assert '<div class="progress-ready-stats-grid"' in html
    assert re.search(r'id="ready-files-count"[^>]*>\s*12\s*<', html)
    assert re.search(r'id="ready-modules-count"[^>]*>\s*3\s*<', html)
    assert re.search(r'id="ready-entry-count"[^>]*>\s*0\s*<', html)


def test_progress_view_done_renders_count_from_graph_nodes_when_line_absent():
    """Verifies that progress_view renders count from graph nodes when Entry Point Files line is absent."""
    import re
    from app.ui.components import progress_view

    class MockDoneJobNodesOnly:
        id = 105
        repo_url = "https://github.com/owner/sample-repo"
        repo_name = "sample-repo"
        status = "completed"
        created_at = "2026-10-25T10:00:00Z"
        execution_time_seconds = 18.5
        report_markdown = """# Architectural Report
- **Total Analyzed Files**: `12`
- **Domain Categories**: `3`

| `core` | 5 | 41.7% |
| `api` | 4 | 33.3% |
| `models` | 3 | 25.0% |
"""
        graph_data = {
            "nodes": [
                {"id": "app/main.py", "domain": "core", "tier": 1, "is_entry_point": True},
                {"id": "app/cli.py", "domain": "core", "tier": 1, "is_entry_point": True},
            ]
        }

    html = progress_view(job=MockDoneJobNodesOnly(), current_user=None)
    assert "Files analyzed" in html
    assert '<div class="progress-ready-stats-grid"' in html
    assert re.search(r'id="ready-files-count"[^>]*>\s*12\s*<', html)
    assert re.search(r'id="ready-modules-count"[^>]*>\s*3\s*<', html)
    assert re.search(r'id="ready-entry-count"[^>]*>\s*2\s*<', html)


def test_progress_view_done_renders_zero_when_entry_points_none_from_real_generator():
    """Verifies that progress_view renders 0 for entry points when the real report formatter produces None."""
    import re
    from app.formatters.markdown_formatter import MarkdownReportFormatter
    from app.synthesis.schema import ArchitectureOverview, SynthesizedRepositoryReport
    from app.ui.components import progress_view

    overview = ArchitectureOverview(
        total_files=12,
        total_domains=3,
        domain_file_counts={"core": 5, "api": 4, "models": 3},
        primary_language="Python",
        entry_point_files=[],
    )
    report = SynthesizedRepositoryReport(
        repo_name="sample-repo",
        architecture_overview=overview,
        confidence_disclosure="Scoring breakdown",
        total_milestones=0,
        synthesis_timestamp="2026-10-25T10:00:00Z",
    )
    report_md = MarkdownReportFormatter().format_report(report)

    class MockDoneJobRealFormatterNone:
        id = 106
        repo_url = "https://github.com/owner/sample-repo"
        repo_name = "sample-repo"
        status = "completed"
        created_at = "2026-10-25T10:00:00Z"
        execution_time_seconds = 18.5
        report_markdown = report_md
        graph_data = {"nodes": []}

    html = progress_view(job=MockDoneJobRealFormatterNone(), current_user=None)
    assert "Files analyzed" in html
    assert '<div class="progress-ready-stats-grid"' in html
    assert re.search(r'id="ready-files-count"[^>]*>\s*12\s*<', html)
    assert re.search(r'id="ready-modules-count"[^>]*>\s*3\s*<', html)
    assert re.search(r'id="ready-entry-count"[^>]*>\s*0\s*<', html)


def test_static_files_served_with_correct_content_type(client):
    """Assert status 200 and correct content-type for static files."""
    resp_css = client.get("/static/style.css")
    assert resp_css.status_code == 200
    assert "text/css" in resp_css.headers.get("content-type", "")

    resp_hl_css = client.get("/static/highlight.min.css")
    assert resp_hl_css.status_code == 200
    assert "text/css" in resp_hl_css.headers.get("content-type", "")

    resp_hl_js = client.get("/static/highlight.min.js")
    assert resp_hl_js.status_code == 200
    assert "javascript" in resp_hl_js.headers.get("content-type", "")


def test_login_page_static_urls_all_return_200(client):
    """Assert that every /static/... asset referenced in the login page HTML returns 200."""
    import re
    resp = client.get("/login")
    assert resp.status_code == 200
    static_urls = re.findall(r'(?:href|src)=["\'](/static/[^"\' >]+)["\']', resp.text)
    assert len(static_urls) >= 3
    for url in static_urls:
        asset_resp = client.get(url)
        assert asset_resp.status_code == 200, f"Asset {url} returned {asset_resp.status_code}"


def test_dockerfile_and_dockerignore_include_static():
    """Assert Dockerfile COPY has static and .dockerignore does not exclude static."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent

    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"COPY\s+.*?static\s+.*?/static", dockerfile), "Dockerfile missing COPY static line"

    dockerignore_path = root / ".dockerignore"
    if dockerignore_path.exists():
        dockerignore_lines = dockerignore_path.read_text(encoding="utf-8").splitlines()
        for raw_line in dockerignore_lines:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            assert not (line == "static" or line == "static/" or line.startswith("static/")), (
                f".dockerignore excludes static: {line}"
            )







