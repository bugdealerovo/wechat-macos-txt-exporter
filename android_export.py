#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Android 微信聊天记录（EnMicroMsg.db）纯 Python 离线解密与 TXT 纯文本提取工具

适用场景:
  1. 已获取 Root 权限的安卓手机 / 安卓模拟器（如 MuMu、雷电模拟器）
  2. 也可以直接在安卓手机本机的 Termux (配合 tsu/su) 中离线运行
  * 注: 未 Root 的普通安卓手机无法直接读取 /data/data/com.tencent.mm，请使用手机微信自带
    「我 -> 设置 -> 聊天 -> 聊天记录迁移与备份 -> 迁移 -> 迁移到电脑微信」，然后运行本仓库的
    macOS 脚本 (macos_extract_key.sh) 或 Windows 脚本 (windows_extract.ps1) 即可免 Root 提取。

特点:
  - 纯 Python (pycryptodome + 标准库 sqlite3) 逐页解密 SQLCipher 数据库，无需编译 pysqlcipher3
  - 自动适配 SQLCipher v1/v2/v3（自动检测 1024/4096 页大小及 HMAC 开关）
  - 自动从 auth_info_key_prefs.xml 提取 UIN 并计算 7 位密钥 MD5(IMEI + UIN)[:7]
  - 支持 --adb 一键从已连接且开启 Root 的安卓设备/模拟器拉取并导出 TXT

用法示例:
  # 方式 A: 通过 ADB 自动从已 Root 手机/模拟器提取并导出 TXT
  python3 android_export.py --adb --out ./export_android

  # 方式 B: 对已导出的 EnMicroMsg.db + auth_info_key_prefs.xml 离线解密并导出 TXT
  python3 android_export.py --db ./EnMicroMsg.db --prefs ./auth_info_key_prefs.xml --out ./export_android

  # 方式 C: 直接指定 7 位密钥（或指定 --uin 与可选 --imei）离线解密导出
  python3 android_export.py --db ./EnMicroMsg.db --key a1b2c3d --out ./export_android
