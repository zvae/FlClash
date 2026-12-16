from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import manifest


class ReleaseNotesTest(unittest.TestCase):
    def test_fallback_reads_changelog_from_selected_tag_through_contents_api(self):
        def response(body):
            result = MagicMock()
            result.__enter__.return_value.read.return_value = body.encode()
            return result
        with patch.object(manifest.urllib.request, 'urlopen', side_effect=[
            response('{"body": "no embedded changelog"}'),
            response('## v0.9.6\n\nFix VPN connections\n\n## v0.9.5\nOlder changes\n'),
        ]) as urlopen:
            self.assertEqual(
                manifest.fetch_upstream_notes('example/client', 'v0.9.6'),
                'Fix VPN connections',
            )
            request = urlopen.call_args_list[1].args[0]
            self.assertEqual(
                request.full_url,
                'https://api.github.com/repos/example/client/contents/CHANGELOG.md?ref=v0.9.6',
            )
            self.assertEqual(request.get_header('Accept'), 'application/vnd.github.raw+json')


if __name__ == '__main__':
    unittest.main()
