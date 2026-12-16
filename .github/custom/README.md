# Release pipeline

Everything the release pipeline needs lives in this directory, so none of it mixes with the application sources.

| File | Purpose |
| --- | --- |
| `brand.json` | app name, Android application id, macOS bundle id, Windows product strings, icon switch, signing mode |
| `icons/app-icon.png` | optional replacement icon, only read when `replaceIcon` is true |
| `apply.py` | writes `brand.json` into the Android, macOS and Windows resources |
| `installer.iss` | Inno Setup script for the Windows installer, all values from `BRAND_*` environment variables |
| `release.entitlements` | Hardened Runtime entitlements used when signing the macOS bundle |
| `android_verify.sh` | verifies APK signatures, package name and version, then stages the artifacts |
| `windows_sign.ps1` | Authenticode signing, packaging, and signature verification |
| `macos_sign.sh` | code signing, DMG packaging, notarization when available, verification |
| `manifest.py` | release gate: manifest, checksums and release notes |
| `release_names.py` | single source of truth for artifact names, shared by `apply.py` and `manifest.py` |
| `make-signing-material.sh` | one-time generator for the Android keystore and the Windows and macOS certificates |

`.github/workflows/release.yaml` runs the pipeline: daily at 02:17 UTC, or by hand with an optional upstream tag and a
dry-run switch.

The workflow must live on the repository's default branch: GitHub only schedules workflows from the default branch and
only lists those in the manual dispatch menu. Every run also reads this directory from the default branch, so the
branding and signing scripts that shape a release are exactly the ones merged there.

Generated mirror commits carry `[skip ci]` so their GitHub App push does not also start upstream's push workflows.
Those workflows come from the upstream tag and still test upstream's fixed app name and artifact names; the default
branch's `release-mirror/**` exclusion does not travel into that tree. GitHub's skip marker does not affect this
already-running release workflow. Normal branch pushes still run the full development checks, while the release
workflow analyzes the branded commit, tests its update names, and builds and verifies every platform.

## Tag policy

The release tag is the upstream tag, byte for byte. Nothing is prefixed, suffixed, or rebuilt from a version number.

- The upstream tag and its commit are resolved from `concord-net/FlClash`.
- If this repository already has a release for that tag, the run stops and publishes nothing. A released version never
  gains different binaries.
- If the tag exists without a release, the tag is inspected instead of replaced: a tag this pipeline created carries an
  `Upstream-Commit:` trailer that must still match upstream, and a tag pointing anywhere else fails the run.
- A tag is created only after every platform passed, and only when it does not already exist at that commit.
- A changed upstream commit for the same tag stops the run. Nothing is force-pushed, deleted, or renamed.

The tag points at a release commit whose parent is the upstream commit: the upstream tree plus this directory. The
generated source archive therefore matches the built binaries, and each artifact records both the upstream commit and
the release commit.

## Upstream compatibility and fork patches

Release builds from v0.9.6 use Concord. Preparation restores every upstream gitlink after staging, including
`concord` and `plugins/prism_ui`, rather than assuming a Go core path. Builds fetch the checksum-pinned CA bundle
and use the Flutter, Go and NDK versions from the selected upstream release. Windows also needs NASM for BoringSSL.

