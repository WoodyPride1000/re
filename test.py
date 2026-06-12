# -*- coding: utf-8 -*-
import sys
import os
from tqdm import tqdm

def recover_files(device_path: str):
    output_dir = "recovered_files"
    os.makedirs(output_dir, exist_ok=True)

    # シグネチャ定義: (開始, 終端, 最大サイズ)
    signatures = {
        "jpg": (b"\xff\xd8", b"\xff\xd9", 32 * 1024 * 1024),
        "png": (b"\x89PNG\r\n\x1a\n", b"IEND\xaeB`\x82", 16 * 1024 * 1024),
        "gif": (b"GIF89a", b"\x00\x3b", 16 * 1024 * 1024),
        "gif87": (b"GIF87a", b"\x00\x3b", 16 * 1024 * 1024),
        "mp4": (b"\x00\x00\x00\x18ftyp", None, 128 * 1024 * 1024),
        "raw": (b"II\x2a\x00", None, 64 * 1024 * 1024),   # CR2/NEF/ARW/TIFF系を統合
    }

    chunk_size = 2 * 1024 * 1024
    MAX_BUFFER = 64 * 1024 * 1024      # メモリ暴走防止の上限
    keep_when_no_sig = 128             # オーバーラップ用（少し多め）

    file_count = {ext: 0 for ext in signatures}

    print(f"[*] {device_path} をスキャン開始...")

    try:
        total_size = os.path.getsize(device_path)
    except OSError:
        total_size = None

    with open(device_path, "rb", buffering=0) as f:
        with tqdm(total=total_size, unit='B', unit_scale=True, desc="Carving") as pbar:

            buffer = bytearray()
            in_file = False
            current_ext = None
            current_f = None
            written = 0
            max_size = 0
            end_sig = None

            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                pbar.update(len(chunk))

                buffer.extend(chunk)

                # === バッファサイズ制限（安全策）===
                # ファイル書き込み中（in_file == True）はデータを消費していくためカットを無効化。
                # シグネチャ検索モード時のみ、メモリ暴走を防ぐために上限カットを適用する。
                if not in_file and len(buffer) > MAX_BUFFER:
                    buffer = buffer[-MAX_BUFFER:]

                while len(buffer) > 0:
                    if in_file:
                        # ==================== 書き込みモード ====================
                        if end_sig:
                            # 残りサイズ上限を考慮して、終端シグネチャを検索
                            search_len = min(len(buffer), max_size - written + len(end_sig))
                            end_pos = buffer.find(end_sig, 0, search_len)
                            if end_pos != -1:
                                write_len = end_pos + len(end_sig)
                                current_f.write(buffer[:write_len])
                                written += write_len
                                current_f.close()
                                print(f"\n[+] {current_ext.upper()}_ok_{file_count[current_ext]-1} "
                                      f"({written:,} bytes)")
                                buffer = buffer[write_len:]
                                in_file = False
                                continue

                        # 終端なし or まだ見つからない
                        write_len = min(len(buffer), max_size - written)
                        current_f.write(buffer[:write_len])
                        written += write_len
                        buffer = buffer[write_len:]

                        # 最大制限サイズに達した場合の安全切断
                        if written >= max_size:
                            if current_ext == "jpg":
                                current_f.write(b"\xff\xd9") # JPEGの終端補完
                            current_f.close()
                            print(f"\n[+] {current_ext.upper()}_broken_{file_count[current_ext]-1} "
                                  f"最大サイズで切断 ({written:,} bytes)")
                            in_file = False

                        # バッファを消費しきったがファイルが続く場合は次のchunk読み込みへ
                        if len(buffer) == 0 and in_file:
                            break

                    else:
                        # ==================== シグネチャ検索モード ====================
                        best_pos = float('inf')
                        best_ext = None
                        best_info = None

                        for ext, info in signatures.items():
                            pos = buffer.find(info[0])
                            if pos != -1 and pos < best_pos:
                                best_pos = pos
                                best_ext = ext
                                best_info = info

                        if best_ext is not None:
                            # 見つかったシグネチャの位置までバッファの先頭をシフト
                            buffer = buffer[best_pos:]
                            start_sig, end_sig, max_size = best_info
                            current_ext = best_ext

                            # シンプルな連番ファイル名で作成（不整合を防止）
                            filename = os.path.join(
                                output_dir, f"{current_ext}_{file_count[current_ext]}.{current_ext}"
                            )
                            current_f = open(filename, "wb")
                            file_count[current_ext] += 1

                            in_file = True
                            written = 0
                            # ループの先頭に戻り、今見つけたファイルの書き込み処理へ
                        else:
                            # シグネチャなし → チャンク割れ防止の最小データだけ残して破棄
                            if len(buffer) > keep_when_no_sig:
                                buffer = buffer[-keep_when_no_sig:]
                            break # 次のchunk読み込みへ戻る

    # 最終処理（デバイス終端で切れたファイル）
    if in_file and current_f:
        if current_ext == "jpg":
            current_f.write(b"\xff\xd9")
        current_f.close()
        print(f"\n[+] {current_ext.upper()}_truncated_{file_count[current_ext]-1} （デバイス終端）")

    # 結果表示
    print("\n" + "="*70)
    total = sum(file_count.values())
    print(f"復元完了！ 合計 {total} 個のファイルを抽出しました。")
    for ext, cnt in file_count.items():
        if cnt:
            print(f"   {ext.upper():4} : {cnt} 個")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python recover.py <device>")
        print("例（Windows）: python recover.py \\\\.\\PhysicalDrive3")
        print("例（Linux）  : python recover.py /dev/sdX")
        sys.exit(1)

    device = sys.argv[1]

    if device.startswith(r'\\.\\PhysicalDrive') or device.startswith('/dev/'):
        confirm = input(f"【警告】物理デバイス {device} を読み込みます。よろしいですか？ (y/N): ")
        if confirm.lower() != 'y':
            print("キャンセルされました。")
            sys.exit(0)

    recover_files(device)
