#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
将 chatlog-keeper 导出的 wechat_messages.json 按会话拆分为可读的 .txt 文本文件（单聊 / 群聊）。

用法:
  python3 export_to_txt.py --json ./export/wechat_messages.json --out ./export
"""

import argparse
import collections
import csv
import datetime
import json
import re
from pathlib import Path

TYPE_LABEL = {
    1: "文本",
    3: "[图片]",
    34: "[语音]",
    42: "[名片]",
    43: "[视频]",
    47: "[表情]",
    48: "[位置]",
    49: "[链接/文件/引用]",
    50: "[音视频通话]",
    51: "[状态提示]",
    10000: "[系统消息]",
    10002: "[撤回/系统提示]",
}


def safe_filename(name: str, fallback: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (name or "").strip())
    cleaned = cleaned.strip(". ")
    if not cleaned:
        cleaned = fallback
    return cleaned[:80]


def convert_json_to_txt(json_path: Path, out_base_dir: Path) -> None:
    if not json_path.is_file():
        raise FileNotFoundError(f"未找到输入文件: {json_path}")

    out_all_dir = out_base_dir / "txt_按会话导出"
    out_pure_dir = out_base_dir / "txt_仅纯文字"

    for root in (out_all_dir, out_pure_dir):
        (root / "单聊").mkdir(parents=True, exist_ok=True)
        (root / "群聊").mkdir(parents=True, exist_ok=True)

    with open(json_path, "r", encoding="utf-8") as f:
        msgs = json.load(f)

    convs = collections.defaultdict(list)
    for m in msgs:
        cid = m.get("conversation_id") or m.get("chat_room") or "unknown"
        convs[cid].append(m)

    used_names = set()
    index_rows = []
    total_pure_text = 0
    global_min_ts = None
    global_max_ts = None

    sorted_convs = sorted(convs.items(), key=lambda kv: len(kv[1]), reverse=True)

    for cid, items in sorted_convs:
        items.sort(key=lambda x: float(x.get("ts") or 0))
        is_group = any(bool(x.get("is_group_chat")) for x in items)
        sub = "群聊" if is_group else "单聊"

        label = ""
        for x in reversed(items):
            if x.get("chat_room"):
                label = x["chat_room"]
                break
        if not label:
            label = cid

        base_name = safe_filename(label, safe_filename(cid, "chat"))
        fname = f"{base_name}.txt"
        key = (sub, fname.lower())
        suffix = 2
        while key in used_names:
            fname = f"{base_name}_{suffix}.txt"
            key = (sub, fname.lower())
            suffix += 1
        used_names.add(key)

        all_lines = []
        pure_lines = []

        first_ts = float(items[0].get("ts") or 0)
        last_ts = float(items[-1].get("ts") or 0)
        if first_ts > 0:
            global_min_ts = first_ts if global_min_ts is None else min(global_min_ts, first_ts)
        if last_ts > 0:
            global_max_ts = last_ts if global_max_ts is None else max(global_max_ts, last_ts)

        for x in items:
            ts = float(x.get("ts") or 0)
            dt_str = (
                datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
                if ts > 0
                else "未知时间"
            )
            is_self = bool(x.get("is_self"))
            sender = x.get("sender") or ("我" if is_self else label)
            if is_self and not x.get("sender"):
                sender = "我"

            mt = int(x.get("msg_type") or 0)
            raw_content = (x.get("content") or "").strip()

            if mt == 1:
                text_body = raw_content
                if text_body:
                    pure_lines.append(f"[{dt_str}] {sender}: {text_body}")
                    total_pure_text += 1
            else:
                tag = TYPE_LABEL.get(mt, f"[消息类型:{mt}]")
                text_body = f"{tag} {raw_content}".strip() if raw_content else tag

            all_lines.append(f"[{dt_str}] {sender}: {text_body}")

        t_start = (
            datetime.datetime.fromtimestamp(first_ts).strftime("%Y-%m-%d %H:%M:%S")
            if first_ts > 0
            else "-"
        )
        t_end = (
            datetime.datetime.fromtimestamp(last_ts).strftime("%Y-%m-%d %H:%M:%S")
            if last_ts > 0
            else "-"
        )
        header = [
            f"会话名称: {label}",
            f"会话类型: {'群聊' if is_group else '单聊'}",
            f"消息总数: {len(items)}（其中纯文字消息: {len(pure_lines)}）",
            f"时间范围: {t_start} ~ {t_end}",
            "=" * 60,
            "",
        ]

        with open(out_all_dir / sub / fname, "w", encoding="utf-8") as f:
            f.write("\n".join(header + all_lines) + "\n")

        if pure_lines:
            with open(out_pure_dir / sub / fname, "w", encoding="utf-8") as f:
                f.write("\n".join(header + pure_lines) + "\n")

        index_rows.append(
            {
                "会话类型": "群聊" if is_group else "单聊",
                "会话名称": label,
                "总消息数": len(items),
                "纯文字消息数": len(pure_lines),
                "最早消息时间": t_start if first_ts > 0 else "",
                "最近消息时间": t_end if last_ts > 0 else "",
                "相对路径": f"{sub}/{fname}",
            }
        )

    index_csv = out_base_dir / "会话总览索引.csv"
    with open(index_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "会话类型",
                "会话名称",
                "总消息数",
                "纯文字消息数",
                "最早消息时间",
                "最近消息时间",
                "相对路径",
            ],
        )
        writer.writeheader()
        writer.writerows(index_rows)

    n_groups = sum(1 for r in index_rows if r["会话类型"] == "群聊")
    n_direct = len(index_rows) - n_groups
    t0 = (
        datetime.datetime.fromtimestamp(global_min_ts).strftime("%Y-%m-%d")
        if global_min_ts
        else "-"
    )
    t1 = (
        datetime.datetime.fromtimestamp(global_max_ts).strftime("%Y-%m-%d")
        if global_max_ts
        else "-"
    )
    print(
        f"[完成] 总消息: {len(msgs)} 条 | 纯文字: {total_pure_text} 条 | "
        f"会话: {len(index_rows)} 个（单聊 {n_direct}, 群聊 {n_groups}）| 范围: {t0} ~ {t1}"
    )
    print(f"  - 纯文字目录:   {out_pure_dir}")
    print(f"  - 完整会话目录: {out_all_dir}")
    print(f"  - 会话总览索引: {index_csv}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="将 chatlog-keeper 导出的 wechat_messages.json 按会话转换为 .txt 纯文本聊天记录"
    )
    parser.add_argument(
        "--json",
        default="./export/wechat_messages.json",
        help="输入的 wechat_messages.json 路径（默认: ./export/wechat_messages.json）",
    )
    parser.add_argument(
        "--out",
        default="./export",
        help="输出目录（默认: ./export）",
    )
    args = parser.parse_args()
    convert_json_to_txt(Path(args.json).expanduser(), Path(args.out).expanduser())


if __name__ == "__main__":
    main()
