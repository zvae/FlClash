from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release_source


class ReleaseSourceTest(unittest.TestCase):
    def test_all_upstream_gitlinks_survive_staging_missing_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root)
            git('init', '-q')
            links = {'concord': '1' * 40, 'plugins/prism_ui': '2' * 40}
            for name, sha in links.items():
                git('update-index', '--add', '--cacheinfo', '160000', sha, name)
            tree = git('write-tree').decode().strip()
            for name in links:
                git('update-index', '--force-remove', name)
            release_source.restore_gitlinks(root, tree)
            self.assertEqual(git('write-tree').decode().strip(), tree)

    def test_versioned_patch_is_applied_and_rejects_incompatible_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'pubspec.yaml').write_text('version: 0.9.6+123\n')
            source = root / 'network.txt'
            source.write_text('hard reset\n')
            patches = root / '.github/custom/patches'
            patches.mkdir(parents=True)
            (patches / 'v0.9.6-network.patch').write_text(
                'diff --git a/network.txt b/network.txt\n'
                '--- a/network.txt\n+++ b/network.txt\n'
                '@@ -1 +1 @@\n-hard reset\n+soft refresh\n'
            )
            release_source.apply_patches(root)
            self.assertEqual(source.read_text(), 'soft refresh\n')
            with self.assertRaises(subprocess.CalledProcessError):
                release_source.apply_patches(root)
            (root / 'pubspec.yaml').write_text('version: 0.9.7\n')
            release_source.apply_patches(root)
            self.assertEqual(source.read_text(), 'soft refresh\n')


if __name__ == '__main__':
    unittest.main()
