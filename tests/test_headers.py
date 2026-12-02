import unittest

from notostack.ledger import parse_headers


class DurationTests(unittest.TestCase):
    def test_reset_durations(self):
        table = {
            "1s": 1.0, "6m0s": 360.0, "250ms": 0.25, "1h2m3s": 3723.0, "30": 30.0, "1.5": 1.5,
            "0s": 0.0, " 2s ": 2.0, "1M30S": 90.0,
        }
        for text, expected in table.items():
            with self.subTest(text=text):
                got = parse_headers({"x-ratelimit-reset-requests": text}).reset_requests_seconds
                self.assertAlmostEqual(got, expected)

    def test_malformed_values_are_ignored(self):
        for text in ("", "abc", "-1", "1x", "s", "1s2", "NaN", "inf", "1e3", "5 s", "1d", None, 5, ["1s"]):
            with self.subTest(text=text):
                parsed = parse_headers({"x-ratelimit-reset-requests": text, "x-ratelimit-reset-tokens": text})
                self.assertIsNone(parsed.reset_requests_seconds)
                self.assertIsNone(parsed.reset_tokens_seconds)

    def test_remaining_counts(self):
        parsed = parse_headers({"X-RateLimit-Remaining-Requests": "59", "x-ratelimit-remaining-tokens": " 1000 "})
        self.assertEqual((parsed.remaining_requests, parsed.remaining_tokens), (59, 1000))
        for text in ("-1", "1.5", "abc", "", "1e3", None, 7):
            with self.subTest(text=text):
                self.assertIsNone(parse_headers({"x-ratelimit-remaining-requests": text}).remaining_requests)

    def test_tokens_reset_is_independent(self):
        parsed = parse_headers({"x-ratelimit-reset-tokens": "6m0s"})
        self.assertEqual((parsed.reset_requests_seconds, parsed.reset_tokens_seconds), (None, 360.0))


class RetryAfterTests(unittest.TestCase):
    def test_seconds(self):
        parsed = parse_headers({"Retry-After": "120"})
        self.assertEqual((parsed.retry_after_seconds, parsed.retry_after_at), (120.0, None))

    def test_http_date(self):
        parsed = parse_headers({"retry-after": "Wed, 21 Oct 2015 07:28:00 GMT"})
        self.assertIsNone(parsed.retry_after_seconds)
        self.assertEqual(parsed.retry_after_at, 1445412480.0)

    def test_naive_http_date_is_treated_as_utc(self):
        parsed = parse_headers({"retry-after": "Wed, 21 Oct 2015 07:28:00 -0000"})
        self.assertEqual(parsed.retry_after_at, 1445412480.0)

    def test_malformed(self):
        for text in ("", "soon", "-5", "Wed, 99 Foo 2015", None, 3):
            with self.subTest(text=text):
                parsed = parse_headers({"retry-after": text})
                self.assertEqual((parsed.retry_after_seconds, parsed.retry_after_at), (None, None))


class RobustnessTests(unittest.TestCase):
    def test_anthropic_headers_are_not_parsed(self):
        parsed = parse_headers(
            {"anthropic-ratelimit-requests-remaining": "5", "anthropic-ratelimit-tokens-reset": "2026-01-01T00:00:00Z"}
        )
        self.assertEqual(parsed, parse_headers({}))

    def test_never_raises_on_odd_input(self):
        for headers in (None, {}, [], "x", 5, {1: "a"}, {None: None}, {"retry-after": object()}):
            with self.subTest(headers=headers):
                parse_headers(headers)

    def test_is_pure(self):
        headers = {"x-ratelimit-remaining-requests": "3"}
        self.assertEqual(parse_headers(headers), parse_headers(headers))
        self.assertEqual(headers, {"x-ratelimit-remaining-requests": "3"})


if __name__ == "__main__":
    unittest.main()
