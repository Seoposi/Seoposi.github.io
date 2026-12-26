"""네임스페이스·태그명 변형을 견디는 관대한 XML 레코드 추출기 (KCA 참가격·RSS 공용)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Iterable


def local_name(tag: str) -> str:
    """'{ns}price' → 'price'."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].split(":")[-1]


def element_fields(element: ET.Element) -> dict[str, str]:
    """요소의 직계 자식 → {소문자 로컬 태그명: 텍스트}."""
    fields: dict[str, str] = {}
    for child in list(element):
        name = local_name(child.tag).lower()
        if not name:
            continue
        text = (child.text or "").strip()
        if not text:
            text = (child.get("href") or "").strip()
        if name not in fields or (not fields[name] and text):
            fields[name] = text
    return fields


def extract_records(xml_text: str, *, require_any_of: Iterable[str] = (), record_tags: Iterable[str] = ()) -> list[dict[str, str]]:
    """XML 문자열에서 레코드(직계 자식에 지정 태그가 하나라도 있는 요소)를 dict 리스트로 뽑는다.

    - `record_tags` 가 있으면 로컬 태그명이 그중 하나인 요소만 레코드로 본다.
    - `require_any_of` 가 있으면 직계 자식 태그(소문자)에 그중 하나가 있어야 레코드로 본다.
    """
    root = ET.fromstring(xml_text)
    wanted = {t.lower() for t in require_any_of}
    rec_tags = {t.lower() for t in record_tags}
    records: list[dict[str, str]] = []
    for el in root.iter():
        if rec_tags and local_name(el.tag).lower() not in rec_tags:
            continue
        fields = element_fields(el)
        if not fields:
            continue
        if wanted and not (wanted & set(fields.keys())):
            continue
        records.append(fields)
    return records


def first_value(record: dict[str, str], keys: Iterable[str]) -> str | None:
    """레코드 dict 에서 keys 중 처음 발견되는 비어 있지 않은 값."""
    for key in keys:
        value = record.get(key.lower())
        if value is not None and str(value).strip() != "":
            return str(value).strip()
    return None
