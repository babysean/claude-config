#!/usr/bin/env python3
"""확정한 PR 리뷰를 GitHub 에 한 번 올린다 — 읽은 커밋이 지금 커밋과 같을 때만.

사용:
  python3 post_review.py <PR번호> --head <읽은 커밋 40자> --review <리뷰 파일.json>

리뷰 파일: {"event": "APPROVE|REQUEST_CHANGES|COMMENT", "body": "본문",
           "comments": [{"path": "파일", "line": 줄, "side": "RIGHT", "body": "댓글"}]}
마지막 줄: `REVIEW_RESULT: posted|existing <링크>` (exit 0) · `REVIEW_RESULT: stopped <이유>` (exit 1)
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path


def gh(*args: str, payload: dict | None = None) -> tuple[bool, str]:
    """(성공했나, 응답 글). 실패하면 응답 글에 GitHub 오류 본문이 들어간다."""
    r = subprocess.run(["gh", "api", *args], input=json.dumps(payload) if payload else None,
                       capture_output=True, text=True, encoding="utf-8")
    return r.returncode == 0, r.stdout if r.returncode == 0 else r.stdout + r.stderr


# 올릴 때 쓰는 판정 → GitHub 이 저장하는 상태
STATES = {"APPROVE": "APPROVED", "REQUEST_CHANGES": "CHANGES_REQUESTED", "COMMENT": "COMMENTED"}


class Stop(Exception):
    """올리지 않고 멈춘다."""


def read(path: str, gh, *flags: str):
    ok, text = gh(path, *flags)
    if not ok:
        raise Stop(f"GitHub 조회 실패 ({path}): {text.strip()}")
    return json.loads(text)


def merge_state(path: str, gh) -> str:
    """GitHub 이 답한 값 그대로. 올린 뒤라 조회가 실패해도 결과를 뒤집지 않는다."""
    state = "unknown"
    for _ in range(4):  # 올린 직후에는 GitHub 이 아직 계산 중일 수 있다
        try:
            state = read(path, gh).get("mergeable_state") or "unknown"
        except Stop:
            return "조회 실패"
        if state != "unknown":
            break
        time.sleep(2)
    return state


def find(path: str, head: str, review: dict, gh) -> str | None:
    """같은 커밋에 내가 이미 올린 같은 판정 · 본문 · 줄 댓글의 링크."""
    def key(text: str) -> str:
        return text.replace("\r\n", "\n").strip()

    me = read("user", gh)["login"]
    want = sorted((c["path"], key(c["body"])) for c in review.get("comments", []))
    for page in read(f"{path}/reviews?per_page=100", gh, "--paginate", "--slurp"):
        for r in page:
            if ((r.get("user") or {}).get("login"), r["commit_id"], r["state"], key(r["body"] or "")) != (
                    me, head, STATES[review["event"]], key(review["body"])):
                continue
            pages = read(f"{path}/reviews/{r['id']}/comments?per_page=100", gh, "--paginate", "--slurp")
            if sorted((c["path"], key(c["body"])) for p in pages for c in p) == want:
                return r["html_url"]
    return None


def done(result: str, url: str, path: str, gh) -> str:
    return f"머지 상태: {merge_state(path, gh)}\nREVIEW_RESULT: {result} {url}"


def post(pr: str, head: str, review: dict, gh=gh) -> tuple[int, str]:
    try:
        return 0, _post(f"repos/{{owner}}/{{repo}}/pulls/{pr}", head, review, gh)
    except Stop as e:
        return 1, f"REVIEW_RESULT: stopped {e}"


def _post(path: str, head: str, review: dict, gh) -> str:
    if review.get("event") not in STATES:
        raise Stop(f"판정 값이 {' · '.join(STATES)} 중 하나가 아님")
    if not str(review.get("body") or "").strip():
        raise Stop("본문이 비었음")
    if not all(c.get("path") and c.get("line") and c.get("body") for c in review.get("comments", [])):
        raise Stop("줄 댓글에 path · line · body 중 빠진 것이 있음")
    now = read(path, gh)
    if now["state"] != "open":
        raise Stop("열린 PR 이 아님")
    if now["head"]["sha"] != head:
        raise Stop(f"커밋이 바뀜 — 읽은 커밋 {head}, 지금 {now['head']['sha']}")
    if url := find(path, head, review, gh):
        return done("existing", url, path, gh)
    ok, text = gh("-X", "POST", f"{path}/reviews", "--input", "-", payload={**review, "commit_id": head})
    if ok:
        return done("posted", json.loads(text)["html_url"], path, gh)
    if "422" in text:
        raise Stop(f"올라간 것 없음. 바뀌지 않은 줄의 댓글이면 본문으로 옮겨 다시 확인받는다. GitHub 오류: {text.strip()}")
    try:
        url = find(path, head, review, gh)
    except Stop:
        url = None
    if url:  # 올라갔지만 답만 못 받은 경우
        return done("existing", url, path, gh)
    raise Stop(f"올라갔는지 확인 못 함. 같은 명령을 다시 돌리면 먼저 찾아본다. GitHub 오류: {text.strip()}")


def main(argv: list[str]) -> int:
    try:
        pr, head = argv[0], argv[argv.index("--head") + 1]
        review = json.loads(Path(argv[argv.index("--review") + 1]).read_text(encoding="utf-8"))
    except (IndexError, ValueError, OSError) as e:
        print(f"{__doc__}\n{e}")
        return 64
    code, text = post(pr, head, review)
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
