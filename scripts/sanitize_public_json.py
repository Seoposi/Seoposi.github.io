#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""공개 JSON 내부 관리·수익 키 가드 — CI/빌드 단계 차단기 (0 API · 표준 라이브러리만).

목적
  배포되는 `data/*.json` 어디에도 내부 관리·수익 지표 키가 남지 않도록 빌드/CI 단계에서
  전수 스캔한다. 금지 키 또는 금지 토큰이 1건이라도 발견되면 **exit 1** 로 차단한다.

검사 대상
  `--data-dir`(기본 `data`) 바로 아래의 `*.json` 전부(하위 폴더는 보지 않는다 — 배포 공개 경로와 동일).
  · 구조 검사(1차): JSON 객체의 모든 key 를 소문자로 비교해 금지 키면 위반.
    금지 키의 하위 트리는 더 내려가지 않고 그 키 하나만 보고한다(보고서 간결성).
  · 원문 검사(2차): 파일 원문에 내부 필드 고유 토큰이 남았는지 정규식으로 확인.
    `internal_management` 같은 긴 토큰은 값(설명 문구)에 남아도 잡고,
    `tier`·`clicks`·`orders`·`gmv` 같은 짧은 단어는 오탐을 피하려고 `"key":` 형태만 잡는다.

금지 키 (대소문자 무시 · 정확 일치)
  internal_management, expected_commission, effective_rate, conversion_rate, tier,
  tier_rule, promotion_note, commission_note, unit_badge_basis, commission, payout,
  cpa, cps, clicks, orders, gmv, gmv_krw, avg_order_krw, dev_note

사용
  python3 sanitize_public_json.py                    # ./data/*.json 검사 (깨끗하면 조용히 exit 0)
  python3 sanitize_public_json.py --data-dir data    # 경로 지정
  python3 sanitize_public_json.py --json             # 기계 판독 결과를 stdout JSON 으로
  python3 sanitize_public_json.py --quiet            # 통과 시 아무것도 출력하지 않음(기본도 통과 시 무출력)

종료 코드
  0  위반 0 (통과)
  1  금지 키/토큰 1건 이상 발견 (차단)
  2  사용법 오류 · JSON 파싱 실패 · 검사 대상 파일 0개 (빌드 중단)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable

SCHEMA = "public-json-guard.v1"
SCRIPT_VERSION = "1.0.0"

# ── 1차: 구조 검사 금지 키 (정확 일치 · 대소문자 무시) ────────────────────────
FORBIDDEN_KEYS: frozenset[str] = frozenset({
    "internal_management",
    "expected_commission",
    "effective_rate",
    "conversion_rate",
    "tier",
    "tier_rule",
    "promotion_note",
    "commission_note",
    "unit_badge_basis",
    "commission",
    "payout",
    "cpa",
    "cps",
    "clicks",
    "orders",
    "gmv",
    "gmv_krw",
    "avg_order_krw",
    "dev_note",
})

# ── 2차: 원문 토큰 검사 ──────────────────────────────────────────────────────
# 긴 고유 토큰은 문구에 남아도 잡는다. 짧은 일반 단어는 `"key":` 형태만 잡는다(오탐 방지).
FORBIDDEN_TOKEN_RE = re.compile(
    r"internal_management"
    r"|expected_commission"
    r"|effective_rate"
    r"|conversion_rate"
    r"|tier_rule"
    r"|promotion_note"
    r"|commission_note"
    r"|unit_badge_basis"
    r"|gmv_krw"
    r"|avg_order_krw"
    r"|dev_note"
    r"|\"(?:tier|clicks|orders|gmv|commission|cpa|cps|payout)\"\s*:"
)


def _norm_key(key: str) -> str:
    return str(key).strip().lower()


def scan_structure(doc: Any, file_rel: str) -> list[dict]:
    """JSON 구조를 순회하며 금지 키를 찾는다. 금지 키를 만나면 그 하위는 더 내리지 않는다."""
    findings: list[dict] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                key_s = str(key)
                child_path = "%s.%s" % (path, key_s) if path else key_s
                if _norm_key(key) in FORBIDDEN_KEYS:
                    findings.append({
                        "file": file_rel,
                        "kind": "key",
                        "path": child_path,
                        "key": key_s,
                        "value_type": type(value).__name__,
                    })
                    continue
                walk(value, child_path)
        elif isinstance(node, list):
            for idx, value in enumerate(node):
                walk(value, "%s[%d]" % (path, idx))

    walk(doc, "")
    return findings


def scan_tokens(text: str, file_rel: str) -> list[dict]:
    """원문에서 금지 토큰을 찾는다(1-based 줄 번호)."""
    findings: list[dict] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for m in FORBIDDEN_TOKEN_RE.finditer(line):
            findings.append({
                "file": file_rel,
                "kind": "token",
                "line": lineno,
                "token": m.group(0),
            })
    return findings


