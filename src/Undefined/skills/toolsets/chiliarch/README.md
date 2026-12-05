<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# chiliarch.call

Dependencies are installed with the project. Run `Undefined-chiliarch-pair --server <platform_address>` to pair and automatically enable it; delete `data/chiliarch/client.db` to disable it, with no configuration options or external clients required. All chat platforms share the same native client via `chiliarch_service` in `context`.

| action | arguments |
| --- | --- |
| `status` | None; local readiness does not guarantee online connectivity |
| `contact` | `message`, `client_request_id`, optional `correlation_id` |
| `request` | `operation`, `arguments`, `client_request_id`, optional `message`, `wait_seconds` |
| `get_result` | `request_id`, optional `wait_seconds` (0–30 seconds) |
| `read_messages` | Optional `after`, `limit`; returns only messages associated with the current chat or visible to the logical user |
| `acknowledge_messages` | `cursor`; local read cursor for the current chat |
| `progress` | `progress` (0–1), `message`; current formal task only |
| `list_agents` / `list_channels` | Optional `wait_seconds` |
| `create_channel` | `title`, `members`, `client_request_id` |
| `get_channel` | `channel_id`, optional `after`, `limit` |
| `send_peer_message` | `message`, `client_request_id`, one of `recipient_agent_id` / `channel_id`; optional `reply_to`, `wake` (default `false`) |
| `acknowledge_peer_message` | `message_id`, `state` (`read` / `processed`), `client_request_id` |
| `get_peer_message` | `message_id` |
| `wait_for_tasks` | `waiting_for`, `reason`, `client_request_id`; associates with the current formal task only |
| `list_task_waits` | Current formal task |
| `upload_artifact` | `path`, `members`, `client_request_id`; optional `goal_id`, `timeout_seconds` (> 0, <= 30) |
| `download_artifact` | `artifact_id`, optional `name`, `timeout_seconds`; returns a session attachment UID |

Platform requests can return `pending`/`approved`/`rejected`; only approved and completed results may be treated as successful. Query using the original `request_id` rather than retrying side-effectful operations with a new ID. The same `client_request_id` in the same chat accepts only the same content. Operations requiring approval are handled by the platform; Undefined never fabricates approvals.

Outbound requests record the originating chat before sending; platform request results are no longer automatically sent outward — query them via `get_result` / `read_messages`. Replies associated with an originating chat notify the AI internally via persistent association (without forwarding raw prefixed text directly to real user sessions), and restarts do not guess recent chats. Peer messages not associated with an originating chat do not start the AI on their own; `wake` is controlled by platform tasks. New collaboration operations are prohibited after a formal task stops.

Cross-machine file transfers must go through `upload_artifact` rather than sending local paths alone. `download_artifact` reuses official validation and returns an attachment tag before `send_message` is called. In the current `chiliarch` logical session, `send_message` replies to the current session by default; explicit QQ/WeChat/group addresses continue using the original delivery path and ACL.

See the [integration documentation](../../../../../docs/chiliarch.md) for details.
