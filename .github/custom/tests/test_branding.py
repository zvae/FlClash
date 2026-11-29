import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apply as branding
import release_names


LEGACY = """String releaseAssetName(String tag, String suffix) {
  final version = tag.startsWith('v') ? tag.substring(1) : tag;
  return '$appName-$version-$suffix';
}
"""
ASSET_HOOK = """String updateAssetName(String tag, SelfUpdateAsset asset) {
  return releaseAssetName(version: releaseVersionOfTag(tag), os: asset.os);
}
"""
CHECKSUMS_HOOK = """String updateChecksumsName(String tag) {
  return releaseChecksumsName(releaseVersionOfTag(tag));
}
"""
DART_TYPES = """import 'dart:convert';
enum ReleaseOs { windows, macos, linux, android }
enum ReleaseArch { amd64, arm64, armv7, universal }
enum ReleaseForm { setup, portable }
typedef SelfUpdateAsset = ({
  ReleaseOs os, ReleaseArch arch, ReleaseForm? form, String extension,
});
String releaseVersionOfTag(String tag) =>
    (tag.startsWith('v') ? tag.substring(1) : tag).replaceAll('+', '.');
"""


def check_dart_names(source: Path, app_name: str) -> None:
    with tempfile.TemporaryDirectory() as directory:
        script = Path(directory) / 'names.dart'
        assets = [
            ('android', arch, None, 'apk') for arch in release_names.ARCH_TO_ABI
        ] + [
            ('macos', arch, None, 'dmg') for arch in release_names.MACOS_ARCHES
        ] + [
            ('windows', 'amd64', 'setup', 'exe'),
            ('windows', 'amd64', 'portable', 'zip'),
        ]
        records = ',\n'.join(
            f'(os: ReleaseOs.{os_name}, arch: ReleaseArch.{arch}, '
            f'form: {"null" if form is None else "ReleaseForm." + form}, '
            f"extension: '{extension}')"
            for os_name, arch, form, extension in assets
        )
        script.write_text(
            "import 'dart:convert';\n"
            f"import '{source.as_uri()}';\n"
            'void main() {\n'
            f'  final assets = <SelfUpdateAsset>[{records}];\n'
            '  for (final tag in [\'v1.2.3\', \'1.2.3\', \'v1.2.3+4\']) {\n'
            '    print(jsonEncode({\n'
            "      'names': assets.map((asset) => updateAssetName(tag, asset)).toList(),\n"
            "      'checksums': updateChecksumsName(tag),\n"
            '    }));\n'
            '  }\n'
            '}\n',
            encoding='utf-8',
        )
        result = subprocess.run(
            ['dart', str(script)], cwd=directory, text=True, capture_output=True,
            timeout=60, check=True,
        )
        lines = result.stdout.splitlines()
        if len(lines) != 3:
            raise AssertionError(f'unexpected Dart output: {result.stdout}\n{result.stderr}')
        for line, version in zip(lines, ('1.2.3', '1.2.3', '1.2.3.4')):
            actual = json.loads(line)
            expected = release_names.expected_assets(app_name, version)
            if set(actual['names']) != expected or len(actual['names']) != len(expected):
                raise AssertionError(f'{actual["names"]} != {sorted(expected)}')
            if actual['checksums'] != 'SHA256SUMS':
                raise AssertionError(f'unexpected checksum name: {actual["checksums"]}')


class BrandingTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = dict(branding.DEFAULTS, appName='FlFly', repository='example/FlFly')
        self.write('lib/common/constant.dart',
                   "const appName = 'FlClash';\nconst repository = 'chen08209/FlClash';\n")
        self.write('lib/views/about.dart', "url: 'https://t.me/FlClash',\nlabel: 't.me/FlClash',\n")
        self.write('android/app/build.gradle.kts', 'applicationId = "com.follow.clash"\n')

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def apply(self):
        changed = []
        branding.apply_links(self.root, self.config, changed)
        branding.verify_branding(self.root, self.config, 'android')
        return changed

    def test_legacy_api(self):
        self.write('lib/common/app_update.dart', LEGACY)
        self.apply()
        self.assertEqual((self.root / 'lib/common/app_update.dart').read_text(), LEGACY)

    def test_modern_hooks_in_either_file(self):
        for filename in branding.UPDATE_HOOK_FILES:
            with self.subTest(filename=filename):
                for other in branding.UPDATE_HOOK_FILES:
                    (self.root / other).unlink(missing_ok=True)
                path = self.write(filename, ASSET_HOOK + CHECKSUMS_HOOK)
                self.apply()
                text = path.read_text()
                self.assertIn("const prefix = 'FlFly';", text)
                self.assertNotIn('$appName', text)
                self.assertNotIn('constant.dart', text)
                self.assertEqual(self.apply(), [])

    def test_hooks_can_live_in_separate_files(self):
        self.write('lib/common/app_update.dart', CHECKSUMS_HOOK)
        self.write('lib/common/release_asset.dart', ASSET_HOOK)
        self.apply()

    def test_multiline_and_arrow_functions(self):
        self.write('lib/common/release_asset.dart',
                   'String updateAssetName(\n String tag,\n SelfUpdateAsset asset,\n) =>\n'
                   '  releaseAssetName(tag, asset);\n'
                   'String updateChecksumsName(\n String tag,\n) => checksums(tag);\n')
        self.apply()

    def test_unknown_signature_fails_before_packaging(self):
        self.write('lib/common/release_asset.dart',
                   ASSET_HOOK.replace('SelfUpdateAsset asset', 'NewAsset asset') + CHECKSUMS_HOOK)
        with self.assertRaisesRegex(SystemExit, 'updateAssetName.*upstream changed'):
            self.apply()

    def test_missing_checksum_hook_fails(self):
        self.write('lib/common/release_asset.dart', ASSET_HOOK)
        with self.assertRaisesRegex(SystemExit, 'updateChecksumsName.*upstream changed'):
            self.apply()

    def test_unknown_legacy_api_fails(self):
        self.write('lib/common/app_update.dart', 'String releaseAssetName(int version) => "unknown";')
        with self.assertRaisesRegex(SystemExit, 'supported legacy releaseAssetName'):
            self.apply()

    def test_all_platform_branding_is_idempotent(self):
        fixtures = {
            'lib/common/release_asset.dart':
                "const releaseFilePrefix = 'FlClash';\n" + ASSET_HOOK + CHECKSUMS_HOOK,
            'android/app/build.gradle.kts':
                'applicationId = "com.follow.clash"\n    keyPassword = releaseKeyPassword\n',
            'android/common/src/main/res/values/strings.xml':
                '<string name="app_name">FlClash</string>',
            'macos/Runner/Configs/AppInfo.xcconfig':
                'PRODUCT_NAME = FlClash\nPRODUCT_BUNDLE_IDENTIFIER = com.follow.clash\n',
            'macos/packaging/dmg/make_config.yaml': 'title: FlClash\n    path: FlClash.app\n',
            'windows/CMakeLists.txt': 'project(FlClash LANGUAGES CXX)\nset(BINARY_NAME "FlClash")\n',
            'windows/runner/Runner.rc': '\n'.join(
                f'VALUE "{key}", "FlClash"'
                for key in ('CompanyName', 'FileDescription', 'ProductName', 'OriginalFilename')
            ),
            'windows/runner/main.cpp': 'window.Create(L"FlClash", origin, size);',
            'pubspec.yaml': 'version: 1.2.3+4\n',
            '.github/custom/brand.json': json.dumps(self.config),
        }
        for path, text in fixtures.items():
            self.write(path, text)
        state_path = self.root / 'state.json'
        args = ['--root', str(self.root), '--platform', 'all', '--state-out', str(state_path)]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(branding.main(args), 0)
            self.assertEqual(branding.main(args), 0)
        state = json.loads(state_path.read_text())
        self.assertEqual(state['files'], [])
        self.assertEqual(state['appName'], 'FlFly')

    @unittest.skipUnless(os.environ.get('CHECK_DART_CONTRACTS') == 'true', 'Dart checks run in CI')
    def test_generated_dart_names_match_manifest(self):
        for name in ('FlFly', "Fly's $name\\brand"):
            with self.subTest(name=name):
                source = self.write('release_asset.dart', DART_TYPES +
                                    release_names.update_asset_hook(name) + '\n' +
                                    release_names.UPDATE_CHECKSUMS_HOOK)
                check_dart_names(source, name)

    @unittest.skipUnless(os.environ.get('CHECK_DART_CONTRACTS') == 'true', 'Dart checks run in CI')
    def test_actual_branded_release_names_match_manifest(self):
        root = Path(os.environ['BRANDED_SOURCE_ROOT']).resolve()
        source = root / 'lib/common/release_asset.dart'
        if not source.exists():
            self.skipTest('legacy upstream uses Flutter imports; covered by fixture checks and analyze')
        check_dart_names(source, str(branding.load_config(root)['appName']))


if __name__ == '__main__':
    unittest.main()
