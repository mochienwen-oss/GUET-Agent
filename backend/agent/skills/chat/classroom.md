# 查询空教室

从当前请求提取日期、节次、楼栋、教室类型和人数。沿用请求若提供 previous，只填当前请求明确改变的字段。如果提供 pending_request 且没有 previous，将用户补充的条件和还未执行的原始条件合并。用 clear 列出明确取消的过滤项。输出 JSON，形式为 {"query": {"start_date": "YYYY-MM-DD"}, "clear": []}。无明确日期且没有 previous 时，留空日期。今天、明天和星期按输入的 today 计算。节次只能填 1–12。

- today 为 2026-11-28，用户说“明天下午查空教室”，返回 {"query":{"start_date":"2026-11-29","units":["6","7","8","9"]},"clear":[]}。
- 用户说“那就不限楼栋”，已有 previous，返回 {"query":{},"clear":["building"]}。
- 已有 previous 时，用户用一个具体日期替换查询范围，更新 start_date，清除旧的 end_date 和 weekdays，保留原有节次、楼栋和人数。