def scan_file(path: Path, root: Path) -> dict:
    """파일 1개를 검사한다. 반환: {file, bytes, md5?, violations, tokens, errors}."""
    rel = path.relative_to(root).as_posix()
    result: dict[str, Any] = {"file": rel, "violations": [], "tokens": [], "errors": []}
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        result["errors"].append("read_error: %s" % exc)
        return result
    result["bytes"] = len(text.encode("utf-8"))
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        result["errors"].append("json_parse_error: line %d col %d: %s" % (exc.lineno, exc.colno, exc.msg))
        return result
    result["violations"] = scan_structure(doc, rel)
    result["tokens"] = scan_tokens(text, rel)
    return result


def scan_dir(data_dir: Path) -> dict:
    """data_dir/*.json 전부를 결정적 순서(파일명 오름차순)로 검사한다."""
    files = sorted(p for p in data_dir.glob("*.json") if p.is_file())
    report: dict[str, Any] = {
        "schema": SCHEMA,
        "version": SCRIPT_VERSION,
        "data_dir": str(data_dir),
        "file_count": len(files),
        "files": [],
        "violations": [],
        "tokens": [],
        "errors": [],
    }
    for path in files:
        r = scan_file(path, data_dir)
        report["files"].append({"file": r["file"], "bytes": r.get("bytes", 0),
                                "violations": len(r["violations"]), "tokens": len(r["tokens"])})
        report["violations"].extend(r["violations"])
        report["tokens"].extend(r["tokens"])
        report["errors"].extend("%s: %s" % (r["file"], e) for e in r["errors"])
    report["ok"] = not report["violations"] and not report["tokens"] and not report["errors"]
    return report


def render_text(report: dict) -> str:
    lines: list[str] = []
    n_key = len(report["violations"])
    n_tok = len(report["tokens"])
    if report["ok"]:
        lines.append("[public-json-guard v%s] PASS — %d개 파일 · 금지 키 0 · 금지 토큰 0 (%s)" % (
            SCRIPT_VERSION, report["file_count"], report["data_dir"]))
        return "\n".join(lines) + "\n"
    lines.append("[public-json-guard v%s] FAIL — %d개 파일 · 금지 키 %d · 금지 토큰 %d" % (
        SCRIPT_VERSION, report["file_count"], n_key, n_tok))
    for v in report["violations"]:
        lines.append("  KEY   %s :: %s (%s)" % (v["file"], v["path"], v["value_type"]))
    for t in report["tokens"]:
        lines.append("  TOKEN %s :: line %d :: %s" % (t["file"], t["line"], t["token"]))
    for e in report["errors"]:
        lines.append("  ERROR %s" % e)
    return "\n".join(lines) + "\n"


def resolve_data_dir(arg: str | None) -> Path:
    if arg:
        return Path(arg).expanduser()
    cwd_data = Path.cwd() / "data"
    if cwd_data.is_dir():
        return cwd_data
    script_data = Path(__file__).resolve().parent / "data"
    if script_data.is_dir():
        return script_data
    return cwd_data


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="sanitize_public_json.py",
        description="공개 data/*.json 내부 관리·수익 키 가드 (금지 키 1건이면 exit 1)",
    )
    ap.add_argument("--data-dir", default=None, help="검사할 폴더 (기본: ./data 또는 스크립트 옆 data)")
    ap.add_argument("--json", action="store_true", dest="as_json", help="결과를 JSON 으로 출력")
    ap.add_argument("--quiet", action="store_true", help="통과 시 출력 0 (실패 시에만 출력)")
    args = ap.parse_args(list(argv) if argv is not None else None)

    data_dir = resolve_data_dir(args.data_dir)
    if not data_dir.is_dir():
        msg = "ERROR: data 폴더를 찾을 수 없습니다: %s" % data_dir
        if args.as_json:
            print(json.dumps({"schema": SCHEMA, "ok": False, "errors": [msg]}, ensure_ascii=False, indent=1))
        else:
            print(msg, file=sys.stderr)
        return 2

    report = scan_dir(data_dir)
    report["data_dir"] = str(data_dir)
    if report["file_count"] == 0:
        report["ok"] = False
        report["errors"].append("no_json_files: %s 안에 *.json 이 없습니다" % data_dir)
    elif report["errors"]:
        report["ok"] = False

    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    elif not args.quiet or not report["ok"]:
        sys.stdout.write(render_text(report))

    if report["errors"] and not report["violations"] and not report["tokens"]:
        return 2
    if report["errors"]:
        return 2
    if report["violations"] or report["tokens"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