"""

import argparse
import collections
import csv
import datetime
import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from Crypto.Cipher import AES
from Crypto.Protocol.KDF import PBKDF2

DEFAULT_IMEI = "1234567890ABCDEF"
SQLITE_HEADER = b"SQLite format 3\x00"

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
    10000: "[系统消息]",
    10002: "[撤回/系统提示]",
}


def safe_filename(name: str, fallback: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (name or "").strip())
    cleaned = cleaned.strip(". ")
    return (cleaned or fallback)[:80]


def compute_android_key(uin: str, imei: str = DEFAULT_IMEI) -> str:
    raw = f"{imei}{uin}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()[:7].lower()


def parse_uin_from_prefs(xml_path: Path) -> Optional[str]:
    tree = ET.parse(xml_path)
    root = tree.getroot()
    for key_name in ("_auth_uin", "default_uin"):
        for tag in ("int", "long", "string"):
            for elem in root.findall(f".//{tag}[@name='{key_name}']"):
                val = elem.get("value") or (elem.text.strip() if elem.text else None)
                if val and val != "0":
                    return str(val)
    return None


def _try_decrypt_page1(page1: bytes, password: str, page_size: int, kdf_iter: int, reserve_sz: int) -> Optional[bytes]:
    if len(page1) < page_size or page_size <= 16 + reserve_sz:
        return None
    salt = page1[:16]
    key = PBKDF2(password.encode("utf-8"), salt, dkLen=32, count=kdf_iter, hmac_hash_module=hashlib.sha1)
    iv_offset = page_size - reserve_sz
    iv = page1[iv_offset : iv_offset + 16]
    ciphertext = page1[16:iv_offset]
    if len(ciphertext) % 16 != 0:
        return None
    dec = AES.new(key, AES.MODE_CBC, iv).decrypt(ciphertext)
    # 校验 SQLite Header 偏移 16..23:
    # dec[0:2] 为大端页大小 (page_size；65536 时为 1)
    # dec[4] 为每页末尾保留字节数 (reserve_sz)
    # dec[5:8] 固定为 0x40 0x20 0x20 (SQLite B-tree 固定载荷比例常数)
    hdr_page_size = int.from_bytes(dec[0:2], "big")
    expected_hdr_ps = 1 if page_size == 65536 else page_size
    if hdr_page_size == expected_hdr_ps and dec[5:8] == b"\x40\x20\x20" and dec[4] == reserve_sz:
        return key
    return None


def decrypt_enmicromsg(encrypted_db: Path, decrypted_db: Path, candidate_keys: List[str]) -> str:
    data = encrypted_db.read_bytes()
    if data[:16] == SQLITE_HEADER:
        shutil.copy2(encrypted_db, decrypted_db)
        return "(已是明文SQLite)"

    # 自动探测 SQLCipher 参数组合:
    # - SQLCipher v1 (经典 EnMicroMsg.db): page_size=1024, kdf_iter=4000, HMAC=OFF (reserve=16)
    # - SQLCipher v2: page_size=1024, kdf_iter=4000, HMAC-SHA1=ON (reserve=48)
    # - SQLCipher v3: page_size=1024/4096, kdf_iter=64000, HMAC-SHA1=ON (reserve=48)
    param_Profiles = [
        (1024, 4000, 16),
        (1024, 4000, 48),
        (4096, 4000, 16),
        (4096, 4000, 48),
        (1024, 64000, 48),
        (4096, 64000, 48),
    ]

    matched: Optional[Tuple[str, bytes, int, int]] = None
    for pwd in candidate_keys:
        for page_size, kdf_iter, reserve_sz in param_Profiles:
            if len(data) < page_size:
                continue
            aes_key = _try_decrypt_page1(data[:page_size], pwd, page_size, kdf_iter, reserve_sz)
            if aes_key is not None:
                matched = (pwd, aes_key, page_size, reserve_sz)
                break
        if matched:
            break

    if not matched:
        raise ValueError(
            "未能解开 EnMicroMsg.db（密钥或参数不匹配）。若设备为早期安卓版本，请尝试通过 --imei 传入真实设备 IMEI。"
        )

    used_pwd, aes_key, page_size, reserve_sz = matched
    num_pages = len(data) // page_size

    with open(decrypted_db, "wb") as fout:
        for i in range(num_pages):
            page = data[i * page_size : (i + 1) * page_size]
            iv_offset = page_size - reserve_sz
            iv = page[iv_offset : iv_offset + 16]
            if i == 0:
                ciphertext = page[16:iv_offset]
                dec = AES.new(aes_key, AES.MODE_CBC, iv).decrypt(ciphertext)
                fout.write(SQLITE_HEADER + dec + (b"\x00" * reserve_sz))
            else:
                # 全零空页保持原样
                if page == b"\x00" * page_size:
                    fout.write(page)
                else:
                    ciphertext = page[:iv_offset]
                    dec = AES.new(aes_key, AES.MODE_CBC, iv).decrypt(ciphertext)
                    fout.write(dec + (b"\x00" * reserve_sz))

    return used_pwd


def export_sqlite_to_txt(sqlite_path: Path, out_base_dir: Path) -> None:
    out_all_dir = out_base_dir / "txt_按会话导出"
    out_pure_dir = out_base_dir / "txt_仅纯文字"
    for root in (out_all_dir, out_pure_dir):
        (root / "单聊").mkdir(parents=True, exist_ok=True)
        (root / "群聊").mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    cur = conn.cursor()

    contacts: Dict[str, str] = {}
    try:
        cur.execute("SELECT username, conRemark, nickname FROM rcontact")
        for username, remark, nickname in cur.fetchall():
            if not username:
                continue
            display = (remark or "").strip() or (nickname or "").strip() or username
            contacts[username] = display
    except sqlite3.Error:
        pass

    cur.execute("SELECT talker, isSend, type, createTime, content FROM message ORDER BY createTime ASC")
    convs = collections.defaultdict(list)
    total_msgs = 0
    for talker, is_send, msg_type, create_time, content in cur.fetchall():
        if not talker:
            continue
        ts_sec = float(create_time or 0) / 1000.0 if (create_time or 0) > 1e11 else float(create_time or 0)
        convs[talker].append((ts_sec, int(is_send or 0), int(msg_type or 0), content or ""))
        total_msgs += 1
    conn.close()

    used_names = set()
    index_rows = []
    total_pure_text = 0
    global_min_ts = None
    global_max_ts = None

    sorted_convs = sorted(convs.items(), key=lambda kv: len(kv[1]), reverse=True)

    for talker, items in sorted_convs:
        is_group = talker.endswith("@chatroom")
        sub = "群聊" if is_group else "单聊"
        label = contacts.get(talker, talker)

        base_name = safe_filename(label, safe_filename(talker, "chat"))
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
        first_ts = items[0][0]
        last_ts = items[-1][0]
        if first_ts > 0:
            global_min_ts = first_ts if global_min_ts is None else min(global_min_ts, first_ts)
        if last_ts > 0:
            global_max_ts = last_ts if global_max_ts is None else max(global_max_ts, last_ts)

        for ts, is_send, mt, raw_content in items:
            dt_str = (
                datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
                if ts > 0
                else "未知时间"
            )
            is_self = is_send == 1
            body = raw_content.strip()
            sender = "我" if is_self else label

            # 安卓群聊非本人发送的消息通常形如 "wxid_xxxx:\n实际消息内容"
            if is_group and not is_self and ":\n" in body:
                prefix, rest = body.split(":\n", 1)
                if prefix and len(prefix) < 64 and " " not in prefix:
                    sender = contacts.get(prefix, prefix)
                    body = rest.strip()

            if mt == 1:
                if body:
                    pure_lines.append(f"[{dt_str}] {sender}: {body}")
                    total_pure_text += 1
                text_out = body
            else:
                tag = TYPE_LABEL.get(mt, f"[消息类型:{mt}]")
                text_out = f"{tag} {body}".strip() if body and not body.startswith("<") else tag

            all_lines.append(f"[{dt_str}] {sender}: {text_out}")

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
    t0 = datetime.datetime.fromtimestamp(global_min_ts).strftime("%Y-%m-%d") if global_min_ts else "-"
    t1 = datetime.datetime.fromtimestamp(global_max_ts).strftime("%Y-%m-%d") if global_max_ts else "-"
    print(
        f"[完成] 总消息: {total_msgs} 条 | 纯文字: {total_pure_text} 条 | "
        f"会话: {len(index_rows)} 个（单聊 {n_direct}, 群聊 {n_groups}）| 范围: {t0} ~ {t1}"
    )
    print(f"  - 纯文字目录:   {out_pure_dir}")
    print(f"  - 完整会话目录: {out_all_dir}")
    print(f"  - 会话总览索引: {index_csv}")


def adb_pull_root_files(work_dir: Path) -> Tuple[Path, Path]:
    if not shutil.which("adb"):
        raise RuntimeError("未找到 adb 命令，请先安装 Android Platform Tools 并开启 USB 调试与 Root 权限")

    def su_cat(remote_path: str, local_file: Path) -> None:
        proc = subprocess.run(
            ["adb", " exec-out" if False else "exec-out", "su", "-c", f"cat '{remote_path}'"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            raise RuntimeError(f"无法通过 adb root 读取 {remote_path}: {proc.stderr.decode('utf-8', 'ignore')}")
        local_file.write_bytes(proc.stdout)

    prefs_local = work_dir / "auth_info_key_prefs.xml"
    su_cat("/data/data/com.tencent.mm/shared_prefs/auth_info_key_prefs.xml", prefs_local)

    proc = subprocess.run(
        ["adb", "exec-out", "su", "-c", "find /data/data/com.tencent.mm/MicroMsg -maxdepth 2 -name EnMicroMsg.db"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    candidates = [line.strip() for line in proc.stdout.decode("utf-8", "ignore").splitlines() if line.strip()]
    if not candidates:
        raise RuntimeError("未在 /data/data/com.tencent.mm/MicroMsg 下找到 EnMicroMsg.db")

    db_local = work_dir / "EnMicroMsg.db"
    su_cat(candidates[0], db_local)
    return db_local, prefs_local


def main() -> None:
    ap = argparse.ArgumentParser(description="Android 微信 EnMicroMsg.db 离线解密与 TXT 文本导出工具")
    ap.add_argument("--adb", action="store_true", help="通过 ADB Root 自动从已连接的安卓设备/模拟器拉取数据库与配置")
    ap.add_argument("--db", help="本地 EnMicroMsg.db 文件路径")
    ap.add_argument("--prefs", help="本地 auth_info_key_prefs.xml 文件路径（自动解析 UIN）")
    ap.add_argument("--uin", help="手动指定微信账号数字 UIN（可为负数）")
    ap.add_argument("--imei", default=DEFAULT_IMEI, help=f"设备 IMEI（现代安卓微信默认固定为 {DEFAULT_IMEI}）")
    ap.add_argument("--key", help="直接指定 7 位数据库密钥（指定后无需 --prefs / --uin）")
    ap.add_argument("--out", default="./export_android", help="TXT 导出输出目录（默认: ./export_android）")
    ap.add_argument("--keep-decrypted-db", action="store_true", help="在输出目录保留解密后的明文 SQLite 文件")
    args = ap.parse_args()

    out_dir = Path(args.out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="wx_android_") as tmp:
        tmp_dir = Path(tmp)
        if args.adb:
            print("==> 正在通过 ADB Root 从安卓设备读取 EnMicroMsg.db 与配置文件...")
            db_path, prefs_path = adb_pull_root_files(tmp_dir)
        else:
            if not args.db:
                ap.error("未启用 --adb 时，必须通过 --db 指定 EnMicroMsg.db 文件路径")
            db_path = Path(args.db).expanduser()
            prefs_path = Path(args.prefs).expanduser() if args.prefs else None

        candidate_keys: List[str] = []
        if args.key:
            candidate_keys.append(args.key.strip().lower())
        else:
            uin = args.uin
            if not uin and prefs_path and prefs_path.is_file():
                uin = parse_uin_from_prefs(prefs_path)
            if not uin:
                ap.error("请提供 --key、--uin 或包含 _auth_uin 的 --prefs (auth_info_key_prefs.xml)")
            candidate_keys.append(compute_android_key(str(uin), args.imei))
            if args.imei != DEFAULT_IMEI:
                candidate_keys.append(compute_android_key(str(uin), DEFAULT_IMEI))
            # 部分版本使用空 IMEI
            candidate_keys.append(compute_android_key(str(uin), ""))

        dec_db_path = (out_dir / "EnMicroMsg_decrypted.db") if args.keep_decrypted_db else (tmp_dir / "decrypted.db")
        print("==> 正在离线解密 EnMicroMsg.db...")
        decrypt_enmicromsg(db_path, dec_db_path, candidate_keys)
        print("==> 数据库解密成功，正在按单聊/群聊拆分为 .txt 文本...")
        export_sqlite_to_txt(dec_db_path, out_dir)


if __name__ == "__main__":
    main()