`release_source.py patch` applies only the patches matching the upstream pubspec version, before creating the mirror
commit. A patch that no longer applies fails preparation. `patches/v0.9.6-network-change.patch` preserves live
connections when desktop network notifications include an enterprise VPN interface change (upstream issue #3259).
The same fix lives on automation; its provider regression test runs on the exact branded sources before packaging.
New upstream versions do not inherit this version-specific patch without review. Published tags and assets stay immutable.

## Branding

`brand.json` holds the overrides; every key defaults to the upstream value.

| Key | Effect |
| --- | --- |
| `appName` | Android label, macOS `PRODUCT_NAME` and DMG title, installer display name |
| `androidApplicationId` | `applicationId` in `android/app/build.gradle.kts`; the namespace is untouched |
| `macosBundleId` | `PRODUCT_BUNDLE_IDENTIFIER` |
| `windowsProductName` | executable name, product strings, window title |
| `windowsCompanyName` | `CompanyName` in the Windows version resource, installer publisher |
| `windowsPublisherUrl` | support and updates URLs in the installer |
| `repository` | `owner/name` the in-app update check and the about page point at |
| `telegramUrl` | Telegram link on the about page; empty drops that row |
| `replaceIcon` | when true, `icons/app-icon.png` replaces the Android, macOS and Windows icons |
| `signingMode` | `self-signed` (default) or `official` |

`repository` is what keeps the update check inside this project. The app reads `const repository` in
`lib/common/constant.dart`, asks `api.github.com/repos/<repository>/releases/latest`, compares that tag with its own
version, and opens `github.com/<repository>/releases/latest` for the download. Left at the upstream value, a branded
build would offer the upstream download.

The branding script also aligns in-app update names with this pipeline: `FlFly-<version>-<platform>-<arch>.<ext>`
(using the configured app name), Android's `arm64-v8a`, `armeabi-v7a` and `x86_64` ABI names, and bare `SHA256SUMS`.
Upstream tags with the newer release-line naming API are patched at the update entry points as well; changing the
display name alone does not change their independently generated asset names. Those hooks moved files and changed
signature across upstream versions, so each hook is adapted independently in either file, including multiline and
arrow definitions. Generated hooks carry their own brand prefix: `release_asset.dart` also runs on the plain Dart VM
and must not import the Flutter application constants. `apply.py` verifies each required hook before it succeeds;
an unrecognised naming API is rejected with the hook name at prepare time.

`release_names.py` is the single source of truth for artifact names. `apply.py` generates the client ABI map from it,
and `manifest.py` requires the published set to match it exactly. An ABI or platform rename therefore has to be made
in one place, and a mismatch between what the app downloads and what the release publishes fails the gate.

Before any platform builds, `Validate branded sources` checks the exact release commit with the upstream-pinned
Flutter SDK: `flutter pub get`, `flutter analyze --no-fatal-infos`, and the release script tests. The tests execute
the actual branded `release_asset.dart` on the plain Dart VM and compare update names for every published platform
and ABI with `expected_assets`, including Windows setup and portable files, version tags, and `SHA256SUMS`. Legacy
trees without that file are covered by fixture checks and analysis. An incompatible upstream change therefore stops
before the Android, Windows and macOS build jobs start.

Icons are opt-in. `replaceIcon: false`, a missing image, an image under 512 px, a non-square image, or a missing Pillow
install all keep the upstream icons and let the build continue. Renaming the app never regenerates icons.

## Signing material

There is no Apple developer account here, so `signingMode` is `self-signed`: one self-signed certificate per platform,
generated once by `make-signing-material.sh`.

```bash
.github/custom/make-signing-material.sh --name FlClash --org com.follow
```

It writes `.github/custom/signing/` (git-ignored) with `release.jks`, `windows-codesign.pfx`,
`macos-codesign.p12`, `secrets.env`, and `set-secrets.sh`, then prints the values. Run `signing/set-secrets.sh` to push
every secret to the repository, or copy the values from `secrets.env` by hand. Keep the directory: rotating the
certificates means regenerating it and updating the secrets.

What the pipeline does with that material:

| Platform | Behaviour |
| --- | --- |
| Android | `apksigner verify` must pass, the debug certificate is refused, and `ANDROID_CERT_SHA256` pins the expected fingerprint. Each APK is re-signed with v1, v2 and v3: AGP drops the v1 (JAR) signature once `minSdk` reaches 24, and Honor and Huawei installers read the certificate from it, refusing a v2-only APK with "this package contains no certificate" |
| Windows | Every executable and library in the bundle is signed, then the ZIP, then the installer. Signing and timestamping are separate `signtool` calls, so a timestamp server can never block a signature; the endpoint is chosen by probing before anything is signed, every `signtool` call has a timeout, the chain is anchored on the release certificate instead of a certificate store (importing a root store entry makes Windows try to update its root list over the network), and signer, timestamp, validity and chain are re-checked per file |
| macOS | Every Mach-O is signed, the certificate is trusted for code signing on the runner only, Hardened Runtime plus `release.entitlements` are applied, the DMG is signed separately and verified |

`signingMode: official` is still supported: it requires a Developer ID Application certificate, notarizes with
`notarytool`, staples the DMG, and adds Gatekeeper assessment. It needs an Apple developer account and the `APPLE_*`
secrets below.

Self-signed builds are labelled as such everywhere: the manifest, the release notes, and each verification file. Windows
shows an unknown publisher, macOS reports an unidentified developer, and nothing claims notarization or SmartScreen
reputation.

## GitHub configuration

Settings, Secrets and variables, Actions. Values are the exact contents, not file paths.

| Name | Required | Value |
| --- | --- | --- |
| `KEYSTORE` | yes | Base64 of the Android keystore: `openssl base64 -A -in release.jks` |
| `KEY_ALIAS` | yes | Key alias inside that keystore |
| `STORE_PASSWORD` | yes | Keystore password |
| `KEY_PASSWORD` | yes | Key password |
| `ANDROID_CERT_SHA256` | optional | Certificate fingerprint; when set, the APK must match it |
| `WINDOWS_CERTIFICATE_PFX_BASE64` | yes | Base64 of the Authenticode PFX |
| `WINDOWS_CERTIFICATE_PASSWORD` | yes | PFX password |
| `WINDOWS_SIGNER_SUBJECT` | optional | Expected certificate common name; a different certificate fails the run |
| `MACOS_CERTIFICATE_P12_BASE64` | yes | Base64 of the code signing certificate and key |
| `MACOS_CERTIFICATE_PASSWORD` | yes | P12 password |
| `MACOS_KEYCHAIN_PASSWORD` | yes | Any temporary keychain password |
| `APPLE_TEAM_ID` | `official` only | Ten-character Apple developer team id |
| `APPLE_ID` | `official` only | Apple account used for notarization |
| `APPLE_APP_SPECIFIC_PASSWORD` | `official` only | App-specific password for that account |
| `APPLE_API_KEY_P8_BASE64` | `official` only, alternative to the pair above | Base64 of the App Store Connect `AuthKey_XXXX.p8` |
| `APPLE_API_KEY_ID` | with the API key | Key id |
| `APPLE_API_ISSUER_ID` | with the API key | Issuer id |

Also required: Settings, Actions, General, workflow permissions set to read and write, so the run can create the tag and
attach assets with `GITHUB_TOKEN`.

The mirror push is the exception. It replays upstream commits, and a pushed commit that touches `.github/workflows`
needs the `workflows` permission, which `GITHUB_TOKEN` can never hold: the workflow `permissions` block has no key for
it. The `prepare` job mints a GitHub App token instead:

1. Settings, Developer settings, GitHub Apps, New GitHub App, with no webhook and no user authorization.
2. Repository permissions: `Contents` read and write, `Workflows` read and write, everything else none.
3. Install the app on this repository.
4. Store the Client ID in the repository variable `RELEASE_APP_CLIENT_ID` and the downloaded private key, the whole
   `.pem` file, in the secret `RELEASE_APP_PRIVATE_KEY`.

A permission added to an app that is already installed does not reach its installation until that installation is
approved again; until then the token keeps the old set and the push is rejected the same way.

The `credentials` job fails the run before any build when a required secret is missing, and names every missing entry.

## Local checks

The Python fixture tests need no Flutter, Dart, Go, Rust, or packaging tools and only write to temporary directories:

```bash
python3 -B -m unittest discover -s .github/custom/tests -v
```

The Dart execution checks are enabled only in CI with `CHECK_DART_CONTRACTS=true` and
`BRANDED_SOURCE_ROOT` pointing at the branded release checkout. The remaining commands below change the checkout or
need platform build/signing tools; they are not required to run the Python tests:

```bash
python3 .github/custom/apply.py --platform all
python3 .github/custom/manifest.py --help
bash .github/custom/android_verify.sh          # needs a signed build and ANDROID_HOME
pwsh -File .github/custom/windows_sign.ps1     # needs every WINDOWS_* variable
bash .github/custom/macos_sign.sh keychain     # then sign, package, finalize
```

The pipeline never runs a build locally; these command lines only help to rehearse a single step.

## Known limits

- The Inno Setup uninstaller (`unins000.exe`) is generated on the target machine at install time and carries no
  Authenticode signature.
- The notarization ticket, in `official` mode, is stapled to the DMG; the `.app` inside relies on the notarization
  recorded for the DMG, which is how Apple documents disk image distribution.
- A self-signed certificate expires with the material in `signing/`; regenerate and re-release rather than reusing an
  expired certificate.
- The first real run has to prove the credentials end to end. A dry run builds and gates without creating a tag or a
  release.
