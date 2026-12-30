"""post_review.py 회귀 — 가짜 gh 로 읽기·쓰기 요청만 본다. 실제 GitHub 호출 없음."""
import json
import unittest

import post_review

HEAD, NEW = "a" * 40, "b" * 40
REVIEW = {"event": "REQUEST_CHANGES", "body": "동의 화면이 빠졌습니다.",
          "comments": [{"path": "a.py", "line": 3, "side": "RIGHT", "body": "여기"}]}
URL = "https://github.com/o/r/pull/7#pullrequestreview-1"


class FakeGitHub:
    def __init__(self, *, head=HEAD, state="open", save=True, error=""):
        self.head, self.state, self.save, self.error = head, state, save, error
        self.reviews, self.posts = [], []

    def __call__(self, *args, payload=None):
        if payload is not None:
            self.posts.append(payload)
            if self.save:
                state = {"APPROVE": "APPROVED", "REQUEST_CHANGES": "CHANGES_REQUESTED", "COMMENT": "COMMENTED"}
                self.reviews.append({"id": len(self.reviews) + 1, "user": {"login": "me"}, "html_url": URL,
                                     "commit_id": payload["commit_id"], "state": state[payload["event"]],
                                     "body": payload["body"], "comments": payload["comments"]})
            return (False, self.error) if self.error else (True, json.dumps({"html_url": URL}))
        path = args[0]
        if path == "user":
            return True, json.dumps({"login": "me"})
        if path.endswith("/comments?per_page=100"):
            return True, json.dumps([self.reviews[int(path.split("/")[-2]) - 1]["comments"]])
        if path.endswith("/reviews?per_page=100"):
            return True, json.dumps([self.reviews])
        return True, json.dumps({"state": self.state, "head": {"sha": self.head}, "mergeable_state": "blocked"})


class PostReviewTest(unittest.TestCase):
    def test_same_commit_posts_everything_once(self):
        gh = FakeGitHub()
        code, text = post_review.post("7", HEAD, REVIEW, gh)
        self.assertEqual(gh.posts, [{**REVIEW, "commit_id": HEAD}])
        self.assertEqual(code, 0)
        self.assertIn("머지 상태: blocked", text)
        self.assertTrue(text.endswith(f"REVIEW_RESULT: posted {URL}"))

    def refuse(self, gh, review=REVIEW):
        """올리지 않고 끝났는지 보고 이유를 돌려준다."""
        code, text = post_review.post("7", HEAD, review, gh)
        self.assertEqual(gh.posts, [])
        self.assertEqual(code, 1)
        self.assertIn("REVIEW_RESULT: stopped", text)
        return text

    def test_changed_commit_is_refused_with_both_commits(self):
        text = self.refuse(FakeGitHub(head=NEW))
        self.assertIn(HEAD, text)
        self.assertIn(NEW, text)

    def test_closed_pr_is_refused(self):
        self.assertIn("열린 PR 이 아님", self.refuse(FakeGitHub(state="closed")))

    def test_bad_event_empty_body_or_broken_comment_is_refused(self):
        self.assertIn("판정", self.refuse(FakeGitHub(), {**REVIEW, "event": "REJECT"}))
        self.assertIn("본문", self.refuse(FakeGitHub(), {**REVIEW, "body": " "}))
        self.assertIn("줄 댓글", self.refuse(FakeGitHub(), {**REVIEW, "comments": [{"path": "a.py", "body": "줄 없음"}]}))

    def test_lost_answer_is_found_and_never_posted_twice(self):
        gh = FakeGitHub(error="connection reset")  # 올라갔지만 답을 못 받음
        for _ in range(2):
            code, text = post_review.post("7", HEAD, REVIEW, gh)
            self.assertEqual((code, len(gh.posts)), (0, 1))
            self.assertTrue(text.endswith(f"REVIEW_RESULT: existing {URL}"))

    def test_same_body_with_other_line_comments_is_a_new_review(self):
        gh = FakeGitHub()
        post_review.post("7", HEAD, REVIEW, gh)
        post_review.post("7", HEAD, {**REVIEW, "comments": []}, gh)
        self.assertEqual(len(gh.posts), 2)

    def test_rejected_line_comment_says_nothing_was_posted_and_what_to_do(self):
        gh = FakeGitHub(save=False, error="HTTP 422: line must be part of the diff")
        code, text = post_review.post("7", HEAD, REVIEW, gh)
        self.assertEqual((code, len(gh.posts), gh.reviews), (1, 1, []))
        self.assertIn("line must be part of the diff", text)
        self.assertIn("올라간 것 없음", text)
        self.assertIn("본문으로 옮겨", text)

    def test_unknown_outcome_is_not_reported_as_not_posted(self):
        code, text = post_review.post("7", HEAD, REVIEW, FakeGitHub(save=False, error="connection reset"))
        self.assertEqual(code, 1)
        self.assertIn("확인 못 함", text)
        self.assertNotIn("올라간 것 없음", text)


if __name__ == "__main__":
    unittest.main()
