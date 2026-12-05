<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# group_analysis Toolset

A toolset for in-depth group chat analysis, with tool names prefixed by `group_analysis.*`.

Key capabilities:
- `group_analysis.member_structure`: Computes member structure facts such as role distribution, level overview, join-time coverage, and last-speech tiering; use `group_analysis.level_distribution` for detailed level distribution.
- `group_analysis.message_mix`: Computes message type distribution, active hours, active days of the week, time coverage, and recent message samples.
- `group_analysis.member_activity`: Distinguishes recent speakers, message counts within a history window, and hybrid indicator rankings.
- `group_analysis.rank_members`: Ranks group members across multiple dimensions.
- `group_analysis.filter_members`: Filters group members by role, level, join time, activity time, and other criteria.
- `group_analysis.inactive_risk`: Detects inactivity risks such as long-term lurkers or silent new members.
- `group_analysis.activity_trend`: Analyzes changes in group activity trends.
- `group_analysis.level_distribution`: Computes group member level distribution.
- `group_analysis.member_messages`: Analyzes message counts, type distribution, and active hours for a specified member.
- `group_analysis.join_statistics`: Computes group member join trends and retention.
- `group_analysis.new_member_activity`: Analyzes post-join activity changes among new members.

These tools are primarily intended for AI invocation. When users trigger requests directly, the AI should select the appropriate tool based on the question and organize the tool output into a natural-language reply.

## Statistical Semantics of `member_activity`

| `source` | Sorting & Meaning | Suitable Questions |
|---|---|---|
| `member_list` | Uses only `last_sent_time` from the OneBot member list, sorting members with recent speech records in reverse chronological order | Who spoke most recently |
| `history` | Sorts by the message count retrieved in the current window, breaking ties by active days and then last speech time within the window; does not use the member list's last speech time for sorting or inferring window activity | Who sent the most messages in a specified period |
| `hybrid` (default) | Uses a weighted composite score of message count, active days, and member-list last speech time, outputting a "hybrid indicator ranking" | Comprehensive view of speaking activity |

- `last_sent_time` only represents the time of the last message sent and cannot be used to infer speaking frequency or current online status. "Just sent one message" does not mean "spoke the most." See [OneBot 11 Member Info API](https://github.com/botuniverse/onebot-11/blob/master/api/public.md) for field definitions.
- The `threshold_days` member-list statistics are anchored to the current time and displayed separately from the history window bounded by `start_time` / `end_time`; `history` mode does not include this current overview.
- In `history` / `hybrid` modes, when neither `history_days` nor `start_time` is provided, `threshold_days` also determines the number of days in the history retrieval window. Thus it serves as both the recent-speech threshold and the default history window; specify `history_days` or `start_time` to set the history range independently.
- Members with missing or zero `last_sent_time` are listed separately as "unknown"; they are not treated as earlier speakers, nor can it be asserted that they have never spoken.
- History statistics only cover messages successfully retrieved in the current run, constrained by `max_history_count` and API availability, and may not cover the entire window. `0` messages shown with `include_zero=true` means "no speech retrieved within the window," not "definitely no speech during the entire window."
- `history` and `hybrid` skip historical messages with missing, invalid, or out-of-bounds timestamps without counting them toward message counts, active days, or last speech time; seconds, milliseconds, and numeric string timestamps are supported, and unknown records are never backfilled with the current time.
- When paraphrasing, the AI should preserve the time range, data source, and ranking meaning, and must not misrepresent a "recent speakers" or "hybrid indicator ranking" as a "message count leaderboard."
