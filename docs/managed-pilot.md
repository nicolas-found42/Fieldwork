# Managed pilot workspaces

A managed Fieldwork installation has its own encrypted workspace, connector credentials, and device ID. The administrator controls which sources sync and how many days of connector records Fieldwork keeps. Fieldwork continues drafting with the last verified policy when the laptop is offline. A separate unmanaged workspace can still be installed on the same Mac.

[Workspace concepts](learn.md#workspace) · [Mac build guide](quick-starts.md#build-the-macos-menu-bar-app) · [Connect account sources](connect-account-sources.md) · [Command reference](reference.md#managed-workspace)

## Provision the administrator policy

Generate a signing key on an administrator machine. Store the private key in the organization’s secret storage and distribute the public key with the managed installation. Use a different device ID and HTTPS policy URL for each laptop. The policy host serves signed JSON files and does not receive vault contents.

```sh
umask 077
openssl genrsa -out pilot-admin.pem 3072
openssl rsa -in pilot-admin.pem -pubout -out pilot-admin-public.pem
```

Save the policy as `policy.json` in the directory where you run the signing command. Use the source display names from **Connections** and `null` for indefinite retention. This setting applies to synced source records. User-authored sessions, annotations, and approved work remain available until the workspace is revoked.

```json
{
  "enabled_sources": ["Gmail", "Google Calendar", "Google Drive", "HubSpot", "Meeting transcripts"],
  "retention_days": 365
}
```

Sign the policy and publish the resulting file at the laptop’s policy URL. Increase the revision for each publication for that device. [OpenSSL signature commands](https://docs.openssl.org/master/man1/openssl-dgst/)

```sh
python3 managed_workspace.py sign pilot-laptop-01 1 pilot-admin.pem --policy policy.json > pilot-laptop-01.json
```

## Install on a Mac

Run enrollment from the repository root in the pilot user’s local macOS account. Use a new profile path. The first launch creates its AES-256 workspace and stores the unlock secret in that user’s login Keychain. Connect source accounts from Fieldwork when the user is available to authorize them. [Apple Keychain items](https://developer.apple.com/documentation/security/keychain-items)

```sh
profile="$HOME/Library/Application Support/Fieldwork/Pilot-01"
mkdir -p "$(dirname "$profile")"
python3 managed_workspace.py enroll "$profile" pilot-laptop-01 https://pilot.example.com/devices/pilot-laptop-01.json pilot-admin-public.pem
python3 app.py --managed-profile "$profile" --port 8741
```

For a per-user menu bar install, build to an unused app path with the same profile. Follow the [laptop quick start](quick-starts.md#laptop) to prepare Python and the local models before the first offline session. Dictation uses the [local voice setup](guides.md#dictate-a-request-on-apple-silicon). The Fieldwork menu has session controls and an optional Control–Shift–Space shortcut.

```sh
mkdir -p "$HOME/Applications"
FIELDWORK_MANAGED_PROFILE="$profile" macos/build.sh "$HOME/Applications/Fieldwork Pilot.app"
```

On the first launch, external source sync remains paused until Fieldwork receives a valid policy. The service checks the policy at launch and approximately every 30 seconds while it runs. A stale, unsigned, or mismatched command leaves the last verified policy in effect.

## Revoke a lost laptop’s workspace

Publish a signed revoke command for that device at a higher revision. Revocation is permanent for that enrollment. Keep the command available until the Mac has received it.

```sh
python3 managed_workspace.py sign pilot-laptop-01 2 pilot-admin.pem --revoke > pilot-laptop-01.json
```

When the managed service receives the command, it stops serving the workspace, removes its local connector credentials, detaches its disk image, and deletes its Keychain unlock secret. The image remains as ciphertext. Any separate copies, exported documents, and provider-side credentials follow their own retention and revocation policies. A disconnected, sleeping, or powered-off Mac receives the command when it next runs Fieldwork with a connection. Use the organization’s device management service if the whole Mac must be erased. [Apple remote erase](https://help.apple.com/pdf/security/en_US/apple-platform-security-guide.pdf#page=238)

The in-repository device lab exercises offline delivery and reset with disposable workspaces. The managed workspace tests exercise revocation with real temporary encrypted images and an isolated test Keychain. See the [offline acceptance report](workspace-review/offline-acceptance.md) for the scope of pilot evidence.
