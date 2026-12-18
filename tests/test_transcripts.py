import json
import tempfile
import unittest
from pathlib import Path

from notostack.prices import TokenCounts
from notostack.transcripts import MAIN, SUBAGENT, scan_transcripts

PROJECT = "-home-someone-proj"
TS_MORNING = "2027-01-14T10:00:00.000Z"  # 2027-01-14T10:00:00Z


def assistant(message_id="msg_1", request_id="req_1", model="claude-opus-5-5", timestamp=TS_MORNING, usage=None):
    record = {"type": "assistant", "isSidechain": False, "message": {"model": model, "id": message_id}}
    if request_id is not None:
        record["requestId"] = request_id
    if timestamp is not None:
        record["timestamp"] = timestamp
    if usage is not None:
        record["message"]["usage"] = usage
    return record


USAGE = {
    "input_tokens": 10,
    "output_tokens": 5,
    "cache_creation_input_tokens": 20,
    "cache_read_input_tokens": 3,
    "cache_creation": {"ephemeral_5m_input_tokens": 15, "ephemeral_1h_input_tokens": 5},
}


class TranscriptFixture(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.claude = Path(self._dir.name)
        self.project = self.claude / "projects" / PROJECT

    def tearDown(self):
        self._dir.cleanup()

    def write_lines(self, path, records):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" if isinstance(r, dict) else r + "\n" for r in records),
                        encoding="utf-8")

    def main_file(self, records, name="sess-1.jsonl"):
        self.write_lines(self.project / name, records)

    def subagent_file(self, records, tool_use_id="toolu_A", name="agent-a1", meta=True):
        base = self.project / "sess-1" / "subagents"
        self.write_lines(base / f"{name}.jsonl", records)
        if meta:
            (base / f"{name}.meta.json").write_text(json.dumps({
                "agentType": "Explore", "model": "haiku", "toolUseId": tool_use_id, "spawnDepth": 1,
            }), encoding="utf-8")


class ScanTests(TranscriptFixture):
    def test_missing_projects_dir_gives_an_empty_scan(self):
        result = scan_transcripts(self.claude)
        self.assertEqual((result.responses, result.files, result.skipped_lines, result.duplicates), ((), 0, 0, 0))

    def test_main_session_response_has_its_tokens_and_origin(self):
        self.main_file([assistant(usage=USAGE)])
        (response,) = scan_transcripts(self.claude).responses
        self.assertEqual(response.origin, MAIN)
        self.assertEqual(response.model, "claude-opus-5-5")
        self.assertIsNone(response.tool_use_id)
        self.assertEqual(response.counts, TokenCounts(input=10, output=5, cache_write_5m=15, cache_write_1h=5,
                                                       cache_read=3))

    def test_subagent_response_takes_tool_use_id_from_meta(self):
        self.subagent_file([assistant(usage=USAGE)], tool_use_id="toolu_X")
        (response,) = scan_transcripts(self.claude).responses
        self.assertEqual(response.origin, SUBAGENT)
        self.assertEqual(response.tool_use_id, "toolu_X")

    def test_same_response_on_several_lines_counts_once(self):
        self.main_file([assistant(usage=USAGE), assistant(usage=USAGE)])
        result = scan_transcripts(self.claude)
        self.assertEqual(len(result.responses), 1)
        self.assertEqual(result.duplicates, 1)

    def test_a_repeated_response_keeps_the_copy_with_the_most_output(self):
        # Claude Code 2.1.352 repeats identical usage; a version that streams partial counts must not undercount.
        partial = {**USAGE, "output_tokens": 1}
        self.main_file([assistant(usage=partial), assistant(usage=USAGE), assistant(usage=partial)])
        (response,) = scan_transcripts(self.claude).responses
        self.assertEqual(response.counts.output, USAGE["output_tokens"])

    def test_dedupe_key_is_message_id_and_request_id(self):
        self.main_file([assistant(message_id="m1", request_id="r1", usage=USAGE),
                        assistant(message_id="m1", request_id="r2", usage=USAGE)])
        self.assertEqual(len(scan_transcripts(self.claude).responses), 2)

    def test_lines_without_ids_are_not_deduplicated(self):
        bare = assistant(usage=USAGE)
        del bare["message"]["id"]
        self.main_file([bare, bare])
        self.assertEqual(len(scan_transcripts(self.claude).responses), 2)

    def test_unparseable_lines_are_skipped_and_counted(self):
        self.main_file(["{not json", assistant(usage=USAGE), "[1,2]"])
        result = scan_transcripts(self.claude)
        self.assertEqual(len(result.responses), 1)
        self.assertEqual(result.skipped_lines, 2)  # the broken JSON line and the non-object line

    def test_non_assistant_lines_are_ignored_quietly(self):
        self.main_file([{"type": "user", "message": {}}, assistant(usage=USAGE)])
        result = scan_transcripts(self.claude)
        self.assertEqual((len(result.responses), result.skipped_lines), (1, 0))

    def test_missing_usage_fields_count_as_zero(self):
        self.main_file([assistant(usage={"output_tokens": 7})])
        (response,) = scan_transcripts(self.claude).responses
        self.assertEqual(response.counts, TokenCounts(output=7))

    def test_cache_writes_without_ttl_split_count_as_five_minute(self):
        self.main_file([assistant(usage={"cache_creation_input_tokens": 40})])
        (response,) = scan_transcripts(self.claude).responses
        self.assertEqual((response.counts.cache_write_5m, response.counts.cache_write_1h), (40, 0))

    def test_missing_model_is_unknown_and_missing_timestamp_is_none(self):
        record = assistant(usage=USAGE, timestamp=None)
        del record["message"]["model"]
        self.main_file([record])
        (response,) = scan_transcripts(self.claude).responses
        self.assertEqual(response.model, "unknown")
        self.assertIsNone(response.timestamp)

    def test_timestamps_parse_as_epoch_seconds(self):
        self.main_file([assistant(usage=USAGE, timestamp="2027-01-14T10:00:00Z"),
                        assistant(message_id="m2", usage=USAGE, timestamp="2027-01-14T10:00:00")])
        first, second = scan_transcripts(self.claude).responses
        self.assertEqual(first.timestamp, 1_799_920_800.0)  # 2027-01-14T10:00:00Z
        self.assertEqual(second.timestamp, first.timestamp)  # a naive stamp is read as UTC

    def test_bad_timestamp_is_none(self):
        self.main_file([assistant(usage=USAGE, timestamp="yesterday")])
        (response,) = scan_transcripts(self.claude).responses
        self.assertIsNone(response.timestamp)

    def test_subagent_without_meta_is_counted_and_has_no_tool_use_id(self):
        self.subagent_file([assistant(usage=USAGE)], meta=False)
        result = scan_transcripts(self.claude)
        (response,) = result.responses
        self.assertIsNone(response.tool_use_id)
        self.assertEqual(result.meta_errors, 1)

    def test_files_are_counted(self):
        self.main_file([assistant(usage=USAGE)])
        self.subagent_file([assistant(message_id="m9", usage=USAGE)])
        self.assertEqual(scan_transcripts(self.claude).files, 2)
