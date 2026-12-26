"""HTML Component builder for Backtrace Frontend UI.

Provides semantic, beautifully styled, server-rendered HTML components
with dark mode styling, glassmorphism, responsive cards, and clean typography.
"""

from __future__ import annotations

import html
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from app.formatters.graph_formatter import DOMAIN_COLOR_DEFS, DOMAIN_HEX_COLORS
from app.models.db import UserModel
from app.services.grading_engine import GradingEngine
from app.services.hint_engine import HintEngine
from app.services.piston_health import piston_health_monitor
from app.services.scaffold_generator import ScaffoldGenerator
from app.services.structural_verifier import StructuralVerifier
from app.ui.sanitizer import sanitize_text, render_safe_markdown, truncate_text_clean

SANDBOX_DISABLED_BANNER_TEXT = "Code execution is turned off on this free demo. Running user code safely needs an isolated sandbox server, which this host can't provide. Everything else works, and structure checks still run. See the full run-and-grade flow in the video."


def _safe_script_json_dumps(obj: Any) -> str:
    """Serializes obj to a JSON string safe for embedding inside an HTML <script> block,
    escaping '<', '>', '&', and Unicode line/paragraph separators U+2028 and U+2029.
    """
    return (
        json.dumps(obj)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def get_narration_source(
    job: Any = None,
    raw_markdown: Optional[str] = None,
    graph_data: Optional[Dict[str, Any]] = None,
) -> str:
    """Extracts narration source ('llm' or 'template') from job, graph_data, or markdown."""
    if graph_data and isinstance(graph_data, dict):
        src = graph_data.get("narration_source")
        if src in ("llm", "template"):
            return src
    if job:
        if isinstance(job, dict):
            src = job.get("narration_source")
            if src in ("llm", "template"):
                return src
            gd = job.get("graph_data")
            if isinstance(gd, dict) and gd.get("narration_source") in ("llm", "template"):
                return gd.get("narration_source")
        else:
            src = getattr(job, "narration_source", None)
            if src in ("llm", "template"):
                return src
            gd = getattr(job, "graph_data", None)
            if isinstance(gd, dict) and gd.get("narration_source") in ("llm", "template"):
                return gd.get("narration_source")
    md = raw_markdown or (getattr(job, "report_markdown", None) if job else None)
    if md and isinstance(md, str):
        match = re.search(r"<!--\s*narration_source:\s*(llm|template)\s*-->", md)
        if match:
            return match.group(1)
    return "template"


def get_narration_label(source: str) -> str:
    """Returns honest label based on narration source."""
    if source == "llm":
        return "LLM Step-by-Step Narration"
    return "Step-by-step narration (template)"



def nav_shell(
    current_user: Optional[UserModel] = None,
    active_route: str = "",
    billing_status: Optional[Dict[str, Any]] = None,
) -> str:
    """Render the persistent Archival Dossier navigation header shell."""
    if not current_user:
        sign_in_link = "" if active_route == "/login" else '<a href="/login" class="btn btn-sm btn-primary">Sign In</a>'
        return f"""
    <header class="nav-shell">
        <a href="/login" class="brand" id="nav-brand-link">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <circle cx="12" cy="12" r="10"></circle>
                <polyline points="12 6 12 12 16 14"></polyline>
            </svg>
            <span class="brand-title">Backtrace</span>
        </a>
        <div class="nav-right" style="display: flex; align-items: center; gap: 0.75rem;">
            <button id="theme-toggle" class="theme-toggle-btn" onclick="toggleTheme()" type="button" aria-label="Toggle dark/light mode" title="Toggle Light/Dark Theme">
                <span id="theme-toggle-icon">◐</span>
                <span id="theme-toggle-label">Theme</span>
            </button>
            {sign_in_link}
        </div>
    </header>
    """

    safe_username = sanitize_text(current_user.github_username or "User")
    avatar_html = (
        f'<img src="{sanitize_text(current_user.avatar_url)}" alt="Avatar" class="avatar" />'
        if current_user.avatar_url
        else '<div class="avatar-placeholder"></div>'
    )

    tier_tag = ""
    if billing_status:
        is_pro = (
            billing_status.get("tier") == "paid"
            or billing_status.get("is_pro", False)
            or billing_status.get("plan_tier") == "pro"
        )
        if is_pro:
            tier_tag = """
            <div class="tag tag-brass" id="nav-tier-tag" style="display: inline-flex; align-items: center; gap: 0.35rem;">
                <span class="chip-dot brass"></span>
                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; font-weight: 600; color: var(--brass);">PRO</span>
            </div>
            """
        else:
            usage = billing_status.get("monthly_usage", billing_status.get("quota_used", 0))
            limit = billing_status.get("monthly_quota", billing_status.get("quota_limit", 5))
            tier_tag = f"""
            <div class="tag tag-brass" id="nav-tier-tag" style="display: inline-flex; align-items: center; gap: 0.35rem;">
                <span class="chip-dot brass"></span>
                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; font-weight: 600; color: var(--brass);">FREE ({usage}/{limit})</span>
            </div>
            """

    dashboard_active = "active" if active_route == "/dashboard" else ""
    rewards_active = "active" if active_route in ("/rewards", "/points") else ""
    settings_active = "active" if active_route == "/settings" else ""

    return f"""
    <header class="nav-shell">
        <div class="nav-shell-left">
            <a href="/dashboard" class="brand" id="nav-brand-link">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <circle cx="12" cy="12" r="10"></circle>
                    <polyline points="12 6 12 12 16 14"></polyline>
                </svg>
                <span class="brand-title">Backtrace</span>
            </a>
            {tier_tag}
        </div>

        <nav class="nav-links" aria-label="Main navigation">
            <a href="/dashboard" class="nav-link {dashboard_active}" id="nav-link-dashboard" data-path="dashboard" {'aria-current="page"' if dashboard_active else ''}>Dashboard</a>
            <a href="/rewards" class="nav-link {rewards_active}" id="nav-link-rewards" data-path="rewards" {'aria-current="page"' if rewards_active else ''}>Rewards</a>
            <a href="/settings" class="nav-link {settings_active}" id="nav-link-settings" data-path="settings" {'aria-current="page"' if settings_active else ''}>Settings</a>
        </nav>

        <div class="nav-right">
            <button id="theme-toggle" class="theme-toggle-btn" onclick="toggleTheme()" type="button" aria-label="Toggle dark/light mode" title="Toggle Light/Dark Theme">
                <span id="theme-toggle-icon">◐</span>
                <span id="theme-toggle-label">Theme</span>
            </button>
            <div class="user-pill">
                {avatar_html}
                <span class="username">@{safe_username}</span>
                <a href="/auth/logout" class="btn btn-sm btn-ghost nav-logout-link" id="nav-logout-btn" title="Sign out of Backtrace">Log out</a>
            </div>
        </div>
    </header>
    """


def page_shell(
    title: str,
    content: str,
    current_user: Optional[UserModel] = None,
    active_route: str = "",
    billing_status: Optional[Dict[str, Any]] = None,
    extra_head: str = "",
    extra_scripts: str = "",
) -> str:
    """Wrap content in a consistent, modern Archival Dossier application layout."""
    rendered_nav = nav_shell(
        current_user=current_user,
        active_route=active_route,
        billing_status=billing_status,
    )

    if active_route == "/login" or title == "Backtrace - Understand any GitHub repository":
        doc_title = "<title>Backtrace - Understand any GitHub repository</title>"
    else:
        doc_title = f"<title>{sanitize_text(title)} // Backtrace</title>"

    footer_text = "Backtrace &bull; Sign in with GitHub. Read-only." if active_route == "/login" else "Backtrace"

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    {doc_title}
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600;700&family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,500;0,6..72,600;1,6..72,400&display=swap" rel="stylesheet">
    <script>
        (function() {{
            const saved = localStorage.getItem('backtrace-theme');
            if (saved === 'light' || saved === 'dark') {{
                document.documentElement.setAttribute('data-theme', saved);
            }} else {{
                const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
                document.documentElement.setAttribute('data-theme', prefersDark ? 'dark' : 'light');
            }}
        }})();
    </script>
    <style>
        /* ==========================================================================
           Backtrace Design System Tokens (Unified + Legacy Alias Bridge)
           ========================================================================== */
        :root {{
            --font-serif: 'Newsreader', Georgia, serif;
            --font-sans: 'IBM Plex Sans', -apple-system, BlinkMacSystemFont, sans-serif;
            --font-mono: 'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace;

            --text-xs: 0.6875rem;
            --text-sm: 0.75rem;
            --text-md: 0.8125rem;
            --text-base: 0.875rem;
            --text-lg: 1rem;
            --text-xl: 1.25rem;
            --text-2xl: 1.5rem;
            --text-3xl: 2rem;

            --space-1: 0.25rem;
            --space-2: 0.5rem;
            --space-3: 0.75rem;
            --space-4: 1rem;
            --space-5: 1.25rem;
            --space-6: 1.5rem;
            --space-8: 2rem;

            --radius-xs: 2px;
            --radius-sm: 4px;
            --radius-md: 6px;
            --radius-full: 9999px;

            --ease-standard: cubic-bezier(0.2, 0, 0, 1);
            --duration-fast: 120ms;
            --duration-base: 180ms;
            --duration-slow: 300ms;
        }}

        :root, :root[data-theme="dark"] {{
            --bg-canvas: #0d0f12;
            --bg-surface: #13171f;
            --bg-raised: #1a202c;
            --bg-overlay: #232a38;
            --bg-code: #0f131a;
            --bg-code-header: #161b24;

            --border-default: #262f3e;
            --border-subtle: #1c2330;
            --border-strong: #3b475c;

            --text-primary: #f0f4f8;
            --text-secondary: #94a3b8;
            --text-tertiary: #8295ab;
            --text-code: #e2e8f0;

            --accent: #6ee7b7;
            --accent-hover: #86efac;
            --accent-contrast: #0d0f12;
            --accent-soft: rgba(110, 231, 183, 0.12);
            --accent-border: rgba(110, 231, 183, 0.35);

            --info: #2dd4bf;
            --info-soft: rgba(45, 212, 191, 0.12);
            --info-border: rgba(45, 212, 191, 0.35);

            --success: #34d399;
            --success-soft: rgba(52, 211, 153, 0.12);
            --success-border: rgba(52, 211, 153, 0.35);

            --warning: #f59e0b;
            --warning-soft: rgba(245, 158, 11, 0.12);
            --warning-border: rgba(245, 158, 11, 0.35);

            --danger: #f43f5e;
            --danger-soft: rgba(244, 63, 94, 0.12);
            --danger-border: rgba(244, 63, 94, 0.35);

            --scrollbar-thumb: #475569;
            --scrollbar-track: #0f131a;
            --shadow-sm: 0 1px 3px rgba(0, 0, 0, 0.25);
            --shadow-md: 0 4px 16px rgba(0, 0, 0, 0.28);

            /* Legacy alias bridge */
            --ink: var(--bg-canvas);
            --panel: var(--bg-surface);
            --panel-raised: var(--bg-raised);
            --panel-overlay: var(--bg-overlay);
            --hairline: var(--border-default);
            --hairline-soft: var(--border-subtle);
            --brass: var(--accent);
            --brass-hover: var(--accent-hover);
            --brass-soft: var(--accent-soft);
            --brass-border: var(--accent-border);
            --teal: var(--info);
            --teal-dim: #115e59;
            --teal-soft: var(--info-soft);
            --teal-border: var(--info-border);
            --amber: var(--warning);
            --amber-soft: var(--warning-soft);
            --crimson: var(--danger);
            --crimson-soft: var(--danger-soft);

            --focus-ring: rgba(110, 231, 183, 0.45);
            color-scheme: dark;
        }}

        :root[data-theme="light"] {{
            --bg-canvas: #f7f9fc;
            --bg-surface: #ffffff;
            --bg-raised: #eef2f7;
            --bg-overlay: #e2e8f0;
            --bg-code: #f1f5f9;
            --bg-code-header: #e2e8f0;

            --border-default: #cbd5e1;
            --border-subtle: #e2e8f0;
            --border-strong: #94a3b8;

            --text-primary: #0f172a;
            --text-secondary: #475569;
            --text-tertiary: #52637a;
            --text-code: #1e293b;

            --accent: #1b6d4b;
            --accent-hover: #14532d;
            --accent-contrast: #ffffff;
            --accent-soft: rgba(27, 109, 75, 0.10);
            --accent-border: rgba(27, 109, 75, 0.28);

            --info: #0d9488;
            --info-soft: rgba(13, 148, 136, 0.10);
            --info-border: rgba(13, 148, 136, 0.30);

            --success: #047857;
            --success-soft: rgba(4, 120, 87, 0.10);
            --success-border: rgba(4, 120, 87, 0.28);

            --warning: #b45309;
            --warning-soft: rgba(180, 83, 9, 0.10);
            --warning-border: rgba(180, 83, 9, 0.28);

            --danger: #e11d48;
            --danger-soft: rgba(225, 29, 72, 0.10);
            --danger-border: rgba(225, 29, 72, 0.30);

            --scrollbar-thumb: #94a3b8;
            --scrollbar-track: #f1f5f9;
            --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.06);
            --shadow-md: 0 4px 12px rgba(15, 23, 42, 0.08);

            /* Legacy alias bridge */
            --ink: var(--bg-canvas);
            --panel: var(--bg-surface);
            --panel-raised: var(--bg-raised);
            --panel-overlay: var(--bg-overlay);
            --hairline: var(--border-default);
            --hairline-soft: var(--border-subtle);
            --brass: var(--accent);
            --brass-hover: var(--accent-hover);
            --brass-soft: var(--accent-soft);
            --brass-border: var(--accent-border);
            --teal: var(--info);
            --teal-dim: #134e4a;
            --teal-soft: var(--info-soft);
            --teal-border: var(--info-border);
            --amber: var(--warning);
            --amber-soft: var(--warning-soft);
            --crimson: var(--danger);
            --crimson-soft: var(--danger-soft);

            --focus-ring: rgba(27, 109, 75, 0.35);
            color-scheme: light;
        }}

        /* Reset & Base Typography */
        *, *::before, *::after {{
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }}

        /* Themed Scrollbar for Code Viewers & Editors */
        .read-code-pre,
        .CodeMirror,
        .CodeMirror-scroll,
        .CodeMirror-vscrollbar,
        .CodeMirror-hscrollbar,
        pre.read-code-pre,
        pre,
        textarea {{
            scrollbar-width: thin;
            scrollbar-color: #525e75 #13171f;
        }}
        :root[data-theme="light"] .read-code-pre,
        :root[data-theme="light"] .CodeMirror,
        :root[data-theme="light"] .CodeMirror-scroll,
        :root[data-theme="light"] .CodeMirror-vscrollbar,
        :root[data-theme="light"] .CodeMirror-hscrollbar,
        :root[data-theme="light"] pre.read-code-pre,
        :root[data-theme="light"] pre,
        :root[data-theme="light"] textarea {{
            scrollbar-color: var(--scrollbar-thumb) var(--scrollbar-track);
        }}
        .read-code-pre::-webkit-scrollbar,
        .CodeMirror-scroll::-webkit-scrollbar,
        .CodeMirror-vscrollbar::-webkit-scrollbar,
        .CodeMirror-hscrollbar::-webkit-scrollbar,
        pre::-webkit-scrollbar,
        textarea::-webkit-scrollbar {{
            width: 9px;
            height: 9px;
        }}
        .read-code-pre::-webkit-scrollbar-track,
        .CodeMirror-scroll::-webkit-scrollbar-track,
        .CodeMirror-vscrollbar::-webkit-scrollbar-track,
        .CodeMirror-hscrollbar::-webkit-scrollbar-track,
        pre::-webkit-scrollbar-track,
        textarea::-webkit-scrollbar-track {{
            background: var(--scrollbar-track);
            border-radius: 4px;
        }}
        .read-code-pre::-webkit-scrollbar-thumb,
        .CodeMirror-scroll::-webkit-scrollbar-thumb,
        .CodeMirror-vscrollbar::-webkit-scrollbar-thumb,
        .CodeMirror-hscrollbar::-webkit-scrollbar-thumb,
        pre::-webkit-scrollbar-thumb,
        textarea::-webkit-scrollbar-thumb {{
            background: #525e75;
            border: 1px solid #2d3748;
            border-radius: 4px;
        }}
        :root[data-theme="light"] .read-code-pre::-webkit-scrollbar-thumb,
        :root[data-theme="light"] .CodeMirror-scroll::-webkit-scrollbar-thumb,
        :root[data-theme="light"] .CodeMirror-vscrollbar::-webkit-scrollbar-thumb,
        :root[data-theme="light"] .CodeMirror-hscrollbar::-webkit-scrollbar-thumb,
        :root[data-theme="light"] pre::-webkit-scrollbar-thumb,
        :root[data-theme="light"] textarea::-webkit-scrollbar-thumb {{
            background: var(--scrollbar-thumb);
            border: 1px solid var(--border-subtle);
        }}
        .read-code-pre::-webkit-scrollbar-thumb:hover,
        .CodeMirror-scroll::-webkit-scrollbar-thumb:hover,
        .CodeMirror-vscrollbar::-webkit-scrollbar-thumb:hover,
        .CodeMirror-hscrollbar::-webkit-scrollbar-thumb:hover,
        pre::-webkit-scrollbar-thumb:hover,
        textarea::-webkit-scrollbar-thumb:hover {{
            background: var(--accent);
            border-color: var(--accent-border);
        }}

        body {{
            background-color: var(--ink);
            color: var(--text-primary);
            font-family: 'IBM Plex Sans', -apple-system, BlinkMacSystemFont, sans-serif;
            font-size: 0.9375rem;
            line-height: 1.5;
            min-height: 100vh;
            display: flex;
            flex-direction: column;
            transition: background-color 150ms ease, color 150ms ease;
            -webkit-font-smoothing: antialiased;
        }}

        h1, h2, h3, h4, .serif-heading {{
            font-family: 'Newsreader', Georgia, serif;
            font-weight: 500;
            color: var(--text-primary);
            line-height: 1.25;
            letter-spacing: -0.01em;
        }}

        code, pre, .mono, .chip, .tag, .badge {{
            font-family: 'IBM Plex Mono', monospace;
        }}

        a {{
            color: var(--brass);
            text-decoration: none;
            transition: color 120ms ease;
        }}

        a:hover {{
            color: var(--brass-hover);
        }}

        /* Navigation Header Shell */
        .nav-shell {{
            background: var(--panel);
            border-bottom: 1px solid var(--hairline);
            padding: 0.85rem 1.75rem;
            position: sticky;
            top: 0;
            z-index: 50;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }}

        .brand {{
            display: flex;
            align-items: center;
            gap: 0.75rem;
            text-decoration: none;
            color: var(--text-primary);
        }}

        .brand:hover {{
            color: var(--text-primary);
        }}

        .brand-title {{
            font-family: 'Newsreader', Georgia, serif;
            font-size: 1.35rem;
            font-weight: 500;
            letter-spacing: -0.02em;
            color: var(--text-primary);
        }}

        .brand-pill {{
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.6875rem;
            padding: 0.15rem 0.5rem;
            border-radius: 2px;
            background: var(--brass-soft);
            color: var(--brass);
            border: 1px solid var(--brass-border);
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }}

        .nav-links {{
            display: flex;
            align-items: center;
            gap: 0.35rem;
        }}

        .nav-link {{
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.8125rem;
            font-weight: 500;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: var(--text-secondary);
            padding: 0.4rem 0.85rem;
            border-radius: 4px;
            border: 1px solid transparent;
            text-decoration: none;
            transition: all 120ms ease;
            line-height: 1.25;
        }}

        .nav-link:hover {{
            color: var(--text-primary);
            background: var(--panel-raised);
            border-color: var(--hairline-soft);
        }}

        .nav-link.active {{
            color: var(--brass);
            background: var(--brass-soft);
            border-color: var(--brass-border);
            font-weight: 600;
        }}

        .nav-right {{
            display: flex;
            align-items: center;
            gap: 0.85rem;
        }}

        .theme-toggle-btn {{
            background: var(--panel-raised);
            border: 1px solid var(--hairline);
            color: var(--text-secondary);
            padding: 0.35rem 0.65rem;
            border-radius: 4px;
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.75rem;
            cursor: pointer;
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            transition: all 120ms ease;
        }}

        .theme-toggle-btn:hover {{
            background: var(--panel-overlay);
            color: var(--text-primary);
            border-color: var(--hairline);
        }}

        .theme-toggle-btn:focus,
        .theme-toggle-btn:focus-visible {{
            outline: none;
            border-color: var(--brass);
            box-shadow: 0 0 0 2px var(--focus-ring);
        }}

        .user-pill {{
            display: flex;
            align-items: center;
            gap: 0.65rem;
            background: var(--panel-raised);
            border: 1px solid var(--hairline);
            padding: 0.25rem 0.75rem;
            border-radius: 4px;
        }}

        .avatar {{
            width: 22px;
            height: 22px;
            border-radius: 50%;
            object-fit: cover;
            border: 1px solid var(--hairline);
        }}

        .avatar-placeholder {{
            width: 22px;
            height: 22px;
            border-radius: 50%;
            background: var(--hairline);
        }}

        .username {{
            font-size: 0.8125rem;
            font-weight: 500;
            color: var(--text-primary);
        }}

        /* Container Layout */
        .container {{
            max-width: 1120px;
            margin: 0 auto;
            padding: 2.25rem 1.5rem;
            width: 100%;
            flex: 1;
        }}

        /* Stratum Cards / Dossier Containers */
        .stratum-card {{
            background: var(--panel);
            border: 1px solid var(--hairline);
            border-radius: 4px;
            padding: 1.75rem;
            margin-bottom: 1.75rem;
            box-shadow: 0 4px 20px rgba(0, 0, 0, 0.15);
            transition: border-color 120ms ease;
        }}

        .stratum-card:hover {{
            border-color: var(--hairline);
        }}

        .card {{
            background: var(--panel);
            border: 1px solid var(--hairline);
            border-radius: 4px;
            padding: 1.75rem;
            margin-bottom: 1.75rem;
        }}

        .card-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 1.25rem;
            padding-bottom: 0.85rem;
            border-bottom: 1px solid var(--hairline-soft);
        }}

        /* Buttons */
        .btn {{
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
            padding: 0.55rem 1.15rem;
            font-family: 'IBM Plex Sans', sans-serif;
            font-size: 0.875rem;
            font-weight: 600;
            border-radius: 4px;
            border: 1px solid transparent;
            cursor: pointer;
            transition: all 120ms ease;
            text-decoration: none;
            line-height: 1.25;
        }}

        .btn-primary {{
            background: var(--accent);
            color: var(--accent-contrast) !important;
            border-color: var(--accent);
        }}

        .btn-primary:hover {{
            background: var(--accent-hover);
            border-color: var(--accent-hover);
            color: var(--accent-contrast) !important;
        }}

        .btn:active:not(:disabled) {{
            transform: scale(0.98);
        }}

        .btn:disabled,
        .btn[aria-disabled="true"] {{
            opacity: 0.5;
            cursor: not-allowed;
        }}

        .nav-shell-left {{
            display: flex;
            align-items: center;
            gap: 0.85rem;
        }}

        .nav-logout-link {{
            padding: 0.2rem 0.45rem;
            font-size: 0.75rem;
            text-transform: uppercase;
            color: var(--text-tertiary);
            white-space: nowrap;
        }}

        .desktop-table {{ display: block; }}
        .desktop-table th, .desktop-table td {{ padding: 0.7rem 0.55rem; }}
        .mobile-cards {{ display: none; }}

        .btn-secondary {{
            background: var(--panel-raised);
            color: var(--text-primary);
            border-color: var(--hairline);
        }}

        .btn-secondary:hover {{
            background: var(--panel-overlay);
            border-color: var(--text-secondary);
        }}

        .btn-ghost {{
            background: transparent;
            color: var(--text-secondary);
        }}

        .btn-ghost:hover {{
            color: var(--text-primary);
            background: var(--panel-raised);
        }}

        .btn-sm {{
            padding: 0.35rem 0.75rem;
            font-size: 0.8125rem;
        }}

        .btn-danger {{
            background: var(--crimson-soft);
            color: var(--crimson);
            border-color: var(--crimson);
        }}

        .btn-danger:hover {{
            background: var(--crimson);
            color: #ffffff;
        }}

        /* Confidence Meter */
        .meter {{
            width: 100%;
            height: 4px;
            background: var(--hairline-soft);
            border-radius: 2px;
            overflow: hidden;
            position: relative;
        }}

        .meter-fill {{
            height: 100%;
            border-radius: 2px;
            transition: width 300ms ease;
        }}

        .meter-fill.high {{
            background: var(--teal);
            box-shadow: 0 0 6px rgba(45, 212, 191, 0.4);
        }}

        .meter-fill.medium {{
            background: var(--amber);
        }}

        .meter-fill.low {{
            background: var(--crimson);
        }}

        /* Tags & Chips */
        .chip, .tag {{
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            padding: 0.2rem 0.55rem;
            border-radius: 2px;
            font-size: 0.6875rem;
            font-weight: 500;
            letter-spacing: 0.04em;
            background: var(--panel-raised);
            border: 1px solid var(--hairline);
            color: var(--text-secondary);
            text-transform: uppercase;
        }}

        .chip-dot {{
            width: 6px;
            height: 6px;
            border-radius: 50%;
        }}

        .chip-dot.teal {{ background: var(--teal); }}
        .chip-dot.brass {{ background: var(--brass); }}
        .chip-dot.amber {{ background: var(--amber); }}
        .chip-dot.crimson {{ background: var(--crimson); }}

        /* Badges */
        .badge {{
            display: inline-flex;
            align-items: center;
            padding: 0.2rem 0.5rem;
            border-radius: 2px;
            font-size: 0.6875rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }}

        .badge-free {{
            background: var(--panel-raised);
            color: var(--text-secondary);
            border: 1px solid var(--hairline);
        }}

        .badge-paid, .badge-brass {{
            background: var(--brass-soft);
            color: var(--brass);
            border: 1px solid var(--brass-border);
        }}

        .badge-completed, .badge-teal {{
            background: var(--teal-soft);
            color: var(--teal);
            border: 1px solid var(--teal-border);
        }}

        .badge-running {{
            background: var(--brass-soft);
            color: var(--brass);
            border: 1px solid var(--brass-border);
        }}

        .badge-failed, .badge-crimson {{
            background: var(--crimson-soft);
            color: var(--crimson);
            border: 1px solid var(--crimson);
        }}

        .badge-pending, .badge-amber {{
            background: var(--amber-soft);
            color: var(--amber);
            border: 1px solid var(--amber);
        }}

        /* Graph Legend Styles */
        #dag-legend-panel {{
            transition: all 150ms ease;
        }}
        .legend-chip {{
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.7rem;
            color: var(--text-secondary);
            background: var(--panel);
            border: 1px solid var(--hairline-soft);
            border-radius: 3px;
            padding: 0.2rem 0.5rem;
            transition: all 120ms ease;
        }}
        .legend-chip:hover {{
            border-color: var(--brass);
            background: var(--panel-raised);
        }}

        /* Confidence Tooltip & Info Affordance */
        .tooltip-container {{
            position: relative;
            display: inline-flex;
            align-items: center;
        }}

        .info-icon-btn {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 15px;
            height: 15px;
            border-radius: 50%;
            background: var(--panel-raised);
            border: 1px solid var(--hairline);
            color: var(--text-tertiary);
            font-size: 0.65rem;
            font-family: 'IBM Plex Mono', monospace;
            font-weight: 600;
            cursor: pointer;
            margin-left: 0.35rem;
            transition: all 150ms ease;
            user-select: none;
            line-height: 1;
            padding: 0;
            outline: none;
        }}

        .info-icon-btn:hover, .info-icon-btn:focus {{
            color: var(--text-primary);
            border-color: var(--brass);
            background: var(--brass-soft);
        }}

        .confidence-tooltip {{
            visibility: hidden;
            opacity: 0;
            position: absolute;
            bottom: calc(100% + 8px);
            left: 50%;
            transform: translateX(-50%) translateY(4px);
            width: 290px;
            background: var(--panel-raised);
            color: var(--text-secondary);
            border: 1px solid var(--hairline);
            border-radius: 6px;
            padding: 0.75rem 0.85rem;
            font-size: 0.75rem;
            font-family: 'IBM Plex Sans', sans-serif;
            line-height: 1.45;
            box-shadow: 0 6px 20px rgba(0,0,0,0.3);
            z-index: 1000;
            pointer-events: none;
            transition: opacity 150ms ease, transform 150ms ease, visibility 150ms;
            text-transform: none;
            letter-spacing: normal;
            font-weight: normal;
            text-align: left;
        }}

        .confidence-tooltip::after {{
            content: '';
            position: absolute;
            top: 100%;
            left: 50%;
            margin-left: -5px;
            border-width: 5px;
            border-style: solid;
            border-color: var(--panel-raised) transparent transparent transparent;
        }}

        .tooltip-container:hover .confidence-tooltip,
        .tooltip-container:focus-within .confidence-tooltip,
        .info-icon-btn:focus + .confidence-tooltip {{
            visibility: visible;
            opacity: 1;
            transform: translateX(-50%) translateY(0);
            pointer-events: auto;
        }}

        /* Form Controls */
        .form-group {{
            margin-bottom: 1.25rem;
        }}

        .form-label {{
            display: block;
            margin-bottom: 0.4rem;
            font-size: 0.8125rem;
            font-weight: 600;
            color: var(--text-secondary);
            font-family: 'IBM Plex Sans', sans-serif;
        }}

        .form-input {{
            width: 100%;
            background: var(--panel-raised);
            border: 1px solid var(--hairline);
            border-radius: 4px;
            padding: 0.65rem 0.95rem;
            color: var(--text-primary);
            font-family: 'IBM Plex Sans', sans-serif;
            font-size: 0.9375rem;
            outline: none;
            transition: border-color 120ms ease, box-shadow 120ms ease;
        }}

        .form-input:focus {{
            border-color: var(--brass);
            box-shadow: 0 0 0 2px var(--focus-ring);
        }}

        .form-input::placeholder {{
            color: var(--text-tertiary);
        }}

        /* Table Styling */
        .table-responsive {{
            overflow-x: auto;
        }}

        table {{
            width: 100%;
            border-collapse: collapse;
            text-align: left;
        }}

        th {{
            color: var(--text-tertiary);
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.75rem;
            font-weight: 500;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            padding: 0.75rem 1rem;
            border-bottom: 1px solid var(--hairline);
        }}

        td {{
            padding: 0.85rem 1rem;
            border-bottom: 1px solid var(--hairline-soft);
            font-size: 0.875rem;
        }}

        tr:hover td {{
            background: var(--panel-raised);
        }}

        /* Alerts */
        .alert-error {{
            background: var(--crimson-soft);
            border: 1px solid var(--crimson);
            color: var(--crimson);
            padding: 0.85rem 1.15rem;
            border-radius: 4px;
            margin-bottom: 1.25rem;
            font-size: 0.875rem;
        }}

        .alert-success {{
            background: var(--teal-soft);
            border: 1px solid var(--teal);
            color: var(--teal);
            padding: 0.85rem 1.15rem;
            border-radius: 4px;
            margin-bottom: 1.25rem;
            font-size: 0.875rem;
        }}

        /* Markdown / Report Styling */
        .markdown-body {{
            line-height: 1.7;
            color: var(--text-primary);
        }}

        .markdown-body h1, .markdown-body h2, .markdown-body h3 {{
            color: var(--text-primary);
            margin-top: 1.75rem;
            margin-bottom: 0.75rem;
            font-family: 'Newsreader', Georgia, serif;
            font-weight: 500;
        }}

        .markdown-body h1 {{ font-size: 1.85rem; border-bottom: 1px solid var(--hairline); padding-bottom: 0.5rem; }}
        .markdown-body h2 {{ font-size: 1.45rem; }}
        .markdown-body h3 {{ font-size: 1.2rem; }}
        .markdown-body p {{ margin-bottom: 1rem; }}
        .markdown-body ul, .markdown-body ol {{ margin-left: 1.5rem; margin-bottom: 1rem; }}
        
        .markdown-body code {{
            background: var(--panel-raised);
            padding: 0.2rem 0.4rem;
            border-radius: 3px;
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.8125rem;
            color: var(--brass);
            border: 1px solid var(--hairline-soft);
        }}

        .markdown-body pre {{
            background: var(--ink);
            border: 1px solid var(--hairline);
            border-radius: 4px;
            padding: 1.25rem;
            overflow-x: auto;
            margin-bottom: 1.5rem;
        }}

        .markdown-body pre code {{
            background: transparent;
            padding: 0;
            border: none;
            color: var(--text-primary);
        }}

        /* Footer */
        .footer {{
            text-align: center;
            padding: 2rem;
            color: var(--text-tertiary);
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.75rem;
            border-top: 1px solid var(--hairline);
        }}

        /* Accessibility & Responsive Refinements (Prompt 8) */
        :focus-visible {{
            outline: 2px solid var(--brass);
            outline-offset: 2px;
        }}

        @media (max-width: 768px) {{
            html, body {{
                overflow-x: hidden;
                width: 100%;
                max-width: 100vw;
            }}

            .nav-shell {{
                padding: 0.5rem 0.75rem;
                flex-direction: row;
                flex-wrap: wrap;
                align-items: center;
                gap: 0.45rem 0.5rem;
            }}

            .nav-shell-left {{
                gap: 0.5rem;
            }}

            .brand-title {{
                font-size: 1.125rem;
            }}

            .nav-links {{
                order: 3;
                width: 100%;
                justify-content: space-between;
                gap: 0.25rem;
                border-top: 1px solid var(--border-subtle);
                padding-top: 0.4rem;
            }}

            .nav-link {{
                flex: 1;
                text-align: center;
                padding: 0.25rem 0.35rem;
                font-size: 0.6875rem;
                white-space: nowrap;
            }}

            .nav-right {{
                gap: 0.35rem;
            }}

            .nav-right .theme-toggle-btn {{
                padding: 0.25rem 0.45rem;
                font-size: 0.75rem;
            }}

            .nav-right #theme-toggle-label {{
                display: none;
            }}

            .nav-right .user-pill {{
                padding: 0.2rem 0.45rem;
                gap: 0.35rem;
            }}

            .nav-right .username,
            .nav-right .avatar,
            .nav-right .avatar-placeholder {{
                display: none;
            }}

            .nav-shell-left .tag {{
                padding: 0.12rem 0.35rem;
                font-size: 0.625rem;
            }}

            .desktop-table {{ display: none !important; }}
            .mobile-cards {{ display: flex !important; flex-direction: column; gap: 0.75rem; }}

            .rewards-perk-grid {{
                grid-template-columns: 1fr !important;
            }}

            .pro-features-grid {{
                grid-template-columns: 1fr !important;
            }}

            .report-tabs-nav {{
                overflow-x: auto !important;
                flex-wrap: nowrap !important;
                -webkit-overflow-scrolling: touch;
                padding-bottom: 4px;
            }}

            .report-tabs-nav .report-tab-btn {{
                flex-shrink: 0;
                white-space: nowrap;
            }}

            .container {{
                padding: 1.25rem 0.75rem;
                max-width: 100vw;
                box-sizing: border-box;
            }}

            .stratum-card, .card {{
                padding: 1.25rem 1rem;
                min-width: 0 !important;
                max-width: 100% !important;
                box-sizing: border-box;
            }}

            .card-header {{
                flex-direction: column;
                align-items: flex-start;
                gap: 0.5rem;
            }}

            .table-responsive {{
                width: 100%;
                overflow-x: auto;
                -webkit-overflow-scrolling: touch;
                display: block;
            }}

            form div[style*="grid-template-columns"] {{
                grid-template-columns: 1fr !important;
            }}

            div[style*="min-width: 280px"], div[style*="min-width: 320px"] {{
                min-width: 0 !important;
                width: 100% !important;
            }}

            .matrix-grid, .plan-comparison-grid {{
                grid-template-columns: 1fr !important;
            }}

            .milestone-item {{
                flex-direction: column !important;
                gap: 0.75rem !important;
            }}

            .milestone-body {{
                width: 100% !important;
                box-sizing: border-box !important;
                padding: 1rem 0.75rem !important;
            }}

            .editor-surface-container {{
                max-width: 100% !important;
                overflow-x: auto !important;
            }}

            .hint-confirm-box, .reveal-confirm-box, .hint-panel, .reference-panel {{
                padding: 0.75rem 0.85rem !important;
            }}
        }}

        @media (prefers-reduced-motion: reduce) {{
            *, *::before, *::after {{
                animation-duration: 0.01ms !important;
                animation-iteration-count: 1 !important;
                transition-duration: 0.01ms !important;
                scroll-behavior: auto !important;
            }}
        }}
    </style>
    {extra_head}
</head>
<body>
    {rendered_nav}
    <main class="container">
        {content}
    </main>
    <footer class="footer">
        <div style="margin-bottom: 0.5rem; display: flex; justify-content: center; gap: 1rem; flex-wrap: wrap;">
            <a href="/privacy" style="color: var(--text-tertiary); text-decoration: none;">Privacy</a>
            <span>&bull;</span>
            <a href="/pricing" style="color: var(--text-tertiary); text-decoration: none;">Pricing and limits</a>
            <span>&bull;</span>
            <a href="https://github.com/SumitMahajan11/Backtrace/issues" style="color: var(--text-tertiary); text-decoration: none;">Support</a>
        </div>
        <div>
            {footer_text}
        </div>
    </footer>
    <script>
        function toggleTheme() {{
            const current = document.documentElement.getAttribute('data-theme') || 'dark';
            const next = current === 'dark' ? 'light' : 'dark';
            document.documentElement.setAttribute('data-theme', next);
            localStorage.setItem('backtrace-theme', next);
            updateThemeControls(next);
        }}

        function updateThemeControls(theme) {{
            const icon = document.getElementById('theme-toggle-icon');
            const label = document.getElementById('theme-toggle-label');
            if (icon) {{
                icon.textContent = theme === 'dark' ? '☾' : '☼';
            }}
            if (label) {{
                label.textContent = theme === 'dark' ? 'Dark' : 'Light';
            }}
            if (typeof updateThemeCards === 'function') {{
                updateThemeCards();
            }}
        }}

        document.addEventListener('DOMContentLoaded', function() {{
            const current = document.documentElement.getAttribute('data-theme') || 'dark';
            updateThemeControls(current);
        }});
    </script>
    {extra_scripts}
</body>
</html>
"""


def login_view(error: Optional[str] = None) -> str:
    """Render the Clean Login View with GitHub OAuth adhering to Archival Dossier tokens."""
    error_html = f'<div class="alert-error">{sanitize_text(error)}</div>' if error else ""
    content = f"""
    <div style="max-width: 440px; margin: 4rem auto 0 auto; text-align: center;">
        <div class="stratum-card" style="padding: 2.5rem 2rem;">
            <div style="margin-bottom: 2rem;">
                <div style="display: inline-flex; align-items: center; justify-content: center; width: 56px; height: 56px; background: var(--brass-soft); border: 1px solid var(--brass-border); border-radius: 4px; margin-bottom: 1.25rem;">
                    <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="var(--brass)" stroke-width="2">
                        <polygon points="12 2 2 7 12 12 22 7 12 2"></polygon>
                        <polyline points="2 17 12 22 22 17"></polyline>
                        <polyline points="2 12 12 17 22 12"></polyline>
                    </svg>
                </div>
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--brass); letter-spacing: 0.05em; text-transform: uppercase; margin-bottom: 0.5rem;">Backtrace</div>
                <h1 style="font-size: 1.85rem; font-weight: 500; margin-bottom: 0.5rem; letter-spacing: -0.02em;">Understand any codebase without reading every file.</h1>
                <p style="color: var(--text-secondary); font-size: 0.9rem; line-height: 1.5;">Each report delivers an architectural markdown explanation, an interactive dependency graph, guided implementation milestones, and a codebase quiz.</p>
                <div style="display: flex; align-items: center; justify-content: center; gap: 0.5rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); margin-top: 1rem; padding-top: 0.75rem; border-top: 1px solid var(--hairline-soft);">
                    <span>AUTHENTICATION GATE</span>
                    <span>&bull;</span>
                    <span>GITHUB OAUTH 2.0</span>
                </div>
            </div>
            {error_html}
            <a href="/auth/github/login" class="btn btn-primary" style="width: 100%; justify-content: center; padding: 0.8rem; font-size: 0.95rem;">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
                    <path fill-rule="evenodd" clip-rule="evenodd" d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.53 1.032 1.53 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844c.85.004 1.705.115 2.504.337 1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z"></path>
                </svg>
                Sign in with GitHub
            </a>
            <div style="margin-top: 1rem;">
                <a href="/showcase" style="font-size: 0.85rem; color: var(--brass); text-decoration: none; font-weight: 500;">
                    View a sample report &rarr;
                </a>
            </div>
            <div style="margin-top: 1.5rem; font-size: 0.75rem; color: var(--text-tertiary); line-height: 1.4;">
                Repository files are stored with secrets scanned and redacted (best effort) and deleted after 30 days. Reports are kept until you ask us to delete them. <a href="/privacy" style="color: var(--text-secondary); text-decoration: underline;">Privacy Policy</a>
            </div>
        </div>
    </div>
    """
    extra_head = """
    <meta name="description" content="Understand any codebase without reading every file.">
    <meta property="og:title" content="Backtrace - Understand any GitHub repository">
    <meta property="og:description" content="Understand any codebase without reading every file.">
    <meta property="og:type" content="website">
    """
    return page_shell(
        "Backtrace - Understand any GitHub repository",
        content,
        active_route="/login",
        extra_head=extra_head,
    )


def showcase_view(
    jobs: List[Any],
    current_user: Optional[UserModel] = None,
) -> str:
    """Render the public showcase directory view."""
    if not jobs:
        items_html = """
        <div style="padding: 2.5rem 1rem; text-align: center; color: var(--text-tertiary); font-size: 0.95rem;">
            <p style="margin-bottom: 1.25rem;">Sample reports are coming soon.</p>
            <a href="/login" class="btn btn-sm btn-secondary" style="font-family: 'IBM Plex Mono', monospace; font-size: 0.8rem;">
                &larr; Back to Login
            </a>
        </div>
        """
    else:
        rows_html = ""
        for job in jobs:
            job_id = getattr(job, "id", None) if hasattr(job, "id") else (job.get("id") if isinstance(job, dict) else 0)
            repo_name = sanitize_text(getattr(job, "repo_name", None) if hasattr(job, "repo_name") else (job.get("repo_name", "Repository") if isinstance(job, dict) else "Repository"))
            rows_html += f"""
            <li class="showcase-item" style="display: flex; align-items: center; justify-content: space-between; padding: 1rem 1.25rem; background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; margin-bottom: 0.75rem;">
                <span class="showcase-repo-name" style="font-weight: 600; font-size: 1rem; color: var(--text-primary);">{repo_name}</span>
                <a href="/report/{job_id}" class="btn btn-sm btn-secondary showcase-link" style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem;">
                    View Architecture Report &rarr;
                </a>
            </li>
            """
        items_html = f"""
        <ul class="showcase-list" style="list-style: none; padding: 0; margin: 0;">
            {rows_html}
        </ul>
        """

    content = f"""
    <div style="max-width: 800px; margin: 3rem auto 0 auto; padding: 0 1rem;">
        <div class="stratum-card" style="padding: 2rem 2.25rem;">
            <div style="margin-bottom: 1.5rem; border-bottom: 1px solid var(--hairline); padding-bottom: 1rem;">
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                    Public Dossier Showcase
                </div>
                <h1 style="font-size: 1.75rem; font-weight: 500; margin-top: 0.25rem; letter-spacing: -0.02em;">
                    Featured Repository Architectures
                </h1>
                <p style="color: var(--text-secondary); font-size: 0.875rem; line-height: 1.5; margin-top: 0.35rem;">
                    Curated public showcase of reverse-engineered software architectures.
                </p>
            </div>
            {items_html}
        </div>
    </div>
    """
    extra_head = """
    <meta name="description" content="Understand any codebase without reading every file.">
    <meta property="og:title" content="Backtrace - Featured Repository Architectures">
    <meta property="og:description" content="Understand any codebase without reading every file.">
    <meta property="og:type" content="website">
    """
    return page_shell(
        "Showcase Directory",
        content,
        current_user=current_user,
        active_route="/showcase",
        extra_head=extra_head,
    )


def privacy_view(current_user: Optional[UserModel] = None) -> str:
    """Render the public Privacy Policy page adhering to Archival Dossier tokens."""
    content = """
    <div style="max-width: 760px; margin: 3rem auto 0 auto; padding: 0 1rem;">
        <div class="stratum-card" style="padding: 2.5rem 2.25rem;">
            <div style="margin-bottom: 2rem; border-bottom: 1px solid var(--hairline); padding-bottom: 1.25rem;">
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                    Policy Dossier
                </div>
                <h1 style="font-size: 2rem; font-weight: 500; margin-top: 0.25rem; letter-spacing: -0.02em;">
                    Privacy Policy
                </h1>
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); margin-top: 0.5rem;">
                    Last updated October 21, 2026
                </div>
            </div>

            <div style="display: flex; flex-direction: column; gap: 2rem; font-size: 0.925rem; line-height: 1.6; color: var(--text-secondary);">
                <section>
                    <h2 style="font-size: 1.25rem; color: var(--text-primary); margin-bottom: 0.5rem; font-weight: 600;">What we store</h2>
                    <p style="margin-bottom: 0.75rem;">
                        When a repository is analyzed, Backtrace records repository metadata: GitHub URL, commit hash, clone status, and analysis timestamp.
                    </p>
                    <p style="margin-bottom: 0.75rem;">
                        Repository file text and cloned file trees are stored with secrets scanned and redacted on a best-effort basis before storage.
                    </p>
                    <p style="margin-bottom: 0.75rem;">
                        User profile records are stored: GitHub ID, username, email, avatar. GitHub OAuth access tokens are not stored.
                    </p>
                    <p style="margin-bottom: 0.75rem;">
                        Interactive milestone attempts are stored: your submitted milestone code and run output.
                    </p>
                    <p>
                        Analysis jobs and execution state include the synthesized architecture report, interactive dependency graphs, guided milestones, and quiz questions. System logs record run IDs, stage names and error types.
                    </p>
                </section>

                <section>
                    <h2 style="font-size: 1.25rem; color: var(--text-primary); margin-bottom: 0.5rem; font-weight: 600;">How long</h2>
                    <p>
                        Repository file text is deleted automatically after 30 days (showcase repos are kept). Reports, graphs, your submitted milestone code and run output are kept until you ask for deletion.
                    </p>
                </section>

                <section>
                    <h2 style="font-size: 1.25rem; color: var(--text-primary); margin-bottom: 0.5rem; font-weight: 600;">Who processes your code</h2>
                    <p style="margin-bottom: 0.75rem;">
                        Depending on configuration, repository analysis and narration are processed by:
                    </p>
                    <ul style="margin-left: 1.25rem; margin-bottom: 0.75rem;">
                        <li><strong>Local Ollama</strong>: Code analysis executes locally on-premises via a local Ollama daemon (127.0.0.1:11434).</li>
                        <li><strong>Groq</strong>: When cloud LLM narration is enabled, prompt payloads are sent to Groq's API.</li>
                        <li><strong>Google Gemini</strong>: Used for code vector embeddings when configured, with an offline deterministic n-gram vector fallback.</li>
                        <li><strong>Deterministic Offline Engine</strong>: When no external LLM is configured, analysis runs purely offline using structural AST heuristics.</li>
                        <li>Error reports (no file contents) may be sent to Sentry.</li>
                    </ul>
                </section>

                <section>
                    <h2 style="font-size: 1.25rem; color: var(--text-primary); margin-bottom: 0.5rem; font-weight: 600;">GitHub permissions</h2>
                    <p>
                        Backtrace requests strictly read-only GitHub OAuth scopes: <code>read:user user:email</code>. We only access your basic profile identifier and verified email address to manage your account. We do not request repository write access, code modification rights, or organization administration permissions.
                    </p>
                </section>

                <section>
                    <h2 style="font-size: 1.25rem; color: var(--text-primary); margin-bottom: 0.5rem; font-weight: 600;">Deleting your data</h2>
                    <p>
                        To delete your data, open an issue or contact support at <a href="https://github.com/SumitMahajan11/Backtrace/issues" target="_blank" rel="noopener noreferrer" style="color: var(--brass); text-decoration: underline;">our GitHub issues tracker</a>.
                    </p>
                </section>
            </div>
        </div>
    </div>
    """
    return page_shell("Privacy Policy", content, current_user=current_user, active_route="/privacy")


def pricing_view(current_user: Optional[UserModel] = None) -> str:
    """Render the public Pricing and Limits page adhering to Archival Dossier tokens."""
    from app.services.ingestion import get_max_repo_mb, MAX_REPO_FILE_LIMIT_V1
    enforced_mb = get_max_repo_mb()
    enforced_files = MAX_REPO_FILE_LIMIT_V1

    cta_href = "/dashboard" if current_user else "/login"
    content = f"""
    <div style="max-width: 840px; margin: 3rem auto 0 auto; padding: 0 1rem;">
        <div class="stratum-card" style="padding: 2.5rem 2.25rem;">
            <div style="margin-bottom: 2rem; border-bottom: 1px solid var(--hairline); padding-bottom: 1.25rem; text-align: center;">
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                    Plan Limits &amp; Subscriptions
                </div>
                <h1 style="font-size: 2rem; font-weight: 500; margin-top: 0.25rem; letter-spacing: -0.02em;">
                    Pricing &amp; Limits
                </h1>
                <p style="color: var(--text-secondary); font-size: 0.95rem; margin-top: 0.5rem;">
                    Clear, transparent plan limits for reverse-engineering repository architecture.
                </p>
            </div>

            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 1.75rem; margin-bottom: 2rem;">
                <!-- Free Plan -->
                <div style="background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 4px; padding: 2rem 1.75rem; display: flex; flex-direction: column; justify-content: space-between;">
                    <div>
                        <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); text-transform: uppercase;">Tier</div>
                        <h2 style="font-size: 1.5rem; font-weight: 600; margin: 0.25rem 0 1rem 0; color: var(--text-primary);">Free Plan</h2>
                        <ul style="list-style: none; padding: 0; margin: 0 0 1.5rem 0; font-size: 0.9rem; line-height: 1.8; color: var(--text-secondary);">
                            <li>&check; <strong>5 repository analyses</strong> per month</li>
                            <li>&check; <strong>{enforced_mb} MB</strong> repository size cap</li>
                            <li>&check; <strong>{enforced_files} supported files</strong> cap</li>
                        </ul>
                    </div>
                    <a href="{cta_href}" class="btn btn-secondary" style="width: 100%; justify-content: center; font-size: 0.9rem;">
                        Get Started
                    </a>
                </div>

                <!-- Pro Plan -->
                <div style="background: var(--panel-raised); border: 1px solid var(--brass-border); border-radius: 4px; padding: 2rem 1.75rem; display: flex; flex-direction: column; justify-content: space-between; position: relative;">
                    <div>
                        <div style="display: flex; justify-content: space-between; align-items: center;">
                            <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--brass); text-transform: uppercase; font-weight: 600;">Monthly Subscription</div>
                            <span class="badge" style="background: var(--panel); color: var(--text-secondary); font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; padding: 0.15rem 0.45rem; border: 1px solid var(--hairline); border-radius: 3px;">Coming soon</span>
                        </div>
                        <h2 style="font-size: 1.5rem; font-weight: 600; margin: 0.25rem 0 1rem 0; color: var(--text-primary);">Pro Plan</h2>
                        <ul style="list-style: none; padding: 0; margin: 0 0 1.5rem 0; font-size: 0.9rem; line-height: 1.8; color: var(--text-secondary);">
                            <li>&check; <strong>Unlimited repository analyses</strong></li>
                            <li>&check; Bypasses standard monthly quota</li>
                        </ul>
                    </div>
                    <button class="btn btn-secondary" disabled style="width: 100%; justify-content: center; font-size: 0.9rem; opacity: 0.6; cursor: not-allowed;">
                        Coming soon
                    </button>
                </div>
            </div>
        </div>
    </div>
    """
    return page_shell("Pricing and Limits", content, current_user=current_user, active_route="/pricing")


def dashboard_view(
    current_user: UserModel,
    billing_status: Dict[str, Any],
    past_jobs: List[Any],
    error: Optional[str] = None,
    success: Optional[str] = None,
    too_large_info: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Render the Archival Dossier Dashboard.
    Features:
    - Editorial Header & Inquest Ledger Metadata
    - Real Free/Paid Quota Meter & Renewal Date
    - Stratum Card: Reconstruct Repository History with sample URL chip & assurance signals
    - Dedicated "Repository Too Large" Card when preflight check fails
    - Analysis History Ledger with empty state or populated ledger table/cards
    - Real Retry Action for failed jobs (POST /analyses/{job_id}/retry)
    """
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    if now.month == 12:
        next_month_date = datetime(now.year + 1, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    else:
        next_month_date = datetime(now.year, now.month + 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    renewal_date_str = next_month_date.strftime("%b %d, %Y").upper()

    tier = billing_status.get("tier", "free")
    used = int(billing_status.get("monthly_usage", 0))
    limit = billing_status.get("monthly_quota")

    if tier == "paid":
        quota_badge = '<span class="badge badge-paid">PRO TIER</span>'
        consumption_text = "UNLIMITED ANALYSIS JOBS"
        meter_pct = 100
        tier_action = '<a href="/api/billing/portal" class="btn btn-sm btn-secondary">Manage Billing</a>'
    else:
        quota_badge = '<span class="badge badge-free">FREE TIER</span>'
        limit_val = int(limit) if limit is not None else 5
        pct = min(100, int((used / max(1, limit_val)) * 100))
        meter_pct = pct
        consumption_text = f"{used} / {limit_val} JOBS ALLOTTED ({pct}% CONSUMED)"
        tier_action = '<a href="/api/billing/checkout" class="btn btn-sm btn-primary">Upgrade to Pro</a>'

    error_html = f'<div class="alert-error" style="margin-bottom: 1.5rem;">{sanitize_text(error)}</div>' if error else ""
    success_html = (
        f'<div style="background: rgba(45, 212, 191, 0.12); border: 1px solid var(--teal); color: var(--teal); padding: 0.85rem 1.15rem; border-radius: 4px; margin-bottom: 1.5rem; font-size: 0.875rem; display: flex; align-items: center; gap: 0.6rem;">'
        f'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path><polyline points="22 4 12 14.01 9 11.01"></polyline></svg>'
        f'<span>{sanitize_text(success)}</span>'
        f'</div>'
    ) if success else ""

    too_large_card = ""
    if too_large_info:
        found_files = too_large_info.get("file_count", 0)
        file_limit = too_large_info.get("limit", 150)
        prefill_url = sanitize_text(too_large_info.get("repo_url", ""))
        prefill_ref = sanitize_text(too_large_info.get("commit_ref", ""))
        prefill_subpath = sanitize_text(too_large_info.get("subpath", ""))

        too_large_card = f"""
    <!-- Dedicated Repository Too Large Card -->
    <div class="stratum-card" id="repo-too-large-card" style="margin-bottom: 2rem; border-color: rgba(224, 90, 71, 0.4); background: linear-gradient(180deg, rgba(224, 90, 71, 0.08) 0%, var(--bg-card) 100%);">
        <div class="card-header" style="border-bottom: 1px solid rgba(224, 90, 71, 0.25);">
            <div style="display: flex; align-items: center; gap: 0.65rem;">
                <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--crimson)" stroke-width="2">
                    <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path>
                    <line x1="12" y1="9" x2="12" y2="13"></line>
                    <line x1="12" y1="17" x2="12.01" y2="17"></line>
                </svg>
                <h2 style="font-size: 1.35rem; font-weight: 600; color: var(--crimson);">Repository Too Large</h2>
            </div>
            <span class="badge" style="background: rgba(224, 90, 71, 0.15); color: var(--crimson); border: 1px solid rgba(224, 90, 71, 0.3); font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem;">
                EXCEEDS {file_limit} FILE LIMIT
            </span>
        </div>

        <div style="padding: 1.25rem 0 0.5rem 0;">
            <div style="font-size: 1.15rem; font-weight: 600; color: var(--text-primary); margin-bottom: 0.5rem; font-family: 'IBM Plex Mono', monospace;">
                Found {found_files} supported files (limit: {file_limit} files)
            </div>
            <p style="color: var(--text-secondary); font-size: 0.875rem; line-height: 1.5; margin-bottom: 1.25rem;">
                This repository exceeds Backtrace's single-pass capacity limit. To analyze this project, you can retry with a narrower subdirectory path (e.g. <code>packages/api</code> or <code>src/core</code>) or a specific branch/commit ref to bring the file count under the {file_limit}-file threshold.
            </p>

            <form action="/analyses/submit" method="POST" id="retry-too-large-form" style="background: var(--bg-surface); padding: 1.25rem; border-radius: 6px; border: 1px solid var(--hairline-soft);">
                <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 1rem; margin-bottom: 1rem;">
                    <div class="form-group" style="margin-bottom: 0;">
                        <label class="form-label" for="retry-repo-url">Target Git Repository HTTPS URL <span style="color: var(--crimson);">*</span></label>
                        <input type="url" id="retry-repo-url" name="repo_url" required class="form-input" value="{prefill_url}" />
                    </div>
                    <div class="form-group" style="margin-bottom: 0;">
                        <label class="form-label" for="retry-branch-ref">Branch / Commit Ref <span style="color: var(--text-tertiary);">(Optional)</span></label>
                        <input type="text" id="retry-branch-ref" name="commit_ref" class="form-input" value="{prefill_ref}" placeholder="main or HEAD" />
                    </div>
                    <div class="form-group" style="margin-bottom: 0;">
                        <label class="form-label" for="retry-subpath" style="color: var(--brass); font-weight: 600;">Subdirectory Path <span style="color: var(--text-tertiary); font-weight: normal;">(e.g. packages/api)</span></label>
                        <input type="text" id="retry-subpath" name="subpath" autofocus class="form-input" value="{prefill_subpath}" placeholder="e.g. packages/api or src" style="border-color: var(--brass);" />
                    </div>
                </div>

                <div style="display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.75rem; padding-top: 0.75rem; border-top: 1px solid var(--hairline-soft);">
                    <a href="/dashboard" class="btn btn-secondary" style="font-size: 0.8125rem;">
                        Dismiss / Back to Dashboard
                    </a>
                    <button type="submit" class="btn btn-primary" style="padding: 0.55rem 1.2rem;">
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                            <polyline points="23 4 23 10 17 10"></polyline>
                            <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path>
                        </svg>
                        Retry Analysis with Scope
                    </button>
                </div>
            </form>
        </div>
    </div>
    """

    # Pre-calculate repo submission frequencies to flag repeated repositories
    repo_counts = Counter(
        (getattr(j, "repo_url", "") or "").strip().rstrip("/").lower()
        for j in past_jobs
        if getattr(j, "repo_url", None)
    )

    # Build job history rows (desktop table) + stacked cards (mobile <= 768px)
    rows_html = ""
    mobile_cards_html = ""
    for job in past_jobs:
        job_id = sanitize_text(str(job.id))
        repo_url = sanitize_text(job.repo_url)
        repo_display = sanitize_text(job.repo_name or (job.repo_url.rstrip("/").split("/")[-1] if "/" in job.repo_url else job.repo_url))
        status = sanitize_text(job.status)
        created_at = sanitize_text(job.created_at.strftime("%Y-%m-%d %H:%M:%S UTC") if hasattr(job.created_at, "strftime") else str(job.created_at))
        duration_str = f"{job.execution_time_seconds:.1f}s" if getattr(job, "execution_time_seconds", 0) else "—"

        status_badge_class = f"badge-{status}" if status in ["completed", "running", "failed", "pending"] else "badge-free"

        # Check for repeated repository submissions across history
        norm_url = (job.repo_url or "").strip().rstrip("/").lower()
        sub_count = repo_counts.get(norm_url, 0)
        repeated_badge = ""
        if sub_count > 1:
            repeated_badge = (
                f'<span class="badge badge-free repo-repeat-indicator" '
                f'title="Repository analyzed {sub_count} times in history" '
                f'style="font-family: \'IBM Plex Mono\', monospace; font-size: 0.65rem; padding: 0.12rem 0.4rem; '
                f'display: inline-flex; align-items: center; gap: 0.25rem; vertical-align: middle; '
                f'color: var(--text-secondary); background: var(--panel-raised); border: 1px solid var(--hairline);">'
                f'<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="flex-shrink: 0;">'
                f'<polyline points="1 4 1 10 7 10"></polyline>'
                f'<path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path>'
                f'</svg>'
                f'Re-analyzed ({sub_count}x)'
                f'</span>'
            )

        # Compute Learning Progress (X/Y Milestones Verified)
        verified_count = 0
        total_milestones = 0
        if job.graph_data and isinstance(job.graph_data, dict):
            nodes = job.graph_data.get("nodes", [])
            tier_set = {n.get("tier") for n in nodes if n.get("tier") is not None}
            total_milestones = len(tier_set)

        if total_milestones == 0 and job.markdown_output:
            total_milestones = len(re.findall(r"###\s+Milestone\s+\d+:", job.markdown_output))

        try:
            if "milestone_attempts" in getattr(job, "__dict__", {}) and job.milestone_attempts:
                verified_count = sum(1 for a in job.milestone_attempts if getattr(a, "status", None) == "structurally_verified")
            elif hasattr(job, "milestone_attempts") and job.milestone_attempts:
                verified_count = sum(1 for a in job.milestone_attempts if getattr(a, "status", None) == "structurally_verified")
        except Exception:
            verified_count = 0

        if total_milestones == 0 and verified_count > 0:
            total_milestones = verified_count

        if status == "completed":
            total_milestones = max(1, total_milestones)
            pct = int((verified_count / total_milestones) * 100)
            if verified_count == total_milestones:
                progress_badge = f'<span class="badge badge-teal" style="font-family: var(--font-mono); font-size: var(--text-sm); white-space: nowrap; gap: 0.35rem;"><span class="chip-dot teal"></span> {verified_count}/{total_milestones} done</span>'
            elif verified_count > 0:
                progress_badge = f'<span class="badge badge-amber" style="font-family: var(--font-mono); font-size: var(--text-sm); white-space: nowrap; gap: 0.35rem;"><span class="chip-dot amber"></span> {verified_count}/{total_milestones} done</span>'
            else:
                progress_badge = f'<span class="badge badge-free" style="font-family: var(--font-mono); font-size: var(--text-sm); white-space: nowrap; gap: 0.35rem;"><span class="chip-dot brass"></span> 0/{total_milestones} done</span>'
        else:
            progress_badge = '<span style="color: var(--text-tertiary); font-family: var(--font-mono); font-size: var(--text-sm);">—</span>'

        action_btn = ""
        mobile_action_btn = ""
        if status == "completed":
            action_btn = f'<a href="/report/{job_id}" class="btn btn-sm btn-primary" style="white-space: nowrap;">View Architecture Report</a>'
            mobile_action_btn = f'<a href="/report/{job_id}" class="btn btn-sm btn-primary" style="width: 100%; justify-content: center;">View Architecture Report</a>'
        elif status in ["running", "pending"]:
            action_btn = f'<a href="/progress/{job_id}" class="btn btn-sm btn-secondary" style="white-space: nowrap;">Track Progress</a>'
            mobile_action_btn = f'<a href="/progress/{job_id}" class="btn btn-sm btn-secondary" style="width: 100%; justify-content: center;">Track Progress</a>'
        else:
            action_btn = f"""
            <div style="display: flex; align-items: center; justify-content: flex-end; gap: 0.5rem;">
                <form action="/analyses/{job_id}/retry" method="POST" style="margin: 0; display: inline;">
                    <button type="submit" class="btn btn-sm btn-danger" style="white-space: nowrap;">
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="margin-right: 0.25rem; flex-shrink: 0;">
                            <polyline points="1 4 1 10 7 10"></polyline>
                            <path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path>
                        </svg>
                        Retry Analysis Job
                    </button>
                </form>
            </div>
            """
            mobile_action_btn = f"""
            <form action="/analyses/{job_id}/retry" method="POST" style="margin: 0; width: 100%;">
                <button type="submit" class="btn btn-sm btn-danger" style="width: 100%; justify-content: center;">
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="margin-right: 0.25rem; flex-shrink: 0;">
                        <polyline points="1 4 1 10 7 10"></polyline>
                        <path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path>
                    </svg>
                    Retry Analysis Job
                </button>
            </form>
            """

        repo_error_html = ""
        if status == "failed" and (getattr(job, "error_message", None) or getattr(job, "failed_stage", None)):
            raw_err_str = str(getattr(job, "error_message", "") or "").strip()
            raw_failed_stage = str(getattr(job, "failed_stage", "") or "").strip()

            stage_display_names = {
                "stage_0": "Consent & Auth Gate",
                "stage_1": "Shallow Clone",
                "stage_2": "Discovery & File Hierarchy",
                "stage_3": "Code Structure Parsing",
                "stage_4": "Global Symbol Table",
                "stage_5": "Directed Dependency Graph",
                "stage_6": "Architecture Domain Mapping",
                "stage_7": get_narration_label(get_narration_source(job)),
                "stage_8": "Graph & Quiz Generation",
                "stage_9": "Persistence",
                "stage_10": "Telemetry & Quota Allocation",
                "ingestion": "Ingestion",
                "parsing": "AST Parsing",
                "understanding": "Architecture Mapping",
                "reasoning": "Sequence Reasoning",
                "synthesis": "Synthesis",
            }
            stage_label_text = stage_display_names.get(raw_failed_stage, raw_failed_stage)
            prefix_label = f"Failed at {sanitize_text(stage_label_text)}:" if stage_label_text else "Failure:"

            if raw_err_str:
                safe_err_full = sanitize_text(raw_err_str)
                safe_err_summary = sanitize_text(truncate_text_clean(raw_err_str, 85))
                repo_error_html = f"""
                <div class="job-failure-reason" title="{safe_err_full}" style="margin-top: 0.35rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.72rem; color: var(--crimson); display: flex; align-items: flex-start; gap: 0.35rem; line-height: 1.35; max-width: 420px; cursor: help;">
                    <span style="font-weight: 600; flex-shrink: 0; color: var(--crimson);">{prefix_label}</span>
                    <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{safe_err_summary}</span>
                </div>
                """
            elif stage_label_text:
                repo_error_html = f"""
                <div class="job-failure-reason" style="margin-top: 0.35rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.72rem; color: var(--crimson); display: flex; align-items: flex-start; gap: 0.35rem; line-height: 1.35; max-width: 420px;">
                    <span style="font-weight: 600; flex-shrink: 0; color: var(--crimson);">{prefix_label}</span>
                    <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">Execution stopped</span>
                </div>
                """

        rows_html += f"""
        <tr>
            <td>
                <div style="font-weight: 600; color: var(--text-primary); display: flex; align-items: center; gap: 0.45rem; flex-wrap: wrap;">
                    <span>{repo_display}</span>
                    {repeated_badge}
                </div>
                <div style="font-family: var(--font-mono); font-size: var(--text-sm); color: var(--text-tertiary);">{repo_url}</div>
                {repo_error_html}
            </td>
            <td><span class="badge {status_badge_class}">{status.upper()}</span></td>
            <td>{progress_badge}</td>
            <td style="color: var(--text-secondary); font-family: var(--font-mono); font-size: var(--text-xs); line-height: 1.35;">{created_at}</td>
            <td style="color: var(--text-secondary); font-family: var(--font-mono); font-size: var(--text-xs); white-space: nowrap;">{duration_str}</td>
            <td style="text-align: right;">{action_btn}</td>
        </tr>
        """

        mobile_border = "border-color: var(--danger-border);" if status == "failed" else ""
        mobile_cards_html += f"""
        <div style="background: var(--bg-raised); border: 1px solid var(--border-default); {mobile_border} border-radius: var(--radius-sm); padding: var(--space-4);">
            <div style="display: flex; justify-content: space-between; align-items: center; gap: var(--space-2); margin-bottom: var(--space-2);">
                <strong style="font-size: var(--text-base); color: var(--text-primary); word-break: break-word;">{repo_display}</strong>
                <span class="badge {status_badge_class}" style="flex-shrink: 0;">{status.upper()}</span>
            </div>
            <div style="font-family: var(--font-mono); font-size: var(--text-xs); color: var(--text-tertiary); margin-bottom: var(--space-2); word-break: break-all;">{created_at}</div>
            {f'<div style="margin-bottom: var(--space-2);">{progress_badge}</div>' if status == "completed" else ''}
            {f'<div style="font-size: var(--text-xs); color: var(--danger); margin-bottom: var(--space-3); line-height: 1.4;">{sanitize_text(str(getattr(job, "error_message", "") or "Analysis stopped."))}</div>' if status == "failed" else ''}
            {mobile_action_btn}
        </div>
        """

    if not past_jobs:
        history_content = """
        <div style="padding: 3rem 1.5rem; text-align: center; background: var(--panel-raised); border-radius: 4px; border: 1px dashed var(--hairline);">
            <div style="display: inline-flex; align-items: center; justify-content: center; width: 48px; height: 48px; background: var(--brass-soft); border: 1px solid var(--brass-border); border-radius: 50%; margin-bottom: 1rem; color: var(--brass);">
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path>
                </svg>
            </div>
            <h3 style="font-size: 1.25rem; font-weight: 500; margin-bottom: 0.4rem;">No analyses yet</h3>
            <p style="color: var(--text-secondary); font-size: 0.875rem; max-width: 480px; margin: 0 auto 1.25rem auto; line-height: 1.5;">
                No analyses yet. Paste a GitHub URL above to reconstruct your first build history.
            </p>
            <button type="button" class="btn btn-sm btn-secondary" onclick="document.getElementById('repo-url-input').value='https://github.com/expressjs/express'; document.getElementById('repo-url-input').focus();">
                <span style="color: var(--brass); font-weight: 600; margin-right: 0.25rem;">Sample:</span> https://github.com/expressjs/express
            </button>
        </div>
        """
    else:
        history_content = f"""
        <div class="desktop-table table-responsive">
            <table>
                <thead>
                    <tr>
                        <th>Repo</th>
                        <th>Status</th>
                        <th>Progress</th>
                        <th>Submitted</th>
                        <th>Duration</th>
                        <th style="text-align: right;">Action</th>
                    </tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>
        </div>
        <div class="mobile-cards">
            {mobile_cards_html}
        </div>
        """

    content = f"""
    <div style="display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: 1.5rem; margin-bottom: 2rem; padding-bottom: 1.5rem; border-bottom: 1px solid var(--hairline);">
        <div style="max-width: 680px;">
            <div style="display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.35rem;">
                <span class="chip-dot brass"></span>
                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                    ARCHITECTURE REPORT REPOSITORY PARSING
                </span>
            </div>
            <h1 style="font-size: 2.25rem; font-weight: 500; letter-spacing: -0.02em; margin-bottom: 0.5rem;">
                Root-Cause Analysis Ledger
            </h1>
            <p style="color: var(--text-secondary); font-size: var(--text-base); line-height: 1.5;">
                Submit version-controlled source archives to initiate deep commit and change history analysis, chronological tier synthesis, and automated root-cause change tracking.
            </p>
        </div>
        
        <!-- Tier & Quota Indicator -->
        <div class="stratum-card" style="padding: 1rem 1.25rem; min-width: 280px; margin: 0;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem;">
                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); text-transform: uppercase;">
                    QUOTA STATUS
                </span>
                {quota_badge}
            </div>
            <div style="font-family: 'IBM Plex Mono', monospace; font-weight: 600; font-size: 0.8125rem; color: var(--text-primary); margin-bottom: 0.4rem;">
                {consumption_text}
            </div>
            <div class="meter" style="margin-bottom: 0.65rem; height: 5px;">
                <div class="meter-fill high" style="width: {meter_pct}%;"></div>
            </div>
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 0.75rem; color: var(--text-tertiary); border-top: 1px solid var(--hairline-soft); padding-top: 0.5rem;">
                <span>RENEWS: <strong style="color: var(--text-secondary);">{renewal_date_str}</strong></span>
                {tier_action}
            </div>
        </div>
    </div>

    {success_html}
    {error_html}
    {too_large_card}

    <!-- Main Stratum Card: Repo Submission Form -->
    <div class="stratum-card" style="margin-bottom: 2.5rem;">
        <div class="card-header">
            <div style="display: flex; align-items: center; gap: 0.65rem;">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--brass)" stroke-width="2">
                    <circle cx="18" cy="18" r="3"></circle>
                    <circle cx="6" cy="6" r="3"></circle>
                    <path d="M13 6h3a2 2 0 0 1 2 2v7"></path>
                    <line x1="6" y1="9" x2="6" y2="21"></line>
                </svg>
                <h2 style="font-size: 1.35rem; font-weight: 500;">Reconstruct Repository History</h2>
            </div>
            <div class="chip">
                <span class="chip-dot brass"></span>
                <span>Secure Temporary Sandbox</span>
            </div>
        </div>

        <form action="/analyses/submit" method="POST" id="reconstruct-form">
            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 1.25rem; margin-bottom: 1.25rem;">
                <div class="form-group" style="margin-bottom: 0;">
                    <label class="form-label" for="repo-url-input">
                        Target Git Repository HTTPS URL <span style="color: var(--crimson); font-weight: bold;">*</span>
                    </label>
                    <input 
                        type="url" 
                        id="repo-url-input"
                        name="repo_url" 
                        required 
                        class="form-input" 
                        placeholder="https://github.com/organization/repository" 
                        pattern="https://github.com/.+/.+"
                        title="Please enter a valid GitHub repository URL"
                    />
                </div>
                <div class="form-group" style="margin-bottom: 0;">
                    <label class="form-label" for="branch-ref-input">
                        Branch / Commit Ref <span style="color: var(--text-tertiary); font-weight: normal;">(Optional)</span>
                    </label>
                    <input 
                        type="text" 
                        id="branch-ref-input"
                        name="commit_ref" 
                        class="form-input" 
                        placeholder="main or HEAD" 
                    />
                </div>
                <div class="form-group" style="margin-bottom: 0;">
                    <label class="form-label" for="subpath-input">
                        Subdirectory Path <span style="color: var(--text-tertiary); font-weight: normal;">(Optional, e.g. packages/api)</span>
                    </label>
                    <input 
                        type="text" 
                        id="subpath-input"
                        name="subpath" 
                        class="form-input" 
                        placeholder="e.g. packages/api or src" 
                    />
                </div>
            </div>

            <div style="display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 1rem; padding-top: 0.75rem; border-top: 1px solid var(--hairline-soft);">
                <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem;">
                    <span class="chip"><span class="chip-dot teal"></span> Detailed Syntax Tree Analysis</span>
                    <span class="chip"><span class="chip-dot brass"></span> Automatic Tier Grouping</span>
                    <button type="button" class="btn btn-sm btn-secondary" onclick="document.getElementById('repo-url-input').value='https://github.com/expressjs/express'; document.getElementById('repo-url-input').focus();" style="font-size: 0.75rem;">
                        Sample: expressjs/express
                    </button>
                </div>
                <button type="submit" class="btn btn-primary" style="padding: 0.65rem 1.25rem;">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                        <polygon points="12 2 2 7 12 12 22 7 12 2"></polygon>
                        <polyline points="2 17 12 22 22 17"></polyline>
                        <polyline points="2 12 12 17 22 12"></polyline>
                    </svg>
                    Begin Code Validation Reconstruction
                </button>
            </div>
        </form>
    </div>

    <!-- Analysis History Section -->
    <div class="stratum-card">
        <div class="card-header">
            <div style="display: flex; align-items: center; gap: 0.65rem;">
                <h2 style="font-size: 1.35rem; font-weight: 500;">Analysis History Ledger</h2>
                <span class="chip">{len(past_jobs)} ANALYSIS JOB RECORDS</span>
            </div>
            <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary);">
                ORDERED BY SUBMISSION CHRONOLOGY
            </div>
        </div>
        {history_content}
    </div>
    """
    return page_shell(
        "Dashboard",
        content,
        current_user=current_user,
        active_route="/dashboard",
        billing_status=billing_status,
    )


def progress_view(
    job: Any,
    current_user: UserModel,
    billing_status: Optional[Dict[str, Any]] = None,
) -> str:
    """Render the Live Progress view with Server-Sent Events (SSE) updates adhering to Archival Dossier tokens."""
    job_id = sanitize_text(str(getattr(job, "id", None) if hasattr(job, "id") else (job.get("id", "") if isinstance(job, dict) else "")))
    repo_url = sanitize_text(str(getattr(job, "repo_url", "") if hasattr(job, "repo_url") else (job.get("repo_url", "") if isinstance(job, dict) else "")))
    job_status = str(getattr(job, "status", "pending") if hasattr(job, "status") else (job.get("status", "pending") if isinstance(job, dict) else "pending")).lower()
    raw_job_error = getattr(job, "error_message", None) if hasattr(job, "error_message") else (job.get("error_message", None) if isinstance(job, dict) else None)
    safe_job_error = sanitize_text(str(raw_job_error or ""))
    is_failed_initially = (job_status == "failed")
    failure_banner_display = "flex" if is_failed_initially else "none"

    raw_repo_name = getattr(job, "repo_name", None) if hasattr(job, "repo_name") else (job.get("repo_name", None) if isinstance(job, dict) else None)
    repo_name = sanitize_text(raw_repo_name or (repo_url.rstrip("/").split("/")[-1] if "/" in repo_url else (repo_url or f"Job #{job_id}")))

    job_created_ts = 0.0
    raw_created_at = getattr(job, "created_at", None) if hasattr(job, "created_at") else (job.get("created_at", None) if isinstance(job, dict) else None)
    if raw_created_at is not None:
        try:
            ca = raw_created_at
            if isinstance(ca, (int, float)):
                val = float(ca)
                job_created_ts = float(val / 1000.0) if val > 1e11 else val
            elif isinstance(ca, datetime):
                if ca.tzinfo is None:
                    job_created_ts = float(ca.replace(tzinfo=timezone.utc).timestamp())
                else:
                    job_created_ts = float(ca.timestamp())
            elif isinstance(ca, str):
                from datetime import datetime as dt
                clean_str = ca.strip()
                if clean_str.endswith(" UTC"):
                    clean_str = clean_str[:-4].strip() + "+00:00"
                elif clean_str.endswith("Z"):
                    clean_str = clean_str[:-1] + "+00:00"
                parsed = dt.fromisoformat(clean_str)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                job_created_ts = float(parsed.timestamp())
        except Exception:
            job_created_ts = 0.0

    if not isinstance(job_created_ts, (int, float)):
        job_created_ts = 0.0

    raw_exec_time = getattr(job, "execution_time_seconds", 0.0) if hasattr(job, "execution_time_seconds") else (job.get("execution_time_seconds", 0.0) if isinstance(job, dict) else 0.0)
    try:
        execution_time_seconds = float(raw_exec_time) if raw_exec_time is not None and isinstance(raw_exec_time, (int, float, str)) else 0.0
    except (ValueError, TypeError):
        execution_time_seconds = 0.0

    mins_init = int(execution_time_seconds // 60)
    secs_init = int(execution_time_seconds % 60)
    formatted_init_time = f"{mins_init}:{secs_init:02d}"

    if is_failed_initially:
        initial_timer_text = f"Failed after {formatted_init_time}" if execution_time_seconds > 0 else "Failed"
    elif job_status == "completed":
        initial_timer_text = f"Completed in {formatted_init_time}" if execution_time_seconds > 0 else "Completed"
    else:
        if job_created_ts > 0:
            import time
            cur_elapsed = max(0, int(time.time() - job_created_ts))
            cur_m = cur_elapsed // 60
            cur_s = cur_elapsed % 60
            initial_timer_text = f"Running for {cur_m}:{cur_s:02d}"
        else:
            initial_timer_text = "Running for 0:00"

    initial_badge_html = '<span class="badge badge-failed">ANALYSIS JOB FAILED</span>' if is_failed_initially else '<span class="badge" style="background: var(--brass-soft); color: var(--brass); border-color: var(--brass-border);">IN PROGRESS</span>'
    initial_desc_text = safe_job_error if (is_failed_initially and safe_job_error) else ("Analysis job execution failed." if is_failed_initially else "Initializing Backtrace Analysis Pipeline...")

    # Determine honest stage_7 narration label
    job_src = None
    if job:
        if isinstance(job, dict):
            job_src = job.get("narration_source")
            if not job_src and isinstance(job.get("graph_data"), dict):
                job_src = job.get("graph_data", {}).get("narration_source")
        else:
            job_src = getattr(job, "narration_source", None)
            if not job_src and isinstance(getattr(job, "graph_data", None), dict):
                job_src = getattr(job, "graph_data", {}).get("narration_source")

    if job_status == "completed":
        if job_src in ("llm", "template"):
            stage_7_title = get_narration_label(job_src)
        else:
            stage_7_title = get_narration_label(get_narration_source(job))
    else:
        stage_7_title = "Step-by-step narration"

    stages_data = [
        (
            "stage_0",
            "00",
            "Consent & Auth Gate",
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg>',
            "Authorizing repository access and establishing a secure ephemeral execution boundary.",
            "Verified GitHub OAuth scopes and validated repository read permissions against security policies.",
        ),
        (
            "stage_1",
            "01",
            "Shallow Clone",
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>',
            "Fetching the target codebase into an isolated, memory-bounded analysis container.",
            "Executed blobless shallow git clone (depth=1) into an isolated ephemeral sandbox environment.",
        ),
        (
            "stage_2",
            "02",
            "Discovery & File Hierarchy",
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path></svg>',
            "Scanning the file system, cataloging project manifests, and measuring language breakdown.",
            "Mapped file tree layout, language distribution, build manifests, and package boundaries.",
        ),
        (
            "stage_3",
            "03",
            "Code Structure Parsing",
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="16 18 22 12 16 6"></polyline><polyline points="8 6 2 12 8 18"></polyline></svg>',
            "Parsing source code into concrete syntax trees to extract functions, classes, and statements.",
            "Broke the code down into its structural parts and parsed structural import/export declarations.",
        ),
        (
            "stage_4",
            "04",
            "Global Symbol Table",
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"></path><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"></path></svg>',
            "Indexing public API interfaces, exported symbols, and type declarations across packages.",
            "Cataloged function signatures, class hierarchies, interfaces, and public API boundaries.",
        ),
        (
            "stage_5",
            "05",
            "Directed Dependency Graph",
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="18" cy="5" r="3"></circle><circle cx="6" cy="12" r="3"></circle><circle cx="18" cy="19" r="3"></circle><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"></line><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"></line></svg>',
            "Tracing import chains and resolving internal dependencies into a dependency roadmap.",
            "Constructed dependency graph and resolved cross-module import relationships.",
        ),
        (
            "stage_6",
            "06",
            "Architecture Domain Mapping",
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 2 7 12 12 22 7 12 2"></polygon><polyline points="2 17 12 22 22 17"></polyline><polyline points="2 12 12 17 22 12"></polyline></svg>',
            "Grouping modules into architectural subsystems, core domains, and circular dependency clusters.",
            "Grouped the code into levels, including any circular dependencies, and entry-point tiers.",
        ),
        (
            "stage_7",
            "07",
            stage_7_title,
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2a10 10 0 0 1 10 10c0 5.523-4.477 10-10 10a9.96 9.96 0 0 1-4.887-1.277L2 22l1.277-5.113A9.96 9.96 0 0 1 2 12C2 6.477 6.477 2 12 2z"></path></svg>',
            "Synthesizing an architectural reading order and explaining how components collaborate.",
            "Synthesized chronological reading order, subsystem responsibilities, and structural rationale.",
        ),
        (
            "stage_8",
            "08",
            "Graph & Quiz Generation",
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"></path><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>',
            "Constructing interactive visual call graphs and generating architectural comprehension quizzes.",
            "Generated interactive visual dependency graph nodes and multi-level comprehension quizzes.",
        ),
        (
            "stage_9",
            "09",
            "Persistence & Architecture Report Assembly",
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><ellipse cx="12" cy="5" rx="9" ry="3"></ellipse><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"></path><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"></path></svg>',
            "Compiling the verified analysis results and structuring the comprehensive architecture report.",
            "Assembled structured schema payload and persisted final report records into the datastore.",
        ),
        (
            "stage_10",
            "10",
            "Telemetry & Quota Allocation",
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>',
            "Finalizing performance metrics, recording execution duration, and updating account quota.",
            "Recorded execution duration, tracked AST token metrics, and updated user cycle quota.",
        ),
    ]

    stages_html = ""
    for s_key, s_num, s_title, s_svg, s_narrative, s_tech in stages_data:
        stages_html += f"""
        <div class="stage-item" id="card-{s_key}" style="display: flex; gap: 1.15rem; align-items: flex-start; position: relative; margin-bottom: 1rem; transition: transform 0.3s cubic-bezier(0.4, 0, 0.2, 1), opacity 0.3s ease;">
            <div id="icon-vessel-{s_key}" class="stage-icon-vessel" style="flex-shrink: 0; width: 36px; height: 36px; border-radius: 50%; background: var(--panel-raised); border: 1px solid var(--hairline); display: flex; align-items: center; justify-content: center; font-size: 0.75rem; color: var(--text-tertiary); z-index: 2; transition: all 0.4s cubic-bezier(0.4, 0, 0.2, 1);">
                <span id="icon-{s_key}" style="display: flex; align-items: center; justify-content: center;">{s_svg}</span>
            </div>
            <div id="body-{s_key}" class="stage-body" style="flex: 1; background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; padding: 1.15rem 1.35rem; transition: all 0.4s cubic-bezier(0.4, 0, 0.2, 1); box-shadow: 0 2px 8px rgba(0,0,0,0.08);">
                <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.4rem;">
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                        <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); font-weight: 600; letter-spacing: 0.05em;">STAGE {s_num}</span>
                        <span style="color: var(--hairline);">/</span>
                        <h3 style="font-size: 1rem; font-weight: 600; color: var(--text-primary); margin: 0; font-family: 'Newsreader', Georgia, serif; letter-spacing: -0.01em;">{s_title}</h3>
                    </div>
                    <span class="badge badge-free" id="badge-{s_key}" style="font-size: 0.625rem; padding: 0.2rem 0.5rem; transition: all 0.3s ease;">QUEUED</span>
                </div>
                <p style="color: var(--text-primary); font-size: 0.875rem; line-height: 1.5; margin: 0 0 0.5rem 0;">
                    {s_narrative}
                </p>
                <details class="tech-details-drawer" style="margin-top: 0.35rem;">
                    <summary style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); cursor: pointer; user-select: none; display: inline-flex; align-items: center; gap: 0.35rem; transition: color 120ms ease;">
                        <span>&gt; Technical Details</span>
                    </summary>
                    <div class="tech-details-content" style="margin-top: 0.4rem; padding: 0.5rem 0.75rem; background: var(--panel-raised); border-left: 2px solid var(--brass); border-radius: 2px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); line-height: 1.45;">
                        {s_tech}
                    </div>
                </details>
            </div>
        </div>
        """

    extra_scripts = f"""
    <script>
        const jobId = "{job_id}";
        const jobStartTime = {int(job_created_ts * 1000) if job_created_ts > 0 else "Date.now()"};
        const initialJobStatus = "{job_status}";
        const eventSource = new EventSource(`/api/analyses/${{jobId}}/events`);
        const statusHeader = document.getElementById("overall-status");
        const statusDesc = document.getElementById("current-stage-title");
        const stageCounter = document.getElementById("completed-stage-count");
        const pctLabel = document.getElementById("percentage-label");
        const progressBar = document.getElementById("progress-fill");
        const logBox = document.getElementById("sse-terminal-log");
        const activityLogBox = document.getElementById("plain-activity-log");
        const timerElement = document.getElementById("elapsed-timer-text");

        let currentEstRemaining = null;

        function formatDuration(totalSeconds) {{
            const mins = Math.floor(totalSeconds / 60);
            const secs = Math.floor(totalSeconds % 60);
            return `${{mins}}:${{secs < 10 ? '0' : ''}}${{secs}}`;
        }}

        function updateElapsedTimer() {{
            if (!timerElement) return;
            const now = Date.now();
            const elapsedSecs = Math.max(0, Math.floor((now - jobStartTime) / 1000));
            if (currentEstRemaining !== null && currentEstRemaining > 0) {{
                timerElement.textContent = `Running for ${{formatDuration(elapsedSecs)}} (~${{currentEstRemaining}}s remaining)`;
            }} else {{
                timerElement.textContent = `Running for ${{formatDuration(elapsedSecs)}}`;
            }}
        }}

        let timerInterval = null;
        if (initialJobStatus !== "completed" && initialJobStatus !== "failed") {{
            updateElapsedTimer();
            timerInterval = setInterval(updateElapsedTimer, 1000);
        }}

        let completedCount = 0;
        const completedStages = new Set();
        const checkmarkSvg = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="20 6 9 17 4 12"></polyline></svg>';

        function escapeHtml(str) {{
            if (!str) return '';
            return String(str)
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#039;');
        }}

        function addActivityEntry(stageIndex, totalStages, stageName, message, isComplete=false) {{
            if (!activityLogBox) return;
            const existingId = `activity-stage-${{Number(stageIndex) || 0}}`;
            let item = document.getElementById(existingId);
            if (!item) {{
                item = document.createElement("div");
                item.id = existingId;
                item.style.padding = "0.75rem 1rem";
                item.style.marginBottom = "0.5rem";
                item.style.background = "var(--panel-raised)";
                item.style.border = "1px solid var(--hairline)";
                item.style.borderRadius = "4px";
                item.style.display = "flex";
                item.style.alignItems = "center";
                item.style.justifyContent = "space-between";
                item.style.gap = "0.75rem";
                item.style.transition = "all 0.3s ease";
                activityLogBox.appendChild(item);
            }}
            
            const badgeClass = isComplete ? "badge-completed" : "badge-free";
            const badgeBg = isComplete ? "var(--teal-soft)" : "var(--brass-soft)";
            const badgeColor = isComplete ? "var(--teal)" : "var(--brass)";
            const badgeBorder = isComplete ? "var(--teal-border)" : "var(--brass-border)";
            const badgeText = isComplete ? "VERIFIED" : "IN PROGRESS";
            const iconSvg = isComplete 
                ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--teal)" stroke-width="2.5"><polyline points="20 6 9 17 4 12"></polyline></svg>'
                : '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--brass)" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>';

            item.innerHTML = `
                <div style="display: flex; align-items: center; gap: 0.75rem; flex: 1;">
                    <div style="flex-shrink: 0; width: 24px; height: 24px; border-radius: 50%; background: ${{badgeBg}}; border: 1px solid ${{badgeBorder}}; display: flex; align-items: center; justify-content: center;">
                        ${{iconSvg}}
                    </div>
                    <div>
                        <div style="font-size: 0.875rem; font-weight: 600; color: var(--text-primary);">
                            Stage ${{Number(stageIndex) || 0}} of ${{Number(totalStages) || 0}} — ${{escapeHtml(stageName)}}
                        </div>
                        <div style="font-size: 0.75rem; color: var(--text-secondary); margin-top: 0.15rem;">
                            ${{escapeHtml(message)}}
                        </div>
                    </div>
                </div>
                <span class="badge ${{badgeClass}}" style="background: ${{badgeBg}}; color: ${{badgeColor}}; border-color: ${{badgeBorder}}; font-size: 0.65rem; padding: 0.2rem 0.5rem;">
                    ${{badgeText}}
                </span>
            `;
            activityLogBox.scrollTop = activityLogBox.scrollHeight;
        }}

        function addLogEntry(text, type="info") {{
            if (!logBox) return;
            const now = new Date().toISOString().substring(11, 19) + " UTC";
            const line = document.createElement("div");
            line.style.marginBottom = "0.25rem";
            line.style.fontFamily = "'IBM Plex Mono', monospace";
            line.style.fontSize = "0.75rem";
            
            let color = "var(--text-secondary)";
            if (type === "complete") color = "var(--teal)";
            if (type === "active") color = "var(--brass)";
            if (type === "error") color = "var(--crimson)";

            const timeSpan = document.createElement("span");
            timeSpan.style.color = "var(--text-tertiary)";
            timeSpan.style.marginRight = "0.5rem";
            timeSpan.textContent = `[${{now}}]`;

            const msgSpan = document.createElement("span");
            msgSpan.style.color = color;
            msgSpan.textContent = text;

            line.appendChild(timeSpan);
            line.appendChild(msgSpan);
            logBox.appendChild(line);
            logBox.scrollTop = logBox.scrollHeight;
        }}

        addLogEntry(`Initializing SSE event stream for Analysis Job #${{jobId}}...`);

        eventSource.onmessage = function(event) {{
            try {{
                const data = JSON.parse(event.data);
                
                if (data.type === "progress") {{
                    const stageKey = data.stage;
                    const stageIndex = data.stage_index || 1;
                    const stageTotal = data.stage_total || 11;
                    const stageName = data.stage_name || stageKey;
                    const message = data.message || "Running...";
                    const pct = data.percentage || 0;
                    
                    if (data.estimated_remaining_seconds !== undefined && data.estimated_remaining_seconds !== null && Number(data.estimated_remaining_seconds) > 0) {{
                        currentEstRemaining = Math.round(Number(data.estimated_remaining_seconds));
                    }}

                    if (progressBar) progressBar.style.width = pct + "%";
                    if (pctLabel) pctLabel.textContent = pct + "%";
                    if (statusDesc) statusDesc.textContent = `Stage ${{stageIndex}} of ${{stageTotal}} — ${{stageName}}`;

                    addActivityEntry(stageIndex, stageTotal, stageName, message, false);
                    addLogEntry(`[STAGE] ${{stageKey}}: ${{message}}`, "active");
                    updateElapsedTimer();

                    const vessel = document.getElementById("icon-vessel-" + stageKey);
                    const body = document.getElementById("body-" + stageKey);
                    const badge = document.getElementById("badge-" + stageKey);

                    if (vessel && body && badge && !completedStages.has(stageKey)) {{
                        vessel.style.borderColor = "var(--brass)";
                        vessel.style.background = "var(--brass-soft)";
                        vessel.style.color = "var(--brass)";
                        vessel.style.boxShadow = "0 0 0 4px var(--brass-soft)";
                        body.style.borderColor = "var(--brass-border)";
                        body.style.background = "var(--panel-raised)";
                        body.style.transform = "translateX(4px)";
                        badge.className = "badge";
                        badge.style.background = "var(--brass-soft)";
                        badge.style.color = "var(--brass)";
                        badge.style.borderColor = "var(--brass-border)";
                        badge.textContent = "PROCESSING";
                    }}
                }} else if (data.type === "stage_complete") {{
                    const stageKey = data.stage;
                    const stageIndex = data.stage_index || 1;
                    const stageTotal = data.stage_total || 11;
                    const stageName = data.stage_name || stageKey;

                    completedStages.add(stageKey);
                    completedCount = completedStages.size;
                    
                    if (stageCounter) stageCounter.textContent = completedCount;

                    addActivityEntry(stageIndex, stageTotal, stageName, "Stage completed successfully.", true);
                    addLogEntry(`[VERIFIED] ${{stageKey}} resolved successfully`, "complete");

                    const vessel = document.getElementById("icon-vessel-" + stageKey);
                    const icon = document.getElementById("icon-" + stageKey);
                    const body = document.getElementById("body-" + stageKey);
                    const badge = document.getElementById("badge-" + stageKey);

                    if (vessel && icon && body && badge) {{
                        vessel.style.borderColor = "var(--teal)";
                        vessel.style.background = "var(--teal-soft)";
                        vessel.style.color = "var(--teal)";
                        vessel.style.boxShadow = "none";
                        icon.innerHTML = checkmarkSvg;
                        body.style.borderColor = "var(--teal-border)";
                        body.style.background = "var(--panel)";
                        body.style.transform = "translateX(0)";
                        badge.className = "badge badge-completed";
                        badge.style.background = "var(--teal-soft)";
                        badge.style.color = "var(--teal)";
                        badge.style.borderColor = "var(--teal-border)";
                        badge.textContent = "VERIFIED";
                    }}
                }} else if (data.type === "completed") {{
                    if (timerInterval) {{
                        clearInterval(timerInterval);
                        timerInterval = null;
                    }}
                    if (timerElement) {{
                        const finalSecs = (data.execution_time_seconds !== undefined && data.execution_time_seconds !== null && Number(data.execution_time_seconds) > 0)
                            ? Math.round(Number(data.execution_time_seconds))
                            : Math.max(0, Math.floor((Date.now() - jobStartTime) / 1000));
                        timerElement.textContent = `Completed in ${{formatDuration(finalSecs)}}`;
                    }}
                    if (progressBar) progressBar.style.width = "100%";
                    if (pctLabel) pctLabel.textContent = "100%";
                    if (stageCounter) stageCounter.textContent = "11";
                    if (statusHeader) statusHeader.innerHTML = '<span class="badge badge-completed" style="background: var(--teal-soft); color: var(--teal); border-color: var(--teal-border);">ANALYSIS JOB COMPLETE</span>';
                    if (statusDesc) statusDesc.textContent = "All 11 tier layers synthesized. Finalizing architecture report...";
                    
                    addLogEntry(`Analysis job synthesis completed successfully. Redirecting to architecture report...`, "complete");
                    
                    isJobTerminated = true;
                    if (pollingInterval) {{
                        clearInterval(pollingInterval);
                        pollingInterval = null;
                    }}
                    if (timerInterval) {{
                        clearInterval(timerInterval);
                        timerInterval = null;
                    }}
                    eventSource.close();
                    
                    setTimeout(() => {{
                        window.location.href = `/report/${{jobId}}`;
                    }}, 1200);
                }} else if (data.type === "failed") {{
                    isJobTerminated = true;
                    if (pollingInterval) {{
                        clearInterval(pollingInterval);
                        pollingInterval = null;
                    }}
                    if (timerInterval) {{
                        clearInterval(timerInterval);
                        timerInterval = null;
                    }}
                    if (timerElement) {{
                        const failSecs = (data.execution_time_seconds !== undefined && data.execution_time_seconds !== null && Number(data.execution_time_seconds) > 0)
                            ? Math.round(Number(data.execution_time_seconds))
                            : Math.max(0, Math.floor((Date.now() - jobStartTime) / 1000));
                        timerElement.textContent = `Failed after ${{formatDuration(failSecs)}}`;
                    }}
                    if (statusHeader) statusHeader.innerHTML = '<span class="badge badge-failed">ANALYSIS JOB FAILED</span>';
                    if (statusDesc) statusDesc.textContent = data.message || "An error occurred during analysis.";
                    addLogEntry(`[ERROR] ${{data.message || 'Pipeline encountered fatal execution failure'}}`, "error");
                    
                    const failureBanner = document.getElementById("pipeline-failure-banner");
                    const failureMsg = document.getElementById("failure-error-message");
                    if (failureBanner && failureMsg) {{
                        const msg = data.message || "Pipeline encountered fatal execution failure.";
                        failureMsg.textContent = msg;
                        failureMsg.title = msg;
                        failureBanner.style.display = "flex";
                    }}
                    
                    eventSource.close();
                }}
            }} catch (err) {{
                console.error("SSE parse error", err);
            }}
        }};

        let pollingInterval = null;
        let isJobTerminated = (initialJobStatus === "completed" || initialJobStatus === "failed");

        function pollJobStatus() {{
            if (isJobTerminated) return;
            fetch(`/api/analyses/${{jobId}}/status`)
                .then(r => r.json())
                .then(data => {{
                    if (!data) return;
                    if (data.status === "completed") {{
                        isJobTerminated = true;
                        if (pollingInterval) clearInterval(pollingInterval);
                        if (timerInterval) clearInterval(timerInterval);
                        if (progressBar) progressBar.style.width = "100%";
                        if (pctLabel) pctLabel.textContent = "100%";
                        if (stageCounter) stageCounter.textContent = "11";
                        addLogEntry("Analysis completed (verified via background status check). Redirecting...", "complete");
                        setTimeout(() => {{
                            window.location.href = `/report/${{jobId}}`;
                        }}, 800);
                    }} else if (data.status === "failed") {{
                        isJobTerminated = true;
                        if (pollingInterval) clearInterval(pollingInterval);
                        if (timerInterval) clearInterval(timerInterval);
                        if (statusHeader) statusHeader.innerHTML = '<span class="badge badge-failed">ANALYSIS JOB FAILED</span>';
                        const err = data.error_message || "Pipeline encountered fatal execution failure.";
                        if (statusDesc) statusDesc.textContent = err;
                        addLogEntry(`[ERROR] ${{err}}`, "error");
                        const failureBanner = document.getElementById("pipeline-failure-banner");
                        const failureMsg = document.getElementById("failure-error-message");
                        if (failureBanner && failureMsg) {{
                            failureMsg.textContent = err;
                            failureMsg.title = err;
                            failureBanner.style.display = "flex";
                        }}
                    }}
                }})
                .catch(() => {{}});
        }}

        eventSource.onerror = function() {{
            if (!isJobTerminated) {{
                addLogEntry("SSE stream disconnected or stalled. Polling analysis status...", "info");
                if (!pollingInterval) {{
                    pollJobStatus();
                    pollingInterval = setInterval(pollJobStatus, 2500);
                }}
            }}
        }};
    </script>
    """

    content = f"""
    <div style="margin-bottom: 1.5rem;">
        <a href="/dashboard" style="display: inline-flex; align-items: center; gap: 0.4rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); margin-bottom: 0.75rem;">
            &larr; BACK TO DASHBOARD LEDGER
        </a>
    </div>

    <!-- Prominent Failure Alert Banner -->
    <div id="pipeline-failure-banner" role="alert" aria-live="assertive" style="display: {failure_banner_display}; align-items: flex-start; gap: 1rem; padding: 1.25rem 1.5rem; background: var(--danger-soft); border: 1px solid var(--danger-border); border-left: 4px solid var(--danger); border-radius: var(--radius-sm); margin-bottom: 2rem;">
        <div style="flex-shrink: 0; width: 36px; height: 36px; border-radius: 50%; background: var(--danger-soft); border: 1px solid var(--danger-border); display: flex; align-items: center; justify-content: center; color: var(--danger);">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>
        </div>
        <div style="flex: 1;">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.35rem;">
                <h3 style="font-size: 1.1rem; font-weight: 600; color: var(--crimson); margin: 0; font-family: 'Newsreader', Georgia, serif;">
                    Analysis Execution Encountered a Fatal Error
                </h3>
                <form action="/analyses/{job_id}/retry" method="POST" style="margin: 0; display: inline;">
                    <button type="submit" class="btn btn-sm btn-secondary" style="color: var(--crimson); border-color: var(--crimson);">
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="margin-right: 0.25rem;">
                            <polyline points="1 4 1 10 7 10"></polyline>
                            <path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path>
                        </svg>
                        Retry Analysis Job
                    </button>
                </form>
            </div>
            <p style="color: var(--text-secondary); font-size: 0.875rem; margin: 0 0 0.65rem 0;">
                The pipeline was unable to complete repository synthesis due to the following failure reason:
            </p>
            <div id="failure-error-message" title="{safe_job_error}" style="padding: 0.75rem 1rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 4px; font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem; color: var(--crimson); word-break: break-word; line-height: 1.5;">
                {safe_job_error if safe_job_error else "Pipeline encountered fatal execution failure."}
            </div>
        </div>
    </div>

    <!-- Top Dossier Analytical Header Card -->
    <div class="stratum-card" style="margin-bottom: 2rem; position: relative; overflow: hidden;">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.75rem; margin-bottom: 1rem; border-bottom: 1px solid var(--hairline-soft); padding-bottom: 0.75rem;">
            <div style="display: flex; align-items: center; gap: 0.5rem;">
                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); font-weight: 600;">// Analysis in Progress</span>
                <span style="color: var(--hairline);">/</span>
                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary);">REAL-TIME ANALYSIS PIPELINE</span>
            </div>
            <div style="display: flex; align-items: center; gap: 0.75rem;">
                <div id="elapsed-timer-badge" class="tag" style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-secondary); background: var(--panel-raised); border: 1px solid var(--hairline); display: inline-flex; align-items: center; gap: 0.4rem; padding: 0.2rem 0.6rem; border-radius: 3px;">
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="opacity: 0.75;"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
                    <span id="elapsed-timer-text">{initial_timer_text}</span>
                </div>
                <div class="tag">
                    <span class="chip-dot brass"></span>
                    <span>ACTIVE ANALYSIS RUNNER</span>
                </div>
            </div>
        </div>

        <div style="display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: 1.25rem; margin-bottom: 1.5rem;">
            <div>
                <h1 style="font-size: 2rem; font-weight: 500; letter-spacing: -0.02em; margin-bottom: 0.35rem;">Architecture Report: <span style="font-style: italic; color: var(--brass);">{repo_name}</span></h1>
                <div style="display: flex; align-items: center; gap: 0.75rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); flex-wrap: wrap;">
                    <span>TARGET: <strong style="color: var(--text-secondary);">{repo_url}</strong></span>
                    <span>&bull;</span>
                    <span>Job #{job_id}</span>
                    <span>&bull;</span>
                    <span>ENGINE: <strong>Backtrace Reverse Intelligence</strong></span>
                </div>
            </div>
            <div id="overall-status">
                {initial_badge_html}
            </div>
        </div>

        <!-- Continuous Eased Meter & Current State Summary -->
        <div role="status" aria-live="polite" style="background: var(--bg-raised); padding: var(--space-5); border-radius: var(--radius-sm); border: 1px solid var(--border-default);">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.65rem; flex-wrap: wrap; gap: 0.5rem;">
                <span id="current-stage-title" style="font-weight: 500; font-size: 0.9375rem; color: var(--text-primary); font-family: var(--font-serif);">
                    {initial_desc_text}
                </span>
                <span style="font-family: var(--font-mono); font-size: var(--text-sm); color: var(--accent); font-weight: 600;">
                    <span id="completed-stage-count">0</span> OF 11 STAGES RESOLVED (<span id="percentage-label">5%</span>)
                </span>
            </div>
            <div class="meter" style="height: 6px; margin-bottom: 0.65rem; background: var(--bg-overlay); border-radius: var(--radius-xs); overflow: hidden;">
                <div class="meter-fill high" id="progress-fill" style="width: 5%; height: 100%; background: linear-gradient(90deg, var(--accent), var(--info)); border-radius: var(--radius-xs); transition: width var(--duration-slow) var(--ease-standard);"></div>
            </div>
            <div style="display: flex; justify-content: space-between; gap: var(--space-2); flex-wrap: wrap; font-family: var(--font-mono); font-size: var(--text-xs); color: var(--text-tertiary);">
                <span>S00: AUTH GATE</span>
                <span>S03: PARSE</span>
                <span>S06: ARCH DOMAINS</span>
                <span>S08: GRAPH/QUIZ</span>
                <span>S10: TELEMETRY</span>
            </div>
        </div>
    </div>

    <!-- Main Grid: Timeline Centerpiece with Live Stage Activity & Collapsible Technical Log -->
    <div style="display: grid; grid-template-columns: 1fr; gap: 2rem; align-items: start;">
        
        <!-- Backtrace Narrative Timeline Centerpiece -->
        <div class="stratum-card">
            <div class="card-header" style="margin-bottom: 1.5rem;">
                <div>
                    <h2 style="font-size: 1.35rem; font-weight: 500; margin-bottom: 0.2rem;">Architectural Analysis Steps</h2>
                    <p style="font-size: 0.8125rem; color: var(--text-tertiary); margin: 0;">Step-by-step tier extraction from raw Git commit trees to synthesized architecture report.</p>
                </div>
                <div class="tag">
                    <span class="chip-dot brass"></span>
                    <span>11 TIER SEQUENCE</span>
                </div>
            </div>

            <div class="timeline-spine" style="position: relative;">
                {stages_html}
            </div>
        </div>

        <!-- Live Stage Activity & Collapsible Diagnostics Drawer -->
        <div class="stratum-card" style="padding: 1.25rem 1.5rem;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem; border-bottom: 1px solid var(--hairline-soft); padding-bottom: 0.75rem;">
                <div style="display: flex; align-items: center; gap: 0.65rem;">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--brass)" stroke-width="2">
                        <polyline points="4 17 10 11 4 5"></polyline>
                        <line x1="12" y1="19" x2="20" y2="19"></line>
                    </svg>
                    <h3 style="font-size: 1.05rem; font-weight: 600; margin: 0; color: var(--text-primary);">Live Event Stream Log</h3>
                </div>
                <div style="display: flex; align-items: center; gap: 0.5rem;">
                    <span class="chip-dot teal"></span>
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--teal); font-weight: 600;">STREAM ACTIVE</span>
                </div>
            </div>

            <!-- Plain-language stage progress stream -->
            <div id="plain-activity-log" style="max-height: 280px; overflow-y: auto; margin-bottom: 1rem;">
                <!-- Real-time readable stage items rendered dynamically -->
            </div>

            <!-- Technical Raw Log (Default Collapsed) -->
            <details id="technical-log-drawer" style="cursor: pointer; margin-top: 1rem; border-top: 1px solid var(--hairline-soft); padding-top: 0.75rem;">
                <summary style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); user-select: none; display: inline-flex; align-items: center; gap: 0.35rem; transition: color 120ms ease;">
                    <span>&gt; Show technical log</span>
                </summary>
                <div style="margin-top: 0.75rem; cursor: default;">
                    <div id="sse-terminal-log" style="background: var(--ink); border: 1px solid var(--hairline); border-radius: 4px; padding: 1rem; height: 160px; overflow-y: auto; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; line-height: 1.5; margin-bottom: 0.75rem;">
                        <!-- Raw SSE telemetry entries appended here -->
                    </div>
                </div>
            </details>

            <div style="display: flex; justify-content: space-between; align-items: center; font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); border-top: 1px solid var(--hairline-soft); padding-top: 0.75rem; flex-wrap: wrap; gap: 0.5rem;">
                <span>CHANNEL: <strong>/api/analyses/{job_id}/events</strong></span>
                <span>DOCKET: <strong>JOB-{job_id}</strong></span>
                <span>TENANT SECURITY: <strong style="color: var(--teal);">IDOR VERIFIED</strong></span>
            </div>
        </div>

    </div>
    """
    return page_shell(
        f"Architecture Report: {repo_name} (In Progress)",
        content,
        current_user=current_user,
        active_route=f"/progress/{job_id}",
        billing_status=billing_status,
        extra_scripts=extra_scripts,
    )


def _parse_report_markdown(raw_markdown: str) -> Dict[str, Any]:
    """Parse synthesized markdown into structured sections while preserving full content fidelity."""
    if not raw_markdown:
        return {}
    
    result = {
        "title": "",
        "synthesized_at": "",
        "overview": {},
        "domain_distribution": [],
        "confidence_calibration": "",
        "milestones": [],
        "raw_markdown": raw_markdown
    }
    
    # Title and timestamp
    t_match = re.search(r"^#\s+Architectural Reverse-Engineering Report:\s*`?([^`\n]+)`?", raw_markdown, re.MULTILINE)
    if t_match:
        result["title"] = t_match.group(1).strip()
    
    time_match = re.search(r"\*Synthesized at:\s*([^*]+)\*", raw_markdown)
    if time_match:
        result["synthesized_at"] = time_match.group(1).strip()

    # Executive Overview key facts
    lang_m = re.search(r"\*\*Primary Language\*\*:\s*`?([^`\n]+)`?", raw_markdown)
    files_m = re.search(r"\*\*Total Analyzed Files\*\*:\s*`?(\d+)`?", raw_markdown)
    domains_m = re.search(r"\*\*Domain Categories\*\*:\s*`?(\d+)`?", raw_markdown)
    entry_m = re.search(r"\*\*Entry Point Files\*\*:\s*`?([^`\n]+)`?", raw_markdown)
    cyclic_m = re.search(r"\*\*(?:Cyclic Core Components|Circular Dependency Components)\*\*:\s*`?(\d+)`?", raw_markdown)
    isolated_m = re.search(r"\*\*Isolated / Support Files\*\*:\s*`?(\d+)`?", raw_markdown)

    result["overview"] = {
        "primary_language": lang_m.group(1).strip() if lang_m else "Unknown",
        "total_files": int(files_m.group(1)) if files_m else 0,
        "total_domains": int(domains_m.group(1)) if domains_m else 0,
        "entry_points": [e.strip() for e in entry_m.group(1).split(",") if e.strip() and e.strip() != "None"] if entry_m else [],
        "cyclic_files": int(cyclic_m.group(1)) if cyclic_m else 0,
        "isolated_files": int(isolated_m.group(1)) if isolated_m else 0,
    }

    # Domain Distribution Table
    domain_rows = re.findall(r"\|\s*`([^`]+)`\s*\|\s*(\d+)\s*\|\s*([\d.]+%)\s*\|", raw_markdown)
    for dom, cnt, pct in domain_rows:
        result["domain_distribution"].append({
            "domain": dom.strip(),
            "count": int(cnt),
            "percentage": pct.strip()
        })

    # Confidence Calibration Section
    calib_section = re.search(r"## 2\. (?:Sequence Reasoning & Confidence Calibration|Build Order & Confidence Scoring)\s*\n([\s\S]*?)(?=\n## 3\.|\Z)", raw_markdown)
    if calib_section:
        result["confidence_calibration"] = calib_section.group(1).strip()

    # Milestones Extraction
    milestones_section = re.search(r"## 3\. Step-by-Step Architectural Milestones\s*\n([\s\S]*)$", raw_markdown)
    if milestones_section:
        m_text = milestones_section.group(1)
        raw_milestones = re.split(r"\n(?=###\s+Milestone\s+\d+:)", m_text)
        for raw_m in raw_milestones:
            raw_m = raw_m.strip()
            if not raw_m.startswith("### Milestone"):
                continue
            
            h_match = re.match(r"###\s+Milestone\s+(\d+):\s*(.+)", raw_m)
            if not h_match:
                continue
            
            m_tier = int(h_match.group(1))
            m_title_raw = h_match.group(2).strip()
            m_title = re.sub(r"\s*\(Tier\s+\d+\)$", "", m_title_raw)

            badge_m = re.search(r"\*\*\[([^\]]+)\]\*\*\s*--\s*\*(.+?)\*", raw_m)
            confidence_badge = badge_m.group(1).strip() if badge_m else ""
            architectural_role = badge_m.group(2).strip() if badge_m else ""

            is_cyclic = "*[CYCLIC CORE]*" in raw_m or "*[CIRCULAR DEPENDENCY]*" in raw_m
            is_isolated = "*[ISOLATED COMPONENT]*" in raw_m

            overview_m = re.search(r"\*\*Overview:\*\*\s*(.+?)(?=\n\n\*\*|\n\*\*|\Z)", raw_m, re.DOTALL)
            overview = overview_m.group(1).strip() if overview_m else ""

            domain_comp_m = re.search(r"\*\*Domain Composition:\*\*\s*(.+?)(?=\n\n|\n\*\*|\Z)", raw_m)
            domain_composition = domain_comp_m.group(1).strip() if domain_comp_m else ""

            files_section_m = re.search(r"\*\*Included Files(?:\s*\(\d+\))?:\*\*\s*\n((?:-\s*`[^`]+`\s*\n?)+)", raw_m)
            included_files = []
            if files_section_m:
                included_files = re.findall(r"-\s*`([^`]+)`", files_section_m.group(1))

            symbols_m = re.search(r"\*\*Key Exported Symbols:\*\*\s*`([^`]+)`", raw_m)
            exported_symbols = [s.strip() for s in symbols_m.group(1).split(",") if s.strip()] if symbols_m else []

            citations_m = re.search(r"\*\*Deep-Dive Semantic Citations:\*\*\s*\n((?:-\s*.+\n?)+)", raw_m)
            citations = []
            if citations_m:
                citations = [line.strip().lstrip("- ") for line in citations_m.group(1).strip().split("\n") if line.strip()]

            pedagogical_m = re.search(r"\*\*Pedagogical Notes:\*\*\s*\n((?:-\s*.+\n?)+)", raw_m)
            pedagogical_notes = []
            if pedagogical_m:
                pedagogical_notes = [line.strip().lstrip("- ") for line in pedagogical_m.group(1).strip().split("\n") if line.strip()]

            gotchas_m = re.search(r"> \*\*Implementation Gotchas:\*\*\s*\n((?:>\s*-\s*.+\n?)+)", raw_m)
            gotchas = []
            if gotchas_m:
                gotchas = [line.strip().lstrip("> - ").strip() for line in gotchas_m.group(1).strip().split("\n") if line.strip()]

            result["milestones"].append({
                "tier": m_tier,
                "title": m_title,
                "confidence_badge": confidence_badge,
                "architectural_role": architectural_role,
                "is_cyclic": is_cyclic,
                "is_isolated": is_isolated,
                "overview": overview,
                "domain_composition": domain_composition,
                "included_files": included_files,
                "exported_symbols": exported_symbols,
                "citations": citations,
                "pedagogical_notes": pedagogical_notes,
                "gotchas": gotchas,
                "raw_block": raw_m
            })

    return result


def _render_confidence_badge_with_tooltip(
    badge_text: str,
    dominant_conf: Optional[str] = None,
) -> str:
    """
    Renders an accessible confidence badge with an interactive info icon (ⓘ) and tooltip
    explaining the underlying Layer 6 Stage C sequence scoring logic.
    """
    clean_badge = sanitize_text(badge_text) if badge_text else "HIGH CONFIDENCE"
    upper_badge = clean_badge.upper()

    if "HIGH" in upper_badge:
        level = "high"
        badge_cls = "badge-teal"
        level_title = "HIGH CONFIDENCE"
        level_desc = "Reconstructed with high certainty using a clear, verified chain of imports and commit history."
    elif "MEDIUM" in upper_badge:
        level = "medium"
        badge_cls = "badge-amber"
        level_title = "MEDIUM CONFIDENCE"
        level_desc = "Ordering derived using a standard ordering pattern (config, then database, then core logic, then endpoints, then tests) or LLM tie-breaking due to identical or absent commit timestamps."
    else:
        level = "low"
        badge_cls = "badge-brass"
        level_title = "LOW CONFIDENCE"
        level_desc = "Ordering is an educated structural estimate due to cyclic co-dependencies (circular imports), isolated standalone files, or reduced history confidence."

    return f"""<div class="tooltip-container" style="display: inline-flex; align-items: center; position: relative;"><span class="badge {badge_cls}">{clean_badge}</span><button type="button" class="info-icon-btn" aria-label="Confidence scoring explanation" title="Confidence scoring explanation" onclick="event.stopPropagation();">ⓘ</button><div class="confidence-tooltip" role="tooltip"><div style="font-weight: 600; color: var(--text-primary); margin-bottom: 0.25rem; display: flex; align-items: center; justify-content: space-between;"><span>Sequence Confidence</span><span class="badge {badge_cls}" style="font-size: 0.58rem; padding: 0.1rem 0.35rem;">{level_title}</span></div><div style="color: var(--text-secondary); font-size: 0.72rem; margin-bottom: 0.35rem; line-height: 1.4;">{level_desc}</div><div style="border-top: 1px solid var(--hairline-soft); padding-top: 0.35rem; font-size: 0.6875rem; color: var(--text-tertiary); line-height: 1.4;"><div>&bull; <strong style="color: var(--teal);">High:</strong> Verified imports and commit history</div><div>&bull; <strong style="color: var(--amber);">Medium:</strong> Estimated from common code patterns</div><div>&bull; <strong style="color: var(--crimson);">Low:</strong> Circular dependencies, standalone files, or unclear history</div></div></div></div>"""


def _render_confidence_info_icon(level: str = "high") -> str:
    """Renders a standalone info icon (ⓘ) with confidence scoring tooltip."""
    lvl = (level or "high").lower()
    if lvl == "high":
        badge_cls = "badge-teal"
        level_title = "HIGH CONFIDENCE"
        level_desc = "Reconstructed with high certainty using a clear, verified chain of imports and commit history."
    elif lvl == "medium":
        badge_cls = "badge-amber"
        level_title = "MEDIUM CONFIDENCE"
        level_desc = "Ordering derived using a standard ordering pattern (config, then database, then core logic, then endpoints, then tests) or LLM tie-breaking due to identical or absent commit timestamps."
    else:
        badge_cls = "badge-brass"
        level_title = "LOW CONFIDENCE"
        level_desc = "Ordering is an educated structural estimate due to cyclic co-dependencies (circular imports), isolated standalone files, or reduced history confidence."

    return f"""<div class="tooltip-container" style="display: inline-flex; align-items: center; position: relative;"><button type="button" class="info-icon-btn" aria-label="Confidence scoring explanation" title="Confidence scoring explanation" onclick="event.stopPropagation();">ⓘ</button><div class="confidence-tooltip" role="tooltip"><div style="font-weight: 600; color: var(--text-primary); margin-bottom: 0.25rem; display: flex; align-items: center; justify-content: space-between;"><span>Sequence Confidence</span><span class="badge {badge_cls}" style="font-size: 0.58rem; padding: 0.1rem 0.35rem;">{level_title}</span></div><div style="color: var(--text-secondary); font-size: 0.72rem; margin-bottom: 0.35rem; line-height: 1.4;">{level_desc}</div><div style="border-top: 1px solid var(--hairline-soft); padding-top: 0.35rem; font-size: 0.6875rem; color: var(--text-tertiary); line-height: 1.4;"><div>&bull; <strong style="color: var(--teal);">High:</strong> Verified imports and commit history</div><div>&bull; <strong style="color: var(--amber);">Medium:</strong> Estimated from common code patterns</div><div>&bull; <strong style="color: var(--crimson);">Low:</strong> Circular dependencies, standalone files, or unclear history</div></div></div></div>"""


def _truncate_path_middle(path: str, max_len: int = 28) -> str:
    """
    Truncates a file path from the middle with '...' so both the repo root prefix
    and the filename tail remain visible and identifiable.
    """
    if not path or len(path) <= max_len:
        return path
    if max_len <= 3:
        return path[:max_len]
    available = max_len - 3
    head_len = available // 2
    tail_len = available - head_len
    return f"{path[:head_len]}...{path[-tail_len:]}"


def _render_grouped_fill_chips(
    blanked_functions: List[Dict[str, Any]],
    fallback_reason: Optional[str] = None,
) -> str:
    """Renders Fill the Blanks target function chips grouped by class/module with auto-collapsing for large lists."""
    if not blanked_functions:
        reason_text = html.escape(fallback_reason or "File contains no function bodies to blank.")
        return f'<span style="font-size: 0.75rem; color: var(--text-tertiary); font-style: italic;">{reason_text}</span>'

    total_count = len(blanked_functions)
    should_collapse = total_count > 15

    group_order: List[str] = []
    groups: Dict[str, Dict[str, Any]] = {}

    for bf in blanked_functions:
        class_name = bf.get("class_name") or ""
        group_key = class_name if class_name else "__toplevel__"
        if group_key not in groups:
            groups[group_key] = {
                "class_name": class_name,
                "is_class": bool(class_name),
                "items": [],
            }
            group_order.append(group_key)
        groups[group_key]["items"].append(bf)

    html_parts = []
    for key in group_order:
        g = groups[key]
        count = len(g["items"])
        group_title = f"class {html.escape(g['class_name'])}" if g["is_class"] else "Top-level Functions"
        count_label = f"{count} {'method' if count == 1 else 'methods'}" if g["is_class"] else f"{count} {'function' if count == 1 else 'functions'}"
        icon = "🏛️" if g["is_class"] else "📁"

        chips_html = "".join([
            f'<span class="mono" title="{html.escape(bf.get("full_name", bf.get("name", "")))}()" style="display: inline-flex; align-items: center; gap: 0.3rem; padding: 0.15rem 0.45rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 3px; font-size: 0.72rem; color: var(--teal);">🧩 {html.escape(bf.get("name", ""))}</span> '
            for bf in g["items"]
        ])

        open_attr = "" if should_collapse else " open"
        html_parts.append(
            f'<details{open_attr} class="fill-chip-group" style="margin-bottom: 0.4rem; background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; padding: 0.35rem 0.6rem;">'
            f'<summary style="cursor: pointer; font-family: \'IBM Plex Mono\', monospace; font-size: 0.72rem; font-weight: 600; color: var(--text-secondary); user-select: none; display: flex; align-items: center; justify-content: space-between;">'
            f'<span>{icon} {group_title} <span style="opacity: 0.7; font-weight: normal; font-size: 0.6875rem;">({count_label})</span></span>'
            f'<span style="font-size: 0.65rem; color: var(--text-tertiary);">▾</span>'
            f'</summary>'
            f'<div style="display: flex; flex-wrap: wrap; gap: 0.35rem; margin-top: 0.4rem; padding-top: 0.35rem; border-top: 1px solid var(--hairline-soft);">{chips_html}</div>'
            f'</details>'
        )

    return "".join(html_parts)


def _render_server_diff_html(
    verification: Optional[Dict[str, Any]],
    is_verified: Optional[bool] = None,
    err_msg: Optional[str] = None,
    grading_method: Optional[str] = None,
    grading_details: Optional[Dict[str, Any]] = None,
) -> str:
    """Renders server-side HTML for a structural verification diff with tiered grading badge."""
    if not verification:
        return ""

    if is_verified is None:
        is_verified = verification.get("structurally_verified", False) or verification.get("is_verified", False)
    if err_msg is None:
        err_msg = verification.get("error_message") or verification.get("error") or verification.get("grading_error")
    if grading_method is None:
        grading_method = verification.get("grading_method", "structural_only")

    present_syms = verification.get("present_symbols", verification.get("present", []))
    missing_syms = verification.get("missing_symbols", verification.get("missing", []))
    extra_syms = verification.get("extra_symbols", verification.get("extra", []))

    # Tier Badge formatting
    if grading_method == "real_tests":
        tier_tag = '<span class="badge badge-teal" style="font-size: 0.65rem; letter-spacing: 0.04em;">TIER 1 // REAL REPO TEST SUITE</span>'
    elif grading_method == "expected_output":
        tier_tag = '<span class="badge badge-amber" style="font-size: 0.65rem; letter-spacing: 0.04em;">TIER 2 // EXPECTED OUTPUT</span>'
    elif grading_method == "fill_the_blanks":
        tier_tag = '<span class="badge badge-teal" style="font-size: 0.65rem; letter-spacing: 0.04em;">TIER 3 // FILL THE BLANKS (SCOPED EVALUATION)</span>'
    else:
        tier_tag = '<span class="badge badge-brass" style="font-size: 0.65rem; letter-spacing: 0.04em;">TIER 3 // Structure Comparison</span>'

    if is_verified:
        banner = f"""
        <div class="diff-banner success" style="background: rgba(45, 212, 191, 0.12); border: 1px solid var(--teal-border); color: var(--teal); padding: 0.65rem 0.85rem; border-radius: 4px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; margin-bottom: 0.65rem; display: flex; justify-content: space-between; align-items: center; gap: 0.4rem; flex-wrap: wrap;">
            <div style="display: flex; align-items: center; gap: 0.4rem;">
                <span>✓</span> VERIFIED: Milestone requirements fulfilled
            </div>
            {tier_tag}
        </div>
        """
    else:
        banner = f"""
        <div class="diff-banner failure" style="background: rgba(244, 63, 94, 0.12); border: 1px solid rgba(244, 63, 94, 0.35); color: var(--crimson); padding: 0.65rem 0.85rem; border-radius: 4px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; margin-bottom: 0.65rem; display: flex; justify-content: space-between; align-items: center; gap: 0.4rem; flex-wrap: wrap;">
            <div style="display: flex; align-items: center; gap: 0.4rem;">
                <span>⚠</span> VERIFICATION GAPS: Requirements not yet satisfied
            </div>
            {tier_tag}
        </div>
        """

    err_html = f"""<div style="color: var(--crimson); font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; margin-bottom: 0.5rem; background: rgba(244,63,94,0.08); padding: 0.5rem; border-radius: 3px;">{sanitize_text(err_msg)}</div>""" if err_msg else ""

    # Check for Fill the Blanks grading results specially
    blank_details = verification.get("blank_details", [])
    if grading_method == "fill_the_blanks" or blank_details or "blanked_evaluated" in verification:
        blanked_count = verification.get("blanked_evaluated", len(blank_details))
        implemented_count = verification.get("implemented_count", sum(1 for b in blank_details if b.get("status") == "implemented"))
        implemented_pills = ""
        stub_pills = ""
        for b in blank_details:
            name = sanitize_text(b.get("name", "function"))
            if b.get("status") == "implemented":
                implemented_pills += f"""<span style="display: inline-flex; align-items: center; gap: 0.3rem; background: rgba(45, 212, 191, 0.12); border: 1px solid var(--teal-border); color: var(--teal); padding: 0.2rem 0.5rem; border-radius: 3px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem;">✓ {name}() <span style="opacity: 0.75; font-size: 0.6875rem;">(implemented)</span></span> """
            else:
                reason = sanitize_text(b.get("reason", "unimplemented stub"))
                stub_pills += f"""<span style="display: inline-flex; align-items: center; gap: 0.3rem; background: rgba(244, 63, 94, 0.12); border: 1px solid rgba(244, 63, 94, 0.35); color: var(--crimson); padding: 0.2rem 0.5rem; border-radius: 3px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem;">✗ {name}() <span style="opacity: 0.75; font-size: 0.6875rem;">({reason})</span></span> """

        is_all_done = (implemented_count == blanked_count and blanked_count > 0)
        fill_summary = f"{implemented_count}/{blanked_count} functions completed" + (" ✓" if is_all_done else "")
        fill_sections_html = f"""<div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); margin-bottom: 0.4rem;">Scoped blanks evaluated: <strong>{implemented_count} / {blanked_count}</strong> completed.</div>"""
        if implemented_pills:
            fill_sections_html += f"""
            <details class="matched-symbols-collapse" style="background: var(--panel); border: 1px solid var(--teal-border); border-radius: 4px; padding: 0.45rem 0.75rem; margin-bottom: 0.4rem;">
                <summary style="cursor: pointer; font-family: 'IBM Plex Mono', monospace; font-size: 0.72rem; font-weight: 600; color: var(--teal); display: flex; align-items: center; justify-content: space-between; user-select: none;">
                    <span>IMPLEMENTED BLANKS ({fill_summary}):</span>
                    <span style="font-size: 0.6875rem; opacity: 0.85; font-weight: normal;">View list ▾</span>
                </summary>
                <div style="display: flex; flex-wrap: wrap; gap: 0.35rem; margin-top: 0.5rem; padding-top: 0.4rem; border-top: 1px solid var(--hairline-soft);">
                    {implemented_pills}
                </div>
            </details>
            """
        if stub_pills:
            fill_sections_html += f"""
            <div style="background: rgba(244, 63, 94, 0.06); border: 1px solid rgba(244, 63, 94, 0.25); border-radius: 4px; padding: 0.45rem 0.75rem; margin-bottom: 0.4rem;">
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--crimson); font-weight: 600; margin-bottom: 0.35rem;">UNIMPLEMENTED / STUB BLANKS:</div>
                <div style="display: flex; flex-wrap: wrap; gap: 0.35rem;">{stub_pills}</div>
            </div>
            """
        return f"""
        {banner}
        {err_html}
        <div style="display: flex; flex-direction: column; gap: 0.5rem; margin-top: 0.5rem;">
            {fill_sections_html}
        </div>
        """

    present_pills = ""
    for s in present_syms:
        mat = s.get("matched", {}) or s.get("expected", {})
        name = sanitize_text(mat.get("name", ""))
        kind = sanitize_text(mat.get("kind", "symbol"))
        raw_args = mat.get("args", [])
        safe_args = [sanitize_text(arg) for arg in raw_args] if isinstance(raw_args, list) else []
        args_str = f"({', '.join(safe_args)})" if safe_args else ""
        present_pills += f"""<span style="display: inline-flex; align-items: center; gap: 0.3rem; background: rgba(45, 212, 191, 0.12); border: 1px solid var(--teal-border); color: var(--teal); padding: 0.2rem 0.5rem; border-radius: 3px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem;">✓ {name}{args_str} <span style="opacity: 0.75; font-size: 0.6875rem;">({kind})</span></span> """

    missing_pills = ""
    for s in missing_syms:
        name = sanitize_text(s.get("name", "") if isinstance(s, dict) else str(s))
        kind = sanitize_text(s.get("kind", "required") if isinstance(s, dict) else "required")
        missing_pills += f"""<span style="display: inline-flex; align-items: center; gap: 0.3rem; background: rgba(244, 63, 94, 0.12); border: 1px solid rgba(244, 63, 94, 0.35); color: var(--crimson); padding: 0.2rem 0.5rem; border-radius: 3px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem;">✗ {name} <span style="opacity: 0.75; font-size: 0.6875rem;">({kind})</span></span> """

    extra_pills = ""
    for s in extra_syms:
        name = sanitize_text(s.get("name", "") if isinstance(s, dict) else str(s))
        kind = sanitize_text(s.get("kind", "extra") if isinstance(s, dict) else "extra")
        extra_pills += f"""<span style="display: inline-flex; align-items: center; gap: 0.3rem; background: var(--panel-raised); border: 1px solid var(--hairline); color: var(--text-secondary); padding: 0.2rem 0.5rem; border-radius: 3px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem;">+ {name} <span style="opacity: 0.75; font-size: 0.6875rem;">({kind})</span></span> """

    total_expected = len(present_syms) + len(missing_syms)
    is_all_matched = (len(missing_syms) == 0 and total_expected > 0)
    matched_summary_str = f"{len(present_syms)}/{total_expected} symbols matched" + (" ✓" if is_all_matched else "") if total_expected > 0 else f"{len(present_syms)} matched"

    sections_html = ""
    if present_pills:
        sections_html += f"""
        <details class="matched-symbols-collapse" style="background: var(--panel); border: 1px solid var(--teal-border); border-radius: 4px; padding: 0.45rem 0.75rem; margin-bottom: 0.4rem;">
            <summary style="cursor: pointer; font-family: 'IBM Plex Mono', monospace; font-size: 0.72rem; font-weight: 600; color: var(--teal); display: flex; align-items: center; justify-content: space-between; user-select: none;">
                <span>PRESENT &amp; MATCHED SYMBOLS ({matched_summary_str}):</span>
                <span style="font-size: 0.6875rem; opacity: 0.85; font-weight: normal;">View list ▾</span>
            </summary>
            <div style="display: flex; flex-wrap: wrap; gap: 0.35rem; margin-top: 0.5rem; padding-top: 0.4rem; border-top: 1px solid var(--hairline-soft);">
                {present_pills}
            </div>
        </details>
        """
    if missing_pills:
        sections_html += f"""
        <div style="background: rgba(244, 63, 94, 0.06); border: 1px solid rgba(244, 63, 94, 0.25); border-radius: 4px; padding: 0.45rem 0.75rem; margin-bottom: 0.4rem;">
            <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--crimson); font-weight: 600; margin-bottom: 0.35rem;">MISSING EXPECTED SYMBOLS ({len(missing_syms)}):</div>
            <div style="display: flex; flex-wrap: wrap; gap: 0.35rem;">{missing_pills}</div>
        </div>
        """
    if extra_pills:
        sections_html += f"""
        <div style="background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; padding: 0.45rem 0.75rem; margin-bottom: 0.4rem;">
            <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); font-weight: 600; margin-bottom: 0.35rem;">EXTRA / AUXILIARY SYMBOLS ({len(extra_syms)}):</div>
            <div style="display: flex; flex-wrap: wrap; gap: 0.35rem;">{extra_pills}</div>
        </div>
        """

    return f"""
    {banner}
    {err_html}
    <div style="display: flex; flex-direction: column; gap: 0.5rem; margin-top: 0.5rem;">
        {sections_html}
    </div>
    """


def _render_server_console_html(attempt: Optional[Any]) -> str:
    """Renders server-side HTML for previous execution run output."""
    if not attempt or attempt.last_run_at is None:
        return ""

    exit_code = attempt.last_run_exit_code if attempt.last_run_exit_code is not None else 0
    is_success = (exit_code == 0)
    stdout = attempt.last_run_stdout or ""
    stderr = attempt.last_run_stderr or ""

    exit_badge_cls = "badge-teal" if is_success else "badge-crimson"
    exit_badge_text = f"EXIT {exit_code}"

    content = ""
    if stdout:
        content += f'<div style="color: var(--text-code); white-space: pre-wrap; word-break: break-all; margin-bottom: 0.5rem;">{html.escape(stdout)}</div>'
    if stderr:
        content += f'<div style="color: var(--crimson); white-space: pre-wrap; word-break: break-all; margin-top: 0.25rem;">{html.escape(stderr)}</div>'
    if not stdout and not stderr:
        content = '<div style="color: var(--text-tertiary); font-style: italic;">(Process completed with no output)</div>'

    last_run_str = attempt.last_run_at.strftime("%H:%M:%S") if hasattr(attempt.last_run_at, "strftime") else ""
    time_badge = f'<span class="tag" style="font-size: 0.65rem;">{last_run_str}</span>' if last_run_str else ""
    dot_color = "teal" if is_success else "crimson"

    return f"""
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; border-bottom: 1px solid var(--hairline); padding-bottom: 0.4rem;">
        <div style="display: flex; align-items: center; gap: 0.5rem;">
            <span class="chip-dot {dot_color}"></span>
            <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.72rem; font-weight: 600; color: var(--text-primary); text-transform: uppercase;">Execution Console</span>
            <span class="badge {exit_badge_cls}" style="font-size: 0.65rem;">{exit_badge_text}</span>
            {time_badge}
        </div>
        <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.65rem; color: var(--text-tertiary);">UNMETERED PLAYGROUND</span>
    </div>
    <pre style="background: var(--bg-code); padding: 0.75rem; border-radius: 3px; border: 1px solid var(--hairline-soft); font-family: 'IBM Plex Mono', monospace; font-size: 0.78rem; line-height: 1.45; overflow-x: auto; margin: 0;"><code>{content}</code></pre>
    """


def report_view(
    job: Any,
    raw_markdown: str,
    graph_data: Optional[Dict[str, Any]],
    quiz_data: Optional[Dict[str, Any]],
    current_user: Optional[UserModel] = None,
    billing_status: Optional[Dict[str, Any]] = None,
    attempts_by_tier: Optional[Dict[int, Any]] = None,
    file_contents: Optional[Dict[str, str]] = None,
    redacted_files: Optional[Set[str]] = None,
) -> str:
    """
    Render the Archival Dossier Report View.
    Structured into modular visual sections with interactive SVG dependency graph diagram,
    milestone sequence spine, in-app code editor workspace, and live structural verification.
    """
    try:
        job_id = int(job.id if hasattr(job, "id") else (job.get("id", 0) if isinstance(job, dict) else 0))
    except (ValueError, TypeError, AttributeError):
        job_id = 0
    repo_url = sanitize_text(getattr(job, "repo_url", "") if hasattr(job, "repo_url") else (job.get("repo_url", "") if isinstance(job, dict) else ""))
    raw_repo_name = getattr(job, "repo_name", None) if hasattr(job, "repo_name") else (job.get("repo_name") if isinstance(job, dict) else None)
    repo_name = sanitize_text(raw_repo_name or (repo_url.rstrip("/").split("/")[-1] if "/" in repo_url else repo_url))
    raw_created_at = getattr(job, "created_at", None) if hasattr(job, "created_at") else (job.get("created_at") if isinstance(job, dict) else None)
    created_at = sanitize_text(raw_created_at.strftime("%Y-%m-%d %H:%M:%S UTC") if hasattr(raw_created_at, "strftime") else str(raw_created_at or ""))
    exec_time = getattr(job, "execution_time_seconds", None) if hasattr(job, "execution_time_seconds") else (job.get("execution_time_seconds") if isinstance(job, dict) else None)
    duration = f"{exec_time:.1f}s" if exec_time else "Completed"
    raw_run_id = getattr(job, "run_id", None) if hasattr(job, "run_id") else (job.get("run_id") if isinstance(job, dict) else None)
    run_id = sanitize_text(raw_run_id or f"run_{job_id}")

    parsed_md = _parse_report_markdown(raw_markdown)
    overview_data = parsed_md.get("overview", {})
    domain_dist = parsed_md.get("domain_distribution", [])
    milestones_data = parsed_md.get("milestones", [])
    safe_markdown_html = render_safe_markdown(raw_markdown)
    narration_src = get_narration_source(job=job, raw_markdown=raw_markdown, graph_data=graph_data)
    narration_label = get_narration_label(narration_src)

    is_showcase = bool(getattr(job, "is_showcase", False) if hasattr(job, "is_showcase") else (job.get("is_showcase", False) if isinstance(job, dict) else False))

    # Evaluation of Sandbox and Public Demo configuration
    sandbox_enabled = piston_health_monitor.is_sandbox_enabled()
    demo_video_url = os.getenv("DEMO_VIDEO_URL", "")

    if is_showcase:
        showcase_banner_html = """
        <div id="showcase-banner" class="stratum-card" style="background: rgba(45, 212, 191, 0.08); border: 1px solid var(--teal); border-left: 4px solid var(--teal); padding: 1rem 1.25rem; margin-bottom: 1.5rem; border-radius: 4px;">
            <div style="font-size: 0.875rem; line-height: 1.5; color: var(--text-primary); font-weight: 600;">
                View-only showcase
            </div>
        </div>
        """
        sandbox_banner_html = ""
    elif not sandbox_enabled:
        video_link_html = (
            f' <a href="{html.escape(demo_video_url)}" target="_blank" rel="noopener noreferrer" style="color: var(--teal); font-weight: 600; text-decoration: underline;">Watch the video</a>'
            if demo_video_url
            else ""
        )
        showcase_banner_html = ""
        sandbox_banner_html = f"""
        <div id="sandbox-disabled-banner" class="stratum-card" style="background: rgba(245, 158, 11, 0.08); border: 1px solid var(--amber); border-left: 4px solid var(--amber); padding: 1rem 1.25rem; margin-bottom: 1.5rem; border-radius: 4px;">
            <div style="font-size: 0.875rem; line-height: 1.5; color: var(--text-primary);">
                {SANDBOX_DISABLED_BANNER_TEXT}{video_link_html}
            </div>
        </div>
        """
    else:
        showcase_banner_html = ""
        sandbox_banner_html = ""

    # Graph stats
    nodes = graph_data.get("nodes", []) if graph_data else []
    edges = graph_data.get("edges", []) if graph_data else []
    node_count = len(nodes)
    edge_count = len(edges)

    # -------------------------------------------------------------
    # 1. Executive Architecture Stratum (KPI Bento Grid & Callouts)
    # -------------------------------------------------------------
    primary_lang = sanitize_text(overview_data.get("primary_language", "Python")).upper()
    total_files = overview_data.get("total_files", node_count or len(nodes))
    entry_points = overview_data.get("entry_points", [])
    cyclic_count = overview_data.get("cyclic_files", 0)
    isolated_count = overview_data.get("isolated_files", 0)
    total_tiers = len(set(n.get("tier", 0) for n in nodes)) if nodes else (len(milestones_data) or 1)

    # Build node domain mapping from graph nodes
    node_domain_map: Dict[str, str] = {}
    for n in nodes:
        nid = n.get("id") or n.get("path") or n.get("name")
        if nid:
            node_domain_map[str(nid)] = str(n.get("domain", n.get("type", ""))).lower()

    app_entry_points: List[str] = []
    test_entry_points: List[str] = []
    for ep in entry_points:
        dom = node_domain_map.get(ep, "")
        ep_lower = ep.lower()
        if dom in ("tests", "benchmarks") or "/test" in ep_lower or "test_" in ep_lower or "_test." in ep_lower or "tests." in ep_lower or "bench" in ep_lower:
            test_entry_points.append(ep)
        else:
            app_entry_points.append(ep)

    app_chips_html = ""
    for ep in app_entry_points:
        safe_ep = sanitize_text(ep)
        app_chips_html += f"""
        <div class="entry-chip" onclick="switchReportTab('graph'); setTimeout(function() {{ selectDagNode('{safe_ep}'); }}, 50);" role="button" tabindex="0" title="Inspect application entry point in dependency graph" style="cursor: pointer; display: flex; align-items: center; justify-content: space-between;">
            <div style="display: flex; align-items: center; gap: 0.4rem; overflow: hidden;">
                <span class="entry-chip-arrow">
                    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color: var(--teal); pointer-events: none;">
                        <polygon points="5 3 19 12 5 21 5 3"></polygon>
                    </svg>
                </span>
                <span class="mono" style="font-size: 0.75rem; color: var(--text-primary); text-overflow: ellipsis; overflow: hidden; white-space: nowrap;">{safe_ep}</span>
            </div>
            <span class="badge badge-teal" style="font-size: 0.58rem; padding: 0.05rem 0.3rem; flex-shrink: 0;">MAIN/APP</span>
        </div>
        """
    if not app_chips_html:
        app_chips_html = '<span style="font-size: 0.75rem; color: var(--text-tertiary); font-style: italic;">No application entry points detected</span>'

    test_chips_html = ""
    for ep in test_entry_points:
        safe_ep = sanitize_text(ep)
        badge_lbl = "BENCHMARK" if "bench" in safe_ep.lower() else "TEST RUNNER"
        test_chips_html += f"""
        <div class="entry-chip" onclick="switchReportTab('graph'); setTimeout(function() {{ selectDagNode('{safe_ep}'); }}, 50);" role="button" tabindex="0" title="Inspect test/benchmark runner in dependency graph" style="cursor: pointer; display: flex; align-items: center; justify-content: space-between;">
            <div style="display: flex; align-items: center; gap: 0.4rem; overflow: hidden;">
                <span class="entry-chip-arrow">
                    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color: var(--brass); pointer-events: none;">
                        <polygon points="5 3 19 12 5 21 5 3"></polygon>
                    </svg>
                </span>
                <span class="mono" style="font-size: 0.75rem; color: var(--text-primary); text-overflow: ellipsis; overflow: hidden; white-space: nowrap;">{safe_ep}</span>
            </div>
            <span class="badge badge-brass" style="font-size: 0.58rem; padding: 0.05rem 0.3rem; flex-shrink: 0;">{badge_lbl}</span>
        </div>
        """

    if test_entry_points:
        test_section_html = f"""
        <div style="border-top: 1px solid var(--hairline-soft); padding-top: 0.65rem; margin-top: 0.65rem;">
            <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.35rem;">
                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; font-weight: 600; color: var(--brass); text-transform: uppercase; letter-spacing: 0.04em;">
                    Test &amp; Benchmark Runners ({len(test_entry_points)})
                </span>
            </div>
            <div style="display: flex; flex-direction: column; gap: 0.35rem;">
                {test_chips_html}
            </div>
        </div>
        """
    else:
        test_section_html = ""

    entry_tray_body_html = f"""
    <div style="margin-bottom: 0.5rem;">
        <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.35rem;">
            <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; font-weight: 600; color: var(--teal); text-transform: uppercase; letter-spacing: 0.04em;">
                Application Entry Targets ({len(app_entry_points)})
            </span>
        </div>
        <div style="display: flex; flex-direction: column; gap: 0.35rem;">
            {app_chips_html}
        </div>
    </div>
    {test_section_html}
    """ if entry_points else '<span style="font-size: 0.8125rem; color: var(--text-tertiary);">No distinct external entry points detected</span>'

    entry_kpi_sub = f"{len(app_entry_points)} App &bull; {len(test_entry_points)} Test/Tools" if entry_points else "0 App &bull; 0 Test/Tools"

    # Domain Distribution Bars
    domain_bars_html = ""
    for d in domain_dist:
        raw_d_name = str(d.get("domain", "")).lower()
        d_name = sanitize_text(d["domain"]).upper()
        d_count = d["count"]
        d_pct = sanitize_text(d["percentage"])
        pct_val = float(d["percentage"].replace("%", "")) if "%" in d["percentage"] else 0
        d_color = DOMAIN_HEX_COLORS.get(raw_d_name, "#9CA3AF")
        domain_bars_html += f"""
        <div style="margin-bottom: 0.85rem;">
            <div style="display: flex; justify-content: space-between; font-size: 0.75rem; font-family: 'IBM Plex Mono', monospace; margin-bottom: 0.25rem;">
                <span style="color: var(--text-primary); font-weight: 600; display: flex; align-items: center; gap: 0.4rem;">
                    <span style="display: inline-block; width: 7px; height: 7px; border-radius: 2px; background: {d_color}; flex-shrink: 0;"></span>
                    {d_name}
                </span>
                <span style="color: var(--text-secondary);">{d_count} files ({d_pct})</span>
            </div>
            <div style="height: 6px; background: var(--panel-raised); border-radius: 3px; overflow: hidden; border: 1px solid var(--hairline-soft);">
                <div style="width: {pct_val}%; height: 100%; background: {d_color}; border-radius: 3px;"></div>
            </div>
        </div>
        """

    # Confidence Calibration Callout
    calib_raw = parsed_md.get("confidence_calibration", "")
    calib_html = ""
    if calib_raw:
        calib_html = f"""
        <div style="background: var(--panel-raised); border: 1px solid var(--hairline); border-left: 3px solid var(--teal); border-radius: 4px; padding: 1rem 1.25rem; margin-top: 1.25rem;">
            <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.35rem;">
                <div style="display: flex; align-items: center; gap: 0.5rem;">
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color: var(--teal);">
                        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path>
                    </svg>
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; color: var(--teal); text-transform: uppercase; letter-spacing: 0.05em;">
                        Build Order &amp; Confidence Scoring
                    </span>
                </div>
                {_render_confidence_info_icon("high")}
            </div>
            <div style="font-size: 0.8125rem; color: var(--text-secondary); line-height: 1.55;">
                {render_safe_markdown(calib_raw)}
            </div>
        </div>
        """

    # Sequence Confidence Calculation for Overview KPI Bento Grid
    conf_summary = graph_data.get("confidence_summary") if graph_data else None
    total_nodes_count = len(nodes)
    if conf_summary and isinstance(conf_summary, dict):
        h_pct = conf_summary.get("high_pct", 0.0)
        m_pct = conf_summary.get("medium_pct", 0.0)
        l_pct = conf_summary.get("low_pct", 0.0)
        h_disp = int(h_pct) if isinstance(h_pct, (int, float)) and h_pct == int(h_pct) else h_pct
        m_disp = int(m_pct) if isinstance(m_pct, (int, float)) and m_pct == int(m_pct) else m_pct
        l_disp = int(l_pct) if isinstance(l_pct, (int, float)) and l_pct == int(l_pct) else l_pct
        if h_pct >= 50:
            overall_conf_label = f"HIGH ({h_disp}%)"
            overall_conf_val = "high"
            overall_conf_color = "var(--teal)"
        elif h_pct + m_pct >= 50:
            overall_conf_label = f"MEDIUM ({m_disp}%)"
            overall_conf_val = "medium"
            overall_conf_color = "var(--amber)"
        else:
            overall_conf_label = f"Share of files with low confidence: {l_disp}%"
            overall_conf_val = "low"
            overall_conf_color = "var(--brass)"
        conf_sub_text = f"{h_disp}% High &bull; {m_disp}% Med"
    elif total_nodes_count > 0:
        h_nodes = sum(1 for n in nodes if str(n.get("confidence", "")).lower() == "high")
        m_nodes = sum(1 for n in nodes if str(n.get("confidence", "")).lower() == "medium")
        l_nodes = sum(1 for n in nodes if str(n.get("confidence", "")).lower() == "low")
        h_pct = round((h_nodes / total_nodes_count) * 100)
        m_pct = round((m_nodes / total_nodes_count) * 100)
        l_pct = round((l_nodes / total_nodes_count) * 100)
        if h_pct >= 50:
            overall_conf_label = f"HIGH ({h_pct}%)"
            overall_conf_val = "high"
            overall_conf_color = "var(--teal)"
        elif h_pct + m_pct >= 50:
            overall_conf_label = f"MEDIUM ({m_pct}%)"
            overall_conf_val = "medium"
            overall_conf_color = "var(--amber)"
        else:
            overall_conf_label = f"Share of files with low confidence: {l_pct}%"
            overall_conf_val = "low"
            overall_conf_color = "var(--brass)"
        conf_sub_text = "estimated from graph nodes"
    elif milestones_data:
        all_confs = [m.get("confidence_badge", "") for m in milestones_data]
        h_count = sum(1 for c in all_confs if "HIGH" in c.upper())
        m_count = sum(1 for c in all_confs if "MEDIUM" in c.upper())
        tot = len(all_confs) or 1
        h_pct = round((h_count / tot) * 100)
        if h_pct >= 50:
            overall_conf_label = f"HIGH ({h_pct}%)"
            overall_conf_val = "high"
            overall_conf_color = "var(--teal)"
        else:
            overall_conf_label = "MEDIUM"
            overall_conf_val = "medium"
            overall_conf_color = "var(--amber)"
        conf_sub_text = "Milestone Calibration"
    else:
        overall_conf_label = "HIGH"
        overall_conf_val = "high"
        overall_conf_color = "var(--teal)"
        conf_sub_text = "Verified Structure"

    overview_section_html = f"""
    <div class="stratum-card" id="section-overview" style="margin-bottom: 2rem;">
        <div class="card-header">
            <div>
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                    Section 01 // Codebase Overview
                </div>
                <h2 style="font-size: 1.45rem; font-weight: 500; margin-top: 0.15rem;">Codebase Architecture Overview</h2>
            </div>
            <div style="display: flex; align-items: center; gap: 0.5rem;">
                <span class="chip"><span class="chip-dot teal"></span> Verified Invariants</span>
                <span class="chip">{total_files} Files</span>
            </div>
        </div>

        <!-- 7-Card KPI Bento Grid -->
        <div class="kpi-grid" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(135px, 1fr)); gap: 0.75rem; margin: 1.25rem 0;">
            <div class="kpi-card">
                <div class="kpi-label">PRIMARY LANGUAGE</div>
                <div class="kpi-value" style="color: var(--brass);">{primary_lang}</div>
                <div class="kpi-sub">Syntax Parser</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">TOTAL ANALYZED FILES</div>
                <div class="kpi-value" style="color: var(--text-primary);">{total_files}</div>
                <div class="kpi-sub">Analyzed Code Files</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">DEPENDENCY DEPTH</div>
                <div class="kpi-value" style="color: var(--teal);">{total_tiers} Tiers</div>
                <div class="kpi-sub">Bottom-Up Build Sequence</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label" style="display: flex; align-items: center; justify-content: space-between;">
                    <span>CONFIDENCE SCORE</span>
                    {_render_confidence_info_icon(overall_conf_val)}
                </div>
                <div class="kpi-value" style="color: {overall_conf_color}; font-size: 1.15rem;">{overall_conf_label}</div>
                <div class="kpi-sub">{conf_sub_text}</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">ENTRY POINTS</div>
                <div class="kpi-value" style="color: var(--amber);">{len(entry_points)}</div>
                <div class="kpi-sub">{entry_kpi_sub}</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">GRAPH DEPENDENCIES</div>
                <div class="kpi-value" style="color: var(--text-primary);">{edge_count}</div>
                <div class="kpi-sub">File &amp; Function Connections</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">SUBSYSTEM DOMAINS</div>
                <div class="kpi-value" style="color: var(--brass);">{len(domain_dist)}</div>
                <div class="kpi-sub">Categorized Tiers</div>
            </div>
        </div>

        <!-- Invariant Pull-Quote Memo Callout -->
        <div class="dossier-pullquote" style="margin: 1.25rem 0; padding: 1.15rem 1.35rem; background: var(--panel); border: 1px solid var(--hairline); border-left: 3px solid var(--brass); border-radius: 4px;">
            <div style="font-family: 'Newsreader', Georgia, serif; font-style: italic; font-size: 1.05rem; color: var(--text-primary); line-height: 1.5; margin-bottom: 0.4rem;">
                &ldquo;Files are ordered from foundational building blocks up to the code that depends on them, based on how the code actually imports and calls into itself.&rdquo;
            </div>
            <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary);">
                Verified Architecture Summary &bull; STANDALONE FILES: {isolated_count} &bull; CIRCULAR DEPENDENCIES: {cyclic_count}
            </div>
        </div>

        <!-- Two Column Breakdown: Entry Points Tray & Domain Distribution -->
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 1.25rem; margin-top: 1.25rem;">
            <!-- Entry Points Tray -->
            <div style="background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; padding: 1.15rem;">
                <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.75rem;">
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 0.05em;">
                        Execution Entry Targets ({len(entry_points)})
                    </span>
                    <span class="chip" style="font-size: 0.625rem;">ROOT TIERS</span>
                </div>
                {entry_tray_body_html}
            </div>

            <!-- Domain Distribution -->
            <div style="background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; padding: 1.15rem;">
                <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.75rem;">
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 0.05em;">
                        Subsystem Breakdown
                    </span>
                    <span class="chip" style="font-size: 0.625rem;">{len(domain_dist)} DOMAINS</span>
                </div>
                {domain_bars_html}
            </div>
        </div>

        {calib_html}
    </div>
    """

    # -------------------------------------------------------------
    # 2. Visual Topological Dependency Graph (SVG Interactive DAG)
    # -------------------------------------------------------------
    graph_section_html = ""
    if nodes:
        # Group nodes by tier
        tiers: Dict[int, List[Dict[str, Any]]] = {}
        for n in nodes:
            t = n.get("tier", 0)
            tiers.setdefault(t, []).append(n)

        sorted_tiers = sorted(tiers.keys())
        col_width = 230
        col_gap = 50
        col_step = col_width + col_gap
        padding_x = 40
        padding_y = 60
        node_h = 68
        node_v_step = 88
        max_tier_len = max(len(v) for v in tiers.values()) if tiers else 1

        svg_width = max(940, padding_x * 2 + len(sorted_tiers) * col_step)
        svg_height = max(460, padding_y + max_tier_len * node_v_step + 40)

        node_positions: Dict[str, Dict[str, Any]] = {}
        svg_columns_html = ""
        svg_nodes_html = ""

        # Layout nodes & tier columns
        for t_idx, t_val in enumerate(sorted_tiers):
            col_x = padding_x + t_idx * col_step
            tier_nodes = tiers[t_val]
            
            # Column header
            svg_columns_html += f"""
            <g class="dag-column" transform="translate({col_x}, 0)">
                <rect x="0" y="16" width="{col_width}" height="28" rx="4" fill="var(--panel-raised)" stroke="var(--hairline)" />
                <text x="12" y="34" fill="var(--brass)" font-family="'IBM Plex Mono', monospace" font-size="11" font-weight="600">TIER {t_val}</text>
                <text x="{col_width - 12}" y="34" fill="var(--text-tertiary)" font-family="'IBM Plex Mono', monospace" font-size="10" text-anchor="end">{len(tier_nodes)} nodes</text>
                <line x1="{col_width // 2}" y1="48" x2="{col_width // 2}" y2="{svg_height - 20}" stroke="var(--hairline-soft)" stroke-dasharray="3,3" opacity="0.4" />
            </g>
            """

            for n_idx, node in enumerate(tier_nodes):
                node_y = padding_y + n_idx * node_v_step
                node_id = str(node.get("id", ""))
                node_positions[node_id] = {
                    "x": col_x,
                    "y": node_y,
                    "w": col_width,
                    "h": node_h,
                    "tier": t_val,
                    "node": node
                }

                raw_label = str(node.get("label", node.get("id", "")))
                raw_path = str(node.get("path", node.get("id", "")))
                raw_domain = str(node.get("domain", node.get("type", "core"))).upper()

                domain_color_map = {
                    "core": ("#3B82F6", "Core application code"),
                    "backend": ("#10B981", "Backend & API services"),
                    "frontend": ("#8B5CF6", "UI & client components"),
                    "database": ("#F59E0B", "Database & data models"),
                    "tests": ("#6B7280", "Test files & suites"),
                    "config": ("#EC4899", "Configuration & setup"),
                    "docs": ("#14B8A6", "Documentation assets"),
                    "build": ("#F97316", "Build & bundling scripts"),
                    "devops": ("#6366F1", "DevOps & CI/CD workflows"),
                    "examples": ("#84CC16", "Examples & tutorials"),
                    "uncategorized": ("#9CA3AF", "General modules"),
                }
                node_color = node.get("color") or domain_color_map.get(raw_domain.lower(), ("var(--brass)", ""))[0]

                node_label = sanitize_text(raw_label)
                full_node_path = sanitize_text(raw_path)
                node_path = sanitize_text(_truncate_path_middle(raw_path, 28))
                node_domain = sanitize_text(raw_domain[:7])
                confidence = sanitize_text(str(node.get("confidence", "high"))).lower()
                conf_color = "var(--teal)" if confidence == "high" else ("var(--amber)" if confidence == "medium" else "var(--brass)")
                exports = node.get("exports", [])
                exports_count = len(exports) if isinstance(exports, list) else 0

                safe_node_id = sanitize_text(node_id).replace("/", "_").replace(".", "_")

                svg_nodes_html += f"""
                <g class="dag-node" id="dag-node-{safe_node_id}" data-node-id="{sanitize_text(node_id)}" data-tier="{t_val}" data-domain="{node_domain}" title="{full_node_path}" onclick="selectDagNode(this.dataset.nodeId)" onmouseenter="hoverDagNode(this.dataset.nodeId)" onmouseleave="unhoverDagNode()" transform="translate({col_x}, {node_y})" style="cursor: pointer; transition: all 150ms ease;">
                    <title>{full_node_path}</title>
                    <rect width="{col_width}" height="{node_h}" rx="6" fill="var(--panel)" stroke="var(--hairline)" class="dag-node-box" />
                    <!-- Confidence Indicator Dot -->
                    <circle cx="16" cy="20" r="4" fill="{conf_color}" />
                    <!-- Node Label -->
                    <text x="28" y="24" fill="var(--text-primary)" font-family="'IBM Plex Mono', monospace" font-size="12" font-weight="600">{node_label}</text>
                    <!-- Domain Badge -->
                    <rect x="{col_width - 62}" y="10" width="50" height="18" rx="3" fill="var(--panel-raised)" stroke="{node_color}" stroke-opacity="0.4" />
                    <text x="{col_width - 37}" y="22" fill="{node_color}" font-family="'IBM Plex Mono', monospace" font-size="9" font-weight="600" text-anchor="middle">{node_domain}</text>
                    <!-- File Path Subtitle -->
                    <text x="16" y="44" fill="var(--text-tertiary)" font-family="'IBM Plex Mono', monospace" font-size="10" title="{full_node_path}"><title>{full_node_path}</title>{node_path}</text>
                    <!-- Exports / Invariant count -->
                    <text x="16" y="58" fill="var(--text-secondary)" font-family="'IBM Plex Mono', monospace" font-size="9.5">{exports_count} exports &bull; Tier {t_val}</text>
                </g>
                """

        # Layout Edges with Smooth Bezier Curves
        svg_edges_html = ""
        for edge in edges:
            src_id = str(edge.get("source", ""))
            tgt_id = str(edge.get("target", ""))
            if src_id in node_positions and tgt_id in node_positions:
                src = node_positions[src_id]
                tgt = node_positions[tgt_id]

                if tgt["x"] >= src["x"]:
                    start_x = src["x"] + src["w"]
                    start_y = src["y"] + src["h"] / 2
                    end_x = tgt["x"]
                    end_y = tgt["y"] + tgt["h"] / 2
                    dx = max(30.0, (end_x - start_x) * 0.5)
                    d = f"M {start_x:.1f} {start_y:.1f} C {start_x + dx:.1f} {start_y:.1f}, {end_x - dx:.1f} {end_y:.1f}, {end_x:.1f} {end_y:.1f}"
                else:
                    # Backward/Cyclic edge
                    start_x = src["x"]
                    start_y = src["y"] + src["h"] / 2
                    end_x = tgt["x"] + tgt["w"]
                    end_y = tgt["y"] + tgt["h"] / 2
                    d = f"M {start_x:.1f} {start_y:.1f} C {start_x - 40:.1f} {start_y - 40:.1f}, {end_x + 40:.1f} {end_y - 40:.1f}, {end_x:.1f} {end_y:.1f}"

                svg_edges_html += f"""
                <path class="dag-edge" data-source="{sanitize_text(src_id)}" data-target="{sanitize_text(tgt_id)}" d="{d}" fill="none" stroke="var(--hairline-strong)" stroke-width="1.5" marker-end="url(#dag-arrow)" opacity="0.45" style="transition: all 150ms ease;" />
                """

        # Tabular nodes catalog for secondary accessibility view
        catalog_rows_html = ""
        for n in nodes:
            n_label = sanitize_text(n.get("label", n.get("id", "")))
            n_path = sanitize_text(n.get("path", n.get("id", "")))
            n_tier = sanitize_text(str(n.get("tier", "—")))
            n_domain = sanitize_text(n.get("domain", n.get("type", "module"))).upper()
            n_exports = n.get("exports", [])
            n_exports_str = ", ".join(n_exports[:6]) if isinstance(n_exports, list) and n_exports else (str(n_exports) if n_exports else "None")
            n_conf = sanitize_text(str(n.get("confidence", "high"))).lower()
            dot_cls = "teal" if n_conf == "high" else ("amber" if n_conf == "medium" else "crimson")

            catalog_rows_html += f"""
            <tr style="cursor: pointer;" data-node-id="{sanitize_text(n.get('id', ''))}" onclick="selectDagNode(this.dataset.nodeId)">
                <td>
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                        <span class="chip-dot {dot_cls}"></span>
                        <span class="mono" style="font-weight: 600; color: var(--text-primary);">{n_label}</span>
                    </div>
                    <div class="mono" style="font-size: 0.6875rem; color: var(--text-tertiary);">{n_path}</div>
                </td>
                <td><span class="tag">Tier {n_tier}</span></td>
                <td><span class="chip">{n_domain}</span></td>
                <td class="mono" style="font-size: 0.75rem; color: var(--text-secondary);">{sanitize_text(n_exports_str)}</td>
            </tr>
            """

        # Distinct Domain and Confidence Tag Extraction for Dynamic Legend
        domain_color_defs = DOMAIN_COLOR_DEFS

        confidence_legend_defs = {
            "high": ("var(--teal)", "high confidence (clear structure or history)"),
            "medium": ("var(--amber)", "medium confidence (estimated pattern)"),
            "low": ("var(--crimson)", "low confidence (cyclic / isolated)"),
        }

        # Dynamic extraction: only include tags actually present in the current graph
        used_domains: Dict[str, tuple[str, str]] = {}
        used_confidences: Dict[str, tuple[str, str]] = {}

        for n in nodes:
            raw_dom = str(n.get("domain", n.get("type", "core"))).lower()
            if raw_dom not in used_domains:
                d_color = n.get("color") or domain_color_defs.get(raw_dom, ("#9CA3AF", f"{raw_dom} code"))[0]
                d_desc = domain_color_defs.get(raw_dom, (d_color, f"{raw_dom} files"))[1]
                used_domains[raw_dom] = (d_color, d_desc)

            raw_c = str(n.get("confidence", "high")).lower()
            if raw_c not in used_confidences and raw_c in confidence_legend_defs:
                used_confidences[raw_c] = confidence_legend_defs[raw_c]

        if not used_domains:
            used_domains["core"] = domain_color_defs["core"]
        if not used_confidences:
            used_confidences["high"] = confidence_legend_defs["high"]

        legend_domain_chips = ""
        for dom_key, (dom_color, dom_desc) in used_domains.items():
            dom_tag = sanitize_text(dom_key.upper())
            safe_desc = sanitize_text(dom_desc)
            legend_domain_chips += f"""
            <div class="legend-chip" title="{dom_tag}: {safe_desc}">
                <span style="display: inline-block; width: 8px; height: 8px; border-radius: 2px; background: {dom_color}; flex-shrink: 0;"></span>
                <span style="font-weight: 600; color: var(--text-primary);">{dom_tag}</span>
                <span style="color: var(--text-tertiary); font-family: 'IBM Plex Sans', sans-serif; font-size: 0.72rem;">= {safe_desc}</span>
            </div>
            """

        legend_confidence_chips = ""
        for conf_key in ["high", "medium", "low"]:
            if conf_key in used_confidences:
                conf_color, conf_desc = used_confidences[conf_key]
                conf_lbl = sanitize_text(conf_key.capitalize())
                safe_desc = sanitize_text(conf_desc)
                legend_confidence_chips += f"""
                <div class="legend-chip" title="{conf_lbl} Confidence: {safe_desc}">
                    <span style="display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: {conf_color}; flex-shrink: 0;"></span>
                    <span style="font-weight: 600; color: var(--text-primary);">{conf_lbl}</span>
                    <span style="color: var(--text-tertiary); font-family: 'IBM Plex Sans', sans-serif; font-size: 0.72rem;">= {safe_desc}</span>
                </div>
                """

        graph_section_html = f"""
        <div class="stratum-card" id="section-graph" style="margin-bottom: 2rem;">
            <div class="card-header">
                <div>
                    <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                        Section 02 // Dependency Roadmap
                    </div>
                    <h2 style="font-size: 1.45rem; font-weight: 500; margin-top: 0.15rem;">Architecture &amp; Dependency Graph</h2>
                </div>
                <div style="display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;">
                    <span class="chip"><span class="chip-dot teal"></span> {node_count} Nodes</span>
                    <span class="chip">{edge_count} Dependencies</span>
                </div>
            </div>

            <p style="color: var(--text-secondary); font-size: 0.85rem; margin-bottom: 1rem; line-height: 1.5;">
                Built from analyzing the code's structure and how files import each other. Each box is a file, arranged left-to-right from foundational code to code that depends on it.
            </p>

            <!-- Graph Interactive Toolbar -->
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.75rem; margin-bottom: 0.85rem; padding: 0.65rem 0.85rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 4px;">
                <div style="display: flex; align-items: center; gap: 0.5rem; flex: 1; min-width: 200px;">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color: var(--text-tertiary);">
                        <circle cx="11" cy="11" r="8"></circle>
                        <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
                    </svg>
                    <input type="text" id="dag-search-input" placeholder="Search node or file..." oninput="filterDagNodes(this.value)" style="background: transparent; border: none; color: var(--text-primary); font-family: 'IBM Plex Sans', sans-serif; font-size: 0.8125rem; outline: none; width: 100%;" />
                </div>
                <div style="display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;">
                    <button type="button" class="btn btn-sm btn-secondary" onclick="toggleDagLegend()" id="toggle-legend-btn" title="Toggle Graph Legend">
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>
                        Legend
                    </button>
                    <button type="button" class="btn btn-sm btn-secondary" onclick="resetDagZoom()" title="Reset Graph View">
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"></path><path d="M3 3v5h5"></path></svg>
                        Reset
                    </button>
                    <button type="button" class="btn btn-sm btn-secondary" onclick="toggleGraphViewMode()" id="toggle-view-btn">
                        Table Catalog
                    </button>
                    <button type="button" class="btn btn-sm btn-secondary" onclick="toggleGraphFullscreen()" id="dag-fullscreen-btn" title="Toggle Fullscreen">
                        ⛶ Maximize
                    </button>
                </div>
            </div>

            <!-- Graph Legend Strip / Panel -->
            <div id="dag-legend-panel" style="margin-bottom: 0.85rem; padding: 0.65rem 0.85rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 4px; display: flex; flex-direction: column; gap: 0.45rem; font-size: 0.75rem;">
                <div id="dag-legend-content" style="display: flex; flex-direction: column; gap: 0.4rem;">
                    <!-- Domain tags row -->
                    <div style="display: flex; align-items: center; flex-wrap: wrap; gap: 0.4rem;">
                        <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.65rem; font-weight: 600; color: var(--text-tertiary); text-transform: uppercase; margin-right: 0.2rem;">Node Domains:</span>
                        {legend_domain_chips}
                    </div>
                    <!-- Confidence indicators row -->
                    <div style="display: flex; align-items: center; flex-wrap: wrap; gap: 0.4rem; border-top: 1px solid var(--hairline-soft); padding-top: 0.35rem;">
                        <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.65rem; font-weight: 600; color: var(--text-tertiary); text-transform: uppercase; margin-right: 0.2rem;">Confidence:</span>
                        {legend_confidence_chips}
                    </div>
                </div>
            </div>

            <!-- Visual SVG DAG Canvas Container -->
            <div id="dag-visual-container" style="background: var(--ink); border: 1px solid var(--hairline); border-radius: 4px; overflow: auto; position: relative; max-height: 520px;">
                <svg id="dag-svg" width="{svg_width}" height="{svg_height}" viewBox="0 0 {svg_width} {svg_height}" style="display: block; min-width: {svg_width}px;">
                    <defs>
                        <marker id="dag-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                            <path d="M 0 1.5 L 8 5 L 0 8.5 z" fill="var(--brass)" opacity="0.8" />
                        </marker>
                        <marker id="dag-arrow-active" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                            <path d="M 0 1 L 9 5 L 0 9 z" fill="var(--teal)" />
                        </marker>
                    </defs>
                    <!-- Tier Columns -->
                    {svg_columns_html}
                    <!-- Connecting Edges -->
                    <g id="dag-edges-layer">
                        {svg_edges_html}
                    </g>
                    <!-- Nodes -->
                    <g id="dag-nodes-layer">
                        {svg_nodes_html}
                    </g>
                </svg>
            </div>

            <!-- Tabular Node Catalog (Collapsible / Toggleable) -->
            <div id="dag-table-container" style="display: none; background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; overflow-x: auto; max-height: 480px;">
                <table style="width: 100%; border-collapse: collapse;">
                    <thead>
                        <tr>
                            <th>Module / File</th>
                            <th>Tier</th>
                            <th>Domain</th>
                            <th>Exported Invariants</th>
                        </tr>
                    </thead>
                    <tbody>
                        {catalog_rows_html}
                    </tbody>
                </table>
            </div>

            <!-- Interactive Node Inspector Drawer -->
            <div id="dag-node-inspector" style="display: none; margin-top: 1rem; padding: 1rem 1.25rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 4px;">
                <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.5rem;">
                    <div>
                        <div style="display: flex; align-items: center; gap: 0.5rem;">
                            <span id="inspect-dot" class="chip-dot teal"></span>
                            <span id="inspect-label" class="mono" style="font-weight: 600; font-size: 0.95rem; color: var(--text-primary);">Node Name</span>
                            <span id="inspect-tier" class="tag">Tier 0</span>
                            <span id="inspect-domain" class="chip">CORE</span>
                        </div>
                        <div id="inspect-path" class="mono" style="font-size: 0.75rem; color: var(--text-tertiary); margin-top: 0.2rem;">src/path</div>
                    </div>
                    <button type="button" class="btn btn-sm btn-secondary" onclick="closeDagInspector()">Close</button>
                </div>
                <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 1rem; margin-top: 0.75rem;">
                    <div>
                        <div style="font-size: 0.6875rem; font-family: 'IBM Plex Mono', monospace; color: var(--text-tertiary); margin-bottom: 0.25rem;">EXPORTED SYMBOLS</div>
                        <div id="inspect-exports" class="mono" style="font-size: 0.75rem; color: var(--text-secondary); background: var(--panel); padding: 0.5rem; border-radius: 3px; border: 1px solid var(--hairline-soft);">None</div>
                    </div>
                    <div>
                        <div style="font-size: 0.6875rem; font-family: 'IBM Plex Mono', monospace; color: var(--text-tertiary); margin-bottom: 0.25rem;">CONNECTED DEPENDENCIES</div>
                        <div id="inspect-deps" class="mono" style="font-size: 0.75rem; color: var(--text-secondary); background: var(--panel); padding: 0.5rem; border-radius: 3px; border: 1px solid var(--hairline-soft);">None</div>
                    </div>
                </div>
            </div>
        </div>
        """

    # -------------------------------------------------------------
    # 3. Step-by-Step Architectural Milestones Timeline Spine & In-App Code Editor
    # -------------------------------------------------------------
    milestones_spine_html = ""
    all_fill_files_map: Dict[int, List[Dict[str, Any]]] = {}
    if milestones_data:
        items_html = ""
        for m in milestones_data:
            try:
                m_tier = int(m.get("tier", 0))
            except (ValueError, TypeError):
                m_tier = 0
            m_num_str = f"{m_tier:02d}"
            m_title = sanitize_text(m.get("title", ""))
            m_role = sanitize_text(m.get("architectural_role", ""))
            m_summary = sanitize_text(m.get("overview", ""))
            m_comp = sanitize_text(m.get("domain_composition", ""))
            m_files = m.get("included_files", [])
            m_exports = m.get("exported_symbols", [])
            m_citations = m.get("citations", [])
            m_pedagogical = m.get("pedagogical_notes", [])
            m_gotchas = m.get("gotchas", [])
            m_conf_badge = sanitize_text(m.get("confidence_badge", "HIGH CONFIDENCE"))

            # Confidence Badge color
            conf_badge_cls = "badge-teal" if "HIGH" in m_conf_badge else ("badge-amber" if "MEDIUM" in m_conf_badge else "badge-brass")

            # Milestone Attempt State Persistence
            attempt = attempts_by_tier.get(m_tier) if attempts_by_tier else None
            attempt_status = attempt.status if attempt else "not_started"
            submitted_code = attempt.submitted_code if attempt and attempt.submitted_code else ""
            escaped_code = html.escape(submitted_code)

            # Vessel state and Status Badge styling
            if is_showcase:
                vessel_cls = "milestone-vessel"
                vessel_icon = m_num_str
                status_chip = ""
            elif attempt_status == "structurally_verified":
                vessel_cls = "milestone-vessel verified"
                vessel_icon = "✓"
                status_chip = f'<span id="status-badge-{m_tier}" class="badge badge-teal" style="font-weight: 700;"><span class="chip-dot teal"></span> STRUCTURALLY VERIFIED</span>'
            elif attempt_status == "attempting":
                vessel_cls = "milestone-vessel attempting"
                vessel_icon = m_num_str
                status_chip = f'<span id="status-badge-{m_tier}" class="badge badge-amber" style="font-weight: 700;"><span class="chip-dot amber"></span> ATTEMPTING</span>'
            else:
                vessel_cls = "milestone-vessel not-started"
                vessel_icon = m_num_str
                status_chip = f'<span id="status-badge-{m_tier}" class="badge badge-brass" style="font-weight: 600;"><span class="chip-dot brass"></span> NOT STARTED</span>'

            # Progressive Hint State
            hint_level = attempt.hint_level_revealed if attempt else 0
            impl_revealed = attempt.implementation_revealed if attempt else False
            is_active_attempt = (attempt is not None and attempt.status in ("attempting", "structurally_verified"))

            # Pre-render Hint 1 if revealed
            h1_text = ""
            h1_style = "display: none;"
            if hint_level >= 1:
                try:
                    h1_text = HintEngine.get_hint_1(graph_data or {}, m_tier)
                    h1_style = "display: block;"
                except Exception:
                    h1_text = "Conceptual hint available."
                    h1_style = "display: block;"

            # Pre-render Hint 2 if revealed
            h2_text = ""
            h2_style = "display: none;"
            if hint_level >= 2:
                try:
                    exp_syms = StructuralVerifier.extract_expected_symbols_from_graph(graph_data or {}, m_tier)
                    ver_res = StructuralVerifier().verify(attempt.submitted_code if attempt else "", exp_syms)
                    h2_text = HintEngine.get_hint_2(graph_data or {}, m_tier, missing_symbols=ver_res.get("missing", []))
                    h2_style = "display: block;"
                except Exception:
                    h2_text = "Specific missing contracts and files available."
                    h2_style = "display: block;"

            # Pre-render Reference Implementation if revealed (Part B & C)
            ref_code_rendered = ""
            ref_style = "display: none;"
            if impl_revealed:
                from app.services.file_content_service import FileContentService, SOURCE_NOT_AVAILABLE_MESSAGE
                ref_pieces = []
                if m_files:
                    for f_path in m_files:
                        c = FileContentService.find_matching_file_content(file_contents or {}, f_path)
                        if not c and graph_data and "nodes" in graph_data:
                            for n in graph_data.get("nodes", []):
                                n_path = n.get("path") or n.get("id") or ""
                                if n_path == f_path or n_path.endswith(f_path) or f_path.endswith(n_path):
                                    if n.get("source_code") or n.get("content"):
                                        c = n.get("source_code") or n.get("content")
                                        break
                        if c:
                            ref_pieces.append((f_path, c))

                if ref_pieces:
                    if len(ref_pieces) == 1:
                        ref_code_rendered = html.escape(ref_pieces[0][1])
                    else:
                        ref_code_rendered = html.escape(
                            "\n\n".join(
                                f"# ====================================================================\n"
                                f"# File: {p}\n"
                                f"# ====================================================================\n"
                                f"{c}"
                                for p, c in ref_pieces
                            )
                        )
                else:
                    ref_code_rendered = html.escape(SOURCE_NOT_AVAILABLE_MESSAGE)
                ref_style = "display: block;"

            # Hint button text & state
            if hint_level == 0:
                hint_btn_text = "Request Architectural Hint"
                hint_btn_disabled = ""
            elif hint_level == 1:
                hint_btn_text = "Request Next Hint (Hint 2)"
                hint_btn_disabled = ""
            else:
                hint_btn_text = "Hints Unlocked (2/2)"
                hint_btn_disabled = "disabled"

            hint_btn_display = "display: inline-flex;"
            reveal_btn_display = "display: inline-flex;" if is_active_attempt else "display: none;"
            locked_notice_display = "display: none;"
            reveal_btn_text = "Reference Revealed" if impl_revealed else "Reveal Implementation"

            # Pre-rendered Diff output if attempt has previous submitted code
            diff_initial_display = "display: block;" if (attempt and attempt.submitted_code) else "display: none;"
            diff_rendered_html = ""
            if attempt and attempt.submitted_code:
                try:
                    exp_syms = StructuralVerifier.extract_expected_symbols_from_graph(graph_data or {}, m_tier)
                    ver_res = StructuralVerifier().verify(attempt.submitted_code, exp_syms)
                    diff_rendered_html = _render_server_diff_html(
                        ver_res,
                        is_verified=(attempt_status == "structurally_verified"),
                        err_msg=ver_res.get("error_message"),
                        grading_method=attempt.grading_method if attempt else None,
                    )
                except Exception as e:
                    diff_rendered_html = f'<div style="color: var(--crimson); font-family: \'IBM Plex Mono\', monospace; font-size: 0.75rem;">Verification load error: {html.escape(str(e))}</div>'

            # Pre-rendered Console output if attempt has previous run results
            console_initial_display = "display: block;" if (attempt and attempt.last_run_at is not None) else "display: none;"
            console_rendered_html = _render_server_console_html(attempt)

            # File chips
            files_chips_html = ""
            for f_item in m_files:
                safe_f = sanitize_text(f_item)
                files_chips_html += f"""
                <span class="mono" style="display: inline-flex; align-items: center; gap: 0.3rem; padding: 0.2rem 0.5rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 3px; font-size: 0.75rem; color: var(--text-primary);">
                    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color: var(--brass);">
                        <path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"></path>
                        <polyline points="13 2 13 9 20 9"></polyline>
                    </svg>
                    {safe_f}
                </span>
                """

            # Symbols tags
            symbols_html = ""
            if m_exports:
                symbols_rendered = ", ".join(m_exports[:10])
                symbols_html = f"""
                <div style="margin-top: 0.65rem; font-size: 0.75rem; font-family: 'IBM Plex Mono', monospace; color: var(--text-secondary);">
                    <span style="color: var(--text-tertiary); font-weight: 600;">KEY SYMBOLS:</span> {sanitize_text(symbols_rendered)}
                </div>
                """

            # Expected symbols pills in workspace
            expected_pills_html = ""
            if m_exports:
                for exp_sym in m_exports:
                    safe_sym = sanitize_text(exp_sym)
                    expected_pills_html += f"""<span class="expected-sym-chip" style="display: inline-flex; align-items: center; gap: 0.25rem; background: var(--panel-raised); border: 1px solid var(--hairline); padding: 0.15rem 0.45rem; border-radius: 3px; font-family: 'IBM Plex Mono', monospace; font-size: 0.7rem; color: var(--text-secondary);">&bull; {safe_sym}</span> """
            else:
                expected_pills_html = '<span style="font-size: 0.75rem; color: var(--text-tertiary); font-family: \'IBM Plex Mono\', monospace;">Any milestone module functions/classes</span>'

            # Citations accordion
            citations_html = ""
            if m_citations:
                c_items = "".join(f'<div style="margin-bottom: 0.35rem; color: var(--text-secondary);">&bull; {sanitize_text(c)}</div>' for c in m_citations)
                citations_html = f"""
                <details style="margin-top: 0.65rem;">
                    <summary style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); cursor: pointer; user-select: none;">
                        <span>&gt; Semantic Citations ({len(m_citations)})</span>
                    </summary>
                    <div style="margin-top: 0.4rem; padding: 0.65rem 0.85rem; background: var(--panel-raised); border-left: 2px solid var(--teal); border-radius: 2px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; line-height: 1.45;">
                        {c_items}
                    </div>
                </details>
                """

            # Pedagogical / Gotchas callouts
            notes_html = ""
            if m_pedagogical or m_gotchas:
                p_items = "".join(f'<div style="margin-bottom: 0.25rem;">&bull; {sanitize_text(p)}</div>' for p in m_pedagogical)
                g_items = "".join(f'<div style="margin-bottom: 0.25rem; color: var(--amber);">&bull; {sanitize_text(g)}</div>' for g in m_gotchas)
                notes_html = f"""
                <div style="margin-top: 0.65rem; padding: 0.65rem 0.85rem; background: var(--panel-raised); border: 1px solid var(--hairline-soft); border-radius: 3px; font-size: 0.75rem; color: var(--text-secondary); line-height: 1.45;">
                    {f'<div style="margin-bottom: 0.35rem;"><span style="font-weight: 600; color: var(--text-primary);">Key Architectural Concept:</span> {p_items}</div>' if p_items else ''}
                    {f'<div><span style="font-weight: 600; color: var(--amber);">Implementation Gotcha:</span> {g_items}</div>' if g_items else ''}
                </div>
                """

            # Prepare read-only file contents for "Just Read It" mode (Part B & C)
            read_files_data = []
            from app.services.file_content_service import FileContentService, SOURCE_NOT_AVAILABLE_MESSAGE
            if m_files:
                for idx, f_path in enumerate(m_files):
                    f_content = ""
                    has_real_source = False
                    if file_contents:
                        matched = FileContentService.find_matching_file_content(file_contents, f_path)
                        if matched:
                            f_content = matched
                            has_real_source = True

                    if not f_content and graph_data and "nodes" in graph_data:
                        for n in graph_data.get("nodes", []):
                            n_path = n.get("path") or n.get("id") or ""
                            if n_path == f_path or n_path.endswith(f_path) or f_path.endswith(n_path):
                                if n.get("source_code"):
                                    f_content = n.get("source_code")
                                    has_real_source = True
                                    break
                                elif n.get("content"):
                                    f_content = n.get("content")
                                    has_real_source = True
                                    break

                    if not f_content:
                        f_content = SOURCE_NOT_AVAILABLE_MESSAGE
                        has_real_source = False

                    read_files_data.append({
                        "path": f_path,
                        "filename": f_path.replace("\\", "/").split("/")[-1],
                        "content": f_content,
                        "has_real_source": has_real_source,
                    })
            else:
                read_files_data.append({
                    "path": f"milestone_{m_tier}_implementation.py",
                    "filename": f"milestone_{m_tier}_implementation.py",
                    "content": SOURCE_NOT_AVAILABLE_MESSAGE,
                    "has_real_source": False,
                })

            read_file_tabs_html = ""
            read_file_panes_html = ""
            for f_idx, r_file in enumerate(read_files_data):
                active_cls = "active" if f_idx == 0 else ""
                pane_display = "block" if f_idx == 0 else "none"
                escaped_f_content = html.escape(r_file["content"])
                f_name_safe = sanitize_text(r_file["filename"])
                f_path_safe = sanitize_text(r_file["path"])

                if len(read_files_data) > 1:
                    tab_bg = "var(--panel)" if f_idx == 0 else "transparent"
                    tab_color = "var(--teal)" if f_idx == 0 else "var(--text-secondary)"
                    tab_border = "var(--teal-border)" if f_idx == 0 else "var(--hairline)"
                    read_file_tabs_html += f"""
                    <button type="button" id="read-tab-btn-{m_tier}-{f_idx}" class="read-file-tab-btn {active_cls}" onclick="switchMilestoneReadFile({m_tier}, {f_idx})" title="{f_path_safe}" style="display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.25rem 0.6rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.72rem; border-radius: 3px; border: 1px solid {tab_border}; background: {tab_bg}; color: {tab_color}; cursor: pointer; transition: all 120ms ease;">
                        <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                            <path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"></path>
                            <polyline points="13 2 13 9 20 9"></polyline>
                        </svg>
                        {f_name_safe}
                    </button>
                    """

                norm_path = r_file["path"].replace("\\", "/").strip("/")
                is_redacted = bool(redacted_files and (r_file["path"] in redacted_files or norm_path in redacted_files))
                redaction_notice_html = ""
                if is_redacted:
                    redaction_notice_html = """
                    <div class="redaction-notice-bar" style="display: flex; align-items: center; gap: 0.35rem; padding: 0.35rem 0.85rem; background: rgba(245, 158, 11, 0.08); border: 1px solid var(--amber-border); border-bottom: none; font-family: 'IBM Plex Mono', monospace; font-size: 0.7rem; color: var(--amber);">
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path>
                        </svg>
                        <span>Some values were hidden for security</span>
                    </div>
                    """

                source_tag_label = "READ-ONLY SOURCE" if r_file.get("has_real_source", True) else "source files expired"
                read_file_panes_html += f"""
                <div id="read-file-pane-{m_tier}-{f_idx}" class="read-file-pane" style="display: {pane_display};">
                    <div style="display: flex; justify-content: space-between; align-items: center; background: var(--bg-code-header); padding: 0.4rem 0.85rem; border: 1px solid var(--hairline); border-bottom: none; border-top-left-radius: 4px; border-top-right-radius: 4px; font-family: 'IBM Plex Mono', monospace; font-size: 0.7rem; color: var(--text-tertiary);">
                        <div style="display: flex; align-items: center; gap: 0.4rem;">
                            <span class="chip-dot teal"></span>
                            <span style="color: var(--text-secondary); font-weight: 500;">{f_path_safe}</span>
                        </div>
                        <span class="tag" style="font-size: 0.625rem;">{source_tag_label}</span>
                    </div>
                    {redaction_notice_html}
                    <pre class="read-code-pre" style="background: var(--bg-code); padding: 1rem 1.15rem; border-bottom-left-radius: 4px; border-bottom-right-radius: 4px; border: 1px solid var(--hairline); overflow-x: auto; margin: 0; max-height: 480px; font-family: 'IBM Plex Mono', monospace; font-size: 0.8rem; line-height: 1.5; color: var(--text-code);"><code id="read-code-content-{m_tier}-{f_idx}">{escaped_f_content}</code></pre>
                </div>
                """

            # Prepare Scaffold Data for "Fill the Blanks" mode (Part B & C)
            fill_files_data = []
            has_any_scaffold = False
            for f_idx, r_file in enumerate(read_files_data):
                if not r_file.get("has_real_source", True):
                    fill_files_data.append({
                        "path": r_file["path"],
                        "filename": r_file["filename"],
                        "scaffold_code": r_file["content"],
                        "has_scaffold": False,
                        "blanked_functions": [],
                        "blanked_count": 0,
                        "reason": "The original source for this file isn't available for this job — try re-running the analysis to view the real implementation.",
                    })
                    continue

                norm_path = r_file["path"].replace("\\", "/").strip("/")
                f_is_redacted = bool(redacted_files and (r_file["path"] in redacted_files or norm_path in redacted_files))

                s_res = ScaffoldGenerator.generate_scaffold(
                    code=r_file["content"],
                    language="python",
                    file_path=r_file["path"],
                    is_redacted=f_is_redacted,
                )
                if s_res.get("has_scaffold", False):
                    has_any_scaffold = True
                fill_files_data.append({
                    "path": r_file["path"],
                    "filename": r_file["filename"],
                    "scaffold_code": s_res.get("scaffold_code", r_file["content"]),
                    "has_scaffold": s_res.get("has_scaffold", False),
                    "blanked_functions": s_res.get("blanked_functions", []),
                    "blanked_count": s_res.get("blanked_count", 0),
                    "reason": s_res.get("reason"),
                })

            all_fill_files_map[m_tier] = fill_files_data

            # Check if any reference source file is available for Guess It
            has_any_real_source = any(r.get("has_real_source", False) for r in read_files_data)
            guess_disabled_banner_html = ""
            btn_run_disabled = ""
            btn_submit_disabled = ""
            if not has_any_real_source:
                guess_disabled_banner_html = """
                <div class="guess-disabled-banner" style="margin-bottom: 0.85rem; padding: 0.75rem 1rem; background: rgba(245, 158, 11, 0.08); border-left: 3px solid var(--amber); border-radius: 3px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; line-height: 1.45; color: var(--amber);">
                    <span>⚠️</span> <strong>Guess It Disabled:</strong> Reference source files are not available for this milestone. Try re-running the analysis to view and verify against the real implementation.
                </div>
                """
                # Run Code remains enabled as an unmetered sandbox scratchpad, while Submit Verification requires reference source
                btn_submit_disabled = 'disabled title="Reference source unavailable" style="cursor: not-allowed; opacity: 0.45;"'

            grading_method, _ = GradingEngine().determine_grading_tier(job, m_tier, graph_data or {})
            requires_execution = grading_method in ("real_tests", "expected_output")

            btn_run_fill_disabled = ""
            btn_submit_fill_disabled = ""
            btn_submit_label = "Submit Verification"
            btn_submit_fill_label = "Submit Verification"
            run_note_html = ""
            submit_note_html = ""
            submit_fill_note_html = ""

            if not sandbox_enabled:
                btn_run_disabled = 'disabled title="Run is unavailable on this demo" style="cursor: not-allowed; opacity: 0.5;"'
                btn_run_fill_disabled = 'disabled title="Run is unavailable on this demo" style="cursor: not-allowed; opacity: 0.5;"'
                run_note_html = '<div class="demo-run-note" style="font-family: \'IBM Plex Mono\', monospace; font-size: 0.6875rem; color: var(--text-tertiary); margin-top: 0.25rem;">Run is unavailable on this demo.</div>'
                submit_fill_note_html = '<div class="demo-submit-note" style="font-family: \'IBM Plex Mono\', monospace; font-size: 0.6875rem; color: var(--text-tertiary); margin-top: 0.25rem;">No points are awarded on this demo.</div>'

                if requires_execution:
                    btn_submit_disabled = 'disabled title="Grading this milestone needs code execution, which is off on this demo" style="cursor: not-allowed; opacity: 0.5;"'
                    submit_note_html = '<div class="demo-submit-note" style="font-family: \'IBM Plex Mono\', monospace; font-size: 0.6875rem; color: var(--text-tertiary); margin-top: 0.25rem;">Grading this milestone needs code execution, which is off on this demo.</div>'
                else:
                    btn_submit_label = "Check structure"
                    submit_note_html = '<div class="demo-submit-note" style="font-family: \'IBM Plex Mono\', monospace; font-size: 0.6875rem; color: var(--text-tertiary); margin-top: 0.25rem;">Structure check only. No points are awarded on this demo.</div>'
                    if not has_any_real_source:
                        btn_submit_disabled = 'disabled title="Reference source unavailable" style="cursor: not-allowed; opacity: 0.45;"'


            # Starter signature from real file content (ScaffoldGenerator convention)
            starter_code = ""
            if fill_files_data and fill_files_data[0].get("has_real_source", True):
                starter_code = fill_files_data[0].get("scaffold_code", "")
            active_editor_code = submitted_code if submitted_code else starter_code
            escaped_code = html.escape(active_editor_code)

            # Starter code fallback notice
            starter_notice_display = "display: flex;" if (fill_files_data and not fill_files_data[0].get("has_scaffold", False) and not submitted_code) else "display: none;"
            starter_unavailable_notice_html = f"""
            <div id="starter-unavailable-notice-{m_tier}" class="starter-unavailable-notice" style="{starter_notice_display}align-items: center; gap: 0.4rem; margin-bottom: 0.65rem; padding: 0.6rem 0.85rem; background: rgba(245, 158, 11, 0.08); border-left: 3px solid var(--amber); border-radius: 3px; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary);">
                <span>ℹ️</span> <strong>Starter code isn't available for this file.</strong>
            </div>
            """

            # Guess It Mode: Multi-file picker & Task Instructions
            first_target_file = sanitize_text(m_files[0]) if m_files else f"milestone_{m_tier}.py"
            role_context = sanitize_text(m_role) if m_role else (sanitize_text(m_title) if m_title else f"Milestone {m_tier}")

            guess_file_tabs_html = ""
            for f_idx, g_file in enumerate(m_files):
                active_cls = "active" if f_idx == 0 else ""
                f_path_safe = sanitize_text(g_file)
                f_name_safe = sanitize_text(g_file.replace("\\", "/").split("/")[-1])
                tab_bg = "var(--panel)" if f_idx == 0 else "transparent"
                tab_color = "var(--brass)" if f_idx == 0 else "var(--text-secondary)"
                tab_border = "var(--brass-border)" if f_idx == 0 else "var(--hairline)"
                guess_file_tabs_html += f"""
                <button type="button" id="guess-tab-btn-{m_tier}-{f_idx}" class="guess-file-tab-btn {active_cls}" onclick="switchMilestoneGuessFile({m_tier}, {f_idx}, '{f_path_safe}')" title="{f_path_safe}" style="display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.25rem 0.6rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.72rem; border-radius: 3px; border: 1px solid {tab_border}; background: {tab_bg}; color: {tab_color}; cursor: pointer; transition: all 120ms ease;">
                    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                        <path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"></path>
                        <polyline points="13 2 13 9 20 9"></polyline>
                    </svg>
                    {f_name_safe}
                </button>
                """

            guess_file_picker_container_html = ""
            if len(m_files) > 1:
                guess_file_picker_container_html = f"""
                <div style="display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.75rem; flex-wrap: wrap;">
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; font-weight: 600; color: var(--text-tertiary); text-transform: uppercase; letter-spacing: 0.04em;">Target File:</span>
                    <div id="guess-file-tabs-{m_tier}" style="display: flex; gap: 0.35rem; flex-wrap: wrap;">
                        {guess_file_tabs_html}
                    </div>
                </div>
                """

            # Example Input/Output: ONLY include if real example data exists
            example_io_data = m.get("example_io") or m.get("test_cases") or m.get("examples")
            example_io_html = ""
            if example_io_data:
                if isinstance(example_io_data, list):
                    ex_rendered = "".join(f'<div style="font-family: \'IBM Plex Mono\', monospace; font-size: 0.75rem; background: var(--panel); padding: 0.4rem 0.6rem; border-radius: 3px; border: 1px solid var(--hairline-soft); margin-top: 0.25rem;">{sanitize_text(str(ex))}</div>' for ex in example_io_data)
                elif isinstance(example_io_data, dict):
                    ex_rendered = f'<pre style="font-family: \'IBM Plex Mono\', monospace; font-size: 0.75rem; background: var(--panel); padding: 0.4rem 0.6rem; border-radius: 3px; border: 1px solid var(--hairline-soft); margin-top: 0.25rem; overflow-x: auto;">{sanitize_text(json.dumps(example_io_data, indent=2))}</pre>'
                else:
                    ex_rendered = f'<div style="font-family: \'IBM Plex Mono\', monospace; font-size: 0.75rem; background: var(--panel); padding: 0.4rem 0.6rem; border-radius: 3px; border: 1px solid var(--hairline-soft); margin-top: 0.25rem;">{sanitize_text(str(example_io_data))}</div>'
                example_io_html = f"""
                <div class="brief-example-io-section" style="margin-bottom: 0.65rem;">
                    <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; font-weight: 600; color: var(--text-tertiary); text-transform: uppercase; margin-bottom: 0.2rem;">
                        Example Input / Output:
                    </div>
                    <div style="margin-top: 0.25rem;">
                        {ex_rendered}
                    </div>
                </div>
                """

            # Fill the Blanks Mode: Multi-file picker & Chips
            first_fill_file = fill_files_data[0]
            first_fill_name = sanitize_text(first_fill_file["filename"])
            first_fill_path = sanitize_text(first_fill_file["path"])
            escaped_scaffold_code = html.escape(first_fill_file["scaffold_code"])

            fill_file_tabs_html = ""
            for f_idx, f_file in enumerate(fill_files_data):
                active_cls = "active" if f_idx == 0 else ""
                f_path_safe = sanitize_text(f_file["path"])
                f_name_safe = sanitize_text(f_file["filename"])
                tab_bg = "var(--panel)" if f_idx == 0 else "transparent"
                tab_color = "var(--teal)" if f_idx == 0 else "var(--text-secondary)"
                tab_border = "var(--teal-border)" if f_idx == 0 else "var(--hairline)"
                no_blanks_tag = "" if f_file["has_scaffold"] else ' <span class="tag" style="font-size: 0.55rem; padding: 0 0.2rem;">No blanks</span>'
                fill_file_tabs_html += f"""
                <button type="button" id="fill-tab-btn-{m_tier}-{f_idx}" class="fill-file-tab-btn {active_cls}" onclick="switchMilestoneFillFile({m_tier}, {f_idx}, '{f_path_safe}')" title="{f_path_safe}" style="display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.25rem 0.6rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.72rem; border-radius: 3px; border: 1px solid {tab_border}; background: {tab_bg}; color: {tab_color}; cursor: pointer; transition: all 120ms ease;">
                    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                        <path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"></path>
                        <polyline points="13 2 13 9 20 9"></polyline>
                    </svg>
                    {f_name_safe}{no_blanks_tag}
                </button>
                """

            fill_file_picker_container_html = ""
            if len(fill_files_data) > 1:
                fill_file_picker_container_html = f"""
                <div style="display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.75rem; flex-wrap: wrap;">
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; font-weight: 600; color: var(--text-tertiary); text-transform: uppercase; letter-spacing: 0.04em;">Target File:</span>
                    <div id="fill-file-tabs-{m_tier}" style="display: flex; gap: 0.35rem; flex-wrap: wrap;">
                        {fill_file_tabs_html}
                    </div>
                </div>
                """

            initial_blanked = first_fill_file["blanked_functions"]
            fill_chips_html = _render_grouped_fill_chips(initial_blanked, first_fill_file.get("reason"))

            # Mode Switcher button for Fill the Blanks
            if has_any_scaffold:
                fill_mode_btn_html = f"""
                <button type="button" id="mode-btn-fill-{m_tier}" class="milestone-mode-tab-btn" onclick="switchMilestoneMode({m_tier}, 'fill')" style="display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.35rem 0.75rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 500; border-radius: 3px; border: none; cursor: pointer; transition: all 120ms ease; background: transparent; color: var(--text-secondary);">
                    <span>🧩</span> Fill the Blanks
                </button>
                """
            else:
                disable_note = html.escape(first_fill_file.get("reason") or "File contains only constants, type declarations, or exports with no function bodies to scaffold.")
                fill_mode_btn_html = f"""
                <button type="button" id="mode-btn-fill-{m_tier}" class="milestone-mode-tab-btn disabled" disabled title="{disable_note}" style="display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.35rem 0.75rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 500; border-radius: 3px; border: none; cursor: not-allowed; opacity: 0.45; background: transparent; color: var(--text-tertiary);">
                    <span>🧩</span> Fill the Blanks <span class="tag" style="font-size: 0.6rem; padding: 0.05rem 0.3rem;">No Blanks</span>
                </button>
                """

            read_file_picker_container_html = ""
            if len(read_files_data) > 1:
                read_file_picker_container_html = f"""
                <div style="display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.65rem; flex-wrap: wrap;">
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; font-weight: 600; color: var(--text-tertiary); text-transform: uppercase; letter-spacing: 0.04em;">Target File:</span>
                    <div id="read-file-tabs-{m_tier}" style="display: flex; gap: 0.35rem; flex-wrap: wrap;">
                        {read_file_tabs_html}
                    </div>
                </div>
                """

            reviewed_btn_text = "Reviewed &amp; Verified ✓" if attempt_status == "structurally_verified" else "Mark as Reviewed"
            read_intro_label = "Architecture Implementation" if is_showcase else "Read through this milestone's actual implementation"
            composition_html = (
                f'<div style="font-size: 0.75rem; color: var(--text-tertiary); font-family: \'IBM Plex Mono\', monospace; margin-bottom: 0.5rem;"><span style="color: var(--text-secondary); font-weight: 600;">Composition:</span> {m_comp}</div>'
                if m_comp
                else ""
            )

            if is_showcase:
                items_html += f"""
            <div class="milestone-item" id="milestone-stratum-{m_tier}" style="display: flex; gap: 1.25rem; align-items: flex-start; position: relative; margin-bottom: 2rem;">
                <!-- Step Vessel -->
                <div id="milestone-vessel-{m_tier}" class="{vessel_cls}" style="flex-shrink: 0; width: 44px; height: 44px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-family: 'IBM Plex Mono', monospace; font-size: 0.85rem; font-weight: 700; z-index: 2; transition: all 200ms ease;">
                    <span id="milestone-vessel-text-{m_tier}">{vessel_icon}</span>
                </div>
                <!-- Milestone Body Card -->
                <div class="milestone-body" style="flex: 1; background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; padding: 1.35rem 1.55rem; box-shadow: 0 2px 12px rgba(0,0,0,0.08);">
                    <div style="display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.45rem;">
                        <div>
                            <div style="display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;">
                                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); font-weight: 600; letter-spacing: 0.05em;">MILESTONE {m_tier}</span>
                                <span style="color: var(--hairline);">/</span>
                                <h3 style="font-size: 1.2rem; font-weight: 600; color: var(--text-primary); margin: 0; font-family: 'Newsreader', Georgia, serif;">{m_title}</h3>
                            </div>
                            {f'<div style="font-size: 0.8125rem; font-style: italic; color: var(--text-secondary); margin-top: 0.15rem;">{m_role}</div>' if m_role else ''}
                        </div>
                        <div style="display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap;">
                            {status_chip}
                            {_render_confidence_badge_with_tooltip(m_conf_badge)}
                        </div>
                    </div>

                    <p style="color: var(--text-primary); font-size: 0.875rem; line-height: 1.55; margin: 0.5rem 0;">
                        {m_summary}
                    </p>

                    {composition_html}

                    <!-- Included Files Tray -->
                    <div style="margin-top: 0.65rem;">
                        <div style="font-size: 0.6875rem; font-family: 'IBM Plex Mono', monospace; color: var(--text-tertiary); margin-bottom: 0.35rem; font-weight: 600; text-transform: uppercase;">
                            Included Files ({len(m_files)})
                        </div>
                        <div style="display: flex; flex-wrap: wrap; gap: 0.35rem;">
                            {files_chips_html}
                        </div>
                    </div>

                    {symbols_html}
                    {citations_html}
                    {notes_html}

                    <!-- Milestone Implementation & Engagement Workspace -->
                    <div class="milestone-editor-wrapper" id="milestone-editor-card-{m_tier}" style="margin-top: 1.25rem; border-top: 1px solid var(--hairline-soft); padding-top: 1.15rem;">
                        <!-- Mode 2 Workspace: Just Read It (Read-Only Real File Implementation View) -->
                        <div id="workspace-read-{m_tier}" class="milestone-mode-workspace read-mode" style="display: block;">
                            <div style="font-family: 'IBM Plex Sans', sans-serif; font-size: 0.85rem; color: var(--text-secondary); margin-bottom: 0.75rem; display: flex; align-items: center; gap: 0.4rem;">
                                <span style="color: var(--teal); font-weight: 600;">ℹ</span> Architecture Implementation
                            </div>

                            {read_file_picker_container_html}

                            <div class="read-file-panes-container" style="border-radius: 4px; overflow: hidden;">
                                {read_file_panes_html}
                            </div>
                        </div>
                    </div>
                </div>
            </div>
            """
                continue

            items_html += f"""
            <div class="milestone-item" id="milestone-stratum-{m_tier}" style="display: flex; gap: 1.25rem; align-items: flex-start; position: relative; margin-bottom: 2rem;">
                <!-- Step Vessel -->
                <div id="milestone-vessel-{m_tier}" class="{vessel_cls}" style="flex-shrink: 0; width: 44px; height: 44px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-family: 'IBM Plex Mono', monospace; font-size: 0.85rem; font-weight: 700; z-index: 2; transition: all 200ms ease;">
                    <span id="milestone-vessel-text-{m_tier}">{vessel_icon}</span>
                </div>
                <!-- Milestone Body Card -->
                <div class="milestone-body" style="flex: 1; background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; padding: 1.35rem 1.55rem; box-shadow: 0 2px 12px rgba(0,0,0,0.08);">
                    <div style="display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.45rem;">
                        <div>
                            <div style="display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;">
                                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); font-weight: 600; letter-spacing: 0.05em;">MILESTONE {m_tier}</span>
                                <span style="color: var(--hairline);">/</span>
                                <h3 style="font-size: 1.2rem; font-weight: 600; color: var(--text-primary); margin: 0; font-family: 'Newsreader', Georgia, serif;">{m_title}</h3>
                            </div>
                            {f'<div style="font-size: 0.8125rem; font-style: italic; color: var(--text-secondary); margin-top: 0.15rem;">{m_role}</div>' if m_role else ''}
                        </div>
                        <div style="display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap;">
                            {status_chip}
                            {_render_confidence_badge_with_tooltip(m_conf_badge)}
                        </div>
                    </div>

                    <p style="color: var(--text-primary); font-size: 0.875rem; line-height: 1.55; margin: 0.5rem 0;">
                        {m_summary}
                    </p>

                    {composition_html}

                    <!-- Included Files Tray -->
                    <div style="margin-top: 0.65rem;">
                        <div style="font-size: 0.6875rem; font-family: 'IBM Plex Mono', monospace; color: var(--text-tertiary); margin-bottom: 0.35rem; font-weight: 600; text-transform: uppercase;">
                            Included Files ({len(m_files)})
                        </div>
                        <div style="display: flex; flex-wrap: wrap; gap: 0.35rem;">
                            {files_chips_html}
                        </div>
                    </div>

                    {symbols_html}
                    {citations_html}
                    {notes_html}

                    <!-- Milestone Implementation & Engagement Workspace -->
                    <div class="milestone-editor-wrapper" id="milestone-editor-card-{m_tier}" style="margin-top: 1.25rem; border-top: 1px solid var(--hairline-soft); padding-top: 1.15rem;">
                        <!-- Mode Switcher Control -->
                        <div class="milestone-mode-switcher" style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 1rem; border-bottom: 1px solid var(--hairline-soft); padding-bottom: 0.75rem; flex-wrap: wrap; gap: 0.5rem;">
                            <div style="display: flex; align-items: center; gap: 0.35rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 4px; padding: 0.2rem;">
                                <button type="button" id="mode-btn-guess-{m_tier}" class="milestone-mode-tab-btn active" onclick="switchMilestoneMode({m_tier}, 'guess')" style="display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.35rem 0.75rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; border-radius: 3px; border: none; cursor: pointer; transition: all 120ms ease; background: var(--panel); color: var(--brass); box-shadow: 0 1px 3px rgba(0,0,0,0.2);">
                                    <span>✏️</span> Guess It
                                </button>
                                {fill_mode_btn_html}
                                <button type="button" id="mode-btn-read-{m_tier}" class="milestone-mode-tab-btn" onclick="switchMilestoneMode({m_tier}, 'read')" style="display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.35rem 0.75rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 500; border-radius: 3px; border: none; cursor: pointer; transition: all 120ms ease; background: transparent; color: var(--text-secondary);">
                                    <span>📖</span> Just Read It
                                </button>
                            </div>
                            <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary);">
                                ENGAGEMENT MODE
                            </div>
                        </div>

                        <!-- Mode 1 Workspace: Guess It (Interactive Code Box & Graded AST Engine) -->
                        <div id="workspace-guess-{m_tier}" class="milestone-mode-workspace guess-mode">
                            {guess_disabled_banner_html}
                            <!-- Task Instructions Banner -->
                            <div class="guess-instruction-banner" style="margin-bottom: 0.85rem; padding: 0.75rem 1rem; background: var(--panel-raised); border-left: 3px solid var(--brass); border-radius: 3px; font-family: 'IBM Plex Sans', sans-serif; font-size: 0.825rem; line-height: 1.5; color: var(--text-secondary);">
                                <div style="font-weight: 600; color: var(--text-primary); margin-bottom: 0.2rem; display: flex; align-items: center; gap: 0.35rem;">
                                    <span>🎯</span> <strong>Task Instructions:</strong>
                                </div>
                                <div>
                                    Try to reconstruct <span class="mono" id="guess-target-filename-{m_tier}" style="color: var(--brass); font-weight: 600; font-size: 0.8rem; background: var(--panel); padding: 0.1rem 0.4rem; border-radius: 3px; border: 1px solid var(--hairline);">{first_target_file}</span> based on the expected symbols and this milestone's role in the codebase ({role_context}), before seeing the real implementation.
                                </div>
                            </div>

                            {guess_file_picker_container_html}

                            <!-- Structured Brief Card -->
                            <div class="milestone-brief-card" style="margin-bottom: 0.85rem; padding: 0.85rem 1rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 4px;">
                                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.65rem; border-bottom: 1px solid var(--hairline-soft); padding-bottom: 0.45rem;">
                                    <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em; display: flex; align-items: center; gap: 0.4rem;">
                                        <span>📋</span> Milestone {m_tier} Structured Brief
                                    </div>
                                    <span class="tag" style="font-size: 0.65rem;">Sourced from Codebase</span>
                                </div>

                                <!-- 1. Objective -->
                                <div class="brief-objective-section" style="margin-bottom: 0.65rem;">
                                    <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; font-weight: 600; color: var(--text-tertiary); text-transform: uppercase; margin-bottom: 0.2rem;">
                                        Objective:
                                    </div>
                                    {f'<div style="font-size: 0.825rem; color: var(--text-secondary); line-height: 1.5;">{m_summary}</div>' if m_summary else '<div style="font-size: 0.75rem; color: var(--text-tertiary); font-style: italic;">No objective text available for this milestone.</div>'}
                                </div>

                                <!-- 2. Constraints / Expected Functions & Signatures -->
                                <div class="brief-constraints-section" style="margin-bottom: 0.65rem;">
                                    <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; font-weight: 600; color: var(--text-tertiary); text-transform: uppercase; margin-bottom: 0.35rem;">
                                        Constraints / Expected Functions &amp; Signatures:
                                    </div>
                                    <div style="display: flex; flex-wrap: wrap; gap: 0.35rem;">
                                        {expected_pills_html}
                                    </div>
                                </div>

                                <!-- 3. Example Input / Output (ONLY if real example data exists) -->
                                {example_io_html}
                            </div>

                            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.65rem; flex-wrap: gap: 0.5rem;">
                                <div style="display: flex; align-items: center; gap: 0.5rem;">
                                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color: var(--brass);">
                                        <polyline points="16 18 22 12 16 6"></polyline>
                                        <polyline points="8 6 2 12 8 18"></polyline>
                                    </svg>
                                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; color: var(--text-primary); text-transform: uppercase; letter-spacing: 0.05em;">
                                        Milestone {m_tier} Implementation Workspace
                                    </span>
                                </div>
                                <div style="display: flex; align-items: center; gap: 0.5rem;">
                                    <span class="tag" style="font-size: 0.6875rem;">Structure &amp; Execution Verified</span>
                                </div>
                            </div>

                            {starter_unavailable_notice_html}

                            <!-- CodeMirror Embedded Surface -->
                            <div class="editor-surface-container" style="border: 1px solid var(--hairline); border-radius: 4px; overflow: hidden; background: var(--bg-code);">
                                <textarea id="code-editor-{m_tier}" name="code_editor_{m_tier}" style="display: none;">{escaped_code}</textarea>
                            </div>

                            <!-- Actions & Submission Toolbar (Prompt 16: Run vs Submit) -->
                            <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-top: 0.75rem; flex-wrap: wrap; gap: 0.5rem;">
                                <div style="display: flex; align-items: flex-start; gap: 0.5rem; flex-wrap: wrap;">
                                    <!-- Run Action Button (Unmetered, no grading, real stdout/stderr/exit code) -->
                                    <div style="display: flex; flex-direction: column; align-items: flex-start;">
                                        <div style="display: flex; align-items: center; gap: 0.5rem;">
                                            <button type="button" id="btn-run-{m_tier}" onclick="runMilestoneCode('{job_id}', {m_tier})" {btn_run_disabled} class="btn btn-sm btn-secondary" style="font-family: 'IBM Plex Mono', monospace; letter-spacing: 0.02em; border-color: var(--brass-border); color: var(--brass);">
                                                <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" stroke="none">
                                                    <polygon points="5 3 19 12 5 21 5 3"></polygon>
                                                </svg>
                                                Run Code
                                            </button>
                                            <span id="indicator-spinner-run-{m_tier}" style="display: none; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); align-items: center; gap: 0.3rem;">
                                                <span class="chip-dot brass pulse"></span> Executing in Sandbox...
                                            </span>
                                        </div>
                                        {run_note_html}
                                    </div>

                                    <!-- Submit Action Button (Structural Check + Runtime Execution + Graded Attempt State) -->
                                    <div style="display: flex; flex-direction: column; align-items: flex-start;">
                                        <div style="display: flex; align-items: center; gap: 0.5rem;">
                                            <button type="button" id="btn-submit-{m_tier}" onclick="submitMilestoneCode('{job_id}', {m_tier})" {btn_submit_disabled} class="btn btn-sm btn-primary" style="font-family: 'IBM Plex Mono', monospace; letter-spacing: 0.02em;">
                                                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                                                    <polyline points="20 6 9 17 4 12"></polyline>
                                                </svg>
                                                {btn_submit_label}
                                            </button>
                                            <span id="indicator-spinner-{m_tier}" style="display: none; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); align-items: center; gap: 0.3rem;">
                                                <span class="chip-dot teal pulse"></span> Verifying &amp; Running...
                                            </span>
                                        </div>
                                        {submit_note_html}
                                    </div>

                                    <!-- Hint Action Button (Unlocked after 1st submission) -->
                                    <button type="button" id="btn-hint-{m_tier}" data-hint-level="{hint_level}" onclick="openHintConfirmModal('{job_id}', {m_tier})" class="btn btn-sm btn-secondary" style="{hint_btn_display} font-family: 'IBM Plex Mono', monospace; font-size: 0.8rem; border-color: var(--brass-border); color: var(--brass);" {hint_btn_disabled}>
                                        💡 <span id="btn-hint-text-{m_tier}">{hint_btn_text}</span>
                                    </button>

                                    <!-- Reveal Implementation Action Button (Separate, explicitly distinct action) -->
                                    <button type="button" id="btn-reveal-{m_tier}" onclick="openRevealConfirmModal('{job_id}', {m_tier})" class="btn btn-sm btn-ghost" style="{reveal_btn_display} font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); text-decoration: underline;">
                                        <span id="btn-reveal-text-{m_tier}">{reveal_btn_text}</span>
                                    </button>

                                    <!-- Untouched Milestone Hint Locked Notice -->
                                    <span id="hint-locked-notice-{m_tier}" style="{locked_notice_display} font-family: 'IBM Plex Mono', monospace; font-size: 0.72rem; color: var(--text-tertiary); align-items: center; gap: 0.3rem;">
                                        🔒 Submit first attempt to unlock hints
                                    </span>
                                </div>
                                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary);">
                                    Run: Sandbox execution &bull; Submit: Compared against expected structure
                                </div>
                            </div>

                            <!-- Live Execution Console Output Panel (Run & Submit Results) -->
                            <div id="console-output-panel-{m_tier}" class="console-output-panel" style="{console_initial_display} margin-top: 0.85rem; padding: 0.85rem 1rem; background: var(--bg-code); border: 1px solid var(--hairline-soft); border-radius: 4px;">
                                {console_rendered_html}
                            </div>

                            <!-- Live Inline Structural Diff Result Panel -->
                            <div id="diff-output-panel-{m_tier}" class="diff-output-panel" style="{diff_initial_display} margin-top: 0.85rem; padding: 0.85rem 1rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 4px;">
                                {diff_rendered_html}
                            </div>

                            <!-- Confirmation Screen for Hint -->
                            <div id="hint-confirm-box-{m_tier}" class="hint-confirm-box" style="display: none; margin-top: 0.85rem; padding: 1rem 1.25rem; background: var(--panel); border: 1px solid var(--brass-border); border-radius: 4px; box-shadow: 0 4px 16px rgba(0,0,0,0.2);">
                                <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.5rem;">
                                    <div style="display: flex; align-items: center; gap: 0.4rem;">
                                        <span class="chip-dot brass"></span>
                                        <span id="hint-confirm-title-{m_tier}" style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                                            Hint Confirmation
                                        </span>
                                    </div>
                                    <span class="tag" style="font-size: 0.65rem;">FIRM NOT MOCKING</span>
                                </div>
                                <p id="hint-confirm-text-{m_tier}" style="font-size: 0.875rem; color: var(--text-primary); line-height: 1.5; margin-bottom: 1rem;">
                                    {HintEngine.SELECTED_HINT_1_CONFIRM}
                                </p>
                                <div style="display: flex; align-items: center; gap: 0.65rem;">
                                    <button type="button" class="btn btn-sm btn-secondary" onclick="cancelHintConfirm({m_tier})">
                                        I'll Keep Trying
                                    </button>
                                    <button type="button" id="btn-confirm-hint-action-{m_tier}" class="btn btn-sm btn-primary" onclick="confirmAndFetchHint('{job_id}', {m_tier})">
                                        Yes, Reveal Hint
                                    </button>
                                </div>
                            </div>

                            <!-- Confirmation Screen for Reveal Implementation -->
                            <div id="reveal-confirm-box-{m_tier}" class="reveal-confirm-box" style="display: none; margin-top: 0.85rem; padding: 1rem 1.25rem; background: var(--panel); border: 1px solid var(--crimson); border-radius: 4px; box-shadow: 0 4px 16px rgba(0,0,0,0.2);">
                                <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.5rem;">
                                    <div style="display: flex; align-items: center; gap: 0.4rem;">
                                        <span class="chip-dot crimson"></span>
                                        <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; color: var(--crimson); text-transform: uppercase; letter-spacing: 0.05em;">
                                            Reference Reveal Gate
                                        </span>
                                    </div>
                                    <span class="badge badge-crimson" style="font-size: 0.65rem;">PERMANENT ACTION</span>
                                </div>
                                <p style="font-size: 0.875rem; color: var(--text-primary); line-height: 1.5; margin-bottom: 1rem;">
                                    {HintEngine.CONFIRM_REVEAL_COPY}
                                </p>
                                <div style="display: flex; align-items: center; gap: 0.65rem;">
                                    <button type="button" class="btn btn-sm btn-secondary" onclick="cancelRevealConfirm({m_tier})">
                                        Cancel
                                    </button>
                                    <button type="button" id="btn-confirm-reveal-action-{m_tier}" class="btn btn-sm btn-danger" onclick="confirmAndRevealImplementation('{job_id}', {m_tier})">
                                        Confirm &amp; Reveal Reference Implementation
                                    </button>
                                </div>
                            </div>

                            <!-- Progressive Hint 1 Tray -->
                            <div id="hint-1-panel-{m_tier}" class="hint-panel" style="{h1_style} margin-top: 0.85rem; padding: 0.85rem 1rem; background: var(--panel-raised); border-left: 3px solid var(--brass); border-radius: 2px;">
                                <div style="display: flex; align-items: center; gap: 0.4rem; margin-bottom: 0.35rem;">
                                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.7rem; font-weight: 700; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                                        Hint 1 // Conceptual Architecture (No Code Leaked)
                                    </span>
                                </div>
                                <div id="hint-1-text-{m_tier}" style="font-size: 0.8125rem; color: var(--text-primary); line-height: 1.55;">
                                    {sanitize_text(h1_text)}
                                </div>
                            </div>

                            <!-- Progressive Hint 2 Tray -->
                            <div id="hint-2-panel-{m_tier}" class="hint-panel" style="{h2_style} margin-top: 0.85rem; padding: 0.85rem 1rem; background: var(--panel-raised); border-left: 3px solid var(--amber); border-radius: 2px;">
                                <div style="display: flex; align-items: center; gap: 0.4rem; margin-bottom: 0.35rem;">
                                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.7rem; font-weight: 700; color: var(--amber); text-transform: uppercase; letter-spacing: 0.05em;">
                                        Hint 2 // Target Files &amp; Required Functions &amp; Classes (Zero Literal Code)
                                    </span>
                                </div>
                                <div id="hint-2-text-{m_tier}" style="font-size: 0.8125rem; color: var(--text-primary); line-height: 1.55;">
                                    {sanitize_text(h2_text)}
                                </div>
                            </div>

                            <!-- Revealed Reference Implementation Panel -->
                            <div id="reference-panel-{m_tier}" class="reference-panel" style="{ref_style} margin-top: 0.85rem; padding: 0.85rem 1rem; background: var(--panel-raised); border-left: 3px solid var(--teal); border-radius: 2px;">
                                <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.45rem;">
                                    <div style="display: flex; align-items: center; gap: 0.4rem;">
                                        <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.7rem; font-weight: 700; color: var(--teal); text-transform: uppercase; letter-spacing: 0.05em;">
                                            Reference Structural Architecture
                                        </span>
                                    </div>
                                    <span class="tag" style="font-size: 0.65rem;">Code Structure Outline</span>
                                </div>
                                <pre style="background: var(--bg-code); padding: 0.75rem 1rem; border-radius: 4px; overflow-x: auto; border: 1px solid var(--hairline); margin: 0;"><code id="reference-code-{m_tier}" class="mono" style="font-size: 0.78rem; color: var(--text-primary);">{ref_code_rendered}</code></pre>
                            </div>
                        </div>

                        <!-- Mode 3 Workspace: Fill the Blanks (Scaffolded File View & Scoped Grading) -->
                        <div id="workspace-fill-{m_tier}" class="milestone-mode-workspace fill-mode" style="display: none;">
                            <!-- Task Instructions Banner -->
                            <div class="fill-instruction-banner" style="margin-bottom: 0.85rem; padding: 0.75rem 1rem; background: var(--panel-raised); border-left: 3px solid var(--teal); border-radius: 3px; font-family: 'IBM Plex Sans', sans-serif; font-size: 0.825rem; line-height: 1.5; color: var(--text-secondary);">
                                <div style="font-weight: 600; color: var(--text-primary); margin-bottom: 0.2rem; display: flex; align-items: center; gap: 0.35rem;">
                                    <span>🧩</span> <strong>Fill the Blanks Instructions:</strong>
                                </div>
                                <div>
                                    Fill in the missing function/method implementations (<code style="color: var(--teal); background: var(--panel); padding: 0.1rem 0.3rem; border-radius: 2px;">pass</code> / <code style="color: var(--teal); background: var(--panel); padding: 0.1rem 0.3rem; border-radius: 2px;"># TODO</code> stubs) for <span class="mono" id="fill-target-filename-{m_tier}" style="color: var(--teal); font-weight: 600; font-size: 0.8rem; background: var(--panel); padding: 0.1rem 0.4rem; border-radius: 3px; border: 1px solid var(--hairline);">{first_fill_name}</span>. Signatures, docstrings, imports, and top-level definitions are preserved.
                                </div>
                            </div>

                            {fill_file_picker_container_html}

                            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.65rem; flex-wrap: wrap; gap: 0.5rem;">
                                <div style="display: flex; align-items: center; gap: 0.5rem;">
                                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color: var(--teal);">
                                        <rect x="3" y="3" width="18" height="18" rx="2" ry="2"></rect>
                                        <line x1="9" y1="3" x2="9" y2="21"></line>
                                    </svg>
                                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; color: var(--text-primary); text-transform: uppercase; letter-spacing: 0.05em;">
                                        Scaffolded Implementation Surface
                                    </span>
                                </div>
                                <div style="display: flex; align-items: center; gap: 0.5rem;">
                                    <span class="tag" style="font-size: 0.6875rem; border-color: var(--teal-border); color: var(--teal);">SCOPED BLANK EVALUATION</span>
                                </div>
                            </div>

                            <!-- Blanked Function Target Pills -->
                            <div style="margin-bottom: 0.75rem; background: var(--panel-raised); border: 1px solid var(--hairline-soft); border-radius: 4px; padding: 0.6rem 0.85rem;">
                                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); margin-bottom: 0.35rem; font-weight: 600; text-transform: uppercase;">
                                    Functions To Implement:
                                </div>
                                <div id="fill-blanked-chips-{m_tier}" style="display: flex; flex-direction: column; gap: 0.35rem;">
                                    {fill_chips_html}
                                </div>
                            </div>

                            <!-- CodeMirror Embedded Surface for Fill Mode -->
                            <div class="editor-surface-container" style="border: 1px solid var(--hairline); border-radius: 4px; overflow: hidden; background: var(--bg-code);">
                                <textarea id="code-editor-fill-{m_tier}" name="code_editor_fill_{m_tier}" style="display: none;">{escaped_scaffold_code}</textarea>
                            </div>

                            <!-- Actions Toolbar (Run / Submit / Immediate Hints / Reveal) -->
                            <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-top: 0.75rem; flex-wrap: wrap; gap: 0.5rem;">
                                <div style="display: flex; align-items: flex-start; gap: 0.5rem; flex-wrap: wrap;">
                                    <!-- Run Action Button -->
                                    <div style="display: flex; flex-direction: column; align-items: flex-start;">
                                        <div style="display: flex; align-items: center; gap: 0.5rem;">
                                            <button type="button" id="btn-run-fill-{m_tier}" onclick="runMilestoneFillCode('{job_id}', {m_tier})" {btn_run_fill_disabled} class="btn btn-sm btn-secondary" style="font-family: 'IBM Plex Mono', monospace; letter-spacing: 0.02em; border-color: var(--teal-border); color: var(--teal);">
                                                <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" stroke="none">
                                                    <polygon points="5 3 19 12 5 21 5 3"></polygon>
                                                </svg>
                                                Run Code
                                            </button>
                                            <span id="indicator-spinner-run-fill-{m_tier}" style="display: none; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); align-items: center; gap: 0.3rem;">
                                                <span class="chip-dot teal pulse"></span> Executing in Sandbox...
                                            </span>
                                        </div>
                                        {run_note_html}
                                    </div>

                                    <!-- Submit Verification Button -->
                                    <div style="display: flex; flex-direction: column; align-items: flex-start;">
                                        <div style="display: flex; align-items: center; gap: 0.5rem;">
                                            <button type="button" id="btn-submit-fill-{m_tier}" onclick="submitMilestoneFillCode('{job_id}', {m_tier})" {btn_submit_fill_disabled} class="btn btn-sm btn-primary" style="font-family: 'IBM Plex Mono', monospace; letter-spacing: 0.02em; background: var(--teal); color: var(--accent-contrast); border-color: var(--teal-border);">
                                                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                                                    <polyline points="20 6 9 17 4 12"></polyline>
                                                </svg>
                                                {btn_submit_fill_label}
                                            </button>
                                            <span id="indicator-spinner-fill-{m_tier}" style="display: none; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); align-items: center; gap: 0.3rem;">
                                                <span class="chip-dot teal pulse"></span> Verifying Blanks...
                                            </span>
                                        </div>
                                        {submit_fill_note_html}
                                    </div>

                                    <!-- Immediate Hint Action Button (Always available immediately in Fill mode) -->
                                    <button type="button" id="btn-hint-fill-{m_tier}" data-hint-level="{hint_level}" onclick="openHintConfirmModal('{job_id}', {m_tier}, 'fill')" class="btn btn-sm btn-secondary" style="display: inline-flex; font-family: 'IBM Plex Mono', monospace; font-size: 0.8rem; border-color: var(--brass-border); color: var(--brass);">
                                        💡 <span id="btn-hint-fill-text-{m_tier}">{hint_btn_text}</span>
                                    </button>

                                    <!-- Reveal Implementation Action Button -->
                                    <button type="button" id="btn-reveal-fill-{m_tier}" onclick="openRevealConfirmModal('{job_id}', {m_tier}, 'fill')" class="btn btn-sm btn-ghost" style="display: inline-flex; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); text-decoration: underline;">
                                        <span id="btn-reveal-fill-text-{m_tier}">{reveal_btn_text}</span>
                                    </button>
                                </div>
                                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary);">
                                    Hints unlocked &bull; Only blanked functions evaluated
                                </div>
                            </div>

                            <!-- Live Execution Console Output Panel -->
                            <div id="console-output-panel-fill-{m_tier}" class="console-output-panel" style="display: none; margin-top: 0.85rem; padding: 0.85rem 1rem; background: var(--bg-code); border: 1px solid var(--hairline-soft); border-radius: 4px;">
                            </div>

                            <!-- Live Inline Structural Diff Result Panel -->
                            <div id="diff-output-panel-fill-{m_tier}" class="diff-output-panel" style="display: none; margin-top: 0.85rem; padding: 0.85rem 1rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 4px;">
                            </div>
                        </div>

                        <!-- Mode 2 Workspace: Just Read It (Read-Only Real File Implementation View) -->
                        <div id="workspace-read-{m_tier}" class="milestone-mode-workspace read-mode" style="display: none;">
                            <div style="font-family: 'IBM Plex Sans', sans-serif; font-size: 0.85rem; color: var(--text-secondary); margin-bottom: 0.75rem; display: flex; align-items: center; gap: 0.4rem;">
                                <span style="color: var(--teal); font-weight: 600;">ℹ</span> {read_intro_label}
                            </div>

                            {read_file_picker_container_html}

                            <div class="read-file-panes-container" style="border-radius: 4px; overflow: hidden;">
                                {read_file_panes_html}
                            </div>

                            <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 0.85rem; flex-wrap: wrap; gap: 0.5rem;">
                                <div style="display: flex; align-items: center; gap: 0.5rem;">
                                    <button type="button" id="btn-review-{m_tier}" onclick="markMilestoneAsReviewed('{job_id}', {m_tier})" class="btn btn-sm" style="font-family: 'IBM Plex Mono', monospace; letter-spacing: 0.02em; display: inline-flex; align-items: center; gap: 0.4rem; background: var(--teal); color: var(--accent-contrast); font-weight: 600; border: 1px solid var(--teal-border); border-radius: 4px; padding: 0.35rem 0.85rem; cursor: pointer;">
                                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
                                            <polyline points="20 6 9 17 4 12"></polyline>
                                        </svg>
                                        <span id="btn-review-text-{m_tier}">{reviewed_btn_text}</span>
                                    </button>
                                    <span id="indicator-spinner-review-{m_tier}" style="display: none; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); align-items: center; gap: 0.3rem;">
                                        <span class="chip-dot teal pulse"></span> Marking as Reviewed...
                                    </span>
                                </div>
                                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary);">
                                    Read-only exploration &bull; No code grading required
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
            """

        milestones_spine_html = f"""
        <div class="stratum-card" id="section-milestones" style="margin-bottom: 2rem;">
            <div class="card-header">
                <div>
                    <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                        Section 03 // Architectural Reading Sequence
                    </div>
                    <h2 style="font-size: 1.45rem; font-weight: 500; margin-top: 0.15rem;">Step-by-Step Milestones &amp; Learning Guide</h2>
                </div>
                <div style="display: flex; align-items: center; gap: 0.5rem;">
                    <span class="chip" id="narration-source-label"><span class="chip-dot brass"></span> {narration_label}</span>
                    <span class="chip"><span class="chip-dot brass"></span> {len(milestones_data)} Milestones</span>
                </div>
            </div>
            <p style="color: var(--text-secondary); font-size: 0.85rem; margin-bottom: 1.5rem; line-height: 1.5;">
                Recommended pedagogical walkthrough synthesized from leaf dependencies upwards to top-level entry orchestration.
            </p>
            <div class="milestone-spine-track" style="position: relative;">
                <div style="position: absolute; left: 21px; top: 20px; bottom: 20px; width: 2px; background: var(--hairline); z-index: 1;"></div>
                {items_html}
            </div>
        </div>
        """
    else:
        milestones_spine_html = f"""
        <div class="stratum-card" id="section-milestones" style="margin-bottom: 2rem;">
            <div class="card-header">
                <div>
                    <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                        Section 03 // Architectural Reading Sequence
                    </div>
                    <h2 style="font-size: 1.45rem; font-weight: 500; margin-top: 0.15rem;">Step-by-Step Milestones &amp; Learning Guide</h2>
                </div>
                <div style="display: flex; align-items: center; gap: 0.5rem;">
                    <span class="chip" id="narration-source-label"><span class="chip-dot brass"></span> {narration_label}</span>
                </div>
            </div>
            <p style="color: var(--text-secondary); font-size: 0.85rem;">No structured milestone steps found in this report.</p>
        </div>
        """

    # -------------------------------------------------------------
    # 4. Codebase Mastery Quiz Section
    # -------------------------------------------------------------
    quiz_html = ""
    if quiz_data and "questions" in quiz_data and quiz_data.get("questions"):
        questions = quiz_data.get("questions", [])
        quiz_items_rendered = ""
        for i, q in enumerate(questions, 1):
            q_text = sanitize_text(q.get("question", ""))
            tier_raw = q.get("tier")
            if tier_raw is None or str(tier_raw).strip() in ("", "—", "None", "-"):
                q_tier = "0"
            else:
                q_tier = sanitize_text(str(tier_raw))
            q_exp = sanitize_text(q.get("explanation", ""))
            options = q.get("options", [])
            try:
                correct_idx = int(q.get("correct_index", 0))
            except (ValueError, TypeError):
                correct_idx = 0

            opts_html = ""
            for opt_idx, opt in enumerate(options):
                opt_text = sanitize_text(opt)
                opts_html += f"""
                <label style="display: flex; align-items: flex-start; gap: 0.6rem; padding: 0.6rem 0.85rem; background: var(--panel-raised); border: 1px solid var(--hairline-soft); border-radius: 4px; cursor: pointer; transition: all 120ms ease; margin-bottom: 0.4rem;">
                    <input type="radio" name="quiz_q_{i}" value="{opt_idx}" style="margin-top: 0.2rem; accent-color: var(--brass);" />
                    <span style="font-size: 0.8125rem; color: var(--text-primary); line-height: 1.4;">{opt_text}</span>
                </label>
                """

            quiz_items_rendered += f"""
            <div class="quiz-card" style="background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; padding: 1.25rem; margin-bottom: 1rem;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem;">
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); font-weight: 600;">QUESTION {i:02d}</span>
                    <span class="tag">Tier {q_tier} Invariant</span>
                </div>
                <div style="font-size: 0.9rem; font-weight: 500; color: var(--text-primary); margin-bottom: 0.85rem; line-height: 1.45;">
                    {q_text}
                </div>
                <div style="margin-bottom: 0.75rem;">
                    {opts_html}
                </div>
                <div style="display: flex; align-items: center; gap: 0.65rem;">
                    <button type="button" class="btn btn-sm btn-secondary" onclick="verifyQuizAnswer({i}, {correct_idx})">Verify Answer</button>
                    <div id="quiz-feedback-{i}" style="display: none; font-size: 0.75rem; font-family: 'IBM Plex Mono', monospace; padding: 0.35rem 0.65rem; border-radius: 3px;"></div>
                </div>
                <div id="quiz-explanation-{i}" style="display: none; margin-top: 0.65rem; padding: 0.65rem 0.85rem; background: var(--panel-raised); border-left: 2px solid var(--teal); border-radius: 2px; font-size: 0.75rem; color: var(--text-secondary); line-height: 1.45;">
                    <span style="font-weight: 600; color: var(--text-primary);">Key Architectural Concept:</span> {q_exp}
                </div>
            </div>
            """

        quiz_html = f"""
        <div class="stratum-card" id="section-quiz" style="margin-bottom: 2rem;">
            <div class="card-header">
                <div>
                    <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                        Section 04 // Interactive Validation
                    </div>
                    <h2 style="font-size: 1.45rem; font-weight: 500; margin-top: 0.15rem;">Codebase Architecture Comprehension Quiz</h2>
                </div>
                <div style="display: flex; align-items: center; gap: 0.5rem;">
                    <span class="chip"><span class="chip-dot teal"></span> {len(questions)} Validation Items</span>
                </div>
            </div>
            <p style="color: var(--text-secondary); font-size: 0.85rem; margin-bottom: 1.25rem; line-height: 1.5;">
                Test and verify architectural comprehension of the key contracts, boundary transitions, and invariants across decomposed tiers.
            </p>
            <div>
                {quiz_items_rendered}
            </div>
        </div>
        """
    else:
        quiz_html = f"""
        <div class="stratum-card" id="section-quiz" style="margin-bottom: 2rem;">
            <div class="card-header">
                <div>
                    <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                        Section 04 // Interactive Validation
                    </div>
                    <h2 style="font-size: 1.45rem; font-weight: 500; margin-top: 0.15rem;">Codebase Architecture Comprehension Quiz</h2>
                </div>
            </div>
            <p style="color: var(--text-secondary); font-size: 0.85rem;">No quiz questions available for this analysis report.</p>
        </div>
        """

    # -------------------------------------------------------------
    # 5. Full Raw Markdown Transcript (Collapsible Archive)
    # -------------------------------------------------------------
    raw_markdown_drawer = f"""
    <div class="stratum-card" id="section-raw-markdown" style="margin-bottom: 2rem;">
        <details>
            <summary style="font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem; font-weight: 600; color: var(--text-secondary); cursor: pointer; user-select: none; display: flex; align-items: center; justify-content: space-between;">
                <span>&gt; Complete Raw Synthesis Markdown Transcript</span>
                <span class="chip" style="font-size: 0.625rem;">GITHUB FLAVORED MARKDOWN</span>
            </summary>
            <div class="markdown-body" style="margin-top: 1.25rem; padding-top: 1.25rem; border-top: 1px solid var(--hairline);">
                {safe_markdown_html}
            </div>
        </details>
    </div>
    """

    # Extra Interactive Scripts & Graph Logic
    graph_nodes_json = _safe_script_json_dumps(nodes)
    graph_edges_json = _safe_script_json_dumps(edges)
    fill_files_map_json = _safe_script_json_dumps(all_fill_files_map)
    sandbox_banner_js_val = _safe_script_json_dumps(SANDBOX_DISABLED_BANNER_TEXT) if not sandbox_enabled else '""'
    demo_video_url_json = _safe_script_json_dumps(demo_video_url)

    if is_showcase:
        extra_scripts = f"""
        <script>
            const GRAPH_NODES = {graph_nodes_json};
            const GRAPH_EDGES = {graph_edges_json};

            function switchMilestoneReadFile(tier, fileIdx) {{
                const panes = document.querySelectorAll('[id^="read-file-pane-' + tier + '-"]');
                panes.forEach(p => {{ p.style.display = 'none'; }});

                const targetPane = document.getElementById('read-file-pane-' + tier + '-' + fileIdx);
                if (targetPane) targetPane.style.display = 'block';

                const tabs = document.querySelectorAll('[id^="read-tab-btn-' + tier + '-"]');
                tabs.forEach(t => {{
                    t.style.background = 'transparent';
                    t.style.color = 'var(--text-secondary)';
                    t.style.borderColor = 'var(--hairline)';
                    t.classList.remove('active');
                }});

                const activeTab = document.getElementById('read-tab-btn-' + tier + '-' + fileIdx);
                if (activeTab) {{
                    activeTab.style.background = 'var(--panel)';
                    activeTab.style.color = 'var(--teal)';
                    activeTab.style.borderColor = 'var(--teal-border)';
                    activeTab.classList.add('active');
                }}
            }}

            function filterDagNodes(query) {{
                query = (query || '').toLowerCase().trim();
                const nodes = document.querySelectorAll('.dag-node');
                const edges = document.querySelectorAll('.dag-edge');
                
                if (!query) {{
                    nodes.forEach(n => {{ n.style.opacity = '1'; }});
                    edges.forEach(e => {{ e.style.opacity = '0.45'; e.setAttribute('stroke', 'var(--hairline-strong)'); }});
                    return;
                }}
                
                const matchedIds = new Set();
                nodes.forEach(n => {{
                    const id = (n.getAttribute('data-node-id') || '').toLowerCase();
                    const domain = (n.getAttribute('data-domain') || '').toLowerCase();
                    if (id.includes(query) || domain.includes(query)) {{
                        n.style.opacity = '1';
                        matchedIds.add(n.getAttribute('data-node-id'));
                    }} else {{
                        n.style.opacity = '0.15';
                    }}
                }});
                
                edges.forEach(e => {{
                    const s = (e.getAttribute('data-source') || '').toLowerCase();
                    const t = (e.getAttribute('data-target') || '').toLowerCase();
                    if (matchedIds.has(s) && matchedIds.has(t)) {{
                        e.style.opacity = '0.9';
                        e.setAttribute('stroke', 'var(--brass)');
                    }} else {{
                        e.style.opacity = '0.08';
                    }}
                }});
            }}

            function resetDagFilter() {{
                const input = document.getElementById('dag-search-input');
                if (input) input.value = '';
                filterDagNodes('');
            }}

            function selectDagNode(nodeId) {{
                if (!nodeId) return;
                const node = GRAPH_NODES.find(n => (n.id === nodeId || n.path === nodeId || n.name === nodeId));
                const detailBox = document.getElementById('dag-node-detail-card');
                if (detailBox && node) {{
                    document.getElementById('dag-detail-label').textContent = node.label || node.id || 'Node';
                    document.getElementById('dag-detail-path').textContent = node.path || node.id || '—';
                    document.getElementById('dag-detail-domain').textContent = (node.domain || node.type || 'module').toUpperCase();
                    document.getElementById('dag-detail-tier').textContent = 'Tier ' + (node.tier !== undefined ? node.tier : '—');
                    const exp = node.exports || [];
                    document.getElementById('dag-detail-exports').textContent = Array.isArray(exp) ? exp.join(', ') : (exp || 'None');
                    detailBox.style.display = 'block';
                }}
                const allNodes = document.querySelectorAll('.dag-node');
                allNodes.forEach(n => {{
                    const box = n.querySelector('.dag-node-box');
                    if (box) {{
                        box.setAttribute('stroke', n.getAttribute('data-node-id') === nodeId ? 'var(--brass)' : 'var(--hairline)');
                        box.setAttribute('stroke-width', n.getAttribute('data-node-id') === nodeId ? '2' : '1');
                    }}
                }});
            }}

            function hoverDagNode(nodeId) {{
                const edges = document.querySelectorAll('.dag-edge');
                edges.forEach(e => {{
                    if (e.getAttribute('data-source') === nodeId || e.getAttribute('data-target') === nodeId) {{
                        e.style.opacity = '1';
                        e.setAttribute('stroke-width', '2.5');
                    }}
                }});
            }}

            function unhoverDagNode() {{
                const edges = document.querySelectorAll('.dag-edge');
                edges.forEach(e => {{
                    e.style.opacity = '0.45';
                    e.setAttribute('stroke-width', '1.5');
                }});
            }}

            function verifyQuizAnswer(qIdx, correctIdx) {{
                const selected = document.querySelector('input[name="quiz_q_' + qIdx + '"]:checked');
                const feedback = document.getElementById('quiz-feedback-' + qIdx);
                const explanation = document.getElementById('quiz-explanation-' + qIdx);
                if (!selected) {{
                    if (feedback) {{
                        feedback.style.display = 'inline-block';
                        feedback.style.background = 'rgba(245, 158, 11, 0.15)';
                        feedback.style.color = 'var(--amber)';
                        feedback.textContent = 'Please select an option first.';
                    }}
                    return;
                }}
                const val = parseInt(selected.value, 10);
                if (val === correctIdx) {{
                    if (feedback) {{
                        feedback.style.display = 'inline-block';
                        feedback.style.background = 'rgba(45, 212, 191, 0.15)';
                        feedback.style.color = 'var(--teal)';
                        feedback.textContent = '✓ Correct Answer';
                    }}
                }} else {{
                    if (feedback) {{
                        feedback.style.display = 'inline-block';
                        feedback.style.background = 'rgba(239, 68, 68, 0.15)';
                        feedback.style.color = 'var(--crimson)';
                        feedback.textContent = '✗ Incorrect. Check explanation below.';
                    }}
                }}
                if (explanation) explanation.style.display = 'block';
            }}

            function switchReportTab(tabId) {{
                const panes = document.querySelectorAll('.report-tab-pane');
                panes.forEach(p => {{ p.style.display = 'none'; }});
                const btns = document.querySelectorAll('.report-tab-btn');
                btns.forEach(b => {{ b.classList.remove('active'); b.setAttribute('aria-selected', 'false'); }});
                const targetPane = document.getElementById('tab-pane-' + tabId);
                const targetBtn = document.getElementById('tab-btn-' + tabId);
                if (targetPane) targetPane.style.display = 'block';
                if (targetBtn) {{
                    targetBtn.classList.add('active');
                    targetBtn.setAttribute('aria-selected', 'true');
                }}
            }}
        </script>
        """
    else:
        extra_scripts = f"""
        <!-- CodeMirror Assets -->
    <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/codemirror.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/mode/python/python.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/mode/javascript/javascript.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/mode/clike/clike.min.js"></script>

    <script>
        const GRAPH_NODES = {graph_nodes_json};
        const GRAPH_EDGES = {graph_edges_json};
        const ALL_FILL_FILES = {fill_files_map_json};
        const DEMO_VIDEO_URL = {demo_video_url_json};
        const SANDBOX_DISABLED_BANNER_TEXT = {sandbox_banner_js_val};
        window.fillFilesData = ALL_FILL_FILES;
        window.cmEditors = {{}};
        window.cmFillEditors = {{}};
        window.guessFileDrafts = {{}};
        window.activeGuessFileIdx = {{}};
        window.fillFileDrafts = {{}};
        window.activeFillFileIdx = {{}};

        function render503Notice(targetPanel, demoVideoUrl) {{
            if (!targetPanel) return;
            targetPanel.style.display = 'block';
            targetPanel.textContent = '';
            const bannerBox = document.createElement('div');
            bannerBox.className = 'stratum-card sandbox-503-banner';
            bannerBox.style.cssText = 'background: rgba(245, 158, 11, 0.08); border: 1px solid var(--amber); border-left: 4px solid var(--amber); padding: 1rem 1.25rem; margin: 0.75rem 0; border-radius: 4px; font-size: 0.875rem; line-height: 1.5; color: var(--text-primary);';

            const textSpan = document.createElement('span');
            textSpan.textContent = SANDBOX_DISABLED_BANNER_TEXT;
            bannerBox.appendChild(textSpan);

            if (demoVideoUrl) {{
                const link = document.createElement('a');
                link.href = demoVideoUrl;
                link.target = '_blank';
                link.rel = 'noopener noreferrer';
                link.style.cssText = 'color: var(--teal); font-weight: 600; text-decoration: underline; margin-left: 0.35rem;';
                link.textContent = 'Watch the video';
                bannerBox.appendChild(link);
            }}
            targetPanel.appendChild(bannerBox);
        }}


        function initCodeEditors() {{
            // 1. Initialize Guess It CodeMirror Editors
            document.querySelectorAll('textarea[id^="code-editor-"]:not([id^="code-editor-fill-"])').forEach(function(ta) {{
                const tierId = ta.id.replace('code-editor-', '');
                if (window.cmEditors[tierId]) return;
                
                try {{
                    if (typeof CodeMirror !== 'undefined') {{
                        const editor = CodeMirror.fromTextArea(ta, {{
                            lineNumbers: true,
                            mode: 'python',
                            theme: 'dracula',
                            tabSize: 4,
                            indentUnit: 4,
                            lineWrapping: true,
                            viewportMargin: Infinity
                        }});
                        window.cmEditors[tierId] = editor;
                    }} else {{
                        ta.style.display = 'block';
                        ta.style.width = '100%';
                        ta.style.minHeight = '180px';
                    }}
                }} catch(e) {{
                    console.warn('CodeMirror guess init failed, falling back to textarea', e);
                    ta.style.display = 'block';
                    ta.style.width = '100%';
                    ta.style.minHeight = '180px';
                    ta.style.background = 'var(--bg-code)';
                    ta.style.color = 'var(--text-code)';
                    ta.style.fontFamily = 'monospace';
                    ta.style.padding = '8px';
                }}
            }});

            // 2. Initialize Fill the Blanks CodeMirror Editors
            document.querySelectorAll('textarea[id^="code-editor-fill-"]').forEach(function(ta) {{
                const tierId = ta.id.replace('code-editor-fill-', '');
                if (window.cmFillEditors[tierId]) return;
                
                try {{
                    if (typeof CodeMirror !== 'undefined') {{
                        const editor = CodeMirror.fromTextArea(ta, {{
                            lineNumbers: true,
                            mode: 'python',
                            theme: 'dracula',
                            tabSize: 4,
                            indentUnit: 4,
                            lineWrapping: true,
                            viewportMargin: Infinity
                        }});
                        window.cmFillEditors[tierId] = editor;
                    }} else {{
                        ta.style.display = 'block';
                        ta.style.width = '100%';
                        ta.style.minHeight = '240px';
                    }}
                }} catch(e) {{
                    console.warn('CodeMirror fill init failed, falling back to textarea', e);
                    ta.style.display = 'block';
                    ta.style.width = '100%';
                    ta.style.minHeight = '240px';
                    ta.style.background = 'var(--bg-code)';
                    ta.style.color = 'var(--text-code)';
                    ta.style.fontFamily = 'monospace';
                    ta.style.padding = '8px';
                }}
            }});
        }}

        if (document.readyState === 'loading') {{
            document.addEventListener('DOMContentLoaded', initCodeEditors);
        }} else {{
            initCodeEditors();
        }}

        function escapeHtml(str) {{
            if (!str) return '';
            return String(str)
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#039;');
        }}

        function renderGroupedFillChips(blankedFunctions, reason) {{
            if (!blankedFunctions || blankedFunctions.length === 0) {{
                return '<span style="font-size: 0.75rem; color: var(--text-tertiary); font-style: italic;">' + escapeHtml(reason || 'File contains no function bodies to blank.') + '</span>';
            }}

            const totalCount = Number(blankedFunctions.length) || 0;
            const shouldCollapse = totalCount > 15;

            const groupOrder = [];
            const groups = {{}};

            blankedFunctions.forEach(function(bf) {{
                const className = bf.class_name || '';
                const groupKey = className ? className : '__toplevel__';
                if (!groups[groupKey]) {{
                    groups[groupKey] = {{
                        className: className,
                        isClass: Boolean(className),
                        items: []
                    }};
                    groupOrder.push(groupKey);
                }}
                groups[groupKey].items.push(bf);
            }});

            let html = '';
            groupOrder.forEach(function(key) {{
                const g = groups[key];
                const count = Number(g.items.length) || 0;
                const groupTitle = g.isClass ? ('class ' + escapeHtml(g.className)) : 'Top-level Functions';
                const groupCountLabel = g.isClass ? (count + (count === 1 ? ' method' : ' methods')) : (count + (count === 1 ? ' function' : ' functions'));
                const icon = g.isClass ? '🏛️' : '📁';

                let chipsHtml = '';
                g.items.forEach(function(bf) {{
                    const fnName = escapeHtml(bf.name || bf.full_name || '');
                    const fullFnName = escapeHtml((bf.full_name || bf.name || '') + '()');
                    chipsHtml += '<span class="mono" title="' + fullFnName + '" style="display: inline-flex; align-items: center; gap: 0.3rem; padding: 0.15rem 0.45rem; background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 3px; font-size: 0.72rem; color: var(--teal);">🧩 ' + fnName + '()</span> ';
                }});

                const openAttr = shouldCollapse ? '' : ' open';
                html += '<details' + openAttr + ' class="fill-chip-group" style="margin-bottom: 0.4rem; background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; padding: 0.35rem 0.6rem;">' +
                    '<summary style="cursor: pointer; font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.72rem; font-weight: 600; color: var(--text-secondary); user-select: none; display: flex; align-items: center; justify-content: space-between;">' +
                        '<span>' + icon + ' ' + groupTitle + ' <span style="opacity: 0.7; font-weight: normal; font-size: 0.6875rem;">(' + groupCountLabel + ')</span></span>' +
                        '<span style="font-size: 0.65rem; color: var(--text-tertiary);">▾</span>' +
                    '</summary>' +
                    '<div style="display: flex; flex-wrap: wrap; gap: 0.35rem; margin-top: 0.4rem; padding-top: 0.35rem; border-top: 1px solid var(--hairline-soft);">' +
                        chipsHtml +
                    '</div>' +
                '</details>';
            }});

            return html;
        }}

        function renderDiffHtmlInJs(result, isVerified, errorMsg, gradingMethod) {{
            let tierTag = '<span class="badge badge-brass" style="font-size: 0.65rem; letter-spacing: 0.04em;">TIER 3 // Structure Comparison</span>';
            if (gradingMethod === 'real_tests') {{
                tierTag = '<span class="badge badge-teal" style="font-size: 0.65rem; letter-spacing: 0.04em;">TIER 1 // REAL REPO TEST SUITE</span>';
            }} else if (gradingMethod === 'expected_output') {{
                tierTag = '<span class="badge badge-amber" style="font-size: 0.65rem; letter-spacing: 0.04em;">TIER 2 // EXPECTED OUTPUT</span>';
            }} else if (gradingMethod === 'fill_the_blanks') {{
                tierTag = '<span class="badge badge-teal" style="font-size: 0.65rem; letter-spacing: 0.04em;">TIER 3 // FILL THE BLANKS (SCOPED EVALUATION)</span>';
            }}

            let banner = '';
            if (isVerified) {{
                banner = '<div class="diff-banner success" style="background: rgba(45, 212, 191, 0.12); border: 1px solid var(--teal-border); color: var(--teal); padding: 0.65rem 0.85rem; border-radius: 4px; font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.75rem; font-weight: 600; margin-bottom: 0.65rem; display: flex; justify-content: space-between; align-items: center; gap: 0.4rem; flex-wrap: wrap;"><div style="display: flex; align-items: center; gap: 0.4rem;"><span>✓</span> VERIFIED: Milestone requirements fulfilled</div>' + tierTag + '</div>';
            }} else {{
                banner = '<div class="diff-banner failure" style="background: rgba(244, 63, 94, 0.12); border: 1px solid rgba(244, 63, 94, 0.35); color: var(--crimson); padding: 0.65rem 0.85rem; border-radius: 4px; font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.75rem; font-weight: 600; margin-bottom: 0.65rem; display: flex; justify-content: space-between; align-items: center; gap: 0.4rem; flex-wrap: wrap;"><div style="display: flex; align-items: center; gap: 0.4rem;"><span>⚠</span> VERIFICATION GAPS: Requirements not yet satisfied</div>' + tierTag + '</div>';
            }}

            const diff = (result && result.diff) ? result.diff : (result || {{}});
            const err = errorMsg || diff.error_message || diff.error || diff.grading_error;

            let errHtml = '';
            if (err) {{
                errHtml = '<div style="color: var(--crimson); font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.75rem; margin-bottom: 0.5rem; background: rgba(244,63,94,0.08); padding: 0.5rem; border-radius: 3px;">' + escapeHtml(err) + '</div>';
            }}

            // Handle Fill the Blanks grading results specially
            if (gradingMethod === 'fill_the_blanks' || diff.blank_details || diff.blanked_evaluated !== undefined) {{
                const blankDetails = diff.blank_details || [];
                const blankedCount = Number(diff.blanked_evaluated !== undefined ? diff.blanked_evaluated : blankDetails.length) || 0;
                const implementedCount = Number(diff.implemented_count !== undefined ? diff.implemented_count : blankDetails.filter(b => b.status === 'implemented').length) || 0;

                let implementedPills = '';
                let stubPills = '';

                blankDetails.forEach(function(b) {{
                    const name = escapeHtml(b.name || 'function');
                    if (b.status === 'implemented') {{
                        implementedPills += '<span style="display: inline-flex; align-items: center; gap: 0.3rem; background: rgba(45, 212, 191, 0.12); border: 1px solid var(--teal-border); color: var(--teal); padding: 0.2rem 0.5rem; border-radius: 3px; font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.75rem;">✓ ' + name + '() <span style="opacity: 0.75; font-size: 0.6875rem;">(implemented)</span></span> ';
                    }} else {{
                        const reason = escapeHtml(b.reason || 'unimplemented stub');
                        stubPills += '<span style="display: inline-flex; align-items: center; gap: 0.3rem; background: rgba(244, 63, 94, 0.12); border: 1px solid rgba(244, 63, 94, 0.35); color: var(--crimson); padding: 0.2rem 0.5rem; border-radius: 3px; font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.75rem;">✗ ' + name + '() <span style="opacity: 0.75; font-size: 0.6875rem;">(' + reason + ')</span></span> ';
                    }}
                }});

                let fillSectionsHtml = '<div style="font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.75rem; color: var(--text-secondary); margin-bottom: 0.4rem;">Scoped blanks evaluated: <strong>' + implementedCount + ' / ' + blankedCount + '</strong> completed.</div>';
                if (implementedPills) {{
                    const isAllDone = (implementedCount === blankedCount && blankedCount > 0);
                    const fillSummary = implementedCount + '/' + blankedCount + ' functions completed' + (isAllDone ? ' ✓' : '');
                    fillSectionsHtml += '<details class="matched-symbols-collapse" style="background: var(--panel); border: 1px solid var(--teal-border); border-radius: 4px; padding: 0.45rem 0.75rem; margin-bottom: 0.4rem;">' +
                        '<summary style="cursor: pointer; font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.72rem; font-weight: 600; color: var(--teal); display: flex; align-items: center; justify-content: space-between; user-select: none;">' +
                            '<span>IMPLEMENTED BLANKS (' + fillSummary + '):</span>' +
                            '<span style="font-size: 0.6875rem; opacity: 0.85; font-weight: normal;">View list ▾</span>' +
                        '</summary>' +
                        '<div style="display: flex; flex-wrap: wrap; gap: 0.35rem; margin-top: 0.5rem; padding-top: 0.4rem; border-top: 1px solid var(--hairline-soft);">' + implementedPills + '</div>' +
                    '</details>';
                }}
                if (stubPills) {{
                    fillSectionsHtml += '<div style="background: rgba(244, 63, 94, 0.06); border: 1px solid rgba(244, 63, 94, 0.25); border-radius: 4px; padding: 0.45rem 0.75rem; margin-bottom: 0.4rem;"><div style="font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.6875rem; color: var(--crimson); font-weight: 600; margin-bottom: 0.35rem;">UNIMPLEMENTED / STUB BLANKS:</div><div style="display: flex; flex-wrap: wrap; gap: 0.35rem;">' + stubPills + '</div></div>';
                }}

                return banner + errHtml + '<div style="display: flex; flex-direction: column; gap: 0.5rem; margin-top: 0.5rem;">' + fillSectionsHtml + '</div>';
            }}

            // Standard Guess It AST Diff rendering
            const present = diff.present_symbols || diff.present || [];
            const missing = diff.missing_symbols || diff.missing || [];
            const extra = diff.extra_symbols || diff.extra || [];

            let presentPills = '';
            present.forEach(function(s) {{
                const mat = s.matched || s.expected || s || {{}};
                const name = escapeHtml(typeof mat === 'object' ? (mat.name || '') : String(mat));
                const kind = escapeHtml(typeof mat === 'object' ? (mat.kind || 'symbol') : 'symbol');
                const argsStr = mat.args && mat.args.length ? '(' + mat.args.map(escapeHtml).join(', ') + ')' : '';
                presentPills += '<span style="display: inline-flex; align-items: center; gap: 0.3rem; background: rgba(45, 212, 191, 0.12); border: 1px solid var(--teal-border); color: var(--teal); padding: 0.2rem 0.5rem; border-radius: 3px; font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.75rem;">✓ ' + name + argsStr + ' <span style="opacity: 0.75; font-size: 0.6875rem;">(' + kind + ')</span></span> ';
            }});

            let missingPills = '';
            missing.forEach(function(s) {{
                const mat = s.expected || s || {{}};
                const name = escapeHtml(typeof mat === 'object' ? (mat.name || '') : String(mat));
                const kind = escapeHtml(typeof mat === 'object' ? (mat.kind || 'required') : 'required');
                missingPills += '<span style="display: inline-flex; align-items: center; gap: 0.3rem; background: rgba(244, 63, 94, 0.12); border: 1px solid rgba(244, 63, 94, 0.35); color: var(--crimson); padding: 0.2rem 0.5rem; border-radius: 3px; font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.75rem;">✗ ' + name + ' <span style="opacity: 0.75; font-size: 0.6875rem;">(' + kind + ')</span></span> ';
            }});

            let extraPills = '';
            extra.forEach(function(s) {{
                const mat = s.matched || s || {{}};
                const name = escapeHtml(typeof mat === 'object' ? (mat.name || '') : String(mat));
                const kind = escapeHtml(typeof mat === 'object' ? (mat.kind || 'extra') : 'extra');
                extraPills += '<span style="display: inline-flex; align-items: center; gap: 0.3rem; background: var(--panel-raised); border: 1px solid var(--hairline); color: var(--text-secondary); padding: 0.2rem 0.5rem; border-radius: 3px; font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.75rem;">+ ' + name + ' <span style="opacity: 0.75; font-size: 0.6875rem;">(' + kind + ')</span></span> ';
            }});

            const totalExpected = Number(present.length + missing.length) || 0;
            const isAllMatched = (missing.length === 0 && totalExpected > 0);
            const matchSummary = totalExpected > 0 ? ((Number(present.length) || 0) + '/' + totalExpected + ' symbols matched' + (isAllMatched ? ' ✓' : '')) : ((Number(present.length) || 0) + ' matched');

            let sectionsHtml = '';
            if (presentPills) {{
                sectionsHtml += '<details class="matched-symbols-collapse" style="background: var(--panel); border: 1px solid var(--teal-border); border-radius: 4px; padding: 0.45rem 0.75rem; margin-bottom: 0.4rem;">' +
                    '<summary style="cursor: pointer; font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.72rem; font-weight: 600; color: var(--teal); display: flex; align-items: center; justify-content: space-between; user-select: none;">' +
                        '<span>PRESENT &amp; MATCHED SYMBOLS (' + matchSummary + '):</span>' +
                        '<span style="font-size: 0.6875rem; opacity: 0.85; font-weight: normal;">View list ▾</span>' +
                    '</summary>' +
                    '<div style="display: flex; flex-wrap: wrap; gap: 0.35rem; margin-top: 0.5rem; padding-top: 0.4rem; border-top: 1px solid var(--hairline-soft);">' + presentPills + '</div>' +
                '</details>';
            }}
            if (missingPills) {{
                sectionsHtml += '<div style="background: rgba(244, 63, 94, 0.06); border: 1px solid rgba(244, 63, 94, 0.25); border-radius: 4px; padding: 0.45rem 0.75rem; margin-bottom: 0.4rem;"><div style="font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.6875rem; color: var(--crimson); font-weight: 600; margin-bottom: 0.35rem;">MISSING EXPECTED SYMBOLS (' + missing.length + '):</div><div style="display: flex; flex-wrap: wrap; gap: 0.35rem;">' + missingPills + '</div></div>';
            }}
            if (extraPills) {{
                sectionsHtml += '<div style="background: var(--panel); border: 1px solid var(--hairline); border-radius: 4px; padding: 0.45rem 0.75rem; margin-bottom: 0.4rem;"><div style="font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.6875rem; color: var(--text-tertiary); font-weight: 600; margin-bottom: 0.35rem;">EXTRA / AUXILIARY SYMBOLS (' + extra.length + '):</div><div style="display: flex; flex-wrap: wrap; gap: 0.35rem;">' + extraPills + '</div></div>';
            }}

            return banner + errHtml + '<div style="display: flex; flex-direction: column; gap: 0.5rem; margin-top: 0.5rem;">' + sectionsHtml + '</div>';
        }}

        function renderConsoleHtmlInJs(exec) {{
            if (!exec) return '';
            const eObj = (exec.execution) ? exec.execution : exec;
            const exitCode = (eObj.exit_code !== undefined && eObj.exit_code !== null) ? (Number(eObj.exit_code) || 0) : 0;
            const isSuccess = (exitCode === 0 && !eObj.timed_out && !eObj.memory_exceeded);
            const stdout = eObj.stdout || '';
            const stderr = eObj.stderr || '';
            const execMs = (eObj.execution_time_ms !== undefined && eObj.execution_time_ms !== null && Number(eObj.execution_time_ms) > 0) ? ((Number(eObj.execution_time_ms) || 0) + 'ms') : '';
            const exitBadgeClass = isSuccess ? 'badge-teal' : 'badge-crimson';
            const exitBadgeText = 'EXIT ' + exitCode + (eObj.timed_out ? ' (TIMED OUT)' : (eObj.memory_exceeded ? ' (OOM)' : ''));
            const dotColor = isSuccess ? 'teal' : 'crimson';

            let content = '';
            if (stdout) {{
                content += '<div style="color: var(--text-code); white-space: pre-wrap; word-break: break-all; margin-bottom: 0.5rem;">' + escapeHtml(stdout) + '</div>';
            }}
            if (stderr) {{
                content += '<div style="color: var(--crimson); white-space: pre-wrap; word-break: break-all; margin-top: 0.25rem;">' + escapeHtml(stderr) + '</div>';
            }}
            if (!stdout && !stderr) {{
                content = '<div style="color: var(--text-tertiary); font-style: italic;">(Process completed with no output)</div>';
            }}

            return '<div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; border-bottom: 1px solid var(--hairline); padding-bottom: 0.4rem;">' +
                '<div style="display: flex; align-items: center; gap: 0.5rem;">' +
                    '<span class="chip-dot ' + dotColor + '"></span>' +
                    '<span style="font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.72rem; font-weight: 600; color: var(--text-primary); text-transform: uppercase;">Execution Console</span>' +
                    '<span class="badge ' + exitBadgeClass + '" style="font-size: 0.65rem;">' + exitBadgeText + '</span>' +
                    (execMs ? '<span class="tag" style="font-size: 0.65rem;">' + execMs + '</span>' : '') +
                '</div>' +
                '<span style="font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.65rem; color: var(--text-tertiary);">UNMETERED PLAYGROUND</span>' +
            '</div>' +
            '<pre style="background: var(--bg-code); padding: 0.75rem; border-radius: 3px; border: 1px solid var(--hairline-soft); font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.78rem; line-height: 1.45; overflow-x: auto; margin: 0;"><code>' + content + '</code></pre>';
        }}

        async function runMilestoneCode(jobId, tier) {{
            const btn = document.getElementById('btn-run-' + tier);
            const spinner = document.getElementById('indicator-spinner-run-' + tier);
            const consolePanel = document.getElementById('console-output-panel-' + tier);

            let codeToRun = '';
            if (window.cmEditors && window.cmEditors[tier]) {{
                codeToRun = window.cmEditors[tier].getValue();
            }} else {{
                const ta = document.getElementById('code-editor-' + tier);
                codeToRun = ta ? ta.value : '';
            }}

            if (btn) btn.disabled = true;
            if (spinner) spinner.style.display = 'inline-flex';

            try {{
                const resp = await fetch('/api/attempts/' + jobId + '/' + tier + '/run', {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json'
                    }},
                    body: JSON.stringify({{
                        submitted_code: codeToRun,
                        code: codeToRun,
                        language: 'python'
                    }})
                }});

                if (!resp.ok) {{
                    if (resp.status === 503) {{
                        render503Notice(consolePanel, DEMO_VIDEO_URL);
                        return;
                    }}
                    const errData = await resp.json().catch(() => ({{}}));
                    const msg = errData.detail || ('HTTP ' + resp.status + ' execution error');
                    if (consolePanel) {{
                        consolePanel.style.display = 'block';
                        consolePanel.textContent = '';
                        const errBox = document.createElement('div');
                        errBox.style.cssText = "color: var(--crimson); font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem;";
                        errBox.textContent = 'Execution Error: ' + msg;
                        consolePanel.appendChild(errBox);
                    }}
                    return;
                }}

                const data = await resp.json();
                if (consolePanel) {{
                    consolePanel.style.display = 'block';
                    consolePanel.innerHTML = renderConsoleHtmlInJs(data);
                }}
            }} catch(e) {{
                console.error('Execution run failed', e);
                if (consolePanel) {{
                    consolePanel.style.display = 'block';
                    consolePanel.textContent = '';
                    const errBox = document.createElement('div');
                    errBox.style.cssText = "color: var(--crimson); font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem;";
                    errBox.textContent = 'Execution Network Error: ' + e.message;
                    consolePanel.appendChild(errBox);
                }}
            }} finally {{
                if (btn) btn.disabled = false;
                if (spinner) spinner.style.display = 'none';
            }}
        }}

        async function submitMilestoneCode(jobId, tier) {{
            const btn = document.getElementById('btn-submit-' + tier);
            const spinner = document.getElementById('indicator-spinner-' + tier);
            const diffPanel = document.getElementById('diff-output-panel-' + tier);
            const consolePanel = document.getElementById('console-output-panel-' + tier);
            const vessel = document.getElementById('milestone-vessel-' + tier);
            const vesselText = document.getElementById('milestone-vessel-text-' + tier);
            const statusBadge = document.getElementById('status-badge-' + tier);

            let submittedCode = '';
            if (window.cmEditors && window.cmEditors[tier]) {{
                submittedCode = window.cmEditors[tier].getValue();
            }} else {{
                const ta = document.getElementById('code-editor-' + tier);
                submittedCode = ta ? ta.value : '';
            }}

            if (btn) btn.disabled = true;
            if (spinner) spinner.style.display = 'inline-flex';

            try {{
                const resp = await fetch('/api/attempts/' + jobId + '/' + tier, {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json'
                    }},
                    body: JSON.stringify({{
                        submitted_code: submittedCode,
                        mode: 'guess'
                    }})
                }});

                if (!resp.ok) {{
                    if (resp.status === 503) {{
                        render503Notice(diffPanel, DEMO_VIDEO_URL);
                        return;
                    }}
                    const errData = await resp.json().catch(() => ({{}}));
                    const msg = errData.detail || ('HTTP ' + resp.status + ' error occurred');
                    if (diffPanel) {{
                        diffPanel.style.display = 'block';
                        diffPanel.textContent = '';
                        const errBox = document.createElement('div');
                        errBox.style.cssText = "color: var(--crimson); font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem;";
                        errBox.textContent = 'Verification Error: ' + msg;
                        diffPanel.appendChild(errBox);
                    }}
                    return;
                }}

                const data = await resp.json();
                const ver = data.verification || data;
                const isVerified = (ver.structurally_verified !== undefined) ? ver.structurally_verified : (ver.is_verified || (data.status === 'structurally_verified'));
                const diff = ver;
                const err = ver.error_message || ver.error || ver.grading_error;
                const gradingMethod = data.grading_method || (ver && ver.grading_method) || 'structural_only';

                if (diffPanel) {{
                    diffPanel.style.display = 'block';
                    diffPanel.innerHTML = renderDiffHtmlInJs(diff, isVerified, err, gradingMethod);
                }}

                // Render Sandbox Execution Result if returned
                if (data.execution && consolePanel) {{
                    consolePanel.style.display = 'block';
                    consolePanel.innerHTML = renderConsoleHtmlInJs(data.execution);
                }}

                // Update Visual Vessel State
                if (vessel) {{
                    if (isVerified) {{
                        vessel.className = 'milestone-vessel verified';
                        if (vesselText) vesselText.textContent = '✓';
                    }} else {{
                        vessel.className = 'milestone-vessel attempting';
                        if (vesselText) vesselText.textContent = String(tier).padStart(2, '0');
                    }}
                }}

                // Update Status Chip
                if (statusBadge) {{
                    if (isVerified) {{
                        statusBadge.className = 'badge badge-teal';
                        statusBadge.innerHTML = '<span class="chip-dot teal"></span> STRUCTURALLY VERIFIED';
                    }} else {{
                        statusBadge.className = 'badge badge-amber';
                        statusBadge.innerHTML = '<span class="chip-dot amber"></span> ATTEMPTING';
                    }}
                }}

                // Unlock hint and reveal buttons upon first submission
                const hintBtn = document.getElementById('btn-hint-' + tier);
                const revealBtn = document.getElementById('btn-reveal-' + tier);
                const lockedNotice = document.getElementById('hint-locked-notice-' + tier);
                if (hintBtn) hintBtn.style.display = 'inline-flex';
                if (revealBtn) revealBtn.style.display = 'inline-flex';
                if (lockedNotice) lockedNotice.style.display = 'none';
            }} catch(e) {{
                console.error('Submission failed', e);
                if (diffPanel) {{
                    diffPanel.style.display = 'block';
                    diffPanel.innerHTML = '<div style="color: var(--crimson); font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.8125rem;">Network Error: ' + escapeHtml(e.message) + '</div>';
                }}
            }} finally {{
                if (btn) btn.disabled = false;
                if (spinner) spinner.style.display = 'none';
            }}
        }}

        async function runMilestoneFillCode(jobId, tier) {{
            const btn = document.getElementById('btn-run-fill-' + tier);
            const spinner = document.getElementById('indicator-spinner-run-fill-' + tier);
            const consolePanel = document.getElementById('console-output-panel-fill-' + tier);

            let codeToRun = '';
            if (window.cmFillEditors && window.cmFillEditors[tier]) {{
                codeToRun = window.cmFillEditors[tier].getValue();
            }} else {{
                const ta = document.getElementById('code-editor-fill-' + tier);
                codeToRun = ta ? ta.value : '';
            }}

            if (btn) btn.disabled = true;
            if (spinner) spinner.style.display = 'inline-flex';

            try {{
                const resp = await fetch('/api/attempts/' + jobId + '/' + tier + '/run', {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json'
                    }},
                    body: JSON.stringify({{
                        submitted_code: codeToRun,
                        code: codeToRun,
                        language: 'python'
                    }})
                }});

                if (!resp.ok) {{
                    if (resp.status === 503) {{
                        render503Notice(consolePanel, DEMO_VIDEO_URL);
                        return;
                    }}
                    const errData = await resp.json().catch(() => ({{}}));
                    const msg = errData.detail || ('HTTP ' + resp.status + ' execution error');
                    if (consolePanel) {{
                        consolePanel.style.display = 'block';
                        consolePanel.textContent = '';
                        const errBox = document.createElement('div');
                        errBox.style.cssText = "color: var(--crimson); font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem;";
                        errBox.textContent = 'Execution Error: ' + msg;
                        consolePanel.appendChild(errBox);
                    }}
                    return;
                }}

                const data = await resp.json();
                if (consolePanel) {{
                    consolePanel.style.display = 'block';
                    consolePanel.innerHTML = renderConsoleHtmlInJs(data);
                }}
            }} catch(e) {{
                console.error('Fill execution run failed', e);
                if (consolePanel) {{
                    consolePanel.style.display = 'block';
                    consolePanel.textContent = '';
                    const errBox = document.createElement('div');
                    errBox.style.cssText = "color: var(--crimson); font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem;";
                    errBox.textContent = 'Execution Network Error: ' + e.message;
                    consolePanel.appendChild(errBox);
                }}
            }} finally {{
                if (btn) btn.disabled = false;
                if (spinner) spinner.style.display = 'none';
            }}
        }}

        async function submitMilestoneFillCode(jobId, tier) {{
            const btn = document.getElementById('btn-submit-fill-' + tier);
            const spinner = document.getElementById('indicator-spinner-fill-' + tier);
            const diffPanel = document.getElementById('diff-output-panel-fill-' + tier);
            const consolePanel = document.getElementById('console-output-panel-fill-' + tier);
            const vessel = document.getElementById('milestone-vessel-' + tier);
            const vesselText = document.getElementById('milestone-vessel-text-' + tier);
            const statusBadge = document.getElementById('status-badge-' + tier);

            let submittedCode = '';
            if (window.cmFillEditors && window.cmFillEditors[tier]) {{
                submittedCode = window.cmFillEditors[tier].getValue();
            }} else {{
                const ta = document.getElementById('code-editor-fill-' + tier);
                submittedCode = ta ? ta.value : '';
            }}

            const currentIdx = (window.activeFillFileIdx && window.activeFillFileIdx[tier] !== undefined) ? window.activeFillFileIdx[tier] : 0;
            const targetFile = (window.fillFilesData && window.fillFilesData[tier] && window.fillFilesData[tier][currentIdx]) ? window.fillFilesData[tier][currentIdx].path : undefined;

            if (btn) btn.disabled = true;
            if (spinner) spinner.style.display = 'inline-flex';

            try {{
                const resp = await fetch('/api/attempts/' + jobId + '/' + tier, {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json'
                    }},
                    body: JSON.stringify({{
                        submitted_code: submittedCode,
                        mode: 'fill',
                        target_file: targetFile
                    }})
                }});

                if (!resp.ok) {{
                    if (resp.status === 503) {{
                        render503Notice(diffPanel, DEMO_VIDEO_URL);
                        return;
                    }}
                    const errData = await resp.json().catch(() => ({{}}));
                    const msg = errData.detail || ('HTTP ' + resp.status + ' error occurred');
                    if (diffPanel) {{
                        diffPanel.style.display = 'block';
                        diffPanel.textContent = '';
                        const errBox = document.createElement('div');
                        errBox.style.cssText = "color: var(--crimson); font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem;";
                        errBox.textContent = 'Verification Error: ' + msg;
                        diffPanel.appendChild(errBox);
                    }}
                    return;
                }}

                const data = await resp.json();
                const ver = data.verification || data;
                const isVerified = (ver.structurally_verified !== undefined) ? ver.structurally_verified : (ver.is_verified || (data.status === 'structurally_verified'));
                const diff = ver;
                const err = ver.error_message || ver.error || ver.grading_error;
                const gradingMethod = data.grading_method || (ver && ver.grading_method) || 'fill_the_blanks';

                if (diffPanel) {{
                    diffPanel.style.display = 'block';
                    diffPanel.innerHTML = renderDiffHtmlInJs(diff, isVerified, err, gradingMethod);
                }}

                // Render Sandbox Execution Result if returned
                if (data.execution && consolePanel) {{
                    consolePanel.style.display = 'block';
                    consolePanel.innerHTML = renderConsoleHtmlInJs(data.execution);
                }}

                // Update Visual Vessel State
                if (vessel) {{
                    if (isVerified) {{
                        vessel.className = 'milestone-vessel verified';
                        if (vesselText) vesselText.textContent = '✓';
                    }} else {{
                        vessel.className = 'milestone-vessel attempting';
                        if (vesselText) vesselText.textContent = String(tier).padStart(2, '0');
                    }}
                }}

                // Update Status Chip
                if (statusBadge) {{
                    if (isVerified) {{
                        statusBadge.className = 'badge badge-teal';
                        statusBadge.innerHTML = '<span class="chip-dot teal"></span> STRUCTURALLY VERIFIED';
                    }} else {{
                        statusBadge.className = 'badge badge-amber';
                        statusBadge.innerHTML = '<span class="chip-dot amber"></span> ATTEMPTING';
                    }}
                }}
            }} catch(e) {{
                console.error('Fill submission failed', e);
                if (diffPanel) {{
                    diffPanel.style.display = 'block';
                    diffPanel.innerHTML = '<div style="color: var(--crimson); font-family: \\'IBM Plex Mono\\', monospace; font-size: 0.8125rem;">Network Error: ' + escapeHtml(e.message) + '</div>';
                }}
            }} finally {{
                if (btn) btn.disabled = false;
                if (spinner) spinner.style.display = 'none';
            }}
        }}

        const HINT_CONFIRM_COPY_1 = "{HintEngine.SELECTED_HINT_1_CONFIRM}";
        const HINT_CONFIRM_COPY_2 = "{HintEngine.CONFIRM_HINT_2_COPY}";
        const REVEAL_CONFIRM_COPY = "{HintEngine.CONFIRM_REVEAL_COPY}";

        function openHintConfirmModal(jobId, tier, mode) {{
            const btnId = (mode === 'fill') ? ('btn-hint-fill-' + tier) : ('btn-hint-' + tier);
            const hintBtn = document.getElementById(btnId) || document.getElementById('btn-hint-' + tier);
            const level = parseInt(hintBtn ? hintBtn.getAttribute('data-hint-level') || '0' : '0', 10);
            const box = document.getElementById('hint-confirm-box-' + tier);
            const titleEl = document.getElementById('hint-confirm-title-' + tier);
            const textEl = document.getElementById('hint-confirm-text-' + tier);
            const actionBtn = document.getElementById('btn-confirm-hint-action-' + tier);

            if (level >= 2) return;

            if (actionBtn) {{
                actionBtn.setAttribute('data-target-mode', mode || 'guess');
            }}

            if (level === 0) {{
                if (titleEl) titleEl.textContent = 'Hint Confirmation // Hint 1';
                if (textEl) textEl.textContent = HINT_CONFIRM_COPY_1;
                if (actionBtn) actionBtn.textContent = 'Yes, Reveal Conceptual Hint';
            }} else {{
                if (titleEl) titleEl.textContent = 'Target Symbol Gate // Hint 2';
                if (textEl) textEl.textContent = HINT_CONFIRM_COPY_2;
                if (actionBtn) actionBtn.textContent = 'Yes, Reveal Missing Target Symbols';
            }}

            if (box) box.style.display = 'block';
        }}

        function cancelHintConfirm(tier) {{
            const box = document.getElementById('hint-confirm-box-' + tier);
            if (box) box.style.display = 'none';
        }}

        async function confirmAndFetchHint(jobId, tier) {{
            const box = document.getElementById('hint-confirm-box-' + tier);
            const actionBtn = document.getElementById('btn-confirm-hint-action-' + tier);
            const mode = (actionBtn ? actionBtn.getAttribute('data-target-mode') : 'guess') || 'guess';
            const hintBtn = document.getElementById('btn-hint-' + tier);
            const hintBtnText = document.getElementById('btn-hint-text-' + tier);
            const hintFillBtn = document.getElementById('btn-hint-fill-' + tier);
            const hintFillBtnText = document.getElementById('btn-hint-fill-text-' + tier);

            if (actionBtn) actionBtn.disabled = true;

            try {{
                const url = '/api/attempts/' + jobId + '/' + tier + '/hint' + (mode === 'fill' ? '?mode=fill' : '');
                const resp = await fetch(url, {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }}
                }});

                if (!resp.ok) {{
                    const err = await resp.json().catch(() => ({{}}));
                    alert(err.detail || 'Error requesting hint');
                    return;
                }}

                const data = await resp.json();
                const level = data.hint_level_revealed;

                if (box) box.style.display = 'none';

                if (data.hint_1) {{
                    const p1 = document.getElementById('hint-1-panel-' + tier);
                    const t1 = document.getElementById('hint-1-text-' + tier);
                    if (p1) p1.style.display = 'block';
                    if (t1) t1.textContent = data.hint_1;
                }}

                if (data.hint_2) {{
                    const p2 = document.getElementById('hint-2-panel-' + tier);
                    const t2 = document.getElementById('hint-2-text-' + tier);
                    if (p2) p2.style.display = 'block';
                    if (t2) t2.textContent = data.hint_2;
                }}

                [hintBtn, hintFillBtn].forEach(function(btn) {{
                    if (btn) {{
                        btn.setAttribute('data-hint-level', String(level));
                        if (level >= 2) btn.disabled = true;
                    }}
                }});

                if (level === 1) {{
                    if (hintBtnText) hintBtnText.textContent = 'Request Next Hint (Hint 2)';
                    if (hintFillBtnText) hintFillBtnText.textContent = 'Request Next Hint (Hint 2)';
                }} else if (level >= 2) {{
                    if (hintBtnText) hintBtnText.textContent = 'Hints Unlocked (2/2)';
                    if (hintFillBtnText) hintFillBtnText.textContent = 'Hints Unlocked (2/2)';
                }}
            }} catch(e) {{
                console.error('Failed to retrieve hint', e);
                alert('Network error while requesting hint');
            }} finally {{
                if (actionBtn) actionBtn.disabled = false;
            }}
        }}

        function openRevealConfirmModal(jobId, tier, mode) {{
            const box = document.getElementById('reveal-confirm-box-' + tier);
            const actionBtn = document.getElementById('btn-confirm-reveal-action-' + tier);
            if (actionBtn) {{
                actionBtn.setAttribute('data-target-mode', mode || 'guess');
            }}
            if (box) box.style.display = 'block';
        }}

        function cancelRevealConfirm(tier) {{
            const box = document.getElementById('reveal-confirm-box-' + tier);
            if (box) box.style.display = 'none';
        }}

        async function confirmAndRevealImplementation(jobId, tier) {{
            const box = document.getElementById('reveal-confirm-box-' + tier);
            const actionBtn = document.getElementById('btn-confirm-reveal-action-' + tier);
            const mode = (actionBtn ? actionBtn.getAttribute('data-target-mode') : 'guess') || 'guess';
            const revealBtn = document.getElementById('btn-reveal-' + tier);
            const revealBtnText = document.getElementById('btn-reveal-text-' + tier);
            const revealFillBtn = document.getElementById('btn-reveal-fill-' + tier);
            const revealFillBtnText = document.getElementById('btn-reveal-fill-text-' + tier);

            if (actionBtn) actionBtn.disabled = true;

            try {{
                const url = '/api/attempts/' + jobId + '/' + tier + '/reveal' + (mode === 'fill' ? '?mode=fill' : '');
                const resp = await fetch(url, {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }}
                }});

                if (!resp.ok) {{
                    const err = await resp.json().catch(() => ({{}}));
                    alert(err.detail || 'Error revealing reference implementation');
                    return;
                }}

                const data = await resp.json();
                if (box) box.style.display = 'none';

                const refPanel = document.getElementById('reference-panel-' + tier);
                const refCode = document.getElementById('reference-code-' + tier);
                if (refPanel) refPanel.style.display = 'block';
                if (refCode && data.reference_implementation) {{
                    refCode.textContent = data.reference_implementation.reference_code || '';
                }}

                if (revealBtnText) {{
                    revealBtnText.textContent = 'Reference Revealed';
                }}
                if (revealFillBtnText) {{
                    revealFillBtnText.textContent = 'Reference Revealed';
                }}
            }} catch(e) {{
                console.error('Failed to reveal implementation', e);
                alert('Network error while revealing implementation');
            }} finally {{
                if (actionBtn) actionBtn.disabled = false;
            }}
        }}

        async function markMilestoneAsReviewed(jobId, tier) {{
            const btn = document.getElementById('btn-review-' + tier);
            const btnText = document.getElementById('btn-review-text-' + tier);
            const spinner = document.getElementById('indicator-spinner-review-' + tier);
            const vessel = document.getElementById('milestone-vessel-' + tier);
            const vesselText = document.getElementById('milestone-vessel-text-' + tier);
            const statusBadge = document.getElementById('status-badge-' + tier);

            if (btn) btn.disabled = true;
            if (spinner) spinner.style.display = 'inline-flex';

            try {{
                const resp = await fetch('/api/attempts/' + jobId + '/' + tier + '/review', {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json'
                    }}
                }});

                if (!resp.ok) {{
                    const errData = await resp.json().catch(() => ({{}}));
                    const msg = errData.detail || ('HTTP ' + resp.status + ' review error');
                    alert('Failed to mark milestone as reviewed: ' + msg);
                    return;
                }}

                const data = await resp.json();
                
                // Update Visual Vessel State
                if (vessel) {{
                    vessel.className = 'milestone-vessel verified';
                    if (vesselText) vesselText.textContent = '✓';
                }}

                // Update Status Badge
                if (statusBadge) {{
                    statusBadge.className = 'badge badge-teal';
                    statusBadge.innerHTML = '<span class="chip-dot teal"></span> STRUCTURALLY VERIFIED';
                }}

                // Update button text
                if (btnText) {{
                    btnText.textContent = 'Reviewed & Verified ✓';
                }}
            }} catch(e) {{
                console.error('Mark as reviewed failed', e);
                alert('Network error while marking milestone as reviewed: ' + e.message);
            }} finally {{
                if (btn) btn.disabled = false;
                if (spinner) spinner.style.display = 'none';
            }}
        }}

        function switchMilestoneMode(tier, mode) {{
            const fillBtn = document.getElementById('mode-btn-fill-' + tier);
            if (mode === 'fill' && fillBtn && fillBtn.disabled) {{
                return;
            }}

            try {{
                localStorage.setItem('backtrace_milestone_mode', mode);
            }} catch(e) {{}}

            const guessWorkspace = document.getElementById('workspace-guess-' + tier);
            const readWorkspace = document.getElementById('workspace-read-' + tier);
            const fillWorkspace = document.getElementById('workspace-fill-' + tier);
            const guessBtn = document.getElementById('mode-btn-guess-' + tier);
            const readBtn = document.getElementById('mode-btn-read-' + tier);

            // Reset all 3 buttons
            [guessBtn, fillBtn, readBtn].forEach(b => {{
                if (b && !b.disabled) {{
                    b.style.background = 'transparent';
                    b.style.color = 'var(--text-secondary)';
                    b.style.boxShadow = 'none';
                    b.classList.remove('active');
                }}
            }});

            if (mode === 'read') {{
                if (guessWorkspace) guessWorkspace.style.display = 'none';
                if (fillWorkspace) fillWorkspace.style.display = 'none';
                if (readWorkspace) readWorkspace.style.display = 'block';
                if (readBtn) {{
                    readBtn.style.background = 'var(--panel)';
                    readBtn.style.color = 'var(--teal)';
                    readBtn.style.boxShadow = '0 1px 3px rgba(0,0,0,0.2)';
                    readBtn.classList.add('active');
                }}
            }} else if (mode === 'fill') {{
                if (guessWorkspace) guessWorkspace.style.display = 'none';
                if (readWorkspace) readWorkspace.style.display = 'none';
                if (fillWorkspace) fillWorkspace.style.display = 'block';
                if (fillBtn) {{
                    fillBtn.style.background = 'var(--panel)';
                    fillBtn.style.color = 'var(--teal)';
                    fillBtn.style.boxShadow = '0 1px 3px rgba(0,0,0,0.2)';
                    fillBtn.classList.add('active');
                }}
                if (window.cmFillEditors && window.cmFillEditors[tier] && typeof window.cmFillEditors[tier].refresh === 'function') {{
                    setTimeout(() => {{ window.cmFillEditors[tier].refresh(); }}, 20);
                }}
            }} else {{
                if (readWorkspace) readWorkspace.style.display = 'none';
                if (fillWorkspace) fillWorkspace.style.display = 'none';
                if (guessWorkspace) guessWorkspace.style.display = 'block';
                if (guessBtn) {{
                    guessBtn.style.background = 'var(--panel)';
                    guessBtn.style.color = 'var(--brass)';
                    guessBtn.style.boxShadow = '0 1px 3px rgba(0,0,0,0.2)';
                    guessBtn.classList.add('active');
                }}
                if (window.cmEditors && window.cmEditors[tier] && typeof window.cmEditors[tier].refresh === 'function') {{
                    setTimeout(() => {{ window.cmEditors[tier].refresh(); }}, 20);
                }}
            }}
        }}

        function switchMilestoneGuessFile(tier, fileIdx, filePath) {{
            window.guessFileDrafts[tier] = window.guessFileDrafts[tier] || {{}};
            const prevIdx = (window.activeGuessFileIdx[tier] !== undefined) ? window.activeGuessFileIdx[tier] : 0;

            // Save currently active draft
            let currentCode = '';
            if (window.cmEditors && window.cmEditors[tier]) {{
                currentCode = window.cmEditors[tier].getValue();
            }} else {{
                const ta = document.getElementById('code-editor-' + tier);
                currentCode = ta ? ta.value : '';
            }}
            window.guessFileDrafts[tier][prevIdx] = currentCode;

            // Update active tab buttons
            const tabs = document.querySelectorAll('[id^="guess-tab-btn-' + tier + '-"]');
            tabs.forEach(t => {{
                t.style.background = 'transparent';
                t.style.color = 'var(--text-secondary)';
                t.style.borderColor = 'var(--hairline)';
                t.classList.remove('active');
            }});

            const activeTab = document.getElementById('guess-tab-btn-' + tier + '-' + fileIdx);
            if (activeTab) {{
                activeTab.style.background = 'var(--panel)';
                activeTab.style.color = 'var(--brass)';
                activeTab.style.borderColor = 'var(--brass-border)';
                activeTab.classList.add('active');
            }}

            // Update target filename label in task instructions banner
            const targetNameEl = document.getElementById('guess-target-filename-' + tier);
            if (targetNameEl && filePath) {{
                targetNameEl.textContent = filePath;
            }}

            // Restore draft for the newly selected file (defaulting to starter signature scaffold if no draft yet)
            let newDraft = window.guessFileDrafts[tier][fileIdx];
            if (newDraft === undefined) {{
                const fileData = (window.fillFilesData && window.fillFilesData[tier] && window.fillFilesData[tier][fileIdx]) ? window.fillFilesData[tier][fileIdx] : null;
                if (fileData && fileData.scaffold_code && fileData.has_real_source !== false) {{
                    newDraft = fileData.scaffold_code;
                }} else {{
                    newDraft = '';
                }}
            }}
            if (window.cmEditors && window.cmEditors[tier]) {{
                window.cmEditors[tier].setValue(newDraft);
                setTimeout(() => {{ window.cmEditors[tier].refresh(); }}, 20);
            }}
            const ta = document.getElementById('code-editor-' + tier);
            if (ta) ta.value = newDraft;

            // Update starter code unavailable notice visibility
            const starterNoticeEl = document.getElementById('starter-unavailable-notice-' + tier);
            if (starterNoticeEl) {{
                const fileData = (window.fillFilesData && window.fillFilesData[tier] && window.fillFilesData[tier][fileIdx]) ? window.fillFilesData[tier][fileIdx] : null;
                if (fileData && fileData.has_scaffold === false && (!newDraft || !newDraft.trim())) {{
                    starterNoticeEl.style.display = 'flex';
                }} else {{
                    starterNoticeEl.style.display = 'none';
                }}
            }}

            window.activeGuessFileIdx[tier] = fileIdx;
        }}

        function switchMilestoneFillFile(tier, fileIdx, filePath) {{
            window.fillFileDrafts[tier] = window.fillFileDrafts[tier] || {{}};
            const prevIdx = (window.activeFillFileIdx[tier] !== undefined) ? window.activeFillFileIdx[tier] : 0;

            // Save currently active draft
            let currentCode = '';
            if (window.cmFillEditors && window.cmFillEditors[tier]) {{
                currentCode = window.cmFillEditors[tier].getValue();
            }} else {{
                const ta = document.getElementById('code-editor-fill-' + tier);
                currentCode = ta ? ta.value : '';
            }}
            window.fillFileDrafts[tier][prevIdx] = currentCode;

            // Update active tab buttons
            const tabs = document.querySelectorAll('[id^="fill-tab-btn-' + tier + '-"]');
            tabs.forEach(t => {{
                t.style.background = 'transparent';
                t.style.color = 'var(--text-secondary)';
                t.style.borderColor = 'var(--hairline)';
                t.classList.remove('active');
            }});

            const activeTab = document.getElementById('fill-tab-btn-' + tier + '-' + fileIdx);
            if (activeTab) {{
                activeTab.style.background = 'var(--panel)';
                activeTab.style.color = 'var(--teal)';
                activeTab.style.borderColor = 'var(--teal-border)';
                activeTab.classList.add('active');
            }}

            // Look up target file data
            const fileData = (window.fillFilesData && window.fillFilesData[tier] && window.fillFilesData[tier][fileIdx]) ? window.fillFilesData[tier][fileIdx] : null;

            // Update target filename label in task instructions banner
            const targetNameEl = document.getElementById('fill-target-filename-' + tier);
            if (targetNameEl && fileData) {{
                targetNameEl.textContent = fileData.filename || filePath;
            }}

            // Update blanked chips
            const chipsEl = document.getElementById('fill-blanked-chips-' + tier);
            if (chipsEl && fileData) {{
                chipsEl.innerHTML = renderGroupedFillChips(fileData.blanked_functions, fileData.reason);
            }}

            // Restore draft or initial scaffold code
            let targetCode = '';
            if (window.fillFileDrafts[tier][fileIdx] !== undefined) {{
                targetCode = window.fillFileDrafts[tier][fileIdx];
            }} else if (fileData && fileData.scaffold_code) {{
                targetCode = fileData.scaffold_code;
            }}

            if (window.cmFillEditors && window.cmFillEditors[tier]) {{
                window.cmFillEditors[tier].setValue(targetCode);
                setTimeout(() => {{ window.cmFillEditors[tier].refresh(); }}, 20);
            }}
            const ta = document.getElementById('code-editor-fill-' + tier);
            if (ta) ta.value = targetCode;

            window.activeFillFileIdx[tier] = fileIdx;
        }}

        function switchMilestoneReadFile(tier, fileIdx) {{
            const panes = document.querySelectorAll('[id^="read-file-pane-' + tier + '-"]');
            panes.forEach(p => {{ p.style.display = 'none'; }});

            const targetPane = document.getElementById('read-file-pane-' + tier + '-' + fileIdx);
            if (targetPane) targetPane.style.display = 'block';

            const tabs = document.querySelectorAll('[id^="read-tab-btn-' + tier + '-"]');
            tabs.forEach(t => {{
                t.style.background = 'transparent';
                t.style.color = 'var(--text-secondary)';
                t.style.borderColor = 'var(--hairline)';
                t.classList.remove('active');
            }});

            const activeTab = document.getElementById('read-tab-btn-' + tier + '-' + fileIdx);
            if (activeTab) {{
                activeTab.style.background = 'var(--panel)';
                activeTab.style.color = 'var(--teal)';
                activeTab.style.borderColor = 'var(--teal-border)';
                activeTab.classList.add('active');
            }}
        }}

        function initMilestoneModes() {{
            let savedMode = 'guess';
            try {{
                savedMode = localStorage.getItem('backtrace_milestone_mode') || 'guess';
            }} catch(e) {{}}

            if (savedMode === 'read' || savedMode === 'fill') {{
                document.querySelectorAll('[id^="milestone-editor-card-"]').forEach(el => {{
                    const tierStr = el.id.replace('milestone-editor-card-', '');
                    const tier = parseInt(tierStr, 10);
                    if (!isNaN(tier)) {{
                        switchMilestoneMode(tier, savedMode);
                    }}
                }});
            }}
        }}

        // Graph Search Filter
        function filterDagNodes(query) {{
            query = (query || '').toLowerCase().trim();
            const nodes = document.querySelectorAll('.dag-node');
            const edges = document.querySelectorAll('.dag-edge');
            
            if (!query) {{
                nodes.forEach(n => {{ n.style.opacity = '1'; }});
                edges.forEach(e => {{ e.style.opacity = '0.45'; e.setAttribute('stroke', 'var(--hairline-strong)'); }});
                return;
            }}
            
            const matchedIds = new Set();
            nodes.forEach(n => {{
                const id = (n.getAttribute('data-node-id') || '').toLowerCase();
                const domain = (n.getAttribute('data-domain') || '').toLowerCase();
                if (id.includes(query) || domain.includes(query)) {{
                    n.style.opacity = '1';
                    matchedIds.add(n.getAttribute('data-node-id'));
                }} else {{
                    n.style.opacity = '0.15';
                }}
            }});
            
            edges.forEach(e => {{
                const src = e.getAttribute('data-source');
                const tgt = e.getAttribute('data-target');
                if (matchedIds.has(src) || matchedIds.has(tgt)) {{
                    e.style.opacity = '0.9';
                    e.setAttribute('stroke', 'var(--brass)');
                }} else {{
                    e.style.opacity = '0.08';
                }}
            }});
        }}

        // Hover node highlighting
        function hoverDagNode(nodeId) {{
            const nodes = document.querySelectorAll('.dag-node');
            const edges = document.querySelectorAll('.dag-edge');
            
            const connectedSources = new Set();
            const connectedTargets = new Set();
            
            edges.forEach(e => {{
                const src = e.getAttribute('data-source');
                const tgt = e.getAttribute('data-target');
                if (src === nodeId) {{
                    connectedTargets.add(tgt);
                    e.style.opacity = '1';
                    e.setAttribute('stroke', 'var(--brass)');
                    e.setAttribute('stroke-width', '2.5');
                    e.setAttribute('marker-end', 'url(#dag-arrow-active)');
                }} else if (tgt === nodeId) {{
                    connectedSources.add(src);
                    e.style.opacity = '1';
                    e.setAttribute('stroke', 'var(--teal)');
                    e.setAttribute('stroke-width', '2.5');
                    e.setAttribute('marker-end', 'url(#dag-arrow-active)');
                }} else {{
                    e.style.opacity = '0.1';
                }}
            }});
            
            nodes.forEach(n => {{
                const id = n.getAttribute('data-node-id');
                if (id === nodeId || connectedSources.has(id) || connectedTargets.has(id)) {{
                    n.style.opacity = '1';
                }} else {{
                    n.style.opacity = '0.2';
                }}
            }});
        }}

        function unhoverDagNode() {{
            const searchVal = document.getElementById('dag-search-input')?.value;
            if (searchVal) {{
                filterDagNodes(searchVal);
                return;
            }}
            const nodes = document.querySelectorAll('.dag-node');
            const edges = document.querySelectorAll('.dag-edge');
            nodes.forEach(n => {{ n.style.opacity = '1'; }});
            edges.forEach(e => {{
                e.style.opacity = '0.45';
                e.setAttribute('stroke', 'var(--hairline-strong)');
                e.setAttribute('stroke-width', '1.5');
                e.setAttribute('marker-end', 'url(#dag-arrow)');
            }});
        }}

        // Node Inspector
        function selectDagNode(nodeId) {{
            const node = GRAPH_NODES.find(n => n.id === nodeId);
            const inspector = document.getElementById('dag-node-inspector');
            if (!node || !inspector) return;
            
            inspector.style.display = 'block';
            document.getElementById('inspect-label').textContent = node.label || node.id;
            document.getElementById('inspect-path').textContent = node.path || node.id;
            document.getElementById('inspect-tier').textContent = 'Tier ' + (node.tier !== undefined ? node.tier : '—');
            document.getElementById('inspect-domain').textContent = (node.domain || 'CORE').toUpperCase();
            
            const dot = document.getElementById('inspect-dot');
            const conf = (node.confidence || 'high').toLowerCase();
            dot.className = 'chip-dot ' + (conf === 'high' ? 'teal' : (conf === 'medium' ? 'amber' : 'crimson'));
            
            const exports = node.exports || [];
            document.getElementById('inspect-exports').textContent = exports.length ? exports.join(', ') : 'No public exports declared';
            
            // Inbound & outbound deps
            const inDeps = GRAPH_EDGES.filter(e => e.target === nodeId).map(e => e.source);
            const outDeps = GRAPH_EDGES.filter(e => e.source === nodeId).map(e => e.target);
            
            let depStr = '';
            if (outDeps.length) depStr += 'Imports (' + outDeps.length + '): ' + outDeps.join(', ');
            if (inDeps.length) depStr += (depStr ? ' | ' : '') + 'Imported By (' + inDeps.length + '): ' + inDeps.join(', ');
            document.getElementById('inspect-deps').textContent = depStr || 'Isolated / Leaf Node';
            
            inspector.scrollIntoView({{ behavior: 'smooth', block: 'nearest' }});
        }}

        function closeDagInspector() {{
            const inspector = document.getElementById('dag-node-inspector');
            if (inspector) inspector.style.display = 'none';
        }}

        function resetDagZoom() {{
            const input = document.getElementById('dag-search-input');
            if (input) input.value = '';
            unhoverDagNode();
            closeDagInspector();
            const container = document.getElementById('dag-visual-container');
            if (container) container.scrollLeft = 0;
        }}

        function toggleGraphViewMode() {{
            const visual = document.getElementById('dag-visual-container');
            const table = document.getElementById('dag-table-container');
            const btn = document.getElementById('toggle-view-btn');
            if (!visual || !table || !btn) return;
            
            if (visual.style.display === 'none') {{
                visual.style.display = 'block';
                table.style.display = 'none';
                btn.textContent = 'Table Catalog';
            }} else {{
                visual.style.display = 'none';
                table.style.display = 'block';
                btn.textContent = 'Visual Graph';
            }}
        }}

        function toggleDagLegend() {{
            const panel = document.getElementById('dag-legend-panel');
            const btn = document.getElementById('toggle-legend-btn');
            if (!panel || !btn) return;
            if (panel.style.display === 'none') {{
                panel.style.display = 'flex';
                btn.classList.remove('btn-primary');
                btn.classList.add('btn-secondary');
            }} else {{
                panel.style.display = 'none';
                btn.classList.remove('btn-secondary');
                btn.classList.add('btn-primary');
            }}
        }}

        // Fullscreen toggle for Dependency Graph
        function toggleGraphFullscreen(forceState) {{
            const card = document.getElementById('section-graph');
            const btn = document.getElementById('dag-fullscreen-btn');
            const container = document.getElementById('dag-visual-container');
            if (!card || !btn) return;

            // Capture scroll position before toggle to preserve pan state
            const scrollLeft = container ? container.scrollLeft : 0;
            const scrollTop = container ? container.scrollTop : 0;

            if (typeof forceState === 'boolean') {{
                if (forceState) {{
                    card.classList.add('graph-fullscreen');
                }} else {{
                    card.classList.remove('graph-fullscreen');
                }}
            }} else {{
                card.classList.toggle('graph-fullscreen');
            }}

            const isFullscreen = card.classList.contains('graph-fullscreen');

            btn.innerHTML = isFullscreen ? '✕ Minimize' : '⛶ Maximize';
            btn.title = isFullscreen ? 'Exit Fullscreen' : 'Toggle Fullscreen';

            // Restore scroll position after layout reflow to preserve pan/zoom
            requestAnimationFrame(() => {{
                if (container) {{
                    container.scrollLeft = scrollLeft;
                    container.scrollTop = scrollTop;
                }}
            }});
        }}

        document.addEventListener('keydown', function(e) {{
            if (e.key === 'Escape') {{
                const card = document.getElementById('section-graph');
                if (card && card.classList.contains('graph-fullscreen')) {{
                    toggleGraphFullscreen(false);
                }}
            }}
        }});

        window.addEventListener('pagehide', function() {{
            const card = document.getElementById('section-graph');
            if (card && card.classList.contains('graph-fullscreen')) {{
                toggleGraphFullscreen(false);
            }}
        }});

        // Quiz answer verification
        function verifyQuizAnswer(qNum, correctIdx) {{
            const radios = document.getElementsByName('quiz_q_' + qNum);
            let selectedVal = null;
            for (const r of radios) {{
                if (r.checked) {{
                    selectedVal = parseInt(r.value, 10);
                    break;
                }}
            }}
            const feedback = document.getElementById('quiz-feedback-' + qNum);
            const explanation = document.getElementById('quiz-explanation-' + qNum);
            if (!feedback) return;
            
            feedback.style.display = 'inline-block';
            if (selectedVal === null) {{
                feedback.style.background = 'var(--amber-soft)';
                feedback.style.color = 'var(--amber)';
                feedback.style.border = '1px solid var(--amber)';
                feedback.textContent = 'Please select an answer first';
                return;
            }}
            
            if (selectedVal === correctIdx) {{
                feedback.style.background = 'var(--teal-soft)';
                feedback.style.color = 'var(--teal)';
                feedback.style.border = '1px solid var(--teal-border)';
                feedback.textContent = '✓ Correct — Verified Invariant';
            }} else {{
                feedback.style.background = 'var(--crimson-soft)';
                feedback.style.color = 'var(--crimson)';
                feedback.style.border = '1px solid var(--crimson)';
                feedback.textContent = '✗ Incorrect Selection';
            }}
            if (explanation) {{
                explanation.style.display = 'block';
            }}
        }}

        // Report Tab Navigation
        const VALID_REPORT_TABS = ['overview', 'graph', 'milestones', 'quiz'];

        function switchReportTab(tabKey, updateHash = true) {{
            if (!VALID_REPORT_TABS.includes(tabKey)) {{
                tabKey = 'overview';
            }}

            // If switching away from graph, exit fullscreen cleanly first
            if (tabKey !== 'graph') {{
                const graphCard = document.getElementById('section-graph');
                if (graphCard && graphCard.classList.contains('graph-fullscreen')) {{
                    toggleGraphFullscreen(false);
                }}
            }}

            VALID_REPORT_TABS.forEach(t => {{
                const btn = document.getElementById('tab-btn-' + t);
                const pane = document.getElementById('tab-pane-' + t);
                if (btn) {{
                    if (t === tabKey) {{
                        btn.classList.add('active');
                        btn.setAttribute('aria-selected', 'true');
                    }} else {{
                        btn.classList.remove('active');
                        btn.setAttribute('aria-selected', 'false');
                    }}
                }}
                if (pane) {{
                    pane.style.display = (t === tabKey) ? 'block' : 'none';
                }}
            }});

            if (updateHash && window.location.hash !== '#' + tabKey) {{
                history.pushState(null, '', '#' + tabKey);
            }}

            // If switching to milestones, ensure CodeMirror editors refresh/init cleanly
            if (tabKey === 'milestones') {{
                setTimeout(() => {{
                    initCodeEditors();
                    initMilestoneModes();
                    if (window.cmEditors) {{
                        Object.values(window.cmEditors).forEach(cm => {{
                            if (cm && typeof cm.refresh === 'function') {{
                                cm.refresh();
                            }}
                        }});
                    }}
                }}, 50);
            }}
        }}

        function handleReportHashChange() {{
            const rawHash = window.location.hash.replace(/^#/, '').toLowerCase();
            let tab = rawHash;
            if (tab === 'section-overview' || tab === 'section-raw-markdown') tab = 'overview';
            else if (tab === 'section-graph') tab = 'graph';
            else if (tab === 'section-milestones' || tab.startsWith('milestone-')) tab = 'milestones';
            else if (tab === 'section-quiz') tab = 'quiz';

            if (VALID_REPORT_TABS.includes(tab)) {{
                switchReportTab(tab, false);
            }} else {{
                switchReportTab('overview', false);
            }}
            initMilestoneModes();
        }}

        window.addEventListener('popstate', handleReportHashChange);
        window.addEventListener('hashchange', handleReportHashChange);

        if (document.readyState === 'loading') {{
            document.addEventListener('DOMContentLoaded', handleReportHashChange);
        }} else {{
            handleReportHashChange();
        }}
    </script>
    """

    codemirror_head = "" if is_showcase else """    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/codemirror.min.css">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/theme/dracula.min.css">
    <style>
        .CodeMirror {
            font-family: 'IBM Plex Mono', monospace !important;
            font-size: 0.8125rem !important;
            height: 200px !important;
            border-radius: 4px;
            background: var(--bg-code) !important;
        }
        .CodeMirror-gutters {
            background: var(--bg-code-header) !important;
            border-right: 1px solid var(--hairline) !important;
        }
        .CodeMirror-linenumber {
            color: var(--text-tertiary) !important;
        }
    </style>
"""
    extra_head = codemirror_head + """
    <style>
        /* Tabbed Report Navigation Styles */
        .report-tabs-nav {
            display: flex;
            gap: 0.5rem;
            border-bottom: 1px solid var(--hairline);
            margin-bottom: 1.75rem;
            overflow-x: auto;
            padding-bottom: 0.25rem;
            scrollbar-width: thin;
        }
        .report-tab-btn {
            display: inline-flex;
            align-items: center;
            padding: 0.65rem 1.15rem;
            background: var(--panel);
            color: var(--text-secondary);
            border: 1px solid var(--hairline);
            border-radius: 4px;
            font-family: 'IBM Plex Sans', sans-serif;
            font-size: 0.875rem;
            font-weight: 500;
            cursor: pointer;
            transition: all 120ms ease;
            white-space: nowrap;
        }
        .report-tab-btn:hover {
            color: var(--text-primary);
            background: var(--panel-raised);
            border-color: var(--brass-border);
        }
        .report-tab-btn.active {
            color: var(--brass);
            background: var(--panel-raised);
            border-color: var(--brass);
            box-shadow: 0 0 0 1px var(--brass);
            font-weight: 600;
        }
        .report-tab-pane {
            animation: fadeInTab 150ms ease-out;
        }
        @keyframes fadeInTab {
            from { opacity: 0; transform: translateY(3px); }
            to { opacity: 1; transform: translateY(0); }
        }

        /* Milestone Mode Switcher & Read-Only Viewer Styles */
        .milestone-mode-tab-btn:hover:not(:disabled) {
            color: var(--text-primary) !important;
            background: var(--panel-raised) !important;
        }
        .read-file-tab-btn:hover {
            border-color: var(--teal) !important;
            color: var(--teal) !important;
        }
        .read-file-tab-btn.active {
            border-color: var(--teal-border) !important;
            background: var(--panel) !important;
            color: var(--teal) !important;
            box-shadow: 0 0 0 1px var(--teal-border);
        }

        .kpi-card {
            background: var(--panel-raised);
            border: 1px solid var(--hairline);
            border-radius: 4px;
            padding: 0.85rem 1rem;
            transition: all 120ms ease;
        }
        .kpi-card:hover {
            border-color: var(--brass-border);
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
        }
        .kpi-label {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.6875rem;
            font-weight: 600;
            color: var(--text-tertiary);
            letter-spacing: 0.05em;
            text-transform: uppercase;
            margin-bottom: 0.2rem;
        }
        .kpi-value {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 1.25rem;
            font-weight: 700;
            line-height: 1.2;
            margin-bottom: 0.15rem;
        }
        .kpi-sub {
            font-size: 0.6875rem;
            color: var(--text-secondary);
        }
        .entry-chip {
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
            padding: 0.45rem 0.8rem;
            min-height: 38px;
            background: var(--panel-raised);
            border: 1px solid var(--hairline-soft);
            border-radius: 4px;
            transition: all 120ms ease;
            user-select: none;
            touch-action: manipulation;
        }
        .entry-chip:hover {
            border-color: var(--brass);
            background: var(--panel-overlay);
        }
        .entry-chip .entry-chip-arrow {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            min-width: 28px;
            min-height: 28px;
            padding: 6px;
            margin: -6px 0 -6px -4px;
            border-radius: 3px;
            transition: background 120ms ease;
        }
        .entry-chip:hover .entry-chip-arrow {
            background: rgba(212, 163, 89, 0.15);
        }
        .dag-node-box {
            transition: stroke 150ms ease, fill 150ms ease, filter 150ms ease;
        }
        .dag-node:hover .dag-node-box {
            stroke: var(--brass);
            stroke-width: 2px;
            filter: drop-shadow(0 0 6px rgba(212, 163, 89, 0.25));
        }

        /* Fullscreen Graph Mode */
        #section-graph.graph-fullscreen {
            position: fixed !important;
            inset: 0 !important;
            z-index: 9999 !important;
            margin: 0 !important;
            border-radius: 0 !important;
            background: var(--ink) !important;
            display: flex !important;
            flex-direction: column !important;
            overflow: hidden !important;
        }
        #section-graph.graph-fullscreen .card-header,
        #section-graph.graph-fullscreen > p {
            flex-shrink: 0;
        }
        #section-graph.graph-fullscreen #dag-visual-container {
            max-height: none !important;
            flex: 1 1 auto !important;
            border-radius: 0 !important;
        }
        #section-graph.graph-fullscreen #dag-legend-panel {
            flex-shrink: 0;
            border-radius: 0;
            margin-bottom: 0.5rem;
        }
        #section-graph.graph-fullscreen #dag-table-container {
            max-height: none !important;
            flex: 1 1 auto !important;
        }
        #section-graph.graph-fullscreen #dag-node-inspector {
            flex-shrink: 0;
        }
        .milestone-item:last-child {
            margin-bottom: 0 !important;
        }

        /* Spine Vessel Styles */
        .milestone-vessel.not-started {
            background: var(--panel-raised) !important;
            border: 1px solid var(--hairline-strong) !important;
            color: var(--text-tertiary) !important;
            box-shadow: none !important;
        }
        .milestone-vessel.attempting {
            background: var(--panel-raised) !important;
            border: 2px solid var(--amber) !important;
            color: var(--amber) !important;
            box-shadow: 0 0 14px rgba(245, 158, 11, 0.3) !important;
            animation: pulse-amber 2s infinite ease-in-out;
        }
        .milestone-vessel.verified {
            background: rgba(45, 212, 191, 0.15) !important;
            border: 2px solid var(--teal) !important;
            color: var(--teal) !important;
            box-shadow: 0 0 14px rgba(45, 212, 191, 0.35) !important;
        }
        @keyframes pulse-amber {
            0%, 100% { box-shadow: 0 0 6px rgba(245, 158, 11, 0.2); }
            50% { box-shadow: 0 0 16px rgba(245, 158, 11, 0.45); }
        }
    </style>
    """

    back_link_html = """
                <a href="/showcase" style="display: inline-flex; align-items: center; gap: 0.4rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); margin-bottom: 0.5rem;">
                    &larr; BACK TO SHOWCASE DIRECTORY
                </a>""" if is_showcase else """
                <a href="/dashboard" style="display: inline-flex; align-items: center; gap: 0.4rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); margin-bottom: 0.5rem;">
                    &larr; BACK TO DASHBOARD LEDGER
                </a>"""

    content = f"""
    <div style="max-width: 1040px; margin: 0 auto;">
        {showcase_banner_html}
        <!-- Top Dossier Navigation & Meta Bar -->
        <div style="margin-bottom: 1.5rem; display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 1rem;">
            <div>
                {back_link_html}
                <div style="display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap;">
                    <h1 style="font-size: 2.15rem; font-weight: 500; letter-spacing: -0.02em;">Architecture Report: <span style="font-style: italic; color: var(--brass);">{repo_name}</span></h1>
                </div>
                <div style="font-size: 0.85rem; color: var(--text-secondary); margin-top: 0.2rem;">
                    Codebase Intelligence Report &bull; Structural Syntax Tree &amp; Dependency Reconstruction
                </div>
                <div style="display: flex; align-items: center; gap: 0.75rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); margin-top: 0.35rem; flex-wrap: wrap;">
                    <span>TARGET: <a href="{repo_url}" target="_blank" rel="noopener noreferrer" style="color: var(--text-secondary);">{repo_url}</a></span>
                    <span>&bull;</span>
                    <span>SYNTHESIZED: {created_at}</span>
                    <span>&bull;</span>
                    <span>DURATION: {duration}</span>
                </div>
            </div>
            <div style="display: flex; gap: 0.5rem; align-items: center;">
                <button onclick="window.print()" class="btn btn-secondary btn-sm" title="Print or save as PDF">
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                        <polyline points="6 9 6 2 18 2 18 9"></polyline>
                        <path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"></path>
                        <rect x="6" y="14" width="12" height="8"></rect>
                    </svg>
                    Print Architecture Report
                </button>
            </div>
        </div>

        <!-- Tabbed Report Navigation Bar -->
        <div class="report-tabs-nav" role="tablist" aria-label="Architecture Report Sections">
            <button type="button" class="report-tab-btn active" id="tab-btn-overview" onclick="switchReportTab('overview')" role="tab" aria-selected="true" aria-controls="tab-pane-overview">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="margin-right: 0.45rem;"><rect x="3" y="3" width="7" height="7"></rect><rect x="14" y="3" width="7" height="7"></rect><rect x="14" y="14" width="7" height="7"></rect><rect x="3" y="14" width="7" height="7"></rect></svg>
                Overview
            </button>
            <button type="button" class="report-tab-btn" id="tab-btn-graph" onclick="switchReportTab('graph')" role="tab" aria-selected="false" aria-controls="tab-pane-graph">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="margin-right: 0.45rem;"><circle cx="18" cy="5" r="3"></circle><circle cx="6" cy="12" r="3"></circle><circle cx="18" cy="19" r="3"></circle><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"></line><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"></line></svg>
                Dependency Graph
            </button>
            <button type="button" class="report-tab-btn" id="tab-btn-milestones" onclick="switchReportTab('milestones')" role="tab" aria-selected="false" aria-controls="tab-pane-milestones">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="margin-right: 0.45rem;"><polygon points="12 2 2 7 12 12 22 7 12 2"></polygon><polyline points="2 17 12 22 22 17"></polyline><polyline points="2 12 12 17 22 12"></polyline></svg>
                Milestones
            </button>
            <button type="button" class="report-tab-btn" id="tab-btn-quiz" onclick="switchReportTab('quiz')" role="tab" aria-selected="false" aria-controls="tab-pane-quiz">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="margin-right: 0.45rem;"><circle cx="12" cy="12" r="10"></circle><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"></path><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>
                Quiz
            </button>
        </div>

        <!-- Tab 1: Overview Section -->
        <div class="report-tab-pane" id="tab-pane-overview" role="tabpanel" aria-labelledby="tab-btn-overview">
            {overview_section_html}
            {raw_markdown_drawer}
        </div>

        <!-- Tab 2: Visual Dependency Graph Section -->
        <div class="report-tab-pane" id="tab-pane-graph" role="tabpanel" aria-labelledby="tab-btn-graph" style="display: none;">
            {graph_section_html}
        </div>

        <!-- Tab 3: Milestones & Code Workspace Section -->
        <div class="report-tab-pane" id="tab-pane-milestones" role="tabpanel" aria-labelledby="tab-btn-milestones" style="display: none;">
            {sandbox_banner_html}
            {milestones_spine_html}
        </div>

        <!-- Tab 4: Codebase Mastery Quiz Section -->
        <div class="report-tab-pane" id="tab-pane-quiz" role="tabpanel" aria-labelledby="tab-btn-quiz" style="display: none;">
            {quiz_html}
        </div>
    </div>
    """
    return page_shell(
        f"Architecture Report: {repo_name}",
        content,
        current_user=None if is_showcase else current_user,
        active_route="/showcase" if is_showcase else "/report",
        billing_status=None if is_showcase else billing_status,
        extra_head=extra_head,
        extra_scripts=extra_scripts,
    )



def settings_view(
    current_user: UserModel,
    billing_status: Dict[str, Any],
    pricing_details: Dict[str, Any],
    error: Optional[str] = None,
    success: Optional[str] = None,
) -> str:
    """
    Renders the Settings & Billing view with Archival Dossier aesthetic.
    Adheres strictly to the bento-split layout with zero fabricated metrics or hardcoded prices.
    """
    is_paid = billing_status.get("tier") == "paid"
    monthly_usage = billing_status.get("monthly_usage", 0)
    monthly_quota = billing_status.get("monthly_quota", 5) or 5
    pct = min(100, int((monthly_usage / monthly_quota) * 100)) if not is_paid else 100
    meter_class = "high" if pct < 80 else ("medium" if pct < 100 else "low")

    # Renewal calculation (1st of next month UTC or period end)
    period_end_iso = billing_status.get("current_period_end")
    if period_end_iso:
        try:
            dt = datetime.fromisoformat(period_end_iso)
            renewal_str = dt.strftime("%b %d, %Y (%H:%M UTC)").upper()
        except Exception:
            renewal_str = str(period_end_iso).upper()
    else:
        now = datetime.now(timezone.utc)
        if now.month == 12:
            next_month = datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
        else:
            next_month = datetime(now.year, now.month + 1, 1, tzinfo=timezone.utc)
        renewal_str = next_month.strftime("%b 01, %Y (00:00 UTC)").upper()

    user_avatar = sanitize_text(current_user.avatar_url) if current_user.avatar_url else ""
    username = sanitize_text(current_user.github_username or "archaeologist")
    email = sanitize_text(current_user.email or "No email synced")
    created_at = sanitize_text(current_user.created_at.strftime("%Y-%m-%d %H:%M:%S UTC") if hasattr(current_user.created_at, "strftime") else str(current_user.created_at))

    amount_formatted = sanitize_text(pricing_details.get("amount_formatted", "Upgrade"))
    interval = sanitize_text(pricing_details.get("interval", "month"))

    error_html = f'<div class="alert-error" style="margin-bottom: 1.5rem;">{sanitize_text(error)}</div>' if error else ""
    success_html = f'<div style="background: rgba(45, 212, 191, 0.1); border: 1px solid var(--teal); color: var(--teal); padding: 0.75rem 1rem; border-radius: 4px; margin-bottom: 1.5rem; font-size: 0.875rem;">{sanitize_text(success)}</div>' if success else ""

    avatar_markup = f'<img src="{user_avatar}" alt="@{username}" style="width: 52px; height: 52px; border-radius: 4px; object-fit: cover; border: 1px solid var(--hairline);">' if user_avatar else f'''
    <div style="width: 52px; height: 52px; border-radius: 4px; background: var(--brass-soft); border: 1px solid var(--brass-border); display: flex; align-items: center; justify-content: center; color: var(--brass);">
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"></path>
            <circle cx="12" cy="7" r="4"></circle>
        </svg>
    </div>
    '''

    tier_badge = '<span class="badge badge-completed">PRO TIER</span>' if is_paid else '<span class="badge badge-free">FREE TIER</span>'

    # Right column plan card details
    if is_paid:
        plan_card_html = f"""
        <div class="stratum-card" style="margin-bottom: 1.5rem;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1.25rem;">
                <h2 style="font-size: 1.25rem; font-weight: 500;">Plan &amp; Allocations</h2>
                {tier_badge}
            </div>
            
            <div style="background: var(--panel-inset); padding: 1.25rem; border-radius: 4px; border: 1px solid var(--hairline); margin-bottom: 1.25rem;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem;">
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); text-transform: uppercase;">Active Subscription</span>
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem; font-weight: 600; color: var(--teal);">UNLIMITED ANALYSIS JOBS</span>
                </div>
                <div class="meter" style="margin-bottom: 0.75rem;">
                    <div class="meter-fill high" style="width: 100%;"></div>
                </div>
                <div style="display: flex; justify-content: space-between; font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary);">
                    <span>BILLING CYCLE:</span>
                    <span>PERIOD ENDS {renewal_str}</span>
                </div>
            </div>

            <div style="background: var(--panel-raised); border: 1px solid var(--hairline); border-radius: 4px; padding: 1.25rem;">
                <div style="font-weight: 600; color: var(--text-primary); margin-bottom: 0.35rem;">Enterprise Code Validation Suite</div>
                <p style="color: var(--text-secondary); font-size: 0.85rem; line-height: 1.45; margin-bottom: 1rem;">
                    Your account has unlimited access to repository analysis and interactive dependency graphs.
                </p>
                <a href="/api/billing/portal" class="btn btn-secondary" style="width: 100%; justify-content: center; padding: 0.75rem;">
                    Manage Subscription &amp; Invoices &rarr;
                </a>
            </div>
        </div>
        """
    else:
        plan_card_html = f"""
        <div class="stratum-card" style="margin-bottom: 1.5rem;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1.25rem;">
                <h2 style="font-size: 1.25rem; font-weight: 500;">Plan &amp; Allocations</h2>
                {tier_badge}
            </div>

            <!-- Quota Meter Box -->
            <div style="background: var(--panel-inset); padding: 1.25rem; border-radius: 4px; border: 1px solid var(--hairline); margin-bottom: 1.25rem;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem;">
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); text-transform: uppercase;">Billing Cycle Allocation</span>
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem; font-weight: 600; color: var(--brass);">{monthly_usage} / {monthly_quota} CONSUMED ({pct}%)</span>
                </div>
                <div class="meter" style="margin-bottom: 0.75rem;">
                    <div class="meter-fill {meter_class}" style="width: {pct}%;"></div>
                </div>
                <div style="display: flex; justify-content: space-between; font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary);">
                    <span>AUTOMATIC RESET:</span>
                    <span>{renewal_str}</span>
                </div>
            </div>

            <!-- Upgrade Card with Dynamic Stripe Price -->
            <div style="background: var(--panel-raised); border: 1px solid var(--brass-border); border-radius: 4px; padding: 1.5rem; position: relative; overflow: hidden;">
                <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 1rem;">
                    <div>
                        <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em; font-weight: 600;">
                            ENTERPRISE CODE VALIDATION SUITE
                        </div>
                        <div style="display: flex; align-items: baseline; gap: 0.4rem; margin-top: 0.35rem;">
                            <span style="font-family: 'Newsreader', serif; font-size: 2.25rem; font-weight: 500; color: var(--text-primary);">{amount_formatted}</span>
                            <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem; color: var(--text-tertiary);">/ {interval}</span>
                        </div>
                    </div>
                    <span class="badge" style="background: var(--brass-soft); color: var(--brass); border-color: var(--brass-border);">RECOMMENDED</span>
                </div>

                <div style="display: flex; flex-direction: column; gap: 0.6rem; margin-bottom: 1.5rem; font-size: 0.85rem; color: var(--text-secondary); line-height: 1.4;">
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--teal)" stroke-width="2"><polyline points="20 6 9 17 4 12"></polyline></svg>
                        <span><strong>Unlimited</strong> repository architecture reconstructions</span>
                    </div>
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--teal)" stroke-width="2"><polyline points="20 6 9 17 4 12"></polyline></svg>
                        <span>Syntax parsing &amp; automatic tier grouping</span>
                    </div>
                    <div style="display: flex; align-items: center; gap: 0.5rem;">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--teal)" stroke-width="2"><polyline points="20 6 9 17 4 12"></polyline></svg>
                        <span>Interactive dependency graph visualization &amp; comprehension quizzes</span>
                    </div>
                </div>

                <a href="/api/billing/checkout" class="btn btn-primary" style="width: 100%; justify-content: center; padding: 0.85rem; font-size: 0.95rem;">
                    Upgrade to Pro via Stripe &rarr;
                </a>
            </div>
        </div>
        """

    content = f"""
    <!-- Settings Top Archival Header -->
    <div style="display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: 1.5rem; margin-bottom: 2rem; padding-bottom: 1.5rem; border-bottom: 1px solid var(--hairline);">
        <div>
            <div style="display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.35rem;">
                <span class="chip-dot brass"></span>
                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); text-transform: uppercase; letter-spacing: 0.05em;">
                    INSTITUTIONAL LEDGER // SETTINGS
                </span>
            </div>
            <h1 style="font-size: 2.25rem; font-weight: 500; letter-spacing: -0.02em; margin-bottom: 0.4rem;">
                Account &amp; Workspace Ledger
            </h1>
            <p style="color: var(--text-secondary); font-size: 0.9375rem; max-width: 620px; line-height: 1.5;">
                Manage your connected GitHub identity, visual contrast standard, and subscription allocations.
            </p>
        </div>
        <div style="display: flex; gap: 0.75rem; align-items: center;">
            <div class="tag">
                <span class="chip-dot teal"></span>
                <span>GITHUB OAUTH CONNECTED</span>
            </div>
        </div>
    </div>

    {error_html}
    {success_html}

    <!-- Bento Grid Layout: 2 Columns on Desktop -->
    <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 1.75rem; align-items: start;">
        
        <!-- Left Column: Identity & Theme & Logout -->
        <div>
            <!-- Section 1: GitHub OAuth Identity Dossier -->
            <div class="stratum-card" style="margin-bottom: 1.5rem;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1.25rem;">
                    <h2 style="font-size: 1.25rem; font-weight: 500;">Institutional Identity</h2>
                    <span class="tag">CONNECTED</span>
                </div>

                <div style="display: flex; align-items: center; gap: 1.25rem; background: var(--panel-inset); padding: 1.25rem; border-radius: 4px; border: 1px solid var(--hairline); margin-bottom: 1rem;">
                    {avatar_markup}
                    <div>
                        <div style="display: flex; align-items: center; gap: 0.5rem;">
                            <span style="font-weight: 600; color: var(--text-primary); font-size: 1.05rem;">@{username}</span>
                            <svg width="15" height="15" viewBox="0 0 24 24" fill="var(--teal)" stroke="var(--teal)" stroke-width="1.5">
                                <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-2 15l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z"/>
                            </svg>
                        </div>
                        <div style="font-size: 0.85rem; color: var(--text-secondary); margin-top: 0.15rem;">{email}</div>
                        <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); margin-top: 0.35rem;">
                            REGISTERED: {created_at}
                        </div>
                    </div>
                </div>

                <div style="font-size: 0.8125rem; color: var(--text-tertiary); line-height: 1.45; background: var(--panel-raised); padding: 0.75rem 1rem; border-radius: 4px; border: 1px dashed var(--hairline-soft);">
                    Profile information and notification email are synced directly from GitHub OAuth. Profile modifications must be made within your GitHub account.
                </div>
            </div>

            <!-- Section 2: Visual Telemetry / Theme Matrix -->
            <div class="stratum-card" style="margin-bottom: 1.5rem;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
                    <h2 style="font-size: 1.25rem; font-weight: 500;">Archival Visual Standard</h2>
                    <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary);">RUNTIME: DATA-THEME</span>
                </div>
                <p style="color: var(--text-secondary); font-size: 0.85rem; line-height: 1.5; margin-bottom: 1.25rem;">
                    Select visual contrast protocol for parsing call graphs and code diffs. Settings persist across browser sessions in local storage.
                </p>

                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin-bottom: 1rem;">
                    <!-- Dark Option -->
                    <button type="button" id="theme-card-dark" onclick="applyThemePreference('dark')" style="text-align: left; padding: 1rem; border-radius: 4px; background: var(--panel-inset); border: 2px solid var(--brass); cursor: pointer; transition: all 150ms ease;">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem;">
                            <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; color: var(--brass); text-transform: uppercase;">Dark Architecture Report</span>
                            <span id="theme-check-dark" style="color: var(--brass); font-weight: bold; font-size: 0.875rem;">✓</span>
                        </div>
                        <div style="height: 24px; background: #0d0f12; border-radius: 2px; border: 1px solid #262f3e; margin-bottom: 0.5rem; display: flex; align-items: center; padding: 0 0.5rem; gap: 0.35rem;">
                            <div style="width: 8px; height: 8px; border-radius: 50%; background: #6ee7b7;"></div>
                            <div style="width: 24px; height: 4px; border-radius: 2px; background: #3b475c;"></div>
                        </div>
                        <div style="font-size: 0.75rem; color: var(--text-tertiary); line-height: 1.35;">
                            Pitch-dark substrate with high-density sage & mint highlights.
                        </div>
                    </button>

                    <!-- Light Option -->
                    <button type="button" id="theme-card-light" onclick="applyThemePreference('light')" style="text-align: left; padding: 1rem; border-radius: 4px; background: var(--bg-raised); border: 2px solid var(--hairline); cursor: pointer; transition: all 150ms ease;">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem;">
                            <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; font-weight: 600; color: var(--text-primary); text-transform: uppercase;">Light Archival</span>
                            <span id="theme-check-light" style="color: var(--brass); font-weight: bold; font-size: 0.875rem; display: none;">✓</span>
                        </div>
                        <div style="height: 24px; background: #f7f9fc; border-radius: 2px; border: 1px solid #cbd5e1; margin-bottom: 0.5rem; display: flex; align-items: center; padding: 0 0.5rem; gap: 0.35rem;">
                            <div style="width: 8px; height: 8px; border-radius: 50%; background: #1b6d4b;"></div>
                            <div style="width: 24px; height: 4px; border-radius: 2px; background: #94a3b8;"></div>
                        </div>
                        <div style="font-size: 0.75rem; color: var(--text-tertiary); line-height: 1.35;">
                            High-readability paper print mode optimized for daylight.
                        </div>
                    </button>
                </div>

                <div style="display: flex; justify-content: space-between; align-items: center; background: var(--panel-raised); padding: 0.65rem 1rem; border-radius: 4px; font-size: 0.8125rem;">
                    <span style="color: var(--text-secondary);">Hardware Synchronization:</span>
                    <button type="button" class="btn btn-sm btn-ghost" onclick="applyThemePreference('system')" style="font-size: 0.75rem;">
                        Detect OS Scheme
                    </button>
                </div>
            </div>

            <!-- Section 3: Danger Zone / Authentication Revocation -->
            <div class="stratum-card">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
                    <h2 style="font-size: 1.25rem; font-weight: 500;">Authentication &amp; Session</h2>
                </div>
                <p style="color: var(--text-secondary); font-size: 0.85rem; line-height: 1.45; margin-bottom: 1.25rem;">
                    Revoke active browser authorization token and return to authentication gate.
                </p>
                <div style="display: flex; justify-content: space-between; align-items: center; background: var(--panel-inset); padding: 1rem 1.25rem; border-radius: 4px; border: 1px solid var(--hairline);">
                    <div>
                        <div style="font-weight: 600; font-size: 0.9rem; color: var(--text-primary);">Sign Out of Backtrace</div>
                        <div style="font-size: 0.75rem; color: var(--text-tertiary);">Revokes session cookies immediately</div>
                    </div>
                    <form action="/auth/logout" method="GET" style="margin: 0;">
                        <button type="submit" class="btn btn-sm btn-danger">
                            Log Out
                        </button>
                    </form>
                </div>
            </div>
        </div>

        <!-- Right Column: Plan & Billing & Quota -->
        <div>
            {plan_card_html}
        </div>

    </div>
    """

    extra_scripts = """
    <script>
        function applyThemePreference(theme) {
            if (theme === 'system') {
                const prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
                const next = prefersDark ? 'dark' : 'light';
                document.documentElement.setAttribute('data-theme', next);
                localStorage.removeItem('backtrace-theme');
            } else {
                document.documentElement.setAttribute('data-theme', theme);
                localStorage.setItem('backtrace-theme', theme);
            }
            updateThemeCards();
        }

        function updateThemeCards() {
            const active = document.documentElement.getAttribute('data-theme') || 'dark';
            const darkCard = document.getElementById('theme-card-dark');
            const lightCard = document.getElementById('theme-card-light');
            const darkCheck = document.getElementById('theme-check-dark');
            const lightCheck = document.getElementById('theme-check-light');
            
            if (darkCard && lightCard) {
                if (active === 'dark') {
                    darkCard.style.borderColor = 'var(--brass)';
                    lightCard.style.borderColor = 'var(--hairline)';
                    if (darkCheck) darkCheck.style.display = 'inline-flex';
                    if (lightCheck) lightCheck.style.display = 'none';
                } else {
                    lightCard.style.borderColor = 'var(--brass)';
                    darkCard.style.borderColor = 'var(--hairline)';
                    if (lightCheck) lightCheck.style.display = 'inline-flex';
                    if (darkCheck) darkCheck.style.display = 'none';
                }
            }
        }
        document.addEventListener('DOMContentLoaded', updateThemeCards);
        setTimeout(updateThemeCards, 50);
    </script>
    """

    return page_shell(
        "Settings & Billing",
        content,
        current_user=current_user,
        active_route="/settings",
        billing_status=billing_status,
        extra_scripts=extra_scripts,
    )


def rewards_view(
    current_user: UserModel,
    billing_status: Dict[str, Any],
    points_balance: int,
    lifetime_points: int,
    badges: List[Dict[str, Any]],
    leaderboard_data: Dict[str, Any],
    ledger_entries: List[Any],
    error: Optional[str] = None,
    success: Optional[str] = None,
) -> str:
    """
    Renders the Points Economy, Software Perks, Achievement Badges, and Leaderboard view.
    """
    is_paid = billing_status.get("tier") == "paid"
    monthly_usage = billing_status.get("monthly_usage", 0)
    monthly_quota = billing_status.get("monthly_quota", 5) or 5
    quota_bonus = max(0, monthly_quota - 5) if not is_paid else 0

    earned_badges_count = sum(1 for b in badges if b.get("earned"))
    total_badges = len(badges)

    error_html = f'<div class="alert-error" style="margin-bottom: 1.5rem; border-radius: 4px; padding: 0.75rem 1rem; font-size: 0.875rem;">{sanitize_text(error)}</div>' if error else ""
    success_html = f'<div style="background: rgba(45, 212, 191, 0.1); border: 1px solid var(--teal); color: var(--teal); padding: 0.75rem 1rem; border-radius: 4px; margin-bottom: 1.5rem; font-size: 0.875rem; font-weight: 500;">{sanitize_text(success)}</div>' if success else ""

    # Quota Perk Action State
    can_redeem_quota = not is_paid and points_balance >= 100

    if is_paid:
        perk_button = """
        <div style="display: flex; flex-direction: column; gap: 0.5rem;">
            <button type="button" class="btn btn-secondary" disabled style="opacity: 0.75; cursor: not-allowed; width: 100%; justify-content: center; font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem;">
                👑 Pro Active (Unlimited Analyses)
            </button>
            <span style="font-size: 0.75rem; color: var(--text-tertiary); text-align: center;">
                You are on Backtrace Pro with unlimited repository analyses. Extra quota redemption is not needed.
            </span>
        </div>
        """
    elif can_redeem_quota:
        perk_button = f"""
        <form method="POST" action="/rewards/redeem/quota">
            <button type="submit" id="btn-redeem-quota" class="btn btn-primary" style="width: 100%; justify-content: center; font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem; font-weight: 600; letter-spacing: 0.02em;">
                ⚡ Redeem +2 Repos (100 PTS)
            </button>
        </form>
        """
    else:
        perk_button = f"""
        <button type="button" class="btn btn-secondary" disabled style="opacity: 0.5; cursor: not-allowed; width: 100%; justify-content: center; font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem;">
            Need 100 PTS (Have {points_balance})
        </button>
        """

    # Render Badge Cards
    badges_html = ""
    for badge in badges:
        earned = badge.get("earned", False)
        earned_badge = """
        <span class="tag tag-brass" style="background: var(--accent-soft); color: var(--accent); border-color: var(--accent-border); font-size: 0.6875rem; font-weight: 600;">✓ UNLOCKED</span>
        """ if earned else """
        <span class="tag tag-ghost" style="color: var(--text-tertiary); font-size: 0.6875rem;">LOCKED</span>
        """
        card_border = "border-color: var(--accent-border); box-shadow: 0 0 12px var(--accent-soft);" if earned else "border-color: var(--hairline);"
        progress_val = badge.get("current_progress", 0)
        target_val = badge.get("target", 1)
        pct = badge.get("progress_pct", 0)

        badges_html += f"""
        <div class="card" style="padding: 1.25rem; {card_border} display: flex; flex-direction: column; justify-content: space-between; gap: 0.75rem;">
            <div>
                <div style="display: flex; align-items: flex-start; justify-content: space-between; margin-bottom: 0.5rem;">
                    <span style="font-size: 1.75rem; line-height: 1;">{badge.get('icon', '🎯')}</span>
                    {earned_badge}
                </div>
                <h4 style="font-size: 1rem; font-weight: 600; color: var(--text-primary); margin-bottom: 0.2rem;">{sanitize_text(badge.get('name', ''))}</h4>
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--brass); margin-bottom: 0.4rem; text-transform: uppercase;">{sanitize_text(badge.get('tagline', ''))}</div>
                <p style="font-size: 0.8125rem; color: var(--text-secondary); line-height: 1.4;">{sanitize_text(badge.get('description', ''))}</p>
            </div>
            <div>
                <div style="display: flex; justify-content: space-between; font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); margin-bottom: 0.25rem;">
                    <span>Progress</span>
                    <span>{progress_val} / {target_val}</span>
                </div>
                <div style="width: 100%; height: 4px; background: var(--panel-raised); border-radius: 2px; overflow: hidden;">
                    <div style="width: {pct}%; height: 100%; background: var(--brass); transition: width 300ms ease;"></div>
                </div>
            </div>
        </div>
        """

    # Render Leaderboard Rows
    leaderboard_entries = leaderboard_data.get("leaderboard", [])
    user_rank = leaderboard_data.get("current_user_rank", 1)
    user_points = leaderboard_data.get("current_user_points", points_balance)

    leaderboard_rows = ""
    for entry in leaderboard_entries:
        is_me = entry.get("is_current_user", False)
        row_bg = "background: var(--accent-soft); font-weight: 600;" if is_me else ""
        rank_badge = "🥇" if entry["rank"] == 1 else ("🥈" if entry["rank"] == 2 else ("🥉" if entry["rank"] == 3 else f"#{entry['rank']}"))
        leaderboard_rows += f"""
        <tr style="{row_bg} border-bottom: 1px solid var(--hairline-soft);">
            <td style="padding: 0.75rem 1rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.875rem; color: var(--brass);">{rank_badge}</td>
            <td style="padding: 0.75rem 1rem; display: flex; align-items: center; gap: 0.5rem;">
                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.875rem; color: var(--text-primary);">@{sanitize_text(entry['username'])}</span>
                {'<span class="tag tag-brass" style="font-size: 0.625rem; padding: 0.1rem 0.35rem;">YOU</span>' if is_me else ''}
            </td>
            <td style="padding: 0.75rem 1rem; text-align: right; font-family: 'IBM Plex Mono', monospace; font-size: 0.875rem; font-weight: 600; color: #f59e0b;">
                {entry['points']} PTS
            </td>
        </tr>
        """

    # Render Ledger Rows
    ledger_rows = ""
    for e in ledger_entries[:20]:
        reason_label = sanitize_text(e.reason.replace("_", " ").title())
        pts = e.points_awarded
        pts_color = "var(--success)" if pts > 0 else ("var(--danger)" if pts < 0 else "var(--text-tertiary)")
        pts_prefix = "+" if pts > 0 else ""
        created_str = e.created_at.strftime("%Y-%m-%d %H:%M:%S UTC") if hasattr(e.created_at, "strftime") else str(e.created_at)[:19]

        ledger_rows += f"""
        <tr style="border-bottom: 1px solid var(--hairline-soft);">
            <td style="padding: 0.65rem 0.85rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary);">{e.id}</td>
            <td style="padding: 0.65rem 0.85rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary);">{created_str}</td>
            <td style="padding: 0.65rem 0.85rem; font-size: 0.8125rem; color: var(--text-primary);">{reason_label}</td>
            <td style="padding: 0.65rem 0.85rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-secondary); text-align: center;">Tier {e.milestone_tier if e.milestone_tier else '—'}</td>
            <td style="padding: 0.65rem 0.85rem; font-family: 'IBM Plex Mono', monospace; font-size: 0.8125rem; font-weight: 600; color: {pts_color}; text-align: right;">
                {pts_prefix}{pts} PTS
            </td>
        </tr>
        """

    content = f"""
    <main class="page-container" style="max-width: 1200px; margin: 0 auto; padding: 2rem 1.5rem;">
        {error_html}
        {success_html}

        <!-- Page Header -->
        <div style="margin-bottom: 2rem;">
            <div style="display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.35rem;">
                <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.08em; color: var(--brass);">
                    Economy & Perks
                </span>
            </div>
            <h1 style="font-size: 2.25rem; margin-bottom: 0.5rem;">Points & Rewards Protocol</h1>
            <p style="color: var(--text-secondary); font-size: 0.9375rem; max-width: 760px;">
                Earn architectural points by solving progressive milestones. Redeem points for native software perks like monthly analysis quota, and unlock permanent badges.
            </p>
        </div>

        <!-- Metrics Overview Grid -->
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 1rem; margin-bottom: 2.5rem;">
            <div class="card" style="padding: 1.25rem; border-color: var(--brass); background: var(--panel);">
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); text-transform: uppercase; margin-bottom: 0.35rem;">Active Point Balance</div>
                <div style="font-family: 'Newsreader', Georgia, serif; font-size: 2.5rem; font-weight: 600; color: var(--warning); line-height: 1.1; margin-bottom: 0.35rem;">
                    {points_balance} <span style="font-size: 1.125rem; font-family: 'IBM Plex Mono', monospace; font-weight: 500;">PTS</span>
                </div>
                <div style="font-size: 0.75rem; color: var(--text-tertiary);">
                    🕒 Points valid for 180 days (rolling expiry)
                </div>
            </div>

            <div class="card" style="padding: 1.25rem; background: var(--panel);">
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); text-transform: uppercase; margin-bottom: 0.35rem;">Lifetime Earned</div>
                <div style="font-family: 'Newsreader', Georgia, serif; font-size: 2.5rem; font-weight: 600; color: var(--text-primary); line-height: 1.1; margin-bottom: 0.35rem;">
                    {lifetime_points} <span style="font-size: 1.125rem; font-family: 'IBM Plex Mono', monospace; font-weight: 500;">PTS</span>
                </div>
                <div style="font-size: 0.75rem; color: var(--text-tertiary);">
                    All-time cumulative points awarded
                </div>
            </div>

            <div class="card" style="padding: 1.25rem; background: var(--panel);">
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); text-transform: uppercase; margin-bottom: 0.35rem;">Monthly Repo Quota</div>
                <div style="font-family: 'Newsreader', Georgia, serif; font-size: 2.5rem; font-weight: 600; color: var(--teal); line-height: 1.1; margin-bottom: 0.35rem;">
                    {'UNLIMITED' if is_paid else f'{monthly_usage} / {monthly_quota}'}
                </div>
                <div style="font-size: 0.75rem; color: var(--text-tertiary);">
                    {'Pro plan active' if is_paid else (f'+{quota_bonus} bonus slots active this month' if quota_bonus > 0 else 'Standard free allowance')}
                </div>
            </div>

            <div class="card" style="padding: 1.25rem; background: var(--panel);">
                <div style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem; color: var(--text-tertiary); text-transform: uppercase; margin-bottom: 0.35rem;">Achievement Badges</div>
                <div style="font-family: 'Newsreader', Georgia, serif; font-size: 2.5rem; font-weight: 600; color: var(--brass); line-height: 1.1; margin-bottom: 0.35rem;">
                    {earned_badges_count} <span style="font-size: 1.125rem; font-family: 'IBM Plex Mono', monospace; font-weight: 500;">/ {total_badges}</span>
                </div>
                <div style="font-size: 0.75rem; color: var(--text-tertiary);">
                    Architectural achievements unlocked
                </div>
            </div>
        </div>

        <!-- Bento Grid: Perks & Leaderboard -->
        <div class="rewards-perk-grid" style="display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; margin-bottom: 2.5rem;">
            <!-- Perk Redemption Card -->
            <div class="card" style="padding: 1.5rem; background: var(--panel); display: flex; flex-direction: column; justify-content: space-between;">
                <div>
                    <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 1rem;">
                        <span class="tag tag-brass" style="font-size: 0.6875rem;">SOFTWARE PERK</span>
                        <span style="font-family: 'IBM Plex Mono', monospace; font-size: 0.875rem; font-weight: 600; color: var(--warning);">100 PTS</span>
                    </div>
                    <div style="display: flex; align-items: center; gap: 0.75rem; margin-bottom: 0.75rem;">
                        <span style="font-size: 2rem;">🚀</span>
                        <div>
                            <h3 style="font-size: 1.25rem; margin: 0;">+2 Monthly Analysis Quota</h3>
                            <span style="font-size: 0.8125rem; color: var(--text-secondary);">Instantly adds 2 additional repository analyses to this calendar month</span>
                        </div>
                    </div>
                    <p style="font-size: 0.875rem; color: var(--text-secondary); line-height: 1.5; margin-bottom: 1.25rem;">
                        Running low on monthly analyses? Spend 100 points to immediately boost your monthly limit. The bonus applies directly to Backtrace's real quota gate and renews your capacity.
                    </p>
                </div>
                {perk_button}
            </div>

            <!-- Leaderboard Card -->
            <div class="card" style="padding: 1.5rem; background: var(--panel);">
                <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 1rem;">
                    <h3 style="font-size: 1.25rem; margin: 0;">Global Builder Leaderboard</h3>
                    <span class="tag tag-ghost" style="font-family: 'IBM Plex Mono', monospace; font-size: 0.75rem;">Your Rank: #{user_rank} ({user_points} PTS)</span>
                </div>
                <div style="overflow-x: auto; max-height: 220px; overflow-y: auto;">
                    <table style="width: 100%; border-collapse: collapse;">
                        <thead>
                            <tr style="border-bottom: 1px solid var(--hairline); font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); text-transform: uppercase;">
                                <th style="padding: 0.5rem 1rem; text-align: left;">Rank</th>
                                <th style="padding: 0.5rem 1rem; text-align: left;">Architect</th>
                                <th style="padding: 0.5rem 1rem; text-align: right;">Points</th>
                            </tr>
                        </thead>
                        <tbody>
                            {leaderboard_rows if leaderboard_rows else '<tr><td colspan="3" style="text-align: center; padding: 1.5rem; color: var(--text-tertiary);">No builders on leaderboard yet</td></tr>'}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>

        <!-- Badges Section -->
        <div style="margin-bottom: 2.5rem;">
            <div style="margin-bottom: 1rem;">
                <h2 style="font-size: 1.5rem; margin-bottom: 0.25rem;">Architecture Report Achievement Badges</h2>
                <p style="font-size: 0.875rem; color: var(--text-secondary);">Earn badges by demonstrating mastery, speed, and breadth across repository architectures.</p>
            </div>
            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 1rem;">
                {badges_html}
            </div>
        </div>

        <!-- Audit Ledger Section -->
        <div class="card" style="padding: 1.5rem; background: var(--panel);">
            <div style="display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 1rem;">
                <div>
                    <h3 style="font-size: 1.25rem; margin-bottom: 0.2rem;">Points Audit Ledger</h3>
                    <p style="font-size: 0.8125rem; color: var(--text-secondary); margin: 0;">Immutable, append-only transaction history</p>
                </div>
                <span class="tag tag-ghost" style="font-family: var(--font-mono); font-size: var(--text-xs); white-space: nowrap;">Audit Trail Active</span>
            </div>
            <div class="table-responsive" style="overflow-x: auto;">
                <table style="width: 100%; border-collapse: collapse;">
                    <thead>
                        <tr style="border-bottom: 1px solid var(--hairline); font-family: 'IBM Plex Mono', monospace; font-size: 0.6875rem; color: var(--text-tertiary); text-transform: uppercase;">
                            <th style="padding: 0.65rem 0.85rem; text-align: left;">ID</th>
                            <th style="padding: 0.65rem 0.85rem; text-align: left;">Date & Time</th>
                            <th style="padding: 0.65rem 0.85rem; text-align: left;">Reason</th>
                            <th style="padding: 0.65rem 0.85rem; text-align: center;">Milestone</th>
                            <th style="padding: 0.65rem 0.85rem; text-align: right;">Points</th>
                        </tr>
                    </thead>
                    <tbody>
                        {ledger_rows if ledger_rows else '<tr><td colspan="5" style="text-align: center; padding: 2rem; color: var(--text-tertiary); font-style: italic;">No transactions in ledger yet. Solve milestones to earn points!</td></tr>'}
                    </tbody>
                </table>
            </div>
        </div>
    </main>
    """

    return page_shell(
        "Points & Rewards",
        content,
        current_user=current_user,
        active_route="/rewards",
        billing_status=billing_status,
    )


