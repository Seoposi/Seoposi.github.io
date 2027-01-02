"""워크플로·README·시크릿 위생 검사 (하드코딩 키 0, 스케줄·커밋 단계·체크리스트 5줄)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "update-deals.yml"
PACKAGE_DIR = ROOT / "truedeal_pipeline"


def _workflow_doc() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _triggers(doc: dict) -> dict:
    # YAML 1.1 파서는 키 'on' 을 True 로 읽는다.
    return doc.get("on", doc.get(True)) or {}


def _pipeline_step(doc: dict) -> dict:
    steps = doc["jobs"]["update-deals"]["steps"]
    for step in steps:
        if "truedeal_pipeline" in str(step.get("run", "")):
            return step
    raise AssertionError("pipeline step not found")


def test_workflow_file_exists_with_daily_schedule_and_dispatch():
    assert WORKFLOW.exists()
    doc = _workflow_doc()
    triggers = _triggers(doc)
    schedule = triggers["schedule"]
    assert 1 <= len(schedule) <= 4                      # 하루 1~4회
    crons = [entry["cron"] for entry in schedule]
    assert len(set(crons)) == len(crons)
    for cron in crons:
        assert re.fullmatch(r"[\d*/,\-]+ [\d*/,\-]+ [\d*/,\-]+ [\d*/,\-]+ [\d*/,\-]+", cron)
    assert "workflow_dispatch" in triggers
    assert doc["permissions"]["contents"] == "write"    # 자동 커밋·푸시에 필요


def test_workflow_steps_cover_python_test_pipeline_and_commit():
    doc = _workflow_doc()
    steps = doc["jobs"]["update-deals"]["steps"]
    uses = [s.get("uses", "") for s in steps]
    runs = "\n".join(str(s.get("run", "")) for s in steps)

    assert any(u.startswith("actions/checkout@") for u in uses)
    assert any(u.startswith("actions/setup-python@") for u in uses)
    assert "pip install -r requirements.txt" in runs
    assert "pytest" in runs
    assert "python -m truedeal_pipeline" in runs
    # 변경 시에만 커밋·푸시 (변경 없으면 no-op)
    assert "git add data/deals.json data/history.json" in runs
    assert "git diff --cached --quiet" in runs
    assert "git commit" in runs and "git push" in runs

    commit_step = [s for s in steps if "git commit" in str(s.get("run", ""))][0]
    assert str(commit_step.get("if", "")).strip() == "${{ !inputs.dry_run }}"


def test_workflow_injects_all_keys_via_secrets_and_vars_only():
    doc = _workflow_doc()
    env = _pipeline_step(doc)["env"]
    for key, value in env.items():
        value = str(value).strip()
        assert value.startswith("${{") and value.endswith("}}"), f"{key} must come from GitHub expressions"
        assert any(src in value for src in ("secrets.", "vars.", "inputs.")), f"{key} must use secrets/vars/inputs"

    # 민감 자격증명은 반드시 secrets.
    secret_keys = {
        "DATA_GO_KR_API_KEY", "NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET", "COUPANG_ACCESS_KEY",
        "COUPANG_SECRET_KEY", "EBAY_APP_ID", "EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET",
        "ALIEXPRESS_APP_KEY", "ALIEXPRESS_APP_SECRET", "ALIEXPRESS_TRACKING_ID",
    }
    for key in secret_keys & set(env):
        assert "secrets." in str(env[key]), f"{key} should be a secret"
    for required in ("DATA_GO_KR_API_KEY", "NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET",
                     "COUPANG_ACCESS_KEY", "COUPANG_SECRET_KEY", "EBAY_APP_ID", "ALIEXPRESS_APP_KEY",
                     "GLOBAL_RSS_URLS"):
        assert required in env, f"missing env mapping for {required}"


def test_no_hardcoded_secrets_in_workflow_or_package():
    workflow_text = WORKFLOW.read_text(encoding="utf-8")
    # 워크플로 안에 32자 이상 hex 문자열(키처럼 보이는 값)이 없어야 한다
    assert not re.search(r"\b[0-9a-fA-F]{32,}\b", workflow_text)
    # ${{ secrets.X }} / ${{ vars.X }} 외의 대입 형태가 없어야 한다
    for line in workflow_text.splitlines():
        m = re.match(r"\s*([A-Z][A-Z0-9_]+):\s*(.+)$", line)
        if m and any(t in m.group(1) for t in ("KEY", "SECRET", "CLIENT_ID")):
            assert "${{" in m.group(2), f"hardcoded value in workflow: {line.strip()}"

    suspicious_assign = re.compile(r"\b[A-Z_]*(?:API_KEY|SECRET_KEY|ACCESS_KEY|CLIENT_SECRET|APP_SECRET|CLIENT_ID|APP_KEY)\s*=\s*[\"'][^\"']{6,}[\"']")
    for path in PACKAGE_DIR.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not suspicious_assign.search(text), f"suspicious literal credential assignment in {path}"
        assert not re.search(r"\b[0-9a-fA-F]{32,}\b", text), f"looks like a hardcoded hex key in {path}"

    # 테스트 코드에도 값이 박힌 키가 없어야 한다 (테스트 자격증명은 secrets.token_hex 로 런타임 생성)
    for path in (ROOT / "tests").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\b[0-9a-fA-F]{32,}\b", text), f"hardcoded hex-looking literal in {path}"


def test_readme_has_structure_run_commands_and_five_line_checklist():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    for needle in (
        "python -m pytest",
        "python -m truedeal_pipeline",
        ".github/workflows/update-deals.yml",
        "data/history.json",
        "data/deals.json",
        "DATA_GO_KR_API_KEY",
        "NAVER_CLIENT_ID",
        "COUPANG_ACCESS_KEY",
        "EBAY_APP_ID",
        "ALIEXPRESS_APP_KEY",
        "GLOBAL_RSS_URLS",
        "75점",
        "80점",
        "365일",
    ):
        assert needle in readme, f"README missing: {needle}"

    # 체크리스트 섹션: 번호 매긴 줄이 정확히 5개
    heading = re.search(r"^## .*체크리스트.*$", readme, flags=re.MULTILINE)
    assert heading is not None, "checklist heading not found"
    section = readme[heading.end():].split("\n## ", 1)[0]
    numbered = [ln for ln in section.splitlines() if re.match(r"^\d+\.\s+", ln.strip())]
    assert len(numbered) == 5, f"checklist must be exactly 5 lines, got {len(numbered)}"
    assert [ln.strip()[0] for ln in numbered] == ["1", "2", "3", "4", "5"]


def test_initial_data_files_are_valid_json():
    from truedeal_pipeline.config import DEFAULT_MIN_SCORE

    hist = json.loads((ROOT / "data" / "history.json").read_text(encoding="utf-8"))
    deals = json.loads((ROOT / "data" / "deals.json").read_text(encoding="utf-8"))
    assert hist["schema"] == "truedeal.history.v1"
    assert deals["schema"] == "truedeal.deals.v1"
    assert isinstance(hist["items"], dict)
    assert isinstance(deals["deals"], list)
    # deals.json 헤더의 게이트 값은 config.DEFAULT_MIN_SCORE 와 같아야 한다(첫 파이프라인 실행 전 커밋에서도 일치)
    assert deals["rubric"]["pass_threshold"] == DEFAULT_MIN_SCORE
    assert deals["min_score"] == DEFAULT_MIN_SCORE
