<p align="center">
  <a href="access-control.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="access-control.zh-CN.md">简体中文</a></sub>
</p>

# Access Control Configuration

This document describes the `[access]` access control settings in `config.toml`, including mode switches, group/private allowlists and blocklists, and superadmin private chat bypass policies.

## Configuration Options

```toml
[access]
mode = "off" # off / blacklist / allowlist

allowed_group_ids = []
blocked_group_ids = []

allowed_private_ids = []
blocked_private_ids = []

superadmin_bypass_allowlist = true
superadmin_bypass_private_blacklist = false
```

## `mode` Behavior

| mode | Behavior |
| --- | --- |
| `off` | Disables access control; no allowlist or blocklist filtering |
| `blacklist` | Blocks only according to the blocklist: `blocked_group_ids` / `blocked_private_ids` |
| `allowlist` | Allows only according to the allowlist: `allowed_group_ids` / `allowed_private_ids` |

Notes:
- When `mode=blacklist`, `allowed_*` fields are not evaluated.
- When `mode=allowlist`, `blocked_*` fields are not evaluated.
- When `mode=allowlist`, group and private lists take effect independently:
  - `allowed_group_ids=[]` means no restriction on group chats.
  - `allowed_private_ids=[]` means no restriction on private chats.
- If `mode` is not configured while blocklist/allowlist fields already exist, the system enters legacy compatibility mode to preserve prior behavior. Explicitly setting `mode` as soon as possible is recommended.

## Superadmin Private Chat Bypass

Affects only private chat evaluation, not group chat evaluation:

- `superadmin_bypass_allowlist=true`  
  When `mode=allowlist`, superadmins can bypass `allowed_private_ids`.
- `superadmin_bypass_private_blacklist=true`  
  When `mode=blacklist`, superadmins can bypass `blocked_private_ids`.

## Common Examples

### 1) Disable Access Control

```toml
[access]
mode = "off"
```

### 2) Blacklist Mode (Block Specific Groups and Private Chats)

```toml
[access]
mode = "blacklist"
blocked_group_ids = [123456789, 987654321]
blocked_private_ids = [1122334455]
superadmin_bypass_private_blacklist = false
```

### 3) Allowlist Mode (Allow Only Specific Groups and Private Chats)

```toml
[access]
mode = "allowlist"
allowed_group_ids = [123456789, 987654321]
allowed_private_ids = [1122334455]
superadmin_bypass_allowlist = true
```

## Scope

Access control applies simultaneously to:
- Inbound message handling (group chats, private chats, pokes)
- Outbound message delivery (text, files, pokes)
- Tool calls and automation delivery paths

Therefore, this configuration uniformly governs both receiving and sending messages.

WeChat iLink private chats participate in `allowed_private_ids` / `blocked_private_ids` evaluation using their bound logical QQ number. Binding does not bypass the lists; if the logical QQ is a superadmin, it continues to follow the two superadmin bypass toggles on this page. Unknown WeChat senders are quarantined before access control and message handling; see [WeChat iLink Integration](wechat-ilink.md).

## Relationship to Naga Session Policy & Feature-Level Lists

Global `[access]` controls whether the bot as a whole can receive and send messages.

- **Feature-level allowlists/blacklists**: `[core].process_every_message_mode` (group ordinary message auto-reply), `[reply_judge].mode` (shared by reply judging and silent memory extraction), and `[message_polish].mode` (outbound persona polishing for groups and private chats) share the exact same `off` / `blacklist` / `allowlist` semantics as `[access]` (including "empty allowlist = unrestricted" per dimension); see [configuration.md](configuration.md).
- **Naga session policy**: Naga has a separate session policy (`[naga].mode` + group/private lists) that, once the Naga master switch is enabled, decides per group/private chat whether to enable NagaAgent prompts/tools and external gateway features (`/naga`, bindings, callback delivery). The mode names are the same (`off` / `blacklist` / `allowlist`), except **an empty Naga allowlist is fail-closed (denies all)**, unlike "empty list means unrestricted" here; see [configuration.md §4.28](configuration.md).
